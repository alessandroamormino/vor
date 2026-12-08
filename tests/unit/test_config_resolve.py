from typing import Any

import pytest

from vor.core.config.registry import REGISTRY, Setting
from vor.core.config.resolve import ConfigError, env_layer, load_profile, resolve

KEY = "search.results_per_page"


def _resolve(**layers: dict[str, Any]) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"profile": {}, "env": {}, "org": {}, "space": {}} | layers
    return resolve("standard", **kwargs, space_slug="legal" if kwargs["space"] else None)


def test_precedence_and_source_names_the_winning_layer() -> None:
    layers: dict[str, dict[str, Any]] = {
        "profile": {KEY: 2},
        "env": {KEY: "3"},
        "org": {KEY: 4},
        "space": {KEY: 5},
    }
    got = _resolve(**layers)[KEY]
    assert (got.value, got.source) == (5, "space:legal")
    del layers["space"]
    got = _resolve(**layers)[KEY]
    assert (got.value, got.source) == (4, "org")
    del layers["org"]
    got = _resolve(**layers)[KEY]
    assert (got.value, got.source) == (3, "env")
    del layers["env"]
    got = _resolve(**layers)[KEY]
    assert (got.value, got.source) == (2, "profile:standard")


def test_equal_value_in_a_higher_layer_still_wins_the_source() -> None:
    got = _resolve(profile={KEY: 7}, org={KEY: 7})[KEY]
    assert (got.value, got.source) == (7, "org")


def test_unset_key_resolves_to_registry_default() -> None:
    got = _resolve()[KEY]
    assert (got.value, got.source) == (REGISTRY[KEY].default, "default")


def test_empty_org_and_space_leave_profile_untouched() -> None:
    profile = {"jobs.concurrency": 2, KEY: 9}
    assert _resolve(profile=profile, org={}, space={}) == _resolve(profile=profile)


def test_space_cannot_override_jobs() -> None:
    with pytest.raises(ConfigError) as err:
        _resolve(space={"jobs.concurrency": 4})
    assert "jobs.concurrency" in str(err.value)
    assert "space" in str(err.value)


@pytest.mark.parametrize("layer", ["profile", "env", "org", "space"])
def test_unknown_key_is_rejected_naming_key_and_layer(layer: str) -> None:
    with pytest.raises(ConfigError) as err:
        _resolve(**{layer: {"jobs.concurency": 1}})
    assert "jobs.concurency" in str(err.value)
    assert layer in str(err.value)


def test_types_are_validated_per_layer() -> None:
    with pytest.raises(ConfigError) as err:
        _resolve(env={"jobs.concurrency": "many"})
    assert "jobs.concurrency" in str(err.value)
    assert "env" in str(err.value)
    got = _resolve(env={"jobs.concurrency": "4", "modules.ocr.enabled": "true"})
    assert got["jobs.concurrency"].value == 4
    assert got["modules.ocr.enabled"].value is True


def test_secret_value_is_redacted_inside_resolve() -> None:
    registry = {"x.token": Setting("x.token", str, "", layers=frozenset({"env"}), secret=True)}
    got = resolve("lite", {}, {"x.token": "s3cr3t"}, {}, {}, registry=registry)
    assert (got["x.token"].value, got["x.token"].source) == ("***", "env")
    assert "s3cr3t" not in repr(got)


def test_secret_value_never_reaches_an_error_message() -> None:
    registry = {"x.pin": Setting("x.pin", int, 0, layers=frozenset({"env"}), secret=True)}
    with pytest.raises(ConfigError) as err:
        resolve("lite", {}, {"x.pin": "s3cr3t"}, {}, {}, registry=registry)
    assert "s3cr3t" not in str(err.value)


def test_output_is_sorted_by_key() -> None:
    keys = list(_resolve())
    assert keys == sorted(keys)


@pytest.mark.parametrize("name", ["lite", "standard", "pro", "enterprise"])
def test_each_profile_loads_with_registered_keys_only(name: str) -> None:
    profile = load_profile(name)
    assert set(profile) <= set(REGISTRY)
    assert resolve(name, profile, {}, {}, {}).keys() == REGISTRY.keys()


def test_profiles_scale_with_the_tier() -> None:
    assert load_profile("lite")["jobs.concurrency"] == 1
    assert load_profile("enterprise")["jobs.concurrency"] > load_profile("lite")["jobs.concurrency"]


def test_unknown_profile_is_a_config_error() -> None:
    with pytest.raises(ConfigError):
        load_profile("nope")


def test_env_mapping() -> None:
    environ = {"VOR_JOBS__CONCURRENCY": "2", "VOR_DATABASE_URL": "x", "PATH": "y"}
    assert env_layer(environ) == {"jobs.concurrency": "2"}
    with pytest.raises(ConfigError) as err:
        env_layer({"VOR_NOPE__X": "1"})
    assert "VOR_NOPE__X" in str(err.value)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("jobs.concurrency", 0),
        ("jobs.concurrency", -1),
        ("jobs.concurrency", 65),
        ("jobs.lease_seconds", 0),
        ("jobs.lease_seconds", 2),
        ("jobs.poll_seconds", 0),
        ("jobs.poll_seconds", -1.5),
    ],
)
def test_job_settings_reject_values_that_break_the_worker(key: str, bad: Any) -> None:
    with pytest.raises(ConfigError) as err:
        _resolve(org={key: bad})
    assert key in str(err.value)
