"""Pydantic schemas — the typed contracts between modules and the API."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------- Repository analysis ----------
class DetectedDatabase(BaseModel):
    kind: str  # postgres / mysql / mongo / redis / sqlite
    evidence: str


class AnalysisResult(BaseModel):
    language: Optional[str] = None
    framework: Optional[str] = None
    runtime: Optional[str] = None
    build_system: Optional[str] = None
    package_manager: Optional[str] = None
    has_dockerfile: bool = False
    has_compose: bool = False
    exposed_ports: List[int] = Field(default_factory=list)
    env_vars: List[str] = Field(default_factory=list)
    databases: List[DetectedDatabase] = Field(default_factory=list)
    infrastructure: List[str] = Field(default_factory=list)
    entrypoint: Optional[str] = None
    install_cmd: Optional[str] = None
    build_cmd: Optional[str] = None
    start_cmd: Optional[str] = None
    structure: Dict[str, Any] = Field(default_factory=dict)
    confidence: float = 0.0


# ---------- Deployment plan ----------
class GeneratedArtifact(BaseModel):
    path: str
    description: str
    content: str


class DeploymentPlan(BaseModel):
    strategy: str  # docker / compose / vps
    reason: str
    image_tag: str
    health_check: Dict[str, Any] = Field(default_factory=dict)
    rollback: Dict[str, Any] = Field(default_factory=dict)
    risk: str = "low"  # low / medium / high
    requires_confirmation: bool = False
    artifacts: List[GeneratedArtifact] = Field(default_factory=list)
    summary: str = ""


# ---------- API I/O ----------
class ProjectCreate(BaseModel):
    name: str
    source_type: str
    source_ref: str  # path or repo url


class ProjectOut(BaseModel):
    id: int
    name: str
    source_type: str
    source_ref: str
    trusted: bool

    class Config:
        from_attributes = True


class CommandRequest(BaseModel):
    project_id: Optional[int] = None
    text: str  # natural-language command


class CommandResult(BaseModel):
    intent: str
    parameters: Dict[str, Any]
    summary: str
    requires_confirmation: bool = False
    risk: str = "low"
    result: Dict[str, Any] = Field(default_factory=dict)


class DeploymentOut(BaseModel):
    id: int
    project_id: int
    status: str
    strategy: Optional[str]
    risk: Optional[str]
    is_active: bool

    class Config:
        from_attributes = True
