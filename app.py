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
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional


def _use_project_venv(root: Path) -> None:
    """Let a plain `python app.py` work after setup: continue inside the project's .venv."""
    venv = root / ".venv"
    if sys.platform == "win32":
        windowless = Path(sys.executable or "").stem.lower() == "pythonw"
        python = venv / "Scripts" / ("pythonw.exe" if windowless else "python.exe")
    else:
        python = venv / "bin" / "python"
    if not python.is_file() or Path(sys.prefix).resolve() == venv.resolve() or os.environ.get("JARVIS_IN_VENV"):
        return
    env = dict(os.environ, JARVIS_IN_VENV="1")
    child = subprocess.Popen([str(python), str(root / "app.py"), *sys.argv[1:]], env=env)
    while True:
        try:
            raise SystemExit(child.wait())
        except KeyboardInterrupt:
            continue  # Ctrl+C reached the child too; wait for it to close cleanly


if __name__ == "__main__":  # before the imports below, which need the installed packages
    _use_project_venv(Path(__file__).resolve().parent)

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
import uvicorn

_ROOT_DIR = Path(__file__).resolve().parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from actions.registry import get_tool_declarations  # noqa: E402
from core import memory  # noqa: E402
from core.config import (  # noqa: E402
    DEFAULT_HOST,
    set_memory_enabled,
    get_share_memory,
    set_share_memory,
    get_push_to_talk,
    set_push_to_talk,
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
from core.desktop import HOTKEYS, PUSH_TO_TALK_CHORD, PushToTalk, focus_window, start_hotkeys  # noqa: E402
from core.diagnose import run_diagnostics  # noqa: E402
from core.identities import IDENTITIES, get_identity  # noqa: E402

WEB_DIR = _ROOT_DIR / "web"
_LOOPBACK_HOSTNAMES = {"127.0.0.1", "localhost", "[::1]", "::1"}


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    identity: Optional[str] = None
    history: List[Dict[str, Any]] = Field(default_factory=list)


class IdentityRequest(BaseModel):
    identity: str


class MemoryEnabledRequest(BaseModel):
    enabled: bool


class PushToTalkRequest(BaseModel):
    enabled: bool


class UserNameRequest(BaseModel):
    userName: str = Field(..., min_length=1, max_length=60)


class ApiKeyRequest(BaseModel):
    apiKey: str = Field(..., min_length=1, max_length=256)


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    identity: Optional[str] = None
    emotion: Optional[str] = None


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

    @asynccontextmanager
    async def lifespan(app_: FastAPI):
        app_.state.loop = asyncio.get_running_loop()  # hotkey threads hand events to the page through it
        yield

    application = FastAPI(
        title="Jarvis V12 Public Demo",
        version="12.0.0-demo",
        lifespan=lifespan,
    )
    lifecycle = Lifecycle()
    application.state.lifecycle = lifecycle
    application.state.activations = 0  # bumped by the global hotkey; the page polls it
    application.state.last_action = "voice"
    application.state.ptt_held = False
    application.state.ptt_seq = 0
    application.state.subscribers = set()  # pages listening on /ws/shortcuts
    application.state.loop = None

    def broadcast(event: Dict[str, Any]) -> None:
        """Push a shortcut event to every open page (safe to call from the hotkey threads)."""
        loop = application.state.loop
        if loop is None:
            return
        for queue in list(application.state.subscribers):
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except Exception:
                pass

    application.state.broadcast = broadcast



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

    @application.get("/api/activation")
    def activation():
        st = application.state
        return {"count": st.activations, "action": st.last_action, "ptt": st.ptt_held, "pttSeq": st.ptt_seq}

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
            "userName": get_user_name(),
            "defaultTitle": ident.default_user_title,
            "time": get_local_time_details(),
            "approvedTools": [t["name"] for t in get_tool_declarations()],
            "hotkeys": [label for label, _key, _action in HOTKEYS] if sys.platform == "win32" else [],
            "pushToTalk": {
                "enabled": get_push_to_talk(),
                "supported": PushToTalk.supported(),
                "chord": "+".join(k.title() for k in PUSH_TO_TALK_CHORD),
            },
            "shareMemory": get_share_memory(),
        }

    @application.post("/api/config/pushtotalk")
    def set_ptt(req: PushToTalkRequest):
        set_push_to_talk(req.enabled)
        ptt = getattr(application.state, "ptt", None)
        if ptt is not None:
            ptt.start() if req.enabled else ptt.stop()
        return {"ok": True, "enabled": get_push_to_talk(), "supported": PushToTalk.supported()}

    @application.post("/api/diagnose")
    async def diagnose():
        return await run_diagnostics()

    @application.websocket("/ws/shortcuts")
    async def shortcuts_socket(websocket: WebSocket):
        if not _is_request_allowed(websocket.headers.get("host"), websocket.headers.get("origin"), bound_port):
            await websocket.close(code=1008, reason="forbidden_origin")
            return
        await websocket.accept()
        queue: asyncio.Queue = asyncio.Queue()
        application.state.subscribers.add(queue)
        try:
            while True:
                await websocket.send_text(json.dumps(await queue.get()))
        except Exception:
            pass
        finally:
            application.state.subscribers.discard(queue)

    @application.get("/api/memory")
    def get_memory():
        return {"ok": True, **memory.public_snapshot()}

    @application.post("/api/memory/enabled")
    def set_memory_flag(req: MemoryEnabledRequest):
        set_memory_enabled(req.enabled)
        return {"ok": True, **memory.public_snapshot()}

    @application.post("/api/memory/shared")
    def set_memory_shared(req: MemoryEnabledRequest):
        set_share_memory(req.enabled)
        return {"ok": True, **memory.public_snapshot()}

    @application.post("/api/memory/clear")
    def clear_memory():
        memory.clear()
        return {"ok": True, **memory.public_snapshot()}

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
            "userName": get_user_name(),
            "defaultTitle": ident.default_user_title,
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
        from core.gemini_client import make_client
        test_client = make_client(key)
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
        chunks = stream_speech(req.text, req.identity or get_active_identity_id(), req.emotion or "")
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
        await handle_live_websocket(
            websocket,
            identity_param=identity_param,
            resume_handle=resume,
            greet=websocket.query_params.get("greet") == "1",
        )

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


def _find_running(host: str, preferred: int) -> Optional[str]:
    """URL of an already running Jarvis: on the preferred port, or the one it used last."""
    ports = [preferred]
    try:
        ports.append(int((get_config_dir() / "port").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    for port in dict.fromkeys(ports):
        url = f"http://{host}:{port}"
        if _already_running(url):
            return url
    return None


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

    running = _find_running(args.host, args.port)
    if running:
        if not args.no_browser and not focus_window():
            launch_ui_window(running)
        return 0

    port = _pick_port(args.host, args.port)
    url = f"http://{args.host}:{port}"
    try:
        (get_config_dir() / "port").write_text(str(port), encoding="utf-8")
    except OSError:
        pass
    fastapi_app = create_app(port=port)
    lifecycle: Lifecycle = fastapi_app.state.lifecycle

    server = uvicorn.Server(
        uvicorn.Config(fastapi_app, host=args.host, port=port, log_level="warning", ws="auto")
    )

    if not args.no_browser:
        threading.Thread(target=_launch_when_ready, args=(url,), daemon=True, name="jarvis-ui").start()
        if not args.keep_running:
            threading.Thread(target=_watch_window, args=(lifecycle, server), daemon=True, name="jarvis-watch").start()

        def on_hotkey(action: str = "voice") -> None:
            st = fastapi_app.state
            st.activations += 1
            st.last_action = action
            st.broadcast({"type": "hotkey", "action": action, "count": st.activations})
            if action in ("mute", "stop"):
                return  # these act on the running window without pulling it forward
            if not focus_window():
                launch_ui_window(url)

        start_hotkeys(on_hotkey)

        def on_ptt(held: bool) -> None:
            st = fastapi_app.state
            st.ptt_held = held
            st.ptt_seq += 1
            st.broadcast({"type": "ptt", "held": held, "seq": st.ptt_seq})

        ptt = PushToTalk(on_ptt)
        fastapi_app.state.ptt = ptt
        if get_push_to_talk():
            ptt.start()

    print(f"[Jarvis V12 Demo] Starting on {url} (Ctrl+C to stop)", flush=True)
    server.run()
    return 0


app = create_app()

if __name__ == "__main__":
    raise SystemExit(main())
