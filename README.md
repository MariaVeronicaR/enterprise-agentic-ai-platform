# Enterprise Agentic AI Platform

Plataforma SaaS multi-tenant para crear y ejecutar agentes de IA que automatizan procesos empresariales: planifican, usan herramientas, consultan documentación (RAG), se conectan a sistemas externos (MCP) y piden aprobación humana para acciones sensibles.

Proyecto de aprendizaje y portfolio. La documentación de arquitectura está en [`docs/`](docs/); para empezar, lee [`docs/REPASO_ARQUITECTURA.md`](docs/REPASO_ARQUITECTURA.md).

**Estado:** Fase 0 (esqueleto) completada. Ver [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Stack

| Parte | Tecnología |
|---|---|
| Frontend | React + TypeScript + Vite + Tailwind |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic |
| Base de datos | PostgreSQL 17 + pgvector |
| Herramientas | uv, ruff, mypy, pytest, Docker Compose, GitHub Actions |

## Requisitos

- Docker Desktop
- [uv](https://docs.astral.sh/uv/) (gestor de Python)
- Node.js 20.19+ y npm

## Arranque

```bash
make up          # Postgres + API en Docker
make migrate     # aplica las migraciones (activa pgvector)
make dev-web     # frontend en http://localhost:5173
```

Comprobaciones:

```bash
curl localhost:8000/healthz   # {"status":"ok"}
curl localhost:8000/readyz    # {"status":"ok","database":"ok","pgvector":"0.8.x"}
open http://localhost:8000/api/docs   # documentación interactiva de la API
```

## Comandos

```bash
make help        # lista de comandos
make check       # lint + tipos + tests (lo mismo que el CI)
make test-unit   # tests sin base de datos
make fmt         # formatea el código Python
make down        # para los contenedores
```

## Estructura

```
backend/     API FastAPI (y worker a partir de la Fase 2)
  app/core/      configuración, base de datos, logging
  app/api/       endpoints
  migrations/    migraciones de base de datos (Alembic)
  tests/
frontend/    React + Vite
evals/       evaluaciones de agentes (Fase 6)
infra/       infraestructura AWS (Fase 6+)
docs/        arquitectura y roadmap
```
