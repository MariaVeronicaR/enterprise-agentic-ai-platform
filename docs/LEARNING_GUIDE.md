# LEARNING_GUIDE — Qué estudiar para dominar (y defender) esta arquitectura

> Organizada por área en el orden del [ROADMAP](ROADMAP.md). Para cada área: **conceptos**, **fuentes oficiales**, **ejercicio** y **preguntas de entrevista** que deberías poder responder.
> Las URLs son las de la documentación oficial, contrastadas el 2026-12-06 (ver [Fuentes verificadas](#fuentes-verificadas-2026-12-06) al final). Algunos sitios se reorganizan con frecuencia: la documentación de LangChain/LangGraph está en `docs.langchain.com` y la de la API de Claude en `platform.claude.com/docs`. Si un enlace falla, busca la sección por su nombre en el sitio oficial.

---

## 1. Fundamentos de LLM aplicados
- **Conceptos:** tokens y ventana de contexto, temperatura, structured outputs, tool/function calling, prompt caching, streaming, límites de tasa, coste por token, alucinaciones.
- **Fuentes:**
  - Anthropic: platform.claude.com/docs (Tool use, Prompt caching —automático y por breakpoints—, Prompt engineering, Streaming).
  - OpenAI: platform.openai.com/docs (Function calling, Structured outputs, Prompt caching, Batch).
  - Libro: *AI Engineering* — Chip Huyen (O'Reilly, 2025).
- **Ejercicio:** implementa con cada SDK nativo una llamada con una tool y compara los formatos (`tool_use` frente a `tool_calls`).
- **Entrevista:** ¿qué ocurre exactamente en una llamada con tool calling? ¿Cómo reduces el coste y la latencia de un prompt largo y repetido? ¿Qué significa realmente `temperature=0`?

## 2. Agentes y patrones agénticos
- **Conceptos:** workflow frente a agente, ReAct, prompt chaining, routing, paralelización, orchestrator-workers, evaluator-optimizer, plan-and-execute, *agents as tools*, *excessive agency*.
- **Fuentes:**
  - Anthropic — *Building effective agents* (anthropic.com/engineering/building-effective-agents).
  - Anthropic Engineering blog: artículos sobre sistemas multiagente, herramientas para agentes y *context engineering*.
  - OpenAI — *A practical guide to building agents* (PDF).
  - Paper ReAct (Yao et al., 2022).
- **Ejercicio:** el bucle de agente "a mano" de la F1.
- **Entrevista:** ¿cuándo **no** usarías un agente? ¿Cómo evitas bucles infinitos? ¿Por qué un supervisor y no un swarm? ¿Cómo decides cuántas herramientas exponer?

## 3. LangGraph
- **Conceptos:** `StateGraph`, estado y reducers (`add_messages`), runtime context (`context_schema`, `context=`, `Runtime`), nodos y aristas condicionales, `Command`, checkpointers y `thread_id`, *super-steps*, `interrupt()` y reanudación (re-ejecución del nodo; varias interrupciones por id), modos de streaming y formato `version="v2"`, `Store` (memoria a largo plazo), subgrafos, `Send`, `RetryPolicy`, `recursion_limit`, `durability` (`exit` / `async` / `sync`), *time travel* (reanudar desde un checkpoint anterior). En LangChain 1.x: `create_agent` y *middleware* (`HumanInTheLoopMiddleware`).
- **Fuentes:** docs.langchain.com/oss/python/langgraph/ (Overview, Graph API, Persistence, Durable execution, Interrupts, Streaming, Memory, Subgraphs, Multi-agent) y docs.langchain.com/oss/python/langchain/ (Agents, Middleware, Human-in-the-loop, Runtime, MCP). Repositorio `langchain-ai/langgraph` (ejemplos y changelog). Curso gratuito *Introduction to LangGraph* (LangChain Academy).
- **Ejercicio:** grafo con un `interrupt` que pausas, reanudas en **otro proceso** con el mismo `thread_id`, e inspeccionas el historial de checkpoints (`get_state_history`).
- **Entrevista:** ¿qué guarda un checkpoint y cuándo? ¿Qué pasa con los efectos secundarios cuando un nodo se re-ejecuta tras un `interrupt` o un fallo? ¿Diferencia entre memoria de thread (checkpointer) y Store? ¿Por qué LangGraph frente a un bucle propio u OpenAI Agents SDK?

## 4. MCP (Model Context Protocol)
- **Conceptos:** host, client y server; tools, resources y prompts; JSON-RPC 2.0; transportes stdio y Streamable HTTP. Novedades de la revisión **2026-07-28**: protocolo *stateless* (sin `initialize` ni `Mcp-Session-Id`, `_meta` por petición, `server/discover`), *Multi Round-Trip Requests* (`input_required`), `subscriptions/listen`, `resultType`, caché (`ttlMs`, `cacheScope`), extensión *tasks*; deprecados *sampling*, *roots*, *logging* y Dynamic Client Registration. También: autorización OAuth 2.1 (validación de `iss`, Client ID Metadata Documents), tool annotations y riesgos (tool poisoning, *confused deputy*, inyección). Conviene saber explicar **por qué** pasó a ser stateless: escalado horizontal y servidores detrás de balanceadores sin sesiones pegajosas.
- **Fuentes:** modelcontextprotocol.io/specification/2026-07-28 (y su *changelog*; Security Best Practices); SDK oficial `modelcontextprotocol/python-sdk` (FastMCP); docs.langchain.com/oss/python/langchain/mcp (`langchain.mcp`) y `langchain-ai/langchain-mcp-adapters`.
- **Ejercicio:** escribe un servidor MCP (CRM simulado) y conéctalo con el MCP Inspector y con Claude Desktop **antes** de integrarlo en la plataforma.
- **Entrevista:** ¿qué aporta MCP frente a definir tools propias? ¿Por qué no permitir stdio en un SaaS multi-tenant? ¿Cómo te proteges de un servidor MCP malicioso?

## 5. RAG y búsqueda
- **Conceptos:** embeddings y similitud, chunking (tamaño, solape, por estructura), ANN (HNSW: `m`, `ef_construction`, `ef_search`; IVFFlat: `lists`, `probes`), filtrado y su efecto en el recall, búsqueda léxica (BM25/tsvector), búsqueda híbrida y RRF, re-ranking, *contextual retrieval*, métricas (recall@k, precision@k, MRR, nDCG, faithfulness).
- **Fuentes:** README de `pgvector/pgvector` (índices, filtrado, *iterative index scans*); documentación de PostgreSQL *Full Text Search*; Anthropic — *Introducing Contextual Retrieval*; OpenAI — guía de Embeddings.
- **Ejercicio:** mide recall@5 con vectorial, léxica e híbrida sobre tu dataset y documenta la tabla.
- **Entrevista:** ¿por qué pgvector y no Pinecone o Qdrant? ¿Qué pasa con HNSW cuando filtras por tenant? ¿Cómo eliges el tamaño de chunk? ¿Cómo detectas que el fallo está en el retrieval y no en la generación?

## 6. Backend: FastAPI, async y PostgreSQL
- **Conceptos:** async/await y el event loop (y qué lo bloquea), inyección de dependencias de FastAPI, Pydantic v2, SQLAlchemy 2 async, pools de conexiones, transacciones e aislamiento, migraciones *expand/contract*, `FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY`, SSE, idempotencia, RFC 9457.
- **Fuentes:** fastapi.tiangolo.com (Tutorial, Advanced: Dependencies, Security/OAuth2 con JWT, Lifespan, Testing); docs.sqlalchemy.org (2.0, asyncio); postgresql.org/docs/current (SELECT … FOR UPDATE, NOTIFY, Row Security Policies); MDN — *Server-sent events*. Libro: *Designing Data-Intensive Applications* — Martin Kleppmann (caps. transacciones y colas).
- **Ejercicio:** cola con `SKIP LOCKED` + un test con 3 workers concurrentes y 100 jobs (ninguno duplicado ni perdido).
- **Entrevista:** ¿por qué no ejecutar el agente dentro de la petición HTTP? ¿SSE o WebSockets? ¿Cómo garantizas que un evento no se pierde entre guardar y notificar? ¿Qué es una operación idempotente y cómo la implementas?

## 7. Seguridad, auth y multi-tenancy
- **Conceptos:** JWT (firma, claims y por qué no guardarlo en localStorage), rotación de refresh tokens, Argon2, RBAC, RLS, *defense in depth*, SSRF, OWASP Top 10 web y **OWASP Top 10 for LLM Applications 2025**, prompt injection directa e indirecta.
- **Fuentes:** genai.owasp.org (LLM Top 10 2025 y **Top 10 for Agentic Applications 2026**); OWASP Cheat Sheet Series (JWT, Authentication, SSRF, Multi-tenant); PostgreSQL — *Row Security Policies*; AWS — *SaaS Lens* del Well-Architected Framework y la guía de *SaaS tenant isolation strategies*.
- **Ejercicio:** escribe un test que intente leer datos de otro tenant con SQL crudo usando el rol de la aplicación y comprueba que RLS lo impide.
- **Entrevista:** ¿silo, pool o bridge en multi-tenancy y por qué? ¿Cómo mitigas la prompt injection si no se puede resolver del todo? ¿Quién decide si una acción requiere aprobación, el LLM o el código?

## 8. Evaluación y observabilidad de LLMs
- **Conceptos:** evals offline y online, datasets dorados, LLM-as-judge (sesgos: posición, verbosidad, autopreferencia), evaluación de trayectorias, regresión entre versiones, varianza (pass@k), trazas, spans y generaciones, OpenTelemetry (traces, metrics, logs, OTLP, collector), *GenAI semantic conventions* de OTel.
- **Fuentes:** deepeval.com/docs (Metrics, Evaluation, integración con pytest); langfuse.com/docs (Tracing, integración LangChain/LangGraph, Scores, Datasets, Prompt Management, Self-hosting); opentelemetry.io/docs (Python, Collector, *Semantic Conventions for GenAI*); Hamel Husain — artículos sobre evals de LLM (hamel.dev).
- **Ejercicio:** rompe el prompt a propósito y comprueba que la eval lo detecta; calcula la varianza ejecutando cada caso 3 veces.
- **Entrevista:** ¿cómo sabes que tu agente mejoró tras un cambio? ¿Cómo validas al juez? ¿Qué métricas vigilas en producción? ¿Cómo atribuyes el coste por tenant?

## 9. Frontend
- **Conceptos:** React (hooks, *state* frente a *server state*), TanStack Query (caché, invalidación), streaming en la UI, tipos generados desde OpenAPI, accesibilidad básica, renderizado seguro de Markdown.
- **Fuentes:** react.dev; tanstack.com/query; tailwindcss.com/docs; vite.dev; `openapi-typescript`.
- **Entrevista:** ¿cómo mantienes sincronizados los tipos entre backend y frontend? ¿Cómo gestionas la reconexión de un stream?

## 10. Infraestructura y DevOps
- **Conceptos:** imágenes Docker multi-stage y usuario no root, Compose, 12-factor app, CI/CD, OIDC GitHub→AWS, VPC (subredes públicas y privadas, NAT), ECS Fargate (task, service, autoscaling), RDS, S3/CloudFront, Secrets Manager/KMS, IAM de mínimo privilegio, Terraform (state, módulos, plan/apply).
- **Fuentes:** docs.docker.com; docs.github.com/actions (incl. *Configuring OpenID Connect in AWS*); docs.aws.amazon.com (ECS, RDS for PostgreSQL — extensiones/pgvector, Well-Architected Framework); developer.hashicorp.com/terraform; 12factor.net.
- **Entrevista:** ¿por qué no Lambda para los workers? ¿Qué coste fijo tiene tu infraestructura y cómo lo reducirías? ¿Cómo despliegas una migración sin downtime?

---

## Plan de estudio recomendado

| Momento | Estudiar | Mientras implementas |
|---|---|---|
| Antes de F1 | §1, §2 | Bucle de agente a mano |
| F1–F2 | §3, §6 | LangGraph, cola, SSE |
| F3 | §5 | RAG |
| F4 | §4, §7 (inyección) | MCP + HITL |
| F5 | §7 | Auth + RLS |
| F6 | §8, §10 (básico) | Evals + deploy |
| F7–F9 | §2 (multiagente), §3 (Store), §10 | Avanzado |

## Cómo preparar la defensa en entrevistas

1. **Elevator pitch (60 s):** "Plataforma multi-tenant de agentes con LangGraph: ejecuciones durables sobre Postgres, human-in-the-loop con interrupts, RAG híbrido con pgvector, integraciones MCP, aislamiento por RLS y evals con DeepEval en CI."
2. **Una historia por decisión** (formato ADR de ARCHITECTURE §4): problema → opción elegida → alternativa descartada → *trade-off* → cómo lo mediste.
3. **Números propios:** recall@5 vectorial frente a híbrida, coste medio por run, p95 de latencia y tasa de éxito en el dataset. Los números propios convencen más que las afirmaciones.
4. **Lo que harías distinto a escala:** Redis/SQS para la cola, base vectorial dedicada, OIDC/SSO, base de datos por tenant para clientes regulados, OTel completo. Demuestra criterio, no solo implementación.
5. **Un fallo real y cómo lo resolviste** (p. ej. una tool que se ejecutaba dos veces al reanudar → idempotencia).

---

## Fuentes verificadas (2026-12-06)

| Tema | Hallazgo usado en el diseño | Fuente |
|---|---|---|
| LangGraph HITL | `interrupt()` + `Command(resume=…)`; el nodo se re-ejecuta al reanudar; varias interrupciones por id | [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Human-in-the-loop](https://docs.langchain.com/oss/python/langgraph/human-in-the-loop) |
| LangGraph durabilidad | `durability="exit"\|"async"\|"sync"` (sustituye a `checkpoint_during`) | [Durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) · [Durability (ref.)](https://reference.langchain.com/python/langgraph/types/Durability) |
| LangGraph streaming | Modos `values/updates/messages/custom/checkpoints/tasks/debug`; `version="v2"` (≥ 1.1) | [Streaming](https://docs.langchain.com/oss/python/langgraph/streaming) |
| Runtime context | `context_schema` + `context=` sustituye a `config["configurable"]` para datos de aplicación | [Runtime](https://docs.langchain.com/oss/python/langchain/runtime) · [Context](https://docs.langchain.com/oss/python/concepts/context) · [Runtime (ref.)](https://reference.langchain.com/python/langgraph/runtime/Runtime) |
| LangChain HITL middleware | `create_agent` + `HumanInTheLoopMiddleware` (`interrupt_on`, predicados, `per_call`) | [LangChain HITL](https://docs.langchain.com/oss/python/langchain/human-in-the-loop) · [Middleware](https://docs.langchain.com/oss/python/langchain/middleware) |
| MCP spec | Revisión 2026-07-28: stateless, MRTR, deprecaciones | [Changelog 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/changelog) · [Changelog 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/changelog) |
| MCP en LangChain | `langchain.mcp` `MCPAdapter` (beta, `langchain[mcp]>=1.4`) sustituye a `langchain-mcp-adapters` | [Migración](https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters) · [langchain-mcp-adapters](https://github.com/langchain-ai/langchain-mcp-adapters) |
| pgvector | Iterative index scans desde 0.8.0 (`hnsw.iterative_scan`) | [pgvector 0.8.0 released](https://www.postgresql.org/about/news/pgvector-080-released-2952/) · [AWS blog pgvector 0.8.0](https://aws.amazon.com/blogs/database/supercharging-vector-search-performance-and-relevance-with-pgvector-0-8-0-on-amazon-aurora-postgresql) |
| DeepEval | `ToolCorrectness`, `TaskCompletion`, `ArgumentCorrectness`, métricas de plan | [Agent evaluation metrics](https://deepeval.com/guides/guides-ai-agent-evaluation-metrics) · [Task completion](https://docs.confident-ai.com/docs/metrics-task-completion) |
| Langfuse | Plataforma v4 (ago. 2026); SDK Python v4 basado en OTel; requisitos de autoalojamiento | [Langfuse v4](https://langfuse.com/changelog/2026-08-13-langfuse-v4) · [Python v3→v4](https://langfuse.com/docs/observability/sdk/upgrade-path/python-v3-to-v4) · [Scaling/self-hosting](https://langfuse.com/self-hosting/configuration/scaling) |
| FastAPI auth | PyJWT + `pwdlib[argon2]` | [OAuth2 with JWT](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/) |
| Prompt caching Claude | Caching automático y breakpoints; TTL 5 min / 1 h; mínimo de tokens por modelo | [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) |
| OWASP agentes | Top 10 for Agentic Applications 2026 | [genai.owasp.org](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/) |
| Ollama + LangChain | `ChatOllama.bind_tools` (modelos con soporte de tools; `tool_choice` ignorado) y `OllamaEmbeddings` | [ChatOllama](https://docs.langchain.com/oss/integrations/chat/ollama) · [bind_tools (ref.)](https://reference.langchain.com/python/langchain-ollama/chat_models/ChatOllama/bind_tools) · [OllamaEmbeddings](https://docs.langchain.com/oss/python/integrations/text_embedding/ollama) |
| DeepEval con juez local | `deepeval set-ollama <modelo>` / `unset-ollama` | [DeepEval + Ollama](https://deepeval.com/integrations/models/ollama) |
| AWS Free plan | Cuentas desde 15-07-2025: 100 + 100 USD de crédito, 6 meses, sin cargos al terminar | [Anuncio](https://aws.amazon.com/about-aws/whats-new/2025/07/aws-free-tier-credits-month-free-plan) · [AWS News Blog](https://aws.amazon.com/blogs/aws/aws-free-tier-update-new-customers-can-get-started-and-explore-aws-with-up-to-200-in-credits) · [Términos](https://aws.amazon.com/free/terms) |
| AWS App Runner | Cerrado a clientes nuevos desde 30-04-2026 | [Availability change](https://docs.aws.amazon.com/apprunner/latest/dg/apprunner-availability-change.html) |
| ECS Express Mode | GA nov. 2025; task definitions propias desde jul. 2026 | [Anuncio](https://aws.amazon.com/about-aws/whats-new/2025/11/announcing-amazon-ecs-express-mode) · [AWS News Blog](https://aws.amazon.com/blogs/aws/build-production-ready-applications-without-infrastructure-complexity-using-amazon-ecs-express-mode) |

**Siguen pendientes de verificar al implementar (⚠️ en los documentos):** nombres de las tablas de checkpoints de `langgraph-checkpoint-postgres`, versión de pgvector en tu versión de RDS, soporte de `bind_tools` en los modelos falsos de `langchain_core`, límites del plan Hobby de Langfuse, tabla de mínimos de tokens del prompt caching y qué revisión de MCP soportan el SDK y el adaptador que instales.
