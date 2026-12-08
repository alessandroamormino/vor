import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncEngine

from vor.api.spa import SPAStaticFiles
from vor.core.db import create_engine
from vor.core.settings import Settings
from vor.db.migrate import current_revision

log = logging.getLogger("vor.api")


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    schema_revision: str | None


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine: AsyncEngine | None = None
        if settings is not None and settings.database_url is not None:
            engine = create_engine(settings.database_dsn())
        app.state.engine = engine
        yield
        if engine is not None:
            await engine.dispose()

    app = FastAPI(title="vor", version="1", lifespan=lifespan)

    @app.get("/v1/health", response_model=Health, operation_id="getHealth")
    async def health(request: Request, response: Response) -> Health:
        engine: AsyncEngine | None = getattr(request.app.state, "engine", None)
        try:
            if engine is None:
                raise RuntimeError("no database configured")
            async with engine.connect() as conn:
                return Health(status="ok", schema_revision=await current_revision(conn))
        except Exception as exc:
            log.error("health check failed: %s", type(exc).__name__)
            response.status_code = 503
            return Health(status="unavailable", schema_revision=None)

    if settings is not None and settings.web_dir is not None and settings.web_dir.is_dir():
        app.mount("/", SPAStaticFiles(directory=settings.web_dir, html=True), name="spa")

    return app
