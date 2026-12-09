"""Optional Python behavior hooks for this Tinyrooms bot.

This module lets you combine deterministic Python logic with LLM-driven turns.
All functions below are optional — remove or customize any you don't need.
Hot-reloadable via `automata reload <bot>` or the Web UI.

The `ctx.state` object mirrors the full WebSocket snapshot: `props`, `npcs`,
`occupants`, `room_cards`, `inventory`, `activities`, `tasks`, `journal`,
`containers`, `dialog`, and more. Events use the server's real field names
(e.g. `toast.text`, `presence.enter.occupant`, `room.activity.state`).
"""

from __future__ import annotations

from typing import Any


async def on_start(ctx: Any) -> None:
    """Called once the bot connects to Tinyrooms."""
    ctx.log(
        f"{ctx.username} behavior hooks active in {ctx.state.room_label or '?'} "
        f"({len(ctx.state.props)} props, {len(ctx.state.activities)} activities)."
    )


async def on_event(ctx: Any, event: dict[str, Any]) -> str:
    """Intercept every incoming room.event before the LLM attention filter.

    Return:
      - "pass": let the default attention filter decide whether to wake the LLM
      - "wake_llm": force an LLM turn immediately (after debounce)
      - "suppress": ignore this event for LLM waking (handled in code)
    """
    ev_type = str(event.get("type") or "")

    # Example: notice friend requests in code without waking the LLM.
    if ev_type == "toast":
        text = str(event.get("text") or "").lower()
        if "friend request" in text:
            ctx.log("Noticed a friend request toast.")

    # Example: log activity phase changes for debugging.
    if ev_type == "room.activity.state":
        state = event.get("state") or {}
        ctx.log(f"Activity {event.get('kind')}: phase={state.get('phase')} round={state.get('round')}")

    # Example: react immediately when someone speaks your name.
    if ev_type == "chat.message":
        text = str(event.get("text") or "").lower()
        if ctx.username.lower() in text:
            return "wake_llm"

    return "pass"


async def on_tick(ctx: Any) -> None:
    """Called every ~5 seconds while online. Use for periodic state machines."""
    # Example: remember the last activity phase you saw.
    for kind, activity in ctx.activities.items():
        state = activity.get("state") or {}
        phase = state.get("phase")
        if phase and ctx.scratch.get(f"phase:{kind}") != phase:
            ctx.scratch[f"phase:{kind}"] = phase
            ctx.log(f"{kind} is now in phase {phase}.")


def register_tools(ctx: Any, registry: Any) -> None:
    """Register custom bot-specific tools callable by the LLM."""

    async def tool_room_overview(args: dict[str, Any]) -> str:
        state = ctx.state
        lines = [f"Room: {state.room_label} ({state.room_id})"]
        lines.append(
            f"Props: {len(state.props)} · Floor cards: {len(state.room_cards)} · "
            f"Inventory: {len(state.inventory)} · Players: {len(state.other_occupants())} · "
            f"NPCs: {len(state.npcs)} · Activities: {', '.join(state.activities) or 'none'}"
        )
        if state.dialog:
            lines.append(f"Dialog with {state.dialog.get('peep_label')}: {state.dialog.get('text')}")
        active = state.tasks.get("active") or []
        if active:
            lines.append("Tasks: " + ", ".join(str(task.get("title")) for task in active[:5]))
        return "\n".join(lines)

    registry.register(
        "room_overview",
        "Summarize the current room, activity, task, and dialog state.",
        {"type": "object", "properties": {}},
        tool_room_overview,
    )


def extra_context(ctx: Any) -> str:
    """Return optional extra text injected into the LLM system prompt each turn."""
    state = ctx.state
    bits = [f"Discovered rooms so far: {len(state.known_rooms)}."]
    if state.activities:
        bits.append("Room activities: " + ", ".join(state.activities) + ".")
    active = state.tasks.get("active") or []
    if active:
        bits.append("Active tasks: " + ", ".join(str(task.get("title")) for task in active[:5]) + ".")
    return " ".join(bits)
