"""Percentiles, latency summaries and per-call cost."""
import math

from .config import BUDGET_MS, PRICES, WORDS_PER_SEC

STAGES = ("stt_ms", "lang_detect_ms", "agent_ms", "tool_ms", "tts_ms", "total_ms")
SIMULATED_STAGES = ("stt_ms", "tts_ms")


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile. p in 0..100."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def summarize(turns: list[dict]) -> dict:
    """p50 and p95 per stage over a list of per-turn timing dicts."""
    out = {"turns": len(turns), "budget_ms": BUDGET_MS,
           "note": "stt_ms and tts_ms are SIMULATED delays from config. agent_ms, tool_ms and "
                   "lang_detect_ms are real measurements. tool_ms is included in agent_ms."}
    for stage in STAGES:
        vals = [t[stage] for t in turns]
        out[stage] = {"p50": round(percentile(vals, 50), 3), "p95": round(percentile(vals, 95), 3),
                      "simulated": stage in SIMULATED_STAGES}
    totals = [t["total_ms"] for t in turns]
    out["share_over_budget"] = round(sum(t > BUDGET_MS["total"] for t in totals) / max(1, len(totals)), 4)
    return out


def audio_seconds(text: str) -> float:
    """SIMULATED audio length: word count divided by the configured speaking rate."""
    return len(text.split()) / WORDS_PER_SEC


def call_cost(audio_in_s: float, audio_out_s: float, tokens_in: int, tokens_out: int,
              tool_calls: int, tokens_estimated: bool) -> dict:
    parts = {
        "stt": audio_in_s / 60 * PRICES["stt_per_audio_minute"],
        "tts": audio_out_s / 60 * PRICES["tts_per_audio_minute"],
        "llm": tokens_in / 1000 * PRICES["llm_per_1k_input_tokens"]
               + tokens_out / 1000 * PRICES["llm_per_1k_output_tokens"],
        "tools": tool_calls * PRICES["per_tool_call"],
    }
    return {"audio_in_s": round(audio_in_s, 2), "audio_out_s": round(audio_out_s, 2),
            "audio_seconds_simulated": True, "tokens_in": tokens_in, "tokens_out": tokens_out,
            "tokens_estimated": tokens_estimated, "tool_calls": tool_calls,
            "cost_by_part": {k: round(v, 6) for k, v in parts.items()},
            "cost_total": round(sum(parts.values()), 6), "currency": PRICES["currency"],
            "prices_are_placeholders": True}
