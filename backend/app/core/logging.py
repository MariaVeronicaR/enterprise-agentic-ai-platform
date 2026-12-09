"""Logging estructurado con structlog.

Cada línea de log es un JSON con campos (`event`, `level`, `timestamp`, y los que añadas).
Así, más adelante se podrá filtrar por `run_id` o `tenant_id` en CloudWatch o en la terminal.
En local se puede poner LOG_JSON=false para ver logs legibles con colores.
"""

import logging

import structlog


def configure_logging(level: str = "INFO", json: bool = True) -> None:
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,  # añade campos de contexto (p. ej. request_id)
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
        cache_logger_on_first_use=True,
    )
