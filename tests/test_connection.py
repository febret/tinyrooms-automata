from __future__ import annotations

import asyncio

from tinyrooms_automata.client.auth import AuthSession
from tinyrooms_automata.client.connection import TinyroomsConnection


class FakeWebSocket:
    """Minimal async-iterable stand-in for a websockets client connection."""

    def __init__(self, frames: list[str]) -> None:
        self._frames = frames

    async def __aiter__(self):
        for frame in self._frames:
            yield frame


def make_connection(reports: list, on_envelope=None) -> TinyroomsConnection:
    session = AuthSession(
        origin="https://example.test",
        world_url="https://example.test/world/w1",
        username="pip_bot",
        session_token="session",
        csrf_token="csrf",
    )
    return TinyroomsConnection(
        session,
        on_envelope=on_envelope,
        on_protocol_error=lambda kind, exc, payload: reports.append((kind, exc, payload)),
    )


def test_malformed_frames_are_reported_instead_of_dropped():
    reports: list = []
    connection = make_connection(reports)
    connection._ws = FakeWebSocket(["not json", "[1, 2]", '{"type": "rtc.signal"}'])

    asyncio.run(connection._recv_loop())

    assert [kind for kind, _, _ in reports] == ["decode", "envelope"]
    assert connection.protocol_errors == 2


def test_handler_failures_are_reported_with_the_envelope():
    reports: list = []

    async def failing_handler(envelope: dict) -> None:
        raise KeyError("prop")

    connection = make_connection(reports, on_envelope=failing_handler)
    connection._ws = FakeWebSocket(['{"type": "room.event", "event": {}}'])

    asyncio.run(connection._recv_loop())

    assert len(reports) == 1
    kind, exc, payload = reports[0]
    assert kind == "room.event"
    assert isinstance(exc, KeyError)
    assert payload["type"] == "room.event"
