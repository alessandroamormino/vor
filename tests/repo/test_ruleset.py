"""Repository guardrails as code (FND-01): ruleset, owner-run scripts, PR template."""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
RULESET = ROOT / ".github" / "rulesets" / "main.json"
SCRIPTS = [ROOT / "scripts" / "bootstrap-github.sh", ROOT / "scripts" / "verify-ruleset.sh"]
GITHUB_ACTIONS_APP_ID = 15368
ATTRIBUTION = re.compile(
    r"co-authored-by|claude-session|generated with|noreply@anthropic\.com", re.IGNORECASE
)


def _ruleset() -> dict[str, Any]:
    data = json.loads(RULESET.read_text())
    assert isinstance(data, dict)
    return data


def _rules() -> dict[str, dict[str, Any]]:
    return {r["type"]: r.get("parameters", {}) for r in _ruleset()["rules"]}


def test_ruleset_values() -> None:
    rs = _ruleset()
    assert rs["name"] == "main"
    assert rs["enforcement"] == "active"
    assert rs["bypass_actors"] == []
    assert rs["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    rules = _rules()
    assert set(rules) == {
        "deletion",
        "non_fast_forward",
        "required_linear_history",
        "pull_request",
        "required_status_checks",
    }
    pr = rules["pull_request"]
    assert pr["allowed_merge_methods"] == ["squash"]
    assert pr["required_approving_review_count"] == 0
    checks = rules["required_status_checks"]
    assert checks["strict_required_status_checks_policy"] is False
    assert checks["required_status_checks"] == [
        {"context": "ci-success", "integration_id": GITHUB_ACTIONS_APP_ID}
    ]


def test_required_check_is_the_ci_success_job_name() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    job = ci["jobs"]["ci-success"]
    context = _rules()["required_status_checks"]["required_status_checks"][0]["context"]
    assert job.get("name", "ci-success") == context


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_scripts_are_valid_bash_and_executable(script: Path) -> None:
    subprocess.run(["bash", "-n", str(script)], check=True)
    assert os.access(script, os.X_OK)


def _fake_gh(tmp_path: Path) -> tuple[Path, Path]:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    marker = tmp_path / "gh-was-called"
    gh = bindir / "gh"
    gh.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
    gh.chmod(0o755)
    return bindir, marker


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
@pytest.mark.parametrize("missing", ["GH_OWNER", "GH_REPO"])
def test_scripts_refuse_without_owner_and_repo_before_calling_gh(
    script: Path, missing: str, tmp_path: Path
) -> None:
    bindir, marker = _fake_gh(tmp_path)
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "GH_OWNER": "o", "GH_REPO": "r"}
    del env[missing]
    result = subprocess.run(
        ["bash", str(script)], env=env, cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode != 0
    assert f"set {missing}" in result.stderr
    assert not marker.exists()


def _verify(tmp_path: Path, mutate: Any = None) -> subprocess.CompletedProcess[str]:
    """Run verify-ruleset.sh against a fake gh that serves a live copy of the local ruleset."""
    live = _ruleset() | {"id": 7, "source": "o/r"}
    live["rules"] = [
        {**r, "parameters": {**r.get("parameters", {}), "extra_default": 1}}
        if "parameters" in r
        else r
        for r in live["rules"]
    ]
    fixtures: dict[str, Any] = {
        "ruleset": live,
        "permissions": {"enabled": True, "sha_pinning_required": True},
        "workflow": {"default_workflow_permissions": "read"},
        "repo": {"allow_merge_commit": False, "allow_rebase_merge": False},
    }
    if mutate:
        mutate(fixtures)
    for name, body in fixtures.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(body))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        f'  *"/rulesets --jq"*) echo 7;;\n'
        f'  *"/rulesets/7"*) cat "{tmp_path}/ruleset.json";;\n'
        f'  *"actions/permissions/workflow"*) cat "{tmp_path}/workflow.json";;\n'
        f'  *"actions/permissions"*) cat "{tmp_path}/permissions.json";;\n'
        f'  *) cat "{tmp_path}/repo.json";;\n'
        "esac\n"
    )
    gh.chmod(0o755)
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "GH_OWNER": "o", "GH_REPO": "r"}
    return subprocess.run(
        ["bash", str(SCRIPTS[1])], env=env, cwd=ROOT, capture_output=True, text=True, check=False
    )


def test_verify_accepts_matching_live_settings_with_extra_default_keys(tmp_path: Path) -> None:
    result = _verify(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "ruleset OK" in result.stdout


@pytest.mark.parametrize(
    "mutate",
    [
        lambda f: f["ruleset"].update(enforcement="disabled"),
        lambda f: f["ruleset"].update(
            bypass_actors=[{"actor_id": 5, "actor_type": "RepositoryRole"}]
        ),
        lambda f: f["ruleset"].update(
            rules=[r for r in f["ruleset"]["rules"] if r["type"] != "deletion"]
        ),
        lambda f: f["permissions"].update(sha_pinning_required=False),
        lambda f: f["repo"].update(allow_merge_commit=True),
    ],
    ids=["enforcement", "bypass", "missing-rule", "sha-pinning", "merge-commit"],
)
def test_verify_fails_on_any_difference(mutate: Any, tmp_path: Path) -> None:
    result = _verify(tmp_path, mutate)
    assert result.returncode == 1
    assert "ruleset OK" not in result.stdout
    assert "mismatch" in result.stderr


def test_pr_template_has_no_attribution() -> None:
    template = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text()
    assert ATTRIBUTION.search(template) is None
    assert "Conventional Commits" in template
    assert ATTRIBUTION.search("Co-Authored-By: someone") is not None  # the guard itself bites


def test_owner_is_parametrised_not_hard_coded() -> None:
    for script in SCRIPTS:
        assert "GH_OWNER" in script.read_text()
    strings: list[str] = []
    numbers: list[int] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            strings.append(node)
        elif isinstance(node, int) and not isinstance(node, bool):
            numbers.append(node)

    walk(_ruleset())
    assert not [s for s in strings if "github.com" in s or "@" in s]
    assert set(numbers) <= {0, GITHUB_ACTIONS_APP_ID}
