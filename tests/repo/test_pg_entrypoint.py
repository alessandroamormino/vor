import os
import subprocess
from pathlib import Path

import pytest

from tests.conftest import ROOT

SCRIPT = ROOT / "postgres" / "vor-entrypoint.sh"


def _args(tmp_path: Path, *argv: str) -> list[str]:
    """Run the entrypoint with a stub docker-entrypoint.sh that prints one argument per line."""
    stub = tmp_path / "docker-entrypoint.sh"
    stub.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done\n')
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    out = subprocess.run(
        ["sh", str(SCRIPT), *argv], env=env, capture_output=True, text=True, check=True
    ).stdout
    return out.splitlines()


def _preload(args: list[str]) -> str:
    """The effective value: PostgreSQL applies the last occurrence."""
    value = ""
    for i, a in enumerate(args):
        for prefix in ("-cshared_preload_libraries=", "--shared_preload_libraries="):
            if a.startswith(prefix):
                value = a[len(prefix) :]
        if a.startswith("shared_preload_libraries=") and args[i - 1] == "-c":
            value = a.split("=", 1)[1]
    return value


def test_flag_is_injected_when_the_caller_sets_none(tmp_path: Path) -> None:
    args = _args(tmp_path, "postgres", "-c", "max_connections=50")
    assert args[0] == "postgres" and "max_connections=50" in args
    assert _preload(args) == "pg_textsearch"


@pytest.mark.parametrize(
    "override",
    [
        ["-c", "shared_preload_libraries=pg_stat_statements"],
        ["-cshared_preload_libraries=pg_stat_statements"],
        ["--shared_preload_libraries=pg_stat_statements"],
    ],
)
def test_a_caller_supplied_value_is_merged_not_replaced(
    tmp_path: Path, override: list[str]
) -> None:
    assert _preload(_args(tmp_path, "postgres", *override)) == "pg_textsearch,pg_stat_statements"


def test_an_existing_pg_textsearch_is_not_duplicated(tmp_path: Path) -> None:
    args = _args(tmp_path, "postgres", "-c", "shared_preload_libraries=pg_textsearch,auto_explain")
    assert _preload(args) == "pg_textsearch,auto_explain"


def test_other_commands_pass_through(tmp_path: Path) -> None:
    assert _args(tmp_path, "pg_dump", "-c", "x") == ["pg_dump", "-c", "x"]
