# Tinyrooms Automata

Hybrid **code + LLM** autonomous bot runtime and fleet management system for **Tinyrooms** (`../tinyrooms-noon`, `../tinyrooms-workshop`).

## Features
- **Direct Protocol Client**: Connects directly over HTTPS + WSS v1 to Tinyrooms servers, supporting both Mission Control (`https://alpha.tinyrooms.app` via `/api/entry/create`, `/api/entry/login`, `/api/entry/resolve`) and direct local world servers (`https://127.0.0.1:5000`), including automatic initial sticker onboarding.
- **Dedicated Bot Directories (`bots/<bot_id>/`)**: Each bot owns `bot.yaml`, `SOUL.md`, `MEMORY.md`, optional `behavior.py` hooks, `scripts/`, and `assets/` (including optional custom `assets/sticker.png`).
- **Hybrid Code + LLM Harness**:
  - Deterministic Python hooks (`on_start`, `on_event`, `on_tick`, `register_tools`, `extra_context`) can handle reflexes, patrols, minigames, or custom tools in code.
  - Event-driven + heartbeat LLM cognitive loop with shared `skills/tinyrooms.md`, event debouncing, energy awareness, and bot-to-bot loop prevention.
- **OpenCode Go Free Models by Default**: Uses `https://opencode.ai/zen/go/v1` with free models (`subq-savant-1.4-free`, `beam-contributor`, `iceman-contributor-free`) and auto-discovers your OpenCode Go API key from `AUTOMATA_LLM_API_KEY`, `OPENCODE_API_KEY`, `config.yaml`, or `~/.local/share/opencode/auth.json`.
- **Supervisor Daemon + CLI + Web Dashboard**: Manage 1–20 concurrent bots, inspect live room state & timelines, send puppeteer commands, and hot-reload `SOUL.md`, `MEMORY.md`, and `behavior.py`.
- **Resilient Reconnects**: WebSocket `1012` restarts and Mission Control `409`/`503` destination errors are retried with exponential backoff, and bots automatically call `/api/entry/repair` to follow a rotated world instance instead of stopping.

## Quick Start

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

# 1. Start the supervisor daemon + Web UI (http://127.0.0.1:8765)
automata serve

# 2. In another terminal, create a bot (registers on alpha.tinyrooms.app with passphrase 'bad-micio')
automata create pip_bot --name Pip

# 3. Start & watch it
automata start pip_bot
automata status
automata logs pip_bot -f

# 4. Puppeteer or wake manually
automata exec pip_bot ".look"
automata wake pip_bot "Say hello and explore an exit"
```
