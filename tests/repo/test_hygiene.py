"""scripts/check-hygiene.sh against throwaway repositories and the real one (ADR 0009)."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check-hygiene.sh"
# Identity only through per-process env vars (never `git config`); global/system config is ignored
# so the machine's signing or hook settings cannot leak into the throwaway repos.
GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.invalid",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HYGIENE_", "PR_BODY"))}
    return {**env, **GIT_ENV, **extra}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env=_env(), check=True, capture_output=True, text=True
    ).stdout.strip()


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    return repo


def _commit(repo: Path, message: str, files: dict[str, str] | None = None) -> str:
    for name, content in (files or {"README.md": "hello\n"}).items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        _git(repo, "add", "-f", name)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _run(cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT)], cwd=cwd, env=_env(**env), capture_output=True, text=True
    )


def test_clean_commit_passes(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "feat: add readme")
    result = _run(repo)
    assert result.returncode == 0, result.stderr
    assert "hygiene OK (1 commits checked)" in result.stdout


@pytest.mark.parametrize(
    "trailer",
    [
        "Co-Authored-By: Some Assistant <noreply@anthropic.com>",
        "co-authored-by: a bot <bot@example.invalid>",
        "Claude-Session: https://example.invalid/session/1",
        "Generated with [Claude Code](https://example.invalid)",
    ],
)
def test_attribution_trailer_in_commit_fails(tmp_path: Path, trailer: str) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "feat: first")
    bad = _commit(repo, f"feat: second\n\n{trailer}", {"b.txt": "b\n"})
    result = _run(repo)
    assert result.returncode == 1
    assert bad[:12] in result.stderr


def test_tracked_planning_path_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "chore: add", {".planning/STATE.md": "x\n"})
    result = _run(repo)
    assert result.returncode == 1
    assert ".planning/STATE.md" in result.stderr


def test_tracked_claude_path_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "chore: add", {".claude/settings.json": "{}\n"})
    assert _run(repo).returncode == 1


def test_pr_body_footer_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "feat: add readme")
    clean = _run(repo, PR_BODY="Adds a readme.")
    assert clean.returncode == 0, clean.stderr
    bad = _run(repo, PR_BODY="Adds a readme.\n\nGenerated with Claude Code")
    assert bad.returncode == 1
    assert "pull request description" in bad.stderr


def test_absolute_local_path_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "docs: add", {"notes.md": "see " + "/Users" + "/someone/project\n"})
    result = _run(repo)
    assert result.returncode == 1
    assert "notes.md" in result.stderr


def test_range_only_checks_new_commits(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _commit(repo, "feat: first\n\nClaude-Session: https://example.invalid/old")
    base = _commit(repo, "feat: second", {"b.txt": "b\n"})
    _commit(repo, "feat: third", {"c.txt": "c\n"})
    in_range = _run(repo, HYGIENE_BASE=base, HYGIENE_HEAD="HEAD")
    assert in_range.returncode == 0, in_range.stderr
    assert "(1 commits checked)" in in_range.stdout
    # an all-zero base (first push) scans everything, including the old bad commit
    assert _run(repo, HYGIENE_BASE="0" * 40).returncode == 1
    # an unknown base falls back to the full history too
    assert _run(repo, HYGIENE_BASE="f" * 40).returncode == 1


def test_real_repository_is_clean() -> None:
    result = _run(ROOT)
    assert result.returncode == 0, result.stderr
    assert "hygiene OK" in result.stdout
