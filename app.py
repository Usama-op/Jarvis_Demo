"""Jarvis V12 Public Demo — Lightweight Python + HTML Application.

Single-process Python backend serving a single-file HTML5 HUD (`web/index.html`):
- Serves the lightweight HUD interface directly on `/`.
- Bridges full-duplex 24 kHz voice sessions to Gemini Live (`WS /live`).
- Handles text conversations (`POST /api/chat`) via `google-genai`.
- Speaks typed-chat replies with Gemini TTS (`POST /api/tts`).
- Offers Gemini only the allowlisted Windows & YouTube tools (`open_app`, `close_app`,
  `lock_pc`, `volume_control`, `brightness_control`, `youtube_play`).
- Launches the UI in Microsoft Edge / Chrome `--app` mode with browser fallback.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
import uvicorn

_ROOT_DIR = Path(__file__).resolve().parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from actions.registry import get_tool_declarations  # noqa: E402
from core.config import (  # noqa: E402
    DEFAULT_HOST,
    get_config_dir,
    get_active_identity_id,
    get_gemini_api_key,
    get_local_time_details,
    get_server_port,
    get_user_name,
    set_active_identity_id,
    set_gemini_api_key,
    set_user_name,
)
from core.gemini_errors import classify_live_error  # noqa: E402
from core.gemini_live import handle_live_websocket  # noqa: E402
from core.gemini_text import generate_text_reply  # noqa: E402
from core.gemini_tts import TtsError, stream_speech  # noqa: E402
from core.identities import CONTACT_URL, IDENTITIES, get_identity  # noqa: E402

WEB_DIR = _ROOT_DIR / "web"
_LOOPBACK_HOSTNAMES = {"127.0.0.1", "localhost", "[::1]", "::1"}


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    identity: Optional[str] = None
    history: List[Dict[str, Any]] = Field(default_factory=list)


class IdentityRequest(BaseModel):
    identity: str


class UserNameRequest(BaseModel):
    userName: str = Field(..., min_length=1, max_length=60)


class ApiKeyRequest(BaseModel):
    apiKey: str = Field(..., min_length=1, max_length=256)


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    identity: Optional[str] = None


class Lifecycle:
    """Tracks whether the app window is still open so the launcher can quit together with it.

    The page sends a heartbeat every few seconds and a "bye" when it closes. A reload sends
    both within moments, so a short grace period after "bye" keeps the server running.
    """

    GRACE_AFTER_BYE = 6.0      # seconds to wait for a reload before quitting
    HEARTBEAT_TIMEOUT = 180.0  # window vanished without saying goodbye (crash, kill)
    STARTUP_GRACE = 90.0       # nobody ever opened the window

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._started = clock()
        self._last_beat = self._started
        self._bye_at: Optional[float] = None
        self._seen = False

    def beat(self) -> None:
        with self._lock:
            self._seen = True
            self._last_beat = self._clock()
            self._bye_at = None

    def bye(self) -> None:
        with self._lock:
            self._bye_at = self._clock()

    def should_exit(self) -> bool:
        with self._lock:
            now = self._clock()
            if self._bye_at is not None and now - self._bye_at >= self.GRACE_AFTER_BYE:
                return True
            if self._seen:
                return now - self._last_beat >= self.HEARTBEAT_TIMEOUT
            return now - self._started >= self.STARTUP_GRACE


def _is_request_allowed(host_header: Optional[str], origin_header: Optional[str], port: int) -> bool:
    """Allow only loopback Host and same-origin requests (blocks DNS rebinding / external pages)."""
    if not host_header:
        return False
    host_only = host_header.rsplit(":", 1)[0].lower() if not host_header.startswith("[") else host_header.split("]")[0].lower() + "]"
    allow_testserver = os.environ.get("JARVIS_ALLOW_TESTSERVER", "") == "1"
    allowed_hosts = _LOOPBACK_HOSTNAMES | ({"testserver"} if allow_testserver else set())
    if host_only not in allowed_hosts:
        return False
    if origin_header:
        allowed_origins = {
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
            "http://127.0.0.1",
            "http://localhost",
            "http://[::1]",
        }
        if allow_testserver:
            allowed_origins.add("http://testserver")
        if origin_header.lower().rstrip("/") not in allowed_origins:
            return False
    return True


def create_app(port: Optional[int] = None) -> FastAPI:
    """Create and configure the Jarvis V12 Demo FastAPI application."""
    bound_port = port or get_server_port()

    application = FastAPI(
        title="Jarvis V12 Public Demo",
        version="12.0.0-demo",
    )
    lifecycle = Lifecycle()
    application.state.lifecycle = lifecycle

    @application.middleware("http")
    async def _loopback_guard(request: Request, call_next):
        if not _is_request_allowed(
            request.headers.get("host"),
            request.headers.get("origin"),
            bound_port,
        ):
            return JSONResponse({"ok": False, "error": "Forbidden host or origin."}, status_code=403)
        return await call_next(request)

    # ── Health & Configuration Routes ─────────────────────────────────────────

    @application.get("/health")
    def health():
        ident = get_identity(get_active_identity_id())
        return {
            "status": "online",
            "app": "Jarvis V12 Public Demo",
            "version": "12.0.0-demo",
            "identity": ident.id,
            "voice": ident.voice_name,
            "hasApiKey": bool(get_gemini_api_key()),
        }

    @application.post("/api/heartbeat")
    def heartbeat():
        lifecycle.beat()
        return {"ok": True}

    @application.post("/api/bye")
    def bye():
        lifecycle.bye()
        return Response(status_code=204)

    @application.get("/api/config")
    def get_config():
        active_id = get_active_identity_id()
        ident = get_identity(active_id)
        return {
            "ok": True,
            "hasApiKey": bool(get_gemini_api_key()),
            "identity": ident.id,
            "activeIdentity": ident.to_public_dict(),
            "identities": {k: v.to_public_dict() for k, v in IDENTITIES.items()},
            "userName": get_user_name() or ident.default_user_title,
            "time": get_local_time_details(),
            "approvedTools": [t["name"] for t in get_tool_declarations()],
            "contactUrl": CONTACT_URL,
        }

    @application.post("/api/config/identity")
    def update_identity(req: IdentityRequest):
        try:
            saved = set_active_identity_id(req.identity)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        ident = get_identity(saved)
        return {
            "ok": True,
            "identity": ident.id,
            "activeIdentity": ident.to_public_dict(),
            "userName": get_user_name() or ident.default_user_title,
        }

    @application.post("/api/config/username")
    def update_username(req: UserNameRequest):
        saved = set_user_name(req.userName)
        return {"ok": True, "userName": saved}

    @application.post("/api/config/apikey")
    async def update_apikey(req: ApiKeyRequest):
        key = req.apiKey.strip()
        if not key:
            raise HTTPException(status_code=400, detail="API key is required.")

        # Validate key cleanly against Gemini API before saving
        validated = True
        warning = ""
        from google import genai
        test_client = genai.Client(api_key=key)
        try:
            def _probe():
                pager = test_client.models.list()
                next(iter(pager), None)

            await asyncio.to_thread(_probe)
        except Exception as exc:
            ce = classify_live_error(exc)
            if ce.cls in ("invalid_api_key", "permission_denied"):
                raise HTTPException(status_code=400, detail=ce.message) from exc
            validated = False
            warning = ce.message
        finally:
            try:
                test_client.close()
            except Exception:
                pass

        set_gemini_api_key(key)
        return {"ok": True, "hasApiKey": True, "validated": validated, "warning": warning}

    # ── Conversation & Approved Tool Routes ───────────────────────────────────

    @application.post("/api/chat")
    async def chat_endpoint(req: ChatRequest):
        identity_id = req.identity or get_active_identity_id()
        return await generate_text_reply(
            message=req.message,
            identity_id=identity_id,
            history=req.history,
        )

    @application.post("/api/tts")
    async def tts_endpoint(req: TtsRequest):
        chunks = stream_speech(req.text, req.identity or get_active_identity_id())
        try:
            first = await chunks.__anext__()  # surface errors before the response starts
        except (TtsError, StopAsyncIteration) as exc:
            return JSONResponse({"ok": False, "error": str(exc) or "No audio."}, status_code=502)

        async def body():
            yield first
            async for chunk in chunks:
                yield chunk

        return StreamingResponse(body(), media_type="application/octet-stream")

    # ── Gemini Live Voice WebSocket ───────────────────────────────────────────

    @application.websocket("/live")
    async def live_socket(websocket: WebSocket):
        if not _is_request_allowed(
            websocket.headers.get("host"),
            websocket.headers.get("origin"),
            bound_port,
        ):
            await websocket.close(code=1008, reason="forbidden_origin")
            return
        identity_param = websocket.query_params.get("identity")
        resume = (websocket.query_params.get("resume") or "")[:2048] or None
        await handle_live_websocket(websocket, identity_param=identity_param, resume_handle=resume)

    # ── Single-File HTML Interface ────────────────────────────────────────────

    @application.get("/")
    def serve_index():
        return FileResponse(WEB_DIR / "index.html")

    return application


def _find_app_browser() -> Optional[str]:
    """Locate Microsoft Edge or Google Chrome for lightweight `--app` window launch."""
    candidates: List[str] = []
    if sys.platform == "win32":
        for env_key in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            base = os.environ.get(env_key, "")
            if not base:
                continue
            candidates.extend([
                str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
                str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"),
            ])
    for name in ("msedge", "microsoft-edge", "google-chrome", "chrome"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def launch_ui_window(url: str) -> None:
    """Open the local HTML HUD in Edge/Chrome `--app` mode, or fallback to browser."""
    browser = _find_app_browser()
    if browser:
        try:
            subprocess.Popen(
                [browser, f"--app={url}", "--window-size=1120,760"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except Exception:
            pass
    webbrowser.open(url)


def _already_running(url: str) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{url}/health", timeout=1.0) as res:
            return json.load(res).get("app") == "Jarvis V12 Public Demo"
    except Exception:
        return False


def _launch_when_ready(url: str, timeout: float = 25.0) -> None:
    """Open the window only once the server answers, so it never shows a connection error."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _already_running(url):
            break
        time.sleep(0.2)
    launch_ui_window(url)


def _pick_port(host: str, preferred: int, tries: int = 20) -> int:
    """Return `preferred` if it is free, otherwise the next free port."""
    for port in range(preferred, min(preferred + tries, 65535) + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind((host if host != "localhost" else "127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred


def _ensure_streams() -> None:
    """pythonw.exe has no console: send output to a small log file so print() never fails."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log = get_config_dir() / "jarvis.log"
        mode = "w" if log.exists() and log.stat().st_size > 1_000_000 else "a"
        stream = open(log, mode, encoding="utf-8", buffering=1)
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _watch_window(lifecycle: Lifecycle, server: "uvicorn.Server") -> None:
    while not server.should_exit:
        if lifecycle.should_exit():
            server.should_exit = True
            return
        time.sleep(1.0)


def main(argv: Optional[List[str]] = None) -> int:
    _ensure_streams()
    parser = argparse.ArgumentParser(description="Jarvis V12 Public Demo")
    parser.add_argument("--host", default=DEFAULT_HOST, choices=["127.0.0.1", "localhost"])
    parser.add_argument("--port", type=int, default=get_server_port())
    parser.add_argument("--no-browser", action="store_true", help="Run server without opening a window.")
    parser.add_argument(
        "--keep-running",
        action="store_true",
        help="Keep the server running after the window closes (default: quit with the window).",
    )
    args = parser.parse_args(argv)

    url = f"http://{args.host}:{args.port}"
    if _already_running(url):
        if not args.no_browser:
            launch_ui_window(url)
        return 0

    port = _pick_port(args.host, args.port)
    url = f"http://{args.host}:{port}"
    fastapi_app = create_app(port=port)
    lifecycle: Lifecycle = fastapi_app.state.lifecycle

    server = uvicorn.Server(
        uvicorn.Config(fastapi_app, host=args.host, port=port, log_level="warning", ws="auto")
    )

    if not args.no_browser:
        threading.Thread(target=_launch_when_ready, args=(url,), daemon=True, name="jarvis-ui").start()
        if not args.keep_running:
            threading.Thread(target=_watch_window, args=(lifecycle, server), daemon=True, name="jarvis-watch").start()

    print(f"[Jarvis V12 Demo] Starting on {url} (Ctrl+C to stop)", flush=True)
    server.run()
    return 0


app = create_app()

if __name__ == "__main__":
    raise SystemExit(main())
