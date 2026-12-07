"""Optional Python behavior hooks for this Tinyrooms bot.

This module lets you combine deterministic Python logic with LLM-driven turns.
All functions below are optional — remove or customize any you don't need.
Hot-reloadable via `automata reload <bot>` or the Web UI.
"""

from __future__ import annotations

from typing import Any


async def on_start(ctx: Any) -> None:
    """Called once the bot connects to Tinyrooms."""
    ctx.log(f"{ctx.username} behavior hooks active.")


async def on_event(ctx: Any, event: dict[str, Any]) -> str:
    """Intercept every incoming room.event before the LLM attention filter.

    Return:
      - "pass": let the default attention filter decide whether to wake the LLM
      - "wake_llm": force an LLM turn immediately (after debounce)
      - "suppress": ignore this event for LLM waking (handled in code)
    """
    # Example: automatically accept incoming friend requests in code without waking the LLM
    if event.get("type") == "toast":
        msg = str(event.get("message") or "").lower()
        if "friend request" in msg:
            ctx.log("Noticed friend request toast.")
    return "pass"


async def on_tick(ctx: Any) -> None:
    """Called every ~5 seconds while online. Use for periodic state machines or patrols."""
    pass


def register_tools(ctx: Any, registry: Any) -> None:
    """Register custom bot-specific tools callable by the LLM."""
    pass


def extra_context(ctx: Any) -> str:
    """Return optional extra text injected into the LLM system prompt each turn."""
    known = len(ctx.state.known_rooms)
    return f"Discovered rooms so far: {known}."
