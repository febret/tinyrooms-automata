"""Bot directory scaffolding and optional live Tinyrooms account registration."""

from __future__ import annotations

from pathlib import Path
import re
import secrets
import shutil
import string

from tinyrooms_automata.client.auth import AuthSession, TinyroomsAuthClient
from tinyrooms_automata.config import (
    AppConfig,
    BotAccountConfig,
    BotConfig,
    BotLLMOverride,
    resolve_instance_for_bot,
    save_bot_config,
)

BOT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,23}$")


def validate_bot_id(bot_id: str) -> str:
    cleaned = bot_id.strip()
    if not BOT_ID_RE.match(cleaned):
        raise ValueError(
            "Bot ID / username must be 3–24 characters, start with a letter or digit, "
            "and contain only letters, digits, '_' or '-'."
        )
    return cleaned


def generate_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits + "-_!@"
    return "".join(secrets.choice(alphabet) for _ in range(length))


async def create_bot_scaffold(
    *,
    project_root: Path,
    app_config: AppConfig,
    bot_id: str,
    display_name: str | None = None,
    username: str | None = None,
    password: str | None = None,
    instance_name: str | None = None,
    instance_url: str | None = None,
    passphrase: str | None = None,
    sticker: str | None = None,
    model: str | None = None,
    soul_text: str | None = None,
    register_account: bool = True,
) -> tuple[Path, BotConfig, AuthSession | None]:
    """Create bots/<bot_id>/ with soul, memory, behavior.py, and optionally register on Tinyrooms."""
    clean_id = validate_bot_id(bot_id)
    clean_username = validate_bot_id(username or clean_id)
    bot_dir = project_root / "bots" / clean_id
    if bot_dir.exists():
        raise FileExistsError(f"Bot directory already exists: {bot_dir}")

    inst_name = instance_name or app_config.default_instance
    base_inst = app_config.instances.get(inst_name) or app_config.instances.get(app_config.default_instance)
    effective_passphrase = passphrase or (base_inst.new_account_passphrase if base_inst else "bad-micio")
    effective_sticker = sticker or (base_inst.default_sticker if base_inst else "s1.png")
    effective_password = password or generate_password()

    config = BotConfig(
        id=clean_id,
        display_name=display_name or clean_id,
        instance=inst_name,
        instance_url=instance_url,
        account=BotAccountConfig(
            username=clean_username,
            password=effective_password,
            passphrase=effective_passphrase,
            sticker=effective_sticker,
            registered=False,
        ),
        llm=BotLLMOverride(model=model) if model else BotLLMOverride(),
    )

    session: AuthSession | None = None
    if register_account:
        resolved_instance = resolve_instance_for_bot(app_config, config)
        auth_client = TinyroomsAuthClient(resolved_instance)
        session = await auth_client.register_and_onboard(
            username=clean_username,
            password=effective_password,
            passphrase=effective_passphrase,
            sticker=effective_sticker,
        )
        config.account.registered = True
        config.account.resolved_world_url = session.world_url

    # Materialize bot directory only after registration succeeds (if requested)
    bot_dir.mkdir(parents=True, exist_ok=True)
    (bot_dir / "scripts").mkdir(exist_ok=True)
    (bot_dir / "assets").mkdir(exist_ok=True)

    template_dir = project_root / "templates" / "default_bot"
    replacements = {
        "{{display_name}}": config.display_name or clean_id,
        "{{username}}": clean_username,
        "{{bot_id}}": clean_id,
    }

    if soul_text is not None:
        (bot_dir / "SOUL.md").write_text(soul_text, encoding="utf-8")
    elif (template_dir / "SOUL.md").is_file():
        tpl = (template_dir / "SOUL.md").read_text(encoding="utf-8")
        for k, v in replacements.items():
            tpl = tpl.replace(k, v)
        (bot_dir / "SOUL.md").write_text(tpl, encoding="utf-8")
    else:
        (bot_dir / "SOUL.md").write_text(f"# {config.display_name}\n\nFriendly Tinyrooms inhabitant.\n", encoding="utf-8")

    for filename in ("MEMORY.md", "behavior.py"):
        src = template_dir / filename
        dst = bot_dir / filename
        if src.is_file():
            content = src.read_text(encoding="utf-8")
            for k, v in replacements.items():
                content = content.replace(k, v)
            dst.write_text(content, encoding="utf-8")

    save_bot_config(bot_dir, config)
    return bot_dir, config, session


def delete_bot_dir(project_root: Path, bot_id: str) -> None:
    bot_dir = project_root / "bots" / bot_id
    if bot_dir.is_dir():
        shutil.rmtree(bot_dir)
