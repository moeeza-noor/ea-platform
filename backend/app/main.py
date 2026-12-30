"""FastAPI application entrypoint (same code for SaaS and dedicated deployments)."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, text

from .api import admin, agent, auth, insights, platform_console, repository, search, sso
from .core.config import get_settings
from .core.db import get_engine, new_session, set_tenant_context
from .core.migrations import startup_lock, upgrade_database
from .core.models import User
from .core.security import hash_password
from .services import platform

log = logging.getLogger("ea")


def init_database() -> None:
    engine = get_engine()
    with startup_lock(engine):
        upgrade_database(engine)
        _seed_and_bootstrap()


def _seed_and_bootstrap() -> None:
    db = new_session()
    try:
        set_tenant_context(db, None, bypass=True)
        platform.seed_plans(db)
        email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        if email and password and not db.scalar(select(User).where(User.email == email)):
            s = get_settings()
            u = User(email=email, full_name=os.environ.get("BOOTSTRAP_ADMIN_NAME", "Administrator"),
                     password_hash=hash_password(password), is_platform_admin=s.is_saas)
            db.add(u)
            db.flush()
            if s.is_dedicated:
                platform.provision_tenant(db, os.environ.get("BOOTSTRAP_ORGANIZATION", "Our Organization"), u,
                                          os.environ.get("BOOTSTRAP_INDUSTRY") or None)
            db.commit()
            log.info("Bootstrap administrator created: %s", email)
        platform.load_license_file(db)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_database()
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Virtual Enterprise Architect", version="1.0.0", lifespan=lifespan,
                  docs_url="/api/docs" if s.environment != "production" else None, openapi_url="/api/openapi.json")
    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(s.cors_origins), allow_credentials=False,
                           allow_methods=["*"], allow_headers=["Authorization", "Content-Type", "X-Tenant-Id"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    for r in (auth.router, sso.router, repository.router, agent.router, insights.router, search.router, admin.router,
              platform_console.router, platform_console.partners):
        app.include_router(r)

    @app.get("/api/health")
    def health():
        db = new_session()
        try:
            db.execute(text("SELECT 1"))
            return {"status": "ok", "profile": s.deployment_profile}
        except Exception:
            return JSONResponse({"status": "error"}, status_code=503)
        finally:
            db.close()

    @app.get("/api/config")
    def public_config():
        from .ea.knowledge import INDUSTRY_PACKS
        return {"profile": s.deployment_profile, "features": s.features, "registration": s.allow_registration,
                "sso": {"enabled": s.sso_enabled, "label": s.oidc_label},
                "industries": [{"key": p.key, "label": p.label} for p in INDUSTRY_PACKS.values()]}

    # Serve the built SPA when present (nginx serves it in container deployments).
    dist = Path(os.environ.get("FRONTEND_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist"))
    if dist.exists():
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            target = (dist / path).resolve()
            if path and target.is_file() and dist.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
