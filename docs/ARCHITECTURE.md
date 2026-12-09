# ARCHITECTURE — Enterprise Agentic AI Platform

> Fuente de verdad de la arquitectura general. Los detalles viven en los documentos específicos:
> [AGENT_DESIGN](AGENT_DESIGN.md) · [DATA_MODEL](DATA_MODEL.md) · [API_SPECIFICATION](API_SPECIFICATION.md) · [SECURITY](SECURITY.md) · [EVALUATION](EVALUATION.md) · [DEPLOYMENT](DEPLOYMENT.md) · [ROADMAP](ROADMAP.md) · [LEARNING_GUIDE](LEARNING_GUIDE.md)
>
> **Nota sobre fuentes:** las decisiones dependientes de versión se contrastaron con la documentación oficial el **2026-12-06** (LangGraph/LangChain, especificación MCP 2026-07-28, pgvector, Langfuse, DeepEval, FastAPI, AWS). Lo que sigue marcado con **⚠️ Verificar** no pudo confirmarse del todo o cambia con frecuencia: compruébalo en la documentación oficial antes de implementarlo. Las referencias están en [LEARNING_GUIDE](LEARNING_GUIDE.md#fuentes-verificadas-2026-12-06).

---

## 1. Visión y alcance

Plataforma SaaS **multi-tenant** donde cada empresa (tenant) puede:

1. Definir agentes (prompt, modelo, herramientas, bases de conocimiento, política de aprobación).
2. Ejecutarlos sobre un objetivo ("run") que el agente planifica y resuelve con herramientas, RAG y servidores MCP.
3. Aprobar o rechazar acciones sensibles (human-in-the-loop).
4. Ver en tiempo real los pasos, los costes y las trazas, y evaluar la calidad con datasets.

**Principios de diseño**

| Principio | Consecuencia concreta |
|---|---|
| Monolito modular | Un repositorio, un backend Python con módulos con fronteras claras, dos procesos (API + worker). |
| Postgres como columna vertebral | Datos relacionales, vectores, checkpoints de LangGraph, cola de trabajos y log de eventos en **una sola** base de datos. |
| Ejecuciones durables | Un run sobrevive a reinicios: estado en checkpoints, trabajos con *lease*. |
| Seguro por defecto | Las herramientas con efectos secundarios requieren aprobación salvo que se marquen explícitamente como seguras. |
| Observable desde el día 1 | Cada llamada LLM/herramienta queda trazada (Langfuse) y su coste registrado. |
| Complejidad bajo demanda | Redis, OpenTelemetry completo, ECS y multiagente entran solo cuando una fase lo justifica. |
| **Coste casi cero (proyecto de aprendizaje)** | Todo corre en local y gratis por defecto; lo que cuesta dinero (APIs LLM, AWS) se usa de forma puntual, con límites duros. Ver ADR-12. |

**Fuera de alcance (deliberadamente):** microservicios, Kubernetes, fine-tuning, marketplace de agentes, facturación real, editor visual de grafos.

---

## 2. Vista general

```mermaid
flowchart LR
    subgraph Client["Navegador"]
        SPA["React + TS + Tailwind<br/>SPA (Vite)"]
    end

    subgraph Backend["Monolito modular (Python)"]
        API["API FastAPI<br/>REST + SSE"]
        WK["Worker<br/>ejecuta runs LangGraph"]
    end

    subgraph Data["PostgreSQL 16+ con pgvector"]
        REL[("Tablas de dominio<br/>+ RLS por tenant")]
        VEC[("chunks + embeddings")]
        CK[("Checkpoints LangGraph")]
        Q[("jobs + run_events")]
    end

    OBJ[("Almacén de objetos<br/>local / S3")]
    LLM["Proveedores LLM<br/>Ollama local · Anthropic / OpenAI"]
    MCP["Servidores MCP remotos<br/>Streamable HTTP"]
    EXT["APIs externas"]
    LF["Langfuse<br/>trazas LLM"]

    SPA -- "HTTPS JSON" --> API
    SPA -- "SSE eventos del run" --> API
    API --> REL
    API --> Q
    API --> OBJ
    WK --> Q
    WK --> CK
    WK --> REL
    WK --> VEC
    WK --> LLM
    WK --> MCP
    WK --> EXT
    WK -. trazas .-> LF
    API -. trazas .-> LF
```

### Flujo de un run (resumen)

```mermaid
sequenceDiagram
    autonumber
    participant U as Usuario (SPA)
    participant A as API
    participant DB as Postgres
    participant W as Worker
    participant G as Grafo LangGraph
    participant L as LLM

    U->>A: POST /runs {agent_id, input}
    A->>DB: INSERT run (queued) + job
    A-->>U: 202 {run_id}
    U->>A: GET /runs/{id}/events (SSE)
    W->>DB: SELECT job FOR UPDATE SKIP LOCKED
    W->>G: invoke(thread_id = run_id)
    loop Agent loop
        G->>L: mensajes + herramientas
        L-->>G: tool_calls / respuesta
        G->>DB: checkpoint + run_events
        DB-->>A: NOTIFY run_events
        A-->>U: evento SSE
    end
    alt acción sensible
        G-->>W: interrupt()
        W->>DB: run = waiting_approval
        U->>A: POST /approvals/{id}/decision
        A->>DB: job resume
        W->>G: Command(resume=decisión)
    end
    G-->>W: resultado final
    W->>DB: run = succeeded + uso/coste
```

---

## 3. Componentes y responsabilidades

### 3.1 Frontend (`frontend/`)
- **React + TypeScript + Vite + Tailwind.** Vite como bundler: no hay SSR que justifique Next.js para una consola autenticada.
- **TanStack Query** para el estado de servidor y **React Router** para la navegación.
- Cliente API **generado desde el OpenAPI** de FastAPI (p. ej. `openapi-typescript`): los tipos del frontend y del backend no se desincronizan.
- Streaming con un cliente SSE basado en `fetch`, porque el `EventSource` nativo no permite cabecera `Authorization` (ver [API_SPECIFICATION](API_SPECIFICATION.md#6-tiempo-real-sse)).
- Pantallas: Agentes · Ejecutar/Chat · Detalle de run (timeline de pasos, coste) · Aprobaciones · Bases de conocimiento · Servidores MCP · Evaluaciones · Uso.

### 3.2 API (`backend/app/api`)
- FastAPI, Pydantic v2 y SQLAlchemy 2 (async) con Alembic.
- Funciones: autenticación, autorización, validación, CRUD de configuración, encolado de runs, stream SSE y decisiones de aprobación.
- **Nunca ejecuta el agente dentro de la petición HTTP**: solo encola. Así las peticiones son cortas y los runs largos no dependen de la conexión.

### 3.3 Worker (`backend/app/worker`)
- Mismo código y misma imagen Docker que la API, con otro *entrypoint*.
- Toma trabajos de la tabla `jobs` con `SELECT … FOR UPDATE SKIP LOCKED`, construye el grafo LangGraph a partir de la `agent_version` y lo ejecuta con un checkpointer Postgres.
- Emite eventos (`run_events`) y avisa con `pg_notify` para que la API los retransmita por SSE.
- *Heartbeat* y *lease*: si el worker muere, el trabajo vuelve a quedar disponible y el run **se reanuda desde el último checkpoint**.

### 3.4 Módulos del monolito

```
backend/app/
├── core/           # config, DB session, logging, errores, seguridad, tenant context
├── api/            # routers FastAPI (finos: delegan en services)
├── modules/
│   ├── identity/   # tenants, usuarios, membresías, auth
│   ├── agents/     # definiciones y versiones de agentes
│   ├── runtime/    # construcción del grafo LangGraph, nodos, estado
│   ├── tools/      # registro de herramientas, políticas, herramientas built-in
│   ├── mcp/        # registro y cliente de servidores MCP
│   ├── knowledge/  # ingesta, chunking, embeddings, retrieval
│   ├── runs/       # ciclo de vida de runs, eventos, aprobaciones
│   ├── usage/      # tokens, costes, presupuestos
│   └── evals/      # datasets y ejecuciones de evaluación
└── worker/         # bucle del worker, jobs, leases
```

**Regla de dependencias:** `api → modules/*/service → modules/*/repository → core`. Un módulo solo usa los *services* públicos de otro, nunca sus tablas. Esto permitiría extraer un módulo en el futuro sin reescribirlo (por ejemplo, la ingesta RAG a otro worker).

### 3.5 PostgreSQL + pgvector
Una base de datos con cinco responsabilidades: dominio, vectores, checkpoints, cola y eventos. Ver la decisión ADR-04.

### 3.6 Almacén de objetos
Documentos originales subidos por el tenant. En local: volumen/MinIO o sistema de ficheros. En AWS: S3. Accedido a través de una interfaz `BlobStorage` con dos implementaciones.

### 3.7 Servicios externos
- **LLM:** Anthropic y OpenAI a través de los integradores de LangChain (`langchain-anthropic`, `langchain-openai`).
- **LLM local:** Ollama (`langchain-ollama`, `ChatOllama.bind_tools`) para el desarrollo diario, a coste cero.
- **Embeddings:** locales con Ollama (`OllamaEmbeddings`, p. ej. `nomic-embed-text`), gratis. OpenAI `text-embedding-3-small` queda como opción de pago; Anthropic no ofrece un modelo de embeddings propio.
- **Langfuse:** trazas, coste por llamada, gestión de prompts opcional y puntuaciones de evaluación.

---

## 4. Decisiones arquitectónicas (ADR resumidos)

Formato: **Problema · Decisión · Alternativas · Pros/Contras · Coste/Complejidad**.

### ADR-01 — Monolito modular con dos procesos (API + worker)
- **Problema:** los runs de un agente duran de segundos a horas (con aprobación humana); no pueden vivir dentro de una petición HTTP.
- **Decisión:** un único código base desplegado como dos procesos.
- **Alternativas:** microservicios (agent-service, rag-service…); serverless (Lambda + Step Functions); `BackgroundTasks` de FastAPI.
- **Pros:** un solo despliegue, transacciones locales, depuración simple, refactorización barata. **Contras:** escalado menos granular (aceptable: el worker se escala aparte).
- **Coste:** mínimo. `BackgroundTasks` se descarta porque no es durable: el trabajo se pierde si el proceso se reinicia.

### ADR-02 — LangGraph como runtime de agentes
- **Problema:** se necesita un bucle de agente con estado, ramificación condicional, pausas para aprobación humana, reanudación tras fallos y streaming.
- **Decisión:** LangGraph (`StateGraph`) con un **grafo propio explícito**, no una caja negra prebuilt.
- **Alternativas:** bucle propio sobre los SDK de Anthropic/OpenAI; OpenAI Agents SDK; Claude Agent SDK; CrewAI; Pydantic AI; LlamaIndex Workflows.
- **Pros:** checkpointing integrado (`PostgresSaver`/`AsyncPostgresSaver`), `interrupt()` + `Command(resume=…)` para HITL, varios modos de streaming, subgrafos para multiagente y es agnóstico al proveedor. Además es muy demandado en ofertas. **Contras:** curva de aprendizaje, abstracciones de LangChain por debajo y API que evoluciona rápido (fijar versiones).
- **Coste:** open source y sin coste. *LangGraph Platform/LangSmith Deployment* **no** se usa: el valor del portfolio está en construir la plataforma.
- **Por qué no un bucle propio:** es una opción muy defendible (y conviene saber implementarlo, ver Fase 1), pero persistencia, interrupciones y reanudación supondrían reimplementar LangGraph.
- **Por qué no solo `create_agent` de LangChain 1.x:** su `HumanInTheLoopMiddleware` ya cubre bastante (aprobar, editar o rechazar por herramienta y condiciones por argumentos). Se usa para prototipar en la Fase 1. La plataforma usa un grafo propio porque la política por nivel de riesgo, los presupuestos, la idempotencia y los eventos son lógica de negocio que conviene tener explícita, testeable y defendible.

### ADR-03 — Proveedores LLM tras una abstracción mínima (local + un proveedor de pago)
- **Problema:** evitar dependencia de un proveedor, enrutar por coste/calidad y tener *fallback*, **sin pagar por cada prueba durante el desarrollo**.
- **Decisión:** chat models de LangChain (`init_chat_model("ollama:…")`, `"anthropic:…"`, `"openai:…"`) configurados por `agent_version`. **Ollama local por defecto** y **un único** proveedor de pago (Anthropic u OpenAI, con su modelo pequeño) para comprobar la calidad real de forma puntual. El segundo proveedor de pago es opcional: la abstracción ya queda demostrada con Ollama + uno de pago. Fallback con `.with_fallbacks()` de LangChain.
- **Alternativas:** LiteLLM (proxy/SDK unificado); SDKs nativos.
- **Pros:** integración directa con LangGraph, `bind_tools`, `usage_metadata` homogéneo. **Contras:** funciones muy específicas de un proveedor (p. ej. ciertos parámetros de *prompt caching* o *extended thinking*) pueden requerir `model_kwargs` o el SDK nativo. ⚠️ Verificar el soporte de la versión instalada.
- **Coste:** variable por uso; se controla con presupuestos (ver [EVALUATION](EVALUATION.md#5-control-de-costes)).

### ADR-04 — PostgreSQL para todo (dominio, vectores, checkpoints, cola y eventos)
- **Problema:** una desarrolladora no puede operar cinco sistemas de datos.
- **Decisión:** Postgres 16+ con la extensión `pgvector`. Cola con `FOR UPDATE SKIP LOCKED` y eventos con `LISTEN/NOTIFY` y tabla `run_events`.
- **Alternativas:** base vectorial dedicada (Qdrant, Pinecone, Weaviate); Celery/RQ/arq con Redis; Kafka.
- **Pros:** transacciones ACID entre run, job y eventos (no se pierde un evento entre "guardar" y "encolar"); RLS para multi-tenancy también sobre los vectores; un único backup; pgvector está soportado en Amazon RDS. **Contras:** a escala muy alta (decenas de millones de vectores o miles de jobs/s) habría que separar. No es el caso de este proyecto.
- **Coste:** una instancia RDS pequeña. Es el ahorro de complejidad más importante del diseño.

### ADR-05 — Redis: **no** en el MVP
- **Problema planteado:** caché, colas, pub/sub, rate limiting.
- **Decisión:** posponerlo. Postgres cubre cola y pub/sub (LISTEN/NOTIFY) y el rate limiting inicial puede ser en memoria por proceso o en Postgres.
- **Cuándo introducirlo (Fase 8+):** rate limiting distribuido con varias réplicas de la API, caché de respuestas o semántica, o si `LISTEN/NOTIFY` se queda corto.
- **Coste evitado:** ElastiCache es otro servicio que configurar, asegurar y pagar en AWS. En entrevista, saber **por qué no** se usa vale tanto como usarlo.

### ADR-06 — MCP como protocolo de integración externa
- **Problema:** cada integración (CRM, ticketing, Git…) requeriría código propio.
- **Decisión:** el agente es **cliente MCP** de servidores remotos (transporte *Streamable HTTP*) registrados por cada tenant. Sus tools se convierten en tools de LangChain con el adaptador oficial: `langchain.mcp` (`MCPAdapter`, en beta desde `langchain[mcp]>=1.4`) o el paquete anterior `langchain-mcp-adapters` (`MultiServerMCPClient`) si la beta da problemas. El adaptador queda aislado en `modules/mcp` para poder cambiarlo. Las herramientas internas críticas siguen siendo Python nativo.
- **Especificación objetivo:** revisión **2026-07-28**, que hace el protocolo *stateless* (sin handshake `initialize` ni `Mcp-Session-Id`; versión y capacidades en `_meta` de cada petición, y `server/discover`) y depreca *sampling*, *roots* y *logging*. Esto encaja bien con el worker: no hay sesiones que mantener entre pasos del agente. ⚠️ Verificar qué revisión soportan el SDK y el adaptador que instales.
- **Alternativas:** solo herramientas propias; OpenAPI → tools.
- **Pros:** estándar abierto y adoptado por Anthropic, OpenAI y los principales IDE; un tenant conecta sistemas sin desplegar código. **Contras:** superficie de ataque nueva (tool poisoning, inyección de prompts vía resultados), latencia de red y servidores de terceros poco fiables.
- **Restricción:** en el SaaS **no** se permite el transporte `stdio` para tenants (sería ejecutar procesos arbitrarios en el worker). `stdio` solo en desarrollo local.

### ADR-07 — Observabilidad: Langfuse ahora, OpenTelemetry completo después
- **Problema:** depurar agentes no deterministas y saber cuánto cuesta cada run.
- **Decisión:** Langfuse Cloud (plan gratuito) con su callback handler para LangChain/LangGraph desde la Fase 1. Logs JSON estructurados con `run_id`/`tenant_id`. OpenTelemetry para FastAPI/SQLAlchemy y exportación a AWS en la fase de producción.
- **Alternativas:** LangSmith (excelente con LangGraph, pero propietario); Arize Phoenix (open source y basado en OTel); autoalojar Langfuse.
- **Pros:** open source, puede autoalojarse si un cliente lo exige y el SDK de Python (v4 en la fecha de verificación) está construido sobre OpenTelemetry, con `langfuse.langchain.CallbackHandler` para LangChain/LangGraph. **Contras:** autoalojarlo requiere Postgres, ClickHouse, Redis/Valkey y almacenamiento de objetos (mínimos oficiales de varios GiB de RAM), así que **no** se autoaloja en este proyecto. Plan gratuito *Hobby*: según fuentes de terceros, ~50k unidades/mes, 30 días de retención y 2 usuarios. ⚠️ Verificar en langfuse.com/pricing.

### ADR-08 — Evaluación: pytest + DeepEval
- **Decisión:** pytest para lógica determinista (con modelo falso) y DeepEval para métricas LLM (fidelidad RAG, relevancia, corrección de tools, completitud de tarea), con datasets versionados en el repo. Los resultados también se envían como *scores* a Langfuse.
- **Alternativas:** Ragas (muy centrado en RAG), evals de Langfuse/LangSmith, promptfoo, OpenAI Evals.
- **Pros:** DeepEval se integra con pytest (`assert_test`, `deepeval test run`), lo que permite tratar las evals como tests. **Contras:** las métricas *LLM-as-judge* cuestan dinero y tienen varianza. Por eso se ejecutan en CI bajo demanda o cada noche, no en cada commit.

### ADR-09 — Multi-tenancy: base de datos compartida, esquema compartido, `tenant_id` + Row-Level Security
- **Alternativas:** una base de datos por tenant; un esquema por tenant.
- **Pros:** una migración y un pool de conexiones, y RLS añade una segunda barrera si el código olvida un filtro. **Contras:** hay que configurar bien los roles (la aplicación no puede conectarse como propietaria de las tablas ni como superusuario) y fijar el tenant por transacción. Detalles en [SECURITY](SECURITY.md#3-aislamiento-multi-tenant).

### ADR-10 — Streaming con SSE, no WebSockets
- **Problema:** mostrar tokens y pasos del agente en tiempo real.
- **Decisión:** Server-Sent Events. El flujo de servidor a cliente es unidireccional y las acciones del usuario (aprobar, cancelar) van por REST.
- **Pros:** HTTP simple, reconexión con `Last-Event-ID` y compatible con ALB/CloudFront. **Contras:** unidireccional (no es un problema aquí) y `EventSource` no admite cabeceras personalizadas (se resuelve con un cliente basado en `fetch`).

### ADR-11 — Despliegue en dos niveles
- **Por defecto:** sin despliegue permanente. Demo en local + vídeo (ver ADR-12).
- **Demo/portfolio:** una sola EC2 con Docker Compose y Caddy (TLS) y Postgres en contenedor. Se levanta para una entrevista o grabación y se destruye; pagado con los créditos del plan Free de AWS. Encendida todo el mes costaría del orden de 10–30 USD.
- **Producción:** ECS Fargate (API + worker), RDS PostgreSQL, S3 + CloudFront, Secrets Manager e IaC con Terraform. Ver [DEPLOYMENT](DEPLOYMENT.md).
- **Descartado:** AWS App Runner, que **no admite clientes nuevos desde el 30-04-2026**. AWS recomienda como sustituto *Amazon ECS Express Mode* (crea ALB, autoescalado y dominio desde una imagen). Es una opción intermedia válida para el servicio API.

### ADR-12 — Estrategia de coste mínimo (proyecto de aprendizaje)
- **Problema:** es un proyecto para aprender y para el portfolio, sin ingresos. El coste debe tender a 0 sin renunciar a las competencias que piden las ofertas.
- **Decisión:**

| Recurso | Por defecto (gratis) | De pago, solo puntual y con límite |
|---|---|---|
| LLM de desarrollo | Ollama local, modelo pequeño con *tool calling* | — |
| LLM de calidad o demo | — | 1 proveedor (Anthropic u OpenAI), modelo pequeño, crédito prepago mínimo y límite de gasto mensual en la consola |
| Embeddings | Ollama local (`nomic-embed-text` o similar) | — |
| Tests | LLM falso (sin llamadas reales) | — |
| Evals LLM-as-judge | Juez local con Ollama (`deepeval set-ollama`) para iterar | Juez de pago solo para el informe final de cada fase |
| Observabilidad | Langfuse Cloud, plan gratuito *Hobby* | — |
| CI | GitHub Actions (gratis en repos públicos), sin llamadas a LLM | — |
| Base de datos y cola | Postgres en Docker | — |
| Despliegue | Demo en local + vídeo y capturas en el README | AWS con cuenta en **plan Free** (créditos de bienvenida) y de forma efímera |

- **Hardware de referencia: Mac M2 con 8 GB de RAM.** Con Docker y el IDE abiertos, solo caben modelos locales pequeños (≈ 3–4B parámetros, cuantizados). Sirven para desarrollar la *fontanería* (bucle, tools, interrupciones, streaming), pero razonan peor y fallan más en tool calling. **Es una ventaja pedagógica:** obliga a diseñar validación, reintentos y límites robustos. La calidad final se mide con el modelo de pago.
- **Coste esperado:** del orden de 0–10 USD en todo el MVP (crédito LLM prepago). AWS cubierto por los créditos del plan Free si los despliegues son efímeros.
- **En entrevista:** *"Diseñé el sistema para ser agnóstico al proveedor; desarrollo con modelos locales y valido con modelos comerciales. Eso me obligó a tratar los errores de tool calling como algo normal, no excepcional."*

### Resumen de evaluación del stack propuesto

| Tecnología | Veredicto | Motivo |
|---|---|---|
| React + TS + Tailwind | ✅ MVP | Estándar de mercado. Vite en lugar de Next.js. |
| Python + FastAPI | ✅ MVP | Ecosistema IA, async, OpenAPI automático. |
| LangGraph | ✅ MVP | Núcleo del valor (estado, HITL, reanudación). |
| OpenAI + Anthropic | ✅ MVP (uno de ellos) + Ollama local | Local gratis para desarrollar; un proveedor de pago para calidad y demo. |
| MCP | ✅ MVP (cliente) / ⏩ avanzado (servidor propio) | Muy demandado. Solo transporte HTTP remoto. |
| PostgreSQL + pgvector | ✅ MVP | Una base de datos para todo. |
| Redis | ⏸️ Pospuesto | Postgres lo cubre; se introduce cuando haga falta. |
| Langfuse | ✅ MVP (Cloud) | Observabilidad LLM desde el día 1. |
| OpenTelemetry | ⏩ Avanzado | Útil con varios servicios; en el MVP bastan logs estructurados + Langfuse. |
| DeepEval + pytest | ✅ MVP | Evals como tests. |
| Docker + GitHub Actions | ✅ MVP | Imprescindible. |
| AWS | ⏩ Al final del MVP, efímero y con créditos del plan Free | Coste 0 si se destruye tras cada demo. |

---

## 5. Atributos de calidad

| Atributo | Mecanismo |
|---|---|
| Durabilidad de runs | Checkpointer Postgres + jobs con lease + reanudación. |
| Aislamiento | `tenant_id` + RLS + espacios de nombres en vectores, checkpoints y Langfuse. |
| Seguridad de acciones | Política de herramientas por nivel de riesgo + `interrupt()` para aprobación. |
| Coste acotado | `recursion_limit`, `max_steps`, límites de tokens, presupuesto por tenant, enrutado de modelos. |
| Trazabilidad | `run_events` (auditoría funcional) + Langfuse (traza LLM) + `audit_logs`. |
| Evolución | Versiones inmutables de agentes (`agent_versions`) que permiten comparar evals entre versiones. |

## 6. Estructura del repositorio objetivo

```
enterprise-agentic-ai-platform/
├── backend/            # FastAPI + worker + LangGraph (pyproject con uv)
│   ├── app/
│   ├── migrations/     # Alembic
│   └── tests/          # unit / integration
├── evals/              # datasets + tests DeepEval
├── frontend/           # React + Vite
├── infra/              # docker-compose, Terraform (fase avanzada)
├── docs/               # esta documentación
└── .github/workflows/  # CI/CD
```

Herramientas de desarrollo recomendadas: **uv** (gestión de dependencias Python), **ruff** (lint y formato), **mypy** o **pyright** (tipos), **npm** (frontend) y **pre-commit**.
