from __future__ import annotations

from tinyrooms_automata.client.protocol import CommandResult
from tinyrooms_automata.client.state import WorldState


def make_state() -> WorldState:
    ws = WorldState(bot_username="pip_bot")
    ws.apply_user({"id": "u1", "username": "pip_bot", "counters": {"energy": 10, "max_energy": 20}})
    ws.apply_snapshot(
        {
            "id": "room1",
            "label": "Test Room",
            "props": [],
            "occupants": [],
            "npcs": [],
            "room_cards": [],
            "inventory": [],
            "chat_history": [],
        }
    )
    return ws


def result(**kwargs) -> CommandResult:
    data = {
        "request_id": "r1",
        "ok": True,
        "code": None,
        "message": "ok",
        "payload": {},
        "events": [],
    }
    data.update(kwargs)
    return CommandResult.from_envelope(data)


def test_user_and_inventory_payloads():
    ws = make_state()
    ws.apply_result(
        result(
            payload={
                "user": {
                    "id": "u1",
                    "username": "pip_bot",
                    "counters": {"energy": 15, "max_energy": 20},
                    "level": 4,
                    "bops": 99,
                },
                "inventory": [
                    {
                        "stack_id": "i1",
                        "quantity": 2,
                        "definition": {"id": "apple", "label": "Apple"},
                        "equipped": True,
                    }
                ],
            }
        )
    )
    assert ws.energy == 15
    assert ws.user["level"] == 4
    assert ws.user["bops"] == 99
    assert ws.inventory[0]["definition"]["label"] == "Apple"
    assert ws.inventory[0]["equipped"] is True


def test_container_payload_and_open_state():
    ws = make_state()
    ws.apply_result(
        result(
            payload={
                "container": {
                    "instance_id": "chest1",
                    "room_id": "room1",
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
            }
        )
    )
    assert ws.open_container_id == "chest1"
    assert ws.containers["chest1"]["cards"][0]["definition"]["label"] == "Gold Coin"
    assert ws.find_card("c9")["quantity"] == 4


def test_activity_dialog_tasks_journal_worlds_and_commands():
    ws = make_state()
    ws.apply_result(
        result(
            payload={
                "activity": {
                    "id": "a1",
                    "kind": "chess",
                    "title": "Chess",
                    "room_id": "room1",
                    "config": {"prop_instance_id": "chess-controller", "start_cost": 1},
                },
                "dialog": {
                    "peep_id": "npc1",
                    "peep_label": "Milo",
                    "text": "Coffee?",
                    "choices": [{"label": "Yes", "index": 0}],
                },
                "tasks": {"active": [{"id": "t1", "title": "Explore"}], "completed": []},
                "journal": {
                    "summary": {"year": 2026, "month": 12},
                    "memories": [{"memory_id": "m1", "text": "A memory"}],
                },
                "worlds": [
                    {"id": "w2", "label": "Elsewhere", "users_online": 2, "current": False}
                ],
                "commands": [{"name": "look", "summary": "Look around"}],
            }
        )
    )
    assert ws.activity["kind"] == "chess"
    assert ws.dialog["text"] == "Coffee?"
    assert ws.tasks["active"][0]["title"] == "Explore"
    assert ws.journal["memories"][0]["text"] == "A memory"
    assert ws.multiverse_worlds[0]["id"] == "w2"
    assert "w2" in ws.known_worlds
    assert ws.command_catalog[0]["name"] == "look"


def test_private_events_are_ingested():
    ws = make_state()
    ws.apply_result(
        result(
            events=[
                {
                    "type": "activity.started",
                    "activity": {"id": "a1", "kind": "chess", "title": "Chess"},
                },
                {"type": "toast", "text": "New sticker!", "tone": "success"},
                {"type": "prop.unlocked", "prop_id": "fancy-lamp"},
                {
                    "type": "dialog.updated",
                    "dialog": {"peep_id": "npc1", "peep_label": "Milo", "text": "Hi"},
                },
            ]
        )
    )
    assert ws.activity["kind"] == "chess"
    assert ws.recent_toasts[-1]["text"] == "New sticker!"
    assert "fancy-lamp" in ws.user["unlocked_props"]
    assert ws.dialog["text"] == "Hi"

    ws.apply_result(
        result(events=[{"type": "activity.closed", "activity": {"title": "Chess"}, "reason": "cancelled"}])
    )
    assert ws.activity is None


def test_failed_result_records_rejection():
    ws = make_state()
    ws.apply_result(
        result(
            ok=False,
            code="command_rejected",
            message="That way is locked.",
            events=[{"type": "visible.rejection", "code": "command_rejected", "message": "That way is locked."}],
        )
    )
    assert ws.recent_rejections[-1]["message"] == "That way is locked."
    assert ws.last_result["ok"] is False


def test_travel_payload_is_remembered():
    ws = make_state()
    ws.apply_result(
        result(
            payload={
                "travel": {
                    "url": "https://example.test/world/w2",
                    "world_id": "w2",
                    "instance_id": "inst",
                    "room_id": "entry",
                }
            }
        )
    )
    assert ws.last_travel["world_id"] == "w2"
    assert "w2" in ws.known_worlds


def test_partial_phone_payloads_merge_into_inbox():
    ws = make_state()
    ws.apply_result(
        result(
            payload={
                "phone_messages": {
                    "threads": [
                        {"thread_key": "player:u2", "peer_name": "Alice", "preview": "hi", "unread": 2}
                    ],
                    "unread": 2,
                }
            }
        )
    )
    ws.apply_result(
        result(
            payload={
                "phone_messages": {
                    "messages": [
                        {"message_id": "m1", "body": "Meet me at the cafe", "sender_name": "Alice"}
                    ],
                    "thread": {"thread_key": "player:u2"},
                }
            }
        )
    )
    assert [thread["thread_key"] for thread in ws.phone_inbox["threads"]] == ["player:u2"]
    assert ws.phone_inbox["messages"][0]["body"] == "Meet me at the cafe"
    assert ws.phone_inbox["thread_key"] == "player:u2"
    assert ws.phone_inbox["unread"] == 2


def test_partial_user_payload_keeps_other_profile_fields():
    ws = make_state()
    ws.apply_user({"level": 4, "inventory": [{"stack_id": "i1", "quantity": 1}]})
    ws.apply_result(result(payload={"user": {"bops": 9}}))
    assert ws.user["bops"] == 9
    assert ws.user["level"] == 4
    assert ws.user["inventory"][0]["stack_id"] == "i1"
    assert ws.energy == 10


def test_null_dialog_and_activity_clear_state():
    ws = make_state()
    ws.apply_result(result(payload={"dialog": {"peep_id": "n1", "text": "Hi"}}))
    ws.apply_result(result(payload={"activity": {"id": "a1", "kind": "chess"}}))
    assert ws.dialog["text"] == "Hi"
    assert ws.activity["kind"] == "chess"

    ws.apply_result(result(payload={"dialog": None, "activity": None}))
    assert ws.dialog is None
    assert ws.activity is None
