"""Configuración de la aplicación.

Se lee de variables de entorno (y de `.env` en desarrollo). Cada valor tiene un tipo:
si falta algo obligatorio o tiene un formato incorrecto, la app falla al arrancar
en lugar de fallar más tarde en mitad de una petición.
"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_parse_none_str="null"
    )

    environment: Literal["local", "ci", "demo", "prod"] = "local"
    log_level: str = "INFO"
    log_json: bool = True

    # postgresql+asyncpg://usuario:contraseña@host:puerto/base_de_datos
    database_url: str = "postgresql+asyncpg://agentic:agentic@localhost:5432/agentic"

    # LLM. Por defecto, Ollama en local a través de su API compatible con OpenAI (coste 0).
    # Para usar OpenAI basta con cambiar estas variables (LLM_BASE_URL, LLM_API_KEY, LLM_MODEL).
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: SecretStr = SecretStr("ollama")  # Ollama no lo comprueba, pero el SDK pide uno
    llm_model: str = "qwen3:4b"
    # Cuánto "piensa" el modelo antes de responder. "low" hace que qwen3:4b tarde ~9 s en
    # lugar de ~14 s por llamada. Usa LLM_REASONING_EFFORT=null si el modelo no admite el parámetro.
    llm_reasoning_effort: Literal["none", "low", "medium", "high"] | None = "low"


@lru_cache
def get_settings() -> Settings:
    """Una única instancia por proceso (se cachea la primera vez que se pide)."""
    return Settings()
