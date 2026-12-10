"""Tests del bucle de agente con un LLM falso (sin red, sin Ollama, coste 0).

El LLM falso devuelve respuestas fijas con la misma forma que la API real
(`ChatCompletion`), y guarda lo que recibe para comprobar qué le envía el agente.
"""

from typing import Any

import pytest
from openai import OpenAI
from openai.types.chat import ChatCompletion

from app.agents.manual_loop import MaxStepsExceededError, execute_tool, run_agent
from app.agents.tools import CALCULATOR, DEFAULT_TOOLS


def _completion(message: dict[str, Any]) -> ChatCompletion:
    finish_reason = "tool_calls" if message.get("tool_calls") else "stop"
    return ChatCompletion.model_validate(
        {
            "id": "fake",
            "object": "chat.completion",
            "created": 0,
            "model": "fake",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": {"role": "assistant", "content": None, **message},
                }
            ],
        }
    )


def text(content: str) -> ChatCompletion:
    return _completion({"content": content})


def tool_call(name: str, arguments: str, call_id: str = "call_1") -> ChatCompletion:
    return _completion(
        {
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            ]
        }
    )


class FakeLLM:
    """Imita `client.chat.completions.create` devolviendo las respuestas en orden."""

    def __init__(self, responses: list[ChatCompletion]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.chat = self
        self.completions = self

    def create(self, **kwargs: Any) -> ChatCompletion:
        # Copia de los mensajes: el agente sigue añadiendo a la misma lista después.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)

    def as_client(self) -> OpenAI:
        return self  # type: ignore[return-value]


def test_answer_without_tools() -> None:
    llm = FakeLLM([text("Hola")])

    result = run_agent("Saluda", client=llm.as_client(), model="fake")

    assert result.answer == "Hola"
    assert result.llm_calls == 1
    assert result.tool_calls == []
    # Al LLM se le envían las tools disponibles en cada llamada.
    sent_tools = [t["function"]["name"] for t in llm.requests[0]["tools"]]
    assert sent_tools == [t.name for t in DEFAULT_TOOLS]


def test_tool_call_then_answer() -> None:
    llm = FakeLLM(
        [
            tool_call("calculator", '{"expression": "1250 * 1.21"}'),
            text("Cuesta 1512,5 euros."),
        ]
    )

    result = run_agent("¿1250 con IVA?", client=llm.as_client(), model="fake")

    assert result.answer == "Cuesta 1512,5 euros."
    assert result.llm_calls == 2
    assert [(r.name, r.result) for r in result.tool_calls] == [("calculator", "1512.5")]

    # En la segunda llamada, el LLM recibe su petición de tool y el resultado, enlazados por id.
    second = llm.requests[1]["messages"]
    assert second[-2]["role"] == "assistant"
    assert second[-2]["tool_calls"][0]["id"] == "call_1"
    assert second[-1] == {"role": "tool", "tool_call_id": "call_1", "content": "1512.5"}


def test_tool_error_is_returned_to_the_model() -> None:
    """Un error de la tool no rompe el agente: el modelo lo ve y puede corregirse."""
    llm = FakeLLM(
        [
            tool_call("calculator", '{"expression": "1250 * 0,21"}', call_id="a"),
            tool_call("calculator", '{"expression": "1250 * 0.21"}', call_id="b"),
            text("262,5 euros."),
        ]
    )

    result = run_agent("IVA de 1250", client=llm.as_client(), model="fake")

    assert result.tool_calls[0].result.startswith("Error:")
    assert result.tool_calls[1].result == "262.5"
    assert result.answer == "262,5 euros."


def test_max_steps() -> None:
    llm = FakeLLM(
        [tool_call("calculator", '{"expression": "1+1"}', call_id=str(i)) for i in range(3)]
    )

    with pytest.raises(MaxStepsExceededError):
        run_agent("bucle", client=llm.as_client(), model="fake", max_steps=3)


def test_reasoning_effort_only_sent_when_configured() -> None:
    llm = FakeLLM([text("a"), text("b")])

    run_agent("x", client=llm.as_client(), model="fake")
    run_agent("x", client=llm.as_client(), model="fake", reasoning_effort="low")

    assert "omit" in repr(llm.requests[0]["reasoning_effort"]).lower()
    assert llm.requests[1]["reasoning_effort"] == "low"


@pytest.mark.parametrize(
    ("name", "arguments", "expected_start"),
    [
        ("calculator", '{"expression": "2+2"}', "4"),
        ("unknown", "{}", "Error: la herramienta 'unknown' no existe"),
        ("calculator", "no es json", "Error: los argumentos deben ser un objeto JSON"),
        ("calculator", '["2+2"]', "Error: los argumentos deben ser un objeto JSON"),
        ("calculator", '{"expr": "2+2"}', "Error: argumentos no válidos para calculator"),
    ],
)
def test_execute_tool(name: str, arguments: str, expected_start: str) -> None:
    result = execute_tool({CALCULATOR.name: CALCULATOR}, name, arguments)
    assert result.startswith(expected_start)
