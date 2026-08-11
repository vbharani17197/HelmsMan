"""Deployment Engine adapters.

Abstract DeploymentEngine with Docker, Compose and VPS implementations.
A KubernetesEngine stub documents the extension seam so K8s can be added
later without refactoring callers (they only use the abstract interface).
"""
import os
import subprocess
from abc import ABC, abstractmethod
from typing import Callable

from app.core.logging import get_logger
from app.schemas.core import DeploymentPlan
from app.security.guard import validate_deploy_command

logger = get_logger("engine")

LogSink = Callable[[str, str], None]  # (level, message)


def _noop(level: str, message: str) -> None:
    logger.info("[%s] %s", level, message)


class DeploymentEngine(ABC):
    name: str = "base"

    def __init__(self, workspace: str, log: LogSink = _noop):
        self.workspace = workspace
        self.log = log

    def _run(self, argv: list[str], timeout: int = 600) -> str:
        validate_deploy_command(argv)
        self.log("info", f"$ {' '.join(argv)}")
        proc = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, timeout=timeout
        )
        if proc.stdout:
            self.log("info", proc.stdout.strip())
        if proc.returncode != 0:
            self.log("error", proc.stderr.strip())
            raise RuntimeError(f"Command failed: {' '.join(argv)}")
        return proc.stdout

    @abstractmethod
    def deploy(self, plan: DeploymentPlan, project_name: str) -> str:
        """Run deployment; return container/stack identifier."""

    @abstractmethod
    def stop(self, project_name: str) -> None: ...

    @abstractmethod
    def restart(self, project_name: str) -> None: ...

    def scale(self, project_name: str, replicas: int) -> int:
        """Scale to `replicas`. Returns the replica count actually applied.

        Default engines run a single instance; Compose and Kubernetes override
        this with real horizontal scaling.
        """
        raise NotImplementedError(
            f"The '{self.name}' engine does not support horizontal scaling."
        )


class DockerEngine(DeploymentEngine):
    name = "docker"

    def deploy(self, plan: DeploymentPlan, project_name: str) -> str:
        tag = plan.image_tag
        self._run(["docker", "build", "-t", tag, "."])
        self._run(["docker", "rm", "-f", project_name], timeout=60)
        port = plan.health_check.get("port", 8000)
        argv = ["docker", "run", "-d", "--name", project_name]
        env_file = os.path.join(self.workspace, ".env")
        if os.path.exists(env_file):
            argv += ["--env-file", ".env"]
        argv += ["-p", f"{port}:{port}", tag]
        self._run(argv)
        return project_name

    def stop(self, project_name: str) -> None:
        self._run(["docker", "rm", "-f", project_name], timeout=60)

    def restart(self, project_name: str) -> None:
        self._run(["docker", "restart", project_name], timeout=60)


class ComposeEngine(DeploymentEngine):
    name = "compose"

    def _compose_file(self) -> str:
        for c in ("docker-compose.generated.yml", "docker-compose.yml", "compose.yml"):
            if os.path.exists(os.path.join(self.workspace, c)):
                return c
        return "docker-compose.generated.yml"

    def deploy(self, plan: DeploymentPlan, project_name: str) -> str:
        f = self._compose_file()
        self._run(["docker", "compose", "-f", f, "-p", project_name, "up", "-d", "--build"])
        return project_name

    def stop(self, project_name: str) -> None:
        f = self._compose_file()
        self._run(["docker", "compose", "-f", f, "-p", project_name, "down"])

    def restart(self, project_name: str) -> None:
        f = self._compose_file()
        self._run(["docker", "compose", "-f", f, "-p", project_name, "restart"])

    def scale(self, project_name: str, replicas: int) -> int:
        replicas = max(1, replicas)
        f = self._compose_file()
        # The generated compose names the app service "app".
        self._run([
            "docker", "compose", "-f", f, "-p", project_name,
            "up", "-d", "--no-recreate", "--scale", f"app={replicas}",
        ])
        return replicas


class VPSEngine(DockerEngine):
    """VPS uses the same Docker primitives executed on a remote host.

    For the self-hosted MVP this runs locally; a real implementation would
    wrap commands in an SSH transport. Kept as a subclass so the contract
    and risk-gating stay identical.
    """

    name = "vps"


class KubernetesEngine(DeploymentEngine):
    """Kubernetes engine.

    Applies generated manifests via kubectl. Manifests are produced by
    KubernetesManifestGenerator and written into the workspace as
    k8s/manifests.yaml before deploy (the orchestrator handles generation,
    same as it writes Dockerfile/compose for the other engines).

    Requires a reachable cluster: kubectl uses the in-cluster config when the
    platform runs inside Kubernetes, or the mounted ~/.kube/config otherwise.
    """

    name = "kubernetes"
    _MANIFEST = "k8s/manifests.yaml"

    def deploy(self, plan: DeploymentPlan, project_name: str) -> str:
        manifest = os.path.join(self.workspace, self._MANIFEST)
        if not os.path.exists(manifest):
            raise RuntimeError("Kubernetes manifests not found in workspace.")
        # Image must already be built and pushed/loadable by the cluster.
        self._run(["docker", "build", "-t", plan.image_tag, "."])
        self._run(["kubectl", "apply", "-f", self._MANIFEST])
        self._run([
            "kubectl", "rollout", "status",
            f"deployment/{project_name}", "--timeout=120s",
        ])
        return project_name

    def stop(self, project_name: str) -> None:
        self._run(["kubectl", "delete", "-f", self._MANIFEST, "--ignore-not-found"])

    def restart(self, project_name: str) -> None:
        self._run(["kubectl", "rollout", "restart", f"deployment/{project_name}"])

    def scale(self, project_name: str, replicas: int) -> int:
        replicas = max(0, replicas)
        self._run([
            "kubectl", "scale", f"deployment/{project_name}",
            f"--replicas={replicas}",
        ])
        return replicas


ENGINE_REGISTRY = {
    "docker": DockerEngine,
    "compose": ComposeEngine,
    "vps": VPSEngine,
    "kubernetes": KubernetesEngine,
}


def get_engine(strategy: str, workspace: str, log: LogSink = _noop) -> DeploymentEngine:
    cls = ENGINE_REGISTRY.get(strategy, DockerEngine)
    return cls(workspace, log)
