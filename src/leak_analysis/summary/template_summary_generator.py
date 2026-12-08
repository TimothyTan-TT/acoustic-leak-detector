"""Offline summary built from a fixed template."""

from leak_analysis.domain.analysis_result import AnalysisResult
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.summary import Summary
from leak_analysis.domain.summary_source import SummarySource
from leak_analysis.summary.summary_generator import SummaryGenerator


class TemplateSummaryGenerator(SummaryGenerator):
    """Deterministic summary used when Claude is unavailable."""

    def summarize(self, result: AnalysisResult) -> Summary:
        """Return a short summary assembled from the result's fields."""
        parts: list[str] = []
        if result.label is None:
            parts.append(f"No verdict for pipe {result.pipe_id}: every sensor in this event is faulty.")
        elif result.is_leak:
            size = "Small" if result.label is LeakKind.SMALL_LEAK else "Large"
            where = (
                f" about {result.estimated_leak_position_m:.1f} m along the pipe"
                if result.estimated_leak_position_m is not None
                else ""
            )
            parts.append(
                f"{size} leak likely on pipe {result.pipe_id}{where}, nearest sensor "
                f"{result.primary_sensor_id}. Severity {result.severity.value}, intensity "
                f"{result.intensity:.2f}, confidence {result.confidence:.0%}."
            )
            parts.append("Send a technician to inspect the pipe between the two flagged sensors.")
        elif result.label is LeakKind.BACKGROUND_NOISE:
            parts.append(
                f"False alarm on pipe {result.pipe_id}: the sound matches background noise, "
                f"not a leak (confidence {result.confidence:.0%}). No action needed."
            )
        else:
            parts.append(f"No leak on pipe {result.pipe_id} (confidence {result.confidence:.0%}).")
        for fault in result.sensor_faults:
            parts.append(
                f"Sensor {fault.sensor_id} reports a {fault.fault_kind.value.replace('_', ' ')} "
                f"fault ({fault.detail}); check its mounting and wiring."
            )
        return Summary(text=" ".join(parts), source=SummarySource.TEMPLATE)
