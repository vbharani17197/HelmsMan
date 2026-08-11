"""Monitoring.

Performs health checks against deployed services and reports status. Used by
the rollback engine to decide on automatic rollback.
"""
import time

import httpx

from app.core.logging import get_logger

logger = get_logger("monitoring")


def http_health_check(
    host: str, port: int, path: str = "/", timeout_s: int = 60, interval_s: int = 3
) -> bool:
    """Poll an HTTP endpoint until it responds 2xx/3xx or the timeout elapses."""
    url = f"http://{host}:{port}{path}"
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=5)
            if r.status_code < 400:
                logger.info("Health check passed: %s (%s)", url, r.status_code)
                return True
            last_err = f"status {r.status_code}"
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
        time.sleep(interval_s)
    logger.warning("Health check failed for %s: %s", url, last_err)
    return False
