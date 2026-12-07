"""Safe structured Markdown memory store for bots/<id>/MEMORY.md."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re


class MemoryStore:
    """Reads and updates a bot's persistent MEMORY.md file."""

    def __init__(self, path: Path, max_chars: int = 12000) -> None:
        self.path = path
        self.max_chars = max_chars

    def read(self) -> str:
        if not self.path.is_file():
            return ""
        text = self.path.read_text(encoding="utf-8")
        if len(text) > self.max_chars:
            return text[-self.max_chars:]
        return text

    def write(self, content: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(content, encoding="utf-8")

    def append_note(self, note: str) -> str:
        cleaned = " ".join(note.strip().splitlines())
        if not cleaned:
            return "Ignored empty memory note."
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        line = f"- [{stamp} UTC] {cleaned}"
        current = self.read()
        if "## Journal" in current:
            updated = current.rstrip() + "\n" + line + "\n"
        else:
            prefix = (current.rstrip() + "\n\n") if current.strip() else "# Memory\n\n"
            updated = prefix + "## Journal\n" + line + "\n"
        self.write(updated)
        return f"Saved memory note: {cleaned}"

    def update_section(self, section: str, content: str) -> str:
        heading = section.strip().lstrip("#").strip()
        if not heading:
            return "Section name must not be empty."
        body = content.strip()
        current = self.read()
        pattern = re.compile(
            rf"(^##\s+{re.escape(heading)}\s*$)(.*?)(?=^##\s+|\Z)",
            flags=re.MULTILINE | re.DOTALL,
        )
        replacement = f"## {heading}\n{body}\n\n"
        if pattern.search(current):
            updated = pattern.sub(replacement, current, count=1)
        else:
            prefix = (current.rstrip() + "\n\n") if current.strip() else "# Memory\n\n"
            updated = prefix + replacement
        self.write(updated.rstrip() + "\n")
        return f"Updated memory section '{heading}'."
