"""MODELS.md registry checks (FND-03): row validity, no committed weights, no stray loaders."""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "MODELS.md"
COLUMNS = ["id", "purpose", "licence", "revision", "weights sha256", "source", "status"]
STATUSES = {"planned", "active", "retired"}
WEIGHT_SUFFIXES = (".onnx", ".safetensors", ".gguf", ".bin", ".pt", ".pth", ".ckpt", ".pkl")
LOADER = re.compile(
    r"from_pretrained|hf_hub_download|snapshot_download|huggingface\.co|TextEmbedding\("
)
MODEL_ID = re.compile(r"""["']([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)["']""")


def _load_gate() -> Any:
    if "license_gate" in sys.modules:
        return sys.modules["license_gate"]
    spec = importlib.util.spec_from_file_location(
        "license_gate", ROOT / "tools" / "license_gate.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["license_gate"] = mod
    spec.loader.exec_module(mod)
    return mod


gate = _load_gate()
POLICY = gate.load_policy(ROOT / "licenses.toml")


def parse_rows(text: str) -> list[dict[str, str]]:
    """Rows of the registry table (the one whose header starts with `| id |`)."""
    rows: list[dict[str, str]] = []
    in_table = False
    for line in text.splitlines():
        if not line.startswith("|"):
            if in_table:
                break
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] == "id":
            assert [c.lower() for c in cells] == COLUMNS, cells
            in_table = True
        elif in_table and not set(line) <= set("|-: "):
            assert len(cells) == len(COLUMNS), line
            rows.append(dict(zip(COLUMNS, (c.replace("`", "") for c in cells), strict=True)))
    return rows


def validate_row(row: dict[str, str]) -> list[str]:
    errors: list[str] = []
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", row["id"]):
        errors.append(f"{row['id']}: id is not org/name")
    if gate.classify(row["licence"], POLICY) != "ok":
        errors.append(f"{row['id']}: licence {row['licence']!r} is denied or needs review")
    if not re.fullmatch(r"[0-9a-f]{40}", row["revision"]):
        errors.append(f"{row['id']}: revision must be 40 lower-case hex characters")
    if not re.search(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", row["weights sha256"]):
        errors.append(f"{row['id']}: weights sha256 must be 64 lower-case hex characters")
    if row["status"] not in STATUSES:
        errors.append(f"{row['id']}: status {row['status']!r} not in {sorted(STATUSES)}")
    return errors


def tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return out.splitlines()


def loader_hits(files: dict[str, str]) -> list[str]:
    return sorted(
        f"{name}: {m.group(0)}" for name, text in files.items() if (m := LOADER.search(text))
    )


def test_registry_rows_are_valid() -> None:
    rows = parse_rows(REGISTRY.read_text())
    assert rows, "MODELS.md has no rows"
    problems = [e for row in rows for e in validate_row(row)]
    assert not problems, problems


def test_first_row_is_the_lite_embedding_model() -> None:
    rows = {r["id"]: r for r in parse_rows(REGISTRY.read_text())}
    row = rows["intfloat/multilingual-e5-small"]
    assert row["revision"] == "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    assert row["licence"] == "MIT"


def test_no_weights_are_tracked() -> None:
    files = tracked()
    assert files, "git ls-files returned nothing"
    assert [f for f in files if f.lower().endswith(WEIGHT_SUFFIXES)] == []


def test_no_unregistered_loader_in_src() -> None:
    sources = [
        f
        for f in tracked()
        if f.startswith("src/") and f.endswith(".py") and not f.startswith("src/vor/models/")
    ]
    assert sources, "no source file was scanned"
    hits = loader_hits({f: (ROOT / f).read_text() for f in sources})
    assert hits == [], hits


def test_model_ids_in_registry_path_are_registered() -> None:
    registered = {r["id"] for r in parse_rows(REGISTRY.read_text())}
    found: set[str] = set()
    for f in tracked():
        if f.startswith("src/vor/models/") and f.endswith(".py"):
            found |= set(MODEL_ID.findall((ROOT / f).read_text()))
    assert found <= registered, sorted(found - registered)


def test_meta_validator_rejects_bad_rows() -> None:
    good = parse_rows(REGISTRY.read_text())[0]
    assert validate_row(good) == []
    assert validate_row({**good, "licence": "CC-BY-NC-4.0"})
    assert validate_row({**good, "licence": "GPL-3.0"})
    assert validate_row({**good, "revision": "6" * 39})
    assert validate_row({**good, "revision": "main"})
    assert validate_row({**good, "weights sha256": "ab" * 31})
    assert validate_row({**good, "status": "maybe"})


def test_meta_scanners_detect_planted_problems() -> None:
    planted = {"src/vor/x.py": "m = AutoModel.from_pretrained('a/b')", "src/vor/y.py": "x = 1"}
    assert loader_hits(planted) == ["src/vor/x.py: from_pretrained"]
    assert MODEL_ID.findall("load('org/model-1', \"a.b/c_d\")") == ["org/model-1", "a.b/c_d"]
    assert "x.safetensors".endswith(WEIGHT_SUFFIXES)
