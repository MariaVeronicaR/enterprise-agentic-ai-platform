# API_SPECIFICATION — API REST y tiempo real

> Base: `/api/v1`. JSON. La especificación OpenAPI se genera automáticamente con FastAPI (`/api/v1/openapi.json`) y es el contrato con el frontend (cliente generado).
> Relacionado: [SECURITY](SECURITY.md) · [DATA_MODEL](DATA_MODEL.md)

## 1. Convenciones

| Aspecto | Decisión |
|---|---|
| Auth | `Authorization: Bearer <access_token>` (JWT de corta duración). El tenant activo va en una claim del token (`tid`), no en la URL. |
| Tenant | Implícito en el token. Para cambiar de tenant se usa `POST /auth/switch-tenant`, que devuelve un token nuevo. |
| Paginación | Por cursor: `?limit=50&cursor=<opaco>` → `{ "items": [...], "next_cursor": "..." }`. |
| Errores | **RFC 9457 Problem Details** (`application/problem+json`): `type`, `title`, `status`, `detail`, `instance` + `code` propio. |
| Idempotencia | `Idempotency-Key` en `POST /runs` y `POST /approvals/{id}/decision`: repetir la petición devuelve el mismo resultado. |
| Operaciones largas | `202 Accepted` + recurso con `status` + stream SSE. |
| Versionado | Prefijo `/v1`. Solo se rompe la compatibilidad con un `/v2`. |
| Rate limiting | Por usuario/tenant en `POST /runs` (cabecera `Retry-After` en `429`). |

Ejemplo de error:
```json
{
  "type": "https://docs.example.com/errors/budget-exceeded",
  "title": "Monthly budget exceeded",
  "status": 402,
  "detail": "Tenant acme has used 100% of its 50 USD monthly budget.",
  "code": "budget_exceeded"
}
```

## 2. Autenticación y tenants

| Método | Ruta | Descripción | Rol mínimo |
|---|---|---|---|
| POST | `/auth/register` | Crea usuario + tenant (pasa a ser su `owner`). | público |
| POST | `/auth/login` | Devuelve `access_token` y establece la cookie `refresh_token` (httpOnly, Secure, SameSite=Strict, path `/api/v1/auth`). | público |
| POST | `/auth/refresh` | Rota el refresh token y devuelve un access token nuevo. | cookie |
| POST | `/auth/logout` | Revoca el refresh token. | autenticado |
| GET | `/me` | Usuario, tenants y rol en el tenant activo. | autenticado |
| POST | `/auth/switch-tenant` | `{tenant_id}` → nuevo access token. | miembro |
| GET/POST | `/tenant/members` | Listar o invitar miembros. | admin |
| PATCH/DELETE | `/tenant/members/{user_id}` | Cambiar rol o quitar miembro. | admin |

## 3. Agentes

| Método | Ruta | Descripción | Rol |
|---|---|---|---|
| GET | `/agents` | Lista. | viewer |
| POST | `/agents` | Crea el agente y su versión 1. | builder |
| GET | `/agents/{id}` | Detalle + versión actual. | viewer |
| PATCH | `/agents/{id}` | Nombre o descripción (no crea versión). | builder |
| DELETE | `/agents/{id}` | Borrado lógico. | admin |
| GET | `/agents/{id}/versions` | Historial de versiones. | viewer |
| POST | `/agents/{id}/versions` | Publica una nueva versión (config completa). | builder |
| POST | `/agents/{id}/versions/{v}/activate` | Rollback o promoción de versión. | builder |

Cuerpo de `POST /agents/{id}/versions`:
```json
{
  "system_prompt": "Eres un agente de soporte...",
  "model": {"provider": "anthropic", "name": "<model-id>", "temperature": 0.2},
  "fallback_model": {"provider": "openai", "name": "<model-id>"},
  "tool_ids": ["…"],
  "knowledge_base_ids": ["…"],
  "limits": {"max_steps": 15, "max_tokens_per_run": 60000, "max_cost_usd": 0.5},
  "approval_policy": {"default": "by_risk_level", "always_require": ["create_ticket"]}
}
```

## 4. Herramientas y MCP

| Método | Ruta | Descripción | Rol |
|---|---|---|---|
| GET | `/tools` | Catálogo (builtin + MCP descubiertas) con `risk` y `requires_approval`. | viewer |
| PATCH | `/tools/{id}` | Cambiar `risk`, `requires_approval` o `enabled`. | admin |
| GET | `/mcp-servers` | Lista (sin credenciales). | admin |
| POST | `/mcp-servers` | `{name, url, auth: {type: "bearer", token}}` (solo `https`, transporte Streamable HTTP). | admin |
| POST | `/mcp-servers/{id}/test` | Conecta, inicializa y devuelve las tools disponibles. | admin |
| POST | `/mcp-servers/{id}/sync` | Re-descubre tools; las nuevas quedan `enabled=false` hasta que se revisen. | admin |
| DELETE | `/mcp-servers/{id}` | Elimina el servidor y desactiva sus tools. | admin |

## 5. Conocimiento (RAG)

| Método | Ruta | Descripción | Rol |
|---|---|---|---|
| GET/POST | `/knowledge-bases` | Listar o crear KB (`embedding_model` fijado al crear). | builder |
| POST | `/knowledge-bases/{id}/documents` | `multipart/form-data` (límite de tamaño y tipos MIME) → `202` + documento en estado `processing`. | builder |
| GET | `/knowledge-bases/{id}/documents` | Lista con estado de ingesta. | viewer |
| DELETE | `/knowledge-bases/{id}/documents/{doc_id}` | Borra el documento y sus chunks. | builder |
| POST | `/knowledge-bases/{id}/search` | `{query, top_k}` → chunks con puntuación (para depurar el retrieval desde la UI). | viewer |

## 6. Runs, eventos y aprobaciones

| Método | Ruta | Descripción | Rol |
|---|---|---|---|
| POST | `/runs` | `{agent_id, input: {message}, conversation_id?}` → `202 {id, status: "queued"}`. Usa la versión activa salvo que se indique `agent_version_id`. | builder* |
| GET | `/runs` | Filtros: `agent_id`, `status` y rango de fechas. | viewer |
| GET | `/runs/{id}` | Estado, salida, coste, tokens y versión usada. | viewer |
| GET | `/runs/{id}/steps` | Timeline: pasos, tool calls y aprobaciones (desde `run_events`/`tool_calls`). | viewer |
| GET | `/runs/{id}/events` | **SSE** (ver abajo). | viewer |
| POST | `/runs/{id}/cancel` | Cancelación cooperativa → `202`. | builder |
| POST | `/runs/{id}/feedback` | `{score: 1\|-1, comment}` → se guarda y se envía como *score* a Langfuse. | viewer |
| GET | `/approvals?status=pending` | Bandeja de aprobaciones. | approver |
| GET | `/approvals/{id}` | Acción propuesta, argumentos, contexto del run y caducidad. | approver |
| POST | `/approvals/{id}/decision` | `{decision: "approve"\|"reject"\|"edit", edited_args?, reason?}` → `202` y el run se reanuda. | approver |

\* Una opción de configuración del tenant puede permitir ejecutar a `viewer` (caso "usuario final").

### Tiempo real (SSE)

`GET /runs/{id}/events` con `Accept: text/event-stream`.

```
id: 1042
event: step.started
data: {"node":"call_model","step":3}

id: 1043
event: token
data: {"text":"Según la política de devoluciones"}

id: 1050
event: approval.requested
data: {"approval_id":"…","tool":"create_ticket","args":{"title":"…"}}

id: 1077
event: run.completed
data: {"output":"…","cost_usd":0.0123,"total_tokens":8412}
```

Implementación:
1. Al conectar, la API **reenvía primero los eventos persistidos** con `seq > Last-Event-ID` (reconexión sin pérdidas).
2. Después escucha `LISTEN run_events_<run_id>` (o un canal común filtrando por `run_id`) y retransmite. FastAPI devuelve un `StreamingResponse` con media type `text/event-stream` (o la utilidad de `sse-starlette`).
3. Envía un comentario `: ping` cada ~15 s para que proxies y ALB no corten la conexión por inactividad.
4. Cierra el stream con `run.completed`, `run.failed` o `run.cancelled`.
5. Cliente: `@microsoft/fetch-event-source` (o un lector `fetch` + `ReadableStream`), porque `EventSource` no permite enviar `Authorization`.

> Alternativa a `LISTEN/NOTIFY` con muchas réplicas: Redis pub/sub (ver ADR-05). Una conexión de `LISTEN` por réplica de la API (no por cliente) que reparte en memoria a los clientes evita agotar conexiones de Postgres.

## 7. Evaluación y uso

| Método | Ruta | Descripción | Rol |
|---|---|---|---|
| GET/POST | `/eval-datasets` | Listar o crear dataset. | builder |
| POST | `/eval-datasets/{id}/cases` | Añadir casos (o importar JSONL). | builder |
| POST | `/eval-datasets/{id}/runs` | `{agent_version_id, metrics:[…]}` → `202` (job `eval.run`). | builder |
| GET | `/eval-runs/{id}` | Resumen + resultados por caso. | viewer |
| GET | `/eval-runs/compare?a=…&b=…` | Comparativa entre versiones (avanzado). | viewer |
| GET | `/usage?from=&to=&group_by=agent\|model\|day` | Tokens y coste. | admin |
| GET/PATCH | `/tenant/budget` | Presupuesto mensual y alertas. | owner |

## 8. Operación

| Ruta | Uso |
|---|---|
| `GET /healthz` | *Liveness*: el proceso responde. |
| `GET /readyz` | *Readiness*: hay conexión a la base de datos y las migraciones están aplicadas. |
| `GET /api/v1/openapi.json` | Contrato. Swagger UI solo en entornos no productivos. |
