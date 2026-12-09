# AGENT_DESIGN — Agentes, Agent Loop, herramientas, MCP, RAG y memoria

> Relacionado: [ARCHITECTURE](ARCHITECTURE.md) · [DATA_MODEL](DATA_MODEL.md) · [SECURITY](SECURITY.md)
> APIs de LangGraph citadas (contrastadas con docs.langchain.com el 2026-12-06): `StateGraph(state_schema, context_schema)`, `add_conditional_edges`, `interrupt`, `Command(resume=…)`, checkpointers Postgres, `Store`, `stream_mode`, `version="v2"`, `durability`, `RetryPolicy`. Fija versiones (`langgraph>=1.1` para el formato de stream v2) y revisa el changelog al actualizar: la API evoluciona rápido.

---

## 1. Qué es un "agente" en esta plataforma

Un agente es **configuración, no código**. El tenant crea un `agent`, cuyos cambios se guardan como `agent_versions` **inmutables**:

```yaml
name: "Soporte L1"
model: { provider: anthropic, name: "<modelo principal>", temperature: 0.2, max_tokens: 2048 }
fallback_model: { provider: openai, name: "<modelo alternativo>" }
system_prompt: "Eres un agente de soporte… Cita siempre las fuentes."
tools: [search_knowledge_base, http_get, create_ticket, "mcp:jira/*"]
knowledge_bases: [kb_politicas, kb_producto]
limits: { max_steps: 15, max_tokens_per_run: 60000, max_cost_usd: 0.50 }
approval_policy: { default: by_risk_level, always_require: [create_ticket] }
sub_agents: []          # avanzado: agentes que puede invocar
```

El **runtime** (`modules/runtime`) lee la versión y construye el grafo en tiempo de ejecución. Un único grafo parametrizado sirve para todos los agentes, sin generar código por agente.

Por qué versiones inmutables: un run siempre referencia la versión exacta con la que se ejecutó. Esto permite reproducirlo, auditarlo y comparar evals entre versiones ("la v7 bajó la fidelidad un 8 %").

---

## 2. Patrón de agente elegido

Siguiendo la recomendación de Anthropic en *Building effective agents* (empezar por lo más simple y añadir complejidad solo cuando mejora resultados medibles):

| Nivel | Patrón | Fase |
|---|---|---|
| 1 | **Tool-calling loop (ReAct)**: el LLM decide qué herramienta usar y observa el resultado hasta terminar | MVP |
| 2 | **Workflow determinista + LLM** (p. ej. ingesta, clasificación → enrutado) | MVP, donde aplique |
| 3 | **Plan-and-execute**: plan explícito en el estado, ejecución paso a paso y replanificación | Avanzado |
| 4 | **Supervisor multiagente**: un orquestador delega en subagentes especializados | Avanzado |

"Interpretar objetivos y planificar" se cubre en el MVP con el razonamiento del modelo dentro del bucle (los modelos actuales planifican bien de forma implícita). El plan explícito (nivel 3) se añade cuando se necesite **mostrar y auditar** el plan o **aprobarlo** antes de ejecutarlo.

---

## 3. El Agent Loop en LangGraph

### 3.1 Estado

```python
from typing import Annotated, TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import AnyMessage

class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]  # reducer: añade, no reemplaza
    run_id: str
    tenant_id: str
    step_count: int
    pending_tool_calls: list[dict]     # tool calls que la política está evaluando
    approval_decisions: dict[str, dict]  # tool_call_id -> {decision, edited_args}
    plan: list[dict] | None            # avanzado (plan-and-execute)
    usage: dict                        # tokens/coste acumulados
```

Regla: en el estado solo va **lo que el grafo necesita para decidir**. Los datos estáticos del run (tenant, `agent_version`, clientes de BD o HTTP) van en el **runtime context**: se declaran con `StateGraph(AgentState, context_schema=RunContext)`, se pasan con `graph.astream(..., context=RunContext(...))` y se leen en los nodos con `Runtime[RunContext]`. Este mecanismo sustituye al antiguo patrón de `config["configurable"]` para datos de aplicación (`thread_id` sigue yendo en `config`).

### 3.2 Grafo

```mermaid
flowchart TD
    S([START]) --> P[prepare_context<br/>system prompt + memoria]
    P --> A[call_model<br/>LLM con tools enlazadas]
    A --> R{route_after_model}
    R -- "sin tool_calls" --> F[finalize<br/>respuesta + uso]
    R -- "límite de pasos/coste" --> F
    R -- "tool_calls" --> PC[policy_check<br/>clasifica riesgo]
    PC -- "todas seguras" --> T[execute_tools]
    PC -- "alguna sensible" --> H[human_approval<br/>interrupt]
    H -- "aprobada / editada" --> T
    H -- "rechazada" --> RJ[inject_rejection<br/>ToolMessage de rechazo]
    RJ --> A
    T --> A
    F --> E([END])
```

| Nodo | Responsabilidad | Notas |
|---|---|---|
| `prepare_context` | Construye el system prompt (agente + fecha + reglas) e inyecta memoria a largo plazo (avanzado). | Solo al inicio. |
| `call_model` | `model.bind_tools(tools).ainvoke(messages)`, acumula `usage_metadata`. | `RetryPolicy` ante errores transitorios del proveedor, con fallback de modelo. |
| `route_after_model` | Arista condicional: ¿hay `tool_calls`? ¿se superaron `max_steps` o el presupuesto? | Función pura y testeable. |
| `policy_check` | Para cada tool call: herramienta permitida para el agente, validación de argumentos con Pydantic y nivel de riesgo. | Determinista, sin LLM. |
| `human_approval` | Llama a `interrupt({...})` con las acciones que requieren decisión. | Ver §6. |
| `execute_tools` | Ejecuta en paralelo las herramientas aprobadas, con timeout e idempotencia, y devuelve `ToolMessage`s. | Los errores se devuelven al LLM como `ToolMessage` con estado de error, sin romper el grafo. |
| `inject_rejection` | Añade un `ToolMessage` "El usuario rechazó esta acción: motivo…". | El LLM puede replanificar. |
| `finalize` | Escribe el resultado, cierra el uso y emite el evento `run.completed`. | |

> **Por qué no usar directamente el agente prebuilt** (`create_agent` de LangChain 1.x con `HumanInTheLoopMiddleware`, que admite `interrupt_on` por herramienta, decisiones aprobar/editar/rechazar y, en versiones recientes, predicados por argumentos y modo `per_call`): es la mejor opción para prototipar la Fase 1. Aun así, un grafo propio deja explícitos política por riesgo, presupuestos, idempotencia y eventos, que son justo lo que se defiende en una entrevista. Conviene conocer ambos y saber explicar cuándo elegir cada uno.

### 3.3 Ejecución, límites y streaming

```python
config = {
    "configurable": {"thread_id": run.id},          # un run = un thread
    "recursion_limit": agent.limits.max_steps * 3,  # red de seguridad de LangGraph
    "callbacks": [langfuse_handler],                # langfuse.langchain.CallbackHandler
}
async for part in graph.astream(
    inputs, config,
    context=RunContext(tenant_id=run.tenant_id, agent_version=version),
    stream_mode=["updates", "messages", "custom"],
    version="v2",          # StreamPart homogéneo: {"type", "ns", "data"}
    durability="sync",     # ver §8
):
    await events.emit(run.id, part)  # -> run_events + pg_notify
```

- `updates` → pasos del grafo (timeline en la UI).
- `messages` → tokens del LLM (texto en vivo).
- `custom` → eventos propios, como progreso de una herramienta (`get_stream_writer()`).
- Existen también `values`, `checkpoints`, `tasks` y `debug` (los dos primeros útiles para depurar). Con `version="v2"` las interrupciones aparecen en el campo `interrupts` de las partes `values`; con `invoke(..., version="v2")`, en `.interrupts` del resultado. LangGraph también ofrece `stream_events(..., version="v3")`, poco documentado aún. ⚠️ No basar el diseño en él todavía.
- Límite doble: `step_count` en el estado (límite de negocio, mensaje claro) y `recursion_limit` (red de seguridad, lanza `GraphRecursionError`).

---

## 4. Herramientas

### 4.1 Contrato de herramienta

Toda herramienta, sea nativa o MCP, se registra en el **Tool Registry** con metadatos de plataforma:

```python
class ToolSpec(BaseModel):
    name: str                       # único por tenant: "create_ticket", "mcp.jira.create_issue"
    description: str                # lo que lee el LLM: preciso y con cuándo NO usarla
    args_schema: type[BaseModel]    # validación estricta de argumentos
    risk: Literal["read", "write", "destructive"]
    requires_approval: bool | None  # None = derivado de risk
    timeout_s: float = 30
    idempotent: bool = False
    source: Literal["builtin", "mcp"]
```

**Política por defecto:** `read` se ejecuta sin aprobación; `write` y `destructive` requieren aprobación, salvo que el admin del tenant las marque como seguras para un agente concreto. Las herramientas MCP entran como `write` hasta que se clasifiquen.

### 4.2 Herramientas built-in del MVP

| Herramienta | Riesgo | Propósito |
|---|---|---|
| `search_knowledge_base` | read | RAG (ver §7). Usar RAG como herramienta permite que el agente decida cuándo y qué buscar (*agentic RAG*). |
| `http_get` | read | Consultar APIs externas de una lista de dominios permitidos por tenant, con protección SSRF. |
| `create_ticket` | write | Herramienta de ejemplo con efectos (sistema simulado propio): sirve para demostrar HITL. |
| `send_email` (simulado) | write | Ídem. Registra el email en BD en lugar de enviarlo. |
| `calculator` / `current_time` | read | Triviales; útiles para tests deterministas. |

### 4.3 Buenas prácticas de diseño de herramientas
- Pocas herramientas y bien descritas. Con más de 15–20 herramientas, el modelo elige peor.
- Nombres y argumentos autoexplicativos. Devolver resultados **compactos** (truncar y paginar) para no inflar el contexto.
- Errores como texto útil para el LLM ("El ticket no existe; usa search_tickets primero"), no como trazas de excepción.
- **Idempotencia:** clave `run_id:tool_call_id` en herramientas `write`, porque un nodo puede re-ejecutarse al reanudar (§8).

---

## 5. MCP (Model Context Protocol)

### 5.1 Conceptos que hay que dominar (especificación **2026-07-28**, la vigente a 2026-12-06)
- **Roles:** *host* (nuestra plataforma), *client* (una conexión por servidor) y *server* (expone capacidades).
- **Primitivas del servidor:** `tools` (acciones), `resources` (datos legibles por URI) y `prompts` (plantillas).
- **Transportes:** `stdio` (proceso local) y **Streamable HTTP** (remoto). El antiguo HTTP+SSE está formalmente deprecado.
- **Protocolo sin estado (novedad de 2026-07-28):** desaparecen el handshake `initialize` y la cabecera `Mcp-Session-Id`. Cada petición lleva versión de protocolo y capacidades del cliente en `_meta`, y los servidores implementan `server/discover`. Si un servidor necesita estado entre llamadas, usa *handles* explícitos como argumentos de tool.
- **Multi Round-Trip Requests (MRTR):** en lugar de peticiones iniciadas por el servidor (`elicitation/create`, `sampling/createMessage`…), el servidor responde `resultType: "input_required"` y el cliente reintenta con `inputResponses`. Encaja de forma natural con nuestro HITL: un `input_required` se puede tratar como una interrupción más.
- **Deprecado:** *sampling*, *roots* y *logging* (no implementarlos), Dynamic Client Registration (sustituido por *Client ID Metadata Documents*). *Tasks* pasa a ser una extensión oficial (`io.modelcontextprotocol/tasks`).
- **Caché:** `tools/list` devuelve `ttlMs` y `cacheScope`, y los servidores deberían listar las tools en orden determinista (mejora el *prompt caching*).
- **Observabilidad:** convención para propagar contexto OpenTelemetry (`traceparent`) en `_meta`.
- **Autorización** en HTTP basada en OAuth 2.1. Los clientes deben validar `iss` (RFC 9207) y asociar las credenciales al servidor de autorización que las emitió.
- Muchos servidores MCP existentes siguen implementando 2025-06-18 o 2025-11-25, así que el cliente debe negociar versión. Esto es responsabilidad del SDK y del adaptador. ⚠️ Verificar qué revisiones soportan las versiones que instales.

### 5.2 Integración

```mermaid
flowchart LR
    subgraph Worker
        RT[Runtime del agente] --> REG[Tool Registry]
        REG --> NAT[Tools nativas]
        REG --> AD["Adaptador MCP<br/>langchain.mcp MCPAdapter"]
    end
    AD -- "Streamable HTTP + token" --> M1[MCP server: Jira]
    AD -- "Streamable HTTP + token" --> M2[MCP server: GitHub]
    AD -- "Streamable HTTP" --> M3["MCP server propio<br/>(demo: CRM simulado)"]
```

1. El admin del tenant registra un `mcp_server` (URL, credenciales cifradas y allowlist de tools).
2. Al iniciar un run, el runtime lista las tools de los servidores que usa el agente (`async with MCPAdapter(config) as a: await a.list_tools()`, o `MultiServerMCPClient(...).get_tools()` con el paquete antiguo), filtra por la allowlist, les aplica prefijo (`mcp.<server>.<tool>`) y las envuelve en `ToolSpec` con riesgo por defecto `write`. Las credenciales se inyectan como cabeceras o con `httpx.Auth` y nunca pasan por el LLM.
3. Las *tool annotations* MCP (`readOnlyHint`, `destructiveHint`…) se muestran al admin como **sugerencia**. La especificación indica que no deben considerarse fiables si el servidor no es de confianza.
4. La lista de tools se cachea por servidor respetando el `ttlMs` que devuelve el servidor, para no listar en cada run.
5. `langchain.mcp` (beta) aún **no** soporta prompts ni resources. Si se necesitan resources, se usa directamente el SDK oficial de MCP dentro de `modules/mcp`.
6. **Demo del portfolio:** construir un servidor MCP propio pequeño con el SDK oficial de Python (`FastMCP`) que simule un CRM. Así se demuestra el protocolo en ambos lados.

**Avanzado:** exponer la propia plataforma como servidor MCP ("ejecutar agente X", "consultar KB"), de modo que Claude Desktop o un IDE puedan usarla.

---

## 6. Human-in-the-loop

LangGraph ofrece `interrupt(value)`: pausa el grafo, guarda el checkpoint y devuelve `value` al llamador. Se reanuda invocando el grafo con `Command(resume=respuesta)` y el mismo `thread_id`.

```python
from langgraph.types import interrupt, Command

def human_approval(state: AgentState):
    pending = [tc for tc in state["pending_tool_calls"] if tc["requires_approval"]]
    decision = interrupt({"type": "tool_approval", "actions": pending})
    # La ejecución continúa aquí al reanudar; `decision` es el valor de Command(resume=...)
    return {"approval_decisions": decision}
```

Flujo de plataforma:
1. El worker detecta la interrupción (con `version="v2"`, en el campo `interrupts` del stream; cada interrupción tiene un `id`), crea filas en `approvals`, marca el run como `waiting_approval` y emite el evento `approval.requested`. **El worker queda libre**: no hay hilo bloqueado esperando.
2. El usuario decide (`approve` / `reject` / `edit` con argumentos modificados) mediante `POST /approvals/{id}/decision`.
3. La API valida permisos (rol `approver`), guarda la decisión y encola un job `resume`.
4. Un worker ejecuta `graph.ainvoke(Command(resume=decisions), config)`.

Si hay varias interrupciones pendientes a la vez (p. ej. nodos en paralelo), se reanudan juntas con `Command(resume={interrupt_id: valor, ...})`. La documentación desaconseja llamar a `interrupt()` dentro de bucles no deterministas: para validar entradas se usa una arista condicional.

**Detalle clave (pregunta habitual de entrevista, confirmado en la documentación):** al reanudar, LangGraph **re-ejecuta el nodo que llamó a `interrupt()` desde el principio**. Todo lo que haya antes del `interrupt` en ese nodo debe ser idempotente y sin efectos secundarios. Por eso la aprobación está en un nodo dedicado y las herramientas se ejecutan en otro.

Caducidad: las aprobaciones tienen `expires_at`. Un job periódico marca como `expired` las vencidas y reanuda con "rechazado por timeout".

---

## 7. RAG y gestión del conocimiento

### 7.1 Ingesta (job asíncrono en el worker)

```mermaid
flowchart LR
    U[Upload] --> S[(Blob storage)]
    S --> P["Parse<br/>PDF / MD / HTML / TXT"]
    P --> C["Chunking<br/>recursivo por estructura<br/>~500-800 tokens, solape ~10-15%"]
    C --> E["Embeddings en lotes<br/>Ollama local (gratis) u OpenAI"]
    E --> V[("chunks<br/>vector + tsvector + metadata")]
```

- **Deduplicación** por hash SHA-256 del contenido: si no cambia, no se re-embebe (ahorra coste).
- **Metadatos** por chunk: `document_id`, título, sección o encabezado, página y `tenant_id`. Permiten citas y filtros.
- **Versionado de embeddings:** se guarda `embedding_model` en la KB. Cambiar de modelo implica re-indexar (no se mezclan vectores de modelos distintos).
- **Modelo por defecto (coste cero):** `OllamaEmbeddings` con un modelo local pequeño como `nomic-embed-text` (768 dimensiones). Es más lento que una API, pero con unos pocos cientos de documentos va de sobra. Comparar en la F3 un modelo local frente a `text-embedding-3-small` con tu dataset de retrieval es un buen experimento para el portfolio (cuesta céntimos).
- Estados del documento: `uploaded → processing → ready | failed`, con el error guardado.

### 7.2 Recuperación (herramienta `search_knowledge_base`)
1. **Búsqueda híbrida:** vectorial (pgvector, distancia coseno `<=>`) + texto completo de Postgres (`tsvector` / `websearch_to_tsquery`), fusionadas con **Reciprocal Rank Fusion (RRF)**. La híbrida mejora mucho con nombres propios, códigos y siglas, donde los embeddings fallan.
2. **Filtro obligatorio** por `tenant_id` y por las KB del agente (además de RLS).
3. **Índice HNSW** sobre el vector. Con filtros muy selectivos, HNSW puede devolver menos de `k` resultados (*overfiltering*, porque el filtro se aplica después del escaneo del índice). pgvector ≥ 0.8.0 lo mitiga con *iterative index scans*: `SET LOCAL hnsw.iterative_scan = relaxed_order` (por defecto `off`; límite con `hnsw.max_scan_tuples`, 20.000 por defecto). Ojo: en tablas pequeñas el planificador puede no usar el índice, así que para probarlo hay que forzarlo. ⚠️ Verificar la versión de pgvector disponible en tu versión de RDS.
4. Devolver `top_k` (≈ 5–8) chunks con **identificadores de cita**. El prompt exige citar `[doc:chunk]` y la UI enlaza al documento.
5. **Avanzado:** re-ranking con un *cross-encoder* o un servicio de rerank, *query rewriting*, y *contextual retrieval* (añadir a cada chunk un resumen de su contexto, técnica publicada por Anthropic).

### 7.3 Evaluación del RAG
Separar **retrieval** (¿se recuperó el chunk correcto? métricas *contextual recall/precision*, *hit rate*, *MRR*) de **generación** (*faithfulness*, *answer relevancy*). Ver [EVALUATION](EVALUATION.md).

---

## 8. Persistencia, memoria y recuperación

| Tipo | Qué es | Implementación |
|---|---|---|
| **Memoria de trabajo (corto plazo)** | Mensajes y estado de un run/conversación | Estado del grafo + `AsyncPostgresSaver` (`thread_id = run_id`, o `conversation_id` en modo chat multi-turno). |
| **Historial / episódica** | Qué hizo el agente en runs anteriores | Tablas `runs` + `run_events` (consultables y auditables). |
| **Memoria a largo plazo** (avanzado) | Hechos o preferencias aprendidas entre runs | LangGraph `Store` (`PostgresStore`) con namespace `(tenant_id, agent_id, user_id)`; búsqueda semántica opcional. |
| **Conocimiento** | Documentos de la empresa | RAG (§7). |

**Gestión de ventana de contexto:** en conversaciones largas se recortan mensajes antiguos (`trim_messages`) o se resumen en un nodo `summarize` cuando se supera un umbral de tokens. Se aprovecha el *prompt caching* del proveedor manteniendo estable el prefijo (system prompt + definiciones de herramientas).

### Recuperación ante fallos

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: worker toma el job
    running --> waiting_approval: interrupt()
    waiting_approval --> queued: decisión recibida (job resume)
    running --> succeeded
    running --> failed: error no recuperable / límite
    running --> queued: lease expirado (worker caído)
    queued --> cancelled
    running --> cancelled: cancelación cooperativa
    waiting_approval --> cancelled
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
```

- El worker renueva el *lease* del job cada N segundos. Si caduca, otro worker lo toma y llama a `graph.ainvoke(None, config)` con el mismo `thread_id`: LangGraph continúa desde el **último checkpoint**.
- Los pasos ya completados no se repiten; el nodo en curso sí puede repetirse, de ahí la idempotencia de las herramientas (`run_id:tool_call_id`).
- **Cancelación cooperativa:** la API marca `cancel_requested`; el worker lo comprueba entre nodos y en el stream.
- **Durabilidad de checkpoints** (parámetro `durability` en `invoke`/`stream`, que sustituye a `checkpoint_during`):
  - `"exit"`: solo persiste al terminar, fallar o interrumpirse. Es el más rápido, pero un *crash* a mitad pierde el progreso.
  - `"async"`: persiste en segundo plano mientras ejecuta el paso siguiente. Hay un riesgo pequeño de perder el último checkpoint si el proceso cae.
  - `"sync"`: persiste antes de cada paso siguiente. Es el más durable, con algo más de latencia.
  - **Decisión:** `durability="sync"` siempre de forma explícita. La latencia de una escritura en Postgres es despreciable frente a una llamada LLM, y la reanudación tras fallo es un requisito. Las fuentes no coinciden sobre el valor por defecto, otra razón para fijarlo explícitamente.

---

## 9. Multiagente (avanzado)

**Patrón: supervisor con subagentes como herramientas.** El agente principal ve cada subagente como una herramienta (`delegate_to_research_agent(task)`). El subagente es un subgrafo con su propio prompt, sus herramientas y su límite de pasos, y devuelve un resultado resumido.

```mermaid
flowchart TD
    SUP[Supervisor] -- "tool: research(task)" --> RA[Research agent<br/>RAG + http_get]
    SUP -- "tool: ops(task)" --> OA[Ops agent<br/>MCP Jira + create_ticket]
    RA --> SUP
    OA --> SUP
    SUP --> OUT[Respuesta final]
```

Por qué este patrón y no un *swarm* o *handoffs* libres: es el más fácil de razonar, limitar y trazar. El presupuesto del subagente se descuenta del run padre y la política de aprobación se hereda. Para trabajo paralelo (p. ej. investigar N temas) se usa la API `Send` de LangGraph (*map-reduce*).

Antes de añadir multiagente hay que demostrarlo con una eval: ¿mejora la tasa de éxito frente a un único agente con todas las herramientas? Si no mejora, no se añade. Es un argumento muy valorado en entrevistas.

---

## 10. Gestión de errores dentro del agente

| Error | Estrategia |
|---|---|
| Rate limit / 5xx del LLM | `RetryPolicy` del nodo con backoff exponencial y jitter; después, modelo de fallback. |
| Argumentos de herramienta inválidos | Validación Pydantic → `ToolMessage` de error → el LLM corrige (cuenta como paso). |
| Timeout o error de herramienta | `ToolMessage` con un error accionable; tras N fallos seguidos de la misma tool, se desactiva para el run. |
| Servidor MCP caído | Se excluyen sus tools del run y se emite un evento `warning`; no falla el run. |
| Bucle infinito | `max_steps` + `recursion_limit` + detección de tool calls repetidas idénticas. |
| Presupuesto agotado | `route_after_model` → `finalize` con estado `failed` y motivo `budget_exceeded`. |
| Contexto excedido | Recorte o resumen; si no basta, el run falla con mensaje claro. |
