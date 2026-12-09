"""Configuration models and loaders for Tinyrooms Automata."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


def find_project_root(start: Path | None = None) -> Path:
    """Locate the tinyrooms-automata workspace root containing config.yaml."""
    env_root = os.environ.get("AUTOMATA_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()

    candidates = [start or Path.cwd(), Path(__file__).resolve().parents[2]]
    for base in candidates:
        current = base.resolve()
        for parent in (current, *current.parents):
            if (parent / "config.yaml").is_file():
                return parent
    return Path.cwd().resolve()


class DaemonConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765


class InstanceConfig(BaseModel):
    url: str = "https://alpha.tinyrooms.app"
    mode: Literal["mission-control", "direct"] = "mission-control"
    new_account_passphrase: str = "bad-micio"
    verify_tls: bool = True
    default_sticker: str = "s1.png"


class LLMConfig(BaseModel):
    base_url: str = "https://opencode.ai/zen/go/v1"
    model: str = "beam-contributor"
    fallback_models: list[str] = Field(
        default_factory=lambda: ["iceman-contributor-free", "beam-contributor", "subq-savant-1.4-free"]
    )
    api_key: str = ""
    temperature: float = 0.8
    max_tokens: int = 512
    timeout_seconds: float = 45.0
    max_concurrency: int = 4
    requests_per_minute: int = 30

    def resolve_api_key(self) -> str:
        """Resolve API key from config, environment, or OpenCode local auth store."""
        if self.api_key and self.api_key.strip():
            return self.api_key.strip()
        for env_var in ("AUTOMATA_LLM_API_KEY", "OPENCODE_API_KEY", "OPENAI_API_KEY"):
            val = os.environ.get(env_var, "").strip()
            if val:
                return val
        auth_path = Path.home() / ".local" / "share" / "opencode" / "auth.json"
        if auth_path.is_file():
            try:
                data = json.loads(auth_path.read_text(encoding="utf-8"))
                for provider_key in ("opencode-go", "opencode"):
                    entry = data.get(provider_key)
                    if isinstance(entry, dict):
                        key = entry.get("key") or entry.get("access")
                        if isinstance(key, str) and key.strip():
                            return key.strip()
            except (OSError, json.JSONDecodeError):
                pass
        return ""


class HarnessDefaults(BaseModel):
    debounce_seconds: float = 2.0
    min_turn_interval_seconds: float = 4.0
    heartbeat_seconds: float = 75.0
    max_tool_steps_per_turn: int = 4
    low_energy_threshold: int = 5
    bot_to_bot_max_consecutive: int = 3
    bot_to_bot_cooldown_seconds: float = 25.0
    wake_on_arrival: bool = True
    wake_on_activity_state: bool = True
    perception_prop_limit: int = 40
    perception_card_limit: int = 25
    perception_inventory_limit: int = 25
    perception_chat_limit: int = 12
    perception_max_chars: int = 16000


class AppConfig(BaseModel):
    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    default_instance: str = "alpha"
    instances: dict[str, InstanceConfig] = Field(
        default_factory=lambda: {
            "alpha": InstanceConfig(),
            "local": InstanceConfig(
                url="https://127.0.0.1:5000",
                mode="direct",
                verify_tls=False,
            ),
        }
    )
    llm: LLMConfig = Field(default_factory=LLMConfig)
    defaults: HarnessDefaults = Field(default_factory=HarnessDefaults)


class BotAccountConfig(BaseModel):
    username: str
    password: str
    passphrase: str = "bad-micio"
    sticker: str = "s1.png"
    registered: bool = False
    resolved_world_url: str = ""


class BotLLMOverride(BaseModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None


class BotPacingOverride(BaseModel):
    debounce_seconds: float | None = None
    min_turn_interval_seconds: float | None = None
    heartbeat_seconds: float | None = None
    max_tool_steps_per_turn: int | None = None
    low_energy_threshold: int | None = None
    bot_to_bot_max_consecutive: int | None = None
    bot_to_bot_cooldown_seconds: float | None = None
    wake_on_arrival: bool | None = None
    wake_on_activity_state: bool | None = None
    perception_prop_limit: int | None = None
    perception_card_limit: int | None = None
    perception_inventory_limit: int | None = None
    perception_chat_limit: int | None = None
    perception_max_chars: int | None = None


class BotConfig(BaseModel):
    id: str
    display_name: str = ""
    instance: str = "alpha"
    instance_url: str | None = None
    instance_mode: Literal["mission-control", "direct"] | None = None
    verify_tls: bool | None = None
    enabled: bool = True
    account: BotAccountConfig
    llm: BotLLMOverride = Field(default_factory=BotLLMOverride)
    pacing: BotPacingOverride = Field(default_factory=BotPacingOverride)
    extra_skills: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


def load_app_config(root: Path | None = None) -> tuple[Path, AppConfig]:
    project_root = find_project_root(root)
    config_path = project_root / "config.yaml"
    if not config_path.is_file():
        return project_root, AppConfig()
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    return project_root, AppConfig.model_validate(raw)


def load_bot_config(bot_dir: Path) -> BotConfig:
    path = bot_dir / "bot.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return BotConfig.model_validate(raw)


def save_bot_config(bot_dir: Path, config: BotConfig) -> None:
    path = bot_dir / "bot.yaml"
    data = config.model_dump(mode="json", exclude_none=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def resolve_instance_for_bot(app_config: AppConfig, bot_config: BotConfig) -> InstanceConfig:
    base = app_config.instances.get(bot_config.instance)
    if base is None:
        base = app_config.instances.get(app_config.default_instance, InstanceConfig())
    return InstanceConfig(
        url=(bot_config.instance_url or base.url).rstrip("/"),
        mode=bot_config.instance_mode or base.mode,
        new_account_passphrase=bot_config.account.passphrase or base.new_account_passphrase,
        verify_tls=base.verify_tls if bot_config.verify_tls is None else bot_config.verify_tls,
        default_sticker=bot_config.account.sticker or base.default_sticker,
    )
