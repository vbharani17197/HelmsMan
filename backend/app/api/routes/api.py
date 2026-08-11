"""HTTP API routes."""
import os
import shutil
import tempfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.adapters.sources.registry import get_source
from app.db.session import get_db
from app.models import Deployment, Project, SourceType
from app.schemas.core import (
    CommandRequest,
    CommandResult,
    DeploymentOut,
    ProjectCreate,
    ProjectOut,
)
from app.security.guard import (
    SecurityError,
    is_trusted_repo_url,
    validate_project_name,
    validate_source_ref,
)
from app.services.dispatcher import dispatch
from app.services.orchestrator import Orchestrator

router = APIRouter()


def _get_project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(404, "Project not found")
    return p


@router.post("/projects", response_model=ProjectOut)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    try:
        name = validate_project_name(payload.name)
        ref = validate_source_ref(payload.source_type, payload.source_ref)
    except SecurityError as e:
        raise HTTPException(400, str(e))
    if payload.source_type not in SourceType.__members__:
        raise HTTPException(400, "Unsupported source type")

    project = Project(
        name=name,
        source_type=SourceType(payload.source_type),
        source_ref=ref,
        trusted=1 if (payload.source_type in ("local", "zip")
                      or is_trusted_repo_url(ref)) else 0,
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    # Materialise + analyze immediately.
    try:
        src = get_source(payload.source_type, project.id)
        project.workspace_path = src.fetch(ref)
        db.commit()
        Orchestrator(db).analyze_project(project)
    except (SecurityError, Exception) as e:  # noqa: BLE001
        raise HTTPException(400, f"Ingestion/analysis failed: {e}")

    return ProjectOut(
        id=project.id, name=project.name, source_type=project.source_type.value,
        source_ref=project.source_ref, trusted=bool(project.trusted),
    )


@router.post("/projects/upload", response_model=ProjectOut)
async def upload_zip(
    name: str = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db)
):
    try:
        name = validate_project_name(name)
    except SecurityError as e:
        raise HTTPException(400, str(e))
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    try:
        shutil.copyfileobj(file.file, tmp)
        tmp.close()
        project = Project(name=name, source_type=SourceType.zip,
                          source_ref=tmp.name, trusted=1)
        db.add(project)
        db.commit()
        db.refresh(project)
        src = get_source("zip", project.id)
        project.workspace_path = src.fetch(tmp.name)
        db.commit()
        Orchestrator(db).analyze_project(project)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Upload failed: {e}")
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
    return ProjectOut(
        id=project.id, name=project.name, source_type="zip",
        source_ref="<uploaded.zip>", trusted=True,
    )


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    return [
        ProjectOut(id=p.id, name=p.name, source_type=p.source_type.value,
                   source_ref=p.source_ref, trusted=bool(p.trusted))
        for p in db.query(Project).order_by(Project.id.desc()).all()
    ]


@router.get("/projects/{project_id}/analysis")
def get_analysis(project_id: int, db: Session = Depends(get_db)):
    project = _get_project(db, project_id)
    orch = Orchestrator(db)
    result = orch.latest_analysis(project)
    if not result:
        raise HTTPException(404, "No analysis available")
    return {"result": result.model_dump(), "summary": _summary(orch, project)}


def _summary(orch, project):
    from app.models import Analysis
    rec = (
        orch.db.query(Analysis).filter(Analysis.project_id == project.id)
        .order_by(Analysis.id.desc()).first()
    )
    return rec.summary if rec else ""


@router.post("/projects/{project_id}/plan")
def plan(project_id: int, target: str | None = None, db: Session = Depends(get_db)):
    project = _get_project(db, project_id)
    plan = Orchestrator(db).plan_deployment(project, target=target)
    return plan.model_dump()


@router.post("/projects/{project_id}/deploy")
def deploy(
    project_id: int, target: str | None = None, confirm: bool = False,
    db: Session = Depends(get_db),
):
    project = _get_project(db, project_id)
    orch = Orchestrator(db)
    plan = orch.plan_deployment(project, target=target)
    if plan.requires_confirmation and not confirm:
        return {"requires_confirmation": True, "risk": plan.risk,
                "plan": plan.model_dump()}
    dep = orch.deploy(project, plan)
    return {"deployment_id": dep.id, "status": dep.status.value, "risk": dep.risk}


@router.post("/projects/{project_id}/rollback")
def rollback(project_id: int, db: Session = Depends(get_db)):
    project = _get_project(db, project_id)
    dep = Orchestrator(db).rollback(project)
    if not dep:
        raise HTTPException(409, "No previous healthy deployment to roll back to")
    return {"rolled_back_to": dep.id, "status": dep.status.value}


@router.get("/projects/{project_id}/deployments", response_model=list[DeploymentOut])
def list_deployments(project_id: int, db: Session = Depends(get_db)):
    _get_project(db, project_id)
    deps = (
        db.query(Deployment).filter(Deployment.project_id == project_id)
        .order_by(Deployment.id.desc()).all()
    )
    return [
        DeploymentOut(id=d.id, project_id=d.project_id, status=d.status.value,
                      strategy=d.strategy, risk=d.risk, is_active=bool(d.is_active))
        for d in deps
    ]


@router.get("/deployments/{deployment_id}/events")
def deployment_events(deployment_id: int, db: Session = Depends(get_db)):
    dep = db.get(Deployment, deployment_id)
    if not dep:
        raise HTTPException(404, "Deployment not found")
    return [{"level": e.level, "message": e.message,
             "at": e.created_at.isoformat()} for e in dep.events]


@router.post("/command", response_model=CommandResult)
def command(req: CommandRequest, confirm: bool = False, db: Session = Depends(get_db)):
    project = db.get(Project, req.project_id) if req.project_id else None
    if req.project_id and not project:
        raise HTTPException(404, "Project not found")
    return dispatch(db, project, req.text, confirm=confirm)


@router.post("/projects/{project_id}/terraform")
def generate_terraform(project_id: int, db: Session = Depends(get_db)):
    project = _get_project(db, project_id)
    return Orchestrator(db).generate_terraform(project)


@router.post("/projects/{project_id}/scale")
def scale(project_id: int, replicas: int, db: Session = Depends(get_db)):
    project = _get_project(db, project_id)
    return Orchestrator(db).scale(project, replicas)


@router.get("/ai/status")
def ai_status():
    from app.ai.graph import graph_available

    return {"engine": "langgraph" if graph_available() else "rule-based"}
