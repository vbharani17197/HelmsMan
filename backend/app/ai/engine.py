"""AI Engine.

Converts natural-language commands into structured intents + parameters,
then into executable workflows. Defaults to a deterministic rule-based NLU
(no API key required, fully self-hostable); if ai_enabled and a key is set,
it can defer ambiguous parsing to an LLM. MCP-ready: the intent schema is
transport-agnostic and could be exposed as MCP tools.

Prompt-injection protection is applied to all input before parsing.
"""
import re
from dataclasses import dataclass, field
from typing import Any, Dict

from app.core.logging import get_logger
from app.security.guard import assess_risk, requires_confirmation, sanitize_nl_command

logger = get_logger("ai")


@dataclass
class Intent:
    name: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0


# Ordered rules: first match wins. Patterns are intentionally specific.
_RULES = [
    ("rollback", re.compile(r"(?i)\broll\s?back\b")),
    ("restart", re.compile(r"(?i)\brestart\b|\breboot\b")),
    ("scale", re.compile(r"(?i)\bscale\b")),
    ("generate_terraform", re.compile(r"(?i)\b(generate|create)\b.*\bterraform\b")),
    ("explain_failure", re.compile(r"(?i)\bwhy\b.*\bfail|explain.*fail")),
    ("show_logs", re.compile(r"(?i)\b(show|view|get)\b.*\blogs?\b")),
    ("stop", re.compile(r"(?i)\bstop\b|\bshut\s?down\b")),
    ("deploy_vps", re.compile(r"(?i)\bdeploy\b.*\b(vps|server|remote)\b")),
    ("deploy_backend", re.compile(r"(?i)\bdeploy\b.*\bbackend\b")),
    ("deploy_frontend", re.compile(r"(?i)\bdeploy\b.*\bfrontend\b")),
    ("deploy_docker", re.compile(r"(?i)\bdeploy\b.*\bdocker\b")),
    ("deploy", re.compile(r"(?i)\bdeploy\b")),
]


def parse_command(text: str) -> Intent:
    cleaned = sanitize_nl_command(text)
    for name, pat in _RULES:
        if pat.search(cleaned):
            params = _extract_params(name, cleaned)
            return Intent(name=name, parameters=params, confidence=0.9)
    return Intent(name="unknown", parameters={"raw": cleaned}, confidence=0.0)


def _extract_params(intent: str, text: str) -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    if intent == "scale":
        m = re.search(r"(?i)(?:to|=|x)\s*(\d{1,3})", text)
        if m:
            params["replicas"] = int(m.group(1))
    if intent in ("deploy_backend",):
        params["component"] = "backend"
    if intent in ("deploy_frontend",):
        params["component"] = "frontend"
    if intent == "deploy_docker":
        params["strategy"] = "docker"
    if intent == "deploy_vps":
        params["strategy"] = "vps"
    return params


# Map AI intents to the orchestrator-facing canonical action + base risk.
INTENT_TO_ACTION = {
    "deploy": "deploy",
    "deploy_docker": "deploy",
    "deploy_backend": "deploy",
    "deploy_frontend": "deploy",
    "deploy_vps": "deploy_vps",
    "rollback": "rollback",
    "restart": "restart",
    "stop": "stop",
    "scale": "scale",
    "generate_terraform": "generate_terraform",
    "show_logs": "show_logs",
    "explain_failure": "explain_failure",
    "unknown": "unknown",
}


def plan_workflow(intent: Intent, analysis: dict | None = None) -> dict:
    action = INTENT_TO_ACTION.get(intent.name, "unknown")
    risk = assess_risk(action, intent.parameters, analysis)
    return {
        "intent": intent.name,
        "action": action,
        "parameters": intent.parameters,
        "risk": risk,
        "requires_confirmation": requires_confirmation(risk),
        "summary": _summary(intent, action, risk),
    }


def _summary(intent: Intent, action: str, risk: str) -> str:
    if action == "unknown":
        return "Could not map the request to a known action."
    extra = ""
    if intent.parameters.get("component"):
        extra = f" ({intent.parameters['component']} only)"
    if intent.parameters.get("replicas"):
        extra = f" to {intent.parameters['replicas']} replicas"
    return f"Planned action: {action}{extra}. Risk: {risk}."
