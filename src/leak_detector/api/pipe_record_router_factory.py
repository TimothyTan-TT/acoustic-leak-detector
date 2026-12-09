from fastapi import APIRouter, HTTPException, status

from leak_detector.api.http_errors import HttpErrors
from leak_detector.records.new_maintenance_entry import NewMaintenanceEntry
from leak_detector.records.pipe_asset_details import PipeAssetDetails
from leak_detector.records.pipe_record_service import PipeRecordService
from leak_detector.records.pipe_record_view import PipeRecordView


class PipeRecordRouterFactory:
    """Builds the /api/pipes routes for pipe asset records and maintenance history."""

    def __init__(self, records: PipeRecordService) -> None:
        self._records = records

    def create(self) -> APIRouter:
        """Build the router with every pipe record route bound to the service."""
        router = APIRouter(prefix="/api/pipes")
        records = self._records

        @router.get("/{pipe_id}/record")
        def get_record(pipe_id: str) -> PipeRecordView:
            """A pipe's details (install date, size, rating, condition), key dates and maintenance history."""
            with HttpErrors.unknown("pipe", pipe_id):
                return records.record(pipe_id)

        @router.put("/{pipe_id}/record")
        def put_record(pipe_id: str, details: PipeAssetDetails) -> PipeRecordView:
            """Replace a pipe's details."""
            with HttpErrors.unknown("pipe", pipe_id):
                return records.update_details(pipe_id, details)

        @router.post("/{pipe_id}/maintenance", status_code=status.HTTP_201_CREATED)
        def post_maintenance(pipe_id: str, entry: NewMaintenanceEntry) -> PipeRecordView:
            """Log an inspection or maintenance visit; returns the updated record."""
            with HttpErrors.unknown("pipe", pipe_id):
                return records.add_entry(pipe_id, entry)

        @router.delete("/{pipe_id}/maintenance/{entry_id}")
        def delete_maintenance(pipe_id: str, entry_id: int) -> PipeRecordView:
            """Delete one maintenance entry; returns the updated record."""
            with HttpErrors.unknown("pipe", pipe_id):
                view = records.delete_entry(pipe_id, entry_id)
            if view is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"No maintenance entry {entry_id} on pipe {pipe_id}")
            return view

        return router
