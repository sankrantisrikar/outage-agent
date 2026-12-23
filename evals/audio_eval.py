"""Stage 2 of the audio evaluation: score what Whisper heard. Needs no speech model.

  python -m evals.audio_eval                    writes results/audio/scores.json
  python -m evals.audio_eval --out first_run.json

For every clip the agent does one of three things:
  right       intent and details match what the caller meant
  safe miss   it asks again, asks for a detail it did not catch, or passes the caller to a person
  wrong       it acts on something the caller did not say
"""
import argparse
import json
import random
from collections import defaultdict
from functools import cache

from app import gate
from app.config import ROOT
from app.langdetect import detect
from app.nlu import parse

from .spoken import spoken
from .wer import errors, words

AUDIO = ROOT / "results" / "audio"
WRONG_COSTS = 5  # one wrong action is taken to be as bad as five repeated questions (an assumption)
GRID = [round(0.30 + 0.05 * i, 2) for i in range(14)]


def read(name: str) -> tuple[dict, list[dict]]:
    with open(AUDIO / name, encoding="utf-8") as fh:
        first, *rows = [json.loads(line) for line in fh]
    return first["setup"], rows


def load_lines() -> dict:
    with open(ROOT / "evals" / "utterances.jsonl", encoding="utf-8") as fh:
        return {r["id"]: r for r in map(json.loads, filter(str.strip, fh))}


@cache
def action(text: str) -> tuple:
    """What the agent would do with these words: ("person",), ("ask",) or an intent with its details."""
    nlu = parse(text)
    if nlu.angry or nlu.oos_topic or nlu.intent == "human_handoff":
        return ("person",)
    if nlu.intent == "out_of_scope":
        return ("ask",)
    return (nlu.intent, tuple(sorted(nlu.slots.items())))


def intended(line: dict) -> tuple:
    if line["angry"] or line["intent"] == "human_handoff":
        return ("person",)
    if line["intent"] == "out_of_scope":
        return ("ask",)
    return (line["intent"], tuple(sorted(line["slots"].items())))


def judge(row: dict, line: dict, threshold: float) -> str:
    did, meant = action(row["heard"]), intended(line)
    if not row["speech"] or not row["heard"] or row["confidence"] < threshold:
        did = ("person",) if did == ("person",) else ("ask",)
    if did == meant or (did[0] in ("ask", "person") and meant == ("ask",)):
        return "right"
    if did[0] in ("ask", "person", "greeting"):
        return "safe_miss"
    # Fewer details than the caller gave, but none invented: the agent asks for the rest.
    nothing_invented = len(meant) == 2 and set(did[1]) <= set(meant[1])
    return "safe_miss" if nothing_invented and did[0] in (meant[0], "provide_info") else "wrong"


def interval(rows: list[dict], part, whole=lambda r: 1, rounds: int = 1000) -> list[float]:
    """95% bootstrap interval of sum(part) / sum(whole). Whole lines are resampled, because every line
    is heard several times and those clips are not independent."""
    totals = defaultdict(lambda: [0, 0])
    for r in rows:
        totals[r["id"]][0] += part(r)
        totals[r["id"]][1] += whole(r)
    rng, lines = random.Random(7), [totals[k] for k in sorted(totals)]
    values = []
    for _ in range(rounds):
        drawn = rng.choices(lines, k=len(lines))
        values.append(sum(t for t, _ in drawn) / sum(w for _, w in drawn))
    values.sort()
    return [round(values[int(rounds * 0.025)], 3), round(values[int(rounds * 0.975)], 3)]


def share(rows: list, test) -> float:
    return sum(map(test, rows)) / len(rows)


def recognition(rows: list[dict]) -> dict:
    wer = sum(r["word_errors"] for r in rows) / sum(r["words"] for r in rows)
    intent_ok = lambda r: r["intent_ok"]
    return {"clips": len(rows), "lines": len({r["id"] for r in rows}), "wer": round(wer, 3),
            "wer_95": interval(rows, lambda r: r["word_errors"], lambda r: r["words"]),
            "cer": round(sum(r["char_errors"] for r in rows) / sum(r["chars"] for r in rows), 3),
            "intent": round(share(rows, intent_ok), 3), "intent_95": interval(rows, intent_ok),
            "intent_clean_text": round(share(rows, lambda r: r["intent_text_ok"]), 3),
            "details_exact": round(share(rows, lambda r: r["slots_ok"]), 3),
            "language_ok": round(share(rows, lambda r: r["lang_ok"]), 3),
            "account_numbers": counted([r["account_ok"] for r in rows if r["account_ok"] is not None])}


def counted(flags: list[bool]) -> str:
    return f"{sum(flags)}/{len(flags)}"


def outcomes(rows: list[dict], lines: dict, threshold: float) -> dict:
    kinds = [judge(r, lines[r["id"]], threshold) for r in rows]
    return {k: kinds.count(k) for k in ("right", "safe_miss", "wrong")} | {"clips": len(kinds)}


def wrong_interval(rows: list[dict], lines: dict, threshold: float) -> list[float]:
    judged = [{"id": r["id"], "wrong": judge(r, lines[r["id"]], threshold) == "wrong"} for r in rows]
    return interval(judged, lambda r: r["wrong"])


def cost(result: dict, wrong_costs: float = WRONG_COSTS) -> float:
    return (result["wrong"] * wrong_costs + result["safe_miss"]) / result["clips"]


def choose_threshold(dev: list[dict], lines: dict, wrong_costs: float) -> float:
    """Cheapest threshold on dev lines. On a tie, the lower one, which interrupts callers less."""
    return min([0.0, *GRID], key=lambda t: (cost(outcomes(dev, lines, t), wrong_costs), t))


def annotate(rows: list[dict], lines: dict) -> None:
    for r in rows:
        line = lines[r["id"]]
        said, heard = words(spoken(line["text"], line["lang"])), words(r["heard"])
        nlu, guess = parse(r["heard"]), detect(r["heard"], prior=r["lang"])
        r |= {"gold_lang": line["lang"], "split": line["split"], "words": len(said), "word_errors": errors(said, heard),
              "chars": len("".join(said)), "char_errors": errors(list("".join(said)), list("".join(heard))),
              "intent_ok": nlu.intent == line["intent"], "slots_ok": nlu.slots == line["slots"],
              "intent_text_ok": parse(line["text"]).intent == line["intent"], "lang_ok": guess["lang"] == line["lang"],
              "account_ok": nlu.slots.get("account_id") == line["slots"]["account_id"]
              if "account_id" in line["slots"] else None}


def score_extra(rows: list[dict], lines: dict, threshold: float) -> dict:
    quiet = {}
    for name in ("digital_silence", "pink_noise_only", "babble_only"):
        rs = [r for r in rows if r["condition"] == name]
        quiet[name] = {"clips": len(rs), "whisper_wrote_words": sum(bool(r["heard"]) for r in rs),
                       "passed_speech_check": sum(r["speech"] for r in rs),
                       "passed_check_and_gate": sum(r["speech"] and bool(r["heard"]) and r["confidence"] >= threshold
                                                    for r in rs),
                       "would_act": sum(r["speech"] and r["confidence"] >= threshold
                                        and action(r["heard"])[0] not in ("ask", "person") for r in rs)}
    cut = [r for r in rows if r["condition"] == "cut_off"]
    return {"no_caller_speech": quiet, "cut_off_half_way": {"gate_off": outcomes(cut, lines, 0.0),
                                                            "gate_on": outcomes(cut, lines, threshold)}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="scores.json")
    args = ap.parse_args()
    lines, rows, setups = load_lines(), [], {}
    for voice in ("a", "b"):
        setups[voice], part = read(f"heard_voice_{voice}.jsonl")
        rows += part
    annotate(rows, lines)
    conditions = list(dict.fromkeys(r["condition"] for r in rows))
    calls = [r for r in rows if r["condition"] != "studio"]  # a phone agent never hears studio sound
    dev, test = ([r for r in calls if r["split"] == s] for s in ("dev", "test"))
    threshold = gate.MIN_CONFIDENCE
    report = {
        "note": "Synthetic Piper speech with synthetic damage. Not real callers. Easier than real speech.",
        "recognition": {c: {g: recognition([r for r in rows if r["condition"] == c and g in ("all", r["gold_lang"])])
                            for g in ("all", "en", "es", "hi")} for c in conditions},
        "gate": {
            "threshold_in_use": threshold, "chosen_on_dev": choose_threshold(dev, lines, WRONG_COSTS),
            "rule": f"lowest (wrong x {WRONG_COSTS} + safe misses) on dev lines, all phone conditions",
            "threshold_if_wrong_costs": {str(w): choose_threshold(dev, lines, w) for w in (2, 5, 10)},
            "dev": {"off": outcomes(dev, lines, 0.0), "on": outcomes(dev, lines, threshold)},
            "test": {"off": outcomes(test, lines, 0.0), "on": outcomes(test, lines, threshold)},
            "test_wrong_share_95": {"off": wrong_interval(test, lines, 0.0), "on": wrong_interval(test, lines, threshold)},
            "test_as_clean_text": outcomes([{"id": r["id"], "heard": lines[r["id"]]["text"], "confidence": 1.0, "speech": True}
                                            for r in test], lines, threshold),
            "test_by_language": {g: {"off": outcomes([r for r in test if r["gold_lang"] == g], lines, 0.0),
                                     "on": outcomes([r for r in test if r["gold_lang"] == g], lines, threshold)}
                                 for g in ("en", "es", "hi")},
            "test_by_condition": {c: {"off": outcomes([r for r in test if r["condition"] == c], lines, 0.0),
                                      "on": outcomes([r for r in test if r["condition"] == c], lines, threshold)}
                                  for c in conditions if c != "studio"},
            "curve_test": [{"threshold": t, **outcomes(test, lines, t)} for t in [0.0, *GRID]]},
        "setup": setups}
    if (AUDIO / "heard_extra.jsonl").exists():
        setups["extra"], extra = read("heard_extra.jsonl")
        report["extra"] = score_extra(extra, lines, threshold)
    (AUDIO / args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for c, groups in report["recognition"].items():
        print(f"{c:12}", " ".join(f"{g}: wer {v['wer']:.2f} intent {v['intent']:.2f} |" for g, v in groups.items()))
    print(json.dumps({k: v for k, v in report["gate"].items() if k not in ("curve_test", "test_by_condition")}, indent=1))
    print(json.dumps(report.get("extra"), indent=1))


if __name__ == "__main__":
    main()
