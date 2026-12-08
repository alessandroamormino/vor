from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import Field

# Precedence low -> high. Deployment settings (database URL, bind, profile name) live in
# vor.core.settings.Settings and are deliberately not registry keys.
Layer = Literal["default", "profile", "env", "org", "space"]


@dataclass(frozen=True)
class Setting:
    key: str
    type: Any
    default: Any
    layers: frozenset[Layer]
    secret: bool = False
    help: str = ""


_OPERATIONAL: frozenset[Layer] = frozenset({"profile", "env", "org"})
_ANY: frozenset[Layer] = frozenset({"profile", "env", "org", "space"})

_SETTINGS = [
    Setting(
        "jobs.concurrency",
        Annotated[int, Field(ge=1, le=64)],
        1,
        _OPERATIONAL,
        help="Jobs a worker runs in parallel.",
    ),
    Setting(
        "jobs.lease_seconds",
        Annotated[int, Field(ge=3)],
        30,
        _OPERATIONAL,
        help="Job lease before it is reclaimed.",
    ),
    Setting(
        "jobs.poll_seconds",
        Annotated[float, Field(gt=0)],
        5.0,
        _OPERATIONAL,
        help="Worker poll interval.",
    ),
    Setting("modules.ocr.enabled", bool, False, _ANY, help="Run OCR on scanned content."),
    Setting("modules.reranker.enabled", bool, False, _ANY, help="Rerank search results."),
    Setting("modules.llm_answers.enabled", bool, False, _ANY, help="Allow on-demand LLM answers."),
    Setting(
        "privacy.external_llm",
        Literal["deny", "masked", "allow"],
        "deny",
        _ANY,
        help="Whether content may be sent to an external LLM.",
    ),
    Setting("search.results_per_page", int, 20, _ANY, help="Results per search page."),
]

REGISTRY: dict[str, Setting] = {s.key: s for s in _SETTINGS}
