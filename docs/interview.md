# Interview notes

## The idea in one minute

A recognizer never says "I do not know". So the agent needs its own way to doubt what it heard. Every turn passes two checks: is anyone speaking, and was the recognizer sure enough? If not, the words are dropped. The agent asks again once, then calls a person. Measuring it showed something the typed tests had hidden: speech, not the agent, is where most calls fail.

## Code to know by heart

1. `app/gate.py`: the whole rule in two short functions.
2. `CallSession.turn` and `_answer` in `app/pipeline.py`: where unclear words are stopped before they reach the agent.
3. `OfflineBrain.respond` and `ask_again` in `app/brain.py`: one counter for every kind of failed turn.
4. `WhisperSTT.recognize` in `app/speech.py`: one encoder pass, language choice, confidence.
5. `ToolBox._verify_account` in `app/tools.py`: takes an attempt before it checks the PIN, in one statement.
6. `judge` and `choose_threshold` in `evals/audio_eval.py`: what counts as wrong, and how 0.65 was chosen.

## Likely questions

**Why a gate, if your own call test shows no benefit?** For single requests it cut wrong actions from 42 to 13 of 336. In whole calls the later checks caught those errors anyway. I would keep it where an action has no second check, and lower the limit where a yes is required. That is the next experiment.

**Is confidence a probability of being right?** No. It is the average token probability of the text Whisper chose. "No, gracias" became "Well, yes, yes" at 0.70. It ranks clips usefully, but it is not calibrated.

**Why was the first version of this slow?** The library runs the encoder twice when the language is unknown, on a padded 30 second window. I run it once on 15 seconds.

**Why not a bigger model for Hindi?** It is the obvious next step, and I have not measured it. The brief was a small model on a laptop CPU. The numbers show it is not good enough for Hindi callers.

**Why hash a four digit PIN if 10,000 guesses break it?** The salt and scrypt only slow that down. The key kept outside the database is what stops someone who has only the database. The lock after five wrong PINs stops guessing through the front door.

**How would you know it works for real people?** Consented recordings from real callers in each language, transcribed by people, with lines nobody used to write the rules.

## Three questions to answer without help

1. Walk through what happens, function by function, when a caller says "yes" to a booking on a bad line.
2. The word error rate is above 100% in one row. How is that possible, and why is character error rate shown next to it?
3. The threshold was chosen on `dev`. What would be wrong with choosing it on `test`, and why are the intervals built from lines and not from clips?

## Resume bullets

- Built a voice support agent for English, Spanish and Hindi (Whisper, Piper, FastAPI) whose confidence gate cut wrong actions from 42 to 13 of 336 held-out synthetic phone clips, at a cost of 25 correct ones.
- Replaced simulated audio with a measured speech path over 1,190 noise-tested clips, a 447 ms median turn on a laptop CPU, and reported where it fails: 5 of 17 spoken calls finish as scripted against 17 of 17 typed.
