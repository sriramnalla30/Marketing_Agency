"""One result record of the evaluator."""
from __future__ import annotations

from dataclasses import asdict, dataclass

ERROR = "error"  # breaks the contract or a client limit
WARNING = "warning"  # suspicious but allowed
INFO = "info"  # recorded for a later step
SEVERITIES = (ERROR, WARNING, INFO)


@dataclass(frozen=True)
class Finding:
    case_id: str | None  # None for a problem with the file as a whole
    check: str
    severity: str
    message: str
    refs: tuple = ()

    def to_dict(self) -> dict:
        return {**asdict(self), "refs": list(self.refs)}
