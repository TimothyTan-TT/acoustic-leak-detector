"""Plain-language summary of an analysis."""

from pydantic import BaseModel, ConfigDict

from leak_analysis.domain.summary_source import SummarySource


class Summary(BaseModel):
    """Summary text and where it came from."""

    model_config = ConfigDict(frozen=True)

    text: str
    source: SummarySource
