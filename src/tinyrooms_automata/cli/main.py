"""Typer CLI (`automata`) for managing Tinyrooms bots and the supervisor daemon."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Optional

import httpx
from rich.console import Console
from rich.markup import escape as rich_escape
from rich.table import Table
import typer
import uvicorn
import websockets

from tinyrooms_automata.config import load_app_config
from tinyrooms_automata.daemon.api import create_app
from tinyrooms_automata.daemon.scaffold import create_bot_scaffold

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

app = typer.Typer(help="Tinyrooms Automata — AI bot runtime and manager for Tinyrooms.")
console = Console(safe_box=True)


def _daemon_url() -> str:
    _, cfg = load_app_config()
    return f"http://{cfg.daemon.host}:{cfg.daemon.port}"


def _api_request(method: str, path: str, payload: dict | None = None) -> dict:
    url = _daemon_url() + path
    try:
        resp = httpx.request(method, url, json=payload, timeout=35.0)
    except httpx.ConnectError:
        console.print(f"[red]Cannot reach automata daemon at {_daemon_url()}.[/red]")
        console.print("Start it first with: [bold]automata serve[/bold]")
        raise typer.Exit(1)
    if resp.status_code >= 400:
        detail = resp.text
        try:
            detail = resp.json().get("detail", detail)
        except ValueError:
            pass
        console.print(f"[red]Error ({resp.status_code}): {detail}[/red]")
        raise typer.Exit(1)
    return resp.json()


@app.command()
def serve(
    host: Optional[str] = typer.Option(None, help="Bind host (defaults to config.yaml daemon.host)"),
    port: Optional[int] = typer.Option(None, help="Bind port (defaults to config.yaml daemon.port)"),
) -> None:
    """Start the Tinyrooms Automata supervisor daemon and Web UI."""
    project_root, cfg = load_app_config()
    bind_host = host or cfg.daemon.host
    bind_port = port or cfg.daemon.port
    console.print(f"[green]Starting Tinyrooms Automata daemon at http://{bind_host}:{bind_port}[/green]")
    fastapi_app = create_app(project_root=project_root)
    uvicorn.run(fastapi_app, host=bind_host, port=bind_port, log_level="info")


@app.command()
def create(
    bot_id: str = typer.Argument(..., help="Bot ID (also default Tinyrooms username, 3-24 chars)"),
    display_name: Optional[str] = typer.Option(None, "--name", help="Human-friendly display name"),
    username: Optional[str] = typer.Option(None, "--username", help="Tinyrooms account username"),
    instance: Optional[str] = typer.Option(None, "--instance", "-i", help="Instance name from config.yaml (default: alpha)"),
    url: Optional[str] = typer.Option(None, "--url", help="Explicit Tinyrooms instance URL override"),
    passphrase: Optional[str] = typer.Option(None, "--passphrase", help="New account passphrase (default: bad-micio)"),
    sticker: Optional[str] = typer.Option(None, "--sticker", help="Initial sticker preset (e.g. s1.png)"),
    model: Optional[str] = typer.Option(None, "--model", "-m", help="LLM model override"),
    register: bool = typer.Option(True, "--register/--no-register", help="Register the account on the Tinyrooms server now"),
) -> None:
    """Create a new bot directory (SOUL.md, MEMORY.md, behavior.py, bot.yaml) and register its account."""
    project_root, cfg = load_app_config()

    async def _run() -> None:
        bot_dir, bot_cfg, session = await create_bot_scaffold(
            project_root=project_root,
            app_config=cfg,
            bot_id=bot_id,
            display_name=display_name,
            username=username,
            instance_name=instance,
            instance_url=url,
            passphrase=passphrase,
            sticker=sticker,
            model=model,
            register_account=register,
        )
        console.print(f"[green]Created bot '{bot_cfg.id}'[/green] at {bot_dir}")
        if session is not None:
            console.print(f"  Registered @{bot_cfg.account.username} -> {session.world_url} (sticker confirmed)")

    try:
        asyncio.run(_run())
    except Exception as exc:
        console.print(f"[red]Failed to create bot: {exc}[/red]")
        raise typer.Exit(1)


@app.command()
def status() -> None:
    """Show all bots and their live runtime status."""
    data = _api_request("GET", "/api/bots")
    table = Table(title="Tinyrooms Automata Fleet")
    table.add_column("Bot ID", style="bold")
    table.add_column("Username")
    table.add_column("Status")
    table.add_column("Room")
    table.add_column("Energy")
    table.add_column("Turns")
    table.add_column("Model")
    for b in data.get("bots", []):
        st = b.get("status", "?")
        color = "green" if st == "online" else ("yellow" if st in ("starting", "reconnecting") else ("red" if st in ("error", "displaced") else "dim"))
        table.add_row(
            str(b.get("id", "")),
            f"@{b.get('username', '')}",
            f"[{color}]{st}[/{color}]",
            str(b.get("room_label") or b.get("room_id") or "-"),
            str(b.get("energy", "-")),
            str(b.get("turns_completed", 0)),
            str(b.get("model", "")),
        )
    console.print(table)


@app.command()
def start(
    bot_id: Optional[str] = typer.Argument(None, help="Bot ID to start"),
    all_bots: bool = typer.Option(False, "--all", help="Start all enabled bots"),
) -> None:
    """Start one bot or all bots."""
    if all_bots:
        res = _api_request("POST", "/api/bots/start-all")
        console.print(f"[green]Started {len(res.get('bots', []))} bot(s).[/green]")
        return
    if not bot_id:
        console.print("[red]Provide a bot_id or --all.[/red]")
        raise typer.Exit(1)
    _api_request("POST", f"/api/bots/{bot_id}/start")
    console.print(f"[green]Started bot '{bot_id}'.[/green]")


@app.command()
def stop(
    bot_id: Optional[str] = typer.Argument(None, help="Bot ID to stop"),
    all_bots: bool = typer.Option(False, "--all", help="Stop all running bots"),
) -> None:
    """Stop one bot or all bots."""
    if all_bots:
        _api_request("POST", "/api/bots/stop-all")
        console.print("[yellow]Stopped all bots.[/yellow]")
        return
    if not bot_id:
        console.print("[red]Provide a bot_id or --all.[/red]")
        raise typer.Exit(1)
    _api_request("POST", f"/api/bots/{bot_id}/stop")
    console.print(f"[yellow]Stopped bot '{bot_id}'.[/yellow]")


@app.command()
def restart(bot_id: str) -> None:
    """Restart a bot (hot-reloading config and behavior.py)."""
    _api_request("POST", f"/api/bots/{bot_id}/restart")
    console.print(f"[green]Restarted bot '{bot_id}'.[/green]")


@app.command()
def reload(bot_id: str) -> None:
    """Hot-reload a bot's SOUL.md, MEMORY.md, bot.yaml, and behavior.py without disconnecting."""
    res = _api_request("POST", f"/api/bots/{bot_id}/reload")
    if res.get("ok"):
        console.print(f"[green]Hot-reloaded '{bot_id}'.[/green]")
    else:
        console.print(f"[red]Reload error: {res.get('error')}[/red]")


@app.command("exec")
def exec_cmd(bot_id: str, command: str) -> None:
    """Send a manual Tinyrooms command or chat message as the bot (puppeteer mode)."""
    res = _api_request("POST", f"/api/bots/{bot_id}/command", {"command": command})
    if res.get("ok"):
        console.print(f"[green]OK[/green] {res.get('message') or ''}")
    else:
        console.print(f"[red]Rejected ({res.get('code')}):[/red] {res.get('message')}")


@app.command()
def wake(bot_id: str, hint: str = typer.Argument("Manual wake from CLI")) -> None:
    """Trigger an immediate LLM turn for a bot."""
    _api_request("POST", f"/api/bots/{bot_id}/wake", {"hint": hint})
    console.print(f"[cyan]Woke '{bot_id}' ({hint}).[/cyan]")


@app.command()
def logs(
    bot_id: Optional[str] = typer.Argument(None, help="Filter to a single bot ID (omit for all)"),
    follow: bool = typer.Option(False, "--follow", "-f", help="Stream live events"),
) -> None:
    """View or stream bot activity logs."""
    if bot_id:
        data = _api_request("GET", f"/api/bots/{bot_id}")
        for entry in data.get("timeline", []):
            at = rich_escape(str(entry.get("at", "")))
            bid = rich_escape(str(entry.get("bot_id", "")))
            kind = rich_escape(str(entry.get("kind", "")))
            msg = rich_escape(str(entry.get("message", "")))
            console.print(f"[dim]{at}[/dim] [bold]{bid}[/bold] \\[{kind}] {msg}")

    if not follow:
        return

    ws_url = _daemon_url().replace("http://", "ws://", 1) + "/api/ws/events"

    async def _stream() -> None:
        async with websockets.connect(ws_url) as ws:
            async for raw in ws:
                ev = json.loads(raw)
                if ev.get("type") == "bot.log":
                    entry = ev.get("entry") or {}
                    if bot_id and entry.get("bot_id") != bot_id:
                        continue
                    at = rich_escape(str(entry.get("at", "")))
                    bid = rich_escape(str(entry.get("bot_id", "")))
                    kind = rich_escape(str(entry.get("kind", "")))
                    msg = rich_escape(str(entry.get("message", "")))
                    console.print(f"[dim]{at}[/dim] [bold]{bid}[/bold] \\[{kind}] {msg}")

    try:
        asyncio.run(_stream())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    app()
