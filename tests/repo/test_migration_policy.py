"""Ref selection and the strict/baseline-editable policy of scripts/migration-upgrade-check.sh.

Runs the real script with --policy-only inside a throwaway git repo: no Docker, no database. Git
identity is passed only through per-process environment variables; no git config is ever written.
"""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "migration-upgrade-check.sh"
VERSIONS = Path("src/vor/db/migrations/versions")
IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        **IDENTITY,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
    }
    out = subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    )
    return out.stdout.strip()


def _commit(repo: Path, rel: Path, content: str) -> str:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(content)
    _git(repo, "add", str(rel))
    _git(repo, "commit", "-q", "-m", f"edit {rel}")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    _git(tmp_path, "init", "-q", "-b", "main")
    commits = {
        "c0": _commit(tmp_path, Path("README.md"), "x\n"),
        "c1": _commit(tmp_path, VERSIONS / "0001_a.py", "a = 1\n"),
        "c2": _commit(tmp_path, VERSIONS / "0001_a.py", "a = 2\n"),
        "c3": _commit(tmp_path, VERSIONS / "0002_b.py", "b = 1\n"),
    }
    return tmp_path, commits


def _run(repo: Path, base_ref: str | None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "MIGRATION_BASE_REF"}
    if base_ref is not None:
        env["MIGRATION_BASE_REF"] = base_ref
    env.update(IDENTITY)
    return subprocess.run(
        ["bash", str(SCRIPT), "--policy-only"], cwd=repo, env=env, capture_output=True, text=True
    )


def test_no_ref_and_no_tag_skips(repo: tuple[Path, dict[str, str]]) -> None:
    result = _run(repo[0], None)
    assert result.returncode == 0
    assert "SKIP: no previous release" in result.stdout


def test_editing_an_existing_revision_before_the_first_tag_is_baseline_editable(
    repo: tuple[Path, dict[str, str]],
) -> None:
    result = _run(repo[0], repo[1]["c1"])
    assert result.returncode == 0
    assert "policy: baseline-editable" in result.stdout


def test_only_adding_a_revision_is_strict(repo: tuple[Path, dict[str, str]]) -> None:
    result = _run(repo[0], repo[1]["c2"])
    assert result.returncode == 0
    assert "policy: strict" in result.stdout


@pytest.mark.parametrize("ref", ["0" * 40, "", "deadbeef"])
def test_unusable_base_ref_skips(repo: tuple[Path, dict[str, str]], ref: str) -> None:
    result = _run(repo[0], ref)
    assert result.returncode == 0
    assert "SKIP: base ref not available" in result.stdout


def test_base_without_migrations_skips(repo: tuple[Path, dict[str, str]]) -> None:
    result = _run(repo[0], repo[1]["c0"])
    assert result.returncode == 0
    assert "SKIP:" in result.stdout and "has no migrations" in result.stdout


def test_after_the_first_tag_everything_is_strict(repo: tuple[Path, dict[str, str]]) -> None:
    path, commits = repo
    _git(path, "tag", "v0.1.0", commits["c2"])
    result = _run(path, commits["c1"])
    assert result.returncode == 0
    assert "policy: strict" in result.stdout
