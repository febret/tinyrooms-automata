from pathlib import Path
import pytest

from tinyrooms_automata.harness.hooks import BehaviorHooks
from tinyrooms_automata.harness.memory import MemoryStore
from tinyrooms_automata.harness.tools import ToolRegistry


def test_memory_store_append_and_update(tmp_path: Path):
    mem = MemoryStore(tmp_path / "MEMORY.md")
    mem.append_note("Met Alice in the lobby.")
    assert "Met Alice in the lobby." in mem.read()
    assert "## Journal" in mem.read()

    mem.update_section("Friends", "- @alice: friendly explorer")
    text = mem.read()
    assert "## Friends" in text
    assert "- @alice: friendly explorer" in text

    mem.update_section("Friends", "- @alice\n- @bob")
    text2 = mem.read()
    assert "@bob" in text2
    assert "friendly explorer" not in text2


@pytest.mark.asyncio
async def test_behavior_hooks_custom_tool_and_event_override(tmp_path: Path):
    (tmp_path / "behavior.py").write_text(
        """
async def on_event(ctx, event):
    if event.get("type") == "secret":
        return "suppress"
    return "pass"

def register_tools(ctx, registry):
    async def roll_dice(args):
        return f"Rolled {args.get('sides', 6)}"
    registry.register("roll_dice", "Roll a die", {"type": "object", "properties": {"sides": {"type": "integer"}}}, roll_dice)
""",
        encoding="utf-8",
    )

    hooks = BehaviorHooks(tmp_path, "test_bot")
    ok, err = hooks.load()
    assert ok and err is None

    registry = ToolRegistry()
    hooks.register_tools(None, registry)  # type: ignore[arg-type]
    out = await registry.execute("roll_dice", {"sides": 20})
    assert out == "Rolled 20"

    assert await hooks.on_event(None, {"type": "secret"}) == "suppress"  # type: ignore[arg-type]
    assert await hooks.on_event(None, {"type": "chat.message"}) == "pass"  # type: ignore[arg-type]
