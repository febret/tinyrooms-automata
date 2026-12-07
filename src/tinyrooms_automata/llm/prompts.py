"""System prompt and turn-context builders for Tinyrooms bots."""

from __future__ import annotations

from typing import Any


def build_system_prompt(
    *,
    skill_text: str,
    soul_text: str,
    memory_text: str,
    extra_skills: list[str] | None = None,
    extra_context: str = "",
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

    sections.append(
        "# Turn Instructions\n"
        "You are taking one autonomous turn in Tinyrooms. "
        "Always act via the provided tools (`say`, `move`, `run_command`, `talk_npc`, `choose_dialog`, "
        "`phone_send`, `edit_sign`, `memory_append`, `memory_update`, `wait`, or custom tools). "
        "Do not output raw tool JSON in normal text. If nothing requires action right now, call `wait(reason)`."
    )

    return "\n\n---\n\n".join(sections)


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
        for ev in recent_events[-12:]:
            etype = ev.get("type", "event")
            if etype == "chat.message":
                speaker = ev.get("speaker") or ev.get("username") or "?"
                text = ev.get("text") or ev.get("message") or ""
                lines.append(f"  - [chat] {speaker}: {text}")
            elif etype == "presence.enter":
                occ = ev.get("occupant") or ev
                lines.append(f"  - [enter] @{occ.get('username') or occ.get('display_name') or '?'} entered the room")
            elif etype == "presence.leave":
                lines.append(f"  - [leave] @{ev.get('username') or ev.get('id') or '?'} left the room")
            elif etype == "phone.message":
                lines.append(f"  - [phone] from @{ev.get('from_username') or ev.get('sender') or '?'}: {ev.get('text') or ''}")
            elif etype == "manual.wake":
                lines.append(f"  - [operator hint] {ev.get('hint') or 'Take a turn'}")
            else:
                summary = ev.get("message") or ev.get("text") or ""
                lines.append(f"  - [{etype}] {summary}".rstrip())

    lines.append("")
    lines.append("Decide your next action(s) using tools, or call `wait` if you prefer to observe quietly.")
    return "\n".join(lines)
