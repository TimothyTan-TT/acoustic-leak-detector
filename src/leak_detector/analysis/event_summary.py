from pydantic import BaseModel, ConfigDict


class EventSummary(BaseModel):
    """Plain-language summary / work order for an event, and who wrote it."""

    model_config = ConfigDict(frozen=True)

    event_id: str
    summary: str
    source: str
