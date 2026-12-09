# Tinyrooms Automata

Hybrid **code + LLM** autonomous bot runtime and fleet management system for **Tinyrooms** (`../tinyrooms-noon`, `../tinyrooms-workshop`).

## Features
- **Direct Protocol Client**: Connects directly over HTTPS + WSS v1 to Tinyrooms servers, supporting both Mission Control (`https://alpha.tinyrooms.app` via `/api/entry/create`, `/api/entry/login`, `/api/entry/resolve`) and direct local world servers (`https://127.0.0.1:5000`), including automatic initial sticker onboarding.
- **Full WebSocket Perception**: Mirrors the complete `room.snapshot`, every `room.event`, and every private command `result` (payloads + events). Bots see the whole room: props with behaviors, states, lights and quick actions; containers and their contents; floor cards and inventory with card definitions and equipped state; exits with targets, locks and portals; NPCs/players with statuses, vibes and actions; activities with controllers and live state; dialogs, tasks, journal, friends, phone and the Multiverse. See [`docs/protocol.md`](docs/protocol.md).
- **Full Interaction Surface**: Dedicated LLM tools for looking, inspecting, moving, travelling, authored quick actions, containers, card actions, NPC dialogs, activities, tasks, journal, social/phone, shop, crafting and signs, plus `run_command` for any world/mod command. Bots can join room activities, start rounds, and send controller inputs.
- **Dedicated Bot Directories (`bots/<bot_id>/`)**: Each bot owns `bot.yaml`, `SOUL.md`, `MEMORY.md`, optional `behavior.py` hooks, `scripts/`, and `assets/` (including optional custom `assets/sticker.png`).
- **Hybrid Code + LLM Harness**:
  - Deterministic Python hooks (`on_start`, `on_event`, `on_tick`, `register_tools`, `extra_context`) can handle reflexes, patrols, minigames, or custom tools in code. `BotContext` exposes the full mirrored state and helpers (`look`, `open_container`, `use_card`, `join_activity`, `activity_input`, ...).
  - Event-driven + heartbeat LLM cognitive loop with a full perception digest, event debouncing, energy awareness, activity-aware waking, and bot-to-bot loop prevention.
  - Snapshot refresh follows the browser client: full refresh on world reload, revision-gated refresh on environment/room changes and presence fallbacks.
- **OpenCode Go Free Models by Default**: Uses `https://opencode.ai/zen/go/v1` with free models (`subq-savant-1.4-free`, `beam-contributor`, `iceman-contributor-free`) and auto-discovers your OpenCode Go API key from `AUTOMATA_LLM_API_KEY`, `OPENCODE_API_KEY`, `config.yaml`, or `~/.local/share/opencode/auth.json`.
- **Supervisor Daemon + CLI + Web Dashboard**: Manage 1–20 concurrent bots, inspect live room state (props, cards, inventory, activities, tasks, dialog) & timelines, send puppeteer commands, and hot-reload `SOUL.md`, `MEMORY.md`, and `behavior.py`.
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

## Perception & Activity Tuning

`config.yaml` defaults (overridable per bot in `bot.yaml` under `pacing:`):

```yaml
defaults:
  max_tool_steps_per_turn: 4      # room to chain look -> open -> take
  wake_on_arrival: true           # take a turn on entering a room
  wake_on_activity_state: true    # wake when an activity you joined changes
  perception_prop_limit: 40
  perception_card_limit: 25
  perception_inventory_limit: 25
  perception_chat_limit: 12
  perception_max_chars: 16000
```

The perception digest is rebuilt from the live WebSocket mirror each turn. It includes exact handles and authored quick actions, so bots can open containers, use cards, talk to NPCs, join activities, and run world/mod commands without guessing.

See [`docs/protocol.md`](docs/protocol.md) for the full snapshot, event, result, and refresh contract mirrored from `tinyrooms-noon`.
