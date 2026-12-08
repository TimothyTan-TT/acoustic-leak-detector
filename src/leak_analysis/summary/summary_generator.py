"""Interface for anything that writes an analysis summary."""

from abc import ABC, abstractmethod

from leak_analysis.domain.analysis_result import AnalysisResult
from leak_analysis.domain.summary import Summary


class SummaryGenerator(ABC):
    """Writes a plain-language summary of an analysis result."""

    @abstractmethod
    def summarize(self, result: AnalysisResult) -> Summary:
        """Return a summary for ``result``."""
