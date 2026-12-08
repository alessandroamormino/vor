"""Release pipeline and Dependabot config (FND-04): release-please, signed multi-arch images."""

import fnmatch
import json
import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / ".github" / "workflows" / "release.yml"


def _release() -> dict[str, Any]:
    data = yaml.safe_load(RELEASE.read_text())
    assert isinstance(data, dict)
    return data


def _job(name: str) -> dict[str, Any]:
    job = _release()["jobs"][name]
    assert isinstance(job, dict)
    return job


def _runs(job: dict[str, Any]) -> str:
    return "\n".join(str(s.get("run", "")) for s in job["steps"])


def test_release_please_config_covers_python_package_and_extra_files() -> None:
    cfg = json.loads((ROOT / "release-please-config.json").read_text())
    pkg = cfg["packages"]["."]
    assert pkg["release-type"] == "python"
    assert pkg["package-name"] == "vor"
    assert pkg["include-component-in-tag"] is False
    paths = {f["path"] for f in pkg["extra-files"]}
    assert paths == {"web/package.json", "clients/ts/package.json", "docs/package.json", "uv.lock"}
    # release-please parses TOML into tagged values ({value, start, end}), so a filter must compare
    # `.value`; `@.name=='vor'` matches nothing and the release PR fails `uv sync --locked`.
    (lock,) = [f for f in pkg["extra-files"] if f["path"] == "uv.lock"]
    assert lock["jsonpath"] == "$.package[?(@.name.value=='vor')].version"


def test_manifest_version_matches_pyproject() -> None:
    manifest = json.loads((ROOT / ".release-please-manifest.json").read_text())
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert manifest == {".": pyproject["project"]["version"]}


def test_release_please_step_uses_the_owner_pat_not_github_token() -> None:
    steps = _job("release-please")["steps"]
    step = next(
        s for s in steps if str(s.get("uses", "")).startswith("googleapis/release-please-action@")
    )
    assert step["with"]["token"] == "${{ secrets.RELEASE_PLEASE_TOKEN }}"
    assert step["with"]["config-file"] == "release-please-config.json"
    assert step["with"]["manifest-file"] == ".release-please-manifest.json"
    assert "GITHUB_TOKEN" not in yaml.safe_dump(steps)


def test_triggers_are_push_to_main_and_manual_dispatch() -> None:
    wf = _release()
    key: Any = True  # PyYAML reads the bare key `on` as boolean True
    triggers = wf.get("on") or wf[key]
    assert triggers["push"]["branches"] == ["main"]
    assert "workflow_dispatch" in triggers


def test_build_matrix_is_native_amd64_and_arm64_for_both_images() -> None:
    matrix = _job("build")["strategy"]["matrix"]
    assert {p["runner"] for p in matrix["platform"]} == {"ubuntu-24.04", "ubuntu-24.04-arm"}
    assert {p["arch"] for p in matrix["platform"]} == {"amd64", "arm64"}
    assert set(matrix["image"]) == {"vor", "vor-postgres"}


def test_id_token_write_only_in_build_and_merge() -> None:
    wf = _release()
    assert wf["permissions"] == {"contents": "read"}
    for name, job in wf["jobs"].items():
        has = "id-token" in job.get("permissions", {})
        assert has == (name in {"build", "merge"}), name
        if has:
            assert job["permissions"]["id-token"] == "write"


def test_build_attests_and_merge_signs_and_verifies() -> None:
    build, merge = _runs(_job("build")), _runs(_job("merge"))
    assert "cosign attest --yes --type spdxjson" in build
    assert "cosign sign --yes --recursive" in merge
    assert "cosign verify" in merge
    assert "release\\.yml@" in merge


def test_edge_tag_only_on_dispatch_and_release_tags_otherwise() -> None:
    merge = _runs(_job("merge"))
    assert "edge-" in merge
    assert "$MAJOR.$MINOR" in merge
    assert "latest" in merge


def test_digest_artifact_patterns_do_not_collide_between_images() -> None:
    # `digests-vor-*` would also match `digests-vor-postgres-*`; the `_` separator prevents it.
    build_name = next(
        s["with"]["name"] for s in _job("build")["steps"] if "upload-artifact" in str(s.get("uses"))
    )
    pattern = next(
        s["with"]["pattern"]
        for s in _job("merge")["steps"]
        if "download-artifact" in str(s.get("uses"))
    )
    names = {
        build_name.replace("${{ matrix.image }}", image).replace(
            "${{ matrix.platform.arch }}", arch
        )
        for image in ("vor", "vor-postgres")
        for arch in ("amd64", "arm64")
    }
    for image in ("vor", "vor-postgres"):
        matched = {
            n for n in names if fnmatch.fnmatch(n, pattern.replace("${{ matrix.image }}", image))
        }
        assert len(matched) == 2
        assert all(n.startswith(f"digests-{image}_") for n in matched)


def test_merge_only_runs_after_a_successful_build() -> None:
    assert "needs.build.result == 'success'" in str(_job("merge")["if"])


def test_dependabot_has_seven_entries_each_with_cooldown() -> None:
    cfg = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())
    assert cfg["version"] == 2
    entries = {(u["package-ecosystem"], u["directory"]) for u in cfg["updates"]}
    assert entries == {
        ("uv", "/"),
        ("npm", "/web"),
        ("npm", "/clients/ts"),
        ("npm", "/docs"),
        ("github-actions", "/"),
        ("docker", "/"),
        ("docker", "/postgres"),
    }
    assert len(cfg["updates"]) == 7
    for u in cfg["updates"]:
        assert u["cooldown"]["default-days"] >= 7, u["directory"]
        assert u["schedule"]["interval"] == "weekly"
        expected = "ci" if u["package-ecosystem"] == "github-actions" else "build"
        assert u["commit-message"]["prefix"] == expected
        assert "reviewers" not in u and "assignees" not in u


def test_dependabot_ignores_planned_runtime_upgrades() -> None:
    cfg = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())
    ignored = {
        (u["directory"], rule["dependency-name"], t)
        for u in cfg["updates"]
        for rule in u.get("ignore", [])
        for t in rule["update-types"]
    }
    major, minor = "version-update:semver-major", "version-update:semver-minor"
    for expected in [
        ("/", "python", major),
        ("/", "python", minor),
        ("/", "node", major),
        ("/postgres", "postgres", major),
        ("/web", "typescript", major),
        ("/clients/ts", "typescript", major),
    ]:
        assert expected in ignored, expected
