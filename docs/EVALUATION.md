# EVALUATION — Evaluación, observabilidad y control de costes

> Relacionado: [AGENT_DESIGN](AGENT_DESIGN.md) · [DEPLOYMENT](DEPLOYMENT.md#5-cicd-con-github-actions)

## 1. Por qué evaluar agentes es distinto

Los agentes son **no deterministas**, de **varios pasos** y **caros de ejecutar**. Un único test de "respuesta correcta" no basta: hay que evaluar el resultado final, la trayectoria (¿usó las herramientas correctas?), el retrieval y el coste/latencia. Se usa una pirámide:

```mermaid
flowchart TB
    A["Evals online (producción)<br/>feedback de usuarios, scores en Langfuse, muestreo"]
    B["Evals offline con LLM-as-judge (DeepEval)<br/>datasets dorados · nightly / bajo demanda"]
    C["Tests de integración del grafo<br/>LLM falso · Postgres real · pytest"]
    D["Tests unitarios<br/>política, routing, chunking, RLS · pytest · cada commit"]
    A --- B --- C --- D
```

## 2. Niveles de test

### 2.1 Unitarios (pytest, cada commit, sin coste)
- `route_after_model`, `policy_check`, cálculo de coste, chunking, RRF, validación de argumentos y parseo de eventos.
- Son funciones puras: así se diseñan los nodos para que sean testeables.

### 2.2 Integración del grafo (pytest, cada commit, sin coste)
- LLM **falso** con respuestas guionizadas: `GenericFakeChatModel` / `FakeMessagesListChatModel` de `langchain_core`, que devuelven `AIMessage` con `tool_calls` predefinidos. ⚠️ Verificar que el modelo falso soporta `bind_tools` en tu versión; si no, crear un *stub* propio.
- Postgres real en contenedor (servicio de GitHub Actions o `testcontainers`).
- Casos: el agente llama a la tool y termina; una tool sensible provoca una interrupción y el run queda en `waiting_approval`; reanudar con `approve` ejecuta la tool una sola vez; reanudar con `reject` no la ejecuta; un worker muerto a mitad se reanuda desde el checkpoint; se respeta el límite de pasos.
- **Aislamiento multi-tenant** (ver SECURITY §3).

### 2.3 Evals offline con DeepEval (coste controlado)
Datasets versionados en `evals/datasets/*.jsonl` (y opcionalmente sincronizados como *datasets* de Langfuse):

```json
{"id":"refund-01","input":"¿Puedo devolver un producto abierto tras 20 días?",
 "expected_output":"Sí, hasta 30 días si…","expected_tools":["search_knowledge_base"],
 "tags":["rag","policy"]}
```

| Qué se evalúa | Métrica DeepEval | Umbral inicial |
|---|---|---|
| Fidelidad al contexto RAG (alucinación) | `FaithfulnessMetric` | ≥ 0.8 |
| Relevancia de la respuesta | `AnswerRelevancyMetric` | ≥ 0.7 |
| Calidad del retrieval | `ContextualRecallMetric`, `ContextualPrecisionMetric` | ≥ 0.7 |
| Uso correcto de herramientas | `ToolCorrectnessMetric` (compara `tools_called` con `expected_tools`) y `ArgumentCorrectnessMetric` | ≥ 0.8 |
| Tarea completada | `TaskCompletionMetric` (requiere `input`, `actual_output` y `tools_called`) o `GEval` con criterios propios | ≥ 0.7 |
| Calidad de la trayectoria (avanzado, F7) | `PlanQualityMetric`, `PlanAdherenceMetric`, `StepEfficiencyMetric` | a calibrar |
| Criterios de negocio (tono, cita fuentes, no promete lo que no puede) | `GEval` | caso a caso |

Los nombres de las métricas están contrastados con la documentación de DeepEval y sus mirrors a 2026-12. Los parámetros y umbrales por defecto (p. ej. `threshold=0.5` en `ToolCorrectnessMetric`) cambian entre versiones. ⚠️ Revisa deepeval.com/docs al fijar la versión.

Ejemplo de estructura:
```python
# evals/test_support_agent.py
import pytest
from deepeval import assert_test
from deepeval.test_case import LLMTestCase
from deepeval.metrics import FaithfulnessMetric, AnswerRelevancyMetric

@pytest.mark.parametrize("case", load_dataset("support_v1"))
def test_support_agent(case, run_agent):
    result = run_agent(case["input"])          # ejecuta el grafo real
    tc = LLMTestCase(input=case["input"], actual_output=result.output,
                     expected_output=case["expected_output"],
                     retrieval_context=result.retrieved_chunks)
    assert_test(tc, [FaithfulnessMetric(threshold=0.8), AnswerRelevancyMetric(threshold=0.7)])
```

Buenas prácticas:
- Empezar con **20–50 casos reales y difíciles**, no cientos de casos fáciles. Cada bug encontrado en uso se convierte en un caso nuevo.
- Usar un modelo juez **distinto y fijado** (versión concreta) y medir su acuerdo con etiquetas humanas en una muestra.
- **Juez a coste cero:** `deepeval set-ollama <modelo>` hace que DeepEval use un modelo local de Ollama como juez (`deepeval unset-ollama` lo revierte). Con modelos pequeños (8 GB de RAM) es habitual el error *"Evaluation LLM outputted an invalid JSON"*, y sus puntuaciones son menos fiables. Estrategia: juez local para iterar y detectar regresiones gruesas; **juez de pago solo para el informe final de cada fase** (unas decenas de casos con un modelo pequeño cuestan céntimos). Medir el acuerdo local frente a pago es en sí un buen análisis para el portfolio.
- Ejecutar cada caso **k veces** (p. ej. k=3) en métricas críticas y reportar la tasa de acierto: un único pase engaña.
- Comparar siempre **versión A vs. B** del agente sobre el mismo dataset (`eval_runs`). La regresión importa más que el número absoluto.
- Registrar coste y latencia de cada eval: una versión un 2 % mejor y 3 veces más cara puede no merecer la pena.

### 2.4 Evals online
- Feedback 👍/👎 del usuario → `POST /runs/{id}/feedback` → *score* en Langfuse.
- Muestreo de un % de runs de producción evaluados de forma asíncrona con LLM-as-judge.
- Los runs fallidos o con 👎 se revisan semanalmente y se añaden al dataset (el *data flywheel*).

## 3. Observabilidad

### 3.1 Qué se instrumenta

| Señal | Herramienta | Contenido |
|---|---|---|
| Trazas LLM/agente | **Langfuse** (callback handler para LangChain/LangGraph) | Árbol del run: nodos, llamadas LLM (prompt, respuesta, tokens, coste, latencia), tool calls. `session_id = conversation_id`, `user_id` y metadata `{tenant_id, agent_version_id, run_id}`. |
| Logs | `structlog` (JSON) → stdout → CloudWatch Logs | `request_id`, `run_id`, `tenant_id` y `job_id` en cada línea. |
| Métricas de negocio | SQL sobre `runs`, `llm_usage` y `run_events` (+ dashboard en el frontend) | Runs por estado, tasa de éxito, p95 de duración, coste por agente, aprobaciones pendientes y tiempo hasta la decisión. |
| Trazas distribuidas (avanzado) | **OpenTelemetry** (instrumentación de FastAPI, SQLAlchemy, httpx) → ADOT Collector → X-Ray/CloudWatch, o cualquier backend OTLP | Latencia extremo a extremo petición → BD → LLM. |

**Por qué OTel completo no entra en el MVP:** con un monolito, Langfuse y logs con `run_id` ya permiten seguir un run entero. OTel aporta valor cuando hay varios procesos y servicios en la ruta (API → worker → MCP) y en producción en AWS. Como el SDK de Python de Langfuse (v4) está construido sobre OpenTelemetry, añadirlo después es incremental. Además, la especificación MCP 2026-07-28 define cómo propagar `traceparent` en `_meta`, lo que permite trazas que atraviesan servidores MCP propios.

### 3.2 Gestión de prompts
- **MVP:** el system prompt vive en `agent_versions` (versionado con el agente). Los prompts internos de la plataforma (resumen, juez) viven en el repositorio.
- **Avanzado:** Langfuse Prompt Management para iterar prompts sin desplegar, enlazando la versión del prompt con las trazas.

### 3.3 Alertas (fase de producción)
- Tasa de runs `failed` > X % en 15 min.
- Jobs en cola con antigüedad > N min (workers caídos o saturados).
- Coste diario por tenant > umbral.
- Errores 5xx de la API y latencia p95.
- Aprobaciones a punto de caducar.

## 4. Datos a capturar por run (para poder depurar)
- Versión del agente, modelo y parámetros.
- Entrada, salida, número de pasos y duración por nodo.
- Por cada tool call: nombre, argumentos, resultado truncado, latencia, si requirió aprobación y quién decidió.
- Tokens (entrada, salida y caché) y coste por llamada.
- Enlace directo a la traza de Langfuse (`trace_url` guardado en `runs`).

## 5. Control de costes

| Mecanismo | Nivel | Implementación |
|---|---|---|
| Límite de pasos | Run | `max_steps` + `recursion_limit`. |
| Límite de tokens y coste | Run | Acumulado en `state.usage` y comprobado en `route_after_model`. |
| Presupuesto mensual | Tenant | Se comprueba antes de encolar (`402 budget_exceeded`); alertas al 80 %. |
| Rate limiting | Usuario/tenant | Runs por minuto. |
| Enrutado de modelos | Agente | Modelo pequeño para tareas simples (clasificar, resumir, juzgar) y grande para planificar. Configurable por versión y validado con evals. |
| Prompt caching | Llamada | Prefijo estable (system + tools en orden determinista). Anthropic: *caching automático* con un único `cache_control` a nivel de petición (el breakpoint avanza solo a medida que crece la conversación) o breakpoints explícitos por bloque. TTL de 5 min por defecto (1 h con mayor coste de escritura), y por debajo de un mínimo de tokens por modelo no se cachea. OpenAI cachea automáticamente prefijos largos. ⚠️ Verificar la tabla de mínimos y precios en platform.claude.com. |
| Contexto compacto | Llamada | Resultados de tools truncados, `top_k` moderado y resumen de historial. |
| Embeddings | Ingesta | Deduplicación por hash; modelo local por defecto, `text-embedding-3-small` solo si las evals lo justifican. |
| Modelos locales | Desarrollo | Ollama para desarrollo, embeddings y juez de iteración: coste 0. |
| Batch API | Evals | Las evals con juez de pago pueden usar la Batch API de los proveedores (más barata y asíncrona). |
| Caché de respuestas | Avanzado | Solo con Redis y para consultas idénticas sin efectos; la caché semántica tiene riesgo de servir respuestas incorrectas. |

Cálculo del coste:
```
coste = input_tokens·precio_in + output_tokens·precio_out
      + cached_read_tokens·precio_cache_read (+ cache_write si aplica)
```
Con precios de la tabla `model_prices` vigentes en la fecha de la llamada. Langfuse también calcula el coste: úsalo para **contrastar** el tuyo, pero la fuente de verdad para presupuestos es tu base de datos.

**Presupuesto del propio proyecto (aprendizaje):** ver ARCHITECTURE ADR-12. En resumen:
1. Desarrollo diario con Ollama y tests con LLM falso: 0 USD.
2. Un solo proveedor de pago con el crédito prepago mínimo, **límite de gasto mensual configurado en su consola** y el modelo más pequeño. Úsalo solo para validar cada fase y para el informe de evals.
3. En CI **no** se llama a ningún LLM real: las evals con juez se ejecutan en local y el informe se versiona en el repo (`evals/reports/`).
4. El propio mecanismo de presupuesto de la plataforma (límite por run y por tenant) te protege también a ti: configura el tenant demo con un tope de pocos céntimos por run.
