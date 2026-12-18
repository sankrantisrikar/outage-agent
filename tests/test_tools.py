import sqlite3
from concurrent.futures import ThreadPoolExecutor

from app.tools import ToolBox


def test_check_outage_by_area_and_account(tools):
    assert tools.call("check_outage", area="Northgate") == {
        "ok": True, "area": "Northgate", "outage": True, "cause": "fiber_cut", "eta_hours": 3}
    assert tools.call("check_outage", account_id="10003")["outage"] is False  # Hillcrest
    assert tools.call("check_outage", account_id="10002")["area"] == "Riverside"


def test_check_outage_validates_input(tools):
    assert tools.call("check_outage")["error"] == "area_or_account_required"
    assert tools.call("check_outage", area="Atlantis")["error"] == "unknown_area"
    assert tools.call("check_outage", account_id="12")["error"] == "invalid_account_format"
    assert tools.call("check_outage", account_id="99999")["error"] == "account_not_found"
    assert tools.call("check_outage", bogus=1)["error"] == "bad_arguments"
    assert tools.call("drop_tables")["error"] == "unknown_tool"


def test_bill_refused_before_verification(tools):
    assert tools.call("explain_bill", account_id="10002")["error"] == "not_verified"
    assert tools.call("verify_account", account_id="10002", pin="0000")["error"] == "pin_mismatch"
    assert tools.call("explain_bill", account_id="10002")["error"] == "not_verified"
    assert tools.call("verify_account", account_id="10002", pin="5555")["ok"]
    bill = tools.call("explain_bill", account_id="10002")
    assert bill == {"ok": True, "amount": 55.0, "prev_amount": 45.0, "due_day": 11, "reason": "plan_change"}
    assert tools.call("explain_bill", account_id="10003")["error"] == "not_verified"  # other account stays locked


def test_booking_needs_confirmation_in_a_later_turn(tools, db_path):
    tools.turn_no = 1
    assert tools.call("book_technician", account_id="10004", slot="wed-afternoon", confirmed=True)[
        "error"] == "caller_confirmation_required"  # no proposal yet
    assert tools.call("book_technician", account_id="10004", slot="wed-afternoon")["status"] == "needs_confirmation"
    assert tools.call("book_technician", account_id="10004", slot="wed-afternoon", confirmed=True)[
        "error"] == "caller_confirmation_required"  # same turn: caller has not answered
    tools.turn_no = 2
    assert tools.call("book_technician", account_id="10004", slot="thu-morning", confirmed=True)[
        "error"] == "caller_confirmation_required"  # different slot than proposed
    done = tools.call("book_technician", account_id="10004", slot="wed-afternoon", confirmed=True)
    assert done["status"] == "booked" and done["ref"].startswith("CV")
    rows = sqlite3.connect(db_path).execute("SELECT slot FROM bookings WHERE account_id='10004'").fetchall()
    assert rows == [("wed-afternoon",)]


def test_booking_validates_input(tools):
    assert tools.call("book_technician", account_id="10004", slot="sunday-night")["error"] == "invalid_slot"
    assert tools.call("book_technician", account_id="abc", slot="wed-morning")["error"] == "invalid_account_format"
    assert tools.call("book_technician", account_id="55555", slot="wed-morning")["error"] == "account_not_found"


def test_double_booking_prevented(tools, db_path):
    assert tools.call("book_technician", account_id="10003", slot="mon-morning")["error"] == "slot_taken"  # seeded
    assert "mon-morning" not in tools.call("list_slots", account_id="10003")["open"]
    assert tools.call("book_technician", account_id="10009", slot="fri-evening") == {
        "ok": False, "error": "already_booked", "slot": "mon-morning"}  # one open visit per account

    def book(account):  # 10001 and 10007 are both in Northgate and race for one slot
        box = ToolBox(db_path)
        box.turn_no = 1
        box.call("book_technician", account_id=account, slot="tue-morning")
        box.turn_no = 2
        return box.call("book_technician", account_id=account, slot="tue-morning", confirmed=True)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(book, ["10001", "10007"]))
    assert sorted(r.get("status") or r["error"] for r in results) == ["booked", "slot_taken"]
    count = sqlite3.connect(db_path).execute(
        "SELECT COUNT(*) FROM bookings WHERE area='Northgate' AND slot='tue-morning'").fetchone()[0]
    assert count == 1


def test_handoff_tool_validates_reason_and_logs(tools):
    assert tools.call("handoff_to_human", reason="because")["error"] == "invalid_reason"
    assert tools.call("handoff_to_human", reason="anger")["status"] == "queued_for_human"
    assert [c["name"] for c in tools.log] == ["handoff_to_human"] * 2 and all(c["ms"] >= 0 for c in tools.log)
