import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ADR_DIR = ROOT / "docs" / "src" / "content" / "docs" / "adr"
NAME = re.compile(r"^\d{4}-[a-z0-9-]+\.md$")
SECTIONS = ("## Status", "## Context", "## Decision", "## Consequences")


def _adrs() -> list[Path]:
    return sorted(ADR_DIR.glob("*.md"))


def _frontmatter(text: str) -> dict[str, object]:
    assert text.startswith("---\n"), "missing frontmatter"
    data = yaml.safe_load(text.split("---\n", 2)[1])
    assert isinstance(data, dict)
    return data


def _adr(prefix: str) -> str:
    (path,) = ADR_DIR.glob(f"{prefix}-*.md")
    return path.read_text()


def test_nine_numbered_adrs_with_sections() -> None:
    files = _adrs()
    assert [p.name[:4] for p in files] == [f"{n:04d}" for n in range(1, 10)]
    for path in files:
        assert NAME.match(path.name), path.name
        text = path.read_text()
        title = _frontmatter(text).get("title")
        assert isinstance(title, str) and title.strip(), path.name
        for section in SECTIONS:
            assert re.search(rf"^{section}$", text, re.MULTILINE), f"{path.name}: {section}"


def test_adr_0003_records_roles_and_acl_tables() -> None:
    text = _adr("0003")
    for needle in ("space-owner", "member", "viewer", "document_acl_entries"):
        assert needle in text, needle


def test_adr_0007_records_pr_upgrade_check() -> None:
    assert "MIGRATION_BASE_REF" in _adr("0007")


def test_adr_0009_records_bot_exception() -> None:
    text = _adr("0009")
    for needle in ("Dependabot", "RELEASE_PLEASE_TOKEN", "D-8"):
        assert needle in text, needle


def test_adrs_leak_no_local_paths_or_planning_refs() -> None:
    for path in _adrs():
        text = path.read_text()
        assert "/Users/" not in text, path.name
        assert ".planning/" not in text, path.name


def test_readme_states_licence_status_and_no_licence_file() -> None:
    assert "License: not yet chosen" in (ROOT / "README.md").read_text()
    assert not (ROOT / "LICENSE").exists()


def test_contributing_rules_and_adr_links() -> None:
    text = (ROOT / "CONTRIBUTING.md").read_text()
    for needle in (
        "Conventional Commits",
        "ci-success",
        "0004-licence-policy",
        "0007-forward-only-migrations",
        "0009-git-hygiene-and-bot-authorship",
    ):
        assert needle in text, needle


def test_readme_and_contributing_leak_no_local_paths() -> None:
    for name in ("README.md", "CONTRIBUTING.md"):
        assert "/Users/" not in (ROOT / name).read_text(), name
