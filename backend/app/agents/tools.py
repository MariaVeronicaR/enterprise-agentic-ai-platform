"""Herramientas (tools) que el agente puede usar.

Una tool tiene dos partes:
- La **descripción** que ve el modelo: nombre, para qué sirve y un JSON Schema con sus
  argumentos. El modelo nunca ejecuta nada; solo responde "quiero llamar a `calculator`
  con `{"expression": "2+2"}`".
- La **función de Python** que ejecuta nuestro código cuando el modelo la pide.

Las tools devuelven siempre texto: es lo que se le pasa al modelo en el siguiente mensaje.
Si algo falla, lanzan `ToolError` con un mensaje pensado para que el modelo pueda corregirse.
"""

import ast
import operator
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openai.types.chat import ChatCompletionFunctionToolParam


class ToolError(Exception):
    """Error que se devuelve al modelo como resultado de la tool (no detiene el agente)."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema de los argumentos
    fn: Callable[..., str]

    def to_openai(self) -> ChatCompletionFunctionToolParam:
        """Formato que espera la API de OpenAI (y la API compatible de Ollama)."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


# --- calculator ---------------------------------------------------------------------------

_BINARY_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_MAX_EXPONENT = 100  # evita expresiones como 9**9**9, que bloquearían el proceso


def _evaluate(node: ast.AST) -> int | float:
    """Recorre el árbol de la expresión y solo acepta números y operadores aritméticos."""
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        if isinstance(node.value, bool):  # True/False también son int en Python
            raise ToolError("Solo se admiten números.")
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ToolError(f"Exponente demasiado grande (máximo {_MAX_EXPONENT}).")
        result: int | float = _BINARY_OPS[type(node.op)](left, right)
        return result
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        unary: int | float = _UNARY_OPS[type(node.op)](_evaluate(node.operand))
        return unary
    raise ToolError("Solo se admiten números, paréntesis y los operadores + - * / // % **.")


def calculator(expression: str) -> str:
    # No se usa eval(): ejecutaría cualquier código Python que escribiera el modelo.
    if "," in expression:
        # "1,250" puede ser 1250 o 1.25: mejor que el modelo lo reescriba sin ambigüedad.
        raise ToolError("Usa punto para los decimales y no separes los miles: 1250.5, no 1.250,5.")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"Expresión no válida: {expression!r}") from exc
    try:
        value = _evaluate(tree)
    except ZeroDivisionError as exc:
        raise ToolError("División entre cero.") from exc
    # 0.1 + 0.2 da 0.30000000000000004: se redondea para que el modelo no lo arrastre.
    return str(round(value, 10)) if isinstance(value, float) else str(value)


CALCULATOR = Tool(
    name="calculator",
    description=(
        "Evalúa una expresión aritmética y devuelve el resultado exacto. Úsala siempre para "
        "hacer cálculos en lugar de calcular de memoria. Ejemplo: '1500 * 0.21'."
    ),
    parameters={
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "Expresión con números y + - * / // % ** y paréntesis.",
            }
        },
        "required": ["expression"],
    },
    fn=calculator,
)


# --- current_time -------------------------------------------------------------------------


def current_time(timezone: str = "Europe/Madrid") -> str:
    try:
        tz = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ToolError(
            f"Zona horaria desconocida: {timezone!r}. Usa un nombre IANA como 'Europe/Madrid'."
        ) from exc
    return datetime.now(tz).isoformat(timespec="seconds")


CURRENT_TIME = Tool(
    name="current_time",
    description="Devuelve la fecha y hora actuales (ISO 8601) en una zona horaria.",
    parameters={
        "type": "object",
        "properties": {
            "timezone": {
                "type": "string",
                "description": "Zona horaria IANA, por ejemplo 'Europe/Madrid' o 'UTC'.",
            }
        },
        "required": [],
    },
    fn=current_time,
)


DEFAULT_TOOLS: list[Tool] = [CALCULATOR, CURRENT_TIME]
