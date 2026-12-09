from datetime import UTC, date, datetime, timedelta


class LatestDate:
    """The latest calendar date it can be anywhere on Earth right now.

    The browser fills in today's date in the viewer's time zone, which can be a day ahead of the
    server's (for example Singapore before 08:00 against a server, such as the Docker image, on
    UTC). Checks for "not in the future" compare against this date, so a visit logged for the
    viewer's today is never refused.
    """

    FURTHEST_AHEAD = timedelta(hours=14)
    """UTC+14 (Line Islands) is the furthest ahead of UTC any time zone is."""

    @classmethod
    def today_anywhere(cls) -> date:
        """Today's date in the time zone furthest ahead of UTC."""
        return (datetime.now(UTC) + cls.FURTHEST_AHEAD).date()
