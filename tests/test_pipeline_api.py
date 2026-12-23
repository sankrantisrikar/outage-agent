import asyncio

import pytest
from fastapi.testclient import TestClient

from app import metrics
from app.config import BUDGET_MS, PRICES
from app.speech import SimulatedSTT, SimulatedTTS, make_stt


def test_timings_recorded_for_every_stage_every_turn(play):
    call = play(["why is my bill so high", "10002", "5555"])
    assert len(call.turns) == 3
    for turn in call.turns:
        assert set(turn["timings"]) == set(metrics.STAGES)
        assert all(v >= 0 for v in turn["timings"].values())
        assert turn["timings"]["total_ms"] >= turn["timings"]["agent_ms"] >= turn["timings"]["tool_ms"]
    assert call.turns[2]["timings"]["tool_ms"] > 0  # verify_account + explain_bill hit SQLite
    report = metrics.summarize([t["timings"] for t in call.turns])
    assert report["stt_ms"]["simulated"] and report["tts_ms"]["simulated"] and not report["agent_ms"]["simulated"]
    assert report["total_ms"]["p95"] >= report["total_ms"]["p50"]


def test_simulated_speech_delay_is_seeded_and_slept(monkeypatch):
    a, b = SimulatedSTT(), SimulatedSTT()
    draws = [a.delay.draw_ms() for _ in range(200)]
    assert draws == [b.delay.draw_ms() for _ in range(200)]  # same seed, same sequence
    assert 200 < metrics.percentile(draws, 50) < 300 and max(draws) <= 1200
    monkeypatch.setenv("SIM_DELAY_SCALE", "0.1")
    loop_time = lambda coro: (asyncio.run(coro), None)[1]
    import time
    t0 = time.perf_counter()
    loop_time(SimulatedTTS().synthesize("hello", "en"))
    assert time.perf_counter() - t0 >= 0.01
    assert type(make_stt()).__name__ == "SimulatedSTT"


def test_percentile_and_budget_split():
    assert metrics.percentile(list(range(1, 101)), 50) == 50 and metrics.percentile(list(range(1, 101)), 95) == 95
    assert metrics.percentile([], 95) == 0.0
    assert sum(v for k, v in BUDGET_MS.items() if k != "total") == BUDGET_MS["total"]


def test_cost_computed_per_call(play):
    call = play(["my internet is down", "Northgate", "no thanks"])
    cost = call.cost()
    words_in = len("my internet is down Northgate no thanks".split())
    assert cost["audio_in_s"] == pytest.approx(words_in / 2.5, abs=0.01)
    assert cost["tool_calls"] == 1 and cost["tokens_estimated"] and cost["prices_are_placeholders"]
    speech = cost["audio_in_s"] * PRICES["stt_per_audio_minute"] + cost["audio_out_s"] * PRICES["tts_per_audio_minute"]
    tokens = cost["tokens_in"] * PRICES["llm_per_1k_input_tokens"] + cost["tokens_out"] * PRICES["llm_per_1k_output_tokens"]
    expected = speech / 60 + tokens / 1000 + PRICES["per_tool_call"]
    assert cost["cost_total"] == pytest.approx(expected, abs=1e-5) and cost["cost_total"] > 0
    assert cost["currency"] == "PLACEHOLDER_UNITS"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "api.db"))
    from app.server import app
    with TestClient(app) as c:
        yield c


def test_http_call_turn_by_turn(client):
    assert client.get("/health").json()["brain"] == "OfflineBrain"
    call_id = client.post("/calls").json()["call_id"]
    r = client.post(f"/calls/{call_id}/turns", json={"text": "No tengo internet, estoy en Riverside"}).json()
    assert r["lang"] == "es" and r["tools"] == ["check_outage"] and r["outcome"] == "resolved"
    r = client.post(f"/calls/{call_id}/turns", json={"text": "no, gracias"}).json()
    assert r["ended"] and r["cost"]["tool_calls"] == 1
    assert client.post(f"/calls/{call_id}/turns", json={"text": "hola"}).status_code == 409
    assert client.post("/calls/nope/turns", json={"text": "hola"}).status_code == 404
    assert client.post(f"/calls/{call_id}/turns", json={"text": ""}).status_code == 422
    detail = client.get(f"/calls/{call_id}").json()
    assert len(detail["turns"]) == 2 and detail["summary"]["language"] == "es"
    assert client.get("/metrics").json()["turns"] == 2


def test_websocket_call_and_kill_switch(client, monkeypatch):
    with client.websocket_connect("/ws/call") as ws:
        assert "call_id" in ws.receive_json()
        ws.send_text("मेरा इंटरनेट नहीं चल रहा है")
        assert ws.receive_json()["lang"] == "hi"
        ws.send_text("मुझे किसी इंसान से बात करनी है")
        last = ws.receive_json()
        assert last["handoff"] and last["handoff_summary"]["handoff_reason"] == "explicit_request"
    token = {"Authorization": "Bearer test-token"}
    assert client.post("/admin/agent", json={"enabled": False}, headers=token).status_code == 401  # no token set
    monkeypatch.setenv("ADMIN_TOKEN", "test-token")
    for wrong in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "test-token"}):
        assert client.post("/admin/agent", json={"enabled": False}, headers=wrong).status_code == 401
    assert client.get("/health").json()["agent_enabled"] is True
    assert client.post("/admin/agent", json={"enabled": False}, headers=token).json() == {"agent_enabled": False}
    call_id = client.post("/calls").json()["call_id"]
    r = client.post(f"/calls/{call_id}/turns", json={"text": "my internet is down"}).json()
    assert r["handoff"] and r["handoff_summary"]["handoff_reason"] == "agent_disabled"
    client.post("/admin/agent", json={"enabled": True}, headers=token)
