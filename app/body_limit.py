"""Refuses a request that is far bigger than anything the app takes, before it fills the memory or the disk."""

from fastapi import HTTPException
from starlette.responses import PlainTextResponse

MOST_BYTES = 30 * 1024 * 1024


class BodyLimit:
    def __init__(self, app, most: int = MOST_BYTES):
        self.app, self.most = app, most

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        told = dict(scope["headers"]).get(b"content-length", b"0")
        if told.isdigit() and int(told) > self.most:
            return await PlainTextResponse("That is too big", 413)(scope, receive, send)
        got = 0

        async def counted():
            nonlocal got
            message = await receive()
            got += len(message.get("body", b""))
            # A sender can also leave out the length or tell a wrong one.
            if got > self.most:
                raise HTTPException(413, "That is too big")
            return message

        await self.app(scope, counted, send)
