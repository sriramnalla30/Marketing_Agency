"""Replies on disk, keyed by everything that shapes them, with the usage they originally cost."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path


class DiskCache:
    def __init__(self, directory: Path | str):
        self.directory = Path(directory)
        self._lock = threading.Lock()  # Windows refuses to replace a file another thread has open

    @staticmethod
    def key(model: str, prompt_version: str, messages: list, image_hashes: list, shaping: list | None = None) -> str:
        blob = json.dumps([model, prompt_version, messages, image_hashes, shaping], sort_keys=True)
        return hashlib.sha256(blob.encode("ascii")).hexdigest()

    def get(self, key: str) -> dict | None:
        try:
            with self._lock:
                text = (self.directory / f"{key}.json").read_text(encoding="utf-8")
            value = json.loads(text)
        except (OSError, ValueError):  # absent or damaged: ask the model again
            return None
        return value if isinstance(value, dict) else None

    def put(self, key: str, value: dict) -> None:
        """A reply that cannot be cached is still a reply: failing to store it is not an error."""
        temporary = None
        try:
            with self._lock:
                self.directory.mkdir(parents=True, exist_ok=True)
                handle, temporary = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
                with os.fdopen(handle, "w", encoding="utf-8") as stream:
                    json.dump(value, stream)
                os.replace(temporary, self.directory / f"{key}.json")
        except OSError:
            if temporary:
                Path(temporary).unlink(missing_ok=True)
