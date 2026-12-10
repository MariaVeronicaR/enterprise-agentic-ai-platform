"""Bucle de agente escrito a mano (Fase 1, paso 1), sin LangChain ni LangGraph.

Un agente es un bucle:
  1. Se envía al LLM la conversación y la lista de tools disponibles.
  2. Si el LLM responde con texto, esa es la respuesta final: se termina.
  3. Si el LLM pide una o varias tools (`tool_calls`), nuestro código las ejecuta, añade
     cada resultado a la conversación (mensaje con role "tool") y vuelve al paso 1.

`max_steps` limita las vueltas: sin él, un modelo que pide tools sin parar no terminaría nunca.

Uso:  uv run python -m app.agents.manual_loop "¿Cuánto es el 21 % de 1.250?"
"""

import json
import sys
import time
from dataclasses import dataclass, field

import structlog
from openai import OpenAI, omit
from openai.types.chat import (
    ChatCompletionMessageFunctionToolCall,
    ChatCompletionMessageParam,
)
from openai.types.shared import ReasoningEffort

from app.agents.tools import DEFAULT_TOOLS, Tool, ToolError
from app.core.config import get_settings

log = structlog.get_logger()

SYSTEM_PROMPT = (
    "Eres un asistente que responde en español, de forma breve. "
    "Usa las herramientas disponibles para calcular o consultar datos: no inventes resultados. "
    "Cuando tengas la información necesaria, responde directamente."
)


@dataclass
class ToolCallRecord:
    name: str
    arguments: str
    result: str


@dataclass
class AgentResult:
    answer: str
    llm_calls: int
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    messages: list[ChatCompletionMessageParam] = field(default_factory=list)


class MaxStepsExceededError(Exception):
    """El modelo siguió pidiendo tools después de `max_steps` llamadas."""


def execute_tool(tools: dict[str, Tool], name: str, raw_arguments: str) -> str:
    """Ejecuta una tool y devuelve siempre texto.

    Los errores se devuelven como texto en lugar de lanzar una excepción: así el modelo ve
    qué ha fallado (tool inexistente, argumentos mal formados...) y puede intentarlo de nuevo.
    """
    tool = tools.get(name)
    if tool is None:
        return f"Error: la herramienta {name!r} no existe. Disponibles: {', '.join(tools)}."
    try:
        arguments = json.loads(raw_arguments or "{}")
        if not isinstance(arguments, dict):
            raise TypeError
    except (json.JSONDecodeError, TypeError):
        return f"Error: los argumentos deben ser un objeto JSON, se recibió {raw_arguments!r}."
    try:
        return tool.fn(**arguments)
    except ToolError as exc:
        return f"Error: {exc}"
    except TypeError as exc:  # argumentos que la función no acepta
        return f"Error: argumentos no válidos para {name}: {exc}"


def run_agent(
    question: str,
    *,
    client: OpenAI,
    model: str,
    tools: list[Tool] = DEFAULT_TOOLS,
    max_steps: int = 5,
    reasoning_effort: ReasoningEffort | None = None,
) -> AgentResult:
    tools_by_name = {tool.name: tool for tool in tools}
    tool_specs = [tool.to_openai() for tool in tools]

    messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]
    records: list[ToolCallRecord] = []

    for step in range(1, max_steps + 1):
        # 1. Llamada al LLM con toda la conversación hasta ahora.
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tool_specs,
            # Parámetro opcional: `omit` hace que no se envíe (no todos los modelos lo admiten).
            reasoning_effort=reasoning_effort or omit,
        )
        message = response.choices[0].message
        calls = [
            c
            for c in message.tool_calls or []
            if isinstance(c, ChatCompletionMessageFunctionToolCall)
        ]

        # 2. Sin tool calls: el modelo ha dado la respuesta final.
        if not calls:
            answer = message.content or ""
            messages.append({"role": "assistant", "content": answer})
            return AgentResult(answer=answer, llm_calls=step, tool_calls=records, messages=messages)

        # 3. El modelo pide tools. Primero se guarda su mensaje (con los tool_calls) en la
        #    conversación: la API exige que cada resultado responda a un tool_call previo.
        messages.append(
            {
                "role": "assistant",
                "content": message.content,
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.function.name, "arguments": c.function.arguments},
                    }
                    for c in calls
                ],
            }
        )
        # Después se ejecuta cada tool y se añade su resultado, enlazado por tool_call_id.
        for call in calls:
            result = execute_tool(tools_by_name, call.function.name, call.function.arguments)
            log.info("agent.tool_call", step=step, tool=call.function.name, result=result)
            records.append(ToolCallRecord(call.function.name, call.function.arguments, result))
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    raise MaxStepsExceededError(f"El agente no terminó en {max_steps} llamadas al LLM.")


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit('Uso: python -m app.agents.manual_loop "tu pregunta"')
    question = " ".join(sys.argv[1:])

    settings = get_settings()
    client = OpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key.get_secret_value())

    started = time.perf_counter()
    result = run_agent(
        question,
        client=client,
        model=settings.llm_model,
        reasoning_effort=settings.llm_reasoning_effort,
    )
    elapsed = time.perf_counter() - started

    print(f"\nPregunta: {question}")
    for record in result.tool_calls:
        print(f"  🔧 {record.name}({record.arguments}) → {record.result}")
    print(f"\nRespuesta: {result.answer}")
    print(f"\n({settings.llm_model}: {result.llm_calls} llamadas al LLM en {elapsed:.1f} s)")


if __name__ == "__main__":
    main()
