"""FastAPI service. Text stands in for audio: the request body carries the caller's words.

POST /calls                  start a call
POST /calls/{id}/turns       run one turn
GET  /calls/{id}             summary, cost and per-turn timings
WS   /ws/call                same loop over a WebSocket (send text, receive JSON)
GET  /metrics                p50/p95 per stage over recent turns
POST /admin/agent            kill switch: {"enabled": false} routes every call to a human
"""
import os
import uuid
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from . import config, metrics
from .db import init_db
from .pipeline import CallSession, make_brain
from .speech import make_stt, make_tts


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
    s.sessions = {}
    s.recent = deque(maxlen=20000)
    s.agent_enabled = os.environ.get("AGENT_ENABLED", "1") != "0"
    yield


app = FastAPI(title="Corvanet voice support agent (synthetic demo)", lifespan=lifespan)


def _new_session() -> CallSession:
    s = app.state
    call = CallSession(uuid.uuid4().hex[:12], s.stt, s.tts, s.brain, s.db_path, lambda: s.agent_enabled)
    s.sessions[call.call_id] = call
    return call


async def _run_turn(call: CallSession, text: str) -> dict:
    record = await call.turn(text.encode("utf-8"))
    app.state.recent.append(record["timings"])
    if record["ended"]:
        record["cost"] = call.cost()
    return record


@app.get("/health")
def health():
    return {"status": "ok", "agent_enabled": app.state.agent_enabled, "open_calls": len(app.state.sessions),
            "stt": type(app.state.stt).__name__, "tts": type(app.state.tts).__name__,
            "brain": type(app.state.brain).__name__}


@app.post("/calls")
def start_call():
    call = _new_session()
    return {"call_id": call.call_id, "greeting": call.greeting()}


@app.post("/calls/{call_id}/turns")
async def run_turn(call_id: str, body: TurnIn):
    call = app.state.sessions.get(call_id)
    if call is None:
        raise HTTPException(404, "unknown call")
    if call.state.ended:
        raise HTTPException(409, "call has ended")
    return await _run_turn(call, body.text)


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
    return metrics.summarize(list(app.state.recent))


@app.post("/admin/agent")
def set_agent(body: AgentSwitch):
    """No auth in this demo. Put this behind your own access control before any real use."""
    app.state.agent_enabled = body.enabled
    return {"agent_enabled": app.state.agent_enabled}


@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    await ws.accept()
    call = _new_session()
    await ws.send_json({"call_id": call.call_id, "greeting": call.greeting()})
    try:
        while not call.state.ended:
            await ws.send_json(await _run_turn(call, (await ws.receive_text())[:500] or "?"))
        await ws.close()
    except WebSocketDisconnect:
        pass
    finally:
        app.state.sessions.pop(call.call_id, None)
