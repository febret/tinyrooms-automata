"""LLM-facing perception digest built from the full Tinyrooms world mirror."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class PerceptionLimits:
    """Caps that keep the digest inside a predictable prompt budget."""

    prop_limit: int = 40
    card_limit: int = 25
    inventory_limit: int = 25
    chat_limit: int = 12
    journal_limit: int = 5
    known_room_limit: int = 8
    max_chars: int = 16000


def _handle(kind: str, value: Any) -> str:
    return f"`@{kind}:{value}`" if value else f"`@{kind}:?`"


def _clip(text: Any, limit: int = 160) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _card_definition(stack: dict[str, Any]) -> dict[str, Any]:
    definition = stack.get("definition")
    return definition if isinstance(definition, dict) else {}


def _card_label(stack: dict[str, Any]) -> str:
    definition = _card_definition(stack)
    return str(definition.get("label") or definition.get("id") or stack.get("stack_id") or "Card")


def _card_details(stack: dict[str, Any]) -> str:
    definition = _card_definition(stack)
    parts: list[str] = []
    card_type = str(definition.get("type") or "")
    if card_type:
        parts.append(card_type)
    rarity = str(definition.get("rarity") or "")
    if rarity:
        parts.append(rarity)
    effect = str(definition.get("effect") or "")
    if effect:
        amount = definition.get("amount")
        parts.append(f"{effect} {amount:g}" if isinstance(amount, (int, float)) and amount else effect)
    cost = definition.get("energy_cost")
    if isinstance(cost, (int, float)) and cost:
        parts.append(f"{cost:g} energy")
    tags = definition.get("tags")
    if isinstance(tags, list) and tags:
        parts.append("tags: " + ", ".join(str(tag) for tag in tags[:4]))
    description = str(definition.get("description") or "")
    if description:
        parts.append(_clip(description, 120))
    return " · ".join(parts)


def _activity_state_summary(state: Any) -> str:
    if not isinstance(state, dict):
        return "no public state"
    parts: list[str] = []
    for key in ("phase", "round", "status"):
        if state.get(key) not in (None, ""):
            parts.append(f"{key}={state[key]}")
    if state.get("seconds_left") is not None:
        parts.append(f"seconds_left={state['seconds_left']}")
    participants = state.get("participants")
    if isinstance(participants, list):
        names = [
            str(entry.get("label") or entry.get("name") or entry.get("id"))
            for entry in participants[:6]
            if isinstance(entry, dict)
        ]
        parts.append(f"participants: {', '.join(names) or 'none'}")
    scoreboard = state.get("scoreboard")
    if isinstance(scoreboard, list) and scoreboard:
        top = [
            f"{entry.get('label') or entry.get('name') or entry.get('id')}={entry.get('score', '?')}"
            for entry in scoreboard[:4]
            if isinstance(entry, dict)
        ]
        parts.append("scores: " + ", ".join(top))
    if not parts:
        keys = [key for key in state.keys() if key not in {"seq", "t", "splats", "projectiles"}]
        parts.append("keys: " + ", ".join(str(key) for key in keys[:10]))
    return " · ".join(parts)


def _status_line(state: Any) -> str:
    counters = state.counters
    statuses = counters.get("statuses") or []
    definitions = state.status_definitions
    rendered: list[str] = []
    for status_id in statuses:
        definition = definitions.get(status_id) if isinstance(definitions, dict) else None
        if isinstance(definition, dict) and definition.get("label"):
            rendered.append(f"{definition['label']} ({status_id})")
        else:
            rendered.append(str(status_id))
    return ", ".join(rendered) if rendered else "none"


def _prop_line(prop: dict[str, Any]) -> str:
    label = str(prop.get("label") or prop.get("id") or "Prop")
    parts = [f"- **{label}** {_handle('prop', prop.get('id'))}"]
    tags: list[str] = []
    behavior = str(prop.get("behavior") or "")
    if behavior:
        tags.append(behavior)
    render_kind = str(prop.get("render_kind") or "")
    if render_kind and render_kind not in ("model", behavior):
        tags.append(render_kind)
    state_name = str(prop.get("state") or "")
    if state_name:
        tags.append(f"state: {state_name}")
    light = prop.get("light")
    if isinstance(light, dict):
        tags.append("light on" if light.get("on") else "light off")
    surface = prop.get("surface")
    if isinstance(surface, dict):
        content = surface.get("content") if isinstance(surface.get("content"), dict) else {}
        text = str(content.get("text") or "").strip()
        if text:
            tags.append(f"sign: “{_clip(text, 80)}”")
        elif surface.get("locked"):
            tags.append("surface locked")
    if tags:
        parts.append(" [" + ", ".join(tags) + "]")
    description = str(prop.get("description") or "")
    if description:
        parts.append(" — " + _clip(description, 150))
    actions = prop.get("quick_actions") or []
    if actions:
        rendered = [
            f"{action.get('label')} (`{action.get('command')}`)"
            for action in actions
            if isinstance(action, dict) and action.get("command")
        ]
        if rendered:
            extra = f" (+{len(rendered) - 8} more)" if len(rendered) > 8 else ""
            parts.append(" · actions: " + "; ".join(rendered[:8]) + extra)
    return "".join(parts)


def _actor_line(actor: dict[str, Any], *, kind: str) -> str:
    label = str(actor.get("label") or actor.get("username") or actor.get("id") or "Peep")
    username = str(actor.get("username") or "")
    handle = _handle("peep", actor.get("id"))
    head = f"- **{label}**"
    if kind == "user" and username and username != label:
        head += f" (@{username})"
    head += f" {handle}"
    extras: list[str] = []
    statuses = actor.get("statuses") or []
    if statuses:
        extras.append("statuses: " + ", ".join(str(status) for status in statuses))
    vibes = actor.get("vibes")
    if isinstance(vibes, dict):
        toward = vibes.get("toward")
        if isinstance(toward, dict) and toward.get("label"):
            extras.append(f"vibe: {toward['label']} ({toward.get('value', 0):+g})")
    tags = actor.get("tags")
    if isinstance(tags, list) and tags:
        extras.append("tags: " + ", ".join(str(tag) for tag in tags[:5]))
    powers = actor.get("powers")
    if isinstance(powers, list) and powers:
        extras.append("powers: " + ", ".join(str(power) for power in powers[:5]))
    description = str(actor.get("description") or "")
    if description:
        extras.append(_clip(description, 120))
    actions = actor.get("quick_actions") or []
    if actions:
        rendered = [
            f"{action.get('label')} (`{action.get('command')}`)"
            for action in actions
            if isinstance(action, dict) and action.get("command")
        ]
        if rendered:
            extras.append("actions: " + "; ".join(rendered))
    if extras:
        head += " — " + " · ".join(extras)
    return head


def render_perception_digest(state: Any, limits: PerceptionLimits | None = None) -> str:
    """Render the complete, handle-accurate Markdown digest for one LLM turn."""

    limits = limits or PerceptionLimits()
    lines: list[str] = []

    room_id = state.room_id
    lines.append(f"## Current Room: {state.room_label or '(unknown)'} (`{room_id or '?'}`)")
    if state.room_description:
        lines.append(_clip(state.room_description, 400))
    if state.note:
        lines.append(f"_Note_: {_clip(state.note, 200)}")
    if state.transition:
        lines.append(f"_Arrived via_: {state.transition}")

    board = state.board
    board_bits: list[str] = []
    if board.get("type"):
        board_bits.append(str(board["type"]))
    if board.get("design"):
        board_bits.append(str(board["design"]))
    lighting = (state.environment or {}).get("lighting_preset")
    if isinstance(lighting, dict):
        name = str(lighting.get("name") or "")
        if name:
            board_bits.append(f"lighting: {name}")
        if lighting.get("dark"):
            board_bits.append("dark")
    if board.get("sprites_enabled"):
        board_bits.append("sprite room")
    if board_bits:
        lines.append("**Board**: " + " · ".join(board_bits))

    environment = state.environment or {}
    env_bits: list[str] = []
    for key in ("hidden_props", "disabled_exits", "disabled_actions"):
        value = environment.get(key)
        if isinstance(value, dict) and value:
            env_bits.append(f"{key}: " + ", ".join(str(item) for item in list(value.keys())[:8]))
    diorama = environment.get("diorama")
    if isinstance(diorama, dict) and isinstance(diorama.get("houses"), list) and diorama["houses"]:
        env_bits.append(f"diorama houses: {len(diorama['houses'])}")
    if env_bits:
        lines.append("**Environment**: " + " · ".join(env_bits))

    minimap = state.minimap
    if isinstance(minimap, dict):
        tiles = [
            f"{tile.get('label') or tile.get('id')} (`{tile.get('id')}`)"
            + (
                " at " + ",".join(str(value) for value in tile.get("position") or [])
                if isinstance(tile.get("position"), list) and tile.get("position")
                else ""
            )
            for tile in (minimap.get("rooms") or [])[: limits.known_room_limit]
            if isinstance(tile, dict) and tile.get("id") != room_id
        ]
        if tiles:
            lines.append("**Nearby rooms**: " + ", ".join(tiles))
    if state.grid:
        lines.append("**Grid position**: " + ", ".join(str(value) for value in state.grid))

    counters = state.counters
    level = state.user.get("level")
    level_label = state.user.get("level_label")
    identity = f"**You: @{state.bot_username or '?'}**"
    if level:
        identity += f" — level {level}" + (f" ({level_label})" if level_label else "")
    if state.user.get("kudos") is not None:
        identity += f" · Kudos {state.user.get('kudos')}"
    if state.user.get("bops") is not None:
        identity += f" · Bops {state.user.get('bops')}"
    lines.append(identity)
    lines.append(
        f"**My Stats**: "
        f"Energy {counters.get('energy', '?')}/{counters.get('max_energy', '?')} · "
        f"Health {counters.get('health', '?')}/{counters.get('max_health', '?')} · "
        f"Cleanliness {counters.get('cleanliness', '?')}/{counters.get('max_cleanliness', '?')} · "
        f"Statuses: {_status_line(state)}"
    )
    skills = state.skills
    if skills:
        rendered = [
            f"slot {slot.get('index')}: {slot.get('rank') or '?'}"
            + (f" (`@card:{slot['stack_id']}`)" if slot.get("stack_id") else "")
            for slot in skills
            if slot.get("unlocked")
        ]
        if rendered:
            lines.append("**Skill slots**: " + " · ".join(rendered))
    extras: list[str] = []
    unlocked = state.user.get("unlocked_props") or []
    if unlocked:
        extras.append(f"unlocked props: {len(unlocked)}")
    packs = state.user.get("packs") or []
    if packs:
        extras.append(f"card packs: {len(packs)}")
    unread = int(state.user.get("phone_unread") or 0)
    if unread:
        extras.append(f"phone unread: {unread}")
    if state.user.get("multiverse_access") is False:
        extras.append("multiverse travel disabled")
    if extras:
        lines.append("**Profile**: " + " · ".join(extras))

    # Activities ------------------------------------------------------------
    activity_lines: list[str] = []
    if state.activity:
        activity = state.activity
        config = activity.get("config") if isinstance(activity.get("config"), dict) else {}
        controller = config.get("prop_instance_id")
        if not controller:
            room_activity = state.activities.get(activity.get("kind") or "") or {}
            controller = room_activity.get("controller")
        line = f"- **Your open activity: {activity.get('title')}** (`{activity.get('kind')}`)"
        if controller:
            line += f" — controller {_handle('prop', controller)}"
        else:
            line += " — client-side minigame; cannot play rounds headless (use `activity cancel`)"
        if config.get("start_cost") is not None:
            line += f" · start cost {config.get('start_cost')}"
        if config.get("round_seconds") is not None:
            line += f" · round {config.get('round_seconds')}s"
        if isinstance(config.get("recipes"), list):
            line += f" · {len(config['recipes'])} recipes"
        if config.get("section"):
            line += f" · section {config['section']}"
        if activity.get("attention"):
            line += " · needs attention"
        activity_lines.append(line)
    for kind, activity in state.activities.items():
        controller = activity.get("controller")
        state_text = _activity_state_summary(activity.get("state"))
        activity_lines.append(
            f"- **{str(activity.get('kind') or kind).replace('-', ' ').title()}** (`{kind}`)"
            + (f" — controller {_handle('prop', controller)}" if controller else "")
            + f" · {state_text}"
        )
    if activity_lines:
        lines.append("**Activities here** (join with `.play <kind>`):")
        lines.extend(activity_lines)

    # People ---------------------------------------------------------------
    others = state.other_occupants()
    if others:
        lines.append("**Players here**:")
        lines.extend(_actor_line(occupant, kind="user") for occupant in others[:12])
        if len(others) > 12:
            lines.append(f"- … and {len(others) - 12} more players.")
    else:
        lines.append("**Players here**: (only you)")
    if state.npcs:
        lines.append("**NPCs here**:")
        lines.extend(_actor_line(npc, kind="npc") for npc in state.npcs[:16])
        if len(state.npcs) > 16:
            lines.append(f"- … and {len(state.npcs) - 16} more NPCs.")

    # Exits ----------------------------------------------------------------
    if state.exits:
        lines.append("**Exits**:")
        for exit_def in state.exits:
            label = str(exit_def.get("label") or exit_def.get("id"))
            parts = [f"- **{label}** {_handle('way', exit_def.get('id'))}"]
            if exit_def.get("direction"):
                parts.append(f"direction: {exit_def['direction']}")
            if exit_def.get("target_world_id"):
                target = str(exit_def.get("target_room_id") or "")
                parts.append(f"portal to world `{exit_def['target_world_id']}`" + (f" / `{target}`" if target else ""))
            elif exit_def.get("target_room_id"):
                parts.append(f"to `{exit_def['target_room_id']}`")
            if exit_def.get("locked"):
                locked = "LOCKED"
                if exit_def.get("requires_card_id"):
                    locked += f" (needs `{exit_def['requires_card_id']}`)"
                parts.append(locked)
            if exit_def.get("npc_barrier"):
                parts.append("blocked by an NPC")
            lines.append(" · ".join(parts))
    else:
        lines.append("**Exits**: none visible")

    room_actions = state.quick_actions
    if room_actions:
        lines.append(
            "**Room actions**: "
            + "; ".join(
                f"{action.get('label')} (`{action.get('command')}`)"
                for action in room_actions
                if isinstance(action, dict)
            )
        )

    # Props ----------------------------------------------------------------
    props = list(state.props)
    if props:
        def rank(prop: dict[str, Any]) -> tuple[int, str]:
            behavior = str(prop.get("behavior") or "")
            if prop.get("quick_actions"):
                priority = 0
            elif behavior in ("container", "dispenser", "crafting", "shop", "supplies"):
                priority = 1
            elif str(prop.get("render_kind")) in ("sign", "whiteboard"):
                priority = 1
            else:
                priority = 2
            return (priority, str(prop.get("label") or ""))

        props.sort(key=rank)
        prop_budget = max(1500, int(limits.max_chars * 0.45))
        shown_lines: list[str] = []
        used_chars = 0
        for prop in props[: limits.prop_limit]:
            line = _prop_line(prop)
            if shown_lines and used_chars + len(line) > prop_budget:
                break
            shown_lines.append(line)
            used_chars += len(line)
        lines.append(f"**Props** ({len(props)} total):")
        lines.extend(shown_lines)
        if len(props) > len(shown_lines):
            lines.append(
                f"- … and {len(props) - len(shown_lines)} more props not shown (inspect by handle if needed)."
            )
    else:
        lines.append("**Props**: none")

    # Cards ----------------------------------------------------------------
    if state.room_cards:
        lines.append(f"**Cards on the floor** ({len(state.room_cards)}):")
        for card in state.room_cards[: limits.card_limit]:
            details = _card_details(card)
            position = card.get("position")
            where = f" at {position[0]},{position[1]}" if isinstance(position, list) and len(position) >= 2 else ""
            lines.append(
                f"- **{_card_label(card)}** {_handle('card', card.get('stack_id'))} x{card.get('quantity', 0)}"
                + (f" — {details}" if details else "")
                + where
            )
        if len(state.room_cards) > limits.card_limit:
            lines.append(f"- … and {len(state.room_cards) - limits.card_limit} more stacks.")
    if state.inventory:
        lines.append(f"**My Inventory** ({len(state.inventory)} stacks):")
        for stack in state.inventory[: limits.inventory_limit]:
            details = _card_details(stack)
            equipped = " [EQUIPPED]" if stack.get("equipped") else ""
            lines.append(
                f"- **{_card_label(stack)}** {_handle('card', stack.get('stack_id'))} x{stack.get('quantity', 0)}{equipped}"
                + (f" — {details}" if details else "")
            )
        if len(state.inventory) > limits.inventory_limit:
            lines.append(f"- … and {len(state.inventory) - limits.inventory_limit} more inventory stacks.")
    if state.open_container_id:
        container = state.containers.get(state.open_container_id)
        if container:
            lines.append(
                f"**Open container: {container.get('label') or container.get('instance_id') or 'Container'}** "
                f"{_handle('prop', container.get('instance_id'))}:"
            )
            cards = container.get("cards") or []
            if cards:
                for card in cards[: limits.card_limit]:
                    lines.append(
                        f"- **{_card_label(card)}** {_handle('card', card.get('stack_id'))} x{card.get('quantity', 0)}"
                    )
            else:
                lines.append("- (empty)")

    # Dialog ---------------------------------------------------------------
    if state.dialog:
        dialog = state.dialog
        lines.append(f"**Conversation with {dialog.get('peep_label') or dialog.get('peep_id')}** {_handle('peep', dialog.get('peep_id'))}:")
        if dialog.get("text"):
            lines.append("> " + _clip(dialog["text"], 400))
        for choice in dialog.get("choices") or []:
            disabled = " [unavailable]" if choice.get("disabled") else ""
            lines.append(f"  [{choice.get('index')}] {choice.get('label')}{disabled}")

    # Tasks / journal / friends -------------------------------------------
    active_tasks = state.tasks.get("active") or []
    if active_tasks:
        lines.append("**Tasks**:")
        for task in active_tasks[:6]:
            steps = task.get("steps") or []
            done = sum(1 for step in steps if step.get("complete"))
            lines.append(
                f"- **{task.get('title')}** (`{task.get('id')}`) — {done}/{len(steps)} steps"
                + (f": {_clip(task.get('description'), 100)}" if task.get("description") else "")
            )
            for step in steps:
                if not step.get("complete"):
                    lines.append(
                        f"  - {step.get('title')} ({step.get('progress', 0)}/{step.get('amount', 1)})"
                    )
                    break
    memories = state.journal.get("memories") or []
    if memories:
        lines.append("**Journal (recent)**:")
        for memory in memories[-limits.journal_limit:]:
            lines.append(f"- {_clip(memory.get('text'), 160)}")
    friends = state.friends
    friend_bits: list[str] = []
    for key, label in (("friends", "friends"), ("incoming", "incoming requests"), ("outgoing", "outgoing requests")):
        entries = friends.get(key) or []
        if entries:
            names = []
            for entry in entries[:8]:
                if isinstance(entry, dict):
                    names.append(str(entry.get("username") or entry.get("name") or entry.get("id") or "?"))
                else:
                    names.append(str(entry))
            friend_bits.append(f"{label}: " + ", ".join(names))
    if friend_bits:
        lines.append("**Friends**: " + " · ".join(friend_bits))

    # Multiverse -----------------------------------------------------------
    if state.multiverse_worlds:
        worlds = []
        for world in state.multiverse_worlds[:8]:
            marker = " (current)" if world.get("current") else ""
            worlds.append(f"{world.get('label')} (`{world.get('id')}`) {world.get('users_online', 0)} online{marker}")
        lines.append("**Multiverse worlds**: " + " · ".join(worlds))

    # Recent activity ------------------------------------------------------
    if state.chat_history:
        lines.append("**Recent Room Chat**:")
        for message in list(state.chat_history)[-limits.chat_limit:]:
            style = str(message.get("style") or "normal")
            prefix = {"thinking": "(thinking) ", "spiky": "(shouting) ", "emote": "*"}.get(style, "")
            suffix = "*" if style == "emote" else ""
            speaker = str(message.get("speaker") or message.get("speaker_label") or "system")
            lines.append(f"  - {speaker}: {prefix}{message.get('text', '')}{suffix}")
    if state.phone_feed:
        lines.append("**Recent Phone Messages**:")
        for message in list(state.phone_feed)[-5:]:
            lines.append(f"  - From {message.get('from')}: {_clip(message.get('text'), 160)}")
    if state.recent_toasts:
        lines.append("**Recent Notices**: " + " | ".join(str(item.get("text")) for item in list(state.recent_toasts)[-5:]))
    if state.recent_actions:
        lines.append(
            "**Recent Actions**: "
            + " | ".join(str(item.get("text")) for item in list(state.recent_actions)[-5:])
        )
    if state.recent_rejections:
        lines.append(
            "**Recent Rejections**: "
            + " | ".join(str(item.get("message")) for item in list(state.recent_rejections)[-3:])
        )
    if state.recent_cutscenes:
        lines.append(
            "**Recent Cutscenes**: "
            + ", ".join(str(item.get("title")) for item in state.recent_cutscenes)
        )

    digest = "\n".join(lines)
    if len(digest) > limits.max_chars:
        digest = digest[: limits.max_chars - 80].rstrip() + "\n… (perception digest truncated to fit the prompt budget)"
    return digest
