"""The agent's prompts, code/prompts/<name>.v<N>.txt. Kept apart from the planner's so its trace does not change."""
from __future__ import annotations

from ..config import CODE_DIR

VERSIONS = {"agent": 6, "composer": 4, "rewrite": 1, "absence": 3, "absence_rewrite": 1, "inspect": 1,
            "catalog_match": 1}


def load(name: str) -> tuple[str, str]:
    version = f"{name}.v{VERSIONS[name]}"
    return (CODE_DIR / "prompts" / f"{version}.txt").read_text(encoding="utf-8"), version
