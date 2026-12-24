"""A one-time access token for a UI served beyond localhost.

`prd_alpha_operator_ui_and_installer.md` §4.7.1: this page keys a transmitter. Bound to
``127.0.0.1`` (the default) only this machine can reach it. Served to the LAN (``--host
0.0.0.0``, the uConsole / headless-Pi use) anyone on the network could press Start — so a
random token is generated at launch, printed in the terminal as part of the URL, and every
HTTP and websocket request must carry it, either as ``?token=`` (which sets a cookie) or as
that cookie.

A pure ASGI middleware rather than a FastAPI dependency so it covers *every* route NiceGUI
mounts — pages, static assets, the socket.io transport — with no per-route opt-in to forget.
"""
from __future__ import annotations

import hmac
import secrets
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

COOKIE = "fractor_token"


def new_token() -> str:
    return secrets.token_urlsafe(18)


def is_loopback(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


class TokenGate:
    """ASGI middleware: 403 unless the request carries the token."""

    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    def _cookie_token(self, scope) -> str | None:
        for name, value in scope.get("headers") or []:
            if name == b"cookie":
                c = SimpleCookie()
                try:
                    c.load(value.decode("latin-1"))
                except Exception:  # noqa: BLE001 - a malformed cookie is just "no token"
                    return None
                if COOKIE in c:
                    return c[COOKIE].value
        return None

    def _query_token(self, scope) -> str | None:
        qs = parse_qs((scope.get("query_string") or b"").decode("latin-1"))
        vals = qs.get("token")
        return vals[0] if vals else None

    def _ok(self, candidate: str | None) -> bool:
        return bool(candidate) and hmac.compare_digest(candidate, self.token)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        q = self._query_token(scope)
        if self._ok(self._cookie_token(scope)):
            return await self.app(scope, receive, send)
        if self._ok(q):
            if scope["type"] == "websocket":
                return await self.app(scope, receive, send)

            async def send_with_cookie(message):
                if message["type"] == "http.response.start":
                    headers = list(message.get("headers") or [])
                    headers.append((b"set-cookie",
                                    f"{COOKIE}={self.token}; Path=/; HttpOnly; "
                                    f"SameSite=Strict".encode("latin-1")))
                    message = {**message, "headers": headers}
                await send(message)

            return await self.app(scope, receive, send_with_cookie)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        body = (b"Fractor: this console can key a transmitter, so it needs the access token. "
                b"Open the URL printed in the terminal where `fractor ui` was started.\n")
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
