from __future__ import annotations

import copy

from tinyrooms_automata.client.protocol import CommandResult
from tinyrooms_automata.client.state import WorldState, snapshot_refresh_for_event


def base_user() -> dict:
    return {
        "id": "u1",
        "username": "pip_bot",
        "level": 3,
        "level_label": "Explorer",
        "kudos": 120,
        "bops": 45,
        "counters": {
            "energy": 18,
            "max_energy": 20,
            "health": 20,
            "max_health": 50,
            "cleanliness": 30,
            "max_cleanliness": 100,
            "statuses": ["tired"],
            "stats": {},
            "decals": [],
        },
        "statuses": ["tired"],
        "status_definitions": {"tired": {"label": "Tired", "description": "Low energy"}},
        "skills": [{"index": 0, "rank": "A", "unlocked": True, "stack_id": "i1"}],
        "friends": {"friends": ["@bob"], "incoming": [], "outgoing": []},
        "tasks": {
            "active": [
                {
                    "id": "t1",
                    "title": "Welcome to Tinyrooms",
                    "description": "Explore the world.",
                    "status": "active",
                    "steps": [
                        {"step_id": "s1", "title": "Visit a room", "amount": 1, "progress": 0, "complete": False}
                    ],
                }
            ],
            "completed": [],
        },
        "journal": {
            "summary": {"year": 2026, "month": 12, "memory_count": 1},
            "memories": [{"memory_id": "m1", "text": "Arrived in town."}],
        },
        "inventory": [],
        "unlocked_props": [],
        "powers": [],
    }


def base_snapshot() -> dict:
    return {
        "id": "town-square",
        "label": "Downtown",
        "description": "Bakery air, central hub.",
        "board": {
            "type": "diorama",
            "design": "cobble",
            "design_options": {},
            "image_url": "/x.png",
            "image_style": "flat",
            "palette": ["#fff"],
            "sprites_enabled": False,
            "sprite_scale": 1,
        },
        "activities": {
            "chess": {
                "kind": "chess",
                "controller": "chess-controller",
                "capabilities": {"reset": True},
                "state": {"seq": 3, "phase": "playing", "participants": [{"id": "u1", "label": "pip_bot"}]},
            }
        },
        "metadata": {"note": "Fresh bread."},
        "environment": {
            "lighting": "dusk",
            "lighting_preset": {"name": "dusk", "dark": True},
            "hidden_props": {},
            "disabled_exits": {},
        },
        "environment_revision": 4,
        "layout_revision": 7,
        "grid": [0, 0, 0],
        "minimap": {
            "position": [0, 0, 0],
            "radius": 2,
            "rooms": [{"id": "cafe", "label": "Cafe", "position": [1, 0, 0]}],
        },
        "exits": [
            {
                "id": "east",
                "label": "Harbour",
                "target_room_id": "town-sea",
                "target_world_id": None,
                "direction": "east",
                "locked": False,
                "requires_card_id": None,
                "transition": "door",
            }
        ],
        "props": [
            {
                "id": "chest1",
                "prop_id": "wooden-chest",
                "label": "Wooden Chest",
                "description": "A sturdy chest.",
                "behavior": "container",
                "render_kind": "model",
                "position": [10, 20, 0],
                "quick_actions": [
                    {"label": "Open", "command": ".open @prop:chest1"},
                    {"label": "Edit sign", "command": ".sign chest1"},
                ],
                "state": "closed",
                "active_state": "closed",
                "light": None,
            },
            {
                "id": "lamp1",
                "prop_id": "lamp",
                "label": "Brass Lamp",
                "description": "Warm light.",
                "behavior": "",
                "render_kind": "model",
                "quick_actions": [{"label": "Toggle light", "command": ".toggle @prop:lamp1"}],
                "light": {"kind": "point", "on": True, "color": "#f80"},
            },
        ],
        "occupants": [
            {
                "id": "u1",
                "username": "pip_bot",
                "label": "Pip",
                "kind": "user",
                "powers": [],
                "statuses": ["tired"],
                "counters": {"energy": 18, "max_energy": 20},
                "quick_actions": [],
            },
            {
                "id": "u2",
                "username": "alice",
                "label": "Alice the Brave",
                "kind": "user",
                "powers": [],
                "statuses": [],
                "counters": {"energy": 10, "max_energy": 20},
                "quick_actions": [{"label": "Add Friend", "command": ".friend add @peep:u2"}],
                "vibes": {"toward": {"value": 3, "label": "Friendly"}},
            },
        ],
        "npcs": [
            {
                "id": "npc_milo",
                "kind": "npc",
                "label": "Milo",
                "description": "A friendly barista.",
                "tags": ["barista"],
                "quick_actions": [{"label": "Talk", "command": ".talk @peep:npc_milo"}],
                "room_id": "town-square",
                "sprite": {"position": [5, 5]},
            }
        ],
        "room_cards": [
            {
                "stack_id": "c1",
                "quantity": 2,
                "pinned": False,
                "definition": {
                    "id": "coffee",
                    "label": "Coffee Bean",
                    "type": "food",
                    "rarity": "common",
                    "effect": "energy",
                    "amount": 2,
                    "tags": ["food"],
                    "description": "A warm bean.",
                },
                "quick_actions": [{"label": "Pick up 1", "command": ".pickup @card:c1 1"}],
                "position": [50, 50, 0],
            }
        ],
        "chat_history": [
            {"speaker_id": "u2", "speaker_label": "Alice the Brave", "style": "normal", "text": "Hey Pip!"},
            {"speaker_id": "u2", "speaker_label": "Alice the Brave", "style": "thinking", "text": "What a place."},
        ],
        "inventory": [
            {
                "stack_id": "i1",
                "quantity": 3,
                "pinned": False,
                "definition": {
                    "id": "soap",
                    "label": "Soap",
                    "type": "item",
                    "effect": "cleanliness",
                    "amount": 10,
                    "tags": ["hygiene"],
                },
                "quick_actions": [{"label": "Drop", "command": ".drop @card:i1 1"}],
                "scope": "world",
                "world_id": "w1",
                "equipped": True,
            }
        ],
        "editable": False,
        "can_edit_room": False,
        "dialog": {
            "peep_id": "npc_milo",
            "peep_label": "Milo",
            "node_id": "n1",
            "revision": 2,
            "text": "Coffee?",
            "choices": [
                {"label": "Yes please", "index": 0, "action_id": "a1", "disabled": False},
                {"label": "I have no Bops", "index": 1, "action_id": "a2", "disabled": True},
            ],
        },
        "quick_actions": [{"label": "Reset Chess", "command": ".act reset @prop:chess-controller"}],
    }


def fresh_state() -> WorldState:
    ws = WorldState(bot_username="pip_bot")
    ws.apply_user(base_user())
    ws.apply_snapshot(base_snapshot())
    return ws


def test_full_snapshot_renders_complete_perception():
    ws = fresh_state()
    digest = ws.render_perception_digest()

    assert "Downtown" in digest
    assert "Fresh bread." in digest
    assert "lighting: dusk" in digest
    assert "Cafe (`cafe`)" in digest
    assert "Energy 18/20" in digest
    assert "Tired (tired)" in digest
    assert "level 3" in digest
    assert "Chess" in digest and "@prop:chess-controller" in digest
    assert "Alice the Brave" in digest and "@peep:u2" in digest
    assert "Friendly (+3)" in digest
    assert "Milo" in digest and "barista" in digest
    assert "Harbour" in digest and "@way:east" in digest and "town-sea" in digest
    assert "Wooden Chest" in digest and "[container" in digest
    assert ".open @prop:chest1" in digest
    assert "Brass Lamp" in digest and "light on" in digest
    assert "Coffee Bean" in digest and "@card:c1" in digest and "x2" in digest
    assert "Soap" in digest and "[EQUIPPED]" in digest
    assert "Coffee?" in digest and "[0] Yes please" in digest
    assert "I have no Bops [unavailable]" in digest
    assert "Welcome to Tinyrooms" in digest
    assert "Arrived in town." in digest
    assert "@bob" in digest
    assert "Alice the Brave: (thinking) What a place." in digest


def test_snapshot_records_known_rooms_with_exit_targets():
    ws = fresh_state()
    assert ws.room_id == "town-square"
    known = ws.known_rooms["town-square"]
    assert known["label"] == "Downtown"
    assert known["exits"][0]["target_room_id"] == "town-sea"
    assert known["props"][0]["behavior"] == "container"
    assert known["activities"] == ["chess"]


def test_new_room_without_layout_sections_does_not_leak_previous_room():
    ws = fresh_state()
    ws.apply_snapshot({"id": "other-room", "label": "Other Room"})
    assert ws.room_id == "other-room"
    assert ws.props == []
    assert ws.exits == []
    assert ws.activities == {}
    assert ws.environment == {}
    assert ws.grid is None
    assert ws.dialog is None


def test_activity_is_cleared_when_moving_rooms():
    ws = fresh_state()
    ws.apply_result(
        CommandResult.from_envelope(
            {
                "ok": True,
                "payload": {},
                "events": [
                    {
                        "type": "activity.started",
                        "activity": {"id": "a1", "kind": "chess", "title": "Chess", "room_id": "town-square"},
                    }
                ],
            }
        )
    )
    assert ws.activity is not None
    ws.apply_snapshot({"id": "town-sea", "label": "The Sea"})
    assert ws.activity is None


def test_props_unchanged_keeps_cached_layout():
    ws = fresh_state()
    original_props = copy.deepcopy(ws.props)
    ws.apply_snapshot(
        {
            "id": "town-square",
            "label": "Downtown",
            "props_unchanged": True,
            "exits_unchanged": True,
            "occupants": [],
            "npcs": [],
            "room_cards": [],
            "inventory": [],
            "chat_history": [],
        }
    )
    assert ws.props == original_props
    assert ws.exits[0]["id"] == "east"


def test_room_card_events():
    ws = fresh_state()
    ws.apply_event(
        {
            "type": "room.card.added",
            "room_id": "town-square",
            "stack": {
                "stack_id": "c2",
                "quantity": 1,
                "definition": {"id": "apple", "label": "Apple"},
                "position": [1, 2, 0],
            },
        }
    )
    assert ws.find_card("c2")["definition"]["label"] == "Apple"
    ws.apply_event({"type": "room.card.updated", "room_id": "town-square", "stack_id": "c2", "quantity": 3})
    assert ws.find_card("c2")["quantity"] == 3
    ws.apply_event({"type": "room.card.removed", "room_id": "town-square", "stack_id": "c2"})
    assert ws.find_card("c2") is None


def test_activity_delta_requires_sequence_match():
    ws = fresh_state()
    ws.apply_event(
        {
            "type": "room.activity.delta",
            "room_id": "town-square",
            "kind": "chess",
            "delta": {"from": 999, "seq": 1000, "phase": "ended"},
        }
    )
    assert ws.activities["chess"]["state"]["phase"] == "playing"
    ws.apply_event(
        {
            "type": "room.activity.delta",
            "room_id": "town-square",
            "kind": "chess",
            "delta": {"from": 3, "seq": 4, "phase": "ended", "scoreboard": [{"id": "u1", "score": 9}]},
        }
    )
    assert ws.activities["chess"]["state"]["phase"] == "ended"
    assert ws.activities["chess"]["state"]["seq"] == 4


def test_environment_and_surface_revision_gating():
    ws = fresh_state()
    ws.apply_event(
        {
            "type": "room.environment",
            "room_id": "town-square",
            "revision": 3,
            "environment": {"lighting": "day"},
        }
    )
    assert ws.environment.get("lighting") == "dusk"
    ws.apply_event(
        {
            "type": "room.environment",
            "room_id": "town-square",
            "revision": 5,
            "environment": {"lighting": "day", "lighting_preset": {"name": "day", "dark": False}},
        }
    )
    assert ws.environment.get("lighting") == "day"
    assert ws.board["dark"] is False

    ws.props[0]["surface"] = {"kind": "sign", "content": {"text": "old"}, "revision": 2}
    ws.apply_event(
        {
            "type": "room.prop.surface",
            "room_id": "town-square",
            "prop_id": "chest1",
            "surface": {"kind": "sign", "content": {"text": "older"}, "revision": 1},
        }
    )
    assert ws.find_prop("chest1")["surface"]["content"]["text"] == "old"
    ws.apply_event(
        {
            "type": "room.prop.surface",
            "room_id": "town-square",
            "prop_id": "chest1",
            "surface": {"kind": "sign", "content": {"text": "new"}, "revision": 3},
        }
    )
    assert ws.find_prop("chest1")["surface"]["content"]["text"] == "new"


def test_presence_title_audio_and_counters():
    ws = fresh_state()
    ws.apply_event(
        {
            "type": "presence.enter",
            "room_id": "town-square",
            "account_id": "u3",
            "username": "carol",
            "label": "Carol",
            "occupant": {"id": "u3", "username": "carol", "label": "Carol"},
        }
    )
    assert ws.find_peep("u3")["label"] == "Carol"
    ws.apply_event(
        {"type": "presence.title", "room_id": "town-square", "account_id": "u3", "label": "Carol the Bold"}
    )
    assert ws.find_peep("u3")["label"] == "Carol the Bold"
    ws.apply_event(
        {"type": "presence.audio", "room_id": "town-square", "account_id": "u3", "enabled": True}
    )
    assert ws.find_peep("u3")["audio_enabled"] is True
    ws.apply_event(
        {
            "type": "counter.updated",
            "room_id": "town-square",
            "target_id": "u3",
            "energy": 7,
            "max_energy": 20,
            "statuses": ["tired"],
        }
    )
    assert ws.find_peep("u3")["counters"]["energy"] == 7
    ws.apply_event(
        {"type": "counter.updated", "room_id": "town-square", "target_id": "u1", "energy": 9}
    )
    assert ws.energy == 9
    ws.apply_event({"type": "presence.leave", "room_id": "town-square", "account_id": "u3", "username": "carol"})
    assert ws.find_peep("u3") is None


def test_chat_emote_phone_toast_action_and_rejection():
    ws = fresh_state()
    ws.apply_event(
        {"type": "chat.message", "room_id": "town-square", "speaker_label": "Alice", "text": "hi", "style": "spiky"}
    )
    assert ws.chat_history[-1]["style"] == "spiky"
    ws.apply_event(
        {
            "type": "emote.bubble",
            "room_id": "town-square",
            "source_id": "npc_milo",
            "source": "Milo",
            "bubble": {"kind": "expression", "text": "waves"},
        }
    )
    assert ws.chat_history[-1]["kind"] == "emote"
    ws.apply_event(
        {
            "type": "phone.message",
            "thread_key": "player:u2",
            "sender_name": "Alice",
            "body": "Meet me at the cafe",
            "preview": "Meet me",
            "unread": 2,
        }
    )
    assert ws.phone_inbox["unread"] == 2
    assert ws.phone_feed[-1]["text"] == "Meet me at the cafe"
    ws.apply_event({"type": "toast", "text": "You got a sticker!", "tone": "success"})
    assert ws.recent_toasts[-1]["text"] == "You got a sticker!"
    ws.apply_event({"type": "action.log", "text": "You pet Milo.", "source": "pip_bot"})
    assert ws.recent_actions[-1]["text"] == "You pet Milo."
    ws.apply_event({"type": "visible.rejection", "code": "x", "message": "That way is locked."})
    assert ws.recent_rejections[-1]["message"] == "That way is locked."


def test_layout_update_merges_props_and_board():
    ws = fresh_state()
    ws.apply_event(
        {
            "type": "room.layout.updated",
            "room_id": "town-square",
            "revision": 8,
            "props": [
                {
                    "id": "chest1",
                    "prop_id": "wooden-chest",
                    "label": "Renamed Chest",
                    "description": "New desc",
                    "position": [10, 20, 0],
                }
            ],
            "environment": {"palette": ["#000"], "board_image_style": "toon", "board_image": "new.png"},
        }
    )
    prop = ws.find_prop("chest1")
    assert prop["label"] == "Renamed Chest"
    assert prop["behavior"] == "container"
    assert prop["quick_actions"][0]["command"] == ".open @prop:chest1"
    assert ws.board["palette"] == ["#000"]
    assert ws.board["image_style"] == "toon"
    assert ws.board["image_name"] == "new.png"


def test_unknown_events_are_bounded_and_refresh_hints():
    ws = fresh_state()
    for index in range(30):
        ws.apply_event({"type": f"mod.custom.{index}", "room_id": "town-square"})
    assert len(ws.unknown_events) == 20

    assert snapshot_refresh_for_event({"type": "world.reloaded"}) == "full"
    assert snapshot_refresh_for_event({"type": "room.refresh"}) == "gated"
    assert snapshot_refresh_for_event({"type": "room.environment"}) == "gated"
    assert snapshot_refresh_for_event({"type": "presence.enter", "occupant": {"id": "u2"}}) == "none"
    assert snapshot_refresh_for_event({"type": "presence.enter"}) == "gated"
    assert snapshot_refresh_for_event({"type": "chat.message"}) == "none"


def test_unknown_snapshot_fields_are_preserved():
    ws = fresh_state()
    snapshot = base_snapshot()
    snapshot["future_section"] = {"mode": "beta"}
    snapshot["props"][0]["future_flag"] = True
    ws.apply_snapshot(snapshot)
    assert ws.room["future_section"] == {"mode": "beta"}
    assert ws.props[0]["future_flag"] is True
