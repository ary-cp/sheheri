"""Protections that apply to every request, not to one route.

- SecurityHeaders: headers a browser needs to treat API answers and uploaded
  files as data only (never sniffed into a page, never framed).
- BodySizeLimit: a request body larger than any route accepts is refused
  before it is read into memory. Without it a 30 MB JSON body was read and
  parsed in full before validation turned it down, so a handful of requests
  could fill the server's memory.
- database_unavailable: an answer of 503 with Retry-After, instead of a bare
  500, when PostgreSQL cannot be reached or cancels a statement. The bare 500
  had no CORS headers (the browser reported a network error) and uvicorn closed
  the connection after it, failing the next request on that connection too.
- RedactQueryStrings: the access log keeps paths, not query strings. The feed's
  query string carries where the person is (user_lat, user_lng).
"""
from __future__ import annotations

import logging

from fastapi.responses import JSONResponse

MAX_BODY_BYTES = 1 * 1024 * 1024            # JSON routes: the largest valid body is a few KB
MAX_UPLOAD_BODY_BYTES = 9 * 1024 * 1024     # /api/media/upload: 8 MB image plus the multipart envelope


class SecurityHeaders:
    def __init__(self, app, *, hsts: bool, docs_paths: tuple[str, ...] = ()):
        self.app = app
        self.hsts = hsts
        self.docs_paths = docs_paths

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        docs = any(path.startswith(p) for p in self.docs_paths)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])]
                present = {k.lower() for k, _ in headers}

                def add(name: bytes, value: bytes):
                    if name not in present:
                        headers.append((name, value))

                add(b"x-content-type-options", b"nosniff")
                add(b"referrer-policy", b"no-referrer")
                if not docs:
                    add(b"x-frame-options", b"DENY")
                    add(b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")
                if path.startswith("/api/"):
                    add(b"cache-control", b"no-store")     # personal answers: never kept by a shared cache
                if self.hsts:
                    add(b"strict-transport-security", b"max-age=31536000; includeSubDomains")
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class BodySizeLimit:
    def __init__(self, app, *, limit: int = MAX_BODY_BYTES, upload_limit: int = MAX_UPLOAD_BODY_BYTES):
        self.app = app
        self.limit = limit
        self.upload_limit = upload_limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.upload_limit if scope.get("path", "").startswith("/api/media/") else self.limit
        declared = dict(scope.get("headers", [])).get(b"content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    return await self._too_large(scope, receive, send, limit)
            except ValueError:
                pass
        # Bodies sent without a length (chunked) are read here, up to the limit,
        # and handed on unchanged.
        chunks, size, more = [], 0, True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                return await self._too_large(scope, receive, send, limit)
            chunks.append(chunk)
            more = message.get("more_body", False)
        body = b"".join(chunks)
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    async def _too_large(self, scope, receive, send, limit):
        # Read and drop what the client is still sending (up to a few times the
        # limit), so that it gets to read the answer: a browser whose upload is
        # cut off reports a network error instead of "too large".
        drained, more = 0, True
        while more and drained < 4 * limit:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            drained += len(message.get("body", b""))
            more = message.get("more_body", False)
        mb = limit // (1024 * 1024)
        response = JSONResponse({"detail": f"The request is too large (more than {mb} MB)."}, status_code=413,
                                headers={"Connection": "close"})
        await response(scope, receive, send)


async def database_unavailable(_request, _error):
    return JSONResponse(
        {"detail": "The service is briefly unavailable. Please try again in a moment."},
        status_code=503,
        headers={"Retry-After": "5"},
    )


class RedactQueryStrings(logging.Filter):
    """uvicorn.access records are (client, method, path?query, http version, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str) and "?" in args[2]:
            record.args = (*args[:2], args[2].split("?", 1)[0] + "?…", *args[3:])
        return True


def install_log_redaction() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactQueryStrings) for f in access.filters):
        access.addFilter(RedactQueryStrings())
