"""Repository source adapters.

Each source knows how to materialise a project into a local workspace
directory. New sources (e.g. Azure DevOps) plug in by subclassing
RepositorySource and registering in SOURCE_REGISTRY — no core changes.
"""
import os
import shutil
import subprocess
import zipfile
from abc import ABC, abstractmethod

from app.core.config import settings
from app.core.logging import get_logger
from app.security.guard import SecurityError, is_trusted_repo_url

logger = get_logger("sources")


class RepositorySource(ABC):
    """Abstract ingestion adapter."""

    def __init__(self, project_id: int):
        self.project_id = project_id
        self.dest = os.path.join(settings.workspace_dir, str(project_id))

    @abstractmethod
    def fetch(self, source_ref: str) -> str:
        """Materialise the project; return the local workspace path."""

    def _prepare_dest(self) -> None:
        if os.path.exists(self.dest):
            shutil.rmtree(self.dest)
        os.makedirs(self.dest, exist_ok=True)


def _git_clone(url: str, dest: str, token: str = "", token_user: str = "oauth2") -> None:
    clone_url = url
    if token and url.startswith("https://"):
        # Inject token only at runtime; never persisted, masked in logs.
        clone_url = url.replace("https://", f"https://{token_user}:{token}@", 1)
    logger.info("Cloning repository into %s", dest)
    subprocess.run(
        ["git", "clone", "--depth", "1", clone_url, dest],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )


class LocalSource(RepositorySource):
    def fetch(self, source_ref: str) -> str:
        if not os.path.isdir(source_ref):
            raise SecurityError("Local path does not exist or is not a directory.")
        self._prepare_dest()
        shutil.copytree(source_ref, self.dest, dirs_exist_ok=True)
        return self.dest


class ZipSource(RepositorySource):
    def fetch(self, source_ref: str) -> str:
        if not zipfile.is_zipfile(source_ref):
            raise SecurityError("Uploaded file is not a valid ZIP archive.")
        self._prepare_dest()
        with zipfile.ZipFile(source_ref) as zf:
            for member in zf.namelist():
                # Zip-slip protection.
                target = os.path.realpath(os.path.join(self.dest, member))
                if not target.startswith(os.path.realpath(self.dest)):
                    raise SecurityError("Unsafe path in ZIP archive.")
            zf.extractall(self.dest)
        return self.dest


class _GitHostSource(RepositorySource):
    token: str = ""

    def fetch(self, source_ref: str) -> str:
        if not is_trusted_repo_url(source_ref):
            raise SecurityError("Repository host not allowed.")
        self._prepare_dest()
        _git_clone(source_ref, self.dest, token=self.token)
        return self.dest


class GitHubSource(_GitHostSource):
    def __init__(self, project_id: int):
        super().__init__(project_id)
        self.token = settings.github_token


class GitLabSource(_GitHostSource):
    def __init__(self, project_id: int):
        super().__init__(project_id)
        self.token = settings.gitlab_token


class BitbucketSource(_GitHostSource):
    def __init__(self, project_id: int):
        super().__init__(project_id)
        self.token = settings.bitbucket_token
        self.token_user = "x-token-auth"


SOURCE_REGISTRY = {
    "local": LocalSource,
    "zip": ZipSource,
    "github": GitHubSource,
    "gitlab": GitLabSource,
    "bitbucket": BitbucketSource,
}


def get_source(source_type: str, project_id: int) -> RepositorySource:
    cls = SOURCE_REGISTRY.get(source_type)
    if not cls:
        raise SecurityError(f"Unsupported source type: {source_type}")
    return cls(project_id)
