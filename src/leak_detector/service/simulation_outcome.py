from datetime import datetime

from pydantic import BaseModel, ConfigDict

from leak_detector.analysis.acoustic_analysis import AcousticAnalysis
from leak_detector.service.pump_failure import PumpFailure
from leak_detector.simulation.scenario_plan import ScenarioPlan


class SimulationOutcome(BaseModel):
    """One simulated event: the ground truth, which sensors heard it, and the analysis."""

    model_config = ConfigDict(frozen=True)

    event_id: str
    created_at: datetime
    scenario: ScenarioPlan
    listening_sensor_ids: list[str]
    analysis: AcousticAnalysis | None
    location_error_m: float | None
    note: str | None = None
    work_order: str | None = None
    caused_leak_ids: list[str] = []
    """Leaks this event started, e.g. pipes an earthquake cracked."""
    pump_failure: PumpFailure | None = None
    """For a pump failure: which pump broke and which one took over."""
