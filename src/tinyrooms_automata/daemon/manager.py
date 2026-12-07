"""BotManager: supervises all configured bots in a single asyncio event loop."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from tinyrooms_automata.config import AppConfig, load_app_config
from tinyrooms_automata.harness.runner import BotRunner
from tinyrooms_automata.llm.governor import LLMGovernor
from .scaffold import create_bot_scaffold, delete_bot_dir

EDITABLE_FILES = {"SOUL.md", "MEMORY.md", "bot.yaml", "behavior.py"}


class BotManager:
    """Supervises 1–20 concurrent BotRunners and broadcasts live events to subscribers."""

    def __init__(self, project_root: Path | None = None) -> None:
        self.project_root, self.app_config = load_app_config(project_root)
        self.bots_root = self.project_root / "bots"
        self.bots_root.mkdir(parents=True, exist_ok=True)

        self.governor = LLMGovernor(
            max_concurrency=self.app_config.llm.max_concurrency,
            requests_per_minute=self.app_config.llm.requests_per_minute,
        )
        self.runners: dict[str, BotRunner] = {}
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self.discover_bots()

    def discover_bots(self) -> None:
        if not self.bots_root.is_dir():
            return
        for child in sorted(self.bots_root.iterdir()):
            if not child.is_dir() or not (child / "bot.yaml").is_file():
                continue
            bot_id = child.name
            if bot_id not in self.runners:
                try:
                    self.runners[bot_id] = self._make_runner(child)
                except Exception:
                    continue

    def _make_runner(self, bot_dir: Path) -> BotRunner:
        return BotRunner(
            project_root=self.project_root,
            bot_dir=bot_dir,
            app_config=self.app_config,
            governor=self.governor,
            get_managed_usernames=self.managed_usernames,
            on_broadcast=self.broadcast,
        )

    def managed_usernames(self) -> set[str]:
        return {r.config.account.username.casefold() for r in self.runners.values()}

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    def broadcast(self, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    def list_bots(self) -> list[dict[str, Any]]:
        self.discover_bots()
        return [runner.summary() for runner in self.runners.values()]

    def get_runner(self, bot_id: str) -> BotRunner:
        self.discover_bots()
        runner = self.runners.get(bot_id)
        if runner is None:
            raise KeyError(f"Unknown bot '{bot_id}'.")
        return runner

    async def create_bot(self, **kwargs: Any) -> dict[str, Any]:
        bot_dir, _cfg, _session = await create_bot_scaffold(
            project_root=self.project_root,
            app_config=self.app_config,
            **kwargs,
        )
        runner = self._make_runner(bot_dir)
        self.runners[runner.bot_id] = runner
        self.broadcast({"type": "bot.created", "bot": runner.summary()})
        return runner.summary()

    async def start_bot(self, bot_id: str) -> dict[str, Any]:
        runner = self.get_runner(bot_id)
        await runner.start()
        return runner.summary()

    async def stop_bot(self, bot_id: str) -> dict[str, Any]:
        runner = self.get_runner(bot_id)
        await runner.stop()
        return runner.summary()

    async def restart_bot(self, bot_id: str) -> dict[str, Any]:
        runner = self.get_runner(bot_id)
        await runner.stop()
        runner.hot_reload()
        await runner.start()
        return runner.summary()

    async def delete_bot(self, bot_id: str) -> None:
        runner = self.runners.pop(bot_id, None)
        if runner is not None:
            await runner.stop()
        delete_bot_dir(self.project_root, bot_id)
        self.broadcast({"type": "bot.deleted", "bot_id": bot_id})

    async def start_all(self) -> list[dict[str, Any]]:
        self.discover_bots()
        results = []
        for runner in self.runners.values():
            if runner.config.enabled:
                await runner.start()
                results.append(runner.summary())
        return results

    async def stop_all(self) -> None:
        await asyncio.gather(*(r.stop() for r in self.runners.values()), return_exceptions=True)

    def read_bot_file(self, bot_id: str, filename: str) -> str:
        if filename not in EDITABLE_FILES:
            raise ValueError(f"Unsupported file '{filename}'. Allowed: {sorted(EDITABLE_FILES)}")
        runner = self.get_runner(bot_id)
        path = runner.bot_dir / filename
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def write_bot_file(self, bot_id: str, filename: str, content: str, *, hot_reload: bool = True) -> tuple[bool, str | None]:
        if filename not in EDITABLE_FILES:
            raise ValueError(f"Unsupported file '{filename}'. Allowed: {sorted(EDITABLE_FILES)}")
        runner = self.get_runner(bot_id)
        path = runner.bot_dir / filename
        path.write_text(content, encoding="utf-8")
        if hot_reload:
            return runner.hot_reload()
        return True, None
