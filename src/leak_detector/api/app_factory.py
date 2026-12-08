from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from leak_detector import __version__
from leak_detector.api.api_router_factory import ApiRouterFactory
from leak_detector.service.monitoring_service import MonitoringService


class AppFactory:
    """Creates the FastAPI app: JSON API under /api and the dashboard at /."""

    WEB_DIR = Path(__file__).resolve().parent.parent / "web"

    def __init__(self, service: MonitoringService) -> None:
        self._service = service

    def create(self) -> FastAPI:
        app = FastAPI(title="Acoustic Leak Detector demo", version=__version__)
        app.include_router(ApiRouterFactory(self._service).create())
        app.mount("/static", StaticFiles(directory=self.WEB_DIR), name="static")
        index = self.WEB_DIR / "index.html"

        @app.get("/", include_in_schema=False)
        def dashboard() -> FileResponse:
            return FileResponse(index)

        @app.get("/health", include_in_schema=False)
        def health() -> dict[str, str]:
            return {"status": "ok"}

        return app
