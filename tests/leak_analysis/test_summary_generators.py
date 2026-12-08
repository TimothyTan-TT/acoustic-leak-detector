from types import SimpleNamespace
from typing import Any

import anthropic

from leak_analysis.domain.analysis_result import AnalysisResult
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.severity import Severity
from leak_analysis.domain.summary_source import SummarySource
from leak_analysis.summary.claude_summary_generator import ClaudeSummaryGenerator
from leak_analysis.summary.template_summary_generator import TemplateSummaryGenerator


def _result() -> AnalysisResult:
    return AnalysisResult(
        event_id="e",
        pipe_id="riser-3",
        label=LeakKind.LARGE_LEAK,
        is_leak=True,
        is_false_alarm=False,
        confidence=0.92,
        class_probabilities=dict.fromkeys(LeakKind, 0.0) | {LeakKind.LARGE_LEAK: 0.92},
        intensity=0.8,
        severity=Severity.HIGH,
        primary_sensor_id="A",
        secondary_sensor_id="B",
        estimated_leak_position_m=7.5,
        sensor_faults=[],
    )


class _FakeMessages:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def _client(messages: _FakeMessages) -> Any:
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def test_template_mentions_position() -> None:
    summary = TemplateSummaryGenerator().summarize(_result())
    assert "7.5 m" in summary.text
    assert summary.source is SummarySource.TEMPLATE


def test_claude_text_used() -> None:
    response = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="Large leak on riser-3.")],
    )
    messages = _FakeMessages(response=response)
    generator = ClaudeSummaryGenerator(TemplateSummaryGenerator(), client=_client(messages))
    summary = generator.summarize(_result())
    assert summary.text == "Large leak on riser-3."
    assert summary.source is SummarySource.CLAUDE
    assert messages.calls[0]["model"] == "claude-opus-5-5"


def test_refusal_falls_back() -> None:
    response = SimpleNamespace(stop_reason="refusal", content=[])
    generator = ClaudeSummaryGenerator(TemplateSummaryGenerator(), client=_client(_FakeMessages(response=response)))
    assert generator.summarize(_result()).source is SummarySource.TEMPLATE


def test_connection_error_falls_back() -> None:
    error = anthropic.APIConnectionError(request=SimpleNamespace())  # type: ignore[arg-type]
    generator = ClaudeSummaryGenerator(TemplateSummaryGenerator(), client=_client(_FakeMessages(error=error)))
    assert generator.summarize(_result()).source is SummarySource.TEMPLATE


def test_unexpected_error_falls_back() -> None:
    error = TypeError("create() got an unexpected keyword argument 'fallbacks'")
    generator = ClaudeSummaryGenerator(TemplateSummaryGenerator(), client=_client(_FakeMessages(error=error)))
    assert generator.summarize(_result()).source is SummarySource.TEMPLATE
