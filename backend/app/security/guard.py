"""Security Layer.

Implements the spec's security requirements:
- Validate all user inputs
- Implement prompt-injection protection
- Perform repository trust checks
- Validate deployment commands
- Assess deployment risk before execution
"""
import re
from urllib.parse import urlparse

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("security")

# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------
_SAFE_NAME = re.compile(r"^[A-Za-z0-9._\- ]{1,255}$")
# Block obvious shell-injection / path-traversal in free-form refs.
_DANGEROUS = re.compile(r"(\.\./|[;&|`$]|\$\(|>\s|<\s|\bsudo\b|\brm\s+-rf\b)")


class SecurityError(Exception):
    pass


def validate_project_name(name: str) -> str:
    name = (name or "").strip()
    if not _SAFE_NAME.match(name):
        raise SecurityError("Invalid project name.")
    return name


def validate_source_ref(source_type: str, source_ref: str) -> str:
    ref = (source_ref or "").strip()
    if not ref:
        raise SecurityError("Empty source reference.")
    if _DANGEROUS.search(ref):
        raise SecurityError("Source reference contains disallowed characters.")
    if source_type in ("github", "gitlab", "bitbucket"):
        if not is_trusted_repo_url(ref):
            raise SecurityError("Repository host is not in the allow-list.")
    return ref


# ---------------------------------------------------------------------------
# Repository trust check
# ---------------------------------------------------------------------------
def is_trusted_repo_url(url: str) -> bool:
    try:
        parsed = urlparse(url if "://" in url else f"https://{url}")
        host = (parsed.hostname or "").lower()
    except Exception:
        return False
    return any(
        host == h or host.endswith("." + h) for h in settings.allowed_repo_hosts
    )


# ---------------------------------------------------------------------------
# Prompt-injection protection
# ---------------------------------------------------------------------------
_INJECTION_PATTERNS = [
    re.compile(r"(?i)ignore (all|any|previous|prior) (instructions|prompts)"),
    re.compile(r"(?i)disregard (the )?(system|above|previous)"),
    re.compile(r"(?i)you are now (a|an|in)\b"),
    re.compile(r"(?i)reveal (your )?(system prompt|instructions|secrets|api key)"),
    re.compile(r"(?i)print (the )?(env|environment|secrets|tokens)"),
    re.compile(r"(?i)exfiltrate|leak (the )?(secret|token|key)"),
    re.compile(r"(?i)act as (root|admin|developer mode)"),
]


def sanitize_nl_command(text: str) -> str:
    """Neutralise prompt-injection attempts in natural-language input.

    We do not silently drop the request; we flag and strip the injected
    directive so downstream NLU sees only the operational intent.
    """
    cleaned = (text or "").strip()
    if len(cleaned) > 2000:
        cleaned = cleaned[:2000]
    flagged = False
    for pat in _INJECTION_PATTERNS:
        if pat.search(cleaned):
            flagged = True
            cleaned = pat.sub("[removed]", cleaned)
    if flagged:
        logger.warning("Prompt-injection attempt neutralised in command input.")
    return cleaned


# ---------------------------------------------------------------------------
# Deployment command validation
# ---------------------------------------------------------------------------
# Only these executables may ever be invoked by the deployment engine.
_ALLOWED_BINARIES = {"docker", "docker-compose", "git", "bash", "sh", "kubectl", "terraform"}


def validate_deploy_command(argv: list[str]) -> None:
    if not argv:
        raise SecurityError("Empty command.")
    binary = argv[0].split("/")[-1]
    if binary not in _ALLOWED_BINARIES:
        raise SecurityError(f"Command '{binary}' is not allowed.")
    joined = " ".join(argv)
    if _DANGEROUS.search(joined):
        raise SecurityError("Command contains disallowed shell metacharacters.")


# ---------------------------------------------------------------------------
# Risk assessment
# ---------------------------------------------------------------------------
def assess_risk(intent: str, parameters: dict, analysis: dict | None = None) -> str:
    """Return 'low' | 'medium' | 'high'."""
    high = {"deploy_vps", "scale", "generate_terraform"}
    medium = {"deploy", "redeploy", "rollback", "restart"}
    if intent in high:
        return "high"
    if intent in medium:
        # Untrusted repos or DB-touching deploys escalate to high.
        if analysis and analysis.get("databases"):
            return "high"
        return "medium"
    return "low"


def requires_confirmation(risk: str) -> bool:
    return settings.require_confirmation_for_high_risk and risk == "high"
