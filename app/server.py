"""FastAPI service and the call console.

Transcript mode (default) takes typed words. Audio mode takes WAV and needs the speech models.

POST /calls                  start a call
POST /calls/{id}/turns       run one turn from text (transcript mode)
POST /calls/{id}/audio       run one turn from a WAV body (audio mode)
POST /demo/rerun/{id}        put a recorded call through this server again
GET  /calls/{id}             summary, cost and per-turn timings
WS   /ws/call                same loop over a WebSocket (send text, receive JSON)
GET  /metrics                p50/p95 per stage over recent turns
POST /admin/agent            kill switch: {"enabled": false} routes every call to a human. Needs ADMIN_TOKEN
"""
import base64
import hmac
import json
import os
import tempfile
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, metrics
from .db import init_db
from .pipeline import CallSession, OfflineBrain, make_brain
from .speech import Heard, SimulatedSTT, SimulatedTTS, make_stt, make_tts

CONSOLE = config.ROOT / "console"
MAX_WAV_BYTES = 3_000_000  # 28 seconds at 48 kHz fits
IDLE_SECONDS = 1800


class TurnIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class AgentSwitch(BaseModel):
    enabled: bool


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = app.state
    s.db_path = config.db_path()
    if not os.path.exists(s.db_path):
        init_db(s.db_path)
    s.stt, s.tts, s.brain = make_stt(), make_tts(), make_brain()
    s.demo_brain = OfflineBrain()
    s.sessions = {}
    s.recent = deque(maxlen=20000)
    s.agent_enabled = os.environ.get("AGENT_ENABLED", "1") != "0"
    yield


app = FastAPI(title="Corvanet voice support agent (synthetic demo)", lifespan=lifespan)


def _new_session() -> CallSession:
    s = app.state
    now = time.monotonic()
    for old in [k for k, c in s.sessions.items() if now - c.last_used > IDLE_SECONDS]:
        del s.sessions[old]
    call = CallSession(uuid.uuid4().hex[:12], s.stt, s.tts, s.brain, s.db_path, lambda: s.agent_enabled)
    s.sessions[call.call_id] = call
    return call


def _open_call(call_id: str) -> CallSession:
    call = app.state.sessions.get(call_id)
    if call is None:
        raise HTTPException(404, "unknown call")
    if call.state.ended:
        raise HTTPException(409, "call has ended")
    return call


def _audio_mode() -> bool:
    return not isinstance(app.state.stt, SimulatedSTT)


async def _run_turn(call: CallSession, audio: bytes) -> dict:
    record = await call.turn(audio)
    app.state.recent.append(record["timings"])
    if record["ended"]:
        record["cost"] = call.cost()
    return record


@app.get("/health")
def health():
    return {"status": "ok", "agent_enabled": app.state.agent_enabled, "open_calls": len(app.state.sessions),
            "mode": "audio" if _audio_mode() else "transcript",
            "stt": type(app.state.stt).__name__, "tts": type(app.state.tts).__name__,
            "brain": type(app.state.brain).__name__}


@app.post("/calls")
def start_call():
    call = _new_session()
    return {"call_id": call.call_id, "greeting": call.greeting()}


@app.post("/calls/{call_id}/turns")
async def run_turn(call_id: str, body: TurnIn):
    call = _open_call(call_id)
    if _audio_mode():
        raise HTTPException(409, "this server listens to audio: send WAV to /calls/{id}/audio")
    return await _run_turn(call, body.text.encode("utf-8"))


@app.post("/calls/{call_id}/audio")
async def run_audio_turn(call_id: str, request: Request):
    from .audio import BadAudio
    call = _open_call(call_id)
    if not _audio_mode():
        raise HTTPException(409, "speech models are off: start with `make demo-audio`")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_WAV_BYTES:
            raise HTTPException(413, "recording too large")
    try:
        record = await _run_turn(call, body)
    except BadAudio as exc:
        raise HTTPException(422, str(exc)) from None
    return record | {"reply_audio": _data_url(call.last_audio)}


def _data_url(wav: bytes) -> str:
    return "data:audio/wav;base64," + base64.b64encode(wav).decode()


class _RecordedSTT:
    """Hands back what Whisper heard when the call was recorded."""

    async def transcribe(self, audio: bytes, call_lang: str | None = None) -> Heard:
        return Heard(**json.loads(audio))


@app.post("/demo/rerun/{call_id}")
async def rerun(call_id: str):
    """Run a recorded call again on a throwaway database. In audio mode Whisper hears the clips again.
    In transcript mode the recorded words and confidence go through the live rules."""
    recorded = json.loads((CONSOLE / "calls.json").read_text(encoding="utf-8"))["calls"]
    script = next((c for c in recorded if c["id"] == call_id), None)
    if script is None:
        raise HTTPException(404, "unknown recorded call")
    live = _audio_mode()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        path = os.path.join(folder, "demo.db")
        init_db(path)
        stt = app.state.stt if live else _RecordedSTT()
        call = CallSession(call_id, stt, SimulatedTTS(), app.state.demo_brain, path)
        for turn in script["turns"]:
            if call.state.ended:
                break
            clip = (CONSOLE / turn["clip"]).read_bytes() if live else json.dumps(turn["heard_raw"]).encode()
            await call.turn(clip)
    return {"source": "whisper" if live else "recorded transcript", "outcome": call.outcome(), "turns": call.turns}


@app.get("/calls/{call_id}")
def get_call(call_id: str):
    call = app.state.sessions.get(call_id)
    if call is None:
        raise HTTPException(404, "unknown call")
    return {"summary": call.summary(), "cost": call.cost(), "turns": call.turns}


@app.delete("/calls/{call_id}")
def end_call(call_id: str):
    return {"removed": app.state.sessions.pop(call_id, None) is not None}


@app.get("/metrics")
def get_metrics():
    return metrics.summarize(list(app.state.recent), _audio_mode())


@app.post("/admin/agent")
def set_agent(body: AgentSwitch, authorization: str = Header(default="")):
    """Closed unless the server was started with ADMIN_TOKEN and the caller sends it."""
    token = os.environ.get("ADMIN_TOKEN", "")
    if not token or not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "a valid admin token is required", {"WWW-Authenticate": "Bearer"})
    app.state.agent_enabled = body.enabled
    return {"agent_enabled": app.state.agent_enabled}


@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    await ws.accept()
    if _audio_mode():
        await ws.close(1008, "this server listens to audio")
        return
    call = _new_session()
    await ws.send_json({"call_id": call.call_id, "greeting": call.greeting()})
    try:
        while not call.state.ended:
            await ws.send_json(await _run_turn(call, ((await ws.receive_text())[:500] or "?").encode("utf-8")))
        await ws.close()
    except WebSocketDisconnect:
        pass
    finally:
        app.state.sessions.pop(call.call_id, None)


app.mount("/", StaticFiles(directory=CONSOLE, html=True), name="console")
