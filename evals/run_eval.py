"""Offline eval. Run: python evals/run_eval.py   (writes results/eval.json)

Part 1: single utterances -> language detection, intent and slot accuracy.
Part 2: scripted multi-turn calls -> task completion rate.
Speech is simulated with zero delay here, so there are no speech recognition errors in these numbers.
"""
import asyncio
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["SIM_DELAY_SCALE"] = "0"

from app.cli import fresh_db, load_calls, run_script  # noqa: E402
from app.langdetect import detect  # noqa: E402
from app.nlu import parse  # noqa: E402


def acc(pairs) -> dict:
    pairs = list(pairs)
    return {"correct": sum(pairs), "n": len(pairs), "accuracy": round(sum(pairs) / len(pairs), 3) if pairs else None}


def eval_utterances(rows: list[dict]) -> dict:
    by = defaultdict(list)
    failures = []
    for r in rows:
        lang = detect(r["text"])["lang"]
        nlu = parse(r["text"])
        group = "hi_romanized" if "romanized" in r["tags"] else "hi_devanagari" if r["lang"] == "hi" else r["lang"]
        ok = {"lang": lang == r["lang"], "intent": nlu.intent == r["intent"], "slots": nlu.slots == r["slots"],
              "angry": nlu.angry == r["angry"]}
        for key, groups in (("lang", ("all", group, r["split"])), ("intent", ("all", group, r["split"])),
                            ("slots", ("all", r["split"], "has_gold_slots" if r["slots"] else "no_gold_slots")),
                            ("angry", ("all",))):
            for g in groups:
                by[(key, g)].append(ok[key])
        for tag in r["tags"]:
            if tag in ("mixed", "typo", "oos"):
                by[("lang", "tag_" + tag)].append(ok["lang"])
                by[("intent", "tag_" + tag)].append(ok["intent"])
        if not all(ok.values()):
            failures.append({"id": r["id"], "split": r["split"], "text": r["text"],
                             "wrong": [k for k, v in ok.items() if not v],
                             "gold": {"lang": r["lang"], "intent": r["intent"], "slots": r["slots"]},
                             "pred": {"lang": lang, "intent": nlu.intent, "slots": nlu.slots, "angry": nlu.angry}})
    report = {"n": len(rows)}
    for key, name in (("lang", "language_detection"), ("intent", "intent"), ("slots", "slots_exact_match"),
                      ("angry", "anger_flag")):
        report[name] = {g: acc(v) for (k, g), v in sorted(by.items()) if k == key}
    report["failures"] = failures
    return report


def eval_calls(scripts: list[dict]) -> dict:
    results = []
    for s in scripts:
        call = asyncio.run(run_script(s, fresh_db()))
        exp, used = s["expected"], [c["name"] for c in call.tools.log]
        checks = {"outcome": call.outcome() == exp["outcome"],
                  "tools": all(t in used for t in exp["tools"]),
                  "handoff_reason": call.state.handoff_reason == exp["handoff_reason"],
                  "reply_language": all(t["lang"] == s["lang"] for t in call.turns)}
        results.append({"id": s["id"], "passed": all(checks.values()), "checks": checks, "outcome": call.outcome(),
                        "expected_outcome": exp["outcome"], "tools_called": used, "turns": len(call.turns)})
    by_outcome = defaultdict(list)
    for r in results:
        by_outcome[r["expected_outcome"]].append(r["passed"])
    return {"task_completion": acc(r["passed"] for r in results),
            "by_expected_outcome": {k: acc(v) for k, v in sorted(by_outcome.items())}, "calls": results}


def main() -> None:
    with open(ROOT / "evals" / "utterances.jsonl", encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    report = {"note": "Offline brain, simulated speech (text pass-through, zero delay). The first run is kept in "
                      "results/eval_baseline.json. After it, four keywords were added to fix four 'dev' misses. No "
                      "'test' row was used for tuning, but one author wrote all rows, so 'test' is not independent.",
              "utterances": eval_utterances(rows), "calls": eval_calls(load_calls(str(ROOT / "evals" / "calls.jsonl")))}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "eval.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    u, c = report["utterances"], report["calls"]
    for name in ("language_detection", "intent", "slots_exact_match", "anger_flag"):
        print(name, {g: f"{v['correct']}/{v['n']}" for g, v in u[name].items()})
    print("task_completion", c["task_completion"], {k: f"{v['correct']}/{v['n']}" for k, v in c["by_expected_outcome"].items()})
    for f in u["failures"]:
        print("  MISS", f["id"], f["split"], f["wrong"], "|", f["text"], "->", f["pred"])
    for r in c["calls"]:
        if not r["passed"]:
            print("  CALL FAIL", r)


if __name__ == "__main__":
    main()
