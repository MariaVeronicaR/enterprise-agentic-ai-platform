"""Endpoints de salud.

- /healthz (liveness): "¿el proceso responde?". No toca la base de datos. Si falla,
  el orquestador (Docker, ECS) reinicia el contenedor.
- /readyz (readiness): "¿puede atender peticiones?". Comprueba la base de datos y que la
  extensión pgvector está instalada (la instala la primera migración). Si falla, el
  balanceador deja de enviarle tráfico, pero no lo reinicia.
"""

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session

router = APIRouter(tags=["health"])
log = structlog.get_logger()


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(
    response: Response, session: Annotated[AsyncSession, Depends(get_session)]
) -> dict[str, str]:
    try:
        result = await session.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        )
        pgvector_version = result.scalar_one_or_none()
    except Exception as exc:
        log.warning("readyz.database_unavailable", error=str(exc))
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "database": "error"}

    if pgvector_version is None:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "database": "ok", "pgvector": "missing (run migrations)"}

    return {"status": "ok", "database": "ok", "pgvector": pgvector_version}
