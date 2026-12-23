"""How a typed line is said aloud. Digits are read one at a time, as callers read account numbers."""
import json
import re
from pathlib import Path

DIGITS = {"en": "zero one two three four five six seven eight nine".split(),
          "es": "cero uno dos tres cuatro cinco seis siete ocho nueve".split(),
          "hi": "शून्य एक दो तीन चार पाँच छह सात आठ नौ".split()}
_SPOKEN = json.loads((Path(__file__).parent / "spoken.json").read_text(encoding="utf-8"))


def spoken(text: str, lang: str) -> str:
    text = _SPOKEN.get(text, text)
    text = text.translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    return re.sub(r"\d", lambda d: f" {DIGITS[lang][int(d.group())]} ", text).replace("  ", " ").strip()
