"""Request bodies have a size limit (baseline §8 Input; B52): 1 MB, or a paper's own limit on
the two routes that take a PDF. Checked on the bytes that arrive, not only on what the
request says about itself, and before anything reads them into memory."""

import contextlib
import json
import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY = 1024 * 1024
UPLOADS = re.compile(r"^/v1/papers(/[^/]+/answer-key)?/?$")  # these two enforce 25 MB themselves


class TooLarge(Exception):
    pass


class BodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or UPLOADS.match(scope["path"]):
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if declared.isdigit() and int(declared) > MAX_BODY:
            await _refuse(send)
            return
        seen, refused = 0, False

        async def counted() -> Message:
            nonlocal seen, refused
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > MAX_BODY and not refused:
                refused = True
                await _refuse(send)
            if refused:  # whatever is reading the body stops here
                raise TooLarge
            return message

        async def unless_refused(message: Message) -> None:
            if not refused:  # the framework answers a failed read with a 400 of its own
                await send(message)

        with contextlib.suppress(TooLarge):
            await self.app(scope, counted, unless_refused)


async def _refuse(send: Send) -> None:
    body = json.dumps(
        {
            "type": "about:blank",
            "title": "Content Too Large",
            "status": 413,
            "code": "too_large",
            "detail": f"A request body may be at most {MAX_BODY // 1024} KB.",
        }
    ).encode()
    headers = [(b"content-type", b"application/problem+json"), (b"connection", b"close")]
    await send({"type": "http.response.start", "status": 413, "headers": headers})
    await send({"type": "http.response.body", "body": body})
