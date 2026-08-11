"""Orchestrator — the deployment lifecycle coordinator.

Coordinates Analyzer -> Planner -> PipelineGenerator -> DeploymentEngine ->
Monitoring -> RollbackEngine, persisting Deployment + events for history.
"""
import os

from sqlalchemy.orm import Session

from app.adapters.engines.registry import get_engine
from app.core.config import settings
from app.core.logging import get_logger
from app.models import (
    Analysis,
    Deployment,
    DeploymentEvent,
    DeploymentStatus,
    Project,
)
from app.schemas.core import AnalysisResult, DeploymentPlan
from app.services.analyzer import RepositoryAnalyzer, summarize
from app.services.monitoring import http_health_check
from app.services.planner import DeploymentPlanner

logger = get_logger("orchestrator")


class Orchestrator:
    def __init__(self, db: Session):
        self.db = db

    # ---- analysis --------------------------------------------------------
    def analyze_project(self, project: Project) -> Analysis:
        analyzer = RepositoryAnalyzer(project.workspace_path)
        result = analyzer.analyze()
        record = Analysis(
            project_id=project.id,
            result=result.model_dump(),
            summary=summarize(result),
        )
        self.db.add(record)
        self.db.commit()
        self.db.refresh(record)
        return record

    def latest_analysis(self, project: Project) -> AnalysisResult | None:
        rec = (
            self.db.query(Analysis)
            .filter(Analysis.project_id == project.id)
            .order_by(Analysis.id.desc())
            .first()
        )
        return AnalysisResult(**rec.result) if rec else None

    # ---- planning --------------------------------------------------------
    def plan_deployment(
        self, project: Project, target: str | None = None
    ) -> DeploymentPlan:
        analysis = self.latest_analysis(project)
        if analysis is None:
            self.analyze_project(project)
            analysis = self.latest_analysis(project)
        planner = DeploymentPlanner(project.name, analysis)
        return planner.build(target=target)

    def _write_artifacts(self, project: Project, plan: DeploymentPlan) -> None:
        for art in plan.artifacts:
            dest = os.path.join(project.workspace_path, art.path)
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(art.content)
            if art.path.endswith(".sh"):
                os.chmod(dest, 0o755)

    # ---- deployment + auto-rollback -------------------------------------
    def _event(self, deployment: Deployment, level: str, message: str) -> None:
        self.db.add(
            DeploymentEvent(deployment_id=deployment.id, level=level, message=message)
        )
        self.db.commit()

    def deploy(
        self, project: Project, plan: DeploymentPlan, commit_sha: str | None = None
    ) -> Deployment:
        deployment = Deployment(
            project_id=project.id,
            status=DeploymentStatus.pending,
            strategy=plan.strategy,
            image_tag=plan.image_tag,
            artifacts=[a.path for a in plan.artifacts],
            plan=plan.model_dump(),
            risk=plan.risk,
            commit_sha=commit_sha,
        )
        self.db.add(deployment)
        self.db.commit()
        self.db.refresh(deployment)

        def sink(level, message):
            self._event(deployment, level, message)

        try:
            self._write_artifacts(project, plan)
            deployment.status = DeploymentStatus.building
            self.db.commit()

            engine = get_engine(plan.strategy, project.workspace_path, sink)
            deployment.status = DeploymentStatus.deploying
            self.db.commit()
            engine.deploy(plan, project.name)

            deployment.status = DeploymentStatus.running
            self.db.commit()

            hc = plan.health_check
            healthy = http_health_check(
                host="localhost",
                port=hc.get("port", 8000),
                path=hc.get("path", "/"),
                timeout_s=hc.get("timeout_s", settings.health_check_timeout_s),
                interval_s=hc.get("interval_s", settings.health_check_interval_s),
            )
            if healthy:
                self._activate(project, deployment)
                deployment.status = DeploymentStatus.healthy
                self.db.commit()
                self._event(deployment, "info", "Deployment healthy and active.")
            else:
                self._event(deployment, "error", "Health check failed; auto-rollback.")
                deployment.status = DeploymentStatus.unhealthy
                self.db.commit()
                self.auto_rollback(project, failed=deployment)
        except Exception as e:  # noqa: BLE001
            self._event(deployment, "error", f"Deployment failed: {e}")
            deployment.status = DeploymentStatus.failed
            self.db.commit()
            self.auto_rollback(project, failed=deployment)

        self.db.refresh(deployment)
        return deployment

    def _activate(self, project: Project, deployment: Deployment) -> None:
        # Deactivate previous active revisions, then mark this one active.
        for d in (
            self.db.query(Deployment)
            .filter(Deployment.project_id == project.id, Deployment.is_active == 1)
            .all()
        ):
            d.is_active = 0
        deployment.is_active = 1
        self.db.commit()

    # ---- rollback engine -------------------------------------------------
    def last_healthy(self, project: Project, exclude_id: int | None = None):
        q = self.db.query(Deployment).filter(
            Deployment.project_id == project.id,
            Deployment.status == DeploymentStatus.healthy,
        )
        if exclude_id:
            q = q.filter(Deployment.id != exclude_id)
        return q.order_by(Deployment.id.desc()).first()

    def auto_rollback(self, project: Project, failed: Deployment) -> Deployment | None:
        target = self.last_healthy(project, exclude_id=failed.id)
        if not target:
            self._event(failed, "warn", "No previous healthy deployment to roll back to.")
            return None
        return self._perform_rollback(project, failed, target)

    def rollback(self, project: Project) -> Deployment | None:
        active = (
            self.db.query(Deployment)
            .filter(Deployment.project_id == project.id, Deployment.is_active == 1)
            .first()
        )
        target = self.last_healthy(
            project, exclude_id=active.id if active else None
        )
        if not target:
            return None
        return self._perform_rollback(project, active, target)

    def _perform_rollback(self, project, failed, target) -> Deployment:
        def sink(level, message):
            if failed:
                self._event(failed, level, message)

        engine = get_engine(target.strategy, project.workspace_path, sink)
        plan = DeploymentPlan(**target.plan)
        engine.deploy(plan, project.name)
        self._activate(project, target)
        if failed:
            failed.status = DeploymentStatus.rolled_back
            failed.is_active = 0
        target.status = DeploymentStatus.healthy
        self.db.commit()
        logger.info("Rolled back project %s to deployment %s", project.id, target.id)
        return target

    # ---- lifecycle ops ---------------------------------------------------
    def restart(self, project: Project) -> None:
        active = (
            self.db.query(Deployment)
            .filter(Deployment.project_id == project.id, Deployment.is_active == 1)
            .first()
        )
        strategy = active.strategy if active else "docker"
        get_engine(strategy, project.workspace_path).restart(project.name)

    def stop(self, project: Project) -> None:
        active = (
            self.db.query(Deployment)
            .filter(Deployment.project_id == project.id, Deployment.is_active == 1)
            .first()
        )
        strategy = active.strategy if active else "docker"
        get_engine(strategy, project.workspace_path).stop(project.name)
        if active:
            active.status = DeploymentStatus.stopped
            active.is_active = 0
            self.db.commit()

    def scale(self, project: Project, replicas: int) -> dict:
        active = (
            self.db.query(Deployment)
            .filter(Deployment.project_id == project.id, Deployment.is_active == 1)
            .first()
        )
        if not active:
            return {"error": "No active deployment to scale."}
        engine = get_engine(active.strategy or "docker", project.workspace_path)
        try:
            applied = engine.scale(project.name, replicas)
            return {"strategy": active.strategy, "replicas": applied}
        except NotImplementedError as e:
            return {"error": str(e), "hint": "Use compose or kubernetes strategy to scale."}

    def generate_terraform(self, project: Project) -> dict:
        analysis = self.latest_analysis(project)
        if analysis is None:
            self.analyze_project(project)
            analysis = self.latest_analysis(project)
        from app.services.terraform_generator import TerraformGenerator

        gen = TerraformGenerator(project.name, analysis)
        artifacts = gen.generate_all()
        for art in artifacts:
            dest = os.path.join(project.workspace_path, art.path)
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(art.content)
        return {"files": [a.path for a in artifacts]}
