from __future__ import annotations

from tinyrooms_automata.harness.attention import AttentionFilter, PacingConfig


def filter_for(account_id: str = "u1") -> AttentionFilter:
    return AttentionFilter("pip_bot", PacingConfig(low_energy_threshold=5), account_id=account_id)


def test_self_events_by_account_id_are_ignored():
    af = filter_for("u1")
    wake, _ = af.evaluate_event(
        {"type": "chat.message", "speaker_id": "u1", "speaker_label": "Pip", "text": "hello"},
        energy=20,
        managed_bot_usernames=set(),
    )
    assert not wake


def test_presence_enter_uses_occupant_label_and_skips_managed_bots():
    af = filter_for()
    wake, reason = af.evaluate_event(
        {
            "type": "presence.enter",
            "account_id": "u2",
            "username": "alice",
            "label": "Alice the Brave",
            "occupant": {"id": "u2", "username": "alice", "label": "Alice the Brave"},
        },
        energy=20,
        managed_bot_usernames=set(),
    )
    assert wake and "Alice the Brave" in reason

    wake_bot, _ = af.evaluate_event(
        {
            "type": "presence.enter",
            "account_id": "u3",
            "username": "other_bot",
            "label": "Other Bot",
            "occupant": {"id": "u3", "username": "other_bot", "label": "Other Bot"},
        },
        energy=20,
        managed_bot_usernames={"other_bot"},
    )
    assert not wake_bot


def test_npc_bubbles_and_rejections_wake_the_llm():
    af = filter_for()
    wake, reason = af.evaluate_event(
        {
            "type": "emote.bubble",
            "source_id": "npc1",
            "source": "Milo",
            "bubble": {"kind": "expression", "text": "waves"},
        },
        energy=20,
        managed_bot_usernames=set(),
    )
    assert wake and "Milo" in reason

    wake_reject, _ = af.evaluate_event(
        {"type": "visible.rejection", "message": "That way is locked."},
        energy=20,
        managed_bot_usernames=set(),
    )
    assert wake_reject


def test_activity_state_wakes_only_for_open_activity_kind():
    af = filter_for()
    wake_match, _ = af.evaluate_event(
        {"type": "room.activity.state", "kind": "chess", "state": {"phase": "playing"}},
        energy=20,
        managed_bot_usernames=set(),
        active_activity_kind="chess",
    )
    assert wake_match

    wake_other, _ = af.evaluate_event(
        {"type": "room.activity.state", "kind": "paintball", "state": {"phase": "playing"}},
        energy=20,
        managed_bot_usernames=set(),
        active_activity_kind="chess",
    )
    assert not wake_other

    wake_none, _ = af.evaluate_event(
        {"type": "room.activity.state", "kind": "chess", "state": {"phase": "playing"}},
        energy=20,
        managed_bot_usernames=set(),
        active_activity_kind=None,
    )
    assert not wake_none


def test_activity_deltas_do_not_wake_on_every_tick():
    af = filter_for()
    wake, _ = af.evaluate_event(
        {"type": "room.activity.delta", "kind": "chess", "delta": {"from": 1, "seq": 2}},
        energy=20,
        managed_bot_usernames=set(),
        active_activity_kind="chess",
    )
    assert not wake
