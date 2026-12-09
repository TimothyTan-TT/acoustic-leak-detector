import random
import zlib
from datetime import date, timedelta
from typing import ClassVar

from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.records.maintenance_kind import MaintenanceKind
from leak_detector.records.new_maintenance_entry import NewMaintenanceEntry
from leak_detector.records.pipe_asset_details import PipeAssetDetails
from leak_detector.records.pipe_condition import PipeCondition


class DemoRecordSeeder:
    """Makes up a plausible starting record for a pipe that has none, so the demo has dates to show.

    Each pipe's values come from a hash of its id, so the same pipe always gets the same record.
    Sizes and pressure ratings are typical for the material, and risers are wider than the
    branches they feed. Everything here is a demo guess, and the dashboard labels it as such.
    """

    TECHNICIAN = "Demo data"
    _DIAMETER_MM: ClassVar[dict[tuple[PipeMaterial, bool], int]] = {
        (PipeMaterial.COPPER, True): 54,
        (PipeMaterial.COPPER, False): 22,
        (PipeMaterial.UPVC, True): 50,
        (PipeMaterial.UPVC, False): 25,
    }
    _RATING_BAR: ClassVar[dict[PipeMaterial, float]] = {PipeMaterial.COPPER: 20.0, PipeMaterial.UPVC: 15.0}
    _CONDITIONS = (PipeCondition.GOOD,) * 6 + (PipeCondition.FAIR,) * 3 + (PipeCondition.POOR,)
    _FINDINGS: ClassVar[dict[PipeCondition, str]] = {
        PipeCondition.GOOD: "no defects found",
        PipeCondition.FAIR: "minor wear at the joints, keep an eye on it",
        PipeCondition.POOR: "weeping joints and worn brackets, plan repairs",
    }
    _WORK = (
        (MaintenanceKind.FLUSHING, "Flushed and pressure-tested", 150, 250),
        (MaintenanceKind.REPAIR, "Replaced a weeping joint", 120, 350),
        (MaintenanceKind.REPAIR, "Re-fixed loose pipe brackets", 80, 200),
        (MaintenanceKind.REPLACEMENT, "Replaced a damaged 1 m section", 600, 1500),
    )

    def details(self, pipe: Pipe, *, riser: bool, today: date) -> PipeAssetDetails:
        """Install date, size, rating, condition and inspection interval for a pipe."""
        rng = self._rng(pipe.pipe_id)
        return PipeAssetDetails(
            installed_on=today - timedelta(days=rng.randint(6 * 365, 18 * 365)),
            diameter_mm=self._DIAMETER_MM[pipe.material, riser],
            pressure_rating_bar=self._RATING_BAR[pipe.material],
            condition=rng.choice(self._CONDITIONS),
            inspection_interval_months=12 if riser else 24,  # risers carry the whole building's water
        )

    def history(self, pipe: Pipe, details: PipeAssetDetails, *, today: date) -> list[NewMaintenanceEntry]:
        """A last inspection (sometimes overdue by now) and, for about half the pipes, one earlier repair."""
        rng = self._rng(f"{pipe.pipe_id}/history")
        installed = details.installed_on or today
        longest = int(details.inspection_interval_months * 30.4 * 1.3)  # up to 30% past due
        inspected = max(today - timedelta(days=rng.randint(20, longest)), installed)
        finding = self._FINDINGS.get(details.condition, "condition recorded")
        entries = [
            NewMaintenanceEntry(
                performed_on=inspected,
                kind=MaintenanceKind.INSPECTION,
                description=f"Routine inspection: {finding}",
                technician=self.TECHNICIAN,
            )
        ]
        if rng.random() < 0.5 and inspected > installed:
            kind, text, low, high = rng.choice(self._WORK)
            entries.append(
                NewMaintenanceEntry(
                    performed_on=installed + timedelta(days=rng.randint(0, (inspected - installed).days - 1)),
                    kind=kind,
                    description=text,
                    technician=self.TECHNICIAN,
                    cost_sgd=float(rng.randint(low, high)),
                )
            )
        return entries

    @staticmethod
    def _rng(key: str) -> random.Random:
        """A random generator seeded from the key, stable across runs (unlike Python's salted ``hash``)."""
        return random.Random(zlib.crc32(key.encode()))
