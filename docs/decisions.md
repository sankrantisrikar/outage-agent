# Design decisions

## ADR 002: A real audio path, and an agent that knows when it did not hear

Status: accepted. Date: 24 December 2026. ADR 001 below is the original text-only design; where the two disagree, this one wins.

### The idea

A speech recognizer always returns something, even for a bad line or an empty one. The central rule of this version is:

> **What the agent barely heard may lead to a question or to a person. It may never lead to an action.**

### Design

```
WAV -> [1 speech check] -> [2 Whisper] -> [3 confidence gate] -> language -> agent and tools -> [Piper] -> WAV
          | no speech                          | low confidence
          +------------> ask again; the second failed turn in a row hands off to a person <----+
```

- **Speech check.** Silero VAD (it ships inside faster-whisper) runs before Whisper, because Whisper can invent words for silence.
- **Recognition.** Whisper `small`, int8, on the CPU. The language guess is limited to English, Spanish and Hindi.
- **Confidence gate.** Confidence is `exp(mean token log-probability)`. Below the threshold the words are not used, with one exception: a request for a person, or anger, still hands off. That direction is always safe.
- **One failure counter.** Silence, low confidence, an unknown phrase and the same question asked twice all count. Two in a row hand off.
- **Two modes, one pipeline.** Transcript mode passes text through and needs no models. Audio mode uses the models. Everything after stage 3 is the same code.

### Measurement plan, fixed before the results were seen

1. Speak the existing 85 evaluation lines with Piper, using two voices per language. One of the two is also the voice the agent answers with.
2. Degrade them: phone band (8 kHz, mu-law), then speech babble or pink noise at 10, 5 and 0 dB.
3. Report word error rate, then intent accuracy against clean text on the same lines.
4. Choose the confidence threshold on the `dev` lines only. Report the `test` lines separately.
5. Compare with the gate off. The number that matters is **wrong actions**, not accuracy alone.
6. Keep the first run, made before any change to the language rules.

### Choices

| Choice | Alternative | Reason |
|---|---|---|
| Whisper `small` | `base`, `medium` | The brief asks for a small model. Hindi needs more than `base`. `medium` is about 1.5 GB and slower |
| Score from the recognizer itself | A second model that judges the transcript | One number, no extra latency, easy to explain. Its weakness is measured, not assumed |
| Piper for test speech and for replies | Recordings of people | No consent or privacy problem, and every clip can be made again. Synthetic speech is easier than real callers |
| Hindi voices `pratham` and `priyamvada` | `rohan` | `rohan` was trained on data whose licence forbids redistribution. The two chosen are CC BY-NC-SA 4.0, so the Hindi clips here are non-commercial. See [models.md](models.md) |
| Plain HTML, CSS and JavaScript page | A framework | One view, no build step |
| Turn by turn | Streaming and barge-in | Much larger, and it would hide the central idea |

### What the measurements changed

- **The recognizer call.** The library's usual call took about 1.3 s at p50, because it runs the encoder twice on a 30 second window. `WhisperSTT.recognize` runs it once on 15 seconds and takes about 0.3 s. An 8 second window was faster still, but produced a loop with a confidence of 0.93.
- **Loops are never trusted**, whatever their confidence. The test is Whisper's own compression limit.
- **Two language rules after the first scored run:** numbers spoken as words, and one spelling for similar Hindi letters. The first run is kept in `results/audio/first_run.json`.
- **The limit is 0.65**, by the rule written above. It costs 25 of 132 right answers on the test lines.
- **The current language counts ten times**, up from three, after a Spanish "sí" was heard as "See you" and changed the language of a booking. The call test shows no real gain from it. It is kept because it is safe: a caller who does switch is still followed when the evidence is strong.
- **Two old faults found on the way.** A wrong account number reset the failure counter, so the caller was asked for ever. The same happened when a digit was lost. Both now reach a person after two tries.
- **Read-back.** The booking question now includes the account number, so a caller can catch a misheard one.
- **The gate was not shown to help in whole calls.** It stays, because single requests show the risk clearly and 68 calls are few. Using a lower limit where a yes is required anyway is the next thing to try.

### Security changes

- **Kill switch.** `POST /admin/agent` now needs `Authorization: Bearer <ADMIN_TOKEN>`. If the server has no token set, the endpoint refuses everyone.
- **PINs.** Stored as salted scrypt over an HMAC with a key from `PIN_PEPPER`. A four digit PIN has only 10,000 values, so a salted hash alone falls in minutes to anyone holding the database. The key, kept outside the database, is what protects it.
- **PIN guessing.** Two tries per call was the only limit, with unlimited calls. Five wrong PINs on an account now lock automated checks for that account until a person resets it.
- **PINs in logs.** Digits are masked in stored turns, tool logs and handoff summaries when the caller gives a PIN.

### Out of scope

Telephony, real callers, streaming, barge-in, emergency dispatch, and any test of the LLM brain against a real API.

---

# ADR 001: Pipeline design for the voice agent

Status: accepted for the prototype. Date: December 2026.

## Context

Callers flood the phone line during an outage. They speak English, Spanish or Hindi. The agent must answer inside a per-turn budget of 1500 ms, must never read bill details to an unverified caller, and must never book a visit without a yes. The support team must be able to see what the agent did and turn it off.

Note on evidence: no option below was measured with real audio in this project. The tradeoffs are reasoning, not benchmarks. The latency numbers in the README are simulated for the speech stages.

## Options

### A. Cascaded: speech-to-text, then a text agent, then text-to-speech

Three separate stages with text between them.

- Latency: three stages add up. The budget must be split and each stage watched. Streaming can hide part of it.
- Cost: three metered services, or three self-hosted models. Each can be swapped for a cheaper one on its own.
- Languages: each stage needs en, es and hi support. Weak Hindi in one stage does not block the others, since a stage can be replaced per language.
- Control: high. The transcript and the reply are plain text. They can be logged, tested, filtered and shown to a human agent. Tool rules are easy to enforce. A deterministic brain can replace the model.

### B. A single speech-to-speech model

One model takes audio in and produces audio out, with tool calls.

- Latency: likely the lowest, and turn-taking feels more natural.
- Cost: one vendor, one price. Fewer levers to reduce it.
- Languages: whatever the one model supports. If Hindi quality is poor, there is no part to swap.
- Control: lower. There is less text to inspect in the middle. Testing needs audio fixtures. It is harder to guarantee that a reply came from an approved template.

### C. Touch-tone menu with no AI

"Press 1 for outage status." Recorded prompts per language.

- Latency: effectively instant per step.
- Cost: lowest.
- Languages: needs a language menu first, and a recorded prompt set per language.
- Control: total. Nothing unexpected can be said.
- Limits: account numbers by keypad work. Free-form problems do not. Booking a slot by keypad is slow. Callers in a hurry tend to press zero for an agent, which does not relieve the queue.

## Decision

Option A, the cascaded pipeline, with every stage behind an interface.

Reasons:

1. Control matters most here. A wrong bill disclosure or an unwanted booking costs more than a slow turn. Text between stages makes the rules testable. All 41 tests at that time ran on text.
2. Three languages with uneven model quality argue for swappable parts.
3. It could be built and evaluated in an environment with no audio at all. Only the two speech stages had to be simulated.
4. The agent brain has a deterministic implementation. If the model is down or too slow, the service still answers the top three call reasons.

Accepted costs: more moving parts, summed latency, and a less natural conversation than option B.

Option C is not discarded. It is the fallback: the runbook's kill switch routes all calls to humans, and a recorded outage notice in three languages is a sensible thing to have next to it.

## Smaller decisions

- Replies come from templates per language, not free generation. The offline brain can only say approved sentences. The LLM brain is not bound by this yet.
- Safety checks sit in the tool layer, not in the prompt. Verification and booking confirmation hold for any brain.
- Language detection is local and cheap (script check plus word lists). It avoids a model call, and it failed on 1 of 85 eval lines (a Hinglish sentence). A recognizer's own language tag should be compared with it once real audio exists.
- SQLite for the prototype. The UNIQUE constraint on (area, slot) is the double booking guard.

## What to revisit

- After the first real audio test: is the 1500 ms split realistic? Which stage breaks it?
- If turn-taking feels slow to callers: test option B for English first, keep A for Hindi.
- If keyword NLU misses too much on real transcripts: make the LLM brain the default and keep the offline brain as fallback.
- If per-call cost with real prices is too high for outage status calls: answer those with option C style recorded notices and keep the agent for billing and booking.
