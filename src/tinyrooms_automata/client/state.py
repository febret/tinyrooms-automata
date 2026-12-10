"""Local authoritative WorldState mirror for a connected Tinyrooms bot.

The mirror follows the WebSocket v1 contract implemented by ``tinyrooms-noon``:
a full ``room.snapshot`` on entry, incremental ``room.event`` broadcasts, and
private ``result`` envelopes carrying command payloads and events. Every field
exposed by the server is retained so bots can perceive room contents fully and
act on exact handles.
"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .protocol import CommandResult

MAX_CHAT = 50
MAX_TOASTS = 15
MAX_ACTIONS = 15
MAX_REJECTIONS = 10
MAX_CUTSCENES = 5
MAX_EFFECTS = 10
MAX_UNKNOWN = 20


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _event_type(event: Any) -> str:
    return str(event.get("type") or "") if isinstance(event, dict) else ""


ACTIVITY_DELTA_KEYS = ("phase", "round", "phase_ends_at", "seconds_left", "status", "scoreboard")


def _activity_delta(raw: Any) -> dict[str, Any] | None:
    """Validate a revisioned ``room.activity.delta`` payload."""

    if not isinstance(raw, dict):
        return None
    if not isinstance(raw.get("from"), (int, float)) or not isinstance(raw.get("seq"), (int, float)):
        return None
    delta = dict(raw)
    delta["from"] = int(raw["from"])
    delta["seq"] = int(raw["seq"])
    return delta


def _apply_activity_delta(state: Any, delta: dict[str, Any]) -> Any:
    """Merge a revisioned activity delta into cached activity state."""

    if not isinstance(state, dict):
        return state
    try:
        if int(state.get("seq", -1)) != int(delta.get("from", -2)):
            return state
    except (TypeError, ValueError):
        return state
    merged = dict(state)
    merged["seq"] = int(delta.get("seq", 0))
    if "t" in delta:
        merged["t"] = delta["t"]
    for key in ACTIVITY_DELTA_KEYS:
        if key in delta:
            merged[key] = delta[key]
    if "participants" in delta or "participants_remove" in delta:
        merged["participants"] = _merge_delta_list(
            state.get("participants"), delta.get("participants"), delta.get("participants_remove")
        )
    if "projectiles_add" in delta or "projectiles_remove" in delta:
        merged["projectiles"] = _merge_delta_add_remove(
            state.get("projectiles"), delta.get("projectiles_add"), delta.get("projectiles_remove")
        )
    if "splats_add" in delta:
        splats = list(state.get("splats") or [])
        splats.extend(entry for entry in delta.get("splats_add") or [] if isinstance(entry, dict))
        merged["splats"] = splats[-80:]
    return merged


def _merge_delta_list(current: Any, updates: Any, removed: Any) -> list[dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    for entry in current or []:
        if isinstance(entry, dict) and entry.get("id") is not None:
            entries[str(entry["id"])] = dict(entry)
    for removed_id in removed or []:
        entries.pop(str(removed_id), None)
    for update in updates or []:
        if not isinstance(update, dict) or update.get("id") is None:
            continue
        key = str(update["id"])
        existing = entries.get(key)
        entries[key] = {**existing, **update} if existing else dict(update)
    return list(entries.values())


def _merge_delta_add_remove(current: Any, added: Any, removed: Any) -> list[dict[str, Any]]:
    gone = {str(value) for value in removed or []}
    entries = [
        dict(entry)
        for entry in current or []
        if isinstance(entry, dict) and str(entry.get("id")) not in gone
    ]
    entries.extend(dict(entry) for entry in added or [] if isinstance(entry, dict))
    return entries


def _merge_phone_inbox(raw: Any, base: dict[str, Any]) -> dict[str, Any]:
    """Merge a partial ``phone_messages`` payload into the cached inbox."""

    if not isinstance(raw, dict):
        return base

    def pick(key: str) -> list[dict[str, Any]]:
        value = raw.get(key)
        if isinstance(value, list):
            return [dict(entry) for entry in value if isinstance(entry, dict)]
        return list(base.get(key) or [])

    thread_key = base.get("thread_key")
    if isinstance(raw.get("thread"), dict):
        thread_key = str(raw["thread"].get("thread_key") or "") or thread_key
    unread = raw.get("unread")
    return {
        "threads": pick("threads"),
        "messages": pick("messages"),
        "peers": pick("peers"),
        "thread_key": thread_key,
        "unread": unread if isinstance(unread, int) and not isinstance(unread, bool) else int(base.get("unread") or 0),
    }


@dataclass(slots=True)
class WorldState:
    """Tracks room snapshot, incremental events, command results, and profile."""

    bot_username: str = ""
    world_id: str = ""
    instance_id: str = ""

    room: dict[str, Any] = field(default_factory=dict)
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

    chat_history: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_CHAT))
    phone_feed: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=30))
    phone_inbox: dict[str, Any] = field(
        default_factory=lambda: {"threads": [], "messages": [], "peers": [], "thread_key": None, "unread": 0}
    )
    recent_toasts: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_TOASTS))
    recent_actions: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_ACTIONS))
    recent_rejections: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_REJECTIONS))
    recent_cutscenes: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_CUTSCENES))
    recent_effects: deque[str] = field(default_factory=lambda: deque(maxlen=MAX_EFFECTS))
    unknown_events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_UNKNOWN))

    containers: dict[str, dict[str, Any]] = field(default_factory=dict)
    open_container_id: str | None = None

    activity: dict[str, Any] | None = None
    activity_records: dict[str, Any] = field(default_factory=dict)
    last_round: dict[str, Any] | None = None
    last_purchase: dict[str, Any] | None = None
    last_opened: dict[str, Any] | None = None
    last_dispense: dict[str, Any] | None = None
    last_unlock: dict[str, Any] | None = None
    craft_recipes: list[dict[str, Any]] = field(default_factory=list)
    craft_preview: dict[str, Any] | None = None
    last_craft: dict[str, Any] | None = None
    last_entity: dict[str, Any] | None = None
    last_catalog: list[dict[str, Any]] = field(default_factory=list)
    last_rooms: list[Any] = field(default_factory=list)

    command_catalog: list[dict[str, Any]] = field(default_factory=list)
    multiverse_worlds: list[dict[str, Any]] = field(default_factory=list)
    last_travel: dict[str, Any] | None = None

    known_rooms: dict[str, dict[str, Any]] = field(default_factory=dict)
    known_worlds: dict[str, dict[str, Any]] = field(default_factory=dict)

    last_result: dict[str, Any] | None = None
    updated_at: str = ""

    # -- convenience mirrors -------------------------------------------------

    @property
    def room_id(self) -> str:
        return str(self.room.get("id") or "")

    @property
    def room_label(self) -> str:
        return str(self.room.get("label") or self.room_id)

    @property
    def room_description(self) -> str:
        return str(self.room.get("description") or "")

    @property
    def board(self) -> dict[str, Any]:
        return self.room.get("board") or {}

    @property
    def note(self) -> str:
        return str(self.room.get("note") or "")

    @property
    def environment(self) -> dict[str, Any]:
        return self.room.get("environment") or {}

    @property
    def environment_revision(self) -> int:
        return int(self.room.get("environment_revision") or 0)

    @property
    def layout_revision(self) -> int:
        return int(self.room.get("layout_revision") or 0)

    @property
    def grid(self) -> list[int] | None:
        return self.room.get("grid")

    @property
    def minimap(self) -> dict[str, Any] | None:
        return self.room.get("minimap")

    @property
    def transition(self) -> str:
        return str(self.room.get("transition") or "")

    @property
    def editable(self) -> bool:
        return bool(self.room.get("editable"))

    @property
    def can_edit_room(self) -> bool:
        return bool(self.room.get("can_edit_room"))

    @property
    def exits(self) -> list[dict[str, Any]]:
        return self.room.get("exits") or []

    @property
    def props(self) -> list[dict[str, Any]]:
        return self.room.get("props") or []

    @property
    def occupants(self) -> list[dict[str, Any]]:
        return self.room.get("occupants") or []

    @property
    def npcs(self) -> list[dict[str, Any]]:
        return self.room.get("npcs") or []

    @property
    def room_cards(self) -> list[dict[str, Any]]:
        return self.room.get("room_cards") or []

    @property
    def inventory(self) -> list[dict[str, Any]]:
        if "inventory" in self.room:
            return self.room.get("inventory") or []
        return self.user.get("inventory") or []

    @property
    def quick_actions(self) -> list[dict[str, Any]]:
        return self.room.get("quick_actions") or []

    @property
    def activities(self) -> dict[str, dict[str, Any]]:
        return self.room.get("activities") or {}

    @property
    def dialog(self) -> dict[str, Any] | None:
        return self.room.get("dialog")

    @property
    def phone_messages(self) -> list[dict[str, Any]]:
        """Backward-compatible view of the recent phone feed."""

        return list(self.phone_feed)

    @property
    def tasks(self) -> dict[str, list[dict[str, Any]]]:
        return self.user.get("tasks") or {"active": [], "completed": []}

    @property
    def journal(self) -> dict[str, Any]:
        return self.user.get("journal") or {"summary": {}, "memories": []}

    @property
    def friends(self) -> dict[str, list[Any]]:
        return self.user.get("friends") or {"friends": [], "incoming": [], "outgoing": []}

    @property
    def titles(self) -> dict[str, Any]:
        return self.user.get("titles") or {}

    @property
    def skills(self) -> list[dict[str, Any]]:
        return self.user.get("skills") or []

    @property
    def status_definitions(self) -> dict[str, Any]:
        return self.user.get("status_definitions") or {}

    @property
    def account_id(self) -> str:
        return str(self.user.get("id") or "")

    @property
    def energy(self) -> int:
        return int(self.counters.get("energy") or 0)

    # -- profile -------------------------------------------------------------

    def apply_user(self, user: dict[str, Any]) -> None:
        """Merge a full or partial account payload from login or a command result."""

        current = self.user
        for key, value in user.items():
            if key == "counters":
                self._merge_counters(value)
                current["counters"] = dict(self.counters)
                continue
            current[key] = deepcopy(value)

        username = str(user.get("username") or "")
        if username:
            self.bot_username = username
        if user.get("id"):
            self.user["id"] = str(user["id"])
        if user.get("world_id"):
            self.world_id = str(user["world_id"])
        if "inventory" in user:
            self.room["inventory"] = deepcopy(user.get("inventory") or [])
        if "counters" in user:
            self._sync_self_occupant_counters()
        if "statuses" in user:
            self.counters["statuses"] = list(user.get("statuses") or [])
        if "phone_unread" in user:
            self.phone_inbox["unread"] = int(user.get("phone_unread") or 0)
        if "activity" in user:
            self.activity = deepcopy(user.get("activity"))
        if "unlocked_props" in user:
            self.user["unlocked_props"] = [str(prop) for prop in user.get("unlocked_props") or []]
        self.updated_at = _now_iso()

    def _merge_counters(self, raw: dict[str, Any]) -> None:
        for key in (
            "energy",
            "max_energy",
            "health",
            "max_health",
            "cleanliness",
            "max_cleanliness",
            "bops",
        ):
            if key in raw and raw[key] is not None:
                self.counters[key] = raw[key]
        if "statuses" in raw:
            self.counters["statuses"] = list(raw.get("statuses") or [])
        if "decals" in raw:
            self.counters["decals"] = list(raw.get("decals") or [])
        if "stats" in raw:
            self.counters["stats"] = dict(raw.get("stats") or {})

    def _sync_self_occupant_counters(self) -> None:
        account_id = self.account_id
        if not account_id:
            return
        for occupant in self.room.get("occupants") or []:
            if occupant.get("id") == account_id:
                occupant["counters"] = {**(occupant.get("counters") or {}), **self.counters}
                occupant["statuses"] = list(self.counters.get("statuses") or [])
                break

    # -- snapshots -----------------------------------------------------------

    def apply_snapshot(self, room: dict[str, Any]) -> None:
        previous = self.room or None
        same_room = bool(previous) and str(previous.get("id") or "") == str(room.get("id") or "")
        merged = {**previous, **deepcopy(room)} if same_room else deepcopy(room)
        merged.setdefault("label", str(merged.get("id") or "Room"))
        if "metadata" in room:
            merged["note"] = str((room.get("metadata") or {}).get("note") or "")
        elif not same_room:
            merged["note"] = ""
        if not (same_room and previous.get("base_description")):
            merged["base_description"] = str(merged.get("description") or "")
        lighting = (merged.get("environment") or {}).get("lighting_preset")
        if isinstance(lighting, dict) and "dark" in lighting:
            merged.setdefault("board", {})["dark"] = bool(lighting["dark"])
        self.room = merged
        if self.activity:
            activity_room = str(self.activity.get("room_id") or "")
            if activity_room and activity_room != self.room_id:
                self.activity = None
                self.user["activity"] = None
        if "counters" in room:
            self._merge_counters(room["counters"])
            self.user["counters"] = dict(self.counters)
        if merged.get("chat_history"):
            self.chat_history.clear()
            for entry in merged["chat_history"][-MAX_CHAT:]:
                self.chat_history.append(entry)
        else:
            self.chat_history.clear()
        self.containers = {
            key: value
            for key, value in self.containers.items()
            if any(prop.get("id") == key for prop in merged.get("props") or [])
        }
        if self.open_container_id and self.open_container_id not in self.containers:
            self.open_container_id = None
        if self.room_id:
            self._remember_room()
        if self.account_id:
            self._sync_counters_from_self_occupant()
            self._sync_self_occupant_counters()
        self.updated_at = _now_iso()

    def _sync_counters_from_self_occupant(self) -> None:
        account_id = self.account_id
        if not account_id:
            return
        for occupant in self.room.get("occupants") or []:
            if occupant.get("id") != account_id:
                continue
            if occupant.get("counters"):
                self._merge_counters(occupant["counters"])
            if occupant.get("statuses"):
                self.counters["statuses"] = list(occupant["statuses"])
            self.user["counters"] = dict(self.counters)
            self.user["statuses"] = list(self.counters.get("statuses") or [])
            break

    def _remember_room(self) -> None:
        room_id = self.room_id
        if not room_id:
            return
        existing = self.known_rooms.get(room_id) or {}
        self.known_rooms[room_id] = {
            **existing,
            "label": self.room_label,
            "description": self.room_description,
            "board_type": str(self.board.get("type") or ""),
            "grid": self.grid,
            "exits": [
                {
                    "id": str(exit_def.get("id") or ""),
                    "label": str(exit_def.get("label") or ""),
                    "target_room_id": str(exit_def.get("target_room_id") or ""),
                    "target_world_id": str(exit_def.get("target_world_id") or ""),
                    "direction": str(exit_def.get("direction") or ""),
                }
                for exit_def in self.exits
            ],
            "props": [
                {
                    "id": str(prop.get("id") or ""),
                    "label": str(prop.get("label") or ""),
                    "behavior": str(prop.get("behavior") or ""),
                }
                for prop in self.props
            ],
            "activities": sorted(self.activities.keys()),
            "last_visited": _now_iso(),
        }

    # -- events --------------------------------------------------------------

    def apply_event(self, event: dict[str, Any], *, private: bool = False) -> bool:
        """Apply one room/private event. Returns False when it was ignored."""

        etype = _event_type(event)
        if not etype:
            return False
        room_id = str(event.get("room_id") or "")
        if not private and room_id and self.room_id and room_id != self.room_id:
            return False

        handler = getattr(self, f"_ev_{etype.replace('.', '_')}", None)
        if handler is not None:
            handler(event)
        elif etype in ("room.refresh", "room.reset", "world.reloaded", "profile.resync"):
            # Handled by the runner as a snapshot/profile refresh trigger.
            pass
        else:
            self.unknown_events.append(event)
        self.updated_at = _now_iso()
        return True

    def _ev_chat_message(self, event: dict[str, Any]) -> None:
        self.chat_history.append(dict(event))

    def _ev_presence_enter(self, event: dict[str, Any]) -> None:
        occupant = event.get("occupant") or {
            "id": event.get("account_id"),
            "username": event.get("username"),
            "label": event.get("label") or event.get("username"),
        }
        occupant = {**occupant, "kind": occupant.get("kind", "user")}
        occupant.setdefault("label", occupant.get("username") or str(occupant["id"]))
        self._upsert(self.room.setdefault("occupants", []), occupant)
        label = occupant.get("label") or occupant.get("username")
        source = str(event.get("source_room_label") or event.get("source_room_id") or "")
        self._append_system(f"{label} entered" + (f" from {source}" if source else "") + ".")

    def _ev_presence_leave(self, event: dict[str, Any]) -> None:
        target = str(event.get("account_id") or event.get("id") or event.get("username") or "")
        label = str(event.get("label") or event.get("username") or target)
        self._remove(self.room.setdefault("occupants", []), target)
        if label:
            destination = str(event.get("destination_room_id") or "")
            direction = str(event.get("direction") or "")
            where = direction or destination
            self._append_system(f"{label} left" + (f" toward {where}" if where else "") + ".")

    def _ev_presence_title(self, event: dict[str, Any]) -> None:
        target = str(event.get("account_id") or "")
        label = str(event.get("label") or event.get("username") or "")
        if not target or not label:
            return
        for occupant in self.room.get("occupants") or []:
            if occupant.get("id") == target:
                occupant["label"] = label

    def _ev_presence_audio(self, event: dict[str, Any]) -> None:
        target = str(event.get("account_id") or "")
        for occupant in self.room.get("occupants") or []:
            if occupant.get("id") == target:
                occupant["audio_enabled"] = bool(event.get("enabled"))

    def _ev_peep_enter(self, event: dict[str, Any]) -> None:
        npc = event.get("npc") or {
            "id": event.get("peep_id"),
            "label": event.get("label") or event.get("peep_id"),
            "room_id": event.get("room_id"),
        }
        npc = {**npc, "kind": npc.get("kind", "npc")}
        npc.setdefault("label", str(npc["id"]))
        self._upsert(self.room.setdefault("npcs", []), npc)
        label = npc.get("label") or npc.get("id")
        source = str(event.get("source_room_label") or event.get("source_room_id") or "")
        self._append_system(f"{label} arrived" + (f" from {source}" if source else "") + ".")

    def _ev_peep_leave(self, event: dict[str, Any]) -> None:
        peep_id = str(event.get("peep_id") or event.get("id") or "")
        label = str(event.get("label") or peep_id)
        self._remove(self.room.setdefault("npcs", []), peep_id)
        if label:
            destination = str(event.get("destination_room_id") or "")
            direction = str(event.get("direction") or "")
            where = direction or destination
            self._append_system(f"{label} left" + (f" toward {where}" if where else "") + ".")

    def _ev_counter_updated(self, event: dict[str, Any]) -> None:
        target = str(event.get("target_id") or "")
        if not target or self._is_self(target):
            self._merge_counters(event)
            if self.account_id:
                self.user["counters"] = dict(self.counters)
                self.user["statuses"] = list(self.counters.get("statuses") or [])
                self.user["shared_energy"] = self.counters.get("energy")
            self._sync_self_occupant_counters()
            return
        for collection in ("occupants", "npcs"):
            for actor in self.room.get(collection) or []:
                if actor.get("id") != target:
                    continue
                counters = dict(actor.get("counters") or {})
                for key in (
                    "energy",
                    "max_energy",
                    "health",
                    "max_health",
                    "cleanliness",
                    "max_cleanliness",
                    "bops",
                    "stats",
                ):
                    if key in event and event[key] is not None:
                        counters[key] = event[key]
                if "statuses" in event:
                    counters["statuses"] = list(event["statuses"])
                    actor["statuses"] = list(event["statuses"])
                if "decals" in event:
                    counters["decals"] = list(event["decals"])
                    actor["decals"] = list(event["decals"])
                actor["counters"] = counters
                return

    def _ev_emote_bubble(self, event: dict[str, Any]) -> None:
        bubble = event.get("bubble") or {}
        text = str(bubble.get("text") or "")
        if not text and bubble.get("image_url"):
            text = "[emote]"
        source = str(event.get("source") or event.get("username") or "Someone")
        self.chat_history.append(
            {
                "kind": "emote",
                "speaker_id": str(event.get("source_id") or event.get("speaker_id") or ""),
                "speaker": source,
                "style": str(bubble.get("kind") or "expression"),
                "text": text,
                "at": _now_iso(),
            }
        )

    def _ev_toast(self, event: dict[str, Any]) -> None:
        text = str(event.get("text") or event.get("message") or "").strip()
        if text:
            self.recent_toasts.append({"text": text, "tone": str(event.get("tone") or "info")})

    def _ev_phone_message(self, event: dict[str, Any]) -> None:
        thread_key = str(event.get("thread_key") or "")
        sender = str(event.get("sender_name") or event.get("sender") or "Unknown")
        body = str(event.get("body") or event.get("preview") or "")
        preview = str(event.get("preview") or body[:48])
        kind = "player" if thread_key.startswith("player:") else ("npc" if thread_key.startswith("npc:") else "system")
        threads = self.phone_inbox.setdefault("threads", [])
        existing = next((thread for thread in threads if thread.get("thread_key") == thread_key), None)
        if existing is not None:
            existing.update({"peer_name": existing.get("peer_name") or sender, "preview": preview, "last_at": _now_iso()})
            threads.remove(existing)
            threads.insert(0, existing)
        elif thread_key:
            threads.insert(
                0,
                {
                    "thread_key": thread_key,
                    "kind": kind,
                    "peer_name": sender,
                    "preview": preview,
                    "last_at": _now_iso(),
                    "unread": 0,
                },
            )
        unread = event.get("unread")
        if isinstance(unread, int):
            self.phone_inbox["unread"] = unread
        else:
            self.phone_inbox["unread"] = int(self.phone_inbox.get("unread") or 0) + 1
        self.user["phone_unread"] = self.phone_inbox["unread"]
        self.phone_feed.append({"from": sender, "text": body, "thread": thread_key, "at": _now_iso()})

    def _ev_dialog_updated(self, event: dict[str, Any]) -> None:
        dialog = event.get("dialog")
        self.room["dialog"] = deepcopy(dialog) if dialog is not None else None

    def _ev_room_environment(self, event: dict[str, Any]) -> None:
        revision = int(event.get("revision") or 0)
        if revision <= self.environment_revision:
            return
        environment = deepcopy(event.get("environment") or {})
        previous_diorama = (self.room.get("environment") or {}).get("diorama")
        if "diorama" not in environment and previous_diorama:
            environment["diorama"] = previous_diorama
        self.room["environment"] = environment
        self.room["environment_revision"] = revision
        lighting = environment.get("lighting_preset") or {}
        board = dict(self.room.get("board") or {})
        if "dark" in lighting:
            board["dark"] = bool(lighting["dark"])
        self.room["board"] = board

    def _ev_room_layout_updated(self, event: dict[str, Any]) -> None:
        revision = int(event.get("revision") or 0)
        if revision <= self.layout_revision:
            return
        self.room["layout_revision"] = revision
        incoming = [deepcopy(item) for item in event.get("props") or []]
        if incoming:
            existing = {prop.get("id"): prop for prop in self.room.get("props") or []}
            merged: list[dict[str, Any]] = []
            for prop in incoming:
                prior = existing.get(prop.get("id"))
                if prior:
                    merged.append(
                        {
                            **prior,
                            **prop,
                            "behavior": prior.get("behavior") or prop.get("behavior"),
                            "quick_actions": prior.get("quick_actions") or prop.get("quick_actions"),
                            "sounds": prior.get("sounds") or prop.get("sounds"),
                            "light": prior.get("light") if prior.get("light") is not None else prop.get("light"),
                        }
                    )
                else:
                    merged.append(prop)
            self.room["props"] = merged
        environment = event.get("environment") or {}
        board = dict(self.room.get("board") or {})
        if "palette" in environment:
            board["palette"] = list(environment["palette"])
        if environment.get("board_image_style"):
            board["image_style"] = str(environment["board_image_style"])
        if environment.get("board_image"):
            board["image_name"] = str(environment["board_image"])
        self.room["board"] = board

    def _ev_room_prop_updated(self, event: dict[str, Any]) -> None:
        prop = event["prop"]
        for existing in self.room.get("props") or []:
            if existing.get("id") != prop["id"]:
                continue
            if isinstance(prop.get("light"), dict):
                current = existing.get("light") or {}
                existing["light"] = {
                    "kind": str(prop["light"].get("kind") or current.get("kind") or ""),
                    "on": prop["light"].get("on") is not False,
                    "color": str(prop["light"].get("color") or current.get("color") or ""),
                }
            if prop.get("active_state"):
                existing["state"] = prop["active_state"]
                existing["active_state"] = prop["active_state"]
                if prop.get("model_url"):
                    existing["model_url"] = prop["model_url"]
            if "active_effect" in prop:
                existing["active_effect"] = prop["active_effect"]
            if "label" in prop:
                existing["label"] = prop["label"]
            return

    def _ev_room_prop_surface(self, event: dict[str, Any]) -> None:
        target = str(event.get("prop_id") or "")
        incoming = deepcopy(event["surface"])
        for existing in self.room.get("props") or []:
            if existing.get("id") != target:
                continue
            current = existing.get("surface") or {}
            if int(current.get("revision") or 0) > int(incoming.get("revision") or 0):
                return
            existing["surface"] = incoming
            return

    def _ev_room_card_added(self, event: dict[str, Any]) -> None:
        self._upsert(self.room.setdefault("room_cards", []), deepcopy(event["stack"]), id_keys=("stack_id",))

    def _ev_room_card_updated(self, event: dict[str, Any]) -> None:
        stack_id = str(event.get("stack_id") or "")
        quantity = int(event.get("quantity") or 0)
        cards = self.room.setdefault("room_cards", [])
        if quantity <= 0:
            self._remove(cards, stack_id, id_keys=("stack_id",))
            return
        for card in cards:
            if card.get("stack_id") == stack_id:
                card["quantity"] = quantity
                return

    def _ev_room_card_removed(self, event: dict[str, Any]) -> None:
        self._remove(
            self.room.setdefault("room_cards", []),
            str(event.get("stack_id") or ""),
            id_keys=("stack_id",),
        )

    def _ev_room_cards_reset(self, event: dict[str, Any]) -> None:
        self.room["room_cards"] = [deepcopy(item) for item in event["stacks"]]

    def _ev_room_activity_state(self, event: dict[str, Any]) -> None:
        kind = str(event.get("kind") or "")
        state = deepcopy(event.get("state"))
        activities = self.room.setdefault("activities", {})
        if kind in activities:
            activities[kind]["state"] = state
        elif kind:
            activities[kind] = {"kind": kind, "controller": "", "capabilities": {"reset": False}, "state": state}
        self._apply_dynamic_description(state)

    def _ev_room_activity_delta(self, event: dict[str, Any]) -> None:
        kind = str(event.get("kind") or "")
        delta = _activity_delta(event.get("delta"))
        if delta is None:
            return
        activities = self.room.setdefault("activities", {})
        activity = activities.get(kind)
        if not activity:
            return
        merged = _apply_activity_delta(activity.get("state"), delta)
        if merged is not activity.get("state"):
            activity["state"] = merged
            self._apply_dynamic_description(merged)

    def _apply_dynamic_description(self, state: Any) -> None:
        base = self.room.get("base_description") or self.room.get("description") or ""
        if isinstance(state, dict):
            dynamic = state.get("room_description")
            if isinstance(dynamic, str) and dynamic.strip():
                self.room["description"] = dynamic
                return
        self.room["description"] = base

    def _ev_activity_started(self, event: dict[str, Any]) -> None:
        self.activity = deepcopy(event.get("activity"))
        self.user["activity"] = self.activity

    def _ev_activity_closed(self, event: dict[str, Any]) -> None:
        self.activity = None
        self.user["activity"] = None
        title = str((event.get("activity") or {}).get("title") or "Activity")
        self._append_system(f"{title} closed.")

    def _ev_task_updated(self, event: dict[str, Any]) -> None:
        self.user["tasks"] = deepcopy(event["tasks"])

    def _ev_task_started(self, event: dict[str, Any]) -> None:
        task_id = str(event.get("task_id") or "")
        if task_id:
            self.recent_actions.append({"text": f"Task started: {task_id}", "source": "system"})

    def _ev_task_progress(self, event: dict[str, Any]) -> None:
        task_id = str(event.get("task_id") or "")
        if task_id:
            self.recent_actions.append({"text": f"Task progress: {task_id}", "source": "system"})

    def _ev_prop_unlocked(self, event: dict[str, Any]) -> None:
        prop_id = str(event.get("prop_id") or "")
        if not prop_id:
            return
        owned = list(self.user.get("unlocked_props") or [])
        if prop_id not in owned:
            owned.append(prop_id)
            self.user["unlocked_props"] = owned

    def _ev_visible_rejection(self, event: dict[str, Any]) -> None:
        message = str(event.get("message") or "Command rejected.")
        self.recent_rejections.append({"code": str(event.get("code") or ""), "message": message})

    def _ev_action_log(self, event: dict[str, Any]) -> None:
        text = str(event.get("text") or "").strip()
        if text:
            self.recent_actions.append({"text": text, "source": str(event.get("source") or "")})

    def _ev_cutscene_play(self, event: dict[str, Any]) -> None:
        cutscene = event.get("cutscene") or {}
        self.recent_cutscenes.append(
            {
                "id": str(cutscene.get("id") or ""),
                "title": str(cutscene.get("title") or "Cutscene"),
            }
        )

    def _ev_effect_queued(self, event: dict[str, Any]) -> None:
        effect = str(event.get("effect") or "")
        if effect:
            self.recent_effects.append(effect)

    # -- command results -----------------------------------------------------

    def apply_result(self, result: CommandResult) -> None:
        """Ingest a private ``result`` envelope (payload + actor-private events)."""

        self.last_result = {
            "ok": result.ok,
            "code": result.code,
            "message": result.message,
            "payload_keys": sorted(result.payload),
        }
        self._apply_payload(result.payload)
        for event in result.events:
            self.apply_event(event, private=True)
        if not result.ok:
            message = str(result.message or "Command rejected.")
            code = str(result.code or "command_rejected")
            if not any(entry.get("message") == message for entry in self.recent_rejections):
                self.recent_rejections.append({"code": code, "message": message})
        self.updated_at = _now_iso()

    def _apply_payload(self, payload: dict[str, Any]) -> None:
        if "user" in payload:
            self.apply_user(payload["user"])
        if "counters" in payload:
            self._merge_counters(payload["counters"])
            self.user["counters"] = dict(self.counters)
            self.user["statuses"] = list(self.counters.get("statuses") or [])
            self._sync_self_occupant_counters()
        if "inventory" in payload:
            inventory = deepcopy(payload["inventory"])
            self.user["inventory"] = inventory
            self.room["inventory"] = inventory
        if "container" in payload:
            container = payload["container"]
            if container is not None:
                self.containers[str(container["instance_id"])] = deepcopy(container)
                if payload.get("container_open"):
                    self.open_container_id = str(container["instance_id"])
        if "activity" in payload:
            activity = payload["activity"]
            self.activity = deepcopy(activity) if activity is not None else None
            self.user["activity"] = self.activity
        for key in ("round", "purchase", "opened", "dispense", "unlock"):
            if key in payload:
                setattr(self, f"last_{key}", deepcopy(payload[key]))
        if "records" in payload:
            self.activity_records = deepcopy(payload["records"])
        if "dialog" in payload:
            dialog = payload["dialog"]
            self.room["dialog"] = deepcopy(dialog) if dialog is not None else None
        if "tasks" in payload:
            self.user["tasks"] = deepcopy(payload["tasks"])
        if "task" in payload:
            task = payload["task"]
            tasks = self.user.setdefault("tasks", {"active": [], "completed": []})
            bucket = tasks.setdefault(str(task.get("status") or "active"), [])
            self._upsert(bucket, deepcopy(task), id_keys=("id",))
        if "journal" in payload:
            self.user["journal"] = deepcopy(payload["journal"])
        if "phone_messages" in payload:
            self.phone_inbox = _merge_phone_inbox(payload["phone_messages"], self.phone_inbox)
            self.user["phone_unread"] = self.phone_inbox["unread"]
        if "worlds" in payload:
            worlds = deepcopy(payload["worlds"])
            self.multiverse_worlds = worlds
            for world in worlds:
                self.known_worlds[world["id"]] = {**world, "last_seen": _now_iso()}
        if "packs" in payload:
            self.user["packs"] = deepcopy(payload["packs"])
        if "catalog" in payload:
            self.last_catalog = deepcopy(payload["catalog"])
        if "recipes" in payload:
            self.craft_recipes = deepcopy(payload["recipes"])
        if "craft" in payload:
            self.last_craft = deepcopy(payload["craft"])
        if "preview" in payload:
            self.craft_preview = deepcopy(payload["preview"])
        if "entity" in payload:
            self.last_entity = deepcopy(payload["entity"])
        if "rooms" in payload:
            self.last_rooms = deepcopy(payload["rooms"])
        if "commands" in payload:
            self.command_catalog = deepcopy(payload["commands"])
        if "titles" in payload:
            self.user["titles"] = deepcopy(payload["titles"])
        if "friends" in payload:
            self.user["friends"] = deepcopy(payload["friends"])
        if "light" in payload:
            light = payload["light"]
            for prop in self.room.get("props") or []:
                if prop.get("id") == str(light.get("prop_id") or ""):
                    prop["light"] = {**prop.get("light", {}), "on": bool(light.get("on", True))}
        if "pinned_peeps" in payload:
            self.user["pinned_peeps"] = [str(peep) for peep in payload["pinned_peeps"]]
        if "show_activity_log" in payload:
            self.user["show_activity_log"] = bool(payload["show_activity_log"])
        if "macros" in payload:
            self.user["macros"] = deepcopy(payload["macros"])
        if "unlocked_props" in payload:
            self.user["unlocked_props"] = [str(prop) for prop in payload["unlocked_props"]]
        if "travel" in payload:
            travel = deepcopy(payload["travel"])
            self.last_travel = travel
            if travel.get("world_id"):
                self.known_worlds.setdefault(str(travel["world_id"]), {})["last_travel"] = _now_iso()
        if "sign_editor" in payload:
            editor = payload["sign_editor"]
            for prop in self.room.get("props") or []:
                if prop.get("id") == str(editor.get("instance_id") or ""):
                    prop["surface"] = deepcopy(editor.get("surface"))

    # -- lookups -------------------------------------------------------------

    def other_occupants(self) -> list[dict[str, Any]]:
        me = self.account_id
        username = (self.bot_username or "").casefold()
        result: list[dict[str, Any]] = []
        for occupant in self.occupants:
            if me and occupant.get("id") == me:
                continue
            if not me and str(occupant.get("username") or "").casefold() == username:
                continue
            result.append(occupant)
        return result

    def find_prop(self, handle: str) -> dict[str, Any] | None:
        key = _clean_handle(handle, "@prop:")
        exact = next((prop for prop in self.props if prop.get("id") == key), None)
        if exact is not None:
            return exact
        folded = key.casefold()
        return next(
            (prop for prop in self.props if str(prop.get("label") or "").casefold() == folded),
            None,
        )

    def find_card(self, handle: str) -> dict[str, Any] | None:
        key = _clean_handle(handle, "@card:")
        stacks = [*self.room_cards, *self.inventory]
        for container in self.containers.values():
            stacks.extend(container.get("cards") or [])
        for card in stacks:
            if card.get("stack_id") == key:
                return card
        folded = key.casefold()
        return next(
            (card for card in stacks if _card_label(card).casefold() == folded),
            None,
        )

    def find_peep(self, handle: str) -> dict[str, Any] | None:
        key = _clean_handle(handle, "@peep:").lstrip("@")
        for actor in [*self.occupants, *self.npcs]:
            if actor.get("id") == key:
                return actor
        folded = key.casefold()
        for actor in [*self.occupants, *self.npcs]:
            if str(actor.get("username") or "").casefold() == folded or str(actor.get("label") or "").casefold() == folded:
                return actor
        return None

    def find_exit(self, handle: str) -> dict[str, Any] | None:
        key = _clean_handle(handle, "@way:")
        exact = next((exit_def for exit_def in self.exits if exit_def.get("id") == key), None)
        if exact is not None:
            return exact
        folded = key.casefold()
        return next(
            (exit_def for exit_def in self.exits if str(exit_def.get("label") or "").casefold() == folded),
            None,
        )

    def find_target(self, handle: str) -> dict[str, Any] | None:
        key = str(handle or "").strip()
        if key.startswith("@prop:"):
            return self.find_prop(key)
        if key.startswith("@card:"):
            return self.find_card(key)
        if key.startswith("@peep:"):
            return self.find_peep(key)
        if key.startswith("@way:"):
            return self.find_exit(key)
        return self.find_prop(key) or self.find_peep(key) or self.find_card(key) or self.find_exit(key)

    def quick_actions_for(self, target: Any) -> list[dict[str, Any]]:
        if isinstance(target, str):
            resolved = self.find_target(target)
            return list((resolved or {}).get("quick_actions") or [])
        if isinstance(target, dict):
            return list(target.get("quick_actions") or [])
        return []

    # -- rendering / serialization ------------------------------------------

    def render_perception_digest(self, limits: Any = None) -> str:
        """Render the full Markdown perception digest for the LLM."""

        from tinyrooms_automata.harness.digest import render_perception_digest

        return render_perception_digest(self, limits)

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "world_id": self.world_id,
            "instance_id": self.instance_id,
            "room_id": self.room_id,
            "room_label": self.room_label,
            "room_description": self.room_description,
            "board_type": str(self.board.get("type") or ""),
            "dark": bool(self.board.get("dark")),
            "note": self.note,
            "counters": dict(self.counters),
            "level": self.user.get("level"),
            "level_label": self.user.get("level_label"),
            "kudos": self.user.get("kudos"),
            "bops": self.user.get("bops"),
            "occupants": [
                {
                    "id": o.get("id"),
                    "username": o.get("username") or o.get("label") or "?",
                    "label": o.get("label") or "",
                    "statuses": o.get("statuses") or [],
                }
                for o in self.occupants
            ],
            "npcs": [
                {
                    "id": n_.get("id"),
                    "label": n_.get("label") or n_.get("id") or "?",
                    "description": n_.get("description") or "",
                }
                for n_ in self.npcs
            ],
            "exits": [
                {
                    "id": e.get("id"),
                    "label": e.get("label") or e.get("id") or "",
                    "target_room_id": e.get("target_room_id") or "",
                    "target_world_id": e.get("target_world_id") or "",
                    "direction": e.get("direction") or "",
                    "locked": bool(e.get("locked")),
                    "requires_card_id": e.get("requires_card_id") or "",
                }
                for e in self.exits
            ],
            "props": [
                {
                    "id": p.get("id"),
                    "prop_id": p.get("prop_id"),
                    "label": p.get("label") or p.get("id"),
                    "behavior": p.get("behavior") or "",
                    "render_kind": p.get("render_kind") or "",
                    "actions": [a.get("label") for a in p.get("quick_actions") or []],
                }
                for p in self.props
            ],
            "room_cards": [
                {
                    "stack_id": c.get("stack_id"),
                    "label": _card_label(c),
                    "quantity": c.get("quantity", 0),
                    "position": c.get("position"),
                }
                for c in self.room_cards
            ],
            "inventory": [
                {
                    "stack_id": s.get("stack_id"),
                    "label": _card_label(s),
                    "quantity": s.get("quantity", 0),
                    "equipped": bool(s.get("equipped")),
                }
                for s in self.inventory
            ],
            "activities": {
                kind: {
                    "kind": activity.get("kind"),
                    "controller": activity.get("controller"),
                    "state": activity.get("state"),
                }
                for kind, activity in self.activities.items()
            },
            "active_activity": (
                {
                    "id": self.activity.get("id"),
                    "kind": self.activity.get("kind"),
                    "title": self.activity.get("title"),
                    "room_id": self.activity.get("room_id"),
                    "attention": self.activity.get("attention"),
                    "config": {
                        key: (self.activity.get("config") or {})[key]
                        for key in ("start_cost", "round_seconds", "prop_instance_id", "section", "record")
                        if key in (self.activity.get("config") or {})
                    },
                }
                if self.activity
                else None
            ),
            "tasks_active": len(self.tasks.get("active") or []),
            "tasks_completed": len(self.tasks.get("completed") or []),
            "dialog": self.dialog,
            "containers_open": self.open_container_id,
            "recent_chat": list(self.chat_history)[-15:],
            "recent_phone": list(self.phone_feed)[-5:],
            "recent_toasts": list(self.recent_toasts)[-5:],
            "recent_actions": list(self.recent_actions)[-5:],
            "recent_rejections": list(self.recent_rejections)[-3:],
            "known_rooms_count": len(self.known_rooms),
            "known_worlds_count": len(self.known_worlds),
        }

    # -- helpers -------------------------------------------------------------

    def _append_system(self, text: str) -> None:
        self.chat_history.append(
            {
                "kind": "system",
                "speaker_id": "",
                "speaker": "",
                "style": "normal",
                "text": text,
                "at": _now_iso(),
            }
        )

    def _is_self(self, value: str) -> bool:
        if not value:
            return False
        if self.account_id and value == self.account_id:
            return True
        return value.casefold() == (self.bot_username or "").casefold()

    @staticmethod
    def _upsert(items: list[dict[str, Any]], obj: dict[str, Any], id_keys: tuple[str, ...] = ("id",)) -> None:
        key = next((obj.get(name) for name in id_keys if obj.get(name) is not None), None)
        if key is None:
            return
        for index, existing in enumerate(items):
            existing_key = next((existing.get(name) for name in id_keys if existing.get(name) is not None), None)
            if existing_key == key:
                items[index] = {**existing, **obj}
                return
        items.append(dict(obj))

    @staticmethod
    def _remove(items: list[dict[str, Any]], key: str, id_keys: tuple[str, ...] = ("id",)) -> None:
        if not key:
            return
        items[:] = [
            item
            for item in items
            if next((item.get(name) for name in id_keys if item.get(name) is not None), None) != key
        ]


def _clean_handle(handle: str, prefix: str) -> str:
    text = str(handle or "").strip()
    return text[len(prefix):] if text.startswith(prefix) else text


def _card_label(stack: dict[str, Any]) -> str:
    definition = stack.get("definition") or {}
    return str(definition.get("label") or definition.get("id") or stack.get("stack_id") or "Card")


def snapshot_refresh_for_event(event: Any) -> str:
    """Return ``"full"``, ``"gated"``, or ``"none"`` for a server event.

    Mirrors ``snapshotRefreshForEvent`` in the Tinyrooms browser client: a
    world reload rebuilds prop definitions without bumping the room layout
    revision, so only a full snapshot picks up rescaled props.
    """

    etype = _event_type(event)
    if etype == "world.reloaded":
        return "full"
    if etype in ("room.environment", "room.refresh", "room.reset"):
        return "gated"
    if etype in ("presence.enter", "peep.enter"):
        if event.get("occupant") or event.get("npc"):
            return "none"
        return "gated"
    return "none"
