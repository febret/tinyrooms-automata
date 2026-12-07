from tinyrooms_automata.harness.attention import AttentionFilter, PacingConfig


def test_bot_to_bot_loop_guard_and_energy_guard():
    pacing = PacingConfig(
        low_energy_threshold=5,
        bot_to_bot_max_consecutive=2,
        bot_to_bot_cooldown_seconds=30.0,
    )
    af = AttentionFilter("bot_a", pacing)
    managed = {"bot_a", "bot_b"}

    # Ignore self chat
    wake, _ = af.evaluate_event({"type": "chat.message", "speaker": "bot_a", "text": "hi"}, energy=20, managed_bot_usernames=managed, now=100.0)
    assert not wake

    # First two bot-to-bot messages wake
    wake1, _ = af.evaluate_event({"type": "chat.message", "speaker": "bot_b", "text": "hi 1"}, energy=20, managed_bot_usernames=managed, now=101.0)
    wake2, _ = af.evaluate_event({"type": "chat.message", "speaker": "bot_b", "text": "hi 2"}, energy=20, managed_bot_usernames=managed, now=102.0)
    assert wake1 and wake2

    # Third consecutive bot message within cooldown is suppressed
    wake3, reason3 = af.evaluate_event({"type": "chat.message", "speaker": "bot_b", "text": "hi 3"}, energy=20, managed_bot_usernames=managed, now=105.0)
    assert not wake3
    assert "cooldown" in reason3

    # Human message resets consecutive bot counter
    wake_human, _ = af.evaluate_event({"type": "chat.message", "speaker": "alice", "text": "hello"}, energy=20, managed_bot_usernames=managed, now=106.0)
    assert wake_human
    assert af.consecutive_bot_turns == 0

    # Low energy suppresses non-mention chat, but allows direct mention
    wake_low, _ = af.evaluate_event({"type": "chat.message", "speaker": "alice", "text": "general chat"}, energy=3, managed_bot_usernames=managed, now=110.0)
    assert not wake_low
    wake_mention, _ = af.evaluate_event({"type": "chat.message", "speaker": "alice", "text": "hey @bot_a!"}, energy=3, managed_bot_usernames=managed, now=111.0)
    assert wake_mention
