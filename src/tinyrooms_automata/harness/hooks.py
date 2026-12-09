"""Dynamic loader and safe wrapper for per-bot Python behavior hooks (bots/<id>/behavior.py)."""

from __future__ import annotations

import importlib.util
import inspect
from pathlib import Path
import shlex
import sys
from types import ModuleType
from typing import Any

from tinyrooms_automata.client.state import WorldState
from .memory import MemoryStore
from .tools import ToolRegistry


class BotContext:
    """Safe API passed into a bot's behavior.py hooks."""

    def __init__(self, runner: Any) -> None:
        self._runner = runner

    @property
    def bot_id(self) -> str:
        return self._runner.bot_id

    @property
    def username(self) -> str:
        return self._runner.config.account.username

    @property
    def bot_dir(self) -> Path:
        return self._runner.bot_dir

    @property
    def state(self) -> WorldState:
        return self._runner.state

    @property
    def account_id(self) -> str:
        return self._runner.state.account_id

    @property
    def room(self) -> dict[str, Any]:
        return self._runner.state.room

    @property
    def props(self) -> list[dict[str, Any]]:
        return self._runner.state.props

    @property
    def occupants(self) -> list[dict[str, Any]]:
        return self._runner.state.occupants

    @property
    def npcs(self) -> list[dict[str, Any]]:
        return self._runner.state.npcs

    @property
    def room_cards(self) -> list[dict[str, Any]]:
        return self._runner.state.room_cards

    @property
    def inventory(self) -> list[dict[str, Any]]:
        return self._runner.state.inventory

    @property
    def activities(self) -> dict[str, dict[str, Any]]:
        return self._runner.state.activities

    @property
    def tasks(self) -> dict[str, list[dict[str, Any]]]:
        return self._runner.state.tasks

    @property
    def dialog(self) -> dict[str, Any] | None:
        return self._runner.state.dialog

    @property
    def memory(self) -> MemoryStore:
        return self._runner.memory

    @property
    def scratch(self) -> dict[str, Any]:
        return self._runner.hook_scratch

    async def send_command(self, command: str) -> Any:
        return await self._runner.send_command(command)

    async def say(self, text: str) -> Any:
        return await self._runner.send_command(f".say {shlex.quote(text)}")

    async def move(self, exit_id: str) -> Any:
        eid = exit_id[5:] if exit_id.startswith("@way:") else exit_id
        return await self._runner.send_command(f".go @way:{eid}")

    async def look(self, target: str = "") -> Any:
        return await self._runner.send_command(f".look {target}".strip())

    async def inspect(self, target: str) -> Any:
        return await self._runner.send_command(f".inspect {target}")

    async def open_container(self, prop_id: str) -> Any:
        pid = prop_id[6:] if prop_id.startswith("@prop:") else prop_id
        return await self._runner.send_command(f".open @prop:{pid}")

    async def use_card(self, stack_id: str, target: str = "") -> Any:
        sid = stack_id[6:] if stack_id.startswith("@card:") else stack_id
        suffix = f" {target}" if target else ""
        return await self._runner.send_command(f".use @card:{sid}{suffix}")

    async def emote(self, stack_id: str) -> Any:
        sid = stack_id[6:] if stack_id.startswith("@card:") else stack_id
        return await self._runner.send_command(f".emote @card:{sid}")

    async def join_activity(self, kind: str, *, replace: bool = False) -> Any:
        return await self._runner.send_command(f".play {kind}" + (" replace" if replace else ""))

    async def activity_input(self, value: str, controller: str) -> Any:
        cid = controller[6:] if controller.startswith("@prop:") else controller
        return await self._runner.send_command(f".activity_input {value} @prop:{cid}")

    def find_target(self, handle: str) -> dict[str, Any] | None:
        return self._runner.state.find_target(handle)

    def quick_actions(self, handle: str) -> list[dict[str, Any]]:
        return self._runner.state.quick_actions_for(handle)

    async def refresh_snapshot(self, *, full: bool = False) -> None:
        await self._runner._request_snapshot(full=full)

    def wake_llm(self, hint: str = "Woken by behavior hook") -> None:
        self._runner.request_wake(hint)

    def log(self, message: str) -> None:
        self._runner.emit_log("behavior", message)


class BehaviorHooks:
    """Loads and invokes optional hooks from bots/<id>/behavior.py with fault isolation."""

    def __init__(self, bot_dir: Path, bot_id: str) -> None:
        self.bot_dir = bot_dir
        self.bot_id = bot_id
        self.module: ModuleType | None = None
        self.load_error: str | None = None

    def load(self) -> tuple[bool, str | None]:
        script_path = self.bot_dir / "behavior.py"
        self.module = None
        self.load_error = None
        if not script_path.is_file():
            return True, None

        module_name = f"tinyrooms_bot_behavior_{self.bot_id.replace('-', '_')}"
        added_paths: list[str] = []
        for extra in (self.bot_dir, self.bot_dir / "scripts"):
            s = str(extra)
            if extra.is_dir() and s not in sys.path:
                sys.path.insert(0, s)
                added_paths.append(s)

        try:
            spec = importlib.util.spec_from_file_location(module_name, script_path)
            if spec is None or spec.loader is None:
                self.load_error = f"Could not load spec for {script_path}"
                return False, self.load_error
            mod = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = mod
            spec.loader.exec_module(mod)
            self.module = mod
            return True, None
        except Exception as exc:
            self.load_error = f"Failed to load behavior.py: {exc}"
            return False, self.load_error
        finally:
            for s in added_paths:
                if s in sys.path:
                    sys.path.remove(s)

    async def _call(self, fn_name: str, *args: Any, default: Any = None, ctx: BotContext | None = None) -> Any:
        if self.module is None:
            return default
        fn = getattr(self.module, fn_name, None)
        if not callable(fn):
            return default
        try:
            res = fn(*args)
            if inspect.isawaitable(res):
                return await res
            return res
        except Exception as exc:
            if ctx is not None:
                ctx.log(f"Hook {fn_name} error: {exc}")
            return default

    async def on_start(self, ctx: BotContext) -> None:
        await self._call("on_start", ctx, ctx=ctx)

    async def on_stop(self, ctx: BotContext) -> None:
        await self._call("on_stop", ctx, ctx=ctx)

    async def on_event(self, ctx: BotContext, event: dict[str, Any]) -> str:
        res = await self._call("on_event", ctx, event, default="pass", ctx=ctx)
        if res in ("pass", "suppress", "wake_llm"):
            return str(res)
        return "pass"

    async def on_tick(self, ctx: BotContext) -> None:
        await self._call("on_tick", ctx, ctx=ctx)

    def register_tools(self, ctx: BotContext, registry: ToolRegistry) -> None:
        if self.module is None:
            return
        fn = getattr(self.module, "register_tools", None)
        if not callable(fn):
            return
        try:
            fn(ctx, registry)
        except Exception as exc:
            ctx.log(f"Hook register_tools error: {exc}")

    def extra_context(self, ctx: BotContext) -> str:
        if self.module is None:
            return ""
        fn = getattr(self.module, "extra_context", None)
        if not callable(fn):
            return ""
        try:
            res = fn(ctx)
            return str(res or "")
        except Exception as exc:
            ctx.log(f"Hook extra_context error: {exc}")
            return ""
