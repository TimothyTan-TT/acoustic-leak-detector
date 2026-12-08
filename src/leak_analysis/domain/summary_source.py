"""Where an analysis summary came from."""

from enum import StrEnum


class SummarySource(StrEnum):
    """Origin of the plain-language summary text."""

    CLAUDE = "claude"
    TEMPLATE = "template"
