"""Behaviour of tools/license_gate.py (FND-03): classification, exceptions, collectors."""

import importlib.util
import json
import sys
from email import message_from_string
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    if "license_gate" in sys.modules:
        return sys.modules["license_gate"]
    spec = importlib.util.spec_from_file_location(
        "license_gate", ROOT / "tools" / "license_gate.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["license_gate"] = mod  # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(mod)
    return mod


gate: Any = _load()
POLICY = gate.load_policy(ROOT / "licenses.toml")


def _policy(tmp_path: Path, exceptions: str = "") -> Any:
    text = (ROOT / "licenses.toml").read_text().split("[[exception]]")[0] + exceptions
    path = tmp_path / "licenses.toml"
    path.write_text(text)
    return gate.load_policy(path)


EXC = """
[[exception]]
name = "pathspec"
scope = "dev"
license = "MPL-2.0"
reason = "file-level copyleft, dev tool only, not distributed"
"""


@pytest.mark.parametrize(
    "expr",
    [
        "AGPL-3.0-only",
        "GPL-3.0",
        "LGPL-3.0-or-later",
        "GNU Lesser General Public License v3 (LGPLv3)",
        "GNU General Public License v2",
        "SSPL-1.0",
        "BUSL-1.1",
        "Elastic-2.0",
        "CC-BY-NC-4.0",
        "CC BY-NC-SA 3.0",
        "(MIT OR Apache-2.0) AND LGPL-3.0",
        "MIT AND GPL-3.0",
        "GPL-2.0 or later",  # lower-case `or` is not an SPDX operator: never read as an alternative
    ],
)
def test_deny(expr: str) -> None:
    assert gate.classify(expr, POLICY) == "deny"


@pytest.mark.parametrize(
    "expr",
    [
        "BSL-1.0",  # Boost: permissive, must not be caught by a bare BSL token
        "CC-BY-4.0",
        "MIT",
        "Apache-2.0",
        "BSD-3-Clause",
        "ISC",
        "0BSD",
        "CC0-1.0",
        "PSF-2.0",
        "MIT AND PSF-2.0",
        "MIT; MIT License",
        "Apache-2.0 OR BSD-3-Clause",
    ],
)
def test_near_miss_ok(expr: str) -> None:
    assert gate.classify(expr, POLICY) == "ok"


@pytest.mark.parametrize("expr", ["MPL-2.0", "", "  ", "UNKNOWN", "EPL-2.0", "CDDL-1.0"])
def test_review(expr: str) -> None:
    assert gate.classify(expr, POLICY) == "review"


@pytest.mark.parametrize(
    "expr",
    [
        "SEE LICENSE IN LICENSE.md",
        "Commercial",
        "Freeware",
        "CC-BY-SA-4.0",
        "CC-BY-SA-3.0",
        "EUPL-1.2",
        "OSL-3.0",
        "FSL-1.1-MIT",
        "Sustainable Use License",
        "Hippocratic",
        "MIT AND Commercial",
        "Commercial OR Freeware",
    ],
)
def test_unrecognised_licences_are_not_ok(expr: str) -> None:
    """The gate is an allowlist: a string it has never seen needs a human."""
    assert gate.classify(expr, POLICY) == "review"


@pytest.mark.parametrize(
    "expr",
    [
        "mit",
        "Apache-2.0 WITH LLVM-exception",
        "MIT License",
        "Python-2.0",
        "BlueOak-1.0.0",
        "(MIT OR CC0-1.0)",
    ],
)
def test_allowlist_is_case_insensitive_and_ignores_with_clauses(expr: str) -> None:
    assert gate.classify(expr, POLICY) == "ok"


def test_unknown_licence_in_a_package_fails_the_gate() -> None:
    report = gate.evaluate([gate.Pkg("x", "1", "SEE LICENSE IN LICENSE.md", "runtime")], POLICY)
    assert not report.ok and "REVIEW x" in report.text


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("GPL-2.0 OR MIT", "ok"),
        ("MIT OR GPL-2.0", "ok"),
        ("MPL-2.0 OR Apache-2.0", "ok"),
        ("GPL-2.0 OR LGPL-3.0", "deny"),
        ("(MIT OR Apache-2.0) AND LGPL-3.0", "deny"),
        ("MIT AND MPL-2.0", "review"),
    ],
)
def test_or_and_semantics(expr: str, want: str) -> None:
    assert gate.classify(expr, POLICY) == want


def test_exception_scoped(tmp_path: Path) -> None:
    policy = _policy(tmp_path, EXC)
    dev = gate.Pkg("pathspec", "1.1.1", "MPL-2.0", "dev")
    ok = gate.evaluate([dev, gate.Pkg("pytest", "9", "MIT", "dev")], policy)
    assert ok.ok
    assert "Exceptions applied:" in ok.text
    assert "pathspec" in ok.text and "dev tool only" in ok.text

    runtime = gate.evaluate([gate.Pkg("pathspec", "1.1.1", "MPL-2.0", "runtime")], policy)
    assert not runtime.ok

    other_licence = gate.evaluate(
        [gate.Pkg("pathspec", "1.1.1", "Mozilla Public License 2.0 (MPL 2.0)", "dev")], policy
    )
    assert not other_licence.ok

    other_name = gate.evaluate([gate.Pkg("certifi", "1", "MPL-2.0", "dev")], policy)
    assert not other_name.ok


def test_exception_name_glob_and_duplicates(tmp_path: Path) -> None:
    policy = _policy(tmp_path, EXC.replace('"pathspec"', '"light*"'))
    pkgs = [gate.Pkg(n, "1", "MPL-2.0", "dev") for n in ("lightningcss", "lightningcss-x64")] * 2
    pkgs.append(gate.Pkg("other", "1", "MPL-2.0", "dev"))
    report = gate.evaluate(pkgs, policy)
    assert not report.ok  # `other` is not covered
    assert report.text.count("REVIEW") == 1
    assert report.text.count("lightningcss-x64") == 1  # identical findings listed once


def test_deny_never_excepted_at_evaluate(tmp_path: Path) -> None:
    policy = _policy(tmp_path, EXC)
    report = gate.evaluate([gate.Pkg("pathspec", "1", "GPL-3.0", "dev")], policy)
    assert not report.ok
    assert "DENY" in report.text


@pytest.mark.parametrize(
    ("block", "message"),
    [
        (EXC.replace('"dev"', '"runtime"'), "D-7"),
        (EXC.replace('"MPL-2.0"', '"GPL-3.0"'), "deny-class"),
        (EXC.replace('"MPL-2.0"', '"AGPL-3.0-only"').replace('"dev"', '"build"'), "deny-class"),
        (EXC.replace("file-level copyleft, dev tool only, not distributed", ""), "reason"),
        (EXC.replace('"dev"', '"prod"'), "D-7"),
    ],
)
def test_policy_guards(tmp_path: Path, block: str, message: str) -> None:
    with pytest.raises(SystemExit) as err:
        _policy(tmp_path, block)
    assert message in str(err.value)


def test_vacuous_scan_fails() -> None:
    report = gate.evaluate([], POLICY)
    assert not report.ok
    assert "no packages scanned" in report.text


def test_findings_sorted_by_name() -> None:
    pkgs = [
        gate.Pkg("zeta", "1", "GPL-3.0", "dev"),
        gate.Pkg("alpha", "1", "AGPL-3.0", "dev"),
        gate.Pkg("mid", "1", "MIT", "dev"),
    ]
    report = gate.evaluate(pkgs, POLICY)
    names = [line.split()[1] for line in report.text.splitlines() if line.startswith("DENY")]
    assert names == ["alpha", "zeta"]


def test_npm_collect_from_lock_dict() -> None:
    lock = {
        "packages": {
            "": {"name": "root", "license": "UNLICENSED"},
            "node_modules/a": {"version": "1.0.0", "license": "MIT"},
            "node_modules/@a/b/node_modules/c": {"version": "2.0.0", "license": "ISC", "dev": True},
            "node_modules/d": {"version": "3.0.0", "license": "MIT", "devOptional": True},
            "node_modules/lnk": {"resolved": "node_modules/a/stubs/lnk", "link": True},
            "node_modules/a/stubs/lnk": {"optional": True},  # npm's record of a link target
            "stubs/sharp": {"version": "0.0.0", "license": "UNLICENSED"},
            "node_modules/nolic": {"version": "1.0.0"},
            "node_modules/@s/pkg": {"version": "1.0.0", "license": "Apache-2.0"},
        }
    }
    pkgs = {p.name: p for p in gate.npm_packages(lock, None)}
    assert set(pkgs) == {"a", "c", "d", "nolic", "@s/pkg"}
    assert pkgs["a"].scope == "runtime"
    assert pkgs["c"].scope == "build" and pkgs["c"].version == "2.0.0"
    assert pkgs["d"].scope == "build"
    assert pkgs["nolic"].license == "UNKNOWN"


def test_npm_license_falls_back_to_installed_package_json(tmp_path: Path) -> None:
    installed = tmp_path / "node_modules" / "x"
    installed.mkdir(parents=True)
    (installed / "package.json").write_text('{"name": "x", "license": "BSD-3-Clause"}')
    lock = {"packages": {"node_modules/x": {"version": "1.0.0"}}}
    (pkg,) = gate.npm_packages(lock, tmp_path)
    assert pkg.license == "BSD-3-Clause"


def _meta(*headers: str) -> Any:
    return message_from_string("\n".join(headers) + "\n\nbody")


def test_python_meta_expression_wins() -> None:
    meta = _meta("License-Expression: MIT", "License: something else")
    assert gate.python_license(meta) == "MIT"


def test_python_meta_single_line_license_header() -> None:
    assert gate.python_license(_meta("License: BSD-3-Clause")) == "BSD-3-Clause"


def test_python_meta_multiline_falls_back_to_classifiers() -> None:
    meta = _meta(
        "License: Permission is hereby granted,\n free of charge, to any person",
        "Classifier: License :: OSI Approved :: MIT License",
        "Classifier: License :: OSI Approved :: Apache Software License",
        "Classifier: Programming Language :: Python :: 3",
    )
    assert gate.python_license(meta) == "MIT License OR Apache Software License"


def test_python_meta_long_license_header_falls_back() -> None:
    meta = _meta("License: " + "x" * 130, "Classifier: License :: OSI Approved :: BSD License")
    assert gate.python_license(meta) == "BSD License"


def test_python_meta_nothing_is_unknown() -> None:
    assert gate.python_license(_meta("Name: p")) == "UNKNOWN"
    assert gate.python_license(_meta("License: UNKNOWN")) == "UNKNOWN"


def test_npm_build_only_directory(tmp_path: Path) -> None:
    lock = {"packages": {"node_modules/a": {"version": "1", "license": "MIT"}}}
    (tmp_path / "package-lock.json").write_text(json.dumps(lock))
    assert [p.scope for p in gate.collect_npm(tmp_path)] == ["runtime"]
    assert [p.scope for p in gate.collect_npm(tmp_path, build_only=True)] == ["build"]


def test_real_policy_declares_docs_build_only() -> None:
    assert "docs" in POLICY.npm_build_only
