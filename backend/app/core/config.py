"""Central configuration. All values come from environment / .env.

No secret is ever hardcoded here. Pydantic Settings reads the environment,
falling back to safe non-secret defaults only for local development.
"""
from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- App ---
    app_name: str = "AI-Native DevOps Platform"
    environment: str = Field(default="development")
    log_level: str = Field(default="INFO")
    api_prefix: str = "/api"

    # --- Datastores ---
    database_url: str = Field(default="sqlite:///./data/platform.db")
    redis_url: str = Field(default="redis://redis:6379/0")

    # --- Workspaces (where repos are cloned / unzipped / deployed) ---
    workspace_dir: str = Field(default="/data/workspaces")
    deploy_dir: str = Field(default="/data/deployments")

    # --- Secrets (NEVER defaulted to a real value) ---
    secret_key: str = Field(default="change-me-in-env")
    github_token: str = Field(default="")
    gitlab_token: str = Field(default="")
    bitbucket_token: str = Field(default="")
    webhook_secret: str = Field(default="")

    # --- AI engine ---
    anthropic_api_key: str = Field(default="")
    ai_model: str = Field(default="claude-sonnet-4-6")
    ai_enabled: bool = Field(default=False)  # falls back to rule-based NLU if off

    # --- Security ---
    allowed_repo_hosts: List[str] = Field(
        default=["github.com", "gitlab.com", "bitbucket.org"]
    )
    require_confirmation_for_high_risk: bool = Field(default=True)

    # --- Deployment ---
    docker_host: str = Field(default="unix:///var/run/docker.sock")
    health_check_timeout_s: int = Field(default=60)
    health_check_interval_s: int = Field(default=3)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
