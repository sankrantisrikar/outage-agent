"""Word error rate, and the word-by-word alignment the console uses to mark misheard words."""
import re

from app.langdetect import normalize

_WORDS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
          "seven": "7", "eight": "8", "nine": "9", "cero": "0", "uno": "1", "dos": "2", "tres": "3", "cuatro": "4",
          "cinco": "5", "seis": "6", "siete": "7", "ocho": "8", "nueve": "9", "शून्य": "0", "एक": "1", "दो": "2",
          "तीन": "3", "चार": "4", "पांच": "5", "छह": "6", "सात": "7", "आठ": "8", "नौ": "9"}


def words(text: str) -> list[str]:
    """Fair units to compare: no case or punctuation, one spelling for Hindi nasal marks and dots,
    and one token per digit, so "10002" and "one zero zero zero two" count as the same words."""
    text = normalize(text).replace("\u0901", "\u0902").replace("\u093c", "")
    text = re.sub(r"(\d)", r" \1 ", text)
    return [_WORDS.get(w, w) for w in text.split()]


def align(said: list[str], heard: list[str]) -> list[tuple]:
    """Cheapest edit path as (operation, said word, heard word). Operations: same, changed, missed, added."""
    rows, cols = len(said) + 1, len(heard) + 1
    gap, change = 1000, 1001  # nearly equal, so the count is the usual one but ties keep more words matched
    step = lambda i, j: 0 if said[i - 1] == heard[j - 1] else change
    cost = [[(i + j) * gap if i * j == 0 else 0 for j in range(cols)] for i in range(rows)]
    for i in range(1, rows):
        for j in range(1, cols):
            cost[i][j] = min(cost[i - 1][j - 1] + step(i, j), cost[i - 1][j] + gap, cost[i][j - 1] + gap)
    path, i, j = [], rows - 1, cols - 1
    while i or j:
        if i and j and cost[i][j] == cost[i - 1][j - 1] + step(i, j):
            i, j = i - 1, j - 1
            path.append(("same" if said[i] == heard[j] else "changed", said[i], heard[j]))
        elif i and cost[i][j] == cost[i - 1][j] + gap:
            i -= 1
            path.append(("missed", said[i], None))
        else:
            j -= 1
            path.append(("added", None, heard[j]))
    return path[::-1]


def errors(said: list, heard: list) -> int:
    return sum(op != "same" for op, *_ in align(said, heard))
