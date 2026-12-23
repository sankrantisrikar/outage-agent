"""Deterministic intent classifier and slot extractor. Keywords per language, no model.

Latin keywords match on tokens (one edit of tolerance for words of 6+ letters, to
absorb typos). Devanagari keywords match as substrings, because Hindi inflects.
"""
import re
from dataclasses import dataclass, field

from .config import LEXICON
from .langdetect import normalize

TASKS = ("check_outage", "explain_bill", "book_technician")
_PRIORITY = ("human_handoff", "book_technician", "explain_bill", "check_outage")
DAY_ORDER = ("mon", "tue", "wed", "thu", "fri", "sat")
TODAY = "mon"  # synthetic calendar: the demo week always starts on Monday


@dataclass
class NLU:
    intent: str
    slots: dict = field(default_factory=dict)
    angry: bool = False
    affirm: bool = False
    deny: bool = False
    oos_topic: bool = False


def _near(a: str, b: str) -> bool:
    """True if a == b, or both are 6+ chars and within one edit (insert, delete, swap, replace)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 6 or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:] or (
        a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def _has(norm: str, toks: list[str], kw: str) -> bool:
    if any("\u0900" <= c <= "\u097f" for c in kw):
        return kw in norm
    parts = kw.split()
    return any(all(_near(toks[i + j], p) for j, p in enumerate(parts))
               for i in range(len(toks) - len(parts) + 1))


def _prep(words) -> list[str]:
    return [normalize(w) for w in words]


_INTENTS = {name: _prep(w for words in by_lang.values() for w in words)
            for name, by_lang in LEXICON["intents"].items()}
_FLAGS = {k: _prep(LEXICON[k]) for k in ("oos_topics", "anger", "affirm", "deny", "greeting", "goodbye", "tomorrow")}
_DAYS = {k: _prep(v) for k, v in LEXICON["days"].items()}
_PERIODS = {k: _prep(v) for k, v in LEXICON["periods"].items()}
_AREAS = {k: _prep(v) for k, v in LEXICON["areas"].items()}


def _slots(norm: str, toks: list[str]) -> dict:
    slots = {}
    digits = re.sub(r"\b(\d)\s+(?=\d\b)", r"\1", norm)  # "1 0 0 4 2" -> "10042"
    for num in re.findall(r"\b\d+\b", digits):
        if len(num) == 5:
            slots.setdefault("account_id", num)
        elif len(num) == 4:
            slots.setdefault("pin", num)
    for area, names in _AREAS.items():
        if any(_has(norm, toks, n) for n in names):
            slots["area"] = area
    for day, names in _DAYS.items():
        if any(_has(norm, toks, n) for n in names):
            slots["day"] = day
    for period, names in _PERIODS.items():
        if any(_has(norm, toks, n) for n in names):
            slots.setdefault("period", period)
    # Spanish "mañana" means tomorrow unless it is part of "por/en/de la mañana" (morning).
    bare_manana = len(re.findall(r"\bmañana\b", norm)) > len(re.findall(r"\b(?:por|en|de) la mañana\b", norm))
    if "day" not in slots and (bare_manana or any(_has(norm, toks, t) for t in _FLAGS["tomorrow"])):
        slots["day"] = DAY_ORDER[(DAY_ORDER.index(TODAY) + 1) % len(DAY_ORDER)]
    return slots


def mask_pin(text: str) -> str:
    """Hide every digit when a line contains a PIN, for anything that is stored or shown."""
    return re.sub(r"\d", "*", text) if "pin" in parse(text).slots else text


def parse(text: str) -> NLU:
    norm = normalize(text)
    toks = norm.split()

    def any_kw(key: str) -> bool:
        return any(_has(norm, toks, k) for k in _FLAGS[key])

    scores = {name: sum(len(k.split()) for k in kws if _has(norm, toks, k)) for name, kws in _INTENTS.items()}
    out = NLU(intent="out_of_scope", slots=_slots(norm, toks), angry=any_kw("anger"),
              affirm=any_kw("affirm"), deny=any_kw("deny"), oos_topic=any_kw("oos_topics"))
    best = max(scores.values())
    if out.oos_topic:
        out.intent = "out_of_scope"
    elif best > 0:
        out.intent = next(i for i in _PRIORITY if scores[i] == best)
    elif out.deny:
        out.intent = "deny"
    elif any_kw("goodbye"):
        out.intent = "goodbye"
    elif out.affirm:
        out.intent = "affirm"
    elif out.slots:
        out.intent = "provide_info"
    elif any_kw("greeting"):
        out.intent = "greeting"
    return out
