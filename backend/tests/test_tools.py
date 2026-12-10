import pytest

from app.agents.tools import ToolError, calculator, current_time


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("1250 * 1.21", "1512.5"),
        ("(2 + 3) * 4", "20"),
        ("-5 + 2", "-3"),
        ("7 // 2", "3"),
        ("2 ** 10", "1024"),
        ("0.1 + 0.2", "0.3"),
    ],
)
def test_calculator(expression: str, expected: str) -> None:
    assert calculator(expression) == expected


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('ls')",  # código Python: debe rechazarse
        "abs(-1)",  # llamadas a funciones
        "x + 1",  # variables
        "'a' * 3",  # texto
        "True + 1",  # booleanos
        "9 ** 9 ** 9",  # exponente gigante (bloquearía el proceso)
        "1 / 0",
        "1250 * 0,21",  # coma decimal ambigua
        "2 +",  # sintaxis incorrecta
    ],
)
def test_calculator_rejects(expression: str) -> None:
    with pytest.raises(ToolError):
        calculator(expression)


def test_current_time() -> None:
    assert current_time("UTC").endswith("+00:00")


def test_current_time_unknown_timezone() -> None:
    with pytest.raises(ToolError):
        current_time("Marte/Olympus")
