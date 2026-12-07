"""Supervisor daemon, bot manager, scaffolding, and FastAPI control API."""

from .manager import BotManager
from .scaffold import create_bot_scaffold, delete_bot_dir

__all__ = ["BotManager", "create_bot_scaffold", "delete_bot_dir"]
