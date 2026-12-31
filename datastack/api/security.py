"""API key authentication (X-API-Key) and bounded request body size middleware (M10)."""

from __future__ import annotations

import hmac
import re
from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from datastack.api.config import ApiConfig, is_valid_api_key

_STRICT_UINT_RE = re.compile(rb"[0-9]+")


def verify_api_key_header(request: Request, config: ApiConfig) -> None:
    """Enforce constant-time X-API-Key authentication; fail closed when unconfigured."""
    from fastapi import HTTPException

    if not is_valid_api_key(config.api_key):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is not properly configured on the server.",
        )
    provided = request.headers.get("X-API-Key")
    if not provided or not hmac.compare_digest(provided.encode("utf-8"), config.api_key.encode("utf-8")):  # type: ignore[union-attr]
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key.",
        )


def verify_metrics_access(request: Request, config: ApiConfig) -> None:
    """Protect /metrics with X-API-Key or Bearer DATASTACK_METRICS_TOKEN (fail-closed)."""
    from fastapi import HTTPException

    api_ok = is_valid_api_key(config.api_key)
    tok_ok = is_valid_api_key(config.metrics_token)
    if not api_ok and not tok_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Monitoring endpoint authentication is not configured.",
        )

    provided_key = request.headers.get("X-API-Key")
    if api_ok and provided_key and hmac.compare_digest(provided_key.encode("utf-8"), config.api_key.encode("utf-8")):  # type: ignore[union-attr]
        return

    auth_hdr = request.headers.get("Authorization")
    if tok_ok and auth_hdr and auth_hdr.startswith("Bearer "):
        token = auth_hdr[7:].strip()
        if token and hmac.compare_digest(token.encode("utf-8"), config.metrics_token.encode("utf-8")):  # type: ignore[union-attr]
            return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid monitoring credentials.",
    )


def _extract_content_length(headers: list[tuple[bytes, bytes]]) -> int | None:
    """Return validated non-negative Content-Length, or raise ValueError if malformed/duplicate."""
    values = [value for key, value in headers if key.lower() == b"content-length"]
    if not values:
        return None
    if len(values) > 1:
        raise ValueError("Duplicate Content-Length headers are not permitted.")
    raw = values[0]
    if not _STRICT_UINT_RE.fullmatch(raw):
        raise ValueError("Invalid Content-Length header.")
    return int(raw.decode("ascii"))


class MaxBodySizeMiddleware:
    """ASGI middleware enforcing ``max_body_bytes`` before JSON parsing or duplicate emission."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def _guarded_send(message: Message) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                if response_started:
                    return
                response_started = True
            await send(message)

        try:
            content_length = _extract_content_length(list(scope.get("headers", [])))
        except ValueError:
            resp = JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"detail": "Invalid Content-Length header.", "error_code": "INVALID_CONTENT_LENGTH"},
            )
            await resp(scope, receive, _guarded_send)
            return

        if content_length is not None and content_length > self.max_body_bytes:
            resp = JSONResponse(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                content={"detail": "Request body exceeds maximum allowed size.", "error_code": "PAYLOAD_TOO_LARGE"},
            )
            await resp(scope, receive, _guarded_send)
            return

        # Pre-read streamed/chunked bodies up to max_body_bytes before invoking downstream app.
        # This prevents inner exception handlers from turning oversized reads into HTTP 500
        # and guarantees no response is emitted twice.
        chunks: list[bytes] = []
        total_bytes = 0
        disconnected = False
        while True:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                disconnected = True
                break
            if msg_type == "http.request":
                body = message.get("body", b"")
                if body:
                    total_bytes += len(body)
                    if total_bytes > self.max_body_bytes:
                        resp = JSONResponse(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            content={
                                "detail": "Request body exceeds maximum allowed size.",
                                "error_code": "PAYLOAD_TOO_LARGE",
                            },
                        )
                        await resp(scope, receive, _guarded_send)
                        return
                    chunks.append(body)
                if not message.get("more_body", False):
                    break

        if disconnected:
            return

        full_body = b"".join(chunks)
        body_delivered = False

        async def _replay_receive() -> Message:
            nonlocal body_delivered
            if not body_delivered:
                body_delivered = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return await receive()

        await self.app(scope, _replay_receive, _guarded_send)
