"""CLI. Text stands in for audio.

  python -m app.cli play evals/calls.jsonl --id es_bill_01    play one scripted call
  python -m app.cli bench --repeat 3 --out results/transcript_latency.json    time every scripted call in-process
"""
import argparse
import asyncio
import json
import os
import platform
import tempfile

from . import metrics
from .db import init_db
from .pipeline import CallSession, make_brain
from .speech import make_stt, make_tts


def load_calls(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


async def run_script(script: dict, db_path: str, stt=None, tts=None, brain=None, verbose=False) -> CallSession:
    call = CallSession(script["id"], stt or make_stt(), tts or make_tts(), brain or make_brain(), db_path)
    for text in script["turns"]:
        if call.state.ended:
            break
        rec = await call.turn(text.encode("utf-8"))
        if verbose:
            print(f"CALLER: {text}\nAGENT [{rec['lang']}] ({rec['timings']['total_ms']:.0f} ms, "
                  f"tools={rec['tools']}): {rec['reply_text']}\n")
    return call


def fresh_db() -> str:
    path = os.path.join(tempfile.mkdtemp(prefix="vsa_"), "support.db")
    init_db(path)
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    play = sub.add_parser("play")
    play.add_argument("path")
    play.add_argument("--id")
    bench = sub.add_parser("bench")
    bench.add_argument("--path", default="evals/calls.jsonl")
    bench.add_argument("--repeat", type=int, default=3)
    bench.add_argument("--out", default="results/transcript_latency.json")
    args = ap.parse_args()
    if args.cmd == "play":
        scripts = load_calls(args.path)
        script = next((s for s in scripts if s["id"] == args.id), scripts[0])
        call = asyncio.run(run_script(script, fresh_db(), verbose=True))
        print("OUTCOME:", call.outcome())
        print("SUMMARY:", json.dumps(call.summary(), ensure_ascii=False, indent=2))
        print("COST (placeholder prices):", json.dumps(call.cost(), indent=2))
    else:
        stt, tts, brain, timings = make_stt(), make_tts(), make_brain(), []
        for _ in range(args.repeat):
            for script in load_calls(args.path):
                call = asyncio.run(run_script(script, fresh_db(), stt, tts, brain))
                timings += [t["timings"] for t in call.turns]
        report = metrics.summarize(timings)
        report["setup"] = {"mode": "in-process, one call at a time, no HTTP", "repeat": args.repeat,
                           "stt": type(stt).__name__, "tts": type(tts).__name__, "brain": type(brain).__name__,
                           "python": platform.python_version(), "cpu_count": os.cpu_count()}
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
