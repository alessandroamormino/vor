import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from typing import Any

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from vor.core.config.registry import REGISTRY, Setting
from vor.core.db import default_tenant_id

REDACTED = "***"


class ConfigError(ValueError):
    """A configuration layer holds an unknown key, a forbidden key or a badly typed value."""


@dataclass(frozen=True)
class Resolved:
    value: Any
    source: str


def _flatten(table: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in table.items():
        if isinstance(v, dict):
            out.update(_flatten(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def load_profile(name: str) -> dict[str, Any]:
    path = resources.files("vor.core.config") / "profiles" / f"{name}.toml"
    try:
        raw = path.read_bytes()
    except (FileNotFoundError, OSError) as exc:
        raise ConfigError(f"unknown profile: {name}") from exc
    return _flatten(tomllib.loads(raw.decode()))


def env_layer(environ: Mapping[str, str]) -> dict[str, str]:
    """VOR_JOBS__CONCURRENCY -> jobs.concurrency. Variables without `__` are deployment settings."""
    out: dict[str, str] = {}
    for var, value in environ.items():
        if not var.startswith("VOR_") or "__" not in var:
            continue
        key = var[len("VOR_") :].lower().replace("__", ".")
        if key not in REGISTRY:
            raise ConfigError(f"unknown setting in environment variable {var}")
        out[key] = value
    return out


def resolve(
    profile_name: str,
    profile: Mapping[str, Any],
    env: Mapping[str, Any],
    org: Mapping[str, Any],
    space: Mapping[str, Any],
    *,
    space_slug: str | None = None,
    registry: Mapping[str, Setting] = REGISTRY,
) -> dict[str, Resolved]:
    layers = (
        ("profile", f"profile:{profile_name}", profile),
        ("env", "env", env),
        ("org", "org", org),
        ("space", f"space:{space_slug}" if space_slug else "space", space),
    )
    chosen: dict[str, Resolved] = {}
    for layer, source, data in layers:
        for key, raw in data.items():
            setting = registry.get(key)
            if setting is None:
                raise ConfigError(f"{key}: unknown setting in layer {source}")
            if layer not in setting.layers:
                raise ConfigError(f"{key}: not allowed in layer {source}")
            try:
                value = TypeAdapter(setting.type).validate_python(raw)
            except ValidationError as exc:
                # error text only: never echo the input, it may be a secret
                reason = exc.errors()[0]["msg"]
                raise ConfigError(f"{key}: invalid value in layer {source}: {reason}") from exc
            chosen[key] = Resolved(REDACTED if setting.secret else value, source)
    out: dict[str, Resolved] = {}
    for key in sorted(registry):
        setting = registry[key]
        out[key] = chosen.get(key) or Resolved(
            REDACTED if setting.secret else setting.default, "default"
        )
    return out


async def load_effective_config(
    conn: AsyncConnection,
    profile_name: str,
    environ: Mapping[str, str],
    space_slug: str | None = None,
) -> dict[str, Resolved]:
    tid = await default_tenant_id(conn)
    rows = await conn.execute(
        text("SELECT key, value FROM settings WHERE tenant_id = :tid"), {"tid": tid}
    )
    org = {k: v for k, v in rows}
    space: dict[str, Any] = {}
    if space_slug is not None:
        row = (
            await conn.execute(
                text("SELECT settings FROM spaces WHERE tenant_id = :tid AND slug = :slug"),
                {"tid": tid, "slug": space_slug},
            )
        ).first()
        if row is None:
            raise ConfigError(f"unknown space: {space_slug}")
        space = row[0]
    return resolve(
        profile_name,
        load_profile(profile_name),
        env_layer(environ),
        org,
        space,
        space_slug=space_slug,
    )
