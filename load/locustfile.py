"""Outage surge load test (Locust). Each simulated caller plays scripted multi-turn calls.

  pip install -r requirements-load.txt
  locust -f load/locustfile.py --headless -u 50 -r 5 -t 60s --host http://127.0.0.1:8099

Text stands in for audio. Start the server with SIM_DELAY_SCALE=1 to add the invented
speech delay used for results/simulated/. This says nothing about real speech capacity.
Results are written to $LOAD_OUT (default results/load.json) when the run stops.
"""
import json
import os
import platform
import random
import time
from pathlib import Path

from locust import HttpUser, between, events, task

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = [json.loads(line) for line in (ROOT / "evals" / "calls.jsonl").open(encoding="utf-8") if line.strip()]
BUDGET_MS = json.loads((ROOT / "config" / "latency.json").read_text())["budget_ms"]["total"]
STATS = {"start": None, "turns": [], "server_ms": [], "errors": 0, "requests": 0, "calls_completed": 0,
         "calls_started": 0}


def pct(values, p):
    ordered = sorted(values)
    return round(ordered[max(0, -(-p * len(ordered) // 100) - 1)], 1) if ordered else None


@events.test_start.add_listener
def on_start(environment, **kw):
    STATS["start"] = time.time()


@events.request.add_listener
def on_request(name, response_time, exception, response, **kw):
    STATS["requests"] += 1
    if exception is not None:
        STATS["errors"] += 1
    elif name == "turn":
        STATS["turns"].append((time.time() - STATS["start"], response_time))
        STATS["server_ms"].append(response.json()["timings"]["total_ms"])


@events.quitting.add_listener
def on_quit(environment, **kw):
    duration = time.time() - STATS["start"]
    lat = [ms for _, ms in STATS["turns"]]
    opts = environment.parsed_options
    buckets = []
    for start in range(0, int(duration) + 1, 10):
        window = [ms for t, ms in STATS["turns"] if start <= t < start + 10]
        if window:
            buckets.append({"from_s": start, "turns": len(window), "p50_ms": pct(window, 50), "p95_ms": pct(window, 95)})
    report = {
        "caveat": "Speech-to-text and text-to-speech times are SIMULATED delays from config/latency.json. "
                  "Text stands in for audio. Only HTTP, agent, tool and SQLite time is real.",
        "setup": {"tool": "locust", "users": opts.num_users, "spawn_rate_per_s": opts.spawn_rate,
                  "duration_s": round(duration, 1), "think_time_s": "1 to 2 between turns", "server": "uvicorn, 1 worker",
                  "cpu_count": os.cpu_count(), "cpu": platform.processor() or platform.machine(),
                  "python": platform.python_version(), "load_generator": "same machine as the server"},
        "calls_started": STATS["calls_started"], "calls_completed": STATS["calls_completed"],
        "turns": len(lat), "turns_per_second": round(len(lat) / duration, 2),
        "turn_latency_ms_client": {"p50": pct(lat, 50), "p95": pct(lat, 95), "max": max(lat, default=None)},
        "turn_latency_ms_server": {"p50": pct(STATS["server_ms"], 50), "p95": pct(STATS["server_ms"], 95)},
        "requests": STATS["requests"], "errors": STATS["errors"],
        "error_rate": round(STATS["errors"] / max(1, STATS["requests"]), 4),
        "budget_ms": BUDGET_MS,
        "share_of_turns_over_budget": round(sum(ms > BUDGET_MS for ms in lat) / max(1, len(lat)), 4),
        "per_10s_window": buckets,
    }
    out = Path(os.environ.get("LOAD_OUT", ROOT / "results" / "load.json"))
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2))


class Caller(HttpUser):
    wait_time = between(1, 2)  # think/speak time between turns

    @task
    def scripted_call(self):
        script = random.choice(SCRIPTS)
        STATS["calls_started"] += 1
        call_id = self.client.post("/calls", name="start_call").json()["call_id"]
        for text in script["turns"]:
            self.wait()
            resp = self.client.post(f"/calls/{call_id}/turns", json={"text": text}, name="turn")
            if resp.status_code != 200 or resp.json()["ended"]:
                break
        self.client.delete(f"/calls/{call_id}", name="end_call")
        STATS["calls_completed"] += 1
