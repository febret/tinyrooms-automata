"""BotRunner: manages one Tinyrooms bot's connection, state, code hooks, and LLM loop."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
import time
from typing import Any, Callable

from tinyrooms_automata.client.auth import AuthError, AuthSession, TinyroomsAuthClient
from tinyrooms_automata.client.connection import SessionReplacedError, TinyroomsConnection
from tinyrooms_automata.client.http_actions import TinyroomsHttpActions
from tinyrooms_automata.client.protocol import CommandResult
from tinyrooms_automata.client.state import WorldState
from tinyrooms_automata.config import (
    AppConfig,
    BotConfig,
    load_bot_config,
    resolve_instance_for_bot,
    save_bot_config,
)
from tinyrooms_automata.llm.governor import LLMGovernor
from tinyrooms_automata.llm.prompts import build_system_prompt, build_turn_user_message
from tinyrooms_automata.llm.provider import LLMClient, LLMError
from .attention import AttentionFilter, PacingConfig
from .hooks import BehaviorHooks, BotContext
from .memory import MemoryStore
from .tools import ToolRegistry, register_builtin_tools


class BotStatus(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    ONLINE = "online"
    RECONNECTING = "reconnecting"
    DISPLACED = "displaced"
    ERROR = "error"
    STOPPING = "stopping"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BotRunner:
    """Lifecycle and cognitive loop for a single Tinyrooms bot."""

    def __init__(
        self,
        *,
        project_root: Path,
        bot_dir: Path,
        app_config: AppConfig,
        governor: LLMGovernor,
        get_managed_usernames: Callable[[], set[str]],
        on_broadcast: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.project_root = project_root
        self.bot_dir = bot_dir
        self.app_config = app_config
        self.config: BotConfig = load_bot_config(bot_dir)
        self.bot_id = self.config.id
        self.governor = governor
        self._get_managed_usernames = get_managed_usernames
        self._on_broadcast = on_broadcast

        self.status: BotStatus = BotStatus.STOPPED
        self.last_error: str = ""
        self.started_at: str | None = None
        self.turns_completed: int = 0
        self.last_model_used: str = ""

        self.memory = MemoryStore(bot_dir / "MEMORY.md")
        self.state = WorldState(bot_username=self.config.account.username)
        self.hook_scratch: dict[str, Any] = {}
        self.hooks = BehaviorHooks(bot_dir, self.bot_id)
        self.ctx = BotContext(self)

        self.registry = ToolRegistry()
        self._builtin_tools = register_builtin_tools(self.registry, self)

        self.session: AuthSession | None = None
        self.connection: TinyroomsConnection | None = None
        self.http_actions: TinyroomsHttpActions | None = None
        self.llm: LLMClient = self._build_llm_client()
        self.attention: AttentionFilter = self._build_attention()

        self.timeline: deque[dict[str, Any]] = deque(maxlen=250)
        self._pending_events: list[dict[str, Any]] = []
        self._wake_reason: str = ""
        self._wake_event = asyncio.Event()
        self._stop_event = asyncio.Event()
        self._main_task: asyncio.Task[None] | None = None
        self._turn_lock = asyncio.Lock()
        self._travel_target_url: str | None = None

        self._load_persisted_state()
        self._reload_hooks()

    def _build_llm_client(self) -> LLMClient:
        return LLMClient(self.app_config.llm, governor=self.governor, override=self.config.llm)

    def _build_pacing(self) -> PacingConfig:
        d = self.app_config.defaults
        p = self.config.pacing
        return PacingConfig(
            debounce_seconds=p.debounce_seconds if p.debounce_seconds is not None else d.debounce_seconds,
            min_turn_interval_seconds=(
                p.min_turn_interval_seconds
                if p.min_turn_interval_seconds is not None
                else d.min_turn_interval_seconds
            ),
            heartbeat_seconds=p.heartbeat_seconds if p.heartbeat_seconds is not None else d.heartbeat_seconds,
            max_tool_steps_per_turn=(
                p.max_tool_steps_per_turn if p.max_tool_steps_per_turn is not None else d.max_tool_steps_per_turn
            ),
            low_energy_threshold=(
                p.low_energy_threshold if p.low_energy_threshold is not None else d.low_energy_threshold
            ),
            bot_to_bot_max_consecutive=(
                p.bot_to_bot_max_consecutive
                if p.bot_to_bot_max_consecutive is not None
                else d.bot_to_bot_max_consecutive
            ),
            bot_to_bot_cooldown_seconds=(
                p.bot_to_bot_cooldown_seconds
                if p.bot_to_bot_cooldown_seconds is not None
                else d.bot_to_bot_cooldown_seconds
            ),
        )

    def _build_attention(self) -> AttentionFilter:
        return AttentionFilter(self.config.account.username, self._build_pacing())

    def _load_persisted_state(self) -> None:
        state_file = self.bot_dir / "state.json"
        if not state_file.is_file():
            return
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(data.get("known_rooms"), dict):
                self.state.known_rooms = data["known_rooms"]
        except (OSError, json.JSONDecodeError):
            pass

    def _save_persisted_state(self) -> None:
        state_file = self.bot_dir / "state.json"
        try:
            state_file.write_text(
                json.dumps(
                    {
                        "known_rooms": self.state.known_rooms,
                        "last_room_id": self.state.room_id,
                        "updated_at": _now_iso(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _reload_hooks(self) -> tuple[bool, str | None]:
        self.registry.clear_custom(self._builtin_tools)
        ok, err = self.hooks.load()
        if ok:
            self.hooks.register_tools(self.ctx, self.registry)
        elif err:
            self.emit_log("error", err)
        return ok, err

    def hot_reload(self) -> tuple[bool, str | None]:
        """Reload bot.yaml, behavior.py, LLM config, and pacing without stopping the socket."""
        self.config = load_bot_config(self.bot_dir)
        self.llm = self._build_llm_client()
        self.attention = self._build_attention()
        ok, err = self._reload_hooks()
        self.emit_log("system", "Hot-reloaded bot config, SOUL/MEMORY, and behavior hooks.")
        return ok, err

    def emit_log(self, kind: str, message: str, data: dict[str, Any] | None = None) -> None:
        entry = {
            "at": _now_iso(),
            "bot_id": self.bot_id,
            "kind": kind,
            "message": message,
            "data": data or {},
        }
        self.timeline.append(entry)
        if self._on_broadcast is not None:
            self._on_broadcast({"type": "bot.log", "entry": entry})

    def _set_status(self, status: BotStatus, error: str = "") -> None:
        self.status = status
        self.last_error = error
        if self._on_broadcast is not None:
            self._on_broadcast({"type": "bot.status", "bot": self.summary()})

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.bot_id,
            "display_name": self.config.display_name or self.bot_id,
            "username": self.config.account.username,
            "instance": self.config.instance,
            "world_url": self.session.world_url if self.session else self.config.account.resolved_world_url,
            "status": self.status.value,
            "last_error": self.last_error,
            "started_at": self.started_at,
            "model": self.last_model_used or self.llm.primary_model,
            "turns_completed": self.turns_completed,
            "room_id": self.state.room_id,
            "room_label": self.state.room_label,
            "energy": self.state.energy,
            "counters": dict(self.state.counters),
            "occupants_count": len(self.state.occupants),
        }

    async def start(self) -> None:
        if self._main_task is not None and not self._main_task.done():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self.started_at = _now_iso()
        self._set_status(BotStatus.STARTING)
        self._main_task = asyncio.create_task(self._run_loop(), name=f"bot-{self.bot_id}")

    async def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self.status not in (BotStatus.STOPPED, BotStatus.DISPLACED):
            self._set_status(BotStatus.STOPPING)
        if self.connection is not None:
            await self.connection.close()
        if self._main_task is not None:
            self._main_task.cancel()
            try:
                await self._main_task
            except (asyncio.CancelledError, Exception):
                pass
            self._main_task = None
        await self.hooks.on_stop(self.ctx)
        self._save_persisted_state()
        self._set_status(BotStatus.STOPPED)
        self.emit_log("system", "Bot stopped.")

    def request_wake(self, hint: str = "Manual wake") -> None:
        self._pending_events.append({"type": "manual.wake", "hint": hint})
        self._wake_reason = hint
        self._wake_event.set()

    async def send_command(self, command: str, timeout: float = 15.0) -> CommandResult:
        if self.connection is None or not self.connection.is_connected:
            raise RuntimeError("Bot is not connected to Tinyrooms.")
        self.emit_log("command", command)
        result = await self.connection.send_command(command, timeout=timeout)
        if not result.ok:
            self.emit_log("command.error", f"{command} -> {result.code}: {result.message}")
        elif result.message:
            self.emit_log("command.result", result.message)

        # If a command triggered cross-world travel (e.g. portal exit, .multiverse_travel, .goto),
        # switch the active WebSocket over to the destination world URL immediately.
        travel = result.payload.get("travel") if isinstance(result.payload, dict) else None
        if result.ok and isinstance(travel, dict) and travel.get("url"):
            dest_url = str(travel["url"]).rstrip("/")
            dest_world = str(travel.get("world_id") or "")
            if dest_url and (self.session is None or dest_url != self.session.world_url):
                self._travel_target_url = dest_url
                self.emit_log("room", f"Travelling to world '{dest_world or dest_url}' -> {dest_url}")
                if self.connection is not None:
                    asyncio.create_task(self.connection.close())

        return result

    async def _run_loop(self) -> None:
        backoff = 2.0
        while not self._stop_event.is_set():
            try:
                instance = resolve_instance_for_bot(self.app_config, self.config)
                auth_client = TinyroomsAuthClient(instance)
                sticker_path = self.bot_dir / "assets" / "sticker.png"

                self.emit_log("system", f"Authenticating @{self.config.account.username} on {instance.url}...")
                self.session = await auth_client.login_and_prepare(
                    username=self.config.account.username,
                    password=self.config.account.password,
                    sticker=self.config.account.sticker,
                    sticker_file=sticker_path if sticker_path.is_file() else None,
                    create_if_missing=not self.config.account.registered,
                    passphrase=instance.new_account_passphrase,
                )

                # Persist registered flag and resolved world URL
                changed = False
                if not self.config.account.registered:
                    self.config.account.registered = True
                    changed = True
                if self.session.world_url and self.config.account.resolved_world_url != self.session.world_url:
                    self.config.account.resolved_world_url = self.session.world_url
                    changed = True
                if changed:
                    save_bot_config(self.bot_dir, self.config)

                self.state.world_id = self.session.world_id or ""
                self.state.instance_id = self.session.instance_id or ""
                self.state.apply_user(self.session.user)
                self.http_actions = TinyroomsHttpActions(self.session, verify_tls=instance.verify_tls)

                self.connection = TinyroomsConnection(
                    self.session,
                    verify_tls=instance.verify_tls,
                    on_envelope=self._on_envelope,
                )
                await self.connection.connect()
                backoff = 2.0
                self._set_status(BotStatus.ONLINE)
                self.emit_log("system", f"Connected to {self.session.world_url}")

                await self.hooks.on_start(self.ctx)

                # Run cognitive & heartbeat tasks alongside socket lifetime
                cog_task = asyncio.create_task(self._cognitive_loop(), name=f"cog-{self.bot_id}")
                tick_task = asyncio.create_task(self._tick_loop(), name=f"tick-{self.bot_id}")
                try:
                    closed_reason = await self.connection.wait_closed()
                finally:
                    cog_task.cancel()
                    tick_task.cancel()
                    await asyncio.gather(cog_task, tick_task, return_exceptions=True)

                if self._stop_event.is_set():
                    break
                if self._travel_target_url:
                    self._travel_target_url = None
                    backoff = 2.0
                    self._set_status(BotStatus.RECONNECTING, "cross-world travel")
                    await asyncio.sleep(0.5)
                    continue
                if isinstance(closed_reason, SessionReplacedError):
                    self.emit_log("error", f"Session replaced: {closed_reason}")
                    self._set_status(BotStatus.DISPLACED, str(closed_reason))
                    return

                self.emit_log("system", f"Disconnected ({closed_reason}). Reconnecting in {backoff:.0f}s...")
                self._set_status(BotStatus.RECONNECTING, str(closed_reason or "disconnected"))
                await asyncio.sleep(backoff)
                backoff = min(backoff * 1.8, 30.0)

            except AuthError as exc:
                if self.connection is not None:
                    await self.connection.close()
                    self.connection = None
                if exc.retryable and not self._stop_event.is_set():
                    # Back off conservatively: each retry re-authenticates, and Mission
                    # Control rate-limits login to 6/min per username.
                    delay = max(backoff, 5.0)
                    self.emit_log(
                        "system",
                        f"Tinyrooms destination unavailable ({exc}). Retrying in {delay:.0f}s...",
                    )
                    self._set_status(BotStatus.RECONNECTING, str(exc))
                    await asyncio.sleep(delay)
                    backoff = min(max(backoff, 5.0) * 1.8, 60.0)
                    continue
                self.emit_log("error", str(exc))
                self._set_status(BotStatus.ERROR, str(exc))
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.emit_log("error", f"Runtime error: {exc}")
                self._set_status(BotStatus.RECONNECTING, str(exc))
                await asyncio.sleep(backoff)
                backoff = min(backoff * 1.8, 30.0)

    async def _on_envelope(self, envelope: dict[str, Any]) -> None:
        etype = envelope.get("type")
        if etype == "room.snapshot":
            room = envelope.get("room")
            if isinstance(room, dict):
                self.state.apply_snapshot(room)
                self._save_persisted_state()
                self.emit_log("room", f"Entered room '{self.state.room_label}' ({self.state.room_id})")
                if self._on_broadcast is not None:
                    self._on_broadcast({"type": "bot.state", "bot_id": self.bot_id, "state": self.state.to_summary_dict()})
        elif etype == "room.event":
            ev = envelope.get("event")
            if isinstance(ev, dict):
                self.state.apply_event(ev)
                await self._handle_room_event(ev)
        elif etype == "error":
            self.emit_log("error", f"Server error ({envelope.get('code')}): {envelope.get('message')}")

    async def _handle_room_event(self, ev: dict[str, Any]) -> None:
        ev_type = str(ev.get("type") or "")
        if ev_type == "chat.message":
            speaker = ev.get("speaker") or ev.get("username") or "?"
            text = ev.get("text") or ev.get("message") or ""
            self.emit_log("chat", f"{speaker}: {text}")
        elif ev_type == "phone.message":
            sender = ev.get("from_username") or ev.get("sender") or "?"
            self.emit_log("phone", f"From @{sender}: {ev.get('text') or ''}")
        elif ev_type == "toast" and ev.get("message"):
            self.emit_log("toast", str(ev["message"]))

        if self._on_broadcast is not None and ev_type in (
            "chat.message",
            "presence.enter",
            "presence.leave",
            "counter.updated",
            "room.card.added",
            "room.card.removed",
        ):
            self._on_broadcast({"type": "bot.state", "bot_id": self.bot_id, "state": self.state.to_summary_dict()})

        # 1. Code-driven hook gets first crack at every event
        decision = await self.hooks.on_event(self.ctx, ev)
        if decision == "suppress":
            return

        self._pending_events.append(ev)
        if decision == "wake_llm":
            self._wake_reason = f"Behavior hook triggered on {ev_type}"
            self._wake_event.set()
            return

        # 2. Default attention filter
        should_wake, reason = self.attention.evaluate_event(
            ev,
            energy=self.state.energy,
            managed_bot_usernames=self._get_managed_usernames(),
        )
        if should_wake:
            self._wake_reason = reason
            self._wake_event.set()

    async def _tick_loop(self) -> None:
        while not self._stop_event.is_set():
            await asyncio.sleep(5.0)
            if self.status != BotStatus.ONLINE:
                continue
            await self.hooks.on_tick(self.ctx)
            if self.attention.should_heartbeat(energy=self.state.energy):
                self._wake_reason = "Idle heartbeat"
                self._wake_event.set()

    async def _cognitive_loop(self) -> None:
        while not self._stop_event.is_set():
            await self._wake_event.wait()
            if self._stop_event.is_set():
                break

            # Debounce rapid event bursts
            debounce = self.attention.pacing.debounce_seconds
            if debounce > 0:
                await asyncio.sleep(debounce)

            # Enforce minimum interval between turns
            since_last = time.monotonic() - self.attention.last_turn_at
            min_interval = self.attention.pacing.min_turn_interval_seconds
            if since_last < min_interval:
                await asyncio.sleep(min_interval - since_last)

            self._wake_event.clear()
            events_batch = self._pending_events[-20:]
            self._pending_events.clear()
            reason = self._wake_reason or "Autonomous turn"
            self._wake_reason = ""

            if self.status != BotStatus.ONLINE:
                continue

            async with self._turn_lock:
                await self._run_llm_turn(reason, events_batch)

    def _read_skill_and_soul(self) -> tuple[str, str, list[str]]:
        skill_path = self.project_root / "skills" / "tinyrooms.md"
        skill_text = skill_path.read_text(encoding="utf-8") if skill_path.is_file() else ""

        soul_path = self.bot_dir / "SOUL.md"
        soul_text = soul_path.read_text(encoding="utf-8") if soul_path.is_file() else ""

        extra_skills: list[str] = []
        for rel in self.config.extra_skills:
            p = (self.bot_dir / rel) if (self.bot_dir / rel).is_file() else (self.project_root / rel)
            if p.is_file():
                extra_skills.append(p.read_text(encoding="utf-8"))
        return skill_text, soul_text, extra_skills

    async def _run_llm_turn(self, reason: str, recent_events: list[dict[str, Any]]) -> None:
        self.attention.record_turn()
        skill_text, soul_text, extra_skills = self._read_skill_and_soul()
        memory_text = self.memory.read()
        extra_ctx = self.hooks.extra_context(self.ctx)

        system_prompt = build_system_prompt(
            skill_text=skill_text,
            soul_text=soul_text,
            memory_text=memory_text,
            extra_skills=extra_skills,
            extra_context=extra_ctx,
        )
        user_msg = build_turn_user_message(
            perception_digest=self.state.render_perception_digest(),
            trigger_reason=reason,
            recent_events=recent_events,
        )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ]
        tool_schemas = self.registry.openai_schemas()
        max_steps = max(1, self.attention.pacing.max_tool_steps_per_turn)

        self.emit_log("llm.turn", f"Woke LLM ({reason})")

        for _step in range(max_steps):
            try:
                response = await self.llm.complete(messages, tools=tool_schemas)
            except LLMError as exc:
                self.emit_log("llm.error", str(exc))
                return

            self.last_model_used = response.model

            if not response.tool_calls:
                if response.content.strip():
                    self.emit_log("llm.thought", response.content.strip())
                break

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": response.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in response.tool_calls
                ],
            }
            messages.append(assistant_msg)

            stopped_by_wait = False
            for tc in response.tool_calls:
                self.emit_log("llm.tool", f"{tc.name}({json.dumps(tc.arguments, ensure_ascii=False)})")
                outcome = await self.registry.execute(tc.name, tc.arguments)
                self.emit_log("llm.tool_result", f"{tc.name} -> {outcome}")
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": outcome,
                    }
                )
                if tc.name == "wait":
                    stopped_by_wait = True

            if stopped_by_wait:
                break

        self.turns_completed += 1
        if self._on_broadcast is not None:
            self._on_broadcast({"type": "bot.status", "bot": self.summary()})
