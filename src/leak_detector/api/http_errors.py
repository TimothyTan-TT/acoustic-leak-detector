from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, status


class HttpErrors:
    """Translates the service layer's exceptions into HTTP errors, so routes don't repeat try/except blocks.

    The service raises ``KeyError`` for an unknown id and ``ValueError`` for a request it
    cannot carry out; routes wrap their service call in one of these context managers.
    """

    @staticmethod
    @contextmanager
    def unknown(kind: str, item_id: str) -> Iterator[None]:
        """Turn a ``KeyError`` into 404 "Unknown <kind> <id>"."""
        try:
            yield
        except KeyError as error:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown {kind} {item_id}") from error

    @staticmethod
    @contextmanager
    def unknown_or_invalid(kind: str, item_id: str) -> Iterator[None]:
        """Turn a ``KeyError`` into 404 "Unknown <kind> <id>" and a ``ValueError`` into 422 with its message."""
        try:
            yield
        except KeyError as error:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown {kind} {item_id}") from error
        except ValueError as error:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
