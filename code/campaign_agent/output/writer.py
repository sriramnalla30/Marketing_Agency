"""Writes output.csv whole or not at all."""
from __future__ import annotations

import csv
import os
import tempfile
from pathlib import Path

from evaluation.contract import HEADER


def write_output(path: Path, rows) -> None:
    """UTF-8, LF, no byte-order mark. A failure leaves the old file as it was."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow({key: _lf(value) for key, value in row.items()})
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _lf(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")
