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
    max_tool_steps_per_turn: int = 4
    low_energy_threshold: int = 5
    bot_to_bot_max_consecutive: int = 3
    bot_to_bot_cooldown_seconds: float = 25.0
    wake_on_arrival: bool = True
    wake_on_activity_state: bool = True
    perception_prop_limit: int = 40
    perception_card_limit: int = 25
    perception_inventory_limit: int = 25
    perception_chat_limit: int = 12
    perception_max_chars: int = 16000


class AttentionFilter:
    """Decides whether incoming game events should wake a bot's LLM."""

    def __init__(self, bot_username: str, pacing: PacingConfig, account_id: str = "") -> None:
        self.bot_username = bot_username.casefold()
        self.account_id = account_id
        self.pacing = pacing
        self.last_turn_at: float = 0.0
        self.consecutive_bot_turns: int = 0
        self.last_bot_exchange_at: float = 0.0

    def set_account_id(self, account_id: str) -> None:
        self.account_id = str(account_id or "")

    def is_self_event(self, event: dict[str, Any]) -> bool:
        ids = (
            event.get("speaker_id"),
            event.get("source_id"),
            event.get("account_id"),
            event.get("target_id"),
        )
        if self.account_id and any(str(value) == self.account_id for value in ids if value):
            return True
        speaker = str(
            event.get("speaker")
            or event.get("speaker_label")
            or event.get("username")
            or event.get("source")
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
        active_activity_kind: str | None = None,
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
            sender = event.get("sender_name") or event.get("sender") or "someone"
            return True, f"Incoming phone message from {sender}"

        if etype == "dialog.updated" and event.get("dialog"):
            return True, "NPC dialog updated"

        if etype == "visible.rejection":
            return True, f"Command rejected: {event.get('message') or 'unknown reason'}"

        if etype == "task.updated":
            return True, "Task progress updated"

        if etype == "chat.message":
            speaker = str(event.get("speaker_label") or event.get("speaker") or event.get("username") or "").casefold()
            is_other_bot = speaker in {name.casefold() for name in managed_bot_usernames}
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
            occ = event.get("occupant") or {}
            candidates = [
                str(occ.get("label") or ""),
                str(occ.get("username") or ""),
                str(event.get("label") or ""),
                str(event.get("username") or ""),
            ]
            who = next((value for value in candidates if value), "someone")
            managed = {name.casefold() for name in managed_bot_usernames}
            if any(value.casefold() in managed for value in candidates if value):
                return False, "managed bot entered"
            if energy < self.pacing.low_energy_threshold:
                return False, "low energy"
            return True, f"{who} entered the room"

        if etype == "peep.enter":
            npc = event.get("npc") or {}
            who = str(npc.get("label") or event.get("label") or event.get("peep_id") or "an NPC")
            if energy < self.pacing.low_energy_threshold:
                return False, "low energy"
            return True, f"{who} arrived"

        if etype == "emote.bubble":
            bubble = event.get("bubble") if isinstance(event.get("bubble"), dict) else {}
            text = str(bubble.get("text") or "").strip()
            if not text:
                return False, ""
            source = str(event.get("source") or "Someone")
            if energy < self.pacing.low_energy_threshold:
                return False, "low energy"
            return True, f"{source} emoted: {text[:80]}"

        if etype == "room.activity.state" and self.pacing.wake_on_activity_state:
            kind = str(event.get("kind") or "")
            if not active_activity_kind or (kind and kind != active_activity_kind):
                return False, "activity state for an activity you are not playing"
            return True, f"Activity '{kind or 'room'}' state changed"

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
