"""Prompt files are named <name>.v<N>.txt; the version goes into the cache key and the trace."""
from __future__ import annotations

from .config import CODE_DIR

VERSIONS = {"spec_terms": 2, "planner": 2, "repair": 1, "media_check": 3, "media_describe": 1, "media_pair": 1}


def load(name: str) -> tuple[str, str]:
    version = f"{name}.v{VERSIONS[name]}"
    return (CODE_DIR / "prompts" / f"{version}.txt").read_text(encoding="utf-8"), version
