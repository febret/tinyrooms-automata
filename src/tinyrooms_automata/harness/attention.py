"""Attention filter: event batching, energy guard, and bot-to-bot loop prevention."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any


@dataclass(slots=True)
class PacingConfig:
    debounce_seconds: float = 2.0
    min_turn_interval_seconds: float = 4.0
    heartbeat_seconds: float = 75.0
    max_tool_steps_per_turn: int = 3
    low_energy_threshold: int = 5
    bot_to_bot_max_consecutive: int = 3
    bot_to_bot_cooldown_seconds: float = 25.0


class AttentionFilter:
    """Decides whether incoming game events should wake a bot's LLM."""

    def __init__(self, bot_username: str, pacing: PacingConfig) -> None:
        self.bot_username = bot_username.casefold()
        self.pacing = pacing
        self.last_turn_at: float = 0.0
        self.consecutive_bot_turns: int = 0
        self.last_bot_exchange_at: float = 0.0

    def is_self_event(self, event: dict[str, Any]) -> bool:
        speaker = str(
            event.get("speaker")
            or event.get("username")
            or event.get("from_username")
            or (event.get("occupant") or {}).get("username", "")
        ).casefold()
        return bool(speaker and speaker == self.bot_username)

    def is_direct_mention(self, event: dict[str, Any]) -> bool:
        text = str(event.get("text") or event.get("message") or "").casefold()
        if not text or not self.bot_username:
            return False
        return f"@{self.bot_username}" in text or self.bot_username in text

    def evaluate_event(
        self,
        event: dict[str, Any],
        *,
        energy: int,
        managed_bot_usernames: set[str],
        now: float | None = None,
    ) -> tuple[bool, str]:
        """Return (should_wake, reason) for a single incoming Tinyrooms event."""
        ts = time.monotonic() if now is None else now
        etype = str(event.get("type") or "")

        if etype == "manual.wake":
            return True, str(event.get("hint") or "Manual wake")

        if self.is_self_event(event):
            return False, ""

        if etype == "phone.message":
            self.consecutive_bot_turns = 0
            return True, "Incoming phone message"

        if etype == "dialog.updated" and event.get("dialog"):
            return True, "NPC dialog updated"

        if etype == "chat.message":
            speaker = str(event.get("speaker") or event.get("username") or "").casefold()
            is_other_bot = speaker in managed_bot_usernames
            mentioned = self.is_direct_mention(event)

            if is_other_bot:
                if self.consecutive_bot_turns >= self.pacing.bot_to_bot_max_consecutive:
                    if (ts - self.last_bot_exchange_at) < self.pacing.bot_to_bot_cooldown_seconds:
                        return False, "bot-to-bot cooldown"
                    self.consecutive_bot_turns = 0
                self.consecutive_bot_turns += 1
                self.last_bot_exchange_at = ts
            else:
                self.consecutive_bot_turns = 0

            if energy < self.pacing.low_energy_threshold and not mentioned:
                return False, "low energy (non-mention)"

            return True, f"Mentioned by {speaker}" if mentioned else f"Room chat from {speaker}"

        if etype == "presence.enter":
            if energy < self.pacing.low_energy_threshold:
                return False, "low energy"
            occ = event.get("occupant") or event
            who = str(occ.get("username") or occ.get("display_name") or "someone")
            if who.casefold() in managed_bot_usernames:
                return False, "managed bot entered"
            return True, f"@{who} entered the room"

        return False, ""

    def should_heartbeat(self, *, energy: int, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else now
        if self.pacing.heartbeat_seconds <= 0:
            return False
        if energy < self.pacing.low_energy_threshold:
            return False
        return (ts - self.last_turn_at) >= self.pacing.heartbeat_seconds

    def record_turn(self, now: float | None = None) -> None:
        self.last_turn_at = time.monotonic() if now is None else now
