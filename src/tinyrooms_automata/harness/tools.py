"""Tool registry exposing Tinyrooms actions, memory tools, and custom behavior tools."""

from __future__ import annotations

import json
import shlex
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from tinyrooms_automata.client.protocol import MAX_CHAT_SIZE

ToolHandler = Callable[[dict[str, Any]], Awaitable[str]]


@dataclass(slots=True)
class RegisteredTool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Holds built-in Tinyrooms tools plus custom tools registered by a bot's behavior.py."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    @property
    def tools(self) -> list[RegisteredTool]:
        return list(self._tools.values())

    def register(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: ToolHandler,
    ) -> None:
        self._tools[name] = RegisteredTool(
            name=name,
            description=description,
            parameters=parameters,
            handler=handler,
        )

    def clear_custom(self, builtin_names: set[str]) -> None:
        for name in list(self._tools.keys()):
            if name not in builtin_names:
                del self._tools[name]

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [tool.to_openai_schema() for tool in self._tools.values()]

    async def execute(self, name: str, arguments: dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: unknown tool '{name}'."
        try:
            return await tool.handler(arguments)
        except Exception as exc:
            return f"Error executing '{name}': {exc}"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _clean_handle(value: Any, prefix: str) -> str:
    text = str(value or "").strip()
    return text[len(prefix):] if text.startswith(prefix) else text


def _prop_handle(value: Any) -> str:
    return f"@prop:{_clean_handle(value, '@prop:')}"


def _card_handle(value: Any) -> str:
    return f"@card:{_clean_handle(value, '@card:')}"


def _peep_handle(value: Any, state: Any = None) -> str:
    text = str(value or "").strip()
    if text.startswith("@"):
        return text
    if state is not None:
        resolved = state.find_peep(text)
        if resolved and resolved.get("id"):
            return f"@peep:{resolved['id']}"
    return f"@{text}"


def _way_handle(value: Any) -> str:
    return f"@way:{_clean_handle(value, '@way:')}"


def _resolve_prop_id(state: Any, value: Any) -> str:
    text = _clean_handle(value, "@prop:")
    resolved = state.find_prop(text)
    return str(resolved.get("id")) if resolved and resolved.get("id") else text


def _resolve_card_id(state: Any, value: Any) -> str:
    text = _clean_handle(value, "@card:")
    resolved = state.find_card(text)
    return str(resolved.get("stack_id")) if resolved and resolved.get("stack_id") else text


def _quote(text: str) -> str:
    return shlex.quote(text)


def _say_command(text: str, style: str = "normal") -> str:
    cleaned = str(text or "").strip()
    if not cleaned:
        raise ValueError("say text must not be empty.")
    style_key = str(style or "normal").strip().lower()
    prefix = ""
    if style_key in ("think", "thinking", "(.)"):
        prefix = "(.) "
    elif style_key in ("shout", "spiky", "(!)"):
        prefix = "(!) "
    full = f"{prefix}{cleaned}"
    if len(full) > MAX_CHAT_SIZE:
        full = full[:MAX_CHAT_SIZE]
    # ``.say`` parses a single quoted argument, so a message beginning with '.'
    # or '\' can never be mistaken for a command by the server parser.
    return f".say {_quote(full)}"


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _int(value: Any, default: int | None = None) -> int:
    try:
        if value is None or value == "":
            if default is None:
                raise ValueError
            return default
        return int(value)
    except (TypeError, ValueError):
        if default is None:
            raise
        return default


def _quantity(value: Any, default: int = 1) -> int:
    quantity = _int(value, default)
    if quantity < 1:
        raise ValueError("Quantity must be at least 1.")
    return quantity


def _operation_id(value: Any) -> str:
    """Return a caller-supplied idempotency id or a fresh unique one."""

    text = str(value or "").strip()
    return text or f"bot-{uuid.uuid4().hex[:12]}"


def _target_kind(state: Any, resolved: Any) -> str:
    """Return ``prop``/``peep`` for a resolved state entity."""

    if not isinstance(resolved, dict):
        return ""
    target_id = resolved.get("id")
    if not target_id:
        return ""
    if any(prop.get("id") == target_id for prop in state.props):
        return "prop"
    if any(actor.get("id") == target_id for actor in [*state.occupants, *state.npcs]):
        return "peep"
    return ""


def _activity_controller(state: Any, activity: Any, kind: str = "") -> str:
    """Return a controller prop id for an activity, or '' for client minigames."""

    if not isinstance(activity, dict):
        activity = {}
    config = activity.get("config") if isinstance(activity.get("config"), dict) else {}
    controller = str(config.get("prop_instance_id") or "")
    if not controller and kind:
        room_activity = state.activities.get(kind) or {}
        controller = str(room_activity.get("controller") or "")
    if controller:
        resolved = state.find_prop(controller)
        if resolved is not None:
            return str(resolved.get("id") or controller)
    return ""


def _result_ok(result: Any) -> bool:
    return bool(getattr(result, "ok", False))


def _format_result(result: Any, success_fallback: str) -> str:
    if not _result_ok(result):
        code = getattr(result, "code", None) or "error"
        message = getattr(result, "message", None) or "Command rejected."
        return f"Command failed ({code}): {message}"
    payload = getattr(result, "payload", None)
    base = str(getattr(result, "message", None) or success_fallback)
    summary = _summarize_payload(payload if isinstance(payload, dict) else {})
    if summary:
        return f"{base}\n{summary}"
    return base


def _summarize_payload(payload: dict[str, Any]) -> str:
    """Render command payloads into concise, LLM-readable lines."""

    lines: list[str] = []
    if not payload:
        return ""

    entity = payload.get("entity")
    if isinstance(entity, dict):
        head = f"**{entity.get('label') or entity.get('id') or entity.get('kind')}**"
        if entity.get("kind"):
            head += f" [{entity['kind']}]"
        if entity.get("id"):
            head += f" (`{entity['id']}`)"
        if entity.get("description"):
            head += f" — {entity['description']}"
        lines.append(head)

    container = payload.get("container")
    if isinstance(container, dict):
        cards = container.get("cards") or []
        lines.append(f"**Container: {container.get('label') or container.get('instance_id')}** ({len(cards)} stacks)")
        for card in cards[:20]:
            definition = card.get("definition") if isinstance(card.get("definition"), dict) else {}
            lines.append(
                f"- {definition.get('label') or definition.get('id') or card.get('stack_id')} "
                f"`@card:{card.get('stack_id')}` x{card.get('quantity', 0)}"
            )

    activity = payload.get("activity")
    if isinstance(activity, dict):
        config = activity.get("config") if isinstance(activity.get("config"), dict) else {}
        line = f"**Activity opened: {activity.get('title')}** (`{activity.get('kind')}`)"
        if config.get("prop_instance_id"):
            line += f" · controller `@prop:{config['prop_instance_id']}`"
        if config.get("round_seconds"):
            line += f" · round {config['round_seconds']}s"
        if config.get("start_cost") is not None:
            line += f" · start cost {config['start_cost']}"
        if config.get("section"):
            line += f" · section {config['section']}"
        lines.append(line)
        recipes = config.get("recipes")
        if isinstance(recipes, list) and recipes:
            lines.append(f"Recipes ({len(recipes)}):")
            for recipe in recipes[:10]:
                if not isinstance(recipe, dict):
                    continue
                ingredients = ", ".join(
                    f"{item.get('label')} x{item.get('quantity')} (owned {item.get('owned', 0)})"
                    for item in recipe.get("ingredients") or []
                    if isinstance(item, dict)
                )
                outputs = ", ".join(
                    f"{item.get('label')} x{item.get('quantity')}"
                    for item in recipe.get("outputs") or []
                    if isinstance(item, dict)
                )
                lines.append(
                    f"- {recipe.get('label')} (`{recipe.get('id')}`) needs {ingredients or '?'} → {outputs or '?'}"
                )
    elif "activity" in payload and payload.get("activity") is None:
        lines.append("Activity closed.")

    round_payload = payload.get("round")
    if isinstance(round_payload, dict):
        lines.append(
            f"Round: {round_payload.get('kind') or '?'} · charged {round_payload.get('charged')} · "
            f"energy {round_payload.get('energy')}"
        )

    records = payload.get("records")
    if isinstance(records, dict):
        lines.append("Records: " + json.dumps(records, ensure_ascii=False)[:500])

    purchase = payload.get("purchase")
    if isinstance(purchase, dict):
        pack_card = purchase.get("pack_card") if isinstance(purchase.get("pack_card"), dict) else {}
        lines.append(
            f"Purchased pack `{purchase.get('pack_id')}` → {pack_card.get('label') or 'card'} "
            f"· {purchase.get('bops_spent', 0)} bops"
        )

    opened = payload.get("opened")
    if isinstance(opened, dict):
        cards = opened.get("cards") or []
        lines.append(f"Opened pack `{opened.get('pack_id')}`:")
        for card in cards[:10]:
            if isinstance(card, dict):
                lines.append(f"- {card.get('label')} (`{card.get('id')}`) · {card.get('rarity') or '?'}")

    dispense = payload.get("dispense")
    if isinstance(dispense, dict):
        lines.append(f"Dispensed: {dispense.get('label')} (`{dispense.get('card_id')}`)")

    unlock = payload.get("unlock")
    if isinstance(unlock, dict):
        lines.append(
            f"Unlocked prop `{unlock.get('prop_id')}` · {unlock.get('price', 0)} bops"
            + (" (replayed)" if unlock.get("replayed") else "")
        )

    tasks = payload.get("tasks")
    if isinstance(tasks, dict):
        active = tasks.get("active") or []
        completed = tasks.get("completed") or []
        lines.append(f"Tasks: {len(active)} active, {len(completed)} completed")
        for task in active[:6]:
            steps = task.get("steps") or []
            done = sum(1 for step in steps if step.get("complete"))
            lines.append(f"- {task.get('title')} (`{task.get('id')}`) {done}/{len(steps)}")
    task = payload.get("task")
    if isinstance(task, dict):
        lines.append(f"Task: {task.get('title')} (`{task.get('id')}`) — {task.get('status')}")

    journal = payload.get("journal")
    if isinstance(journal, dict):
        summary = journal.get("summary") or {}
        lines.append(
            f"Journal: {summary.get('memory_count', 0)} memories · "
            f"{summary.get('tasks_completed', 0)} tasks · {summary.get('kudos', 0)} kudos"
        )
        for memory in (journal.get("memories") or [])[-5:]:
            lines.append(f"- {memory.get('text')}")

    phone = payload.get("phone_messages")
    if isinstance(phone, dict):
        threads = phone.get("threads") or []
        messages = phone.get("messages") or []
        peers = phone.get("peers") or []
        lines.append(f"Phone: {len(threads)} threads · {len(peers)} peers · unread {phone.get('unread', 0)}")
        for thread in threads[:8]:
            lines.append(
                f"- {thread.get('peer_name') or thread.get('thread_key')} "
                f"({thread.get('unread', 0)} unread): {thread.get('preview')}"
            )
        for message in messages[-8:]:
            lines.append(f"- [{message.get('direction')}] {message.get('sender_name')}: {message.get('body')}")

    worlds = payload.get("worlds")
    if isinstance(worlds, list):
        lines.append(f"Worlds ({len(worlds)}):")
        for world in worlds[:10]:
            if not isinstance(world, dict):
                continue
            marker = " (current)" if world.get("current") else ""
            lines.append(
                f"- {world.get('label')} (`{world.get('id')}`) · "
                f"{world.get('users_online', 0)} online{marker}"
            )

    recipes = payload.get("recipes")
    if isinstance(recipes, list):
        lines.append(f"Recipes ({len(recipes)}):")
        for recipe in recipes[:10]:
            if not isinstance(recipe, dict):
                continue
            ingredients = ", ".join(
                f"{item.get('label')} x{item.get('quantity')}"
                for item in recipe.get("ingredients") or []
                if isinstance(item, dict)
            )
            lines.append(f"- {recipe.get('label')} (`{recipe.get('id')}`) needs {ingredients or '?'}")

    preview = payload.get("preview")
    if isinstance(preview, dict):
        lines.append(
            f"Recipe preview: {preview.get('label')} (`{preview.get('recipe_id')}`) · "
            f"energy {preview.get('energy_cost')}"
        )
        for ingredient in preview.get("ingredients") or []:
            stacks = ", ".join(
                f"`@card:{stack.get('stack_id')}` x{stack.get('quantity')}"
                for stack in ingredient.get("stacks") or []
                if isinstance(stack, dict)
            )
            lines.append(f"- {ingredient.get('label')} x{ingredient.get('quantity')} · {stacks}")

    craft = payload.get("craft")
    if isinstance(craft, dict):
        outputs = ", ".join(
            f"{item.get('label')} x{item.get('quantity')}"
            for item in craft.get("outputs") or []
            if isinstance(item, dict)
        )
        lines.append(f"Crafted: {craft.get('label')} → {outputs}")

    commands = payload.get("commands")
    if isinstance(commands, list):
        lines.append(f"Command catalog: {len(commands)} commands.")

    dialog = payload.get("dialog")
    if isinstance(dialog, dict):
        lines.append(f"Dialog with {dialog.get('peep_label')}: {dialog.get('text')}")
        for choice in dialog.get("choices") or []:
            suffix = " [unavailable]" if choice.get("disabled") else ""
            lines.append(f"[{choice.get('index')}] {choice.get('label')}{suffix}")
    elif "dialog" in payload and payload.get("dialog") is None:
        lines.append("Dialog ended.")

    sign_editor = payload.get("sign_editor")
    if isinstance(sign_editor, dict):
        surface = sign_editor.get("surface") or {}
        content = surface.get("content") if isinstance(surface.get("content"), dict) else {}
        lines.append(f"Sign text: {content.get('text') or '(blank)'}")

    light = payload.get("light")
    if isinstance(light, dict):
        lines.append(f"Light {'on' if light.get('on') else 'off'}: `@prop:{light.get('prop_id')}`")

    travel = payload.get("travel")
    if isinstance(travel, dict):
        lines.append(f"Travel: {travel.get('world_id')} → {travel.get('url')} (room {travel.get('room_id')})")

    rooms = payload.get("rooms")
    if isinstance(rooms, list):
        lines.append(f"Rooms: {len(rooms)}")
        for room in rooms[:10]:
            if isinstance(room, dict):
                lines.append(f"- {room.get('label') or room.get('id')} (`{room.get('id')}`)")

    packs = payload.get("packs")
    if isinstance(packs, list):
        lines.append(f"Packs: {len(packs)}")
        for pack in packs[:10]:
            if isinstance(pack, dict):
                lines.append(
                    f"- {pack.get('label')} (`{pack.get('id')}`) · {pack.get('price')} bops · {pack.get('size')} cards"
                )

    catalog = payload.get("catalog")
    if isinstance(catalog, list):
        lines.append(f"Catalog: {len(catalog)} entries")
        for entry in catalog[:12]:
            if isinstance(entry, dict):
                entry_id = entry.get("prop_id") or entry.get("id")
                lines.append(
                    f"- {entry.get('label') or entry_id} (`{entry_id}`)"
                    + (f" · {entry.get('price')} bops" if entry.get("price") is not None else "")
                )

    friends = payload.get("friends")
    if isinstance(friends, dict):
        for key, label in (("friends", "friends"), ("incoming", "incoming"), ("outgoing", "outgoing")):
            entries = friends.get(key) or []
            if entries:
                names = []
                for entry in entries[:12]:
                    if isinstance(entry, dict):
                        names.append(str(entry.get("username") or entry.get("name") or entry.get("account_id") or "?"))
                    else:
                        names.append(str(entry))
                lines.append(f"{label.title()}: " + ", ".join(names))

    titles = payload.get("titles")
    if isinstance(titles, dict):
        selection = titles.get("selection") if isinstance(titles.get("selection"), dict) else {}
        lines.append(
            f"Titles: {len(titles.get('unlocked') or [])} unlocked"
            + (f" · display: {selection.get('display_label')}" if selection.get("display_label") else "")
        )

    inventory = payload.get("inventory")
    if isinstance(inventory, list):
        lines.append(f"Inventory now has {len(inventory)} stacks.")

    user = payload.get("user")
    if isinstance(user, dict):
        counters = user.get("counters") if isinstance(user.get("counters"), dict) else {}
        bits: list[str] = []
        if counters:
            bits.append(
                f"energy {counters.get('energy')}/{counters.get('max_energy')} · "
                f"health {counters.get('health')}/{counters.get('max_health')} · "
                f"cleanliness {counters.get('cleanliness')}/{counters.get('max_cleanliness')}"
            )
        if user.get("level") is not None:
            bits.append(f"level {user.get('level')}")
        if user.get("bops") is not None:
            bits.append(f"bops {user.get('bops')}")
        if bits:
            lines.append("You: " + " · ".join(bits))
        friends = user.get("friends")
        if isinstance(friends, dict):
            for key, label in (("friends", "friends"), ("incoming", "incoming"), ("outgoing", "outgoing")):
                entries = friends.get(key) or []
                if entries:
                    names = [
                        str(entry.get("username") or entry.get("name") or entry.get("account_id") or "?")
                        if isinstance(entry, dict)
                        else str(entry)
                        for entry in entries[:12]
                    ]
                    lines.append(f"{label.title()}: " + ", ".join(names))

    if lines:
        return "\n".join(lines)
    snippet = json.dumps(payload, ensure_ascii=False)
    if len(snippet) > 700:
        snippet = snippet[:700] + "..."
    return f"payload={snippet}"


# ---------------------------------------------------------------------------
# Built-in tools
# ---------------------------------------------------------------------------


def register_builtin_tools(registry: ToolRegistry, runner: Any) -> set[str]:
    """Attach standard Tinyrooms + memory tools bound to a BotRunner."""

    state = runner.state

    async def tool_say(args: dict[str, Any]) -> str:
        try:
            command = _say_command(str(args.get("text") or ""), str(args.get("style") or "normal"))
        except ValueError as exc:
            return f"Error: {exc}"
        res = await runner.send_command(command)
        return _format_result(res, "Said it.")

    async def tool_look(args: dict[str, Any]) -> str:
        target = str(args.get("target") or "").strip()
        res = await runner.send_command(f".look {target}".strip())
        return _format_result(res, "Looked around.")

    async def tool_inspect(args: dict[str, Any]) -> str:
        target = str(args.get("target") or "").strip()
        if not target:
            return "Error: target is required (e.g. @prop:<id>, @card:<id>, @peep:<id>)."
        res = await runner.send_command(f".inspect {target}")
        return _format_result(res, f"Inspected {target}.")

    async def tool_list_commands(args: dict[str, Any]) -> str:
        needle = str(args.get("filter") or "").strip().lower()
        catalog = list(state.command_catalog)
        if not catalog:
            res = await runner.send_command(".help")
            if not _result_ok(res):
                return _format_result(res, "Command catalog unavailable.")
            payload = getattr(res, "payload", {}) or {}
            catalog = [dict(item) for item in payload.get("commands") or [] if isinstance(item, dict)]
            state.command_catalog = catalog
        rows = []
        for item in catalog:
            name = str(item.get("name") or "")
            summary = str(item.get("summary") or "")
            usage = str(item.get("usage") or "")
            haystack = f"{name} {summary} {usage} {item.get('help') or ''}".lower()
            if needle and needle not in haystack:
                continue
            rows.append(f"- `{usage or '.' + name}` — {summary}")
        if not rows:
            return "No matching commands."
        return "\n".join(rows[:60])

    async def tool_refresh(args: dict[str, Any]) -> str:
        full = _bool(args.get("full"))
        await runner._request_snapshot(full=full)
        await runner._refresh_profile()
        return "Snapshot and profile refresh requested."

    async def tool_move(args: dict[str, Any]) -> str:
        exit_id = _clean_handle(args.get("exit_id"), "@way:")
        if not exit_id:
            return "Error: exit_id is required."
        resolved = state.find_exit(exit_id)
        if resolved and resolved.get("id"):
            exit_id = str(resolved["id"])
        res = await runner.send_command(f".go {_way_handle(exit_id)}")
        return _format_result(res, f"Moved through {_way_handle(exit_id)}.")

    async def tool_travel(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "worlds").strip().lower()
        target = str(args.get("target") or "").strip()
        if action in ("worlds", "list"):
            res = await runner.send_command(".multiverse_worlds")
            return _format_result(res, "Worlds listed.")
        if action in ("goto", "peep"):
            if not target:
                return "Error: target is required for action 'goto'."
            handle = _peep_handle(target, state)
            res = await runner.send_command(f".goto {handle}")
            return _format_result(res, f"Travelled to {handle}.")
        if action in ("world", "travel", "multiverse"):
            if not target:
                return "Error: target world id is required."
            res = await runner.send_command(f".multiverse_travel {_clean_handle(target, '@world:')}")
            return _format_result(res, f"Travelling to world {target}.")
        return "Error: action must be worlds, goto, or world."

    async def tool_interact(args: dict[str, Any]) -> str:
        target = str(args.get("target") or "").strip()
        action = str(args.get("action") or "").strip()
        if not target or not action:
            return "Error: target and action are required."
        resolved = state.find_target(target)
        actions = state.quick_actions_for(resolved or target)
        command = ""
        if action.startswith("."):
            command = action
        elif action.isdigit():
            index = int(action)
            if 0 <= index < len(actions):
                command = str(actions[index].get("command") or "")
            else:
                return f"Error: action index {index} is out of range (0-{max(0, len(actions) - 1)})."
        else:
            wanted = action.casefold()
            for entry in actions:
                if str(entry.get("label") or "").casefold() == wanted:
                    command = str(entry.get("command") or "")
                    break
            if not command:
                for entry in actions:
                    if wanted in str(entry.get("label") or "").casefold():
                        command = str(entry.get("command") or "")
                        break
        if not command:
            # Fall back to a contextual quick action dispatch (.act <verb> <target>).
            handle = target
            if resolved and resolved.get("id"):
                kind = _target_kind(state, resolved)
                if kind:
                    handle = f"@{kind}:{resolved['id']}"
            command = f".act {action} {handle}"
        res = await runner.send_command(command)
        return _format_result(res, f"Did '{action}' on {target}.")

    async def tool_open_container(args: dict[str, Any]) -> str:
        prop_id = _resolve_prop_id(state, args.get("prop_id"))
        if not prop_id:
            return "Error: prop_id is required."
        res = await runner.send_command(f".open {_prop_handle(prop_id)}")
        return _format_result(res, f"Opened {_prop_handle(prop_id)}.")

    async def tool_take_from_container(args: dict[str, Any]) -> str:
        prop_id = _resolve_prop_id(state, args.get("prop_id"))
        stack_id = _resolve_card_id(state, args.get("stack_id"))
        if not prop_id or not stack_id:
            return "Error: prop_id and stack_id are required."
        quantity = _quantity(args.get("quantity"), 1)
        res = await runner.send_command(
            f".take {_prop_handle(prop_id)} {_card_handle(stack_id)} {quantity}"
        )
        return _format_result(res, f"Took {quantity} from {_prop_handle(prop_id)}.")

    async def tool_card_action(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip().lower()
        raw_stack = str(args.get("stack_id") or "").strip()
        card = _card_handle(_resolve_card_id(state, raw_stack)) if raw_stack else ""
        if action in ("pickup", "pick", "take"):
            if not card:
                return "Error: stack_id is required."
            quantity = _quantity(args.get("quantity"), 1)
            command = f".pickup {card} {quantity}"
        elif action == "drop":
            if not card:
                return "Error: stack_id is required."
            quantity = _quantity(args.get("quantity"), 1)
            command = f".drop {card} {quantity}"
            into = str(args.get("into_prop_id") or "").strip()
            if into:
                command += f" {_prop_handle(_resolve_prop_id(state, into))}"
            elif any(args.get(key) is not None for key in ("x", "y", "z")):
                x = float(args.get("x", 50))
                y = float(args.get("y", 50))
                z = float(args.get("z", 0))
                command += f" {x:g} {y:g} {z:g}"
        elif action in ("equip", "unequip"):
            if not card:
                return "Error: stack_id is required."
            command = f".{action} {card}"
        elif action in ("use", "emote"):
            if not card:
                return "Error: stack_id is required."
            command = f".{action} {card}"
            target = str(args.get("target") or "").strip()
            if action == "use" and target:
                resolved = state.find_target(target)
                kind = _target_kind(state, resolved)
                if kind:
                    target = f"@{kind}:{resolved['id']}"
                elif not target.startswith("@"):
                    target = f"@{target}"
                command += f" {target}"
        elif action == "sell":
            if not card:
                return "Error: stack_id is required."
            quantity = _quantity(args.get("quantity"), 1)
            command = f".sell {card} {quantity}"
        elif action == "split":
            if not card:
                return "Error: stack_id is required."
            quantity = _quantity(args.get("quantity"), 1)
            command = f".split {card} {quantity}"
        elif action == "merge":
            other = str(args.get("other_stack_id") or "").strip()
            if not card or not other:
                return "Error: stack_id and other_stack_id are required."
            quantity = _quantity(args.get("quantity"), 1)
            command = f".merge {card} {_card_handle(_resolve_card_id(state, other))} {quantity}"
        elif action == "open_pack":
            if not card:
                return "Error: stack_id is required."
            operation_id = _operation_id(args.get("operation_id"))
            command = f".open_pack {card} {_quote(operation_id)}"
        elif action == "skill":
            if not card:
                return "Error: stack_id is required."
            slot = _int(args.get("slot"), 0)
            command = f".skill {card} {slot}"
        elif action == "unskill":
            slot = _int(args.get("slot"), 0)
            command = f".unskill {slot}"
        else:
            return (
                "Error: action must be one of pickup, drop, equip, unequip, use, emote, "
                "sell, split, merge, open_pack, skill, unskill."
            )
        res = await runner.send_command(command)
        return _format_result(res, f"Card action '{action}' done.")

    async def tool_dialog(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip().lower()
        if action == "talk":
            peep_id = str(args.get("peep_id") or "").strip()
            if not peep_id:
                return "Error: peep_id is required."
            handle = _peep_handle(peep_id, state)
            res = await runner.send_command(f".talk {handle}")
            return _format_result(res, f"Talking to {handle}.")
        if action == "choose":
            index = _int(args.get("index"), 0)
            res = await runner.send_command(f".dialog {index}")
            return _format_result(res, f"Chose dialog option {index}.")
        if action == "end":
            res = await runner.send_command(".dialog_end")
            return _format_result(res, "Dialog ended.")
        return "Error: action must be talk, choose, or end."

    async def tool_activity(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip().lower()
        kind = str(args.get("kind") or "").strip()
        if action in ("join", "play"):
            if not kind:
                return "Error: kind is required (the activity kind or controller prop id)."
            replace = " replace" if _bool(args.get("replace")) else ""
            res = await runner.send_command(f".play {kind}{replace}")
            text = _format_result(res, f"Opened activity {kind}.")
            payload = getattr(res, "payload", {}) or {}
            opened = payload.get("activity") if isinstance(payload, dict) else None
            if isinstance(opened, dict) and not _activity_controller(state, opened, kind):
                text += (
                    "\nNOTE: this activity has no controller prop, so it is a client-side minigame. "
                    "A headless bot cannot play its rounds; consider `activity cancel`."
                )
            return text
        if action == "start":
            current = state.activity or {}
            if not current:
                return "Error: no activity is open. Join one first."
            if not _activity_controller(state, current, str(current.get("kind") or "")):
                return (
                    "Error: this activity is a client-side minigame with no controller prop. "
                    "Starting rounds headless only wastes Energy. Use `activity cancel` and pick a "
                    "controller-bound activity instead."
                )
            res = await runner.send_command(".activity_start")
            return _format_result(res, "Started an activity round.")
        if action == "input":
            value = str(args.get("input") or "").strip()
            if not value:
                return "Error: input is required."
            controller = str(args.get("controller") or "").strip()
            if not controller:
                config = (state.activity or {}).get("config") or {}
                controller = str(config.get("prop_instance_id") or "")
            if not controller and kind:
                controller = str((state.activities.get(kind) or {}).get("controller") or "")
            if not controller:
                return "Error: controller is required (open an activity bound to a controller prop)."
            controller_id = _resolve_prop_id(state, controller)
            actions = state.quick_actions_for(f"@prop:{controller_id}")
            wanted = value.casefold()
            authored = next(
                (
                    entry
                    for entry in actions
                    if str(entry.get("label") or "").casefold() == wanted
                    or wanted in str(entry.get("label") or "").casefold()
                ),
                None,
            )
            if authored is None:
                authored = next(
                    (
                        entry
                        for entry in actions
                        if wanted in str(entry.get("command") or "").casefold()
                    ),
                    None,
                )
            if authored is not None:
                command = str(authored.get("command") or "")
                res = await runner.send_command(command)
                return _format_result(res, f"Used controller action '{authored.get('label')}'.")
            if any(char.isspace() for char in value):
                available = ", ".join(
                    f"{entry.get('label')} (`{entry.get('command')}`)" for entry in actions
                ) or "none listed"
                return (
                    "Error: activity input must be a single token. "
                    f"Available controller actions: {available}"
                )
            res = await runner.send_command(
                f".activity_input {value} {_prop_handle(controller_id)}"
            )
            return _format_result(res, f"Sent activity input '{value}'.")
        if action in ("cancel", "close", "leave"):
            res = await runner.send_command(".cancel")
            return _format_result(res, "Closed the activity.")
        if action == "records":
            if not kind:
                kind = str((state.activity or {}).get("kind") or "")
            if not kind:
                return "Error: kind is required."
            res = await runner.send_command(f".activity_records {kind}")
            return _format_result(res, f"Loaded records for {kind}.")
        return "Error: action must be join, start, input, cancel, or records."

    async def tool_tasks(args: dict[str, Any]) -> str:
        task_id = str(args.get("task_id") or "").strip()
        command = f".task {task_id}" if task_id else ".tasks"
        res = await runner.send_command(command)
        return _format_result(res, "Tasks loaded.")

    async def tool_journal(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "list").strip().lower()
        text = str(args.get("text") or "").strip()
        memory_id = _clean_handle(args.get("memory_id"), "@memory:")
        if action in ("list", "memories"):
            command = ".memories"
            fallback = "Journal loaded."
        elif action == "new":
            if not text:
                return "Error: text is required."
            command = f".memory_new {text}"
            fallback = "Memory saved."
        elif action == "edit":
            if not memory_id or not text:
                return "Error: memory_id and text are required."
            command = f".memory_edit @memory:{memory_id} {text}"
            fallback = "Memory edited."
        elif action == "delete":
            if not memory_id:
                return "Error: memory_id is required."
            command = f".memory_delete @memory:{memory_id}"
            fallback = "Memory deleted."
        else:
            return "Error: action must be list, new, edit, or delete."
        res = await runner.send_command(command)
        return _format_result(res, fallback)

    async def tool_social(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip().lower()
        target = str(args.get("target") or "").strip()
        message = str(args.get("message") or "").strip()
        thread = str(args.get("thread") or "").strip()
        if action in ("friend_add", "friend_accept", "friend_decline", "friend_cancel", "friend_remove", "friend_list"):
            sub = action.split("_", 1)[1]
            if sub != "list" and not target:
                return "Error: target is required."
            handle = _peep_handle(target, state)
            command = f".friend {sub}" + (f" {handle}" if target and sub != "list" else "")
            res = await runner.send_command(command)
            return _format_result(res, f"Friend action '{sub}' done.")
        if action in ("pin", "unpin"):
            if not target:
                return "Error: target is required."
            state_value = "on" if action == "pin" else "off"
            res = await runner.send_command(f".pin_peep {_peep_handle(target, state)} {state_value}")
            return _format_result(res, f"Peep {'pinned' if action == 'pin' else 'unpinned'}.")
        if action == "phone_list":
            res = await runner.send_command(".phone_msg list")
            return _format_result(res, "Phone inbox loaded.")
        if action == "phone_peers":
            res = await runner.send_command(".phone_msg peers")
            return _format_result(res, "Phone peers loaded.")
        if action == "phone_read":
            if not thread:
                return "Error: thread is required."
            res = await runner.send_command(f".phone_msg read {thread}")
            return _format_result(res, f"Read thread {thread}.")
        if action == "phone_open":
            if not thread:
                return "Error: thread is required."
            res = await runner.send_command(f".phone_msg open {thread}")
            return _format_result(res, f"Opened thread {thread}.")
        if action == "phone_send":
            if not target or not message:
                return "Error: target username and message are required."
            recipient = target if target.startswith("@") else f"@{target}"
            res = await runner.send_command(f".phone_msg send {recipient} {_quote(message)}")
            return _format_result(res, f"Sent phone message to {recipient}.")
        return (
            "Error: action must be friend_add, friend_accept, friend_decline, friend_cancel, "
            "friend_remove, friend_list, pin, unpin, phone_list, phone_peers, phone_read, "
            "phone_open, or phone_send."
        )

    async def tool_shop(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip().lower()
        section = str(args.get("section") or "").strip().lower()
        if action == "claim_bops":
            res = await runner.send_command(".claim_bops")
            return _format_result(res, "Claimed Bops.")
        if action == "level_up":
            res = await runner.send_command(".level_up")
            return _format_result(res, "Levelled up.")
        if action == "shop":
            command = ".shop" + (f" {section}" if section in ("cards", "props") else "")
            res = await runner.send_command(command)
            return _format_result(res, "Shop loaded.")
        if action == "packs":
            res = await runner.send_command(".packs")
            return _format_result(res, "Packs loaded.")
        if action == "buy_pack":
            pack_id = str(args.get("pack_id") or "").strip()
            operation_id = _operation_id(args.get("operation_id"))
            if not pack_id:
                return "Error: pack_id is required."
            res = await runner.send_command(f".buy_pack {pack_id} {_quote(operation_id)}")
            return _format_result(res, f"Bought pack {pack_id}.")
        if action == "prop_shop":
            res = await runner.send_command(".prop_shop")
            return _format_result(res, "Prop shop loaded.")
        if action == "prop_catalog":
            res = await runner.send_command(".prop_catalog")
            return _format_result(res, "Prop catalog loaded.")
        if action == "buy_prop":
            prop_id = str(args.get("prop_id") or "").strip()
            if not prop_id:
                return "Error: prop_id is required."
            res = await runner.send_command(f".buy_prop {prop_id}")
            return _format_result(res, f"Bought prop {prop_id}.")
        return (
            "Error: action must be claim_bops, level_up, shop, packs, buy_pack, "
            "prop_shop, prop_catalog, or buy_prop."
        )

    async def tool_craft(args: dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip().lower()
        prop_id = str(args.get("prop_id") or "").strip()
        recipe_id = str(args.get("recipe_id") or "").strip()
        if action == "station":
            if not prop_id:
                return "Error: prop_id is required."
            res = await runner.send_command(f".craft {_prop_handle(_resolve_prop_id(state, prop_id))}")
            return _format_result(res, "Crafting station opened.")
        if action == "preview":
            if not recipe_id:
                return "Error: recipe_id is required."
            res = await runner.send_command(f".craft_preview {recipe_id}")
            return _format_result(res, f"Previewed recipe {recipe_id}.")
        if action == "make":
            if not recipe_id:
                return "Error: recipe_id is required."
            raw = args.get("stacks")
            selections: list[str] = []
            if isinstance(raw, str):
                raw = [part for part in raw.replace(",", " ").split() if part]
            if isinstance(raw, list):
                for entry in raw:
                    token = str(entry).strip()
                    if not token:
                        continue
                    token = _clean_handle(token, "@card:")
                    selections.append(token)
            if not selections:
                return "Error: stacks is required (e.g. ['<stack_id>:<qty>'])."
            res = await runner.send_command(f".craft_make {recipe_id} " + " ".join(selections))
            return _format_result(res, f"Crafted {recipe_id}.")
        return "Error: action must be station, preview, or make."

    async def tool_edit_sign(args: dict[str, Any]) -> str:
        prop_id = _resolve_prop_id(state, args.get("prop_id"))
        text = str(args.get("text") or "").strip()
        if not prop_id:
            return "Error: prop_id is required."
        if runner.http_actions is None or not state.room_id:
            return "Error: HTTP actions unavailable (not connected)."
        await runner.http_actions.edit_sign(state.room_id, prop_id, text)
        return f"Updated sign @prop:{prop_id}."

    async def tool_memory_append(args: dict[str, Any]) -> str:
        note = str(args.get("note") or "").strip()
        return runner.memory.append_note(note)

    async def tool_memory_update(args: dict[str, Any]) -> str:
        section = str(args.get("section") or "").strip()
        content = str(args.get("content") or "").strip()
        return runner.memory.update_section(section, content)

    async def tool_wait(args: dict[str, Any]) -> str:
        reason = str(args.get("reason") or "observing").strip()
        return f"Waiting ({reason})."

    async def tool_run_command(args: dict[str, Any]) -> str:
        cmd = str(args.get("command") or "").strip()
        if not cmd:
            return "Error: command is required."
        if cmd.startswith("\\"):
            return "Error: admin console commands (\\) are not allowed for autonomous turns."
        if not cmd.startswith("."):
            cmd = "." + cmd
        res = await runner.send_command(cmd)
        return _format_result(res, f"Executed {cmd}")

    registry.register(
        "say",
        "Speak in the current Tinyrooms room (max 280 chars). Use this instead of run_command for chat.",
        {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Message to say (<= 280 chars)."},
                "style": {
                    "type": "string",
                    "enum": ["normal", "think", "shout"],
                    "description": "Bubble style: normal, think (.), or shout (!).",
                },
            },
            "required": ["text"],
        },
        tool_say,
    )
    registry.register(
        "look",
        "Look at the room, or at a visible target for detailed metadata. Targets: @prop:<id>, @card:<id>, @peep:<id>, @way:<id>.",
        {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Optional handle from the perception digest."},
            },
        },
        tool_look,
    )
    registry.register(
        "inspect",
        "Inspect a prop, card, peep, or exit for its full description and metadata.",
        {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Handle such as @prop:<id>, @card:<id>, or @peep:<id>."},
            },
            "required": ["target"],
        },
        tool_inspect,
    )
    registry.register(
        "list_commands",
        "Search the world's command catalog (including world/mod commands) loaded from .help.",
        {
            "type": "object",
            "properties": {
                "filter": {"type": "string", "description": "Optional substring to filter names, usage, or summaries."},
            },
        },
        tool_list_commands,
    )
    registry.register(
        "refresh",
        "Force a fresh room snapshot and profile refresh when your perception feels stale.",
        {
            "type": "object",
            "properties": {
                "full": {
                    "type": "boolean",
                    "description": "True for a full layout snapshot; false for a revision-gated refresh.",
                },
            },
        },
        tool_refresh,
    )
    registry.register(
        "move",
        "Move to an adjacent room through an exit listed in your perception digest.",
        {
            "type": "object",
            "properties": {
                "exit_id": {"type": "string", "description": "Exit ID (with or without @way: prefix)."},
            },
            "required": ["exit_id"],
        },
        tool_move,
    )
    registry.register(
        "travel",
        "Multiverse travel: list worlds, go to a peep, or travel to a world by id.",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["worlds", "goto", "world"], "description": "Travel action."},
                "target": {"type": "string", "description": "World id for 'world', or peep handle/username for 'goto'."},
            },
            "required": ["action"],
        },
        tool_travel,
    )
    registry.register(
        "interact",
        "Run an authored quick action on a prop, NPC, or player (open, sign, pet, search, dispense, activity inputs). "
        "Use the action labels or commands listed in the perception digest.",
        {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Target handle from the digest."},
                "action": {
                    "type": "string",
                    "description": "Quick-action label, 0-based index, or exact dot-command from the digest.",
                },
            },
            "required": ["target", "action"],
        },
        tool_interact,
    )
    registry.register(
        "open_container",
        "Open a container prop and list the card stacks inside it.",
        {
            "type": "object",
            "properties": {
                "prop_id": {"type": "string", "description": "Container prop instance id (with or without @prop:)."},
            },
            "required": ["prop_id"],
        },
        tool_open_container,
    )
    registry.register(
        "take_from_container",
        "Take cards out of an open container prop into your inventory.",
        {
            "type": "object",
            "properties": {
                "prop_id": {"type": "string", "description": "Container prop instance id."},
                "stack_id": {"type": "string", "description": "Card stack id inside the container."},
                "quantity": {"type": "integer", "description": "How many to take (default 1)."},
            },
            "required": ["prop_id", "stack_id"],
        },
        tool_take_from_container,
    )
    registry.register(
        "card_action",
        "Interact with a card stack: pickup, drop, equip, unequip, use, emote, sell, split, merge, open_pack, skill, unskill.",
        {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "pickup",
                        "drop",
                        "equip",
                        "unequip",
                        "use",
                        "emote",
                        "sell",
                        "split",
                        "merge",
                        "open_pack",
                        "skill",
                        "unskill",
                    ],
                },
                "stack_id": {"type": "string", "description": "Card stack id (with or without @card:)."},
                "quantity": {"type": "integer", "description": "Quantity for pickup/drop/sell/split/merge."},
                "target": {"type": "string", "description": "Target peep/prop for use."},
                "into_prop_id": {"type": "string", "description": "Drop into this container prop instead of the floor."},
                "x": {"type": "number", "description": "Drop position x (0-100)."},
                "y": {"type": "number", "description": "Drop position y (0-100)."},
                "z": {"type": "number", "description": "Drop position z (0-50)."},
                "other_stack_id": {"type": "string", "description": "Other stack for merge."},
                "slot": {"type": "integer", "description": "Skill slot index for skill/unskill."},
                "operation_id": {"type": "string", "description": "Idempotency id for open_pack."},
            },
            "required": ["action"],
        },
        tool_card_action,
    )
    registry.register(
        "dialog",
        "Talk to an NPC, choose a numbered dialog option, or end the conversation.",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["talk", "choose", "end"]},
                "peep_id": {"type": "string", "description": "NPC id for talk."},
                "index": {"type": "integer", "description": "0-based dialog choice index for choose."},
            },
            "required": ["action"],
        },
        tool_dialog,
    )
    registry.register(
        "activity",
        "Join, start, play, or close a room activity. Use controller props for .activity_input.",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["join", "start", "input", "cancel", "records"]},
                "kind": {"type": "string", "description": "Activity kind, e.g. chess or paintball."},
                "input": {"type": "string", "description": "Activity input verb for action 'input'."},
                "controller": {"type": "string", "description": "Controller prop id; defaults to the open activity's controller."},
                "replace": {"type": "boolean", "description": "Replace an already open activity when joining."},
            },
            "required": ["action"],
        },
        tool_activity,
    )
    registry.register(
        "tasks",
        "List your active/completed journal tasks, or view one task by id.",
        {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Optional task id to view in detail."},
            },
        },
        tool_tasks,
    )
    registry.register(
        "journal",
        "Manage Tinyrooms' in-game journal memories (separate from your MEMORY.md).",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "new", "edit", "delete"]},
                "text": {"type": "string", "description": "Memory text for new/edit."},
                "memory_id": {"type": "string", "description": "Memory id for edit/delete."},
            },
            "required": ["action"],
        },
        tool_journal,
    )
    registry.register(
        "social",
        "Friends, peep pinning, and phone messages.",
        {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "friend_add",
                        "friend_accept",
                        "friend_decline",
                        "friend_cancel",
                        "friend_remove",
                        "friend_list",
                        "pin",
                        "unpin",
                        "phone_list",
                        "phone_peers",
                        "phone_read",
                        "phone_open",
                        "phone_send",
                    ],
                },
                "target": {"type": "string", "description": "Peep handle/username for friend/pin, or recipient for phone_send."},
                "message": {"type": "string", "description": "Phone message body."},
                "thread": {"type": "string", "description": "Phone thread key for read/open."},
            },
            "required": ["action"],
        },
        tool_social,
    )
    registry.register(
        "shop",
        "Claim Bops, level up, browse the shop/packs, buy packs, and unlock props.",
        {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "claim_bops",
                        "level_up",
                        "shop",
                        "packs",
                        "buy_pack",
                        "prop_shop",
                        "prop_catalog",
                        "buy_prop",
                    ],
                },
                "section": {"type": "string", "enum": ["cards", "props"], "description": "Shop section."},
                "pack_id": {"type": "string", "description": "Pack id for buy_pack."},
                "operation_id": {"type": "string", "description": "Idempotency id for buy_pack."},
                "prop_id": {"type": "string", "description": "Prop definition id for buy_prop."},
            },
            "required": ["action"],
        },
        tool_shop,
    )
    registry.register(
        "craft",
        "Use a crafting station: open it, preview a recipe, or craft with explicit stack selections.",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["station", "preview", "make"]},
                "prop_id": {"type": "string", "description": "Crafting station prop id for station."},
                "recipe_id": {"type": "string", "description": "Recipe id for preview/make."},
                "stacks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ingredient selections as '<stack_id>:<quantity>'.",
                },
            },
            "required": ["action"],
        },
        tool_craft,
    )
    registry.register(
        "edit_sign",
        "Write text onto an editable sign prop. Sign writes use the world's HTTP surface endpoint; everything else uses commands.",
        {
            "type": "object",
            "properties": {
                "prop_id": {"type": "string", "description": "Sign prop instance ID."},
                "text": {"type": "string", "description": "New text for the sign."},
            },
            "required": ["prop_id", "text"],
        },
        tool_edit_sign,
    )
    registry.register(
        "memory_append",
        "Append a timestamped note to your persistent MEMORY.md file.",
        {
            "type": "object",
            "properties": {
                "note": {"type": "string", "description": "Concise fact, person, or goal to remember."},
            },
            "required": ["note"],
        },
        tool_memory_append,
    )
    registry.register(
        "memory_update",
        "Create or replace a named Markdown section in your persistent MEMORY.md file.",
        {
            "type": "object",
            "properties": {
                "section": {"type": "string", "description": "Section heading (e.g., 'Friends', 'Current Goal')."},
                "content": {"type": "string", "description": "Markdown body for that section."},
            },
            "required": ["section", "content"],
        },
        tool_memory_update,
    )
    registry.register(
        "wait",
        "Choose to stay quiet and observe without performing any game action this turn.",
        {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "description": "Brief internal reason for staying quiet."},
            },
        },
        tool_wait,
    )
    registry.register(
        "run_command",
        "Run any Tinyrooms dot-command from the full command reference (world/mod commands included). "
        "Prefer the dedicated tools for common actions.",
        {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Tinyrooms dot-command starting with '.'."},
            },
            "required": ["command"],
        },
        tool_run_command,
    )

    return {
        "say",
        "look",
        "inspect",
        "list_commands",
        "refresh",
        "move",
        "travel",
        "interact",
        "open_container",
        "take_from_container",
        "card_action",
        "dialog",
        "activity",
        "tasks",
        "journal",
        "social",
        "shop",
        "craft",
        "edit_sign",
        "memory_append",
        "memory_update",
        "wait",
        "run_command",
    }
