"""FastAPI REST + WebSocket control API and Web UI host for Tinyrooms Automata."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from tinyrooms_automata.client.auth import AuthError
from .manager import BotManager


class CreateBotRequest(BaseModel):
    bot_id: str
    display_name: str | None = None
    username: str | None = None
    password: str | None = None
    instance_name: str | None = None
    instance_url: str | None = None
    passphrase: str | None = None
    sticker: str | None = None
    model: str | None = None
    soul_text: str | None = None
    register_account: bool = True
    auto_start: bool = False


class CommandRequest(BaseModel):
    command: str


class WakeRequest(BaseModel):
    hint: str = "Manual wake from operator"


class FileUpdateRequest(BaseModel):
    content: str
    hot_reload: bool = True


def create_app(project_root: Path | None = None) -> FastAPI:
    manager = BotManager(project_root=project_root)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await manager.stop_all()

    app = FastAPI(title="Tinyrooms Automata", version="0.1.0", lifespan=lifespan)
    app.state.manager = manager

    web_dir = Path(__file__).resolve().parent.parent / "web"
    if web_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index() -> Any:
        index_file = web_dir / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)
        return HTMLResponse("<h1>Tinyrooms Automata</h1><p>Web UI files not found.</p>")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "bots_count": len(manager.runners),
            "default_instance": manager.app_config.default_instance,
            "default_model": manager.app_config.llm.model,
            "has_api_key": bool(manager.app_config.llm.resolve_api_key()),
        }

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        return {
            "default_instance": manager.app_config.default_instance,
            "instances": {k: v.model_dump(mode="json") for k, v in manager.app_config.instances.items()},
            "llm": {
                "base_url": manager.app_config.llm.base_url,
                "model": manager.app_config.llm.model,
                "fallback_models": manager.app_config.llm.fallback_models,
                "has_api_key": bool(manager.app_config.llm.resolve_api_key()),
            },
        }

    @app.get("/api/bots")
    async def list_bots() -> dict[str, Any]:
        return {"bots": manager.list_bots()}

    @app.post("/api/bots")
    async def create_bot(req: CreateBotRequest) -> dict[str, Any]:
        try:
            bot = await manager.create_bot(
                bot_id=req.bot_id,
                display_name=req.display_name,
                username=req.username,
                password=req.password,
                instance_name=req.instance_name,
                instance_url=req.instance_url,
                passphrase=req.passphrase,
                sticker=req.sticker,
                model=req.model,
                soul_text=req.soul_text,
                register_account=req.register_account,
            )
            if req.auto_start:
                bot = await manager.start_bot(req.bot_id)
            return {"ok": True, "bot": bot}
        except (ValueError, FileExistsError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except AuthError as exc:
            raise HTTPException(exc.status_code or 502, str(exc)) from exc

    @app.get("/api/bots/{bot_id}")
    async def get_bot(bot_id: str) -> dict[str, Any]:
        try:
            runner = manager.get_runner(bot_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {
            "bot": runner.summary(),
            "state": runner.state.to_summary_dict(),
            "timeline": list(runner.timeline)[-100:],
        }

    @app.delete("/api/bots/{bot_id}")
    async def delete_bot(bot_id: str) -> dict[str, Any]:
        await manager.delete_bot(bot_id)
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/start")
    async def start_bot(bot_id: str) -> dict[str, Any]:
        try:
            return {"ok": True, "bot": await manager.start_bot(bot_id)}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/bots/{bot_id}/stop")
    async def stop_bot(bot_id: str) -> dict[str, Any]:
        try:
            return {"ok": True, "bot": await manager.stop_bot(bot_id)}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/bots/{bot_id}/restart")
    async def restart_bot(bot_id: str) -> dict[str, Any]:
        try:
            return {"ok": True, "bot": await manager.restart_bot(bot_id)}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/bots/{bot_id}/reload")
    async def reload_bot(bot_id: str) -> dict[str, Any]:
        try:
            runner = manager.get_runner(bot_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        ok, err = runner.hot_reload()
        return {"ok": ok, "error": err, "bot": runner.summary()}

    @app.post("/api/bots/{bot_id}/wake")
    async def wake_bot(bot_id: str, req: WakeRequest) -> dict[str, Any]:
        try:
            runner = manager.get_runner(bot_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        runner.request_wake(req.hint)
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/command")
    async def exec_command(bot_id: str, req: CommandRequest) -> dict[str, Any]:
        try:
            runner = manager.get_runner(bot_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        try:
            res = await runner.send_command(req.command)
            return {
                "ok": res.ok,
                "code": res.code,
                "message": res.message,
                "payload": res.payload,
            }
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/bots/{bot_id}/files/{filename}")
    async def read_file(bot_id: str, filename: str) -> dict[str, Any]:
        try:
            content = manager.read_bot_file(bot_id, filename)
            return {"filename": filename, "content": content}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/bots/{bot_id}/files/{filename}")
    async def write_file(bot_id: str, filename: str, req: FileUpdateRequest) -> dict[str, Any]:
        try:
            ok, err = manager.write_bot_file(bot_id, filename, req.content, hot_reload=req.hot_reload)
            return {"ok": ok, "error": err}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/bots/start-all")
    async def start_all() -> dict[str, Any]:
        return {"ok": True, "bots": await manager.start_all()}

    @app.post("/api/bots/stop-all")
    async def stop_all() -> dict[str, Any]:
        await manager.stop_all()
        return {"ok": True}

    @app.websocket("/api/ws/events")
    async def ws_events(websocket: WebSocket) -> None:
        await websocket.accept()
        queue = manager.subscribe()
        try:
            await websocket.send_json({"type": "fleet.init", "bots": manager.list_bots()})
            while True:
                event = await queue.get()
                await websocket.send_json(event)
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            manager.unsubscribe(queue)

    return app
