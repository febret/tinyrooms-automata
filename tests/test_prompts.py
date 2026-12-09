from __future__ import annotations

from tinyrooms_automata.llm.prompts import build_system_prompt, build_turn_user_message


def test_system_prompt_lists_tools_and_turn_guidance():
    prompt = build_system_prompt(
        skill_text="# Skill\nUse handles.",
        soul_text="# Soul\nBe nice.",
        memory_text="# Memory\n- met Alice",
        tool_names=["say", "look", "activity"],
    )
    assert "`say`" in prompt
    assert "`activity`" in prompt
    assert "perception digest" in prompt.lower()
    assert "met Alice" in prompt


def test_turn_message_uses_real_event_fields():
    message = build_turn_user_message(
        perception_digest="## Current Room: Lobby (`lobby`)",
        trigger_reason="Room chat from alice",
        recent_events=[
            {"type": "chat.message", "speaker_label": "Alice", "style": "thinking", "text": "Hmm"},
            {
                "type": "presence.enter",
                "label": "Alice the Brave",
                "occupant": {"id": "u2", "username": "alice", "label": "Alice the Brave"},
            },
            {"type": "toast", "text": "New sticker!"},
            {"type": "room.activity.state", "kind": "chess", "state": {"phase": "playing"}},
        ],
    )
    assert "Alice: (thinking) Hmm" in message
    assert "Alice the Brave entered the room" in message
    assert "New sticker!" in message
    assert "'chess'" in message
    assert "lobby" in message
