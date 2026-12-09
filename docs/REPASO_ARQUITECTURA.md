# Repaso rápido de la arquitectura

> Resumen en lenguaje sencillo. El detalle completo está en [ARCHITECTURE.md](ARCHITECTURE.md) y en los demás documentos de `docs/`.

## Qué es
Una aplicación web donde una empresa configura **agentes de IA**: programas que reciben una tarea en texto, deciden qué pasos dar, usan herramientas para completarla y piden permiso antes de hacer algo con consecuencias.

## Las piezas

**1. Frontend (React)**
La interfaz web. Sirve para crear agentes, lanzar tareas, ver los pasos que da el agente mientras trabaja y aprobar o rechazar acciones.

**2. API (FastAPI, Python)**
Recibe las peticiones del frontend. Comprueba quién eres y qué puedes hacer, guarda datos y, cuando pides ejecutar un agente, **no lo ejecuta**: solo lo deja apuntado como trabajo pendiente y responde enseguida.

**3. Worker (Python, mismo código que la API)**
Un proceso aparte que está siempre mirando si hay trabajos pendientes. Cuando encuentra uno, ejecuta el agente. Está separado de la API porque un agente puede tardar minutos, o quedarse horas esperando una aprobación, y una petición web no puede quedarse abierta tanto tiempo.

**4. PostgreSQL**
La única base de datos. Guarda:
- usuarios, empresas y agentes;
- los documentos troceados y sus vectores (para buscar por significado);
- el estado del agente después de cada paso, para poder continuar si algo falla;
- la lista de trabajos pendientes;
- los eventos de cada ejecución (qué hizo el agente y cuándo).

**5. LLM (Ollama en local, o Claude/GPT de pago)**
El modelo que lee la tarea y decide el siguiente paso: responder o usar una herramienta. Ollama es gratis y corre en tu ordenador; el de pago solo se usa para comprobar la calidad.

**6. LangGraph**
La librería que define el ciclo del agente como un grafo de pasos:
`llamar al modelo → ¿quiere usar una herramienta? → ¿es peligrosa? → pedir aprobación → ejecutarla → volver a llamar al modelo → terminar`.
Además guarda el estado en Postgres después de cada paso.

**7. Herramientas**
Funciones de Python que el modelo puede pedir que se ejecuten: buscar en documentos, llamar a una API, crear un ticket. Cada una tiene un nivel de riesgo: las de **solo lectura** se ejecutan directamente y las que **modifican algo** necesitan aprobación.

**8. RAG**
Cuando subes un documento, se divide en trozos y cada trozo se convierte en un vector (una lista de números que representa su significado). Cuando el agente necesita información, busca los trozos más parecidos a la pregunta y los usa para responder, citando la fuente.

**9. MCP**
Un protocolo estándar para conectar el agente con programas externos. Si un programa ofrece un servidor MCP, el agente puede usar sus funciones sin que tú programes esa integración.

**10. Aprobación humana**
Cuando el agente quiere usar una herramienta de riesgo, la ejecución se **pausa** y su estado se guarda. Aparece una solicitud en la web. Cuando apruebas, rechazas o editas, el worker retoma la ejecución desde donde se quedó.

**11. Multi-empresa**
Todas las empresas comparten la base de datos, y cada fila tiene un `tenant_id`. Postgres tiene una regla (Row-Level Security) que impide leer filas de otra empresa aunque el código tenga un error.

**12. Observabilidad y evaluación**
- **Langfuse** registra cada llamada al modelo: qué se le envió, qué respondió, cuántos tokens usó y cuánto costó.
- **DeepEval** ejecuta una lista de preguntas con respuestas esperadas y puntúa al agente, para saber si un cambio lo mejora o lo empeora.

## Flujo de una ejecución

1. El usuario envía una tarea desde la web.
2. La API la guarda como pendiente y responde "aceptada".
3. El worker la recoge y empieza el ciclo del agente.
4. En cada paso, el estado se guarda en Postgres y se envía un evento a la web, que lo muestra en tiempo real.
5. Si el agente quiere hacer algo de riesgo, se pausa y espera aprobación.
6. Al aprobar, el worker continúa.
7. Al terminar, se guardan el resultado, los tokens usados y el coste.

## Las 4 decisiones principales
1. **API y worker separados**, porque los agentes tardan y pueden quedarse esperando.
2. **Solo Postgres**, para no mantener varios sistemas siendo una sola persona.
3. **Las acciones de riesgo las bloquea el código, no el modelo**, porque el modelo puede equivocarse o ser manipulado por el contenido que lee.
4. **Todo en local y gratis mientras aprendes**; los servicios de pago solo para comprobaciones puntuales.
