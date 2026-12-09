"""System prompt and turn-context builders for Tinyrooms bots."""

from __future__ import annotations

from typing import Any


def _clip(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_system_prompt(
    *,
    skill_text: str,
    soul_text: str,
    memory_text: str,
    extra_skills: list[str] | None = None,
    extra_context: str = "",
    tool_names: list[str] | None = None,
) -> str:
    sections: list[str] = []

    if soul_text.strip():
        sections.append("# Your Soul & Persona (SOUL.md)\n" + soul_text.strip())

    if skill_text.strip():
        sections.append(skill_text.strip())

    for idx, extra in enumerate(extra_skills or [], start=1):
        if extra.strip():
            sections.append(f"# Additional Skill #{idx}\n" + extra.strip())

    if memory_text.strip():
        sections.append("# Your Persistent Memory (MEMORY.md)\n" + memory_text.strip())
    else:
        sections.append("# Your Persistent Memory (MEMORY.md)\n(empty — use memory_append to save important memories)")

    if extra_context.strip():
        sections.append("# Active Behavior State\n" + extra_context.strip())

    tools = ", ".join(f"`{name}`" for name in (tool_names or []))
    tool_line = (
        f"Always act via the provided tools ({tools}). "
        if tools
        else "Always act via the provided tools. "
    )
    sections.append(
        "# Turn Instructions\n"
        "You are taking one autonomous turn in Tinyrooms. "
        + tool_line
        + "Read your perception digest carefully: it lists the exact handles (`@prop:`, `@card:`, `@peep:`, "
        "`@way:`) and the quick actions available on every prop, NPC, and player. "
        "Prefer dedicated tools over raw commands; use `run_command` only for actions without a dedicated tool. "
        "When an activity is open or offered in the room, consider joining or playing it if it fits your persona. "
        "Do not output raw tool JSON in normal text. If nothing requires action right now, call `wait(reason)`."
    )

    return "\n\n---\n\n".join(sections)


def _describe_event(event: dict[str, Any]) -> str:
    etype = str(event.get("type") or "event")
    if etype == "chat.message":
        speaker = event.get("speaker_label") or event.get("speaker") or "?"
        style = str(event.get("style") or "normal")
        prefix = {"thinking": "(thinking) ", "spiky": "(shouting) "}.get(style, "")
        return f"[chat] {speaker}: {prefix}{event.get('text') or ''}"
    if etype == "presence.enter":
        occ = event.get("occupant") or {}
        who = occ.get("label") or occ.get("username") or event.get("label") or event.get("username") or "?"
        source = event.get("source_room_label")
        return f"[enter] {who} entered the room" + (f" from {source}" if source else "")
    if etype == "presence.leave":
        who = event.get("label") or event.get("username") or "?"
        return f"[leave] {who} left the room"
    if etype == "peep.enter":
        npc = event.get("npc") or {}
        return f"[npc] {npc.get('label') or event.get('label') or event.get('peep_id')} arrived"
    if etype == "peep.leave":
        return f"[npc] {event.get('label') or event.get('peep_id')} left"
    if etype == "emote.bubble":
        bubble = event.get("bubble") if isinstance(event.get("bubble"), dict) else {}
        return f"[emote] {event.get('source')}: {bubble.get('text') or ''}"
    if etype == "phone.message":
        return f"[phone] from {event.get('sender_name') or '?'}: {event.get('body') or event.get('preview') or ''}"
    if etype == "toast":
        return f"[notice] {event.get('text') or event.get('message') or ''}"
    if etype == "dialog.updated":
        dialog = event.get("dialog") or {}
        if not dialog:
            return "[dialog] conversation ended"
        return f"[dialog] {dialog.get('peep_label') or 'NPC'}: {dialog.get('text') or ''}"
    if etype == "activity.started":
        return f"[activity] started: {(event.get('activity') or {}).get('title')}"
    if etype == "activity.closed":
        return f"[activity] closed: {(event.get('activity') or {}).get('title')}"
    if etype == "room.activity.state":
        return f"[activity] '{event.get('kind')}' state changed: {_clip(event.get('state'))}"
    if etype == "room.activity.delta":
        return f"[activity] '{event.get('kind')}' tick"
    if etype == "task.updated":
        tasks = event.get("tasks") or {}
        return f"[tasks] updated: {len(tasks.get('active') or [])} active"
    if etype == "visible.rejection":
        return f"[rejected] {event.get('message')}"
    if etype == "cutscene.play":
        return f"[cutscene] {(event.get('cutscene') or {}).get('title') or 'playing'}"
    if etype == "room.prop.updated":
        return f"[prop] changed: {(event.get('prop') or {}).get('id')}"
    if etype == "room.prop.surface":
        return f"[prop] surface changed: {event.get('prop_id')}"
    if etype == "prop.unlocked":
        return f"[prop] unlocked: {event.get('prop_id')}"
    if etype == "action.log":
        return f"[action] {event.get('source')}: {event.get('text')}"
    if etype == "manual.wake":
        return f"[operator hint] {event.get('hint') or 'Take a turn'}"
    summary = event.get("message") or event.get("text") or ""
    return f"[{etype}] {_clip(summary)}".rstrip()


def build_turn_user_message(
    *,
    perception_digest: str,
    trigger_reason: str,
    recent_events: list[dict[str, Any]],
) -> str:
    lines = [
        f"**Wake Trigger**: {trigger_reason}",
        "",
        perception_digest,
    ]
    if recent_events:
        lines.append("")
        lines.append("**Events Since Your Last Turn**:")
        for event in recent_events[-16:]:
            lines.append("  - " + _describe_event(event))

    lines.append("")
    lines.append(
        "Decide your next action(s) using the tools. Use exact handles from the digest, "
        "and call `wait` if you prefer to observe quietly."
    )
    return "\n".join(lines)
