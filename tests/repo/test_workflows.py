"""Workflow policy (FND-02): SHA pinning, no vacuous pass, aggregator, least privilege, uv setup."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
INFORMATIONAL = {"test-pg19", "test-py314"}

USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")
ACTION_REF = re.compile(r"^[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"^\s+#\s*v\d\S*\s*$")


def uses_ok(line: str) -> bool:
    """A `uses:` line is acceptable when pinned by full commit SHA with a version comment."""
    m = USES_LINE.match(line)
    if m is None:
        return False
    ref, rest = m["ref"], m["rest"]
    if ref.startswith("./"):
        return True
    if ref.startswith("docker://"):
        return re.search(r"@sha256:[0-9a-f]{64}$", ref) is not None
    return ACTION_REF.match(ref) is not None and VERSION_COMMENT.match(rest) is not None


def _uses_lines(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines() if USES_LINE.match(line)]


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text())
    assert isinstance(data, dict)
    return data


def _jobs(path: Path) -> dict[str, Any]:
    jobs = _load(path)["jobs"]
    assert isinstance(jobs, dict)
    return jobs


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return list(job.get("steps", []))


CI = ROOT / ".github" / "workflows" / "ci.yml"


def test_workflows_and_uses_exist() -> None:
    assert len(WORKFLOWS) >= 1
    assert sum(len(_uses_lines(p)) for p in WORKFLOWS) >= 1


def test_every_uses_is_pinned_by_sha_with_version_comment() -> None:
    bad = [
        (p.name, line.strip()) for p in WORKFLOWS for line in _uses_lines(p) if not uses_ok(line)
    ]
    assert bad == []


def test_raw_scan_sees_every_parsed_uses() -> None:
    for path in WORKFLOWS:
        parsed = 0
        for job in _jobs(path).values():
            parsed += "uses" in job
            parsed += sum("uses" in step for step in _steps(job))
        assert parsed == len(_uses_lines(path)), path.name


SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


@pytest.mark.parametrize(
    "line",
    [
        "      - uses: actions/checkout@v7.0.1 # v7.0.1",  # tag
        "      - uses: actions/checkout@main # v7.0.1",  # branch
        f"      - uses: actions/checkout@{SHA[:39]} # v7.0.1",  # 39 hex
        f"      - uses: actions/checkout@{SHA}0 # v7.0.1",  # 41 hex
        f"      - uses: actions/checkout@{SHA.upper()} # v7.0.1",  # not lower-case
        f"      - uses: actions/checkout@{SHA}",  # no version comment
        f"      - uses: actions/checkout@{SHA} # latest",  # comment is not a version
        "      - uses: docker://alpine:3.20",  # docker without digest
    ],
)
def test_meta_validator_rejects_unpinned(line: str) -> None:
    assert not uses_ok(line)


@pytest.mark.parametrize(
    "line",
    [
        f"      - uses: actions/checkout@{SHA} # v7.0.1",
        f"        uses: owner/repo/sub/path@{SHA} # v1.2",
        "      - uses: ./.github/actions/local",
        "      - uses: docker://alpine@sha256:" + "a" * 64,
    ],
)
def test_meta_validator_accepts_pinned(line: str) -> None:
    assert uses_ok(line)


def test_ci_pull_request_trigger_has_no_path_filters() -> None:
    wf = _load(CI)
    key: Any = True  # PyYAML reads the bare key `on` as boolean True
    triggers: dict[str, Any] = wf.get("on") or wf[key]
    assert "pull_request" in triggers
    assert "push" in triggers
    for event in ("pull_request", "push"):
        config = triggers[event] or {}
        assert "paths" not in config and "paths-ignore" not in config, event


def test_ci_success_aggregates_every_non_informational_job() -> None:
    jobs = _jobs(CI)
    needs = jobs["ci-success"]["needs"]
    assert len(needs) == len(set(needs))
    assert set(needs) == set(jobs) - {"ci-success"} - INFORMATIONAL
    assert "always()" in str(jobs["ci-success"]["if"])
    for name in INFORMATIONAL:
        assert jobs[name].get("continue-on-error") is True, name
    assert INFORMATIONAL <= set(jobs)


def test_top_level_permissions_are_read_only() -> None:
    for path in WORKFLOWS:
        assert _load(path).get("permissions") == {"contents": "read"}, path.name


def test_ci_jobs_have_timeout_runner_and_no_persisted_credentials() -> None:
    for name, job in _jobs(CI).items():
        assert "timeout-minutes" in job, name
        assert job["runs-on"] == "ubuntu-24.04", name
        for step in _steps(job):
            if str(step.get("uses", "")).startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False, name


def test_no_event_expressions_inside_run_scripts() -> None:
    for path in WORKFLOWS:
        for job_name, job in _jobs(path).items():
            for step in _steps(job):
                run = str(step.get("run", ""))
                assert not ("${{" in run and "github.event" in run), (path.name, job_name)


def test_uv_is_set_up_before_it_is_used() -> None:
    uv_use = re.compile(r"(?<![\w-])uvx?\s")
    checked = 0
    for path in WORKFLOWS:
        for job_name, job in _jobs(path).items():
            have_setup = have_sync = False
            for step in _steps(job):
                run = str(step.get("run", ""))
                if uv_use.search(run):
                    checked += 1
                    assert have_setup, (path.name, job_name, "uv used before astral-sh/setup-uv")
                    if re.search(r"(?<![\w-])uv run\s", run):
                        assert have_sync, (path.name, job_name, "uv run before uv sync --locked")
                have_setup |= str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
                have_sync |= "uv sync --locked" in run
    assert checked >= 1


def test_test_backend_runs_both_upgrade_checks() -> None:
    job = _jobs(CI)["test-backend"]
    steps = [
        s for s in _steps(job) if "scripts/migration-upgrade-check.sh" in str(s.get("run", ""))
    ]
    assert len(steps) == 2
    with_base = [
        s
        for s in steps
        if "pull_request.base.sha" in str(s.get("env", {}).get("MIGRATION_BASE_REF", ""))
        and "github.event.before" in str(s.get("env", {}).get("MIGRATION_BASE_REF", ""))
    ]
    assert len(with_base) == 1
    release_step = next(s for s in steps if s is not with_base[0])
    assert "MIGRATION_BASE_REF" not in release_step.get("env", {})
    checkout = next(
        s for s in _steps(job) if str(s.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["with"]["fetch-depth"] == 0


def test_test_backend_builds_vor_postgres_and_runs_pytest_in_ci_mode() -> None:
    steps = _steps(_jobs(CI)["test-backend"])
    runs = [str(s.get("run", "")) for s in steps]
    assert any("deploy/compose.dev.yaml" in r and "--build" in r for r in runs)
    pytest_step = next(s for s in steps if "uv run pytest" in str(s.get("run", "")))
    assert pytest_step["env"]["CI"] == "true"
    assert "VOR_TEST_DATABASE_URL" in _load(CI)["env"]


def test_ci_runs_every_gate() -> None:
    text = CI.read_text()
    for needle in (
        "ruff check",
        "ruff format --check",
        "mypy src tests tools",
        "tools/license_gate.py python",
        "tools/license_gate.py npm web clients/ts docs",
        "scripts/gen-api.sh --check",
        "scripts/smoke.sh lite",
        "scripts/smoke.sh standard",
        "zizmor",
        "scripts/check-hygiene.sh",
    ):
        assert needle in text, needle
