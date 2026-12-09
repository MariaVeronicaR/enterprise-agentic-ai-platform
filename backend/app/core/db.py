"""Conexión a PostgreSQL con SQLAlchemy 2 en modo async.

- `engine`: mantiene un *pool* de conexiones reutilizables (abrir una conexión es caro).
- `SessionFactory`: crea sesiones; una sesión = una unidad de trabajo (normalmente una petición).
- `get_session`: dependencia de FastAPI que abre una sesión por petición y la cierra al final.
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

engine = create_async_engine(
    get_settings().database_url,
    pool_pre_ping=True,  # comprueba que la conexión sigue viva antes de usarla
)

SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session
