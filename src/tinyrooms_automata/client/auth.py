"""Authentication, Mission Control entry resolution, and sticker onboarding for Tinyrooms."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from tinyrooms_automata.config import InstanceConfig

# Mission Control error codes that mean "the destination is temporarily gone,
# not that your credentials are bad". These must be retried with backoff
# instead of permanently stopping the bot.
RETRYABLE_RESOLVE_CODES = frozenset(
    {
        "entry_instance_not_running",
        "entry_instance_not_registered",
        "entry_instance_unreachable",
        "entry_instance_identity",
        "entry_instance_missing",
        "entry_instance_no_world",
        "entry_instance_ambiguous",
        "entry_instance_client_url",
        "entry_instance_db_mismatch",
    }
)


class AuthError(RuntimeError):
    """Raised when Tinyrooms authentication or onboarding fails.

    ``retryable`` is True for transient Mission Control destination failures
    (instance restarting, unregistered, unreachable) where a later attempt may
    succeed. Fatal credential/validation errors leave it False.
    """

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        code: str | None = None,
        *,
        retryable: bool = False,
        repair: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.retryable = retryable
        self.repair = repair or {}


@dataclass(slots=True)
class AuthSession:
    origin: str
    world_url: str
    username: str
    session_token: str
    csrf_token: str
    instance_id: str | None = None
    world_id: str | None = None
    initial_sticker_complete: bool = False
    user: dict[str, Any] | None = None


def extract_origin(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


class TinyroomsAuthClient:
    """Handles account creation, login, Mission Control resolution, and sticker onboarding."""

    def __init__(self, instance: InstanceConfig, timeout: float = 25.0) -> None:
        self.instance = instance
        self.origin = extract_origin(instance.url)
        self.timeout = timeout

    def _make_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            verify=self.instance.verify_tls,
            timeout=self.timeout,
            follow_redirects=True,
            headers={
                "Origin": self.origin,
                "Accept": "application/json",
            },
        )

    def _error_detail(self, response: httpx.Response) -> tuple[str, str | None]:
        try:
            data = response.json()
            if isinstance(data, dict):
                msg = data.get("message") or data.get("detail") or response.text
                code = data.get("code")
                return str(msg), str(code) if code is not None else None
        except ValueError:
            pass
        return response.text[:300] or f"HTTP {response.status_code}", None

    async def register_and_onboard(
        self,
        *,
        username: str,
        password: str,
        passphrase: str | None = None,
        sticker: str | None = None,
        sticker_file: Path | None = None,
    ) -> AuthSession:
        """Create a new Tinyrooms account, resolve its world URL, and confirm its initial sticker."""
        effective_passphrase = passphrase or self.instance.new_account_passphrase
        effective_sticker = sticker or self.instance.default_sticker

        async with self._make_client() as client:
            if self.instance.mode == "mission-control":
                create_url = f"{self.instance.url}/api/entry/create"
            else:
                create_url = f"{self.instance.url}/api/auth/create"

            resp = await client.post(
                create_url,
                json={
                    "username": username,
                    "password": password,
                    "passphrase": effective_passphrase,
                },
            )
            if resp.status_code >= 400:
                msg, code = self._error_detail(resp)
                raise AuthError(f"Account creation failed ({resp.status_code}): {msg}", resp.status_code, code)

            data = resp.json()
            session = self._extract_session_cookies(client, username, data)
            session = await self._resolve_world_and_session(client, session)
            session = await self._ensure_sticker(
                client, session, sticker=effective_sticker, sticker_file=sticker_file
            )
            return session

    async def login_and_prepare(
        self,
        *,
        username: str,
        password: str,
        sticker: str | None = None,
        sticker_file: Path | None = None,
        create_if_missing: bool = False,
        passphrase: str | None = None,
    ) -> AuthSession:
        """Log into an existing account, resolve its world URL, and ensure sticker onboarding is done."""
        effective_sticker = sticker or self.instance.default_sticker

        async with self._make_client() as client:
            if self.instance.mode == "mission-control":
                login_url = f"{self.instance.url}/api/entry/login"
            else:
                login_url = f"{self.instance.url}/api/auth/login"

            resp = await client.post(
                login_url,
                json={"username": username, "password": password},
            )
            if resp.status_code == 401 and create_if_missing:
                return await self.register_and_onboard(
                    username=username,
                    password=password,
                    passphrase=passphrase,
                    sticker=effective_sticker,
                    sticker_file=sticker_file,
                )
            if resp.status_code >= 400:
                msg, code = self._error_detail(resp)
                raise AuthError(f"Login failed ({resp.status_code}): {msg}", resp.status_code, code)

            data = resp.json()
            session = self._extract_session_cookies(client, username, data)
            session = await self._resolve_world_and_session(client, session)
            session = await self._ensure_sticker(
                client, session, sticker=effective_sticker, sticker_file=sticker_file
            )
            return session

    def _extract_session_cookies(
        self, client: httpx.AsyncClient, username: str, payload: dict[str, Any]
    ) -> AuthSession:
        session_token = client.cookies.get("tr_session") or ""
        csrf_token = client.cookies.get("tr_csrf") or str(payload.get("csrf_token") or "")
        if not session_token:
            raise AuthError("Server did not return a tr_session cookie.")
        return AuthSession(
            origin=self.origin,
            world_url=self.instance.url,
            username=username,
            session_token=session_token,
            csrf_token=csrf_token,
        )

    async def _resolve_world_and_session(
        self, client: httpx.AsyncClient, session: AuthSession
    ) -> AuthSession:
        if self.instance.mode == "mission-control":
            session = await self._resolve_with_repair(client, session)

        # Fetch world session/bootstrap to check sticker onboarding & current user state
        sess_resp = await client.get(f"{session.world_url}/api/session")
        if sess_resp.status_code == 200:
            sess_data = sess_resp.json()
            if sess_data.get("csrf_token"):
                session.csrf_token = str(sess_data["csrf_token"])
            user = sess_data.get("user")
            if isinstance(user, dict):
                session.user = user
                session.initial_sticker_complete = bool(user.get("initial_sticker_complete", False))
        return session

    async def _resolve_with_repair(
        self, client: httpx.AsyncClient, session: AuthSession, attempts: int = 3
    ) -> AuthSession:
        """Resolve the world URL, auto-repairing a rotated instance when offered.

        Mission Control returns a 409/503 recovery payload with ``candidates``
        (other running instances of the same world) or ``current_world`` after
        an instance restart or retirement. We pick a destination and call
        ``/api/entry/repair`` so bots follow the new instance seamlessly.
        """
        last_error: AuthError | None = None
        repair_payload: dict[str, Any] | None = None

        for attempt in range(attempts):
            resp = await client.get(f"{self.instance.url}/api/entry/resolve")
            if resp.status_code < 400:
                resolved = resp.json()
                client_url = str(resolved.get("client_url") or "").rstrip("/")
                if not client_url:
                    raise AuthError("Mission Control resolve returned no client_url.")
                session.world_url = client_url
                session.instance_id = resolved.get("instance_id")
                session.world_id = resolved.get("world_id")
                return session

            msg, code = self._error_detail(resp)
            data = self._json_or_empty(resp)
            retryable = (
                resp.status_code in (409, 503)
                and (code in RETRYABLE_RESOLVE_CODES or bool(data.get("can_repair")))
            )
            repair_payload = self._repair_payload(data)
            last_error = AuthError(
                f"Mission Control resolve failed ({resp.status_code}): {msg}",
                resp.status_code,
                code,
                retryable=retryable,
                repair=data,
            )
            if not retryable:
                raise last_error

            if repair_payload is not None and attempt < attempts - 1:
                repaired = await self._attempt_repair(client, session, repair_payload)
                if repaired:
                    # Re-resolve immediately after a successful repair.
                    continue
            if attempt < attempts - 1:
                await asyncio.sleep(1.5 * (attempt + 1))

        assert last_error is not None
        raise last_error

    @staticmethod
    def _json_or_empty(resp: httpx.Response) -> dict[str, Any]:
        try:
            data = resp.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _repair_payload(data: dict[str, Any]) -> dict[str, Any] | None:
        """Choose a repair destination from a Mission Control recovery payload."""
        candidates = data.get("candidates")
        if isinstance(candidates, list) and candidates:
            usable = [c for c in candidates if isinstance(c, dict) and c.get("instance_id")]
            if usable:
                preferred = next(
                    (c for c in usable if c.get("replacement")), usable[0]
                )
                payload: dict[str, Any] = {"instance_id": preferred["instance_id"]}
                if preferred.get("world_id"):
                    payload["world_id"] = preferred["world_id"]
                return payload

        current = data.get("current_world")
        if isinstance(current, dict) and current.get("instance_id"):
            # Only destination left serves a different world: switch explicitly.
            payload = {"instance_id": current["instance_id"], "switch_world": True}
            if current.get("world_id"):
                payload["world_id"] = current["world_id"]
            return payload
        return None

    async def _attempt_repair(
        self, client: httpx.AsyncClient, session: AuthSession, payload: dict[str, Any]
    ) -> bool:
        """Call /api/entry/repair with Origin + double-submit CSRF; return success."""
        try:
            resp = await client.post(
                f"{self.instance.url}/api/entry/repair",
                json=payload,
                headers={
                    "Origin": self.origin,
                    "X-CSRF-Token": session.csrf_token,
                },
            )
        except httpx.HTTPError:
            return False

        if resp.status_code >= 400:
            return False
        data = self._json_or_empty(resp)
        client_url = str(data.get("client_url") or "").rstrip("/")
        if client_url:
            session.world_url = client_url
        if data.get("instance_id"):
            session.instance_id = str(data["instance_id"])
        if data.get("world_id"):
            session.world_id = str(data["world_id"])
        # Repair re-issues a session in some deployments; adopt fresh cookies.
        cookie = client.cookies.get("tr_session")
        if cookie:
            session.session_token = cookie
        csrf = client.cookies.get("tr_csrf")
        if csrf:
            session.csrf_token = csrf
        return bool(client_url)

    async def _ensure_sticker(
        self,
        client: httpx.AsyncClient,
        session: AuthSession,
        *,
        sticker: str,
        sticker_file: Path | None = None,
    ) -> AuthSession:
        if session.initial_sticker_complete:
            return session

        payload: dict[str, Any]
        if sticker_file and sticker_file.is_file():
            raw = sticker_file.read_bytes()
            encoded = base64.b64encode(raw).decode("ascii")
            payload = {"image": f"data:image/png;base64,{encoded}", "design": {"custom": True}}
        else:
            chosen = sticker
            # Validate/pick from available preset stickers if possible
            list_resp = await client.get(f"{session.world_url}/api/stickers")
            if list_resp.status_code == 200:
                stickers_data = list_resp.json()
                presets = stickers_data.get("stickers") or stickers_data.get("presets") or []
                names = [
                    item.get("name") if isinstance(item, dict) else str(item)
                    for item in presets
                ]
                if names and chosen not in names:
                    chosen = names[0]
            payload = {"sticker": chosen}

        resp = await client.post(
            f"{session.world_url}/api/stickers/confirm",
            json=payload,
            headers={
                "Origin": session.origin,
                "X-CSRF-Token": session.csrf_token,
            },
        )
        if resp.status_code >= 400:
            msg, code = self._error_detail(resp)
            raise AuthError(f"Sticker confirmation failed ({resp.status_code}): {msg}", resp.status_code, code)

        data = resp.json()
        if isinstance(data.get("user"), dict):
            session.user = data["user"]
        session.initial_sticker_complete = True
        return session
