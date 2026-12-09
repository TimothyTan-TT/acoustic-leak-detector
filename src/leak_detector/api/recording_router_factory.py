from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from leak_analysis import LeakKind, NoiseSource
from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.recordings.recording_analysis import RecordingAnalysis
from leak_detector.recordings.recording_gateway import RecordingGateway
from leak_detector.recordings.recording_label import RecordingLabel
from leak_detector.recordings.retrain_status import RetrainStatus


class RecordingRouterFactory:
    """JSON API for uploaded recordings, under /api/recordings.

    Uploads are the raw WAV bytes as the request body (``Content-Type:
    audio/wav``), with everything else in the query string.
    """

    MAX_UPLOAD_BYTES = 20 * 1024 * 1024

    def __init__(self, gateway: RecordingGateway) -> None:
        self._gateway = gateway

    def create(self) -> APIRouter:
        """Build the /api/recordings router."""
        router = APIRouter(prefix="/api/recordings", tags=["recordings"])
        gateway = self._gateway
        read_wav = self._read_wav

        @router.post("/analyse")
        async def analyse(
            request: Request,
            sensor_id: Annotated[str, Query(max_length=100)] = "recording",
            pipe_id: Annotated[str, Query(max_length=100)] = "unknown",
        ) -> RecordingAnalysis:
            """Analyse an uploaded WAV file as if one sensor had recorded it."""
            data = await read_wav(request)
            try:
                return await run_in_threadpool(gateway.analyse, data, sensor_id, pipe_id)
            except ValueError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, self._message(error)) from error

        @router.post("/analyses/{event_id}/summary")
        async def summarise(event_id: str) -> EventSummary:
            """AI-written summary for an analysed recording."""
            try:
                return await run_in_threadpool(gateway.summarise, event_id)
            except KeyError as error:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown recording analysis {event_id}") from error

        @router.get("")
        def list_recordings() -> list[LabelledRecording]:
            """Every saved, labelled recording."""
            return gateway.recordings()

        @router.post("", status_code=status.HTTP_201_CREATED)
        async def save(
            request: Request,
            *,
            label: LeakKind,
            intensity: Annotated[float | None, Query(ge=0.0, le=1.0)] = None,
            noise_source: NoiseSource | None = None,
            sensor_id: Annotated[str | None, Query(max_length=100)] = None,
            pipe_id: Annotated[str | None, Query(max_length=100)] = None,
            filename: Annotated[str, Query(max_length=255)] = "",
            notes: Annotated[str, Query(max_length=1000)] = "",
        ) -> LabelledRecording:
            """Save a labelled WAV file for retraining."""
            data = await read_wav(request)
            try:
                labelled = RecordingLabel(
                    label=label,
                    intensity=intensity,
                    noise_source=noise_source,
                    sensor_id=sensor_id,
                    pipe_id=pipe_id,
                    filename=filename,
                    notes=notes,
                )
                return await run_in_threadpool(gateway.save, data, labelled)
            except ValueError as error:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, self._message(error)) from error

        @router.delete("/{recording_id}", status_code=status.HTTP_204_NO_CONTENT)
        def delete(recording_id: str) -> Response:
            """Delete a saved recording."""
            if not gateway.delete(recording_id):
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown recording {recording_id}")
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        @router.get("/retrain")
        def retrain_status() -> RetrainStatus:
            """Progress and result of the latest retraining."""
            return gateway.status()

        @router.post("/retrain", status_code=status.HTTP_202_ACCEPTED)
        def retrain() -> RetrainStatus:
            """Start retraining in the background (409 if already running)."""
            try:
                return gateway.start_retraining()
            except RuntimeError as error:
                raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error

        return router

    @staticmethod
    def _message(error: ValueError) -> str:
        """A short reason, not pydantic's full dump of the record it was building."""
        if isinstance(error, ValidationError):
            return "; ".join(str(e["msg"]).removeprefix("Value error, ") for e in error.errors())
        return str(error)

    async def _read_wav(self, request: Request) -> bytes:
        """Read the request body, refusing empty uploads and anything over 20 MB."""
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.MAX_UPLOAD_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Recording is larger than 20 MB")
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > self.MAX_UPLOAD_BYTES:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Recording is larger than 20 MB")
        if not data:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No recording was uploaded")
        return bytes(data)
