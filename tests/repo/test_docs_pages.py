import json
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PAGES = DOCS / "src" / "content" / "docs"


def _page(rel: str) -> str:
    return (PAGES / rel).read_text()


def test_pages_exist_with_titles() -> None:
    for rel in (
        "index.md",
        "contributing/architecture.md",
        "contributing/local-dev.md",
        "contributing/release-process.md",
    ):
        text = _page(rel)
        assert text.startswith("---\n"), rel
        meta = yaml.safe_load(text.split("---\n", 2)[1])
        assert isinstance(meta, dict) and str(meta.get("title", "")).strip(), rel


def test_local_dev_quotes_real_commands() -> None:
    text = _page("contributing/local-dev.md")
    for needle in (
        "compose.dev.yaml",
        "scripts/smoke.sh",
        "scripts/gen-api.sh --check",
        "MIGRATION_BASE_REF",
    ):
        assert needle in text, needle
    for script in set(re.findall(r"scripts/[\w.-]+\.sh", text)):
        assert (ROOT / script).is_file(), script


def test_release_process_mentions_token_and_verification() -> None:
    text = _page("contributing/release-process.md")
    assert "RELEASE_PLEASE_TOKEN" in text
    assert "cosign verify" in text


def test_readme_doc_links_resolve() -> None:
    links = re.findall(r"\]\((docs/src/content/docs/[^)#]+)\)", (ROOT / "README.md").read_text())
    assert links
    for link in links:
        assert (ROOT / link).exists(), link


def test_docs_package_is_private_unlicensed() -> None:
    pkg = json.loads((DOCS / "package.json").read_text())
    assert pkg["license"] == "UNLICENSED"
    assert pkg["private"] is True


def test_no_local_paths_in_docs_sources() -> None:
    for path in (DOCS / "src").rglob("*"):
        if path.is_file():
            assert "/Users/" not in path.read_text(), path


def test_lockfile_has_no_lgpl_libvips() -> None:
    lock = json.loads((DOCS / "package-lock.json").read_text())
    assert not [k for k in lock["packages"] if "sharp-libvips" in k]


def _workflow() -> tuple[str, dict[str, Any]]:
    text = (ROOT / ".github" / "workflows" / "docs.yml").read_text()
    return text, yaml.safe_load(text)


def test_docs_workflow_actions_are_sha_pinned() -> None:
    text, _ = _workflow()
    uses = re.findall(r"^\s*(?:- )?uses:.*$", text, re.M)
    assert uses
    for line in uses:
        assert re.search(r"uses: \S+@[0-9a-f]{40} # v\d", line), line


def test_docs_workflow_least_privilege() -> None:
    _, wf = _workflow()
    assert wf["permissions"] == {"contents": "read"}
    for name, job in wf["jobs"].items():
        perms = job.get("permissions", {})
        assert (name == "deploy") == (perms == {"pages": "write", "id-token": "write"}), name


def test_docs_workflow_no_expressions_in_run() -> None:
    _, wf = _workflow()
    for job in wf["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step
