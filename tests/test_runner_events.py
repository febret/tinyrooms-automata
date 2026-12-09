from __future__ import annotations

from pathlib import Path

import pytest

from tinyrooms_automata.config import load_app_config
from tinyrooms_automata.harness.runner import BotRunner, BotStatus
from tinyrooms_automata.llm.governor import LLMGovernor


class FakeConnection:
    is_connected = True

    def __init__(self) -> None:
        self.requests: list[dict] = []

    async def request_snapshot(self, layout_revision=None, environment_revision=None) -> bool:
        self.requests.append(
            {"layout_revision": layout_revision, "environment_revision": environment_revision}
        )
        return True


def make_runner(tmp_path: Path) -> BotRunner:
    project_root, config = load_app_config()
    bot_dir = tmp_path / "bot"
    bot_dir.mkdir()
    (bot_dir / "bot.yaml").write_text(
        "id: test_bot\ndisplay_name: Test\naccount:\n  username: test_bot\n  password: x\n",
        encoding="utf-8",
    )
    return BotRunner(
        project_root=project_root,
        bot_dir=bot_dir,
        app_config=config,
        governor=LLMGovernor(1, 5),
        get_managed_usernames=lambda: set(),
    )


@pytest.mark.asyncio
async def test_runner_snapshot_ingest_and_refresh_requests(tmp_path: Path):
    runner = make_runner(tmp_path)
    runner.status = BotStatus.ONLINE
    await runner._on_envelope(
        {
            "type": "room.snapshot",
            "room": {
                "id": "r1",
                "label": "Room One",
                "props": [],
                "exits": [],
                "occupants": [],
                "npcs": [],
                "room_cards": [],
                "chat_history": [],
                "inventory": [],
                "activities": {},
                "environment_revision": 3,
                "layout_revision": 4,
            },
        }
    )
    assert runner.state.room_id == "r1"
    assert not runner._awaiting_arrival

    connection = FakeConnection()
    runner.connection = connection  # type: ignore[assignment]

    await runner._process_event({"type": "room.refresh", "room_id": "r1"})
    assert connection.requests[-1] == {"layout_revision": 4, "environment_revision": 3}

    await runner._process_event({"type": "world.reloaded", "room_id": "r1", "world_id": "w"})
    assert connection.requests[-1] == {"layout_revision": None, "environment_revision": None}


@pytest.mark.asyncio
async def test_runner_ignores_managed_bot_presence_and_wakes_on_chat(tmp_path: Path):
    runner = make_runner(tmp_path)
    runner.status = BotStatus.ONLINE
    runner.state.apply_user(
        {"id": "u1", "username": "test_bot", "counters": {"energy": 15, "max_energy": 20}}
    )
    await runner._on_envelope(
        {
            "type": "room.snapshot",
            "room": {
                "id": "r1",
                "label": "Room",
                "props": [],
                "exits": [],
                "occupants": [],
                "npcs": [],
                "room_cards": [],
                "chat_history": [],
                "inventory": [],
                "activities": {},
            },
        }
    )
    runner._wake_event.clear()
    runner._get_managed_usernames = lambda: {"other_bot"}  # type: ignore[assignment]

    await runner._process_event(
        {
            "type": "presence.enter",
            "room_id": "r1",
            "account_id": "u2",
            "username": "other_bot",
            "label": "Other Bot",
            "occupant": {"id": "u2", "username": "other_bot", "label": "Other Bot"},
        }
    )
    assert not runner._wake_event.is_set()

    await runner._process_event(
        {
            "type": "chat.message",
            "room_id": "r1",
            "speaker_id": "u3",
            "speaker_label": "Alice",
            "text": "hello",
            "style": "normal",
        }
    )
    assert runner._wake_event.is_set()
