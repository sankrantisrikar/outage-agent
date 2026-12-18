# Multilingual voice support agent

A phone support agent for a broadband provider during an outage surge. It answers in English, Spanish and Hindi. It checks outages, explains a bill after a PIN check, books a technician, and hands off to a human with a call summary.

The provider ("Corvanet") is invented. All data is synthetic. This is a portfolio project, not a customer deployment.

## What ran here and what did not

Read this first. The build environment had no microphone, no GPU, no speech API keys, no LLM key and no Docker daemon.

| Part | Status |
|---|---|
| Turn pipeline, offline agent brain, tools, SQLite, handoff, cost tracking | Ran here. Covered by 41 passing tests. |
| FastAPI service (HTTP and WebSocket), CLI | Ran here. |
| Language detection, intent, slot and call evals | Ran here on text. Numbers below. |
| Load test with Locust | Ran here against the local service. Numbers below. |
| Speech-to-text and text-to-speech | **Simulated.** Text passes through unchanged. The stage time is a delay drawn from a seeded distribution in `config/latency.json`. No audio was recorded, recognized or produced. |
| Real speech adapters (`FasterWhisperSTT`, `PiperTTS`) | **Not run. Untested sketch.** |
| LLM brain (`AnthropicBrain`, `anthropic` SDK with tool use) | **Not run against the API.** No key was available. Only its tool loop was unit tested with a fake client. Prompt quality, latency and cost are unverified. |
| Dockerfile, GitHub Actions workflow | **Not executed. Unverified.** |
| Unit prices in `config/prices.json` | **Placeholders.** Not real vendor prices. |

Consequences you should keep in mind:

- No number in this repo says anything about speech recognition accuracy or real speech latency.
- Every end to end latency number is mostly simulated speech delay. Only agent, tool, database and HTTP time is measured.
- Eval accuracy is on clean typed text. Real transcripts will have recognition errors, and accuracy will be lower by an unknown amount.

## Turn pipeline

```
caller audio (here: text bytes)
   |
   v
[1 Speech-to-text]     SimulatedSTT (used here)  | FasterWhisperSTT (untested)   env STT_BACKEND
   |  transcript
   v
[2 Language detection] offline: Devanagari script check, then word lists (en, es, hi)
   |  transcript + language
   v
[3 Agent brain]        OfflineBrain (used here)  | AnthropicBrain (untested)     env BRAIN
   |     |-- tools --> check_outage, verify_account, explain_bill,
   |     |             list_slots, book_technician, handoff_to_human --> SQLite
   |  reply text from per-language templates
   v
[4 Text-to-speech]     SimulatedTTS (used here)  | PiperTTS (untested)           env TTS_BACKEND
   |
   v
reply audio (here: text bytes)   + per-stage timings, cost counters, handoff summary
```

Latency budget per turn: 1500 ms. Split: speech-to-text 350, language detection 10, agent and tools 650, text-to-speech 400, network margin 90. The split is a design target in `config/latency.json`. It has not been checked against a real speech service.

Safety rules live in the tool layer (`app/tools.py`), so they bind both brains:

- `explain_bill` refuses until `verify_account` has passed for that account in this call.
- `book_technician` is the only write. It commits only when `confirmed=true` arrives in a later turn than the matching proposal. A UNIQUE constraint on (area, slot) prevents double booking, also under a race.

Handoff triggers: explicit request, two failed turns in a row, anger keywords, a known out of scope topic, two wrong PINs, no open slots, or the kill switch. Each handoff returns a summary: language, verified or not, account, intent, what was done, open issue, last caller utterance.

## Run it in 5 commands

```bash
pip install -r requirements.txt
python -m pytest -q
python evals/run_eval.py
python -m app.cli play evals/calls.jsonl --id es_bill_01
uvicorn app.server:app --port 8000
```

Then, in another shell:

```bash
curl -s -X POST localhost:8000/calls
curl -s -X POST localhost:8000/calls/<call_id>/turns -H 'content-type: application/json' -d '{"text": "mera net nahi chal raha, Northgate"}'
```

Other commands:

```bash
python -m app.cli bench --repeat 3 --out results/latency.json
locust -f load/locustfile.py --headless -u 50 -r 5 -t 60s --host http://127.0.0.1:8000
```

## Measured results

All numbers below come from runs in the build environment: Linux, Python 3.13.18, 2 vCPUs (Intel Xeon, 2.10 GHz), 8 GB RAM, no GPU. Raw output is in `results/`.

### Evals (text input, offline brain)

Data: 85 hand-written utterances in `evals/utterances.jsonl` (27 English, 25 Spanish, 15 Hindi in Devanagari, 18 romanized Hindi). They include typos, mixed-language lines and out of scope requests. Plus 17 scripted calls in `evals/calls.jsonl`.

| Metric | Result |
|---|---|
| Language detection, all | 84/85 (98.8%) |
| Language detection, romanized Hindi | 17/18 (94.4%) |
| Language detection, mixed-language lines | 3/4 (75%) |
| Intent, all | 82/85 (96.5%) |
| Intent, English / Spanish / Hindi Devanagari / Hindi romanized | 26/27, 24/25, 14/15, 18/18 |
| Intent, "test" split only | 26/28 (92.9%) |
| Slots, exact match per utterance | 82/85 (96.5%) |
| Anger flag | 85/85 (5 of the 85 are angry) |
| Task completion on scripted calls | 17/17 (6 resolved by tool, 5 booked, 5 handed off, 1 declined booking) |

How to read these:

- The first run, before any tuning, is kept in `results/eval_baseline.json`: intent 78/85, language 84/85, slots 82/85, calls 17/17. I then added four keywords to fix four "dev" misses. No "test" row was used for tuning.
- One person wrote the keyword lists and the utterances. The set is small and not independent. Treat these as an upper bound, not as field accuracy.
- The 17/17 on calls says the state machine works on scripts written for it. It is not a completion rate for real callers.
- Speech is simulated, so there are no recognition errors in any of this.

Weak spots found:

- "Slow internet" has no keywords. "el wifi va muy lento hoy" and "नेट बहुत धीमा चल रहा है" are both classed out of scope (2 of the 3 remaining intent misses).
- Day and time words are extracted even when they are not about a booking. "since this morning" yields a period slot. "What's the weather like tomorrow?" is read as a slot answer, not as out of scope.
- Hinglish with mostly English words is detected as English ("mera internet down hai since morning").
- Word lists only know what is in them. Any new phrasing fails until someone adds it. Two failed turns hand off to a human, which limits the damage.

### Latency per turn

In-process, one call at a time, 168 turns (17 scripted calls, 3 repeats). From `results/latency.json`.

| Stage | p50 ms | p95 ms | Source |
|---|---|---|---|
| Speech-to-text | 229.3 | 471.1 | **Simulated** delay from config |
| Language detection | 0.05 | 0.12 | Measured |
| Agent, including tools | 2.0 | 5.4 | Measured (offline brain) |
| Tools and SQLite only | 0.01 | 2.4 | Measured |
| Text-to-speech | 304.5 | 542.8 | **Simulated** delay from config |
| End to end | 568.4 | 857.3 | Mostly simulated |

Turns over the 1500 ms budget: 0 of 168. This only shows that the non-speech parts are cheap with the offline brain. The agent budget of 650 ms is meant for an LLM call, and that path was not run.

### Load test (outage surge)

Locust, 60 seconds per run, ramp over the first 10 seconds. Each simulated caller plays random scripted multi-turn calls with 1 to 2 seconds of think time between turns. Server: uvicorn, 1 worker. The load generator ran on the same 2 vCPU machine. From `results/load_*_users.json`.

| Concurrent callers | Calls completed | Turns | Turns per second | Turn p50 ms | Turn p95 ms | Error rate | Turns over budget |
|---|---|---|---|---|---|---|---|
| 50 | 317 | 1091 | 18.1 | 571.1 | 839.1 | 0 of 1771 requests | 0% |
| 200 | 1266 | 4321 | 72.0 | 571.4 | 853.1 | 0 of 7022 requests | 0% |
| 600 | 3751 | 12851 | 213.8 | 585.3 | 884.2 | 0 of 20820 requests | 0% |

Caveats, stated next to the numbers on purpose:

- Speech stage times are **simulated** sleeps. A sleeping coroutine costs no CPU. Real speech models need a lot of CPU or GPU, so real capacity will be far lower than this table suggests.
- What the table does show: the service code, the tool layer and SQLite add about 14 ms to p50 and 45 ms to p95 between 50 and 600 callers on this hardware. The service was not pushed to its breaking point.
- Most booking attempts under load were rejected as "slot taken", because many callers share few slots. That is the intended behavior. No double booking occurred in tests that check for it.
- Calls still in flight when Locust stopped were left in server memory (681 open sessions after the last run). There is no session expiry yet.

### Cost per call

`CallSession.cost()` counts audio seconds, tokens and tool calls, then multiplies by `config/prices.json`. Audio seconds are simulated from word count at 150 words per minute. Token counts for the offline brain are estimates (characters divided by 4). The offline brain uses no tokens in reality. The unit prices are placeholders, so this repo reports no cost figure. Set your own prices first.

## Plugging in a real speech service

1. Implement `transcribe(audio: bytes) -> str` and `synthesize(text, lang) -> bytes` (see the Protocols in `app/speech.py`).
2. Register the class in `make_stt()` or `make_tts()`. Select it with `STT_BACKEND` or `TTS_BACKEND`.
3. Replace the text request body in `app/server.py` with audio frames from your telephony provider.
4. Rerun `python -m app.cli bench` and the load test. Replace every simulated number in this README with measured ones.

`FasterWhisperSTT` and `PiperTTS` are untested starting points. Check the Hindi voice quality and the romanized versus Devanagari output of your recognizer before anything else. The agent always replies in Devanagari for Hindi, because a speech synthesizer needs it.

To use the LLM brain: `BRAIN=anthropic ANTHROPIC_API_KEY=... MODEL=claude-haiku-5-5`. Untested. Expect to fix things.

## Known limitations

- No real audio anywhere. No barge-in, no streaming partial transcripts, no silence handling, no telephony.
- Keyword NLU. It fails on phrasing outside its lists and has no confidence score.
- The eval set is small and written by the author.
- Sessions live in process memory. One worker only, no expiry, lost on restart.
- The admin kill switch endpoint has no authentication.
- The PIN check is a demo. It is not a real identity check. PINs are stored in plain text in the synthetic database.
- The calendar is synthetic: one week, Monday to Saturday, "tomorrow" always means Tuesday.
- Spoken number words ("one zero zero four two") are not parsed. Digits are.
- Anger detection is a word list. It misses polite fury and flags quoted words.

## What to build next

1. Run a real speech-to-text model on recorded test calls in all three languages. Measure word error rate and its effect on intent accuracy.
2. Run the LLM brain against the same evals and compare it with the offline brain on accuracy, latency and cost.
3. Collect real transcripts from the support team and rebuild the eval set from them, with a truly held-out test split.
4. Streaming: start text-to-speech on the first sentence, support barge-in.
5. Move sessions to a shared store with expiry so the service can run more than one worker.
6. Add "slow connection" as an intent and a line check tool.

## Layout

```
app/        pipeline, speech interfaces, language detection, NLU, brains, tools, server, CLI
app/data/   reply templates and keyword lists per language (JSON, editable without code changes)
config/     latency budget, simulated speech delays, placeholder prices
evals/      utterances.jsonl, calls.jsonl, run_eval.py
load/       locustfile.py
tests/      pytest suite
results/    JSON output of the runs reported above
docs/       discovery.md, decisions.md, runbook.md
```
