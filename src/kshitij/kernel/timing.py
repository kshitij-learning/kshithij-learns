"""Server-Timing on every response (B30): the time from request to response start inside
the app, so a load test can report server time apart from the network (§4.2 budgets are
server p95). Each /v1 and /mcp request is also logged as an event, under its route's
template, for the latency alerts (B51)."""

import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kshitij.kernel.events import emit


class ServerTiming:
    """Pure ASGI, so it adds no task or buffering to the request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()

        async def timed(message: Message) -> None:
            if message["type"] == "http.response.start":
                elapsed = (time.perf_counter() - start) * 1000
                headers = [
                    *message.get("headers", []),
                    (b"server-timing", f"app;dur={elapsed:.1f}".encode()),
                ]
                message = {**message, "headers": headers}
                # The router leaves the matched route here; an unknown path has none, so a
                # scanner's made-up addresses never become labels.
                route = getattr(scope.get("route"), "path", None)
                if route is not None and route.startswith(("/v1/", "/mcp")):
                    emit("request", route=route, status=message["status"], ms=round(elapsed, 1))
            await send(message)

        await self.app(scope, receive, timed)
