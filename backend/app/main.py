"""FastAPI application entrypoint."""
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import api as api_routes
from app.api.routes import webhooks as webhook_routes
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.session import init_db

configure_logging()
logger = get_logger("app")

app = FastAPI(title=settings.app_name, version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in production via env-driven config
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_routes.router, prefix=settings.api_prefix)
app.include_router(webhook_routes.router, prefix=f"{settings.api_prefix}/webhooks")


@app.on_event("startup")
def on_startup():
    os.makedirs(settings.workspace_dir, exist_ok=True)
    os.makedirs(settings.deploy_dir, exist_ok=True)
    init_db()
    logger.info("%s started in %s mode", settings.app_name, settings.environment)


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name}


@app.get(f"{settings.api_prefix}/health")
def api_health():
    return {"status": "ok"}
