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

1. Control matters most here. A wrong bill disclosure or an unwanted booking costs more than a slow turn. Text between stages makes the rules testable. All 41 tests in this repo run on text.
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
