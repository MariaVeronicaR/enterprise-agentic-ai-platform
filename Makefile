# Atajos de desarrollo. Uso: make <objetivo>   (make help para ver la lista)

.PHONY: help up down logs migrate test test-unit lint fmt typecheck check dev-api dev-web agent-manual

help: ## Muestra esta ayuda
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

up: ## Levanta Postgres y la API en Docker
	docker compose up -d --build

down: ## Para los contenedores (los datos se conservan)
	docker compose down

logs: ## Muestra los logs de la API
	docker compose logs -f api

migrate: ## Aplica las migraciones de base de datos
	docker compose exec api alembic upgrade head

test: ## Todos los tests (necesita make up && make migrate)
	cd backend && uv run pytest

test-unit: ## Solo los tests que no necesitan base de datos
	cd backend && uv run pytest -m "not integration"

lint: ## Revisa estilo y errores comunes
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd frontend && npm run lint

fmt: ## Formatea el código Python
	cd backend && uv run ruff format . && uv run ruff check --fix .

typecheck: ## Comprueba tipos (mypy + TypeScript)
	cd backend && uv run mypy app
	cd frontend && npx tsc -b

check: lint typecheck test ## Lo mismo que ejecuta el CI

dev-api: ## API fuera de Docker (necesita backend/.env)
	cd backend && uv run uvicorn app.main:app --reload

dev-web: ## Frontend en modo desarrollo (http://localhost:5173)
	cd frontend && npm run dev

agent-manual: ## Bucle de agente a mano contra Ollama. Uso: make agent-manual Q="¿Cuánto es el 21 % de 1250?"
	cd backend && LOG_JSON=false uv run python -m app.agents.manual_loop "$(Q)"
