"""Local authoritative WorldState mirror for a connected Tinyrooms bot."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class WorldState:
    """Tracks room snapshot, incremental room.events, user counters, inventory, and discovered rooms."""

    bot_username: str = ""
    world_id: str = ""
    instance_id: str = ""
    room_id: str = ""
    room_label: str = ""
    room_description: str = ""
    layout_revision: int | None = None
    environment_revision: int | None = None

    exits: list[dict[str, Any]] = field(default_factory=list)
    props: list[dict[str, Any]] = field(default_factory=list)
    occupants: list[dict[str, Any]] = field(default_factory=list)
    npcs: list[dict[str, Any]] = field(default_factory=list)
    room_cards: list[dict[str, Any]] = field(default_factory=list)
    inventory: list[dict[str, Any]] = field(default_factory=list)
    quick_actions: list[dict[str, Any]] = field(default_factory=list)
    activities: list[dict[str, Any]] = field(default_factory=list)
    dialog: dict[str, Any] | None = None
    environment: dict[str, Any] = field(default_factory=dict)

    user: dict[str, Any] = field(default_factory=dict)
    counters: dict[str, Any] = field(
        default_factory=lambda: {
            "energy": 20,
            "max_energy": 20,
            "health": 20,
            "max_health": 20,
            "cleanliness": 20,
            "max_cleanliness": 20,
            "statuses": [],
            "bops": 0,
        }
    )

    chat_history: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=40))
    recent_toasts: deque[str] = field(default_factory=lambda: deque(maxlen=15))
    phone_messages: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=20))
    known_rooms: dict[str, dict[str, Any]] = field(default_factory=dict)

    def apply_user(self, user: dict[str, Any] | None) -> None:
        if not isinstance(user, dict):
            return
        self.user.update(user)
        if user.get("username"):
            self.bot_username = str(user["username"])
        counters = user.get("counters")
        if isinstance(counters, dict):
            self._merge_counters(counters)
        if "bops" in user:
            self.counters["bops"] = user["bops"]

    def _merge_counters(self, data: dict[str, Any]) -> None:
        for key in ("energy", "max_energy", "health", "max_health", "cleanliness", "max_cleanliness", "bops"):
            if key in data and data[key] is not None:
                self.counters[key] = data[key]
        if isinstance(data.get("statuses"), list):
            self.counters["statuses"] = list(data["statuses"])

    def apply_snapshot(self, room: dict[str, Any]) -> None:
        if not isinstance(room, dict):
            return
        self.room_id = str(room.get("id") or self.room_id)
        self.room_label = str(room.get("label") or room.get("name") or self.room_id)
        self.room_description = str(room.get("description") or "")
        if room.get("layout_revision") is not None:
            self.layout_revision = int(room["layout_revision"])
        if room.get("environment_revision") is not None:
            self.environment_revision = int(room["environment_revision"])

        if not room.get("exits_unchanged") and isinstance(room.get("exits"), list):
            self.exits = list(room["exits"])
        if not room.get("props_unchanged") and isinstance(room.get("props"), list):
            self.props = list(room["props"])
        if isinstance(room.get("occupants"), list):
            self.occupants = list(room["occupants"])
        if isinstance(room.get("npcs"), list):
            self.npcs = list(room["npcs"])
        if isinstance(room.get("room_cards"), list):
            self.room_cards = list(room["room_cards"])
        if isinstance(room.get("inventory"), list):
            self.inventory = list(room["inventory"])
        elif isinstance(room.get("inventory"), dict):
            stacks = room["inventory"].get("stacks") or room["inventory"].get("cards") or []
            if isinstance(stacks, list):
                self.inventory = list(stacks)
        if isinstance(room.get("quick_actions"), list):
            self.quick_actions = list(room["quick_actions"])
        if isinstance(room.get("activities"), list):
            self.activities = list(room["activities"])
        if "dialog" in room:
            self.dialog = room["dialog"] if isinstance(room["dialog"], dict) else None
        if isinstance(room.get("environment"), dict):
            self.environment = dict(room["environment"])

        if isinstance(room.get("chat_history"), list):
            self.chat_history.clear()
            for entry in room["chat_history"][-40:]:
                if isinstance(entry, dict):
                    self.chat_history.append(self._normalize_chat(entry))

        if isinstance(room.get("counters"), dict):
            self._merge_counters(room["counters"])

        if self.room_id:
            self.known_rooms[self.room_id] = {
                "label": self.room_label,
                "exits": [
                    {
                        "id": str(e.get("id") or e.get("exit_id") or ""),
                        "label": str(e.get("label") or e.get("target_label") or e.get("to_room") or ""),
                    }
                    for e in self.exits
                ],
                "last_visited": _now_iso(),
            }

    def apply_event(self, event: dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        etype = str(event.get("type") or "")

        if etype == "chat.message":
            self.chat_history.append(self._normalize_chat(event))
        elif etype == "presence.enter":
            peep = event.get("occupant") or event.get("peep") or event
            self._upsert_by_id(self.occupants, peep, id_keys=("id", "account_id", "username"))
        elif etype == "presence.leave":
            target_id = event.get("account_id") or event.get("id") or event.get("username")
            self._remove_by_id(self.occupants, target_id, id_keys=("id", "account_id", "username"))
        elif etype == "peep.enter":
            peep = event.get("npc") or event.get("peep") or event
            self._upsert_by_id(self.npcs, peep, id_keys=("id", "npc_id", "username"))
        elif etype == "peep.leave":
            target_id = event.get("npc_id") or event.get("id")
            self._remove_by_id(self.npcs, target_id, id_keys=("id", "npc_id"))
        elif etype == "counter.updated":
            self._merge_counters(event)
        elif etype == "dialog.updated":
            self.dialog = event.get("dialog") if isinstance(event.get("dialog"), dict) else None
        elif etype == "phone.message":
            self.phone_messages.append(
                {
                    "from": event.get("from_username") or event.get("sender") or event.get("from") or "unknown",
                    "text": str(event.get("text") or event.get("body") or event.get("message") or ""),
                    "at": _now_iso(),
                }
            )
        elif etype == "toast":
            msg = str(event.get("message") or "").strip()
            if msg:
                self.recent_toasts.append(msg)
        elif etype in ("room.card.added", "room.card.updated"):
            card = event.get("card") or event
            self._upsert_by_id(self.room_cards, card, id_keys=("stack_id", "id"))
        elif etype == "room.card.removed":
            cid = event.get("stack_id") or event.get("id")
            self._remove_by_id(self.room_cards, cid, id_keys=("stack_id", "id"))
        elif etype == "room.cards.reset":
            cards = event.get("cards")
            if isinstance(cards, list):
                self.room_cards = list(cards)
        elif etype in ("room.prop.updated", "room.prop.surface"):
            prop = event.get("prop")
            if isinstance(prop, dict):
                self._upsert_by_id(self.props, prop, id_keys=("instance_id", "id"))
        elif etype == "room.environment":
            env = event.get("environment")
            if isinstance(env, dict):
                self.environment.update(env)
        elif etype == "emote.bubble":
            speaker = event.get("username") or event.get("speaker") or "someone"
            text = event.get("text") or event.get("label") or event.get("emote") or "emoted"
            self.chat_history.append(
                {
                    "kind": "emote",
                    "speaker": str(speaker),
                    "text": f"*{text}*",
                    "style": "emote",
                    "at": _now_iso(),
                }
            )

    def _normalize_chat(self, entry: dict[str, Any]) -> dict[str, Any]:
        speaker = (
            entry.get("speaker")
            or entry.get("username")
            or entry.get("from_username")
            or entry.get("author")
            or ("system" if entry.get("kind") == "system" else "unknown")
        )
        return {
            "kind": str(entry.get("kind") or "chat"),
            "speaker": str(speaker),
            "speaker_id": str(entry.get("speaker_id") or entry.get("account_id") or entry.get("sender_id") or ""),
            "text": str(entry.get("text") or entry.get("message") or ""),
            "style": str(entry.get("style") or "normal"),
            "at": str(entry.get("created_at") or entry.get("timestamp") or _now_iso()),
        }

    @staticmethod
    def _upsert_by_id(items: list[dict[str, Any]], obj: dict[str, Any], id_keys: tuple[str, ...]) -> None:
        if not isinstance(obj, dict):
            return
        key_val = next((obj.get(k) for k in id_keys if obj.get(k) is not None), None)
        if key_val is None:
            return
        for idx, existing in enumerate(items):
            existing_val = next((existing.get(k) for k in id_keys if existing.get(k) is not None), None)
            if existing_val == key_val:
                items[idx] = {**existing, **obj}
                return
        items.append(dict(obj))

    @staticmethod
    def _remove_by_id(items: list[dict[str, Any]], key_val: Any, id_keys: tuple[str, ...]) -> None:
        if key_val is None:
            return
        items[:] = [
            item
            for item in items
            if next((item.get(k) for k in id_keys if item.get(k) is not None), None) != key_val
        ]

    @property
    def energy(self) -> int:
        try:
            return int(self.counters.get("energy", 0))
        except (TypeError, ValueError):
            return 0

    def other_occupants(self) -> list[dict[str, Any]]:
        me = self.bot_username.casefold()
        result = []
        for occ in self.occupants:
            uname = str(occ.get("username") or occ.get("display_name") or "").casefold()
            if uname and uname != me:
                result.append(occ)
        return result

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "world_id": self.world_id,
            "instance_id": self.instance_id,
            "room_id": self.room_id,
            "room_label": self.room_label,
            "room_description": self.room_description,
            "counters": dict(self.counters),
            "occupants": [
                {
                    "id": o.get("id") or o.get("account_id"),
                    "username": o.get("username") or o.get("display_name") or "?",
                    "title": o.get("title") or "",
                }
                for o in self.occupants
            ],
            "npcs": [
                {
                    "id": n.get("id") or n.get("npc_id"),
                    "name": n.get("name") or n.get("label") or n.get("username") or "?",
                }
                for n in self.npcs
            ],
            "exits": [
                {
                    "id": e.get("id") or e.get("exit_id"),
                    "label": e.get("label") or e.get("target_label") or e.get("to_room") or "",
                    "locked": bool(e.get("locked", False)),
                }
                for e in self.exits
            ],
            "props_count": len(self.props),
            "room_cards_count": len(self.room_cards),
            "inventory_count": len(self.inventory),
            "recent_chat": list(self.chat_history)[-15:],
            "known_rooms_count": len(self.known_rooms),
        }

    def render_perception_digest(self) -> str:
        """Render a compact, handle-accurate Markdown digest for the LLM."""
        lines: list[str] = []
        lines.append(f"## Current Room: {self.room_label or self.room_id or '(unknown)'} (`{self.room_id}`)")
        if self.room_description:
            lines.append(self.room_description.strip())

        c = self.counters
        statuses = ", ".join(str(s) for s in c.get("statuses", [])) or "none"
        lines.append(
            f"**My Stats ({self.bot_username})**: "
            f"Energy {c.get('energy', '?')}/{c.get('max_energy', '?')} | "
            f"Health {c.get('health', '?')}/{c.get('max_health', '?')} | "
            f"Cleanliness {c.get('cleanliness', '?')}/{c.get('max_cleanliness', '?')} | "
            f"Bops: {c.get('bops', 0)} | Statuses: {statuses}"
        )

        # Occupants
        others = self.other_occupants()
        if others:
            occ_str = ", ".join(
                f"@{o.get('username') or o.get('display_name') or '?'}"
                + (f" ({o['title']})" if o.get("title") else "")
                for o in others
            )
            lines.append(f"**Players here**: {occ_str}")
        else:
            lines.append("**Players here**: (only you)")

        # NPCs
        if self.npcs:
            npc_str = ", ".join(
                f"{n.get('name') or n.get('label') or n.get('username') or '?'} (`@peep:{n.get('id') or n.get('npc_id')}`)"
                for n in self.npcs
            )
            lines.append(f"**NPCs here**: {npc_str}")

        # Exits
        if self.exits:
            exit_parts = []
            for ex in self.exits:
                eid = ex.get("id") or ex.get("exit_id") or ""
                lbl = ex.get("label") or ex.get("target_label") or ex.get("to_room") or eid
                lock = " [LOCKED]" if ex.get("locked") else ""
                exit_parts.append(f"{lbl} (`@way:{eid}`){lock}")
            lines.append("**Exits**: " + ", ".join(exit_parts))

        # Notable props (cap to keep prompt compact)
        if self.props:
            prop_parts = []
            for p in self.props[:20]:
                pid = p.get("instance_id") or p.get("id") or ""
                lbl = p.get("label") or p.get("name") or p.get("prop_id") or pid
                prop_parts.append(f"{lbl} (`@prop:{pid}`)")
            suffix = f" (+{len(self.props) - 20} more)" if len(self.props) > 20 else ""
            lines.append("**Props**: " + ", ".join(prop_parts) + suffix)

        # Floor cards
        if self.room_cards:
            card_parts = []
            for card in self.room_cards[:15]:
                cid = card.get("stack_id") or card.get("id") or ""
                lbl = card.get("label") or card.get("name") or card.get("card_id") or cid
                qty = card.get("quantity") or card.get("count") or 1
                card_parts.append(f"{lbl} x{qty} (`@card:{cid}`)")
            lines.append("**Cards on floor**: " + ", ".join(card_parts))

        # Inventory
        if self.inventory:
            inv_parts = []
            for card in self.inventory[:15]:
                cid = card.get("stack_id") or card.get("id") or ""
                lbl = card.get("label") or card.get("name") or card.get("card_id") or cid
                qty = card.get("quantity") or card.get("count") or 1
                inv_parts.append(f"{lbl} x{qty} (`@card:{cid}`)")
            lines.append("**My Inventory**: " + ", ".join(inv_parts))

        # Active NPC dialog
        if self.dialog:
            speaker = self.dialog.get("speaker") or self.dialog.get("npc_name") or "NPC"
            text = self.dialog.get("text") or self.dialog.get("body") or ""
            choices = self.dialog.get("choices") or self.dialog.get("options") or []
            lines.append(f"**Active Dialog with {speaker}**: {text}")
            for idx, ch in enumerate(choices):
                ch_label = ch.get("label") or ch.get("text") if isinstance(ch, dict) else str(ch)
                lines.append(f"  [{idx}] {ch_label}")

        # Recent chat
        if self.chat_history:
            lines.append("**Recent Room Chat**:")
            for msg in list(self.chat_history)[-12:]:
                style = msg.get("style", "normal")
                prefix = "(thinking) " if style == "think" else ("(shouting) " if style == "shout" else "")
                lines.append(f"  - {msg.get('speaker', '?')}: {prefix}{msg.get('text', '')}")

        # Recent phone messages
        if self.phone_messages:
            lines.append("**Recent Phone Messages**:")
            for pm in list(self.phone_messages)[-5:]:
                lines.append(f"  - From @{pm['from']}: {pm['text']}")

        # Recent toasts
        if self.recent_toasts:
            lines.append("**Recent Notices**: " + " | ".join(list(self.recent_toasts)[-4:]))

        return "\n".join(lines)
