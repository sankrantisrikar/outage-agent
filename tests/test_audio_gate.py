"""The gate: unclear words lead to a question or a person, never to an action. Uses a scripted recognizer."""
import asyncio
import sqlite3

import pytest

from app import gate
from app.brain import OfflineBrain
from app.config import LANGS, TEMPLATES
from app.pipeline import CallSession
from app.speech import Heard, SimulatedTTS, looks_like_a_loop
from app.tools import ToolBox

SURE, UNSURE = gate.MIN_CONFIDENCE + 0.2, gate.MIN_CONFIDENCE - 0.01
SILENCE = Heard("", 0.0, False, None, 2.0)


class ScriptedSTT:
    def __init__(self, heard):
        self.heard, self.call_langs = list(heard), []

    async def transcribe(self, audio, call_lang=None):
        self.call_langs.append(call_lang)
        return self.heard.pop(0)


@pytest.fixture
def ring(db_path):
    def _ring(*heard, enabled=True):
        heard = [h if isinstance(h, Heard) else Heard(h, SURE, True, "en", 1.0) for h in heard]
        call = CallSession("t", ScriptedSTT(heard), SimulatedTTS(), OfflineBrain(), db_path, lambda: enabled)
        for _ in range(len(heard)):
            if call.state.ended:
                break
            asyncio.run(call.turn(b""))
        return call
    return _ring


def unsure(text, lang="en"):
    return Heard(text, UNSURE, True, lang, 1.0)


def tools_used(call):
    return [c["name"] for c in call.tools.log]


def test_unclear_words_do_not_reach_the_tools(ring):
    call = ring(unsure("my internet is down in Northgate"))
    assert tools_used(call) == [] and call.state.area is None and call.outcome() == "no_action"
    assert call.turns[0]["heard"]["problem"] == "low_confidence"
    assert call.turns[0]["reply_text"].startswith(TEMPLATES["en"]["low_confidence"])


def test_two_unclear_turns_hand_off(ring):
    call = ring(unsure("mumble"), unsure("mumble again"))
    assert call.state.handoff_reason == "low_confidence" and tools_used(call) == ["handoff_to_human"]
    assert "too unclear" in call.turns[-1]["handoff_summary"]["open_issue"]


def test_two_silent_turns_hand_off(ring):
    call = ring(SILENCE, SILENCE)
    assert call.turns[0]["reply_text"].startswith(TEMPLATES["en"]["silence"])
    assert call.state.handoff_reason == "silence" and call.outcome() == "handed_off"


@pytest.mark.parametrize("first", [SILENCE, unsure("mumble"), "blah blah"])
@pytest.mark.parametrize("second", [SILENCE, unsure("mumble"), "more nonsense"])
def test_any_two_failed_turns_in_a_row_hand_off(ring, first, second):
    assert ring(first, second).outcome() == "handed_off"


def test_failures_with_a_good_turn_between_do_not_hand_off(ring):
    call = ring(unsure("mumble"), "I need a technician", SILENCE, "10004", unsure("wed"), "wednesday afternoon")
    assert not call.state.ended and call.state.awaiting == "confirm_booking"


def test_unclear_yes_does_not_book(ring, db_path):
    call = ring("book a technician for account 10004 on wednesday afternoon", unsure("yes"))
    rows = sqlite3.connect(db_path).execute("SELECT 1 FROM bookings WHERE account_id='10004'").fetchall()
    assert rows == [] and call.state.awaiting == "confirm_booking"
    call = ring("book a technician for account 10004 on wednesday afternoon", unsure("yes"), "yes")
    assert call.outcome() == "booked"


def test_unclear_request_for_a_person_is_still_honoured(ring):
    assert ring(unsure("speak to a human")).state.handoff_reason == "explicit_request"
    assert ring(unsure("this is ridiculous")).outcome() == "handed_off"


def test_same_detail_misheard_twice_hands_off(ring):
    """A dropped digit turns an account number into something else. The old version asked for ever."""
    call = ring("I need a technician", "1004", "1003")
    assert call.state.handoff_reason == "repeated_misunderstanding"


def test_unknown_account_twice_hands_off(ring):
    """The old counter was reset before each lookup, so this never reached a person."""
    call = ring("I need a technician", "99999", "88888")
    assert call.state.handoff_reason == "repeated_misunderstanding"


def test_booking_reads_the_account_back(ring):
    call = ring("book a technician for account 10004 on wednesday afternoon")
    assert "1 0 0 0 4" in call.turns[-1]["reply_text"]


def test_kill_switch_wins_over_the_gate(ring):
    assert ring(SILENCE, enabled=False).state.handoff_reason == "agent_disabled"


def test_first_unclear_turn_is_answered_in_the_likely_language(ring):
    call = ring(unsure("कुछ", "hi"), Heard("मेरा इंटरनेट नहीं चल रहा है", SURE, True, "hi", 1.0))
    assert call.turns[0]["reply_text"].startswith(TEMPLATES["hi"]["low_confidence"])
    assert call.stt.call_langs == [None, "hi"]


def test_every_language_can_ask_again():
    for lang in LANGS:
        assert TEMPLATES[lang]["silence"] and TEMPLATES[lang]["low_confidence"]


def test_a_transcript_loop_is_not_trusted():
    assert looks_like_a_loop("My count is 1.0002" + ".0002" * 30)
    assert not looks_like_a_loop("Can you send a technician on Tuesday afternoon to my house in Northgate please?")


def test_pin_is_not_stored_in_clear(db_path):
    raw = b"".join(p.read_bytes() for p in __import__("pathlib").Path(db_path).parent.glob("support.db*"))
    assert b"4321" not in raw and b"5555" not in raw
    columns = [r[1] for r in sqlite3.connect(db_path).execute("PRAGMA table_info(accounts)")]
    assert "pin" not in columns and "pin_hash" in columns


def test_pin_needs_the_key_kept_outside_the_database(tools, monkeypatch):
    monkeypatch.setenv("PIN_PEPPER", "another key")
    assert tools.call("verify_account", account_id="10002", pin="5555")["error"] == "pin_mismatch"


def test_pin_is_masked_in_everything_the_call_keeps(ring):
    call = ring("why is my bill high, account 10002", "my pin is 5555")
    assert call.outcome() == "resolved"
    assert "5555" not in str(call.turns) + str(call.tools.log) + str(call.summary())


def test_pin_guessing_is_locked_across_calls(db_path):
    for guess in ("0000", "0001", "0002", "0003", "0004"):
        assert ToolBox(db_path).call("verify_account", account_id="10002", pin=guess)["error"] == "pin_mismatch"
    assert ToolBox(db_path).call("verify_account", account_id="10002", pin="5555")["error"] == "account_locked"
    assert ToolBox(db_path).call("verify_account", account_id="10001", pin="4321")["ok"]


def test_locked_account_goes_to_a_person(ring, db_path):
    sqlite3.connect(db_path, isolation_level=None).execute("UPDATE accounts SET pin_failures=5 WHERE account_id='10002'")
    assert ring("why is my bill high, account 10002", "5555").state.handoff_reason == "verification_failed"


def test_right_pin_clears_the_count(db_path):
    for guess in ("0000", "0001", "5555", "0000", "0001", "0002", "0003"):
        last = ToolBox(db_path).call("verify_account", account_id="10002", pin=guess)
    assert last["error"] == "pin_mismatch"
    assert ToolBox(db_path).call("verify_account", account_id="10002", pin="5555")["ok"]
