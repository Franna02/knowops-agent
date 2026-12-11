"""Create the FastAPI application and manage database resources."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.errors import register_validation_handler
from app.api.router import router
from app.core.config import PROJECT_ROOT, Settings
from app.db.session import Database
from app.services.answers import AnswerGenerator
from app.services.embeddings import Embedder


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        database = Database(configuration)
        application.state.database = database
        try:
            yield
        finally:
            await database.close()

    application = FastAPI(
        title=configuration.app_name,
        version="0.1.0",
        description="工单协作、组织权限、文档版本解析和授权范围内的向量检索。",
        lifespan=lifespan,
    )
    application.state.settings = configuration
    application.state.embedder = Embedder(configuration.embedding_cache)
    application.state.answer_generator = AnswerGenerator(configuration)
    register_validation_handler(application)

    @application.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path == "/":
            response.headers["Cache-Control"] = "no-cache"
        return response

    application.include_router(router)
    frontend = PROJECT_ROOT / "frontend" / "dist"
    if frontend.is_dir():
        application.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return application
