# DATA_MODEL — Modelo de datos

> PostgreSQL 16+ con `pgvector`. ORM: SQLAlchemy 2 + Alembic. Identificadores: UUID (v7 si la versión de Postgres o la librería lo soporta, por su orden temporal; si no, v4).
> Relacionado: [ARCHITECTURE](ARCHITECTURE.md) · [SECURITY](SECURITY.md#3-aislamiento-multi-tenant)

## 1. Convenciones

- Todas las tablas de negocio tienen `tenant_id uuid not null` (excepto `tenants` y `users`) y RLS activado.
- `created_at`, `updated_at timestamptz` en todas las tablas. Se usa borrado lógico (`deleted_at`) solo donde aporta (agentes, KB).
- Estados como `text` + `CHECK` (más fácil de migrar que los `ENUM` de Postgres).
- La configuración flexible va en `jsonb` validado por Pydantic en la aplicación; los campos por los que se filtra van en columnas.
- Las claves foráneas compuestas `(tenant_id, id)` en tablas críticas impiden relacionar filas de tenants distintos incluso con un bug.

## 2. Diagrama entidad-relación

```mermaid
erDiagram
    TENANTS ||--o{ MEMBERSHIPS : has
    USERS ||--o{ MEMBERSHIPS : has
    TENANTS ||--o{ AGENTS : owns
    AGENTS ||--o{ AGENT_VERSIONS : versions
    AGENT_VERSIONS }o--o{ TOOLS : "agent_version_tools"
    AGENT_VERSIONS }o--o{ KNOWLEDGE_BASES : "agent_version_kbs"
    TENANTS ||--o{ MCP_SERVERS : registers
    MCP_SERVERS ||--o{ TOOLS : exposes
    TENANTS ||--o{ KNOWLEDGE_BASES : owns
    KNOWLEDGE_BASES ||--o{ DOCUMENTS : contains
    DOCUMENTS ||--o{ CHUNKS : splits_into
    AGENT_VERSIONS ||--o{ RUNS : executes
    USERS ||--o{ RUNS : starts
    RUNS ||--o{ RUN_EVENTS : emits
    RUNS ||--o{ TOOL_CALLS : performs
    TOOL_CALLS ||--o| APPROVALS : may_require
    RUNS ||--o{ LLM_USAGE : consumes
    RUNS ||--o{ JOBS : scheduled_by
    RUNS ||--o| RUNS : parent_of
    TENANTS ||--o{ EVAL_DATASETS : owns
    EVAL_DATASETS ||--o{ EVAL_CASES : contains
    EVAL_DATASETS ||--o{ EVAL_RUNS : evaluated_in
    EVAL_RUNS ||--o{ EVAL_RESULTS : produces
    EVAL_CASES ||--o{ EVAL_RESULTS : scored_in
    TENANTS ||--o{ AUDIT_LOGS : records

    TENANTS {
        uuid id PK
        text name
        text slug UK
        text plan
        jsonb settings
        numeric monthly_budget_usd
    }
    USERS {
        uuid id PK
        citext email UK
        text password_hash
        bool is_active
    }
    MEMBERSHIPS {
        uuid tenant_id FK
        uuid user_id FK
        text role
    }
    AGENTS {
        uuid id PK
        uuid tenant_id FK
        text name
        uuid current_version_id FK
        timestamptz deleted_at
    }
    AGENT_VERSIONS {
        uuid id PK
        uuid agent_id FK
        int version
        jsonb config
        text system_prompt
        text model_provider
        text model_name
        uuid created_by
    }
    TOOLS {
        uuid id PK
        uuid tenant_id FK
        text name
        text source
        uuid mcp_server_id FK
        jsonb args_schema
        text risk
        bool requires_approval
        bool enabled
    }
    MCP_SERVERS {
        uuid id PK
        uuid tenant_id FK
        text name
        text url
        text transport
        bytea credentials_encrypted
        jsonb tool_allowlist
        text status
    }
    KNOWLEDGE_BASES {
        uuid id PK
        uuid tenant_id FK
        text name
        text embedding_model
        int embedding_dims
    }
    DOCUMENTS {
        uuid id PK
        uuid kb_id FK
        text title
        text storage_key
        text content_hash
        text status
        text error
    }
    CHUNKS {
        uuid id PK
        uuid document_id FK
        uuid tenant_id
        int ordinal
        text content
        vector embedding
        tsvector tsv
        jsonb metadata
    }
    RUNS {
        uuid id PK
        uuid tenant_id FK
        uuid agent_version_id FK
        uuid parent_run_id FK
        text status
        jsonb input
        jsonb output
        text error
        numeric cost_usd
        int total_tokens
    }
    RUN_EVENTS {
        bigint seq PK
        uuid run_id FK
        text type
        jsonb payload
        timestamptz created_at
    }
    TOOL_CALLS {
        uuid id PK
        uuid run_id FK
        text tool_call_id
        text tool_name
        jsonb args
        jsonb result
        text status
        text idempotency_key UK
        int latency_ms
    }
    APPROVALS {
        uuid id PK
        uuid run_id FK
        uuid tool_call_id FK
        text status
        jsonb proposed_args
        jsonb edited_args
        uuid decided_by
        text reason
        timestamptz expires_at
    }
    LLM_USAGE {
        uuid id PK
        uuid run_id FK
        text provider
        text model
        int input_tokens
        int output_tokens
        int cached_tokens
        numeric cost_usd
    }
    JOBS {
        uuid id PK
        uuid tenant_id
        text kind
        uuid run_id
        text status
        int attempts
        timestamptz run_after
        timestamptz lease_until
        text locked_by
    }
    EVAL_DATASETS {
        uuid id PK
        uuid tenant_id
        text name
        text kind
    }
    EVAL_CASES {
        uuid id PK
        uuid dataset_id FK
        jsonb input
        text expected_output
        jsonb expected_tools
        jsonb context
    }
    EVAL_RUNS {
        uuid id PK
        uuid dataset_id FK
        uuid agent_version_id FK
        text status
        jsonb summary
    }
    EVAL_RESULTS {
        uuid id PK
        uuid eval_run_id FK
        uuid case_id FK
        uuid run_id FK
        jsonb scores
        bool passed
    }
    AUDIT_LOGS {
        bigint id PK
        uuid tenant_id
        uuid actor_id
        text action
        text entity
        uuid entity_id
        jsonb diff
    }
```

## 3. Entidades clave y decisiones

### Identidad
- `users` es global: un usuario puede pertenecer a varios tenants. El rol vive en `memberships.role` ∈ {`owner`, `admin`, `builder`, `approver`, `viewer`}.

### Agentes
- `agents` es el contenedor estable (nombre, URL); `agent_versions` es una instantánea inmutable. Publicar un cambio crea una nueva versión y mueve `current_version_id`.
- Las relaciones con herramientas y KB son por versión (`agent_version_tools`, `agent_version_kbs`), para que una versión antigua siga siendo reproducible.

### Herramientas y MCP
- `tools` unifica las herramientas *builtin* (sembradas por migración por tenant o como catálogo global) y las MCP (descubiertas y aprobadas por el admin).
- `mcp_servers.credentials_encrypted` usa cifrado de sobre (KMS en AWS, clave local con Fernet en desarrollo). Nunca se devuelve por la API.

### Conocimiento
```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE chunks (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  kb_id uuid NOT NULL,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ordinal int NOT NULL,
  content text NOT NULL,
  embedding vector(768) NOT NULL,           -- dims según embedding_model (768 = nomic-embed-text local; 1536 = OpenAI 3-small)
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
  metadata jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON chunks USING gin (tsv);
CREATE INDEX ON chunks (tenant_id, kb_id);
```
- `tenant_id` y `kb_id` se desnormalizan en `chunks` para filtrar sin JOIN y aplicar RLS.
- Configuración de búsqueda de texto: `'simple'` es neutral; si el contenido es mayoritariamente en español, usar `'spanish'` (con stemming). Se puede guardar por KB.
- Una sola dimensión de vector por tabla. Si se admiten varios modelos de embeddings con dimensiones distintas, se usan tablas o columnas separadas o una dimensión fija (p. ej. reduciendo dimensiones, como permiten los modelos `text-embedding-3-*`).

### Ejecuciones
- `runs.status` ∈ {`queued`, `running`, `waiting_approval`, `succeeded`, `failed`, `cancelled`}.
- `run_events` es **append-only** con `seq bigserial`. Es la fuente del stream SSE (permite reanudar con `Last-Event-ID = seq`) y el registro de auditoría funcional. Tipos: `run.started`, `step.started`, `token`, `tool.called`, `tool.result`, `approval.requested`, `approval.decided`, `warning`, `run.completed`, `run.failed`.
  - Los eventos `token` son muy numerosos: se **agregan** (p. ej. cada 50–100 ms) antes de persistirse, o se emiten solo por NOTIFY sin persistir (el texto final queda en el evento del paso). Recomendación: persistir pasos y no tokens individuales.
- `tool_calls.idempotency_key = run_id || ':' || tool_call_id`, con restricción única: garantiza que una herramienta `write` no se ejecute dos veces al reanudar.
- `parent_run_id` permite rastrear subagentes (multiagente).

### Cola
```sql
-- Toma de un job (worker)
UPDATE jobs SET status='running', lease_until=now()+interval '60 seconds',
                locked_by=$1, attempts=attempts+1
WHERE id = (
  SELECT id FROM jobs
  WHERE status='queued' AND run_after <= now()
     OR (status='running' AND lease_until < now())
  ORDER BY run_after
  FOR UPDATE SKIP LOCKED
  LIMIT 1)
RETURNING *;
```
- `kind` ∈ {`run.start`, `run.resume`, `document.ingest`, `eval.run`, `approvals.expire`}.
- Alternativa si no quieres escribir la cola: **Procrastinate** (cola de tareas Python sobre Postgres) o **pgmq**. Escribirla tú son unas 100 líneas y es un buen tema de entrevista; usar una librería es más robusto. Recomendación: implementarla en la Fase 2 y valorar migrar después.

### Tablas gestionadas por LangGraph
- `AsyncPostgresSaver.setup()` crea sus propias tablas de checkpoints (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes` y la de migraciones). ⚠️ Verificar los nombres en tu versión.
- **No tienen `tenant_id`**, así que no pueden protegerse con RLS. Mitigación:
  1. Se crean en un esquema separado (`langgraph`) accesible solo por el rol del worker.
  2. El `thread_id` siempre es un `run_id` (o `conversation_id`) que la API ya ha autorizado contra `runs` (con RLS).
  3. La API nunca lee checkpoints directamente por un `thread_id` recibido del cliente: siempre resuelve primero el run con RLS.
- Lo mismo aplica a `PostgresStore` (memoria a largo plazo): el namespace siempre empieza por `tenant_id`, fijado por el servidor y nunca por el usuario.

### Uso y coste
- `llm_usage` tiene una fila por llamada LLM, a partir de `AIMessage.usage_metadata` (tokens de entrada, salida y caché).
- El precio por modelo vive en una tabla `model_prices` (o en configuración) con `valid_from`: los precios cambian y el coste histórico no debe recalcularse.
- `runs.cost_usd` y `total_tokens` son agregados que se actualizan al cerrar el run (para listados rápidos).

## 4. Índices y retención
| Tabla | Índices | Retención |
|---|---|---|
| `runs` | `(tenant_id, created_at desc)`, `(tenant_id, status)` | Indefinida (pequeña) |
| `run_events` | `(run_id, seq)` | 90 días; después se archivan en S3 (avanzado: particionado mensual) |
| `jobs` | Parcial `WHERE status IN ('queued','running')` | Borrar completados a los 7 días |
| `llm_usage` | `(tenant_id, created_at)` | Indefinida (facturación y analítica) |
| Checkpoints LangGraph | Los de la librería | Borrar threads de runs terminados tras N días |
