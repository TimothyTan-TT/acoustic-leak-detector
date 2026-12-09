from collections.abc import Sequence
from typing import Any

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ValidationErrorHandler:
    """Answers request validation failures with a short 422 that never echoes the request back.

    FastAPI's default 422 repeats each bad value (``input``), so a large or hostile body came back several
    times larger than it went in. This keeps the same ``{"detail": [{"type", "loc", "msg", "ctx"}]}`` shape the
    dashboard reads, drops ``input``, shortens long messages and field names, and lists at most ``MAX_ERRORS``.
    """

    MAX_ERRORS = 20
    MAX_TEXT = 300
    """Longest message, location part or context value kept, in characters."""

    async def __call__(self, request: Request, error: Exception) -> JSONResponse:
        """The 422 response for a ``RequestValidationError``."""
        errors: Sequence[Any] = error.errors() if isinstance(error, RequestValidationError) else []
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": [self._brief(e) for e in errors[: self.MAX_ERRORS]]},
        )

    def _brief(self, error: dict[str, Any]) -> dict[str, Any]:
        """One error without its input, with every piece of text cut to ``MAX_TEXT``."""
        brief: dict[str, Any] = {
            "type": str(error.get("type", "")),
            "loc": [part if isinstance(part, int) else self._cut(str(part)) for part in error.get("loc", ())],
            "msg": self._cut(str(error.get("msg", ""))),
        }
        ctx = error.get("ctx")
        if isinstance(ctx, dict):
            brief["ctx"] = {self._cut(str(k)): self._cut(str(v)) for k, v in list(ctx.items())[:10]}
        return brief

    def _cut(self, text: str) -> str:
        """``text``, or its start with an ellipsis when it is longer than ``MAX_TEXT``."""
        return text if len(text) <= self.MAX_TEXT else text[: self.MAX_TEXT - 1] + "…"
