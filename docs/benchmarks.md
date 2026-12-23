# Benchmarks

Everything here ran on one Mac (Apple M4, 10 cores, 16 GB, macOS 27) on 24 December 2026. **All voices are synthetic.** The tables are generated from the files in `results/audio/` by `python -m scripts.report`, and CI fails if they drift apart.

## Method

1. **Lines.** The 85 lines of `evals/utterances.jsonl` (27 English, 25 Spanish, 33 Hindi). 57 are `dev`, 28 are `test`. One person wrote the lines and the keyword rules, so the test lines are not independent of the rules.
2. **Speech.** Piper reads each line with two voices per language. Typing errors are removed, romanized Hindi is written in Devanagari, and numbers are read digit by digit (`evals/spoken.json`).
3. **Damage** (`evals/degrade.py`). *Studio* is the untouched voice. Every other condition goes through a phone band: 8 kHz and 8-bit mu-law. Noise is added first, either four other synthetic voices or pink noise, at a stated ratio of speech to noise power. 0 dB means equally loud.
4. **Listening.** Whisper `small`, float32, 4 threads, greedy decoding. 7 conditions, 2 voices, 85 lines: 1,190 clips. What it wrote is saved in `heard_voice_a.jsonl` and `heard_voice_b.jsonl`.
5. **Scoring** (`evals/audio_eval.py`) needs no model, so anyone can repeat it from the saved words. Intervals are 95% bootstrap intervals that resample whole lines, because clips of the same line are not independent.

**Repeatability.** The scores repeat exactly from the saved transcripts. A new `make bench` will not give the same transcripts, because Piper varies its speech a little each time.

**Order of events.** The plan and the threshold rule were written before any result (`docs/decisions.md`). A few lines were used to check that the models worked. After the first full scoring (`first_run.json`), two language rules were added: numbers spoken as words, and one spelling for Hindi letters that sound alike. They fixed Spanish account numbers and changed little else, as the "first run" column shows. No threshold or rule was chosen by looking at a test line.

## Recognition, and its effect on understanding

A character error rate is shown because Whisper often spells Hindi by sound, which counts as a full word error. "Account numbers" counts the clips that contain one.

<!-- table:recognition -->
| Condition | Language | Clips | Word error rate (95% interval) | Character error rate | Intent right (95% interval) | Intent on typed text | Intent, first run | Account numbers right |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Studio sound | English | 54 | 8% (4% to 13%) | 3% | 93% (83% to 100%) | 96% | 93% | 3/6 |
| Studio sound | Spanish | 50 | 19% (12% to 29%) | 9% | 78% (66% to 90%) | 96% | 78% | 4/4 |
| Studio sound | Hindi | 66 | 50% (40% to 64%) | 25% | 52% (38% to 65%) | 97% | 52% | 0/6 |
| Clear phone line | English | 54 | 8% (5% to 12%) | 4% | 93% (83% to 100%) | 96% | 91% | 3/6 |
| Clear phone line | Spanish | 50 | 20% (12% to 31%) | 10% | 80% (68% to 92%) | 96% | 80% | 4/4 |
| Clear phone line | Hindi | 66 | 59% (43% to 80%) | 32% | 50% (33% to 67%) | 97% | 50% | 0/6 |
| Phone, voices nearby, 10 dB | English | 54 | 13% (8% to 18%) | 6% | 87% (74% to 96%) | 96% | 87% | 2/6 |
| Phone, voices nearby, 10 dB | Spanish | 50 | 28% (20% to 37%) | 14% | 76% (62% to 90%) | 96% | 76% | 4/4 |
| Phone, voices nearby, 10 dB | Hindi | 66 | 83% (62% to 111%) | 48% | 47% (32% to 62%) | 97% | 47% | 0/6 |
| Phone, voices, 5 dB | English | 54 | 28% (20% to 36%) | 17% | 80% (67% to 91%) | 96% | 80% | 2/6 |
| Phone, voices, 5 dB | Spanish | 50 | 52% (36% to 73%) | 34% | 60% (44% to 76%) | 96% | 58% | 4/4 |
| Phone, voices, 5 dB | Hindi | 66 | 110% (88% to 143%) | 84% | 24% (12% to 38%) | 97% | 24% | 0/6 |
| Phone, voices, 0 dB | English | 54 | 119% (77% to 171%) | 99% | 46% (30% to 63%) | 96% | 46% | 1/6 |
| Phone, voices, 0 dB | Spanish | 50 | 94% (80% to 113%) | 67% | 32% (18% to 46%) | 96% | 30% | 0/4 |
| Phone, voices, 0 dB | Hindi | 66 | 152% (130% to 181%) | 139% | 20% (9% to 32%) | 97% | 20% | 0/6 |
| Phone, wind noise, 10 dB | English | 54 | 10% (6% to 14%) | 4% | 93% (83% to 100%) | 96% | 93% | 1/6 |
| Phone, wind noise, 10 dB | Spanish | 50 | 33% (18% to 62%) | 17% | 76% (62% to 88%) | 96% | 76% | 3/4 |
| Phone, wind noise, 10 dB | Hindi | 66 | 84% (63% to 112%) | 50% | 41% (26% to 58%) | 97% | 41% | 0/6 |
| Phone, wind noise, 0 dB | English | 54 | 34% (25% to 43%) | 25% | 63% (50% to 76%) | 96% | 63% | 2/6 |
| Phone, wind noise, 0 dB | Spanish | 50 | 50% (40% to 62%) | 26% | 56% (42% to 70%) | 96% | 56% | 1/4 |
| Phone, wind noise, 0 dB | Hindi | 66 | 107% (91% to 129%) | 86% | 32% (20% to 46%) | 97% | 32% | 0/6 |
<!-- end -->

The account number counts are small: three English, two Spanish and three Hindi lines. The Spanish 4 of 4 overstates it. While recording the console's booking example, a third Spanish sentence often lost a zero of the account number, even on a clear line. That is one reason the call needed several takes, and the page says how many.

## The confidence gate

For each clip the agent is *right*, asks again or hands off (a *safe miss*), or takes a *wrong action*. A detail it did not catch is a safe miss, because it will ask. A detail it got wrong is a wrong action.

The limit of 0.65 is the cheapest on the `dev` lines if one wrong action costs as much as five safe misses. With a price of 2 the rule picks 0.35, with 10 it picks 0.80. These are the `test` lines, all phone conditions together:

<!-- table:gate -->
| Test lines | Right | Asks again or hands off | Wrong action |
| --- | --- | --- | --- |
| Typed text, same lines | 288 (86%) | 24 (7%) | 24 (7%) |
| Audio, gate off | 132 (39%) | 162 (48%) | 42 (12%) |
| Audio, gate on | 107 (32%) | 216 (64%) | 13 (4%) |
<!-- end -->

The share of wrong actions falls from 12.5% (95% interval 5% to 23%) to 4% (0% to 10%). There are only 28 different lines behind these clips, so the intervals are wide. Eight of the 13 wrong actions that remain are one line, "the wifi stopped working since this morning in Riverside". Its words are understood, and then the rules also take "morning" as a wish for a morning visit. That happens with typed text too.

<!-- table:gate_detail -->
| Test clips, gate off → on | Clips | Right | Asks again or hands off | Wrong action |
| --- | --- | --- | --- | --- |
| English | 108 | 70 → 60 | 25 → 40 | 13 → 8 |
| Spanish | 96 | 43 → 34 | 45 → 61 | 8 → 1 |
| Hindi | 132 | 19 → 13 | 92 → 115 | 21 → 4 |
| Clear phone line | 56 | 27 → 23 | 21 → 26 | 8 → 7 |
| Phone, voices nearby, 10 dB | 56 | 25 → 22 | 23 → 32 | 8 → 2 |
| Phone, voices, 5 dB | 56 | 18 → 15 | 30 → 40 | 8 → 1 |
| Phone, voices, 0 dB | 56 | 16 → 10 | 33 → 46 | 7 → 0 |
| Phone, wind noise, 10 dB | 56 | 27 → 21 | 23 → 33 | 6 → 2 |
| Phone, wind noise, 0 dB | 56 | 19 → 16 | 32 → 39 | 5 → 1 |
<!-- end -->

The full trade-off on the test lines, for reading only. It was not used to choose the limit:

<!-- table:curve -->
| Threshold | Right | Asks again or hands off | Wrong action |
| --- | --- | --- | --- |
| 0.00 | 132 (39%) | 162 (48%) | 42 (12%) |
| 0.30 | 129 (38%) | 168 (50%) | 39 (12%) |
| 0.35 | 126 (38%) | 174 (52%) | 36 (11%) |
| 0.40 | 126 (38%) | 177 (53%) | 33 (10%) |
| 0.45 | 125 (37%) | 183 (54%) | 28 (8%) |
| 0.50 | 123 (37%) | 188 (56%) | 25 (7%) |
| 0.55 | 117 (35%) | 197 (59%) | 22 (7%) |
| 0.60 | 113 (34%) | 206 (61%) | 17 (5%) |
| 0.65 | 107 (32%) | 216 (64%) | 13 (4%) |
| 0.70 | 101 (30%) | 226 (67%) | 9 (3%) |
| 0.75 | 94 (28%) | 235 (70%) | 7 (2%) |
| 0.80 | 89 (26%) | 242 (72%) | 5 (1%) |
| 0.85 | 75 (22%) | 259 (77%) | 2 (1%) |
| 0.90 | 68 (20%) | 267 (79%) | 1 (0%) |
| 0.95 | 66 (20%) | 270 (80%) | 0 (0%) |
<!-- end -->

## Silence, noise without a caller, and cut-off lines

<!-- table:extra -->
| Clip | Clips | Whisper alone wrote words | Passed the speech check | Passed check and gate | Would act |
| --- | --- | --- | --- | --- | --- |
| Digital silence | 30 | 30 | 0 | 0 | 0 |
| Wind noise, no caller | 30 | 30 | 0 | 0 | 0 |
| Other people talking, no caller | 30 | 30 | 30 | 0 | 0 |
<!-- end -->

Whisper was called here without its own optional silence filter. The two checks cover different cases: the speech check cannot tell a caller from people in the background, and the gate can.

<!-- table:cut -->
| Lines cut off half way | Right | Asks again or hands off | Wrong action |
| --- | --- | --- | --- |
| Gate off | 27 (32%) | 55 (65%) | 3 (4%) |
| Gate on | 17 (20%) | 68 (80%) | 0 (0%) |
<!-- end -->

## Whole calls

The 17 scripts of `evals/calls.jsonl`, spoken by voice "b". If the agent asks again, the caller repeats the line with new noise. The caller always gives the scripted answer, even to a wrong read-back, which is the worst case for bookings. Gate on and gate off hear the same sounds.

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

"Ended as scripted" includes the five scripts that are meant to reach a person. The gate prevented nothing here, because nothing went wrong without it, and 68 calls are too few to say it never would. After the first run (`calls_first_run.json`) the preference for the call's current language was raised, because a Spanish "sí" had been heard as "See you". It made no real difference: 24 became 23 with the gate off, and 19 became 18 with it on.

## Time

17 calls on a clear phone line, one at a time. Other builds were running on the same Mac: the load average was 9.2 at the start and 7.2 at the end, so a quiet machine should be somewhat faster. The caller's sentence must end before any of this starts, and network time is not included.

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

No turn of 42 passed the budget of 1,500 ms. The last row is an estimate: it adds the measured time to the first sentence of Piper speech to the time before it. The app itself waits for the whole reply.

<!-- table:latency_detail -->
| Callers who stop talking at the same moment | Whisper p50 ms | p95 ms |
| --- | --- | --- |
| 1 | 327 | 331 |
| 2 | 528 | 657 |
| 4 | 1089 | 1337 |
| 8 | 2169 | 2636 |

| Way of running the same model, 12 clips | p50 ms | Slowest ms |
| --- | --- | --- |
| this repo: float32, one pass, 15 s window | 314 | 566 |
| library default call, float32 | 1295 | 36143 |
| library default call, int8 | 2605 | 18997 |
<!-- end -->

The library's usual call runs the encoder twice when the language is unknown, each time on a 30 second window. This repository runs it once on 15 seconds, which was about four times faster at p50. The very slow calls in the last two rows are the library decoding again and again at higher temperatures when it dislikes its own answer. This repository never does that: a poor answer goes to the gate instead. On an 8 second window Whisper fell into a loop with a confidence of 0.93, so shorter was rejected, and looping text is never trusted. faster-whisper also reports that an Apple GPU backend exists. It was not tried.

## Typed text

`python evals/run_eval.py` gives the same result as the first version of the project: 84 of 85 languages, 82 of 85 intents, 82 of 85 details, 17 of 17 calls. The run before any tuning is in `results/eval_baseline.json`.

## Old numbers that were withdrawn

The first version reported a p50 of 568 ms per turn and load tests with up to 600 callers. The speech time in those runs was an **invented delay**, so they said nothing about speech. The files are kept in `results/simulated/`. They only show that the code around the models is fast.
