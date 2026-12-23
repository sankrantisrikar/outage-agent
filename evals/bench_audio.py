"""Measured time per stage with the real speech models. Run it on a quiet machine.

  python -m evals.bench_audio        about 5 minutes, writes results/audio/latency.json
"""
import asyncio
import json
import os
import time

from app import metrics
from app.audio import read_wav, write_wav
from app.brain import OfflineBrain
from app.cli import fresh_db, load_calls
from app.config import BUDGET_MS, ROOT
from app.pipeline import CallSession
from app.speech import MODELS_DIR, PiperTTS, WhisperSTT

from .degrade import phone_band
from .spoken import spoken
from .transcribe import OUT, setup


def spread(values: list[float]) -> dict:
    return {"n": len(values), "p50": round(metrics.percentile(values, 50)), "p95": round(metrics.percentile(values, 95)),
            "min": round(min(values)), "max": round(max(values))}


async def one_call(script: dict, clips: dict, stt, tts) -> CallSession:
    call = CallSession(script["id"], stt, tts, OfflineBrain(), fresh_db())
    for text in script["turns"]:
        if call.state.ended:
            break
        await call.turn(clips[text])
    return call


async def together(n: int, clip: bytes, stt: WhisperSTT, rounds: int = 6) -> dict:
    """n callers finish speaking at the same moment. One model serves them all."""
    async def timed():
        start = time.perf_counter()
        await stt.transcribe(clip)
        return (time.perf_counter() - start) * 1000
    waits = [ms for _ in range(rounds) for ms in await asyncio.gather(*(timed() for _ in range(n)))]
    return spread(waits)


def library_default(clips: list[bytes], compute_type: str) -> dict:
    """The usual way to call faster-whisper: language unknown, 30 second window."""
    from faster_whisper import WhisperModel
    model = WhisperModel(str(MODELS_DIR / "whisper-small"), device="cpu", compute_type=compute_type, cpu_threads=4)
    times = []
    for clip in clips:
        start = time.perf_counter()
        segments, _ = model.transcribe(read_wav(clip), beam_size=1)
        list(segments)
        times.append((time.perf_counter() - start) * 1000)
    return spread(times)


def main() -> None:
    info, caller, stt, tts = setup(), PiperTTS("b"), WhisperSTT(), PiperTTS("a")
    scripts = load_calls(str(ROOT / "evals" / "calls.jsonl"))
    clips = {t: write_wav(phone_band(caller.speak(spoken(t, s["lang"]), s["lang"]))) for s in scripts for t in s["turns"]}
    for lang in ("en", "es", "hi"):  # load voices and warm the model outside the timing
        tts.speak("1", lang)
    asyncio.run(stt.transcribe(next(iter(clips.values()))))
    turns = [t for s in scripts for t in asyncio.run(one_call(s, clips, stt, tts)).turns]
    first = []
    for t in turns:
        start = time.perf_counter()
        next(iter(tts._voice(t["lang"]).synthesize(t["reply_text"])))
        first.append((time.perf_counter() - start) * 1000)
    stage = lambda key: spread([t["timings"][key] for t in turns])
    sample = list(clips.values())[::4][:12]
    ours = []
    for clip in sample:
        start = time.perf_counter()
        stt.recognize(read_wav(clip))
        ours.append((time.perf_counter() - start) * 1000)
    report = {
        "note": "Measured on real speech models and synthetic voices. One call at a time unless stated.",
        "budget_ms": BUDGET_MS["total"], "turns": len(turns),
        "stages_ms": {"speech_check_and_whisper": stage("stt_ms"), "language": stage("lang_detect_ms"),
                      "agent_and_tools": stage("agent_ms"), "piper_whole_reply": stage("tts_ms"),
                      "whole_turn": stage("total_ms")},
        "piper_first_sentence_ms": spread(first),
        "whisper_and_first_sentence_ms": spread([t["timings"]["stt_ms"] + t["timings"]["agent_ms"] + f
                                                 for t, f in zip(turns, first, strict=True)]),
        "turns_over_budget": sum(t["timings"]["total_ms"] > BUDGET_MS["total"] for t in turns),
        "caller_audio_seconds": round(sum(t["heard"]["seconds"] for t in turns), 1),
        "same_moment_callers_ms": {str(n): asyncio.run(together(n, sample[0], stt)) for n in (1, 2, 4, 8)},
        "recognizer_setups_ms": {"this repo: float32, one pass, 15 s window": spread(ours),
                                 "library default call, float32": library_default(sample, "float32"),
                                 "library default call, int8": library_default(sample, "int8")},
        "setup": info | {"load_average_end": [round(x, 1) for x in os.getloadavg()]}}
    (OUT / "latency.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
