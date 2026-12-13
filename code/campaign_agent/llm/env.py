"""The settings the model layer needs, read from code/.env and the environment. Only these names are read."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from ..config import CODE_DIR

NAMES = (
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "LLM_MODEL_TEXT", "LLM_MODEL_VISION", "LLM_MODEL_ESCALATE",
    "LLM_MAX_CONCURRENCY", "LLM_TIMEOUT_S", "LLM_TEMPERATURE", "PRICE_INPUT_PER_1M_USD", "PRICE_OUTPUT_PER_1M_USD",
)


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    model_text: str
    model_vision: str
    model_escalate: str
    max_concurrency: int
    timeout_s: float
    temperature: float
    price_input: float | None
    price_output: float | None

    def __repr__(self) -> str:  # the key must never reach a log or a traceback
        return (f"Settings(api_key={'***' if self.api_key else 'unset'}, base_url={self.base_url!r}, "
                f"model_text={self.model_text!r}, model_vision={self.model_vision!r}, "
                f"model_escalate={self.model_escalate!r}, max_concurrency={self.max_concurrency})")


def _read_env_file(path: Path | None) -> dict:
    if path is None or not Path(path).is_file():
        return {}
    values = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.removeprefix("export ").partition("=")
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1].strip()
        if name in NAMES and value:
            values[name] = value
    return values


def load_settings(env_file: Path | None = CODE_DIR / ".env", environ: Mapping[str, str] | None = None) -> Settings:
    """The file wins over the environment, so a key set for another service is not sent to this one."""
    environ = os.environ if environ is None else environ
    values = {name: environ[name].strip() for name in NAMES if (environ.get(name) or "").strip()}
    values.update(_read_env_file(env_file))

    def number(name, default, kind=float):
        if name not in values:
            return default
        try:
            return kind(values[name])
        except ValueError:
            raise ValueError(f"{name} is not a number") from None

    text = values.get("LLM_MODEL_TEXT", "")
    return Settings(
        api_key=values.get("OPENAI_API_KEY", ""),
        base_url=values.get("OPENAI_BASE_URL", ""),
        model_text=text,
        model_vision=values.get("LLM_MODEL_VISION", text),
        model_escalate=values.get("LLM_MODEL_ESCALATE", text),
        max_concurrency=max(1, number("LLM_MAX_CONCURRENCY", 6, int)),
        timeout_s=number("LLM_TIMEOUT_S", 60.0),
        temperature=number("LLM_TEMPERATURE", 0.0),
        price_input=number("PRICE_INPUT_PER_1M_USD", None),
        price_output=number("PRICE_OUTPUT_PER_1M_USD", None),
    )


def require_live(settings: Settings) -> None:
    missing = [name for name, value in (("OPENAI_API_KEY", settings.api_key), ("OPENAI_BASE_URL", settings.base_url),
                                        ("LLM_MODEL_TEXT", settings.model_text)) if not value]
    if missing:
        raise ConfigError(f"set {', '.join(missing)} in code/.env or the environment, or run with --dry-run")
