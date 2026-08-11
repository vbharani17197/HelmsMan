"""Deployment Planner.

Takes an AnalysisResult, infers the best strategy, assembles a DeploymentPlan
including generated artifacts, health-check config, rollback config and risk.
"""
from app.schemas.core import AnalysisResult, DeploymentPlan
from app.security.guard import assess_risk, requires_confirmation
from app.services.pipeline_generator import PipelineGenerator


class DeploymentPlanner:
    def __init__(self, project_name: str, analysis: AnalysisResult):
        self.name = project_name
        self.a = analysis

    def infer_strategy(self) -> tuple[str, str]:
        if self.a.has_compose or len(self.a.databases) >= 1:
            return "compose", "Multi-service project (compose/db detected)."
        return "docker", "Single-service project; plain Docker is sufficient."

    def build(self, target: str | None = None, replicas: int = 1) -> DeploymentPlan:
        strategy, reason = self.infer_strategy()
        if target in ("docker", "compose", "vps", "kubernetes"):
            strategy = target
            reason = f"Strategy explicitly requested: {target}."

        port = self.a.exposed_ports[0] if self.a.exposed_ports else 8000
        gen = PipelineGenerator(self.name, self.a)
        artifacts = gen.generate_all()

        # Kubernetes deploys also need rendered manifests in the workspace.
        if strategy == "kubernetes":
            from app.services.k8s_generator import KubernetesManifestGenerator

            k8s = KubernetesManifestGenerator(self.name, self.a, replicas=replicas)
            artifacts += k8s.generate_all(f"{self.name}:latest")

        risk = assess_risk(
            "deploy_vps" if strategy == "vps" else "deploy",
            {"strategy": strategy},
            self.a.model_dump(),
        )

        plan = DeploymentPlan(
            strategy=strategy,
            reason=reason,
            image_tag=f"{self.name}:latest",
            health_check={
                "type": "http",
                "path": "/",
                "port": port,
                "timeout_s": 60,
                "interval_s": 3,
            },
            rollback={
                "enabled": True,
                "trigger": ["health_check_fail", "deploy_fail", "crash"],
                "script": "scripts/rollback.sh",
            },
            risk=risk,
            requires_confirmation=requires_confirmation(risk),
            artifacts=artifacts,
            summary=(
                f"Deploy '{self.name}' via {strategy}. "
                f"{len(artifacts)} artifacts generated. Risk: {risk}."
            ),
        )
        return plan
