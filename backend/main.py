"""
FastAPI application factory with APScheduler lifespan.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import settings

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.testing:
        from backend.scheduler import scheduler, register_jobs
        register_jobs()
        scheduler.start()
        logger.info("Scheduler started")
    yield
    if not settings.testing:
        from backend.scheduler import scheduler
        scheduler.shutdown(wait=True)
        logger.info("Scheduler stopped")


def create_app(start_scheduler: bool = True) -> FastAPI:
    app = FastAPI(
        title="Paper Trading Bot",
        version="0.1.0",
        lifespan=lifespan if start_scheduler else _noop_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://localhost:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    from backend.api.routers import portfolio, trades, config, decisions, pipeline, analyst
    app.include_router(portfolio.router, prefix="/api")
    app.include_router(trades.router, prefix="/api")
    app.include_router(config.router, prefix="/api")
    app.include_router(decisions.router, prefix="/api")
    app.include_router(pipeline.router, prefix="/api")
    app.include_router(analyst.router, prefix="/api")

    return app


@asynccontextmanager
async def _noop_lifespan(app: FastAPI):
    yield


app = create_app(start_scheduler=not settings.testing)
