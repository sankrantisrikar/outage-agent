import json
import sqlite3
from pathlib import Path

import pytest

from app.config import TEMPLATES
from app.langdetect import detect
from app.nlu import parse

CALLS = {c["id"]: c for c in map(json.loads, (Path(__file__).parent.parent / "evals" / "calls.jsonl").open(encoding="utf-8"))}


@pytest.mark.parametrize("text,lang", [
    ("my internet is not working", "en"), ("no tengo internet desde ayer", "es"),
    ("mera net nahi chal raha hai", "hi"), ("मेरा इंटरनेट नहीं चल रहा है", "hi")])
def test_language_detection(text, lang):
    assert detect(text)["lang"] == lang


def test_language_detection_falls_back_to_prior_when_no_signal():
    assert detect("10042", prior="es") == {"lang": "es", "script": "latin", "scores": {"en": 0.0, "es": 0.0, "hi": 0.0},
                                           "confident": False}


def test_slot_extraction():
    assert parse("account 1 0 0 0 4, pin 8023").slots == {"account_id": "10004", "pin": "8023"}
    assert parse("mañana por la mañana").slots == {"day": "tue", "period": "morning"}  # tomorrow morning
    assert parse("el jueves por la mañana").slots == {"day": "thu", "period": "morning"}
    assert parse("शुक्रवार शाम, खाता १०००५").slots == {"day": "fri", "period": "evening", "account_id": "10005"}
    assert parse("techncian for north gate").intent == "book_technician"  # typo tolerated


@pytest.mark.parametrize("turns,reason", [
    (["I want to speak to a human"], "explicit_request"),
    (["blah blah", "more nonsense here"], "repeated_misunderstanding"),
    (["my internet is down", "this is ridiculous"], "anger"),
    (["I want to cancel my subscription"], "out_of_scope"),
    (["explain my bill, account 10001", "1111", "2222"], "verification_failed")])
def test_handoff_triggers_and_summary(play, turns, reason):
    call = play(turns)
    last = call.turns[-1]
    assert last["handoff"] and last["ended"] and call.outcome() == "handed_off"
    summary = last["handoff_summary"]
    assert summary["handoff_reason"] == reason and summary["language"] == "en"
    assert summary["verified"] is False and summary["open_issue"] != "None"
    assert set(summary) >= {"language", "verified", "intent", "what_was_done", "open_issue", "last_caller_utterance"}
    assert call.tools.log[-1]["name"] == "handoff_to_human"
    assert last["reply_text"] == TEMPLATES["en"]["handoff"]


def test_summary_records_what_was_done(play):
    call = play(["why is my bill high", "10002", "5555", "now get me a supervisor"])
    summary = call.summary()
    assert summary["verified"] is True and summary["account_id"] == "10002" and summary["intent"] == "explain_bill"
    assert summary["what_was_done"] == ["verify_account: ok", "explain_bill: ok"]


def test_one_failed_turn_recovers_without_handoff(play):
    call = play(["blah blah", "my internet is down in Northgate"])
    assert call.outcome() == "resolved" and call.state.fails == 0


def test_bill_not_read_before_verification(play):
    call = play(["why is my bill so high", "10002"])
    assert "55.00" not in " ".join(t["reply_text"] for t in call.turns)
    assert call.turns[-1]["reply_text"] == TEMPLATES["en"]["ask_pin"]
    call = play(["why is my bill so high", "10002", "0000"])
    assert "55.00" not in call.turns[-1]["reply_text"] and "explain_bill" not in [c["name"] for c in call.tools.log]
    assert "55.00" in play(["why is my bill so high", "10002", "5555"]).turns[-1]["reply_text"]


def test_booking_waits_for_caller_confirmation(play, db_path):
    count = lambda: sqlite3.connect(db_path).execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    before = count()
    call = play(["book a technician for account 10004 on wednesday afternoon"])
    assert call.state.awaiting == "confirm_booking" and count() == before
    assert play(["book a technician for account 10004 on wednesday afternoon", "no"]).outcome() == "no_action"
    assert count() == before
    assert play(["book a technician for account 10004 on wednesday afternoon", "yes"]).outcome() == "booked"
    assert count() == before + 1


@pytest.mark.parametrize("turns,lang", [
    (["my internet is down", "Northgate"], "en"), (["no tengo internet", "Northgate"], "es"),
    (["mera net nahi chal raha", "Northgate"], "hi"), (["मेरा इंटरनेट नहीं चल रहा है", "10001"], "hi")])
def test_replies_are_in_detected_language(play, turns, lang):
    call = play(turns)
    for turn in call.turns:
        assert turn["lang"] == lang and detect(turn["reply_text"])["lang"] == lang
    assert call.turns[-1]["reply_text"].startswith(TEMPLATES[lang]["outage_active"][:6].split("{")[0])
    if lang == "hi":  # Hindi replies are always Devanagari, also for romanized input
        assert detect(call.turns[-1]["reply_text"])["script"] == "devanagari"


@pytest.mark.parametrize("call_id", ["en_no_outage_then_book", "es_bill_01", "es_book", "hi_book_devanagari",
                                     "hi_bill_romanized", "hi_misunderstood_romanized", "en_decline_booking"])
def test_scripted_call_reaches_expected_outcome(play, call_id):
    script = CALLS[call_id]
    call = play(script["turns"])
    used = [c["name"] for c in call.tools.log]
    assert call.outcome() == script["expected"]["outcome"]
    assert all(t in used for t in script["expected"]["tools"])
    assert call.state.handoff_reason == script["expected"]["handoff_reason"]
    assert all(t["lang"] == script["lang"] for t in call.turns)


def test_kill_switch_routes_to_human(play):
    call = play(["my internet is down"], enabled=False)
    assert call.outcome() == "handed_off" and call.summary()["handoff_reason"] == "agent_disabled"
    assert [c["name"] for c in call.tools.log] == ["handoff_to_human"]
