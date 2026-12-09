"""HTTP action helpers for non-WebSocket Tinyrooms endpoints (signs, layouts, bootstrap, activities)."""

from __future__ import annotations

from typing import Any

import httpx

from .auth import AuthSession


class TinyroomsHttpActions:
    """Performs authenticated CSRF-protected HTTP actions against a Tinyrooms world instance."""

    def __init__(self, session: AuthSession, verify_tls: bool = True, timeout: float = 20.0) -> None:
        self.session = session
        self.verify_tls = verify_tls
        self.timeout = timeout

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            verify=self.verify_tls,
            timeout=self.timeout,
            cookies={
                "tr_session": self.session.session_token,
                "tr_csrf": self.session.csrf_token,
            },
            headers={
                "Origin": self.session.origin,
                "X-CSRF-Token": self.session.csrf_token,
                "Accept": "application/json",
            },
        )

    async def get_session(self) -> dict[str, Any]:
        """Fetch the current account payload from ``/api/session``."""

        async with self._client() as client:
            resp = await client.get(f"{self.session.world_url}/api/session")
            resp.raise_for_status()
            return resp.json()

    async def get_bootstrap(self) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.get(f"{self.session.world_url}/api/bootstrap")
            resp.raise_for_status()
            return resp.json()

    async def edit_sign(self, room_id: str, instance_id: str, text: str) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post(
                f"{self.session.world_url}/api/rooms/{room_id}/signs/{instance_id}",
                json={"text": text},
            )
            resp.raise_for_status()
            return resp.json()

    async def get_room_layout(self, room_id: str) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.get(f"{self.session.world_url}/api/rooms/{room_id}/layout")
            resp.raise_for_status()
            return resp.json()

    async def patch_room_layout(
        self, room_id: str, base_revision: int, patch: dict[str, Any]
    ) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post(
                f"{self.session.world_url}/api/rooms/{room_id}/layout",
                json={"base_revision": base_revision, "patch": patch},
            )
            resp.raise_for_status()
            return resp.json()

    async def activity_bridge(self, activity_id: str, event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post(
                f"{self.session.world_url}/api/activities/{activity_id}/bridge",
                json={"type": event_type, **(payload or {})},
            )
            resp.raise_for_status()
            return resp.json()
