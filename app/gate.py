"""The rule this project is about: what the agent barely heard may lead to a question or to a
person. It may never lead to an action."""
from .nlu import parse
from .speech import Heard

MIN_CONFIDENCE = 0.65  # chosen on the dev lines by evals/audio_eval.py, never on the test lines


def problem_with(heard: Heard) -> str | None:
    """Why these words must not be used, or None if they may be."""
    if not heard.speech or not heard.text.strip():
        return "silence"
    if heard.confidence < MIN_CONFIDENCE:
        return "low_confidence"
    return None


def asks_for_a_person(text: str) -> bool:
    """The one thing the agent acts on even when unsure, because a needless handoff harms nobody."""
    nlu = parse(text)
    return nlu.angry or nlu.intent == "human_handoff"
