"""Offline language detection for en / es / hi.

Step 1: character script. Any meaningful share of Devanagari letters means Hindi.
Step 2: for Latin script, score tokens against small per-language word lists.
        A word that appears in several lists counts less (1 / number of lists).
Short inputs with no signal ("yes", "10042") fall back to the prior language.
"""
import re
import unicodedata

from .config import LEXICON

_PUNCT = re.compile(r"[.,!?¿¡;:\"'()\-।/]+")
_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# Hindi spelling pairs that sound alike or nearly so. Recognizers mix them freely, so they are folded together.
_HINDI_FOLD = str.maketrans({"\u0901": "\u0902", "\u093c": None, "\u0940": "\u093f", "\u0942": "\u0941", "\u0937": "\u0936"})
_SPANISH_MARKS = set("ñ¿¡áéíóúü")


def _is_deva(c: str) -> bool:
    return "\u0900" <= c <= "\u097f"


def normalize(text: str) -> str:
    """Lowercase, map Devanagari digits, strip Latin accents, drop punctuation, fold Hindi spellings."""
    text = unicodedata.normalize("NFC", text.lower()).translate(_DEVA_DIGITS)
    text = text.replace("ñ", "\x00")  # keep ñ: "año" is not "ano", "mañana" stays distinct
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not "\u0300" <= c <= "\u036f")
    text = unicodedata.normalize("NFC", text).replace("\x00", "ñ")
    text = unicodedata.normalize("NFD", text).translate(_HINDI_FOLD) if any(map(_is_deva, text)) else text
    return " ".join(_PUNCT.sub(" ", text).split())


_WORDS = {lang: {normalize(w) for w in words} for lang, words in LEXICON["lang_words"].items()}


def detect(text: str, prior: str | None = None) -> dict:
    """Return {"lang", "script", "scores", "confident"}."""
    deva = sum(1 for c in text if _is_deva(c))
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    if deva and deva >= 0.3 * (deva + latin):
        return {"lang": "hi", "script": "devanagari", "scores": {"hi": float(deva)}, "confident": True}
    scores = {"en": 0.0, "es": 0.0, "hi": 0.0}
    for tok in normalize(text).split():
        hits = [lang for lang, words in _WORDS.items() if tok in words]
        for lang in hits:
            scores[lang] += 1.0 / len(hits)
        if tok.endswith(("cion", "mente", "ando", "iendo")) and len(tok) > 5:
            scores["es"] += 0.5
    if any(c in _SPANISH_MARKS for c in text.lower()):
        scores["es"] += 2.0
    best = max(scores.values())
    leaders = [lang for lang, s in scores.items() if s == best]
    if best == 0 or len(leaders) > 1:
        lang = prior if prior in leaders or (best == 0 and prior) else leaders[0]
        return {"lang": lang, "script": "latin", "scores": scores, "confident": False}
    return {"lang": leaders[0], "script": "latin", "scores": scores, "confident": True}
