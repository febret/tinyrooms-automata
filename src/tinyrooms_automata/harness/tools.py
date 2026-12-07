"""Tool registry exposing Tinyrooms actions, memory tools, and custom behavior tools to the LLM."""

from __future__ import annotations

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


def register_builtin_tools(registry: ToolRegistry, runner: Any) -> set[str]:
    """Attach standard Tinyrooms + memory tools bound to a BotRunner."""

    async def tool_say(args: dict[str, Any]) -> str:
        text = str(args.get("text") or "").strip()
        if not text:
            return "Ignored empty say text."
        style = str(args.get("style") or "normal").lower()
        prefix = ""
        if style == "think":
            prefix = "(.) "
        elif style == "shout":
            prefix = "(!) "
        full = f"{prefix}{text}"
        if full.startswith((".", "\\")):
            full = " " + full
        if len(full) > MAX_CHAT_SIZE:
            full = full[:MAX_CHAT_SIZE]
        # Plain text (without leading '.' or '\') is parsed by Tinyrooms as a full chat message
        # without shlex word-splitting or quote errors.
        res = await runner.send_command(full)
        return _format_cmd_result(res, f"Said: {full}")

    async def tool_move(args: dict[str, Any]) -> str:
        exit_id = str(args.get("exit_id") or "").strip()
        if exit_id.startswith("@way:"):
            exit_id = exit_id[5:]
        if not exit_id:
            return "Error: exit_id is required."
        res = await runner.send_command(f".go @way:{exit_id}")
        return _format_cmd_result(res, f"Moved via @way:{exit_id}")

    async def tool_run_command(args: dict[str, Any]) -> str:
        cmd = str(args.get("command") or "").strip()
        if not cmd:
            return "Error: command is required."
        if cmd.startswith("\\"):
            return "Error: admin console commands (\\) are not allowed for autonomous turns."
        if not cmd.startswith("."):
            cmd = "." + cmd
        res = await runner.send_command(cmd)
        return _format_cmd_result(res, f"Executed {cmd}")

    async def tool_talk_npc(args: dict[str, Any]) -> str:
        peep_id = str(args.get("peep_id") or "").strip()
        if not peep_id:
            return "Error: peep_id is required."
        target = peep_id if peep_id.startswith("@") else f"@peep:{peep_id}"
        res = await runner.send_command(f".talk {target}")
        return _format_cmd_result(res, f"Talked to {target}")

    async def tool_choose_dialog(args: dict[str, Any]) -> str:
        idx = args.get("index")
        if idx is None:
            return "Error: index is required."
        res = await runner.send_command(f".dialog {int(idx)}")
        return _format_cmd_result(res, f"Chose dialog option {idx}")

    async def tool_end_dialog(_args: dict[str, Any]) -> str:
        res = await runner.send_command(".dialog_end")
        return _format_cmd_result(res, "Ended dialog.")

    async def tool_phone_send(args: dict[str, Any]) -> str:
        username = str(args.get("username") or "").strip().lstrip("@")
        message = str(args.get("message") or "").strip()
        if not username or not message:
            return "Error: username and message are required."
        res = await runner.send_command(f".phone_msg send @{username} {message}")
        return _format_cmd_result(res, f"Sent phone message to @{username}")

    async def tool_edit_sign(args: dict[str, Any]) -> str:
        prop_id = str(args.get("prop_id") or "").strip()
        if prop_id.startswith("@prop:"):
            prop_id = prop_id[6:]
        text = str(args.get("text") or "").strip()
        if not prop_id:
            return "Error: prop_id is required."
        if runner.http_actions is None or not runner.state.room_id:
            return "Error: HTTP actions unavailable (not connected)."
        await runner.http_actions.edit_sign(runner.state.room_id, prop_id, text)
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

    registry.register(
        "say",
        "Speak in the current Tinyrooms room (max 280 chars).",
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
        "run_command",
        "Execute any standard Tinyrooms dot-command (e.g., .look, .inspect @prop:..., .pickup @card:..., .use @card:..., .emote @card:..., .tasks, .friend add @user, or world/mod commands).",
        {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Tinyrooms dot-command starting with '.'."},
            },
            "required": ["command"],
        },
        tool_run_command,
    )
    registry.register(
        "talk_npc",
        "Start a conversation with an NPC in the current room.",
        {
            "type": "object",
            "properties": {
                "peep_id": {"type": "string", "description": "NPC ID (with or without @peep: prefix)."},
            },
            "required": ["peep_id"],
        },
        tool_talk_npc,
    )
    registry.register(
        "choose_dialog",
        "Select a numbered choice in the currently active NPC dialog.",
        {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "0-based dialog choice index."},
            },
            "required": ["index"],
        },
        tool_choose_dialog,
    )
    registry.register(
        "end_dialog",
        "Close the currently active NPC dialog.",
        {"type": "object", "properties": {}},
        tool_end_dialog,
    )
    registry.register(
        "phone_send",
        "Send a direct phone message to another player.",
        {
            "type": "object",
            "properties": {
                "username": {"type": "string", "description": "Recipient username."},
                "message": {"type": "string", "description": "Message text."},
            },
            "required": ["username", "message"],
        },
        tool_phone_send,
    )
    registry.register(
        "edit_sign",
        "Write text onto an editable sign prop in the current room.",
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

    return {
        "say",
        "move",
        "run_command",
        "talk_npc",
        "choose_dialog",
        "end_dialog",
        "phone_send",
        "edit_sign",
        "memory_append",
        "memory_update",
        "wait",
    }


def _format_cmd_result(res: Any, success_fallback: str) -> str:
    if getattr(res, "ok", False):
        msg = getattr(res, "message", None)
        payload = getattr(res, "payload", None)
        base = str(msg) if msg else success_fallback
        if isinstance(payload, dict) and payload:
            import json
            snippet = json.dumps(payload, ensure_ascii=False)
            if len(snippet) > 600:
                snippet = snippet[:600] + "..."
            return f"{base} | payload={snippet}"
        return base
    code = getattr(res, "code", None) or "error"
    msg = getattr(res, "message", None) or "Command rejected."
    return f"Command failed ({code}): {msg}"
