import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RequestSizeLimit:
    """ASGI middleware that refuses request bodies over a size limit with 413, before any route parses them.

    Every JSON body the dashboard sends is small (the largest building allowed is about 300 kB), so a body of
    several megabytes is a mistake or abuse, and parsing it would tie up the server and its memory. The body is
    read up to the limit and then handed on unchanged; a ``Content-Length`` over the limit is refused without
    reading anything. Paths under ``exempt_prefixes`` (recording uploads, which check their own larger limit
    while streaming) pass straight through.
    """

    def __init__(self, app: ASGIApp, max_bytes: int, exempt_prefixes: tuple[str, ...] = ()) -> None:
        self._app = app
        self._max_bytes = max_bytes
        self._exempt = exempt_prefixes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass the request on with its body, or answer 413 when the body is too large."""
        if scope["type"] != "http" or str(scope["path"]).startswith(self._exempt):
            await self._app(scope, receive, send)
            return
        if self._declared_length(scope) > self._max_bytes:
            await self._refuse(send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self._max_bytes:
                await self._refuse(send)
                return
            if not message.get("more_body", False):
                break
        await self._app(scope, self._replay(bytes(body), receive), send)

    @staticmethod
    def _declared_length(scope: Scope) -> int:
        """The request's ``Content-Length``, or 0 when it has none (or an unreadable one)."""
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                return int(value) if value.isdigit() else 0
        return 0

    @staticmethod
    def _replay(body: bytes, receive: Receive) -> Receive:
        """A ``receive`` that gives the app the whole body once, then waits on the client as usual."""
        sent = False

        async def replay() -> Message:
            """The buffered body first; after that, whatever the client sends next (such as a disconnect)."""
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        return replay

    async def _refuse(self, send: Send) -> None:
        """Answer 413 with the dashboard's usual ``{"detail": ...}`` body."""
        megabytes = self._max_bytes / (1024 * 1024)
        content = json.dumps({"detail": f"Request body is larger than {megabytes:g} MB"}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(content)).encode())],
            }
        )
        await send({"type": "http.response.body", "body": content})
