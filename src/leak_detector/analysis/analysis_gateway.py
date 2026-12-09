from collections.abc import Sequence
from typing import Protocol

from leak_detector.analysis.acoustic_analysis import AcousticAnalysis
from leak_detector.analysis.event_summary import EventSummary
from leak_detector.analysis.model_description import ModelDescription
from leak_detector.analysis.pipe_sound import PipeSound
from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.domain.pipe_run import PipeRun
from leak_detector.simulation.scenario_plan import ScenarioPlan


class AnalysisGateway(Protocol):
    """Port to the acoustic engine: synthesise sensor signals, classify, localise, summarise."""

    def analyse(self, event_id: str, plan: ScenarioPlan, run: PipeRun) -> AcousticAnalysis:
        """Simulate what the run's two sensors hear for ``plan`` and analyse it (no summary)."""
        ...

    def listen(self, plan: ScenarioPlan, run: PipeRun, duration_s: float) -> PipeSound:
        """Simulate what the run's two sensors hear for ``plan``, at full sample rate, for ``duration_s`` seconds."""
        ...

    def record(self, run: PipeRun, material: PipeMaterial, plans: Sequence[ScenarioPlan], seed: int) -> PipeSound:
        """One second of what the run's two sensors hear from every plan at once (just their quiet noise floor when
        there are none). The same arguments always give the same sound, so a recording can be replayed.
        """
        ...

    def summarise(self, event_id: str) -> EventSummary:
        """Write the plain-language summary for an event analysed earlier."""
        ...

    def describe_model(self) -> ModelDescription:
        """Describe the classifier in use."""
        ...
