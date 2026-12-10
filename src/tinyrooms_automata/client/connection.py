"""Persistent WebSocket transport for a Tinyrooms bot."""

from __future__ import annotations

import asyncio
import json
import ssl
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit, urlunsplit

import websockets
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from .auth import AuthSession
from .protocol import CommandResult, encode_command, encode_snapshot_request


class SessionReplacedError(RuntimeError):
    """Raised when another client logs into the same Tinyrooms account and takes over."""


EnvelopeCallback = Callable[[dict[str, Any]], Awaitable[None]]
ResultCallback = Callable[[CommandResult], None]
ProtocolErrorCallback = Callable[[str, Exception, Any], None]


def build_ws_url(world_url: str) -> str:
    parsed = urlsplit(world_url.rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    path = f"{parsed.path.rstrip('/')}/ws"
    return urlunsplit((scheme, parsed.netloc, path, "", ""))


class TinyroomsConnection:
    """Manages a live Tinyrooms v1 WebSocket connection with command correlation."""

    def __init__(
        self,
        session: AuthSession,
        *,
        verify_tls: bool = True,
        on_envelope: EnvelopeCallback | None = None,
        on_result: ResultCallback | None = None,
        on_protocol_error: ProtocolErrorCallback | None = None,
    ) -> None:
        self.session = session
        self.verify_tls = verify_tls
        self.on_envelope = on_envelope
        self.on_result = on_result
        self.on_protocol_error = on_protocol_error
        self.protocol_errors = 0

        self._ws: ClientConnection | None = None
        self._recv_task: asyncio.Task[None] | None = None
        self._pending: dict[str, asyncio.Future[CommandResult]] = {}
        self._connected = asyncio.Event()
        self._closed_reason: Exception | None = None
        self._closing = False

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and self._connected.is_set() and not self._closing

    async def connect(self) -> None:
        self._closing = False
        self._closed_reason = None
        ws_url = build_ws_url(self.session.world_url)

        ssl_ctx: ssl.SSLContext | None = None
        if ws_url.startswith("wss://"):
            ssl_ctx = ssl.create_default_context()
            if not self.verify_tls:
                ssl_ctx.check_hostname = False
                ssl_ctx.verify_mode = ssl.CERT_NONE

        cookie_header = f"tr_session={self.session.session_token}"
        if self.session.csrf_token:
            cookie_header += f"; tr_csrf={self.session.csrf_token}"

        headers = {
            "Origin": self.session.origin,
            "Cookie": cookie_header,
        }

        self._ws = await websockets.connect(
            ws_url,
            ssl=ssl_ctx,
            additional_headers=headers,
            ping_interval=20,
            ping_timeout=20,
            max_size=2 * 1024 * 1024,
        )
        self._connected.set()
        self._recv_task = asyncio.create_task(self._recv_loop(), name=f"ws-recv-{self.session.username}")

    async def close(self) -> None:
        self._closing = True
        self._connected.clear()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._recv_task is not None:
            self._recv_task.cancel()
            try:
                await self._recv_task
            except (asyncio.CancelledError, Exception):
                pass
            self._recv_task = None
        self._fail_pending(RuntimeError("Connection closed."))

    async def wait_closed(self) -> Exception | None:
        if self._recv_task is not None:
            try:
                await self._recv_task
            except asyncio.CancelledError:
                pass
        return self._closed_reason

    async def send_command(self, command: str, timeout: float = 15.0) -> CommandResult:
        if not self.is_connected or self._ws is None:
            raise RuntimeError("WebSocket is not connected.")
        req_id, envelope = encode_command(command)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[CommandResult] = loop.create_future()
        self._pending[req_id] = fut
        try:
            await self._ws.send(json.dumps(envelope))
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(req_id, None)

    async def request_snapshot(
        self,
        layout_revision: int | None = None,
        environment_revision: int | None = None,
    ) -> bool:
        """Ask the server for a refreshed snapshot, gated on cached revisions."""

        if not self.is_connected or self._ws is None:
            return False
        envelope = encode_snapshot_request(layout_revision, environment_revision)
        await self._ws.send(json.dumps(envelope))
        return True

    async def send_rtc_presence(self, enabled: bool) -> bool:
        """Toggle audio-chat presence (bots normally keep this disabled)."""

        if not self.is_connected or self._ws is None:
            return False
        await self._ws.send(json.dumps({"v": 1, "type": "rtc.presence", "enabled": bool(enabled)}))
        return True

    async def _recv_loop(self) -> None:
        assert self._ws is not None
        try:
            async for raw in self._ws:
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="replace")
                try:
                    envelope = json.loads(raw)
                except json.JSONDecodeError as exc:
                    self._report_protocol_error("decode", exc, raw)
                    continue
                if not isinstance(envelope, dict):
                    self._report_protocol_error(
                        "envelope", TypeError(f"expected object, got {type(envelope).__name__}"), raw
                    )
                    continue

                etype = str(envelope.get("type") or "")
                if etype == "result":
                    result = CommandResult.from_envelope(envelope)
                    if self.on_result is not None:
                        try:
                            self.on_result(result)
                        except Exception as exc:
                            self._report_protocol_error("result", exc, envelope)
                    fut = self._pending.get(result.request_id)
                    if fut is not None and not fut.done():
                        fut.set_result(result)
                    continue
                if etype == "session.replaced":
                    msg = str(envelope.get("message") or "Session replaced by another client.")
                    self._closed_reason = SessionReplacedError(msg)
                    if self.on_envelope:
                        await self.on_envelope(envelope)
                    break

                if self.on_envelope:
                    try:
                        await self.on_envelope(envelope)
                    except Exception as exc:
                        self._report_protocol_error(etype or "envelope", exc, envelope)
        except ConnectionClosed as exc:
            if not self._closing:
                self._closed_reason = exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self._closing:
                self._closed_reason = exc
        finally:
            self._connected.clear()
            self._fail_pending(self._closed_reason or RuntimeError("WebSocket disconnected."))

    def _report_protocol_error(self, kind: str, exc: Exception, payload: Any) -> None:
        """Record a malformed frame or handler failure without dropping the socket."""

        self.protocol_errors += 1
        if self.on_protocol_error is not None:
            self.on_protocol_error(kind, exc, payload)

    def _fail_pending(self, exc: Exception) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(exc)
        self._pending.clear()
