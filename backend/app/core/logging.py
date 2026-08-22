import json
import logging
from logging.config import dictConfig
from typing import Any

# Anything whose key looks like one of these never reaches a log line.
_SECRET_HINTS = ("key", "token", "secret", "password", "authorization", "cookie")
_STANDARD = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName"}


def _redact(key: str, value: Any) -> Any:
    return "[redacted]" if any(hint in key.lower() for hint in _SECRET_HINTS) else value


class JsonFormatter(logging.Formatter):
    """Structured lines to stdout. Containers collect stdout; log files are a
    rotation and permissions problem you do not have to own."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Whatever was passed as logging extra={...}, redacted.
        payload |= {
            key: _redact(key, value)
            for key, value in record.__dict__.items()
            if key not in _STANDARD
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(debug: bool = False) -> None:
    dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {"json": {"()": JsonFormatter}},
            "handlers": {
                "stdout": {"class": "logging.StreamHandler", "formatter": "json"},
            },
            "root": {"handlers": ["stdout"], "level": "DEBUG" if debug else "INFO"},
        }
    )
