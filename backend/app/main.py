"""Punto de entrada de la API.

Arranque:  uvicorn app.main:app --reload
`create_app()` construye la aplicación; tenerlo en una función facilita los tests.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI

from app.api import health
from app.core.config import get_settings
from app.core.db import engine
from app.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Código antes de `yield`: se ejecuta al arrancar. Después: al apagar.
    settings = get_settings()
    structlog.get_logger().info("app.startup", environment=settings.environment)
    yield
    await engine.dispose()  # cierra las conexiones del pool limpiamente


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    app = FastAPI(
        title="Enterprise Agentic AI Platform",
        version="0.1.0",
        lifespan=lifespan,
        # La especificación OpenAPI será el contrato con el frontend.
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs" if settings.environment != "prod" else None,
    )
    app.include_router(health.router)
    return app


app = create_app()
