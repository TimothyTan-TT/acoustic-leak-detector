from typing import Protocol

from leak_detector.analysis.acoustic_analysis import AcousticAnalysis
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.leak_sound import LeakSound
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.simulation.scenario_plan import ScenarioPlan


class AnalysisGateway(Protocol):
    """Port to the acoustic engine: synthesise sensor signals, classify, localise, summarise."""

    def analyse(self, event_id: str, plan: ScenarioPlan, run: PipeRun) -> AcousticAnalysis:
        """Simulate what the run's two sensors hear for ``plan`` and analyse it (no summary)."""
        ...

    def listen(self, plan: ScenarioPlan, run: PipeRun, duration_s: float) -> LeakSound:
        """Simulate what the run's two sensors hear for ``plan``, at full sample rate, for ``duration_s`` seconds."""
        ...

    def summarise(self, event_id: str) -> EventSummary:
        """Write the plain-language summary for an event analysed earlier."""
        ...

    def describe_model(self) -> ModelDescription:
        """Describe the classifier in use."""
        ...
