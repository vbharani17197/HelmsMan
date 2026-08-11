"""Command dispatcher.

Bridges the AI Engine's workflow plan to concrete orchestrator operations.
High-risk actions are gated: they return requires_confirmation=True and are
only executed when confirm=True is supplied.
"""
from sqlalchemy.orm import Session

from app.ai.graph import run_command_graph
from app.models import Deployment, DeploymentEvent, Project
from app.schemas.core import CommandResult
from app.services.orchestrator import Orchestrator


def dispatch(
    db: Session, project: Project | None, text: str, confirm: bool = False
) -> CommandResult:
    orch = Orchestrator(db) if project else None
    analysis = orch.latest_analysis(project).model_dump() if (orch and project) else None
    workflow = run_command_graph(text, analysis)

    intent_name = workflow["intent"]
    params = workflow.get("parameters", {})
    action = workflow["action"]
    result: dict = {}

    # Gate high-risk actions behind explicit confirmation.
    if workflow["requires_confirmation"] and not confirm:
        return CommandResult(
            intent=intent_name,
            parameters=params,
            summary=workflow["summary"] + " — confirmation required.",
            requires_confirmation=True,
            risk=workflow["risk"],
            result={"pending": True},
        )

    if project is None and action not in ("unknown",):
        result = {"error": "No project selected for this action."}
    elif action in ("deploy", "deploy_vps"):
        target = params.get("strategy")
        plan = orch.plan_deployment(project, target=target)
        if plan.requires_confirmation and not confirm:
            return CommandResult(
                intent=intent_name, parameters=params,
                summary=plan.summary + " — confirmation required.",
                requires_confirmation=True, risk=plan.risk,
                result={"plan": plan.model_dump(), "pending": True},
            )
        dep = orch.deploy(project, plan)
        result = {"deployment_id": dep.id, "status": dep.status.value}
    elif action == "rollback":
        dep = orch.rollback(project)
        result = {"rolled_back_to": dep.id if dep else None}
    elif action == "restart":
        orch.restart(project)
        result = {"restarted": True}
    elif action == "stop":
        orch.stop(project)
        result = {"stopped": True}
    elif action == "scale":
        result = orch.scale(project, params.get("replicas", 1))
    elif action == "generate_terraform":
        result = orch.generate_terraform(project)
    elif action == "show_logs":
        result = {"events": _recent_events(db, project)}
    elif action == "explain_failure":
        result = {"explanation": _explain_failure(db, project)}
    else:
        result = {"error": "Unknown command."}

    return CommandResult(
        intent=intent_name,
        parameters=params,
        summary=workflow["summary"],
        requires_confirmation=False,
        risk=workflow["risk"],
        result=result,
    )


def _recent_events(db: Session, project: Project, limit: int = 30):
    deps = (
        db.query(Deployment)
        .filter(Deployment.project_id == project.id)
        .order_by(Deployment.id.desc())
        .limit(3)
        .all()
    )
    ids = [d.id for d in deps]
    if not ids:
        return []
    evs = (
        db.query(DeploymentEvent)
        .filter(DeploymentEvent.deployment_id.in_(ids))
        .order_by(DeploymentEvent.id.desc())
        .limit(limit)
        .all()
    )
    return [{"level": e.level, "message": e.message} for e in evs]


def _explain_failure(db: Session, project: Project) -> str:
    last = (
        db.query(Deployment)
        .filter(Deployment.project_id == project.id)
        .order_by(Deployment.id.desc())
        .first()
    )
    if not last:
        return "No deployments found."
    if last.status.value in ("failed", "unhealthy", "rolled_back"):
        errs = [e.message for e in last.events if e.level == "error"]
        return (
            f"Deployment {last.id} ended as '{last.status.value}'. "
            + (f"Last error: {errs[-1]}" if errs else "No error detail captured.")
        )
    return f"Last deployment {last.id} status is '{last.status.value}'."
