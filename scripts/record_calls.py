"""Record the example calls shown in the console, from the real models.

  python -m scripts.record_calls
  python -m scripts.record_calls --text-only     only refresh titles, guide and translations

Writes console/calls.json and short WAV clips in console/clips/. The calls were picked to show different
endings, including a mistake. They illustrate; the measured rates are in results/audio/.
Calls that need several takes say so on the page.
"""
import asyncio
import json
import shutil
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime

import numpy as np

from app.audio import read_wav, resample, write_wav
from app.brain import OfflineBrain
from app.cli import fresh_db
from app.config import ROOT
from app.gate import MIN_CONFIDENCE
from app.pipeline import CallSession
from app.speech import VOICES, PiperTTS, WhisperSTT
from evals.spoken import spoken
from evals.transcribe import damage
from evals.wer import align, words

CONSOLE = ROOT / "console"
LINES = {"phone": "Clear phone line", "babble_10db": "People talking nearby (10 dB)", "babble_5db": "Busy room (5 dB)",
         "babble_0db": "Crowd as loud as the caller (0 dB)", "pink_0db": "Wind as loud as the caller (0 dB)",
         "silence": "Open line, nobody speaks"}


def peaks(samples: np.ndarray, bars: int = 56) -> list[float]:
    tallest = max(float(np.abs(samples).max()), 0.05)
    return [round(float(np.abs(part).max()) / tallest, 2) for part in np.array_split(samples, bars)]


def save(name: str, samples: np.ndarray) -> tuple[str, bytes]:
    """Phone-rate WAV: small, plays everywhere, and is the exact file Whisper hears."""
    data = write_wav(resample(samples, 16_000, 8_000), 8_000)
    (CONSOLE / "clips" / name).write_bytes(data)
    return f"clips/{name}", data


class Listener:
    """Keeps the recognizer's raw answer next to the call, so transcript mode can use it later."""

    def __init__(self, stt):
        self.stt, self.last = stt, None

    async def transcribe(self, audio, call_lang=None):
        self.last = await self.stt.transcribe(audio, call_lang)
        return self.last


def record(script: dict, stt: Listener, voices: dict, others: list, seed: int) -> dict:
    caller, agent = (voices["a"], voices["b"]) if script.get("caller") == "a" else (voices["b"], voices["a"])
    call, turns = CallSession(script["id"], stt, agent, OfflineBrain(), fresh_db()), []
    for n, (say, line) in enumerate(script["turns"], start=1):
        if call.state.ended:
            break
        if line == "silence":
            sound = np.random.default_rng(seed + n).normal(0, 0.0005, 32_000).astype(np.float32)
        else:
            sound = damage(caller.speak(spoken(say, script["lang"]), script["lang"]), line, seed + n, others)
        clip, wav = save(f"{script['id']}-{n}-caller.wav", sound)
        turn = asyncio.run(call.turn(wav))
        reply = read_wav(call.last_audio)
        reply_clip, _ = save(f"{script['id']}-{n}-agent.wav", reply)
        turns.append(turn | {"said": spoken(say, script["lang"]) if say else "", "line": LINES[line], "clip": clip,
                             "peaks": peaks(sound), "reply_clip": reply_clip, "reply_peaks": peaks(reply),
                             "heard_raw": asdict(stt.last)})
    return {k: script[k] for k in ("id", "tab", "title", "about", "ending", "lang")} | {"outcome": call.outcome(), "turns": turns}


def first_good_take(script: dict, stt: Listener, voices: dict, others: list, seed: int) -> dict:
    """Piper varies its speech a little each time, so a call can end differently. Repeat until it ends the
    way the guide describes, and keep the number of takes so the page can say how many it needed."""
    for take in range(1, 16):
        call = record(script, stt, voices, others, seed + 50 * take)
        went = [t["heard"]["problem"] for t in call["turns"]] + [call["outcome"]]
        needs = script.get("needs")
        good = went == script["expect"] and (not needs or needs["tool"] in call["turns"][needs["turn"] - 1]["tools"])
        print(f"\n{call['id']}, take {take}: {call['outcome']}{'' if good else ' (not used)'}")
        for t in call["turns"]:
            print(f"  {t['heard']['confidence']:.2f} {t['said']!r} -> {t['user_text']!r} | {t['heard']['problem']} {t['tools']}")
        if good:
            return call | {"take": take}
    raise SystemExit(f"No take of {script['id']} went as described in 15 tries.")


def marked(said: str, heard: str) -> list[tuple]:
    """The alignment, showing the words as they were written instead of the simplified form used to compare."""
    path, written = align(words(said), words(heard)), heard.split()
    if len(written) != len(words(heard)):
        return path
    left = iter(written)
    return [(op, a, next(left) if b is not None else None) for op, a, b in path]


def add_text(data: dict, plan: dict) -> dict:
    """Titles, explanations, guide, English meanings and word marks. They describe a recording and can change without a new one."""
    meanings = {spoken(k, lang): v for k, v in plan["meanings"].items() for lang in VOICES}
    for call, script in zip(data["calls"], plan["calls"], strict=True):
        call |= {k: script[k] for k in ("tab", "title", "about", "ending")}
        for turn in call["turns"]:
            turn["meaning"] = meanings.get(turn["said"])
            turn["words"] = marked(turn["said"], turn["user_text"])
    return data | {"guide": plan["guide"]}


def main() -> None:
    plan = json.loads((ROOT / "scripts" / "example_calls.json").read_text(encoding="utf-8"))
    target = CONSOLE / "calls.json"
    if "--text-only" in sys.argv:
        data = add_text(json.loads(target.read_text(encoding="utf-8")), plan)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return
    shutil.rmtree(CONSOLE / "clips", ignore_errors=True)
    (CONSOLE / "clips").mkdir(parents=True)
    stt, voices = Listener(WhisperSTT()), {v: PiperTTS(v) for v in ("a", "b")}
    crowd = [("en", "I told them the parcel would arrive before the weekend"), ("es", "Mañana vamos al mercado con mis primos"),
             ("en", "The bus was late again so we walked to the station"), ("hi", "आज मौसम बहुत अच्छा है और हम बाहर जा रहे हैं"),
             ("es", "No sé dónde dejé las llaves del coche"), ("en", "She said the meeting moved to the second floor")]
    others = [voices["b"].speak(text, lang) for lang, text in crowd]
    calls = [first_good_take(script, stt, voices, others, 1000 * (i + 1)) for i, script in enumerate(plan["calls"])]
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    data = {"recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"), "commit": commit, "threshold": MIN_CONFIDENCE,
            "voices": VOICES, "calls": calls}
    target.write_text(json.dumps(add_text(data, plan), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
