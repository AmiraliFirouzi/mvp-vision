"""Application logging: rotating UTF-8 file output with secret redaction.

Logging is configured explicitly by the dashboard (``configure_logging``) so
library use in tests and scripts stays free of disk side effects. Secrets that
are registered at runtime (``register_secret``) plus common key/token shapes are
masked in every formatted record, including exception tracebacks.
"""

from __future__ import annotations

import logging
import re
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "fraudguard.log"
LOGGER_NAME = "fraudguard"
_MAX_BYTES = 1_000_000
_BACKUP_COUNT = 3
_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
_HANDLER_FLAG = "_fraudguard_file_handler"

_GOOGLE_KEY_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")
_SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]+")
_KEY_ASSIGN_RE = re.compile(
    r"(?i)(api[_-]?key[\"']?\s*[:=]\s*[\"']?)[^\s,;\"'}]+"
)
_SECRETS: set[str] = set()
_LOCK = threading.Lock()


def register_secret(value: str | None) -> None:
    """Remember a runtime secret so the log formatter masks any occurrence of it."""
    if value is None:
        return
    stripped = value.strip()
    if len(stripped) >= 4:
        with _LOCK:
            _SECRETS.add(stripped)


def redact_secrets(text: str) -> str:
    with _LOCK:
        secrets = sorted(_SECRETS, key=len, reverse=True)
    for secret in secrets:
        text = text.replace(secret, "***")
    text = _GOOGLE_KEY_RE.sub("***", text)
    text = _SK_KEY_RE.sub("***", text)
    text = _BEARER_RE.sub("Bearer ***", text)
    return _KEY_ASSIGN_RE.sub(r"\1***", text)


class RedactingFormatter(logging.Formatter):
    """Format a record and mask secrets in the final text (message + traceback)."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(super().format(record))


def configure_logging(log_dir: Path | str = Path("logs"), *, level: str = "INFO") -> Path:
    """Attach one rotating file handler to the ``fraudguard`` logger; return the file path.

    Repeated calls (for example Streamlit reruns) replace the previous handler instead of
    stacking duplicates.
    """
    directory = Path(log_dir)
    directory.mkdir(parents=True, exist_ok=True)
    log_path = (directory / LOG_FILE_NAME).resolve()

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_FLAG, False):
            logger.removeHandler(handler)
            handler.close()

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_COUNT,
        encoding="utf-8",
        delay=False,
    )
    setattr(file_handler, _HANDLER_FLAG, True)
    file_handler.setFormatter(RedactingFormatter(_FORMAT))
    logger.addHandler(file_handler)
    return log_path


def read_log_tail(
    path: Path | str, *, max_lines: int = 100, max_bytes: int = 32_768
) -> str:
    """Return the last ``max_lines`` lines of a UTF-8 log file (or an empty string)."""
    log_path = Path(path)
    if not log_path.is_file() or max_lines <= 0:
        return ""
    with log_path.open("rb") as handle:
        handle.seek(0, 2)
        size = handle.tell()
        handle.seek(max(0, size - max_bytes))
        data = handle.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]
    return "\n".join(lines[-max_lines:])
