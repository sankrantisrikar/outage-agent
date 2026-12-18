"""Config loading. All tunable numbers live in config/*.json or env vars."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


LATENCY = load_json(ROOT / "config" / "latency.json")
PRICES = load_json(ROOT / "config" / "prices.json")
LEXICON = load_json(DATA / "lexicon.json")
TEMPLATES = load_json(DATA / "templates.json")
BUDGET_MS = LATENCY["budget_ms"]
WORDS_PER_SEC = LATENCY["speaking_rate_words_per_min"] / 60.0
LANGS = ("en", "es", "hi")


def db_path() -> str:
    return os.environ.get("DB_PATH", str(ROOT / "support.db"))


def sim_delay_scale() -> float:
    """1.0 = sleep the full simulated speech delay. 0 = no sleep (tests, evals)."""
    return float(os.environ.get("SIM_DELAY_SCALE", "1"))
