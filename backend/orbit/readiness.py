import asyncio
import smtplib
from typing import TypedDict

import httpx
from redis import Redis
from sqlalchemy import create_engine, text

from orbit.config import Settings


class Check(TypedDict):
    status: str


def _database(settings: Settings) -> None:
    engine = create_engine(settings.database_url, connect_args={"connect_timeout": 2})
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    finally:
        engine.dispose()


def _redis(settings: Settings) -> None:
    with Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2) as r:
        r.ping()


def _smtp(settings: Settings) -> None:
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=2) as smtp:
        if smtp.noop()[0] != 250:
            raise RuntimeError("SMTP unavailable")


async def check_dependencies(settings: Settings) -> dict[str, Check]:
    async def check(name: str) -> tuple[str, Check]:
        try:
            if name == "model":
                if settings.model_provider == "ollama":
                    async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
                        base_url = settings.ollama_base_url.rstrip("/")
                        response = await client.get(f"{base_url}/api/tags")
                        response.raise_for_status()
                        names = {m["name"] for m in response.json()["models"]}
                        model = settings.ollama_model
                        if model not in names and f"{model}:latest" not in names:
                            raise ValueError("Configured model is not installed")
            else:
                await asyncio.to_thread(
                    {"database": _database, "redis": _redis, "smtp": _smtp}[name], settings
                )
            return name, {"status": "ok"}
        except Exception:
            # Do not return driver exceptions, credentials or connection strings.
            return name, {"status": "unavailable"}

    return dict(await asyncio.gather(*(check(n) for n in ("database", "redis", "smtp", "model"))))
