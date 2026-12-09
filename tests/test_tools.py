from __future__ import annotations

import pytest

from tinyrooms_automata.client.protocol import CommandResult
from tinyrooms_automata.client.state import WorldState
from tinyrooms_automata.harness.tools import ToolRegistry, register_builtin_tools


class FakeHTTP:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    async def edit_sign(self, room_id: str, prop_id: str, text: str) -> dict:
        self.calls.append((room_id, prop_id, text))
        return {"ok": True}


class FakeMemory:
    def __init__(self) -> None:
        self.notes: list[str] = []
        self.sections: list[tuple[str, str]] = []

    def append_note(self, note: str) -> str:
        self.notes.append(note)
        return "saved"

    def update_section(self, section: str, content: str) -> str:
        self.sections.append((section, content))
        return "updated"


class FakeRunner:
    def __init__(self, state: WorldState) -> None:
        self.state = state
        self.commands: list[str] = []
        self.memory = FakeMemory()
        self.http_actions = FakeHTTP()
        self.responses: dict[str, CommandResult] = {}
        self.snapshot_requests: list[bool] = []
        self.profile_refreshes = 0

    async def send_command(self, command: str, timeout: float = 15.0) -> CommandResult:
        self.commands.append(command)
        if command in self.responses:
            return self.responses[command]
        return CommandResult(request_id="r", ok=True, message="ok", payload={})

    def emit_log(self, *args, **kwargs) -> None:
        pass

    def request_wake(self, *args, **kwargs) -> None:
        pass

    async def _request_snapshot(self, *, full: bool = False) -> None:
        self.snapshot_requests.append(full)

    async def _refresh_profile(self) -> None:
        self.profile_refreshes += 1


def make_state() -> WorldState:
    ws = WorldState(bot_username="pip_bot")
    ws.apply_user({"id": "u1", "username": "pip_bot"})
    ws.apply_snapshot(
        {
            "id": "room1",
            "label": "Test Room",
            "props": [
                {
                    "id": "chest1",
                    "prop_id": "chest",
                    "label": "Wooden Chest",
                    "behavior": "container",
                    "quick_actions": [
                        {"label": "Open", "command": ".open @prop:chest1"},
                        {"label": "Inspect", "command": ".look @prop:chest1"},
                    ],
                },
                {
                    "id": "hacker-tower",
                    "prop_id": "hacker",
                    "label": "Hacker Collective",
                    "quick_actions": [
                        {
                            "label": "Jack into the Hacker Collective",
                            "command": ".act jack-in @prop:hacker-tower",
                        }
                    ],
                },
                {
                    "id": "chess-controller",
                    "prop_id": "chess",
                    "label": "Chess Cabinet",
                    "quick_actions": [
                        {"label": "Move e4", "command": ".activity_input e4 @prop:chess-controller"}
                    ],
                },
            ],
            "npcs": [
                {
                    "id": "npc1",
                    "label": "Milo",
                    "quick_actions": [{"label": "Pet", "command": ".act pet @peep:npc1"}],
                }
            ],
            "occupants": [],
            "room_cards": [],
            "inventory": [],
            "chat_history": [],
            "activities": {
                "chess": {"kind": "chess", "controller": "chess-controller", "capabilities": {}, "state": {}}
            },
        }
    )
    ws.activity = {
        "id": "a1",
        "kind": "chess",
        "title": "Chess",
        "room_id": "room1",
        "config": {"prop_instance_id": "chess-controller"},
    }
    ws.user["activity"] = ws.activity
    return ws


def make_runner() -> tuple[FakeRunner, ToolRegistry]:
    state = make_state()
    runner = FakeRunner(state)
    registry = ToolRegistry()
    register_builtin_tools(registry, runner)
    return runner, registry


@pytest.mark.asyncio
async def test_say_quotes_and_styles():
    runner, registry = make_runner()
    assert await registry.execute("say", {"text": "hello"}) == "ok"
    assert runner.commands[-1] == ".say hello"

    await registry.execute("say", {"text": "hello there"})
    assert runner.commands[-1] == ".say 'hello there'"

    await registry.execute("say", {"text": "thinking hard", "style": "think"})
    assert runner.commands[-1] == ".say '(.) thinking hard'"

    await registry.execute("say", {"text": ".looks like rain", "style": "shout"})
    assert runner.commands[-1].startswith(".say '(!) .looks like rain'")

    await registry.execute("say", {"text": "x" * 400})
    command = runner.commands[-1]
    assert len(command) > 5
    assert len(command.split(" ", 1)[1].strip("'")) <= 280


@pytest.mark.asyncio
async def test_move_travel_and_interact():
    runner, registry = make_runner()
    await registry.execute("move", {"exit_id": "@way:east"})
    assert runner.commands[-1] == ".go @way:east"

    await registry.execute("travel", {"action": "worlds"})
    assert runner.commands[-1] == ".multiverse_worlds"

    await registry.execute("travel", {"action": "world", "target": "w2"})
    assert runner.commands[-1] == ".multiverse_travel w2"

    await registry.execute("travel", {"action": "goto", "target": "alice"})
    assert runner.commands[-1] == ".goto @alice"

    await registry.execute("travel", {"action": "goto", "target": "npc1"})
    assert runner.commands[-1] == ".goto @peep:npc1"

    await registry.execute("interact", {"target": "@prop:chest1", "action": "Open"})
    assert runner.commands[-1] == ".open @prop:chest1"

    await registry.execute("interact", {"target": "@prop:chest1", "action": "1"})
    assert runner.commands[-1] == ".look @prop:chest1"

    await registry.execute("interact", {"target": "@peep:npc1", "action": "scratch"})
    assert runner.commands[-1] == ".act scratch @peep:npc1"


@pytest.mark.asyncio
async def test_container_tools():
    runner, registry = make_runner()
    runner.responses[".open @prop:chest1"] = CommandResult(
        request_id="r",
        ok=True,
        message="Opened.",
        payload={
            "container": {
                "instance_id": "chest1",
                "label": "Wooden Chest",
                "cards": [
                    {
                        "stack_id": "c9",
                        "quantity": 4,
                        "definition": {"id": "coin", "label": "Gold Coin"},
                    }
                ],
            },
            "container_open": True,
        },
    )
    output = await registry.execute("open_container", {"prop_id": "chest1"})
    assert runner.commands[-1] == ".open @prop:chest1"
    assert "Wooden Chest" in output and "Gold Coin" in output and "@card:c9" in output

    await registry.execute("take_from_container", {"prop_id": "chest1", "stack_id": "c9", "quantity": 2})
    assert runner.commands[-1] == ".take @prop:chest1 @card:c9 2"


@pytest.mark.asyncio
async def test_card_actions_build_commands():
    runner, registry = make_runner()
    await registry.execute("card_action", {"action": "pickup", "stack_id": "c1", "quantity": 2})
    assert runner.commands[-1] == ".pickup @card:c1 2"

    await registry.execute("card_action", {"action": "drop", "stack_id": "c1", "quantity": 1})
    assert runner.commands[-1] == ".drop @card:c1 1"

    await registry.execute(
        "card_action", {"action": "drop", "stack_id": "c1", "into_prop_id": "chest1"}
    )
    assert runner.commands[-1] == ".drop @card:c1 1 @prop:chest1"

    await registry.execute(
        "card_action", {"action": "drop", "stack_id": "c1", "x": 10, "y": 20, "z": 5}
    )
    assert runner.commands[-1] == ".drop @card:c1 1 10 20 5"

    await registry.execute("card_action", {"action": "equip", "stack_id": "i1"})
    assert runner.commands[-1] == ".equip @card:i1"

    await registry.execute("card_action", {"action": "use", "stack_id": "i1", "target": "npc1"})
    assert runner.commands[-1] == ".use @card:i1 @peep:npc1"

    await registry.execute("card_action", {"action": "emote", "stack_id": "i1"})
    assert runner.commands[-1] == ".emote @card:i1"

    await registry.execute(
        "card_action", {"action": "merge", "stack_id": "i1", "other_stack_id": "i2", "quantity": 3}
    )
    assert runner.commands[-1] == ".merge @card:i1 @card:i2 3"

    await registry.execute("card_action", {"action": "split", "stack_id": "i1", "quantity": 2})
    assert runner.commands[-1] == ".split @card:i1 2"

    await registry.execute(
        "card_action", {"action": "open_pack", "stack_id": "p1", "operation_id": "op1"}
    )
    assert runner.commands[-1] == ".open_pack @card:p1 op1"

    await registry.execute("card_action", {"action": "unskill", "slot": 2})
    assert runner.commands[-1] == ".unskill 2"


@pytest.mark.asyncio
async def test_activity_start_refuses_client_only_minigames():
    runner, registry = make_runner()
    runner.state.activity = {
        "id": "a2",
        "kind": "sneaker-scramble",
        "title": "Sneaker Scramble",
        "room_id": "room1",
        "config": {"start_cost": 1},
    }
    before = len(runner.commands)
    output = await registry.execute("activity", {"action": "start"})
    assert "client-side minigame" in output
    assert len(runner.commands) == before

    runner.responses[".play sneaker-scramble"] = CommandResult(
        request_id="r",
        ok=True,
        message="Sneaker Scramble opened.",
        payload={
            "activity": {
                "id": "a2",
                "kind": "sneaker-scramble",
                "title": "Sneaker Scramble",
                "config": {"start_cost": 1},
            }
        },
    )
    output = await registry.execute("activity", {"action": "join", "kind": "sneaker-scramble"})
    assert "client-side minigame" in output


@pytest.mark.asyncio
async def test_dialog_activity_and_progress_tools():
    runner, registry = make_runner()
    await registry.execute("dialog", {"action": "talk", "peep_id": "npc1"})
    assert runner.commands[-1] == ".talk @peep:npc1"
    await registry.execute("dialog", {"action": "choose", "index": 1})
    assert runner.commands[-1] == ".dialog 1"
    await registry.execute("dialog", {"action": "end"})
    assert runner.commands[-1] == ".dialog_end"

    await registry.execute("activity", {"action": "join", "kind": "chess"})
    assert runner.commands[-1] == ".play chess"
    await registry.execute("activity", {"action": "join", "kind": "chess", "replace": True})
    assert runner.commands[-1] == ".play chess replace"
    await registry.execute("activity", {"action": "start"})
    assert runner.commands[-1] == ".activity_start"
    await registry.execute("activity", {"action": "input", "input": "e4", "controller": "chess-controller"})
    assert runner.commands[-1] == ".activity_input e4 @prop:chess-controller"
    await registry.execute(
        "activity",
        {"action": "input", "input": "jack in", "controller": "hacker-tower"},
    )
    assert runner.commands[-1] == ".act jack-in @prop:hacker-tower"
    await registry.execute("activity", {"action": "cancel"})
    assert runner.commands[-1] == ".cancel"
    await registry.execute("activity", {"action": "records", "kind": "chess"})
    assert runner.commands[-1] == ".activity_records chess"

    await registry.execute("tasks", {})
    assert runner.commands[-1] == ".tasks"
    await registry.execute("tasks", {"task_id": "t1"})
    assert runner.commands[-1] == ".task t1"

    await registry.execute("journal", {"action": "list"})
    assert runner.commands[-1] == ".memories"
    await registry.execute("journal", {"action": "new", "text": "A day at the cafe"})
    assert runner.commands[-1] == ".memory_new A day at the cafe"
    await registry.execute("journal", {"action": "edit", "memory_id": "m1", "text": "Updated"})
    assert runner.commands[-1] == ".memory_edit @memory:m1 Updated"


@pytest.mark.asyncio
async def test_social_shop_and_craft_tools():
    runner, registry = make_runner()
    await registry.execute("social", {"action": "friend_add", "target": "alice"})
    assert runner.commands[-1] == ".friend add @alice"
    await registry.execute("social", {"action": "friend_add", "target": "npc1"})
    assert runner.commands[-1] == ".friend add @peep:npc1"
    await registry.execute("social", {"action": "friend_list"})
    assert runner.commands[-1] == ".friend list"
    await registry.execute("social", {"action": "pin", "target": "npc1"})
    assert runner.commands[-1] == ".pin_peep @peep:npc1 on"
    await registry.execute("social", {"action": "phone_send", "target": "alice", "message": "hello there"})
    assert runner.commands[-1] == ".phone_msg send @alice 'hello there'"

    await registry.execute("shop", {"action": "claim_bops"})
    assert runner.commands[-1] == ".claim_bops"
    await registry.execute("shop", {"action": "level_up"})
    assert runner.commands[-1] == ".level_up"
    await registry.execute("shop", {"action": "shop", "section": "props"})
    assert runner.commands[-1] == ".shop props"
    await registry.execute("shop", {"action": "buy_pack", "pack_id": "p1", "operation_id": "op1"})
    assert runner.commands[-1] == ".buy_pack p1 op1"

    await registry.execute("craft", {"action": "station", "prop_id": "bench1"})
    assert runner.commands[-1] == ".craft @prop:bench1"
    await registry.execute("craft", {"action": "preview", "recipe_id": "r1"})
    assert runner.commands[-1] == ".craft_preview r1"
    await registry.execute(
        "craft",
        {"action": "make", "recipe_id": "r1", "stacks": ["@card:i1:2", "i2:1"]},
    )
    assert runner.commands[-1] == ".craft_make r1 i1:2 i2:1"


@pytest.mark.asyncio
async def test_edit_sign_refresh_and_run_command_guard():
    runner, registry = make_runner()
    output = await registry.execute("edit_sign", {"prop_id": "@prop:sign1", "text": "Hello"})
    assert "Updated sign" in output
    assert runner.http_actions.calls == [("room1", "sign1", "Hello")]

    await registry.execute("refresh", {"full": True})
    assert runner.snapshot_requests == [True]
    assert runner.profile_refreshes == 1

    blocked = await registry.execute("run_command", {"command": "\\gm give bops 100"})
    assert "not allowed" in blocked
    await registry.execute("run_command", {"command": "look"})
    assert runner.commands[-1] == ".look"


@pytest.mark.asyncio
async def test_list_commands_filters_catalog():
    runner, registry = make_runner()
    runner.state.command_catalog = [
        {"name": "look", "summary": "Look around", "usage": ".look [target]"},
        {"name": "paint", "summary": "Paint a wall", "usage": ".paint <color>"},
    ]
    output = await registry.execute("list_commands", {"filter": "paint"})
    assert ".paint <color>" in output
    assert ".look" not in output
