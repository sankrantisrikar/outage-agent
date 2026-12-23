# Outage Agent

A phone agent for internet outages, in English, Spanish and Hindi, that acts only on what it heard clearly and brings in a person when it did not.

[![ci](https://github.com/sankrantisrikar/outage-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/sankrantisrikar/outage-agent/actions/workflows/ci.yml)

![A call as a timeline: what the caller said, what the agent heard with wrong words marked, and what it decided](docs/media/demo.gif)

This is a real recording of the app running on a laptop ([video](docs/media/demo.mp4), no sound). **[Open the replay](https://sankrantisrikar.github.io/outage-agent/demo/)** to play the clips yourself. It shows recorded calls. Nothing is running behind that page.

```bash
git clone https://github.com/sankrantisrikar/outage-agent.git
cd outage-agent
make demo
```

Needs Python 3.13 and make. No key, no account, no model download. `make demo` is **transcript mode**: you type what the caller says. For the microphone, run `make models` once (about 830 MB) and then `make demo-audio`.

Everything is synthetic: the provider "Corvanet", the customers, and every voice. No real caller has used this. The repository was called `outage-voice-agent` before, when all of its audio was simulated.

## The problem

During an outage, support lines fill with the same question. A voice agent can answer it, but a speech recognizer always returns words, even for a noisy line or an empty one. In the tests here, Whisper wrote words for 30 of 30 silent clips. An agent that trusts them can look up the wrong area or book a visit nobody asked for. Passing every unclear call to a person is safe, but then the agent helps nobody.

## How it works

```mermaid
flowchart LR
    wav["Caller audio"] --> vad{"Is anyone<br>speaking?"}
    vad -->|yes| whisper["Whisper small<br>words + confidence"]
    whisper --> gate{"Confidence<br>0.65 or more?"}
    gate -->|yes| agent["Language, intent,<br>call rules"] --> tools["Outage, bill and<br>booking tools"] --> piper["Piper reply"]
    vad -->|no| again["Ask again"]
    gate -->|no| again
    again -->|"second failed turn in a row"| person["A person, with<br>a summary"]
```

**The one rule:** what the agent barely heard may lead to a question or to a person, never to an action.

- Silence, low confidence, an unknown phrase and the same missing detail all count as a failed turn. Two in a row hand off.
- One exception: an unclear request for a person is honoured anyway. That mistake harms nobody.
- Rules that must always hold sit in the tools: no bill without a PIN, no booking without a yes in a later turn. The agent reads the account and time back before it books.
- Transcript mode and audio mode share everything after the gate.

## Results

85 test lines, spoken by two Piper voices per language, damaged in known ways, and heard by Whisper `small` on an Apple M4. Each cell shows **words wrong / intent right**.

<!-- table:short -->
| Line | English | Spanish | Hindi |
| --- | --- | --- | --- |
| Studio sound | 8% / 93% | 19% / 78% | 50% / 52% |
| Clear phone line | 8% / 93% | 20% / 80% | 59% / 50% |
| Phone, voices nearby, 10 dB | 13% / 87% | 28% / 76% | 83% / 47% |
| Phone, voices, 5 dB | 28% / 80% | 52% / 60% | 110% / 24% |
| Phone, voices, 0 dB | 119% / 46% | 94% / 32% | 152% / 20% |
| Phone, wind noise, 10 dB | 10% / 93% | 33% / 76% | 84% / 41% |
| Phone, wind noise, 0 dB | 34% / 63% | 50% / 56% | 107% / 32% |
<!-- end -->

On typed text the intent is right for 96% of English, 96% of Spanish and 97% of Hindi lines. Hindi collapses even on clean sound, and noise breaks all three.

What the confidence gate changes, on 28 test lines that were not used to choose the limit:

<!-- table:gate -->
| Test lines | Right | Asks again or hands off | Wrong action |
| --- | --- | --- | --- |
| Typed text, same lines | 288 (86%) | 24 (7%) | 24 (7%) |
| Audio, gate off | 132 (39%) | 162 (48%) | 42 (12%) |
| Audio, gate on | 107 (32%) | 216 (64%) | 13 (4%) |
<!-- end -->

Whole calls, 17 scripts per condition. All 17 end as scripted when typed:

<!-- table:calls -->
| Condition | Gate | Ended as scripted | Went to a person | Ended without a result | Did something not asked for |
| --- | --- | --- | --- | --- | --- |
| Clear phone line | off | 7 | 10 | 0 | 0 |
| Clear phone line | on | 5 | 12 | 0 | 0 |
| Phone, voices nearby, 10 dB | off | 7 | 10 | 0 | 0 |
| Phone, voices nearby, 10 dB | on | 5 | 12 | 0 | 0 |
| Phone, voices, 5 dB | off | 5 | 12 | 0 | 0 |
| Phone, voices, 5 dB | on | 4 | 13 | 0 | 0 |
| Phone, voices, 0 dB | off | 4 | 12 | 1 | 0 |
| Phone, voices, 0 dB | on | 4 | 13 | 0 | 0 |
<!-- end -->

- **Speech costs far more than the typed tests suggested.** On a clear phone line only 5 of 17 calls end as scripted with the gate on. The rest go to a person.
- **The gate shows no benefit in whole calls.** No wrong action happened with it off either: a wrong account number usually does not exist, and a booking needs a yes. There it only cost completed calls. It pays off for single requests, above.
- **Account numbers are the weak point.** On a clear line English gets 3 of 6 right and Hindi 0 of 6. A real service should take them from the keypad.

Time per turn, measured with the real models, one call at a time:

<!-- table:latency -->
| Stage | p50 ms | p95 ms | Slowest ms |
| --- | --- | --- | --- |
| Speech check and Whisper | 345 | 545 | 740 |
| Language detection | under 1 | under 1 | under 1 |
| Agent and tools | under 1 | 1 | 1 |
| Piper, whole reply | 106 | 239 | 248 |
| **Whole turn** | 447 | 769 | 855 |
| Whisper to first spoken sentence, if replies were streamed | 396 | 636 | 813 |
<!-- end -->

No turn of 42 passed the 1,500 ms budget. The wait grows with company: when four callers stop talking at the same moment, Whisper alone takes 1.1 seconds at p50, because one model serves them all. Other work was running on the Mac (load average 6 to 9).

These voices are easier to understand than real callers, and the same small family of voices was used throughout. Expect real results to be worse. Methods, intervals and raw files: [docs/benchmarks.md](docs/benchmarks.md).

## What was tested

108 automated tests, 6 of which need the speech models and are skipped without them. They include these attempts to break it. Rows with a clip count come from the evaluation.

| Attempt | Result |
|---|---|
| Silence, or wind noise with no caller (60 clips) | All stopped by the speech check |
| Other people talking, no caller (30 clips) | All passed the speech check, all stopped by the gate |
| Lines cut off half way (85 clips) | 3 wrong actions with the gate off, 0 with it on |
| An unclear "yes" to a booking | Nothing is booked, the agent asks again |
| The same detail misheard twice | Goes to a person. The first version asked for ever |
| An account that does not exist, twice | Goes to a person. The first version never did, because its counter was reset |
| A transcript that loops ("0002 0002 0002…") with high confidence | Not trusted |
| Guessing a PIN over many calls | Locked after five wrong PINs, then a person takes over |
| Kill switch without the token, or with none configured | Refused |
| Broken, stereo, oversized or 29 second uploads | Refused with a reason |
| The console's microphone button, with a recorded clip as a fake microphone | Heard, looked up and answered by the real models. This test needs `make models` and is skipped in CI |

## Design trade-offs

| Choice | Gains | Costs |
|---|---|---|
| Whisper `small` on the CPU | Private, free, runs on a laptop | Weak Hindi, and one caller at a time per model |
| One encoder pass on a 15 second window | Several times faster than the library's usual call | About 30 lines of lower-level code to maintain |
| Whisper's own confidence as the gate | No second model, one number to explain | It can be high and wrong |
| Keyword rules for intent | Every decision can be explained, no key | New phrasings and misspelled Hindi fail |
| Waiting for the whole sentence | Simple to test | Slower than streaming, no interrupting |

## Limitations

- **No real callers and no telephone network.** Synthetic voices, synthetic noise, one laptop.
- **Not ready for Hindi speakers.** About half of the requests are understood on a clear line, and no account number.
- **The gate can be fooled.** Of its remaining wrong actions on the test lines, most come from the keyword rules and one from "no, gracias" heard as "Well, yes, yes" at 0.70.
- The limit of 0.65 assumes one wrong action is as bad as five repeated questions. That is a judgement, not a measurement.
- A stored PIN is safe only while `PIN_PEPPER` stays secret, because there are only 10,000 PINs. `make demo` uses a public demo value.
- Only the kill switch needs a token. Starting calls and reading a call by its id do not.
- The Claude-based brain (`BRAIN=anthropic`) was never run against the real API. Only its tool loop is tested, with a fake client.
- No emergency dispatch, no real phone calls, no barge-in, one server process.

## Commands

| Command | What it runs |
|---|---|
| `make demo` | The console in transcript mode |
| `make models`, `make demo-audio` | Downloads the models, then runs with microphone, Whisper and Piper |
| `make test`, `make lint` | All tests, and the style check |
| `make eval` | The typed evaluation, and new scores from the saved transcripts. No models |
| `make bench` | Speaks, damages, transcribes and times everything again |
| `make record` | Records the example calls, video and replay again |

| Folder | Contents |
|---|---|
| `app/` | `gate.py` (the rule), `speech.py`, `pipeline.py`, `brain.py`, `tools.py`, `server.py` |
| `console/` | The page and the recorded calls |
| `evals/`, `results/` | Test lines, scoring and every result file |
| `docs/` | [Benchmarks](docs/benchmarks.md), [decisions](docs/decisions.md), [models and licences](docs/models.md), [runbook](docs/runbook.md), [discovery notes](docs/discovery.md), [interview notes](docs/interview.md) |

## Credits and license

Built by Srikar Sankranti with substantial help from Claude, Anthropic's AI model, which wrote much of the code, tests and documentation under my direction.

Whisper is by OpenAI, run through faster-whisper. Speech is by Piper. The code is under the [MIT License](LICENSE). The Hindi audio clips are CC BY-NC-SA 4.0, and `piper-tts` is a GPL-3.0 package that only audio mode installs: see [docs/models.md](docs/models.md).
