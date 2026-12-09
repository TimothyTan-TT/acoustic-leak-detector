from enum import StrEnum


class EntrySource(StrEnum):
    """Who wrote a maintenance entry: an operator, the dashboard itself, or the demo seed data."""

    OPERATOR = "operator"
    SYSTEM = "system"
    """Logged automatically, e.g. when a leak is repaired on the map."""
    DEMO = "demo"
    """Made-up starting history so the demo has something to show; operators can delete it."""
