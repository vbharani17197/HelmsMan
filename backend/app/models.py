"""ORM models. Deployment history is preserved here (rollback + audit)."""
import datetime as dt
import enum

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.db.session import Base


def _utcnow():
    return dt.datetime.now(dt.timezone.utc)


class SourceType(str, enum.Enum):
    local = "local"
    zip = "zip"
    github = "github"
    gitlab = "gitlab"
    bitbucket = "bitbucket"


class DeploymentStatus(str, enum.Enum):
    pending = "pending"
    building = "building"
    deploying = "deploying"
    running = "running"
    healthy = "healthy"
    unhealthy = "unhealthy"
    failed = "failed"
    rolled_back = "rolled_back"
    stopped = "stopped"


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    source_type = Column(Enum(SourceType), nullable=False)
    source_ref = Column(String(1024), nullable=False)  # url / path
    workspace_path = Column(String(1024), nullable=True)
    trusted = Column(Integer, default=0)  # 0/1 from trust check
    created_at = Column(DateTime, default=_utcnow)

    analyses = relationship("Analysis", back_populates="project", cascade="all, delete")
    deployments = relationship(
        "Deployment", back_populates="project", cascade="all, delete"
    )


class Analysis(Base):
    __tablename__ = "analyses"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    result = Column(JSON, nullable=False)  # full AnalysisResult dict
    summary = Column(Text, nullable=True)  # concise human summary
    created_at = Column(DateTime, default=_utcnow)

    project = relationship("Project", back_populates="analyses")


class Deployment(Base):
    __tablename__ = "deployments"

    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    status = Column(Enum(DeploymentStatus), default=DeploymentStatus.pending)
    strategy = Column(String(64), nullable=True)  # docker / compose / vps
    image_tag = Column(String(255), nullable=True)
    artifacts = Column(JSON, nullable=True)  # generated file manifest
    plan = Column(JSON, nullable=True)  # deployment plan snapshot
    risk = Column(String(32), nullable=True)  # low / medium / high
    commit_sha = Column(String(64), nullable=True)
    is_active = Column(Integer, default=0)  # currently live revision
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    project = relationship("Project", back_populates="deployments")
    events = relationship(
        "DeploymentEvent", back_populates="deployment", cascade="all, delete"
    )


class DeploymentEvent(Base):
    __tablename__ = "deployment_events"

    id = Column(Integer, primary_key=True)
    deployment_id = Column(Integer, ForeignKey("deployments.id"), nullable=False)
    level = Column(String(16), default="info")
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=_utcnow)

    deployment = relationship("Deployment", back_populates="events")
