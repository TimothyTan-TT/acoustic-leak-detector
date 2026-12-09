from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from leak_detector import __version__
from leak_detector.api.api_router_factory import ApiRouterFactory
from leak_detector.api.pipe_record_router_factory import PipeRecordRouterFactory
from leak_detector.api.recording_router_factory import RecordingRouterFactory
from leak_detector.api.request_size_limit import RequestSizeLimit
from leak_detector.api.validation_error_handler import ValidationErrorHandler
from leak_detector.recordings.recording_gateway import RecordingGateway
from leak_detector.records.pipe_record_service import PipeRecordService
from leak_detector.service.monitoring_service import MonitoringService


class AppFactory:
    """Creates the FastAPI app: JSON API under /api and the dashboard at /.

    Recordings and pipe records are optional: without them their routes are left out (and the
    dashboard says pipe records are unavailable), which keeps tests that don't need them simple.
    """

    WEB_DIR = Path(__file__).resolve().parent.parent / "web"
    MAX_JSON_BYTES = 2 * 1024 * 1024
    """Largest request body outside recording uploads (which allow 20 MB); the largest building is ~300 kB."""

    def __init__(
        self,
        service: MonitoringService,
        recordings: RecordingGateway | None = None,
        records: PipeRecordService | None = None,
    ) -> None:
        self._service = service
        self._recordings = recordings
        self._records = records

    def create(self) -> FastAPI:
        """Assemble the FastAPI app: API routers, static files, the dashboard page and /health."""
        app = FastAPI(title="Acoustic Leak Detector demo", version=__version__)
        app.add_middleware(RequestSizeLimit, max_bytes=self.MAX_JSON_BYTES, exempt_prefixes=("/api/recordings",))
        app.add_exception_handler(RequestValidationError, ValidationErrorHandler())
        app.include_router(ApiRouterFactory(self._service).create())
        if self._recordings is not None:
            app.include_router(RecordingRouterFactory(self._recordings).create())
        if self._records is not None:
            app.include_router(PipeRecordRouterFactory(self._records).create())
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
