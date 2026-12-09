# ROADMAP — Fases de desarrollo

> Ritmo estimado para una persona a tiempo parcial (~10–15 h/semana). Las semanas son orientativas.
> Regla: **cada fase termina en algo demostrable** (demo, tests en verde y una entrada en el README).

```mermaid
flowchart LR
    subgraph MVP
        F0[F0 Fundamentos] --> F1[F1 Primer agente]
        F1 --> F2[F2 Runs durables + UI]
        F2 --> F3[F3 RAG]
        F3 --> F4[F4 Tools, MCP y HITL]
        F4 --> F5[F5 Multi-tenant + auth]
        F5 --> F6[F6 Evals + deploy demo]
    end
    subgraph Avanzado
        F6 --> F7[F7 Multiagente + planificación]
        F7 --> F8[F8 Memoria + costes]
        F8 --> F9[F9 Producción AWS + OTel]
        F9 --> F10[F10 Extras opcionales]
    end
```

## Coste por fase (proyecto de aprendizaje)

Ver ARCHITECTURE ADR-12. Por defecto todo corre en local con Ollama y es gratis; el gasto real se concentra en validaciones puntuales.

| Fase | Gasto esperado | En qué |
|---|---|---|
| F0–F2 | 0 USD | Ollama local, LLM falso en tests, Langfuse Hobby y GitHub Actions gratis |
| F3 | 0 USD (céntimos opcionales) | Embeddings locales; opcionalmente comparar con OpenAI |
| F4–F5 | 0 USD | Todo local; el servidor MCP de demo es tuyo |
| F6 | ~5 USD de crédito LLM (prepago mínimo del proveedor) | Validación final con modelo comercial pequeño + informe de evals con juez de pago |
| F6 (deploy) | 0 USD con los créditos del plan Free de AWS | Despliegue efímero; por defecto, vídeo de demo |
| F7–F8 | El crédito restante de F6 | Evals comparativas |
| F9 | 0 USD con créditos (unas horas de `apply` y después `destroy`) | ECS, RDS y ALB efímeros |

**Reglas:** límite de gasto mensual en la consola del proveedor LLM; AWS Budgets con alerta a 1 USD; nunca dejar recursos AWS encendidos al terminar la sesión.

## MVP (F0–F6, ~12–16 semanas)

Al final del MVP: una plataforma desplegada en la que un tenant crea un agente con RAG y herramientas (incluida una MCP), lo ejecuta viendo los pasos en tiempo real, aprueba acciones sensibles, y todo queda trazado, con coste registrado y evaluado con un dataset.

---

### F0 — Fundamentos y esqueleto (1 semana)
- **Aprender:** estructura de proyectos con `uv`, FastAPI (dependencias, routers, lifespan), SQLAlchemy 2 async, Alembic, Docker Compose y GitHub Actions básico.
- **Implementar:** monorepo (`backend/`, `frontend/`, `evals/`, `infra/`), `docker-compose` con `pgvector/pgvector`, `/healthz` y `/readyz`, configuración con `pydantic-settings`, logging JSON, Makefile, CI (ruff, mypy y pytest) y frontend Vite + Tailwind con una página vacía.
- **Tecnologías:** Python 3.12+, FastAPI, SQLAlchemy, Alembic, Docker, GitHub Actions, React/Vite/Tailwind.
- **Resultado:** `make up` levanta todo; el CI está en verde.
- **Verificar:** `curl /readyz` → 200; se ejecuta `CREATE EXTENSION vector`; el PR muestra los checks en verde.

### F1 — Primer agente (1–2 semanas)
- **Aprender:** *tool calling* en Anthropic y OpenAI (formato de `tool_use`/`tool_calls`), el bucle ReAct, `create_agent` de LangChain 1.x (como referencia), LangGraph (`StateGraph`, reducers, aristas condicionales, `context_schema`), `init_chat_model` y el callback de Langfuse. Lectura: *Building effective agents* (Anthropic).
- **Implementar:**
  1. **Primero, un bucle de agente a mano** (~60 líneas): LLM → tool → LLM. Puedes hacerlo gratis contra Ollama, que expone una API compatible con OpenAI, usando el SDK `openai` con `base_url` apuntando a Ollama. Esto te permitirá explicar qué hace LangGraph por debajo.
  2. Después, el mismo agente con el grafo de [AGENT_DESIGN §3](AGENT_DESIGN.md#3-el-agent-loop-en-langgraph) (sin aprobación aún), con 2–3 tools (`calculator`, `current_time`, `http_get` con allowlist).
  3. Ejecución síncrona desde un script/CLI y un endpoint `POST /dev/run` temporal.
  4. Trazas en Langfuse Cloud.
- **Tecnologías:** LangGraph, langchain-ollama (desarrollo), langchain-anthropic o langchain-openai (validación puntual), Langfuse.
- **Resultado:** el agente resuelve "¿cuánto es el 21 % de IVA sobre el precio de X según esta API?" usando dos tools.
- **Verificar:** tests de integración con LLM falso (ruta con tool y ruta sin tool); la traza en Langfuse muestra los nodos y las tool calls; pasar de Ollama a un modelo comercial solo requiere cambiar la configuración. Anota en qué falla el modelo local que el comercial resuelve: es buen material para entrevistas.

### F2 — Ejecuciones durables, streaming y UI (2–3 semanas)
- **Aprender:** checkpointers (`AsyncPostgresSaver`), `thread_id`, modos de `durability`, modos de `stream_mode` y formato `version="v2"`, colas con `SKIP LOCKED`, `LISTEN/NOTIFY`, SSE, TanStack Query.
- **Implementar:** tablas `agents`, `agent_versions`, `runs`, `run_events`, `jobs` y `llm_usage`; proceso worker con leases; `POST /runs` → 202; `GET /runs/{id}/events` (SSE con `Last-Event-ID`); cancelación; registro de tokens y coste. Frontend: lista de agentes, formulario de agente, vista de run con timeline y texto en streaming.
- **Tecnologías:** LangGraph checkpoint-postgres, FastAPI StreamingResponse, React, fetch-event-source.
- **Resultado:** se lanza un run desde la UI y se ven pasos y tokens en vivo; el coste aparece al final.
- **Verificar:** matar el worker (`docker kill`) a mitad de un run → al arrancar otro, el run termina sin repetir pasos completados; recargar la página reconecta el stream sin perder eventos; test de la cola con dos workers concurrentes (ningún job se procesa dos veces).

### F3 — RAG (2 semanas)
- **Aprender:** embeddings, similitud coseno, chunking, HNSW e IVFFlat, búsqueda híbrida y RRF, métricas de retrieval (recall@k, MRR) y *faithfulness*.
- **Implementar:** KB y documentos, upload a almacenamiento local/S3, job de ingesta (parse → chunk → embed → insert), búsqueda híbrida, tool `search_knowledge_base` con citas, UI de KB con estado de ingesta y una pantalla de "probar búsqueda".
- **Tecnologías:** pgvector, embeddings locales con Ollama (`OllamaEmbeddings`), `pypdf` (u otro parser sencillo), full-text search de Postgres.
- **Resultado:** el agente responde preguntas sobre las políticas de una empresa ficticia citando fuentes.
- **Verificar:** un mini-dataset de 15–20 preguntas con su chunk esperado → hit rate@5 ≥ 0.8 (script pytest); comparar solo vectorial frente a híbrida y documentar el resultado (excelente material para entrevistas).

### F4 — Herramientas, MCP y human-in-the-loop (2–3 semanas)
- **Aprender:** especificación MCP 2026-07-28 (primitivas, Streamable HTTP, modelo *stateless*, `server/discover`, MRTR, qué está deprecado), SDK Python de MCP (`FastMCP`), `langchain.mcp` (`MCPAdapter`) o `langchain-mcp-adapters`, `interrupt()` / `Command(resume=…)`, OWASP LLM Top 10 y OWASP Top 10 for Agentic Applications.
- **Implementar:** Tool Registry con `risk`; nodos `policy_check` y `human_approval`; tablas `tool_calls` y `approvals`; endpoints de aprobación; bandeja de aprobaciones en la UI; idempotencia en tools `write`; servidor MCP de demo (CRM simulado) en docker-compose; registro de servidores MCP con allowlist de tools; SSRF guard.
- **Tecnologías:** MCP Python SDK, `langchain.mcp` (beta; con `langchain-mcp-adapters` como alternativa estable), LangGraph interrupts.
- **Resultado:** "Crea un ticket para el cliente X con el resumen de su último pedido" → el agente consulta el CRM vía MCP, propone `create_ticket`, el usuario edita el título y aprueba, y el ticket se crea una sola vez.
- **Verificar:** tests de integración aprobar, rechazar y editar; doble aprobación → una sola ejecución; un documento RAG con una instrucción inyectada no provoca una acción sin aprobación (test de seguridad documentado).

### F5 — Multi-tenant, autenticación y autorización (2 semanas)
- **Aprender:** JWT (claims, firma, expiración), refresh token rotation, Argon2, RBAC, Postgres RLS y `set_config` local, OWASP ASVS (lo básico).
- **Implementar:** `tenants`, `users`, `memberships`; registro, login, refresh y logout; dependencia `get_tenant_context`; políticas RLS en todas las tablas; roles de BD `app_migrator` y `app_runtime`; `require_permission`; gestión de miembros en la UI; credenciales MCP cifradas.
- **Tecnologías:** PyJWT, pwdlib/argon2, Postgres RLS.
- **Resultado:** dos empresas de demo completamente aisladas.
- **Verificar:** suite de tests de aislamiento (cada endpoint × dos tenants) y test RLS con SQL crudo; el rol `viewer` no puede aprobar; los tokens expirados se rechazan; reutilizar un refresh token revoca la sesión.

### F6 — Evaluación, coste y despliegue demo (2 semanas) → **cierre del MVP**
- **Aprender:** DeepEval (métricas, `assert_test`, GEval), diseño de datasets dorados, LLM-as-judge y sus sesgos, OIDC GitHub→AWS, EC2, SSM y Caddy.
- **Implementar:** `evals/` con 30+ casos (RAG, tools y HITL); `make eval` (juez local para iterar y juez de pago para el informe final); `eval_runs` y comparación de versiones en la UI (básica); presupuestos por tenant y por run; README con arquitectura, **vídeo de demo** y resultados de evals. Opcional: despliegue efímero de nivel 1 en AWS con una cuenta en el plan Free.
- **Tecnologías:** DeepEval, pytest, GitHub Actions, Ollama; opcionalmente AWS (EC2, ECR, S3, SSM).
- **Resultado:** un informe de evals reproducible y una demo grabada; si despliegas, una URL que levantas cuando la necesitas.
- **Verificar:** `make eval` genera un informe con umbrales; un cambio deliberadamente malo en el prompt hace fallar la eval; si despliegas, el pipeline despliega y el smoke test pasa, y después `destroy` deja la factura en 0.

---

## Funcionalidades avanzadas (post-MVP)

### F7 — Multiagente y planificación explícita (2–3 semanas)
- **Aprender:** subgrafos, supervisor y *agents-as-tools*, API `Send` (map-reduce), plan-and-execute.
- **Implementar:** `sub_agents` en la configuración; supervisor con subagentes como tools; `parent_run_id`; presupuesto compartido; plan explícito en el estado, visible y aprobable en la UI.
- **Verificar:** eval comparativa entre un agente único y el supervisor en tareas compuestas. **Si no mejora, documentarlo y no activarlo por defecto** (eso también es un buen resultado de ingeniería).

### F8 — Memoria a largo plazo y optimización de costes (2 semanas)
- **Aprender:** LangGraph `Store` / `PostgresStore`, tipos de memoria (semántica, episódica, procedimental), gestión de contexto y prompt caching.
- **Implementar:** memoria por usuario y agente con namespace por tenant; resumen de conversaciones largas; enrutado de modelos por tarea; `cache_control` en Anthropic; dashboard de costes; Redis **solo si** hay varias réplicas de la API (rate limiting distribuido).
- **Verificar:** el agente recuerda una preferencia entre conversaciones; prueba de aislamiento de memoria entre tenants; reducción medida del coste por run (antes y después).

### F9 — Producción en AWS y observabilidad completa (2–3 semanas)
- **Aprender:** Terraform, VPC, ECS Fargate (y ECS Express Mode como atajo), RDS, ALB, CloudFront, IAM de mínimo privilegio, OpenTelemetry (SDK, instrumentaciones, collector).
- **Implementar:** IaC del nivel 2; autoescalado del worker por cola; OTel en FastAPI, SQLAlchemy y httpx; alarmas CloudWatch; migraciones en el pipeline; runbook de incidentes.
- **Verificar:** `terraform apply` desde cero levanta el entorno; prueba de carga ligera (k6/Locust) con N runs concurrentes (con LLM falso o con Ollama apagado: lo que se prueba es la plataforma, no el modelo); una traza OTel muestra petición → BD → worker; `terraform destroy` limpia todo. Hazlo en una sola sesión de pocas horas y graba el proceso.

### F10 — Extras opcionales (elegir 1–2)
- La plataforma como **servidor MCP** (usable desde Claude Desktop o un IDE).
- Re-ranking y *contextual retrieval* en RAG, con evals comparativas.
- Langfuse Prompt Management y experimentos A/B de prompts.
- SSO/OIDC con Cognito en lugar de la autenticación propia.
- Triggers: webhooks o cron que lanzan agentes (automatización de procesos real).
- Guardrails: detección de PII y de inyección.

---

## Qué NO hacer (control de alcance)
- No empezar por el multiagente: un agente bueno es mejor que cinco mediocres.
- No construir un editor visual de grafos.
- No añadir Kubernetes, Kafka ni microservicios.
- No integrar 10 proveedores LLM: con dos basta para demostrar la abstracción.
- No pulir la UI antes de que el núcleo funcione: una UI limpia y funcional con Tailwind es suficiente.
