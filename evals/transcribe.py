"""Stage 1 of the audio evaluation: speak every line, damage it, and write down what Whisper heard.

  python -m evals.transcribe --voice a        about 8 minutes on an Apple M4
  python -m evals.transcribe --voice b
  python -m evals.transcribe --extra          silence, noise without speech, and cut-off lines

Writes results/audio/heard_*.jsonl. Stage 2 (evals/audio_eval.py) scores those files without any model,
so the scores can be checked on any machine.
"""
import argparse
import json
import os
import platform
import subprocess
import time
from datetime import datetime, timezone
from importlib.metadata import version

import numpy as np

from app.config import ROOT
from app.speech import VOICES, PiperTTS, WhisperSTT

from .degrade import add_noise, babble, phone_band, pink_noise
from .spoken import spoken

OUT = ROOT / "results" / "audio"
CONDITIONS = {  # name -> (phone band, noise kind, signal-to-noise ratio in dB)
    "studio": (False, None, None), "phone": (True, None, None),
    "babble_10db": (True, "babble", 10), "babble_5db": (True, "babble", 5), "babble_0db": (True, "babble", 0),
    "pink_10db": (True, "pink", 10), "pink_0db": (True, "pink", 0),
}


def load_lines() -> list[dict]:
    with open(ROOT / "evals" / "utterances.jsonl", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def damage(clean, condition: str, seed: int, others: list) -> np.ndarray:
    phone, kind, snr = CONDITIONS[condition]
    rng, sound = np.random.default_rng(seed), clean
    if kind:
        noise = pink_noise(len(clean), rng) if kind == "pink" else babble(len(clean), rng, others)
        sound = add_noise(clean, noise, snr)
    return phone_band(sound) if phone else sound


def listen(stt: WhisperSTT, samples) -> dict:
    speech = stt.has_speech(samples)
    start = time.perf_counter()
    heard = stt.recognize(samples)  # also when the check says "no speech", so the check can be scored
    return {"heard": heard.text, "confidence": round(heard.confidence, 4), "speech": speech, "lang": heard.lang,
            "seconds": round(heard.seconds, 2), "stt_ms": round((time.perf_counter() - start) * 1000)}


def setup() -> dict:
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": commit,
            "machine": platform.platform(), "cpu": "Apple M4" if platform.machine() == "arm64" else platform.processor(),
            "python": platform.python_version(), "load_average_start": [round(x, 1) for x in os.getloadavg()],
            "packages": {p: version(p) for p in ("faster-whisper", "ctranslate2", "piper-tts", "onnxruntime", "numpy")}}


def write(name: str, info: dict, rows: list[dict]) -> None:
    info["load_average_end"] = [round(x, 1) for x in os.getloadavg()]
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / name, "w", encoding="utf-8") as fh:
        for row in [{"setup": info}, *rows]:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"wrote {OUT / name}: {len(rows)} clips")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--voice", choices=("a", "b"), default="a")
    ap.add_argument("--extra", action="store_true")
    args = ap.parse_args()
    info, lines, stt, tts = setup(), load_lines(), WhisperSTT(), PiperTTS(args.voice)
    info["voices"] = {lang: v[args.voice] for lang, v in VOICES.items()}
    clean = [tts.speak(spoken(line["text"], line["lang"]), line["lang"]) for line in lines]
    rows = []
    if args.extra:
        for i, (line, sound) in enumerate(zip(lines, clean, strict=True)):
            half = phone_band(sound[: len(sound) // 2])
            rows.append({"id": line["id"], "condition": "cut_off", **listen(stt, half)})
        for i in range(30):
            rng, n = np.random.default_rng(5000 + i), 16_000 * (2 + i % 4)
            quiet = {"digital_silence": np.zeros(n, np.float32),
                     "pink_noise_only": phone_band(pink_noise(n, rng) * 1.5),
                     "babble_only": phone_band(babble(n, rng, clean) * 0.03)}
            for name, sound in quiet.items():
                rows.append({"id": f"n{i:02d}", "condition": name, **listen(stt, sound)})
        write("heard_extra.jsonl", info, rows)
        return
    for c, condition in enumerate(CONDITIONS):
        for i, (line, sound) in enumerate(zip(lines, clean, strict=True)):
            others = clean[:i] + clean[i + 1:]
            result = listen(stt, damage(sound, condition, 1000 * c + i, others))
            rows.append({"id": line["id"], "voice": args.voice, "condition": condition, **result})
        print(condition, flush=True)
    write(f"heard_voice_{args.voice}.jsonl", info, rows)


if __name__ == "__main__":
    main()
