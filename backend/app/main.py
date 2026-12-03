import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from .collector import Collector
from .config import Settings
from .docker_client import DockerClient


def create_app(settings: Settings | None = None, docker: DockerClient | None = None, poll: bool = True) -> FastAPI:
    settings = settings or Settings.from_env()
    collector = Collector(
        docker or DockerClient(settings.docker_url),
        settings.poll_interval,
        settings.max_concurrency,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if poll:
            collector.start()
        yield
        await collector.stop()

    app = FastAPI(title="homelab-ui", lifespan=lifespan)
    app.state.collector = collector

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/services")
    async def list_services():
        snap = collector.snapshot
        if snap is None and not poll:
            snap = await collector.refresh()
        if snap is None or (snap.get("error") and not snap["services"]):
            raise HTTPException(503, "Docker est injoignable")
        return snap

    @app.get("/api/services/stream")
    async def stream_services():
        return StreamingResponse(
            collector.stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    if os.path.isdir(settings.static_dir):
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="static")
    return app



def get_app() -> FastAPI:
    return create_app()
