from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from leak_detector import __version__
from leak_detector.api.api_router_factory import ApiRouterFactory
from leak_detector.api.recording_router_factory import RecordingRouterFactory
from leak_detector.recordings.recording_gateway import RecordingGateway
from leak_detector.service.monitoring_service import MonitoringService


class AppFactory:
    """Creates the FastAPI app: JSON API under /api and the dashboard at /."""

    WEB_DIR = Path(__file__).resolve().parent.parent / "web"

    def __init__(self, service: MonitoringService, recordings: RecordingGateway | None = None) -> None:
        self._service = service
        self._recordings = recordings

    def create(self) -> FastAPI:
        """Assemble the FastAPI app: API routers, static files, the dashboard page and /health."""
        app = FastAPI(title="Acoustic Leak Detector demo", version=__version__)
        app.include_router(ApiRouterFactory(self._service).create())
        if self._recordings is not None:
            app.include_router(RecordingRouterFactory(self._recordings).create())
        app.mount("/static", StaticFiles(directory=self.WEB_DIR), name="static")
        index = self.WEB_DIR / "index.html"

        @app.get("/", include_in_schema=False)
        def dashboard() -> FileResponse:
            """Serve the single-page dashboard."""
            return FileResponse(index)

        @app.get("/health", include_in_schema=False)
        def health() -> dict[str, str]:
            """Liveness probe used by the container smoke test."""
            return {"status": "ok"}

        return app
