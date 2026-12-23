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
<!-- end -->

## The confidence gate

For each clip the agent is *right*, asks again or hands off (a *safe miss*), or takes a *wrong action*. A detail it did not catch is a safe miss, because it will ask. A detail it got wrong is a wrong action.

The limit of 0.65 is the cheapest on the `dev` lines if one wrong action costs as much as five safe misses. With a price of 2 the rule picks 0.35, with 10 it picks 0.80. These are the `test` lines, all phone conditions together:

<!-- table:gate -->
<!-- end -->

The share of wrong actions falls from 13% (95% interval 5% to 23%) to 4% (0% to 10%). There are only 28 different lines behind these clips, so the intervals are wide. Eight of the 13 wrong actions that remain are one line, "the wifi stopped working since this morning in Riverside". Its words are understood, and then the rules also take "morning" as a wish for a morning visit. That happens with typed text too.

<!-- table:gate_detail -->
<!-- end -->

The full trade-off on the test lines, for reading only. It was not used to choose the limit:

<!-- table:curve -->
<!-- end -->

## Silence, noise without a caller, and cut-off lines

<!-- table:extra -->
<!-- end -->

Whisper was called here without its own optional silence filter. The two checks cover different cases: the speech check cannot tell a caller from people in the background, and the gate can.

<!-- table:cut -->
<!-- end -->

## Whole calls

The 17 scripts of `evals/calls.jsonl`, spoken by voice "b". If the agent asks again, the caller repeats the line with new noise. The caller always gives the scripted answer, even to a wrong read-back, which is the worst case for bookings. Gate on and gate off hear the same sounds.

<!-- table:calls -->
<!-- end -->

"Ended as scripted" includes the five scripts that are meant to reach a person. The gate prevented nothing here, because nothing went wrong without it, and 68 calls are too few to say it never would. After the first run (`calls_first_run.json`) the preference for the call's current language was raised, because a Spanish "sí" had been heard as "See you". It made no real difference: 24 became 23 with the gate off, and 19 became 18 with it on.

## Time

17 calls on a clear phone line, one at a time. Other builds were running on the same Mac: the load average was 9.2 at the start and 7.2 at the end, so a quiet machine should be somewhat faster. The caller's sentence must end before any of this starts, and network time is not included.

<!-- table:latency -->
<!-- end -->

No turn of 42 passed the budget of 1,500 ms. The last row is an estimate: it adds the measured time to the first sentence of Piper speech to the time before it. The app itself waits for the whole reply.

<!-- table:latency_detail -->
<!-- end -->

The library's usual call runs the encoder twice when the language is unknown, each time on a 30 second window. This repository runs it once on 15 seconds, which was about four times faster at p50. The very slow calls in the last two rows are the library decoding again and again at higher temperatures when it dislikes its own answer. This repository never does that: a poor answer goes to the gate instead. On an 8 second window Whisper fell into a loop with a confidence of 0.93, so shorter was rejected, and looping text is never trusted. faster-whisper also reports that an Apple GPU backend exists. It was not tried.

## Typed text

`python evals/run_eval.py` gives the same result as the first version of the project: 84 of 85 languages, 82 of 85 intents, 82 of 85 details, 17 of 17 calls. The run before any tuning is in `results/eval_baseline.json`.

## Old numbers that were withdrawn

The first version reported a p50 of 568 ms per turn and load tests with up to 600 callers. The speech time in those runs was an **invented delay**, so they said nothing about speech. The files are kept in `results/simulated/`. They only show that the code around the models is fast.
