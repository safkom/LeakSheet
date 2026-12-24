from __future__ import annotations

import logging
import os

from leaksheet.config import COMMIT, VERSION

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s pid=%(process)d %(message)s"
_CONTROL_CHARS = {c: f"\\x{c:02x}" for c in (*range(32), 127, 0x85, 0x2028, 0x2029)}


class _OneLineFormatter(logging.Formatter):
    def formatMessage(self, record: logging.LogRecord) -> str:
        return super().formatMessage(record).translate(_CONTROL_CHARS)


_log_handler = logging.StreamHandler()
_log_handler.setFormatter(_OneLineFormatter(_LOG_FORMAT))
logging.basicConfig(handlers=[_log_handler])
logging.getLogger().setLevel((os.environ.get("LEAKSHEET_LOG_LEVEL") or "INFO").upper())
for _noisy in ("httpx", "httpcore", "uvicorn.access"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


_SECRET_ENV = ("LEAKSHEET_GOOGLE_API_KEY", "LEAKSHEET_ADMIN_TOKEN")


def _redact(value, secrets: list[str]):
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[Filtered]")
        return value
    if isinstance(value, dict):
        return {k: _redact(v, secrets) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(v, secrets) for v in value]
    return value


def _scrub_secrets(payload: dict, _hint: dict) -> dict:
    secrets = [v for name in _SECRET_ENV if len(v := os.environ.get(name, "").strip()) >= 8]
    return _redact(payload, secrets) if secrets else payload


def _sentry_options(dsn: str) -> dict:
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration
    from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber

    return {
        "dsn": dsn,
        "release": f"leaksheet-api@{VERSION}",
        "dist": COMMIT,
        "enable_logs": True,
        "traces_sample_rate": 0.0,
        "send_default_pii": False,
        "event_scrubber": EventScrubber(
            denylist=DEFAULT_DENYLIST + ["cf-connecting-ip", "true-client-ip", "x-admin-token", "x-goog-api-key"]
        ),
        "before_send": _scrub_secrets,
        "before_send_log": _scrub_secrets,
        "integrations": [
            StarletteIntegration(failed_request_status_codes=set()),
            FastApiIntegration(failed_request_status_codes=set()),
        ],
    }


if _sentry_dsn := os.environ.get("SENTRY_DSN"):
    import sentry_sdk
    from sentry_sdk.integrations.logging import ignore_logger_for_sentry_logs

    for _server_logger in ("uvicorn.error", "gunicorn.error"):
        ignore_logger_for_sentry_logs(_server_logger)
    sentry_sdk.init(**_sentry_options(_sentry_dsn))
