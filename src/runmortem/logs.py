"""One JSON object per log line, so logs can be filtered by run_id or event_id."""

import json
import logging
from datetime import UTC, datetime
from typing import Any

# Fields passed with `extra=` that are copied into the JSON line.
CONTEXT_FIELDS = (
    "event_id",
    "run_id",
    "attempt_id",
    "attempt",
    "message_id",
    "outcome",
    "delivery_attempt",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for field in CONTEXT_FIELDS:
            if hasattr(record, field):
                line[field] = getattr(record, field)
        if record.exc_info:
            line["exc"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False)


def configure(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
