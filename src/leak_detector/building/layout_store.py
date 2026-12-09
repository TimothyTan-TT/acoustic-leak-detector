import logging
from pathlib import Path

from pydantic import ValidationError

from leak_detector.domain.building_layout import BuildingLayout

logger = logging.getLogger(__name__)


class LayoutStore:
    """Keeps the edited building layout in a JSON file so it survives restarts."""

    def __init__(self, path: Path | None) -> None:
        self._path = path

    def load(self) -> BuildingLayout | None:
        """The saved layout, or None if there is none or it can't be read."""
        if self._path is None or not self._path.exists():
            return None
        try:
            return BuildingLayout.model_validate_json(self._path.read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            logger.exception("Ignoring unreadable building layout at %s", self._path)
            return None

    def save(self, layout: BuildingLayout) -> None:
        """Write the layout atomically (temporary file, then rename); does nothing without a path."""
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(layout.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(self._path)

    def clear(self) -> None:
        """Delete the saved layout, if any."""
        if self._path is not None:
            self._path.unlink(missing_ok=True)
