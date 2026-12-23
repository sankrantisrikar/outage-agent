"""Write the result tables in the README and docs/benchmarks.md, and console/evidence.json, from the result files.

  python -m scripts.report           rewrite them
  python -m scripts.report --check   fail if a committed table no longer matches its result file
"""
import json
import re
import sys

from app.config import ROOT

AUDIO = ROOT / "results" / "audio"
NAMES = {"studio": "Studio sound", "phone": "Clear phone line", "babble_10db": "Phone, voices nearby, 10 dB",
         "babble_5db": "Phone, voices, 5 dB", "babble_0db": "Phone, voices, 0 dB", "pink_10db": "Phone, wind noise, 10 dB",
         "pink_0db": "Phone, wind noise, 0 dB"}
LANGUAGES = {"en": "English", "es": "Spanish", "hi": "Hindi"}


def load(name: str) -> dict:
    return json.loads((AUDIO / name).read_text(encoding="utf-8"))


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def table(head: list[str], rows: list[list]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, r)) + " |" for r in lines)


def of(result: dict) -> list[str]:
    return [f"{result[k]} ({pct(result[k] / result['clips'])})" for k in ("right", "safe_miss", "wrong")]


def recognition(s: dict, first: dict) -> str:
    rows = []
    for c, name in NAMES.items():
        for g, language in LANGUAGES.items():
            r = s["recognition"][c][g]
            rows.append([name, language, r["clips"], f"{pct(r['wer'])} ({pct(r['wer_95'][0])} to {pct(r['wer_95'][1])})", pct(r["cer"]),
                         f"{pct(r['intent'])} ({pct(r['intent_95'][0])} to {pct(r['intent_95'][1])})", pct(r["intent_clean_text"]),
                         pct(first["recognition"][c][g]["intent"]), r["account_numbers"]])
    return table(["Condition", "Language", "Clips", "Word error rate (95% interval)", "Character error rate", "Intent right (95% interval)",
                  "Intent on typed text", "Intent, first run", "Account numbers right"], rows)


def short(s: dict) -> list[list[str]]:
    return [[NAMES[c], *(f"{pct(s['recognition'][c][g]['wer'])} / {pct(s['recognition'][c][g]['intent'])}" for g in LANGUAGES)]
            for c in NAMES]


def gate(s: dict) -> str:
    g = s["gate"]
    rows = [["Typed text, same lines", *of(g["test_as_clean_text"])], ["Audio, gate off", *of(g["test"]["off"])],
            ["Audio, gate on", *of(g["test"]["on"])]]
    return table(["Test lines", "Right", "Asks again or hands off", "Wrong action"], rows)


def gate_detail(s: dict) -> str:
    g, rows = s["gate"], []
    for part, names in (("test_by_language", LANGUAGES), ("test_by_condition", NAMES)):
        for key, r in g[part].items():
            rows.append([names[key], r["off"]["clips"], *(f"{r['off'][k]} → {r['on'][k]}" for k in ("right", "safe_miss", "wrong"))])
    return table(["Test clips, gate off → on", "Clips", "Right", "Asks again or hands off", "Wrong action"], rows)


def curve(s: dict) -> str:
    return table(["Threshold", "Right", "Asks again or hands off", "Wrong action"],
                 [[f"{r['threshold']:.2f}", *of(r)] for r in s["gate"]["curve_test"]])


def extra(s: dict) -> str:
    names = {"digital_silence": "Digital silence", "pink_noise_only": "Wind noise, no caller", "babble_only": "Other people talking, no caller"}
    return table(["Clip", "Clips", "Whisper alone wrote words", "Passed the speech check", "Passed check and gate", "Would act"],
                 [[names[k], v["clips"], v["whisper_wrote_words"], v["passed_speech_check"], v["passed_check_and_gate"], v["would_act"]]
                  for k, v in s["extra"]["no_caller_speech"].items()])


def cut(s: dict) -> str:
    c = s["extra"]["cut_off_half_way"]
    return table(["Lines cut off half way", "Right", "Asks again or hands off", "Wrong action"],
                 [["Gate off", *of(c["gate_off"])], ["Gate on", *of(c["gate_on"])]])


def calls(c: dict) -> str:
    kinds = ("as_scripted", "person", "unfinished", "wrong_action")
    rows = [[NAMES[k], g, *(v[g].get(x, 0) for x in kinds)] for k, v in c["summary"].items() for g in ("off", "on")]
    return table(["Condition", "Gate", "Ended as scripted", "Went to a person", "Ended without a result", "Did something not asked for"], rows)


def latency(t: dict) -> str:
    names = {"speech_check_and_whisper": "Speech check and Whisper", "language": "Language detection", "agent_and_tools": "Agent and tools",
             "piper_whole_reply": "Piper, whole reply", "whole_turn": "**Whole turn**"}
    rows = [[names[k], *(v[x] or "under 1" for x in ("p50", "p95", "max"))] for k, v in t["stages_ms"].items()]
    rows.append(["Whisper to first spoken sentence, if replies were streamed", *(t["whisper_and_first_sentence_ms"][k] for k in ("p50", "p95", "max"))])
    return table(["Stage", "p50 ms", "p95 ms", "Slowest ms"], rows)


def latency_detail(t: dict) -> str:
    a = table(["Callers who stop talking at the same moment", "Whisper p50 ms", "p95 ms"],
              [[n, v["p50"], v["p95"]] for n, v in t["same_moment_callers_ms"].items()])
    b = table(["Way of running the same model, 12 clips", "p50 ms", "Slowest ms"], [[k, v["p50"], v["max"]] for k, v in t["recognizer_setups_ms"].items()])
    return a + "\n\n" + b


def evidence(s: dict, c: dict) -> dict:
    whole = sum(sum(v["on"].values()) for v in c["summary"].values())
    assert not any(v["off"].get("wrong_action") for v in c["summary"].values()), "the sentence below is no longer true"
    g = s["gate"]["test"]
    return {"intro": "Each cell shows words wrong / request understood. Synthetic voices with added noise, two voices per language. Real callers are "
                     "harder. More than 100% is possible, because a recognizer can also add words nobody said.",
            "table": {"head": ["Line", *LANGUAGES.values()], "rows": short(s)},
            "gate": g | {"text": f"{g['on']['clips']} clips of the test lines over a phone line, with and without noise. The confidence limit of "
                                 f"{s['gate']['threshold_in_use']} was chosen on other lines. The gate removes {g['off']['wrong'] - g['on']['wrong']} of "
                                 f"{g['off']['wrong']} wrong actions and costs {g['off']['right'] - g['on']['right']} right ones. "
                                 f"{g['on']['wrong']} remain, mostly from the agent's own keyword rules. In {whole} whole calls the gate "
                                 f"prevented nothing, because no wrong action happened without it either."}}


def main() -> None:
    s, first, c, t = load("scores.json"), load("first_run.json"), load("calls.json"), load("latency.json")
    short_table = table(["Line", *LANGUAGES.values()], short(s))
    blocks = {"recognition": recognition(s, first), "short": short_table, "gate": gate(s), "gate_detail": gate_detail(s), "curve": curve(s),
              "extra": extra(s), "cut": cut(s), "calls": calls(c), "latency": latency(t), "latency_detail": latency_detail(t)}
    wanted = {ROOT / "console" / "evidence.json": json.dumps(evidence(s, c), ensure_ascii=False, indent=1) + "\n"}
    for path in (ROOT / "README.md", ROOT / "docs" / "benchmarks.md"):
        wanted[path] = re.sub(r"(<!-- table:(\w+) -->\n).*?(<!-- end -->)", lambda m: m[1] + blocks[m[2]] + "\n" + m[3],
                              path.read_text(encoding="utf-8"), flags=re.S)
    stale = [p.name for p, text in wanted.items() if not p.exists() or p.read_text(encoding="utf-8") != text]
    if "--check" in sys.argv:
        sys.exit(f"Out of date: {', '.join(stale)}. Run: python -m scripts.report" if stale else 0)
    for path, text in wanted.items():
        path.write_text(text, encoding="utf-8")
    print("updated:", ", ".join(stale) or "nothing")


if __name__ == "__main__":
    main()
