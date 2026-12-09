"""Configuración de la aplicación.

Se lee de variables de entorno (y de `.env` en desarrollo). Cada valor tiene un tipo:
si falta algo obligatorio o tiene un formato incorrecto, la app falla al arrancar
en lugar de fallar más tarde en mitad de una petición.
"""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["local", "ci", "demo", "prod"] = "local"
    log_level: str = "INFO"
    log_json: bool = True

    # postgresql+asyncpg://usuario:contraseña@host:puerto/base_de_datos
    database_url: str = "postgresql+asyncpg://agentic:agentic@localhost:5432/agentic"


@lru_cache
def get_settings() -> Settings:
    """Una única instancia por proceso (se cachea la primera vez que se pide)."""
    return Settings()
