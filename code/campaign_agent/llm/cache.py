"""Replies on disk, keyed by everything that shapes them, with the usage they originally cost."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path


class DiskCache:
    def __init__(self, directory: Path | str):
        self.directory = Path(directory)

    @staticmethod
    def key(model: str, prompt_version: str, messages: list, image_hashes: list) -> str:
        blob = json.dumps([model, prompt_version, messages, image_hashes], sort_keys=True)
        return hashlib.sha256(blob.encode("ascii")).hexdigest()

    def get(self, key: str) -> dict | None:
        try:
            value = json.loads((self.directory / f"{key}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):  # absent or damaged: ask the model again
            return None
        return value if isinstance(value, dict) else None

    def put(self, key: str, value: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(value, stream)
        os.replace(temporary, self.directory / f"{key}.json")
