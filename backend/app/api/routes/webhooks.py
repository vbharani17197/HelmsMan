"""Webhook Engine.

Receives GitHub/GitLab push webhooks, verifies signatures, detects which
project changed, and triggers redeploy while preserving history.
"""
import hashlib
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import get_db
from app.models import Project
from app.services.orchestrator import Orchestrator

router = APIRouter()
logger = get_logger("webhooks")


def _verify_github(body: bytes, signature: str | None) -> bool:
    if not settings.webhook_secret:
        return True  # no secret configured -> accept (dev only)
    if not signature or not signature.startswith("sha256="):
        return False
    digest = hmac.new(
        settings.webhook_secret.encode(), body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(f"sha256={digest}", signature)


def _find_project(db: Session, repo_url: str) -> Project | None:
    if not repo_url:
        return None
    candidates = db.query(Project).all()
    for p in candidates:
        if repo_url.rstrip("/").rstrip(".git") in p.source_ref.rstrip("/").rstrip(".git"):
            return p
        if p.source_ref.rstrip("/").rstrip(".git") in repo_url:
            return p
    return None


def _refetch_and_redeploy(db: Session, project: Project, commit_sha: str | None):
    from app.adapters.sources.registry import get_source
    src = get_source(project.source_type.value, project.id)
    project.workspace_path = src.fetch(project.source_ref)
    db.commit()
    orch = Orchestrator(db)
    orch.analyze_project(project)  # re-analyze: detect impact
    plan = orch.plan_deployment(project)
    # Webhook deploys are automated; high-risk still requires manual confirm.
    if plan.requires_confirmation:
        logger.warning("Redeploy gated: high-risk change for project %s", project.id)
        return {"status": "pending_confirmation", "risk": plan.risk}
    dep = orch.deploy(project, plan, commit_sha=commit_sha)
    return {"status": dep.status.value, "deployment_id": dep.id}


@router.post("/github")
async def github_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    x_github_event: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    body = await request.body()
    if not _verify_github(body, x_hub_signature_256):
        raise HTTPException(401, "Invalid signature")
    if x_github_event != "push":
        return {"ignored": x_github_event}
    payload = await request.json()
    repo_url = payload.get("repository", {}).get("clone_url", "")
    commit = payload.get("after")
    project = _find_project(db, repo_url)
    if not project:
        return {"status": "no_matching_project"}
    return _refetch_and_redeploy(db, project, commit)


@router.post("/gitlab")
async def gitlab_webhook(
    request: Request,
    x_gitlab_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    if settings.webhook_secret and x_gitlab_token != settings.webhook_secret:
        raise HTTPException(401, "Invalid token")
    payload = await request.json()
    if payload.get("object_kind") != "push":
        return {"ignored": payload.get("object_kind")}
    repo_url = payload.get("project", {}).get("git_http_url", "")
    commit = payload.get("after")
    project = _find_project(db, repo_url)
    if not project:
        return {"status": "no_matching_project"}
    return _refetch_and_redeploy(db, project, commit)
