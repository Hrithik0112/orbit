from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    simulation_mode: bool = True
    model_provider: Literal["fixture", "ollama"] = "fixture"
    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_model: str = ""
    database_url: str = "postgresql+psycopg://orbit:orbit_local_only@postgres:5432/orbit"
    redis_url: str = "redis://redis:6379/0"
    smtp_host: Literal["mailpit", "localhost", "127.0.0.1"] = "mailpit"
    public_api_port: Annotated[int, Field(ge=1, le=65535)] = 8000
    smtp_port: Annotated[int, Field(ge=1025, le=1025)] = 1025
    workflow_wait_seconds: Annotated[int, Field(ge=1, le=300)] = 2
    workflow_conversion_seconds: Annotated[int, Field(ge=1, le=300)] = 45
    asset_export_dir: str = ".orbit-exports"
    asset_export_backend: Literal["file", "s3"] = "file"
    workflow_transport: Literal["redis", "sqs"] = "redis"
    orbit_aws_endpoint: str = ""

    @model_validator(mode="after")
    def validate_local_mode(self) -> "Settings":
        if not self.simulation_mode:
            raise ValueError("This build supports simulation mode only")
        if self.asset_export_backend == "s3" or self.workflow_transport == "sqs":
            endpoint = urlsplit(self.orbit_aws_endpoint)
            if (
                endpoint.scheme != "http"
                or endpoint.hostname not in {"floci", "localhost", "127.0.0.1", "::1"}
                or endpoint.username
                or endpoint.password
                or endpoint.path not in {"", "/"}
                or endpoint.query
                or endpoint.fragment
            ):
                raise ValueError("ORBIT_AWS_ENDPOINT must refer to the local Floci emulator.")
        if self.model_provider == "ollama":
            if not self.ollama_model.strip() or self.ollama_model.endswith((":cloud", "-cloud")):
                raise ValueError("OLLAMA_MODEL is required and must name an installed local model.")
            url = urlsplit(self.ollama_base_url)
            if (
                url.scheme != "http"
                or url.hostname
                not in {
                    "localhost",
                    "127.0.0.1",
                    "::1",
                    "host.docker.internal",
                }
                or url.username
                or url.password
                or url.path not in {"", "/"}
                or url.query
                or url.fragment
            ):
                raise ValueError("OLLAMA_BASE_URL must refer to the local Ollama service.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
