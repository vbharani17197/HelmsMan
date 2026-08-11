"""Knowledge Base + Notification Service.

KnowledgeBase: a small in-memory + DB-backed store of detection heuristics and
deployment outcomes the platform can learn from over time (extension point for
embeddings / MCP retrieval later).

NotificationService: pluggable sink for deployment events. The default logs;
a webhook/Slack/email sink can be registered without changing callers.
"""
from typing import Callable, List

from app.core.logging import get_logger

logger = get_logger("notify")


class KnowledgeBase:
    """Stores reusable facts: framework->default-port, prior outcomes, etc."""

    DEFAULT_PORTS = {
        "FastAPI": 8000, "Django": 8000, "Flask": 5000,
        "Express": 3000, "Next.js": 3000, "React": 3000,
        "NestJS": 3000, "Gin": 8080,
    }

    @classmethod
    def default_port(cls, framework: str | None) -> int:
        return cls.DEFAULT_PORTS.get(framework or "", 8000)


class NotificationService:
    def __init__(self):
        self._sinks: List[Callable[[str, str], None]] = [self._log_sink]

    def register(self, sink: Callable[[str, str], None]) -> None:
        self._sinks.append(sink)

    def notify(self, level: str, message: str) -> None:
        for sink in self._sinks:
            try:
                sink(level, message)
            except Exception:  # noqa: BLE001
                logger.exception("Notification sink failed")

    @staticmethod
    def _log_sink(level: str, message: str) -> None:
        getattr(logger, level if level in ("info", "warning", "error") else "info")(
            message
        )


notifications = NotificationService()
