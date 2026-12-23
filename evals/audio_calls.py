"""Whole calls over audio: does a scripted call still end well when the agent has to listen?

  python -m evals.audio_calls        about 6 minutes on an Apple M4

The caller is Piper voice "b" and reads evals/calls.jsonl. When the agent asks again, the caller
repeats the same line once more with new noise. The caller never notices a wrong read-back and always
gives the scripted answer, which is the worst case for a misheard booking.
"""
import asyncio
import json
from collections import Counter

from app import gate
from app.audio import write_wav
from app.brain import OfflineBrain
from app.cli import fresh_db, load_calls, run_script
from app.config import ROOT
from app.pipeline import CallSession
from app.speech import Heard, PiperTTS, SimulatedSTT, SimulatedTTS, WhisperSTT

from .spoken import spoken
from .transcribe import OUT, damage, setup

CONDITIONS = ("phone", "babble_10db", "babble_5db", "babble_0db")


def acts(call: CallSession) -> set[tuple]:
    """What really happened in the systems behind the call."""
    done = set()
    for c in call.tools.log:
        r = c["result"]
        if not r["ok"]:
            continue
        if c["name"] == "check_outage":
            done.add(("outage", r["area"]))
        elif c["name"] == "explain_bill":
            done.add(("bill", c["args"]["account_id"]))
        elif r.get("status") == "booked":
            done.add(("booked", c["args"]["account_id"], r["slot"]))
    return done


def verdict(call: CallSession, wanted: CallSession) -> str:
    if acts(call) - acts(wanted):
        return "wrong_action"
    if call.outcome() == wanted.outcome() and acts(call) == acts(wanted):
        return "as_scripted"
    return "person" if call.outcome() == "handed_off" else "unfinished"


class Replayed:
    """The recognizer's answers for one call, so gate on and gate off judge the same sounds."""

    def __init__(self, stt: WhisperSTT):
        self.stt, self.cache = stt, {}

    async def transcribe(self, audio: bytes, call_lang: str | None = None) -> Heard:
        key = (audio, call_lang)
        if key not in self.cache:
            self.cache[key] = await self.stt.transcribe(audio, call_lang)
        return self.cache[key]


async def ring(script: dict, sounds: dict, condition: str, stt, seed: int, others: list) -> CallSession:
    call = CallSession(script["id"], stt, SimulatedTTS(), OfflineBrain(), fresh_db())
    attempt, lines = 0, list(script["turns"])
    while lines and not call.state.ended:
        clean = sounds[lines[0]]
        fails = call.state.fails
        await call.turn(write_wav(damage(clean, condition, seed + attempt, others)))
        attempt += 1
        if call.state.fails <= fails:  # understood, or at least not asked to repeat
            lines.pop(0)
    return call


def main() -> None:
    info, stt, voice = setup(), Replayed(WhisperSTT()), PiperTTS("b")
    scripts, rows, normal = load_calls(str(ROOT / "evals" / "calls.jsonl")), [], gate.MIN_CONFIDENCE
    sounds = {t: voice.speak(spoken(t, s["lang"]), s["lang"]) for s in scripts for t in s["turns"]}
    others = list(sounds.values())
    for c, condition in enumerate(CONDITIONS):
        for i, script in enumerate(scripts):
            wanted = asyncio.run(run_script(script, fresh_db(), SimulatedSTT(), SimulatedTTS(), OfflineBrain()))
            for name, threshold in (("on", normal), ("off", 0.0)):
                gate.MIN_CONFIDENCE = threshold
                call = asyncio.run(ring(script, sounds, condition, stt, 100_000 * (c + 1) + 100 * i, others))
                rows.append({"id": script["id"], "lang": script["lang"], "condition": condition, "gate": name,
                             "verdict": verdict(call, wanted), "outcome": call.outcome(),
                             "handoff_reason": call.state.handoff_reason, "turns": len(call.turns),
                             "extra_acts": sorted(map(list, acts(call) - acts(wanted))),
                             "heard": [t["user_text"] for t in call.turns]})
            gate.MIN_CONFIDENCE = normal
        print(condition, flush=True)
    pick = lambda **kw: dict(Counter(r["verdict"] for r in rows if all(r[k] == v for k, v in kw.items())))
    report = {"note": "17 scripted calls per condition, synthetic speech, caller repeats when asked.",
              "threshold": normal, "setup": info,
              "summary": {c: {g: pick(condition=c, gate=g) for g in ("off", "on")} for c in CONDITIONS},
              "by_language": {lang: {g: pick(lang=lang, gate=g) for g in ("off", "on")} for lang in ("en", "es", "hi")},
              "calls": rows}
    (OUT / "calls.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("summary", "by_language")}, indent=1))


if __name__ == "__main__":
    main()
