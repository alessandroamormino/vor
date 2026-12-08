"""Licence gate for the uv environment and npm lockfiles (FND-03, ADR 0004).

stdlib only. Usage:
    uv run python tools/license_gate.py python
    uv run python tools/license_gate.py npm web clients/ts docs
Exit 0 when every package passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from email.message import Message
from importlib import metadata
from pathlib import Path
from typing import Literal

Verdict = Literal["ok", "review", "deny"]
ROOT = Path(__file__).resolve().parents[1]
_RANK: dict[Verdict, int] = {"ok": 0, "review": 1, "deny": 2}


@dataclass(frozen=True)
class Pkg:
    name: str
    version: str
    license: str
    scope: str  # runtime | dev | build


@dataclass(frozen=True)
class Exc:
    name: str
    scope: str
    license: str
    reason: str


@dataclass(frozen=True)
class Policy:
    deny: tuple[re.Pattern[str], ...]
    review: tuple[re.Pattern[str], ...]
    allow: frozenset[str]  # normalised names, see _key
    exceptions: tuple[Exc, ...]
    npm_build_only: tuple[str, ...] = ()


@dataclass(frozen=True)
class Report:
    ok: bool
    text: str


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()  # PEP 503


def _key(name: str) -> str:
    """Allowlist key: case-folded, one space between words, no `WITH <exception>` clause."""
    return re.sub(r"\s+with\s+.*$", "", " ".join(name.split()), flags=re.IGNORECASE).lower()


def classify(expr: str, policy: Policy) -> Verdict:
    """deny/review/ok for a licence expression. Only allowlisted licences are ok.

    AND segments (`;` or AND) must all pass: the worst wins. Inside a segment `OR` alternatives
    (upper case, as in SPDX) are a free choice: the best wins. Parentheses are flattened, which is
    fail-closed for nested forms such as `(A AND B) OR C`.
    """
    flat = expr.replace("(", " ").replace(")", " ")
    segments = [s for s in re.split(r";|\s+AND\s+", flat, flags=re.IGNORECASE) if s.strip()]
    if not segments:
        return "review"  # empty licence
    worst: Verdict = "ok"
    for segment in segments:
        alts = [a.strip() for a in segment.split(" OR ") if a.strip()]
        best: Verdict = min(
            (_alt(a, policy) for a in alts), key=_RANK.__getitem__, default="review"
        )
        if _RANK[best] > _RANK[worst]:
            worst = best
    return worst


def _alt(alt: str, policy: Policy) -> Verdict:
    if any(p.search(alt) for p in policy.deny):
        return "deny"
    if any(p.search(alt) for p in policy.review):
        return "review"
    # Allowlist: anything not recognised as permissive needs a human (fails unless excepted).
    return "ok" if _key(alt) in policy.allow else "review"


def load_policy(path: Path) -> Policy:
    data = tomllib.loads(path.read_text())
    section = data.get("policy", {})
    policy = Policy(
        deny=tuple(re.compile(p, re.IGNORECASE) for p in section.get("deny", [])),
        review=tuple(re.compile(p, re.IGNORECASE) for p in section.get("review", [])),
        allow=frozenset(_key(str(n)) for n in section.get("allow", [])),
        exceptions=(),
    )
    excs: list[Exc] = []
    for raw in data.get("exception", []):
        exc = Exc(
            name=str(raw.get("name", "")),
            scope=str(raw.get("scope", "")),
            license=str(raw.get("license", "")),
            reason=str(raw.get("reason", "")).strip(),
        )
        if exc.scope not in ("dev", "build"):
            raise SystemExit(
                f"exception {exc.name!r}: scope {exc.scope!r} is not allowed; only dev or build "
                "(a runtime exception needs a new owner decision, D-7)"
            )
        if classify(exc.license, policy) == "deny":
            raise SystemExit(
                f"exception {exc.name!r}: deny-class licences cannot be excepted ({exc.license!r})"
            )
        if not exc.reason:
            raise SystemExit(f"exception {exc.name!r}: a reason is required")
        excs.append(exc)
    build_only = tuple(str(d) for d in data.get("npm", {}).get("build_only", []))
    return Policy(policy.deny, policy.review, policy.allow, tuple(excs), build_only)


def evaluate(pkgs: list[Pkg], policy: Policy) -> Report:
    pkgs = sorted(set(pkgs), key=lambda p: (_norm(p.name), p.version, p.scope))
    if not pkgs:
        return Report(False, "FAIL: no packages scanned")
    failures: list[str] = []
    excepted: list[tuple[Pkg, Exc]] = []
    for pkg in pkgs:
        verdict = classify(pkg.license, policy)
        if verdict == "ok":
            continue
        match = next(
            (
                e
                for e in policy.exceptions
                if verdict == "review"
                and fnmatch.fnmatchcase(_norm(pkg.name), _norm(e.name))
                and e.scope == pkg.scope
                and e.license == pkg.license
            ),
            None,
        )
        if match is not None:
            excepted.append((pkg, match))
        else:
            failures.append(
                f"{verdict.upper()} {pkg.name} {pkg.version} [{pkg.scope}] {pkg.license!r}"
            )
    lines = failures + [f"scanned {len(pkgs)} packages"]
    if excepted:
        lines.append("Exceptions applied:")
        lines += [
            f"  {p.name} {p.version} [{p.scope}] {p.license!r}: {e.reason}" for p, e in excepted
        ]
    return Report(not failures, "\n".join(lines))


def python_license(meta: Message) -> str:
    expr = (meta.get("License-Expression") or "").strip()
    if expr:
        return expr
    header = (meta.get("License") or "").strip()
    if header and header != "UNKNOWN" and "\n" not in header and len(header) <= 120:
        return header
    names: list[str] = []
    for classifier in meta.get_all("Classifier") or []:
        parts = [p.strip() for p in classifier.split("::")]
        if parts[0] == "License" and len(parts) > 1 and parts[-1] != "OSI Approved":
            names.append(parts[-1])
    return " OR ".join(names) if names else "UNKNOWN"


def collect_python() -> list[Pkg]:
    out = subprocess.run(
        ["uv", "export", "--frozen", "--no-dev", "--no-hashes", "--no-emit-project",
         "--format", "requirements-txt", "-q"],
        check=True, capture_output=True, text=True, cwd=ROOT,
    ).stdout  # fmt: skip
    runtime = {_norm(m.group(1)) for m in re.finditer(r"^([A-Za-z0-9_.-]+)==", out, re.MULTILINE)}
    pkgs: list[Pkg] = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if not name or _norm(name) == "vor":  # own code is exempt (D-1)
            continue
        scope = "runtime" if _norm(name) in runtime else "dev"
        pkgs.append(Pkg(name, dist.version, python_license(dist.metadata), scope))  # type: ignore[arg-type]
    return pkgs


def _lock_license(entry: dict[str, object], installed: Path | None) -> str:
    raw = entry.get("license")
    if raw is None and installed is not None and installed.is_file():
        raw = json.loads(installed.read_text()).get("license")
    if isinstance(raw, dict):
        raw = raw.get("type")
    if isinstance(raw, list):
        raw = " OR ".join(str(x.get("type", x)) if isinstance(x, dict) else str(x) for x in raw)
    return str(raw).strip() if raw else "UNKNOWN"


def npm_packages(lock: dict[str, dict[str, dict[str, object]]], base: Path | None) -> list[Pkg]:
    packages = lock.get("packages", {})
    link_targets = {str(e.get("resolved")) for e in packages.values() if e.get("link")}
    pkgs: list[Pkg] = []
    for key, entry in packages.items():
        if (
            key == ""
            or entry.get("link")
            or key in link_targets
            or not key.startswith("node_modules/")
        ):
            continue  # own root package (D-1), links, their targets and local stubs
        installed = base / key / "package.json" if base is not None else None
        scope = "build" if entry.get("dev") or entry.get("devOptional") else "runtime"
        pkgs.append(
            Pkg(
                key.rsplit("node_modules/", 1)[1],
                str(entry.get("version", "")),
                _lock_license(entry, installed),
                scope,
            )
        )
    return pkgs


def collect_npm(directory: Path, build_only: bool = False) -> list[Pkg]:
    lock = json.loads((directory / "package-lock.json").read_text())
    pkgs = npm_packages(lock, directory)
    return [Pkg(p.name, p.version, p.license, "build") for p in pkgs] if build_only else pkgs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, default=ROOT / "licenses.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("python")
    npm = sub.add_parser("npm")
    npm.add_argument("dirs", nargs="+", type=Path)
    args = parser.parse_args(argv)
    policy = load_policy(args.policy)
    if args.cmd == "python":
        pkgs = collect_python()
    else:
        pkgs = [
            p
            for d in args.dirs
            for p in collect_npm(ROOT / d, d.as_posix().rstrip("/") in policy.npm_build_only)
        ]
    report = evaluate(pkgs, policy)
    print(report.text)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
