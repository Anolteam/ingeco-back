import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing

import pymysql
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import AppException, app_exception_handler, mysql_exception_handler
from app.repositories.memory_user_repository import get_user_repository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.user import TypeProfil

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_application: FastAPI) -> AsyncIterator[None]:
    if settings.ENVIRONMENT.lower() != "production":
        raw = settings.BOOTSTRAP_ADMIN_EMAILS
        emails = [raw] if isinstance(raw, str) else list(raw)
        user_repo = get_user_repository()
        for email in emails:
            if email.strip():
                with contextlib.suppress(Exception):
                    await user_repo.set_role_by_email(email, TypeProfil.ADMIN)
    yield


def create_app() -> FastAPI:
    """Application factory for FastAPI with Clean Architecture."""
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        lifespan=_lifespan,
    )

    # Configure CORS
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS if isinstance(settings.CORS_ORIGINS, list) else ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Custom exception handling
    application.add_exception_handler(AppException, app_exception_handler)
    application.add_exception_handler(pymysql.MySQLError, mysql_exception_handler)

    # Register API Routers
    application.include_router(api_router, prefix=settings.API_V1_STR)

    @application.get("/health", tags=["health"])
    async def health_check():
        base_payload = {
            "status": "ok",
            "project": settings.PROJECT_NAME,
            "version": settings.VERSION,
        }
        if not settings.DATABASE_HOST:
            return {**base_payload, "database": "in_memory"}
        try:
            with closing(open_mysql_connection()) as conn, closing(conn.cursor()) as cursor:
                cursor.execute("SELECT 1")
        except Exception as exc:
            logger.warning("Database health check failed: %s", exc)
            return JSONResponse(
                status_code=503,
                content={**base_payload, "status": "degraded", "database": "disconnected"},
            )
        return {**base_payload, "database": "connected"}

    return application


app = create_app()
