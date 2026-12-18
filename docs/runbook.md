# Runbook

Scope: the prototype in this repo. Deployment steps below were **not executed** in the build environment (no Docker daemon, no cloud account). Treat them as unverified until someone runs them. Local commands (`uvicorn`, `pytest`, the kill switch endpoint) were run.

## Deploy

1. Build: `docker build -t voice-support-agent .` (unverified)
2. Run: `docker run -p 8000:8000 -v vsa-data:/data voice-support-agent` (unverified)
3. Without Docker: `pip install -r requirements.txt` then `uvicorn app.server:app --host 0.0.0.0 --port 8000 --workers 1` (this path was run locally)
4. Check: `curl localhost:8000/health`. It reports which STT, TTS and brain classes are active. If it says `SimulatedSTT`, no real speech is in the loop.

Settings (environment variables):

| Variable | Default | Meaning |
|---|---|---|
| `STT_BACKEND` | `simulated` | `faster_whisper` is an untested adapter |
| `TTS_BACKEND` | `simulated` | `piper` is an untested adapter |
| `BRAIN` | `offline` | `anthropic` needs `ANTHROPIC_API_KEY`. Untested against the API. |
| `MODEL` | `claude-haiku-5-5` | Model for the LLM brain |
| `DB_PATH` | `./support.db` | SQLite file. Created with synthetic data if missing. |
| `AGENT_ENABLED` | `1` | `0` starts the service with the agent off |
| `SIM_DELAY_SCALE` | `1` | Scales the simulated speech delay. Use `0` in tests. |

Rules:

- Run one worker. Sessions are in process memory. A second worker would lose calls.
- Put the service behind your own network controls. `/admin/agent` has no authentication.
- Before real use, replace the synthetic database, the PIN check and the placeholder prices.

## What to watch during an outage surge

`GET /metrics` returns p50 and p95 per stage over recent turns, plus the share of turns over budget. `GET /health` returns the number of open calls.

| Signal | Where | Act when |
|---|---|---|
| End to end p95 | `/metrics` `total_ms.p95` | Above 1500 ms |
| Which stage is slow | `/metrics` per-stage p95 against the split (350 / 10 / 650 / 400 ms) | Any stage above its share |
| Share of turns over budget | `/metrics` `share_over_budget` | Rising |
| Open calls | `/health` `open_calls` | Growing without bound (sessions do not expire yet) |
| Handoff reasons | `handoff_summary.handoff_reason` in turn responses | A jump in `repeated_misunderstanding` or `anger` |
| Booking rejections | Tool results `slot_taken` | Most callers get no slot: add slots or stop offering visits |
| Stale outage data | `outages` table | The agent tells callers "no known outage" during an outage. Update the table first, always. |

There is no dashboard and no alerting in this repo. Wire `/metrics` into whatever the team already uses.

## When latency goes over budget

1. Find the stage. Read per-stage p95 from `/metrics`.
2. Speech-to-text slow: use a smaller model or add capacity. Check the audio chunk size.
3. Agent slow with the LLM brain: set `BRAIN=offline` and restart. The offline brain measured 5.4 ms at p95 here and covers outage, bill and booking.
4. Tools slow: check the SQLite file's disk. Check for lock waits from many bookings.
5. Text-to-speech slow: shorten templates, or pre-render the fixed sentences per language.
6. Everything slow at once: the host is out of CPU. Shed load. Turn the agent off (next section) for a share of calls at the telephony layer.
7. If p95 stays over budget after one change: turn the agent off. A slow agent during an outage is worse than a queue.

A restart drops all calls in progress. Callers must be transferred to humans first, or they are cut off.

## Turn the agent off and route all calls to humans

Fast path, no restart (run and tested locally):

```bash
curl -X POST localhost:8000/admin/agent -H 'content-type: application/json' -d '{"enabled": false}'
```

Effect: every turn, on new and on running calls, skips the agent. The caller hears the handoff sentence in their language. The response carries `handoff: true` and a summary with reason `agent_disabled`. The telephony layer must act on that flag and transfer the call.

Turn it back on with `{"enabled": true}`. Check with `GET /health` (`agent_enabled`).

Durable path: set `AGENT_ENABLED=0` and restart. Use this if the service may restart on its own, because the fast switch is in memory only.

Hard path: point the phone number at the human queue in the telephony platform and bypass this service. Use this if the service itself is down. This step depends on the telephony setup and is not part of this repo.

After any of these: tell the support supervisor. Their queue is about to grow.

## After the incident

- Save `/metrics` output and a sample of handoff summaries before restarting.
- Add every misunderstood caller sentence to `evals/utterances.jsonl`, then fix keyword lists, then rerun `python evals/run_eval.py`.
- Clear test bookings from the database if any were made.
