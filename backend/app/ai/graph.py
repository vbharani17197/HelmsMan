"""LangGraph orchestration layer.

Wraps the deterministic NLU (app.ai.engine) in a LangGraph StateGraph:

    sanitize -> parse_intent -> plan_workflow -> finalize

Each node calls the existing pure functions, so the graph needs no LLM and no
API key — it works fully offline. If langgraph is not installed, build_graph()
returns None and callers fall back to the linear rule-based path. This gives
the spec's LangGraph + MCP-ready architecture without sacrificing
self-hostability.

The same node functions could be exposed as MCP tools: each takes and returns
plain JSON-serialisable state.
"""
from typing import Any, Dict, Optional, TypedDict

from app.ai.engine import Intent, parse_command, plan_workflow
from app.core.config import settings
from app.core.logging import get_logger
from app.security.guard import sanitize_nl_command

logger = get_logger("ai.graph")


class CommandState(TypedDict, total=False):
    raw_text: str
    clean_text: str
    intent_name: str
    parameters: Dict[str, Any]
    analysis: Optional[Dict[str, Any]]
    workflow: Dict[str, Any]


# --- node functions (pure, MCP-exposable) ---------------------------------
def node_sanitize(state: CommandState) -> CommandState:
    state["clean_text"] = sanitize_nl_command(state.get("raw_text", ""))
    return state


def node_parse_intent(state: CommandState) -> CommandState:
    intent = parse_command(state.get("clean_text", ""))
    state["intent_name"] = intent.name
    state["parameters"] = intent.parameters
    return state


def node_plan_workflow(state: CommandState) -> CommandState:
    intent = Intent(
        name=state.get("intent_name", "unknown"),
        parameters=state.get("parameters", {}),
        confidence=0.9,
    )
    state["workflow"] = plan_workflow(intent, state.get("analysis"))
    return state


def build_graph():
    """Compile the LangGraph workflow, or return None if unavailable."""
    try:
        from langgraph.graph import END, START, StateGraph
    except Exception:  # noqa: BLE001
        logger.info("langgraph not installed; using linear rule-based pipeline.")
        return None

    graph = StateGraph(CommandState)
    graph.add_node("sanitize", node_sanitize)
    graph.add_node("parse_intent", node_parse_intent)
    graph.add_node("plan_workflow", node_plan_workflow)
    graph.add_edge(START, "sanitize")
    graph.add_edge("sanitize", "parse_intent")
    graph.add_edge("parse_intent", "plan_workflow")
    graph.add_edge("plan_workflow", END)
    return graph.compile()


# Compile once at import; may be None.
_COMPILED = build_graph()


def run_command_graph(
    text: str, analysis: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Run the command through LangGraph if available, else the linear path.

    Returns the same workflow dict shape as plan_workflow(), so callers are
    agnostic to which path executed.
    """
    if _COMPILED is not None:
        try:
            final = _COMPILED.invoke({"raw_text": text, "analysis": analysis})
            wf = final.get("workflow")
            if wf:
                wf["engine"] = "langgraph"
                wf["intent"] = final.get("intent_name", wf.get("intent"))
                wf["parameters"] = final.get("parameters", wf.get("parameters", {}))
                return wf
        except Exception as e:  # noqa: BLE001
            logger.warning("LangGraph execution failed (%s); falling back.", e)

    # Linear fallback.
    clean = sanitize_nl_command(text)
    intent = parse_command(clean)
    wf = plan_workflow(intent, analysis)
    wf["engine"] = "rule-based"
    wf["intent"] = intent.name
    wf["parameters"] = intent.parameters
    return wf


def graph_available() -> bool:
    return _COMPILED is not None
