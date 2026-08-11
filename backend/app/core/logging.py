"""Structured logging with automatic secret masking.

Every log record passes through SecretMaskingFilter, which redacts anything
that looks like a token, key, password, or matches a known secret value.
This satisfies: "Mask secrets in logs and UI" and
"Never expose internal AI reasoning or secrets."
"""
import logging
import re
import sys

from app.core.config import settings

# Patterns that indicate a secret-bearing key=value or assignment.
_SECRET_PATTERNS = [
    re.compile(r"(?i)(authorization:\s*bearer\s+)([A-Za-z0-9._\-]+)"),
    re.compile(r"(?i)(token['\"]?\s*[:=]\s*['\"]?)([A-Za-z0-9._\-]{8,})"),
    re.compile(r"(?i)(secret['\"]?\s*[:=]\s*['\"]?)([A-Za-z0-9._\-]{8,})"),
    re.compile(r"(?i)(password['\"]?\s*[:=]\s*['\"]?)([^\s'\"]{4,})"),
    re.compile(r"(?i)(api[_-]?key['\"]?\s*[:=]\s*['\"]?)([A-Za-z0-9._\-]{8,})"),
    re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,})\b"),  # GitHub tokens
    re.compile(r"\b(glpat-[A-Za-z0-9._\-]{20,})\b"),  # GitLab PAT
    re.compile(r"\b(sk-ant-[A-Za-z0-9._\-]{20,})\b"),  # Anthropic keys
]


def _known_secret_values():
    vals = [
        settings.github_token,
        settings.gitlab_token,
        settings.bitbucket_token,
        settings.webhook_secret,
        settings.anthropic_api_key,
        settings.secret_key,
    ]
    return [v for v in vals if v and len(v) >= 6 and v != "change-me-in-env"]


def mask_secrets(text: str) -> str:
    if not text:
        return text
    for pat in _SECRET_PATTERNS:
        text = pat.sub(lambda m: m.group(1) + "***REDACTED***", text)
    for val in _known_secret_values():
        text = text.replace(val, "***REDACTED***")
    return text


class SecretMaskingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = mask_secrets(record.msg)
            if record.args:
                record.args = tuple(
                    mask_secrets(a) if isinstance(a, str) else a for a in record.args
                )
        except Exception:
            pass
        return True


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    handler.addFilter(SecretMaskingFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
