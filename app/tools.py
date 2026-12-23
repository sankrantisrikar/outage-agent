"""Tools the agent can call. One ToolBox per call. Every call is validated, timed and logged.

Safety rules enforced here (not in the brain, so they also bind the LLM brain):
- explain_bill refuses until verify_account has passed for that account in this call.
- verify_account locks an account after five wrong PINs, counted across calls.
- book_technician is the only booking write. It commits only when confirmed=True arrives in a
  LATER turn than the matching proposal, so one model turn cannot propose and commit.
"""
import re
import sqlite3
import time

from .db import AREAS, MAX_PIN_FAILURES, SLOT_KEYS, connect, pin_matches

HANDOFF_REASONS = ("explicit_request", "repeated_misunderstanding", "anger", "out_of_scope",
                   "verification_failed", "agent_disabled", "no_slots", "silence", "low_confidence", "other")
_ACCT = re.compile(r"^\d{5}$")


class ToolBox:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.verified: set[str] = set()
        self.proposal: tuple | None = None  # (account_id, slot, turn_no)
        self.turn_no = 0
        self.log: list[dict] = []

    def call(self, name: str, **args) -> dict:
        """Run a tool by name. Never raises: bad input returns {"ok": False, "error": ...}."""
        t0 = time.perf_counter()
        fn = getattr(self, f"_{name}", None)
        try:
            result = fn(**args) if fn else {"ok": False, "error": "unknown_tool"}
        except TypeError:
            result = {"ok": False, "error": "bad_arguments"}
        except sqlite3.Error as exc:
            result = {"ok": False, "error": "database_error", "detail": str(exc)}
        shown = args | {"pin": "****"} if "pin" in args else args
        self.log.append({"turn": self.turn_no, "name": name, "args": shown, "result": result,
                         "ms": (time.perf_counter() - t0) * 1000})
        return result

    def _account(self, conn, account_id):
        if not isinstance(account_id, str) or not _ACCT.match(account_id):
            return None, {"ok": False, "error": "invalid_account_format"}
        row = conn.execute("SELECT * FROM accounts WHERE account_id=?", (account_id,)).fetchone()
        return row, (None if row else {"ok": False, "error": "account_not_found"})

    def _check_outage(self, area: str | None = None, account_id: str | None = None) -> dict:
        conn = connect(self.db_path)
        try:
            if account_id is not None:
                row, err = self._account(conn, account_id)
                if err:
                    return err
                area = row["area"]
            if area not in AREAS:
                return {"ok": False, "error": "unknown_area" if area else "area_or_account_required"}
            out = conn.execute("SELECT * FROM outages WHERE area=?", (area,)).fetchone()
            if out:
                return {"ok": True, "area": area, "outage": True, "cause": out["cause"], "eta_hours": out["eta_hours"]}
            return {"ok": True, "area": area, "outage": False}
        finally:
            conn.close()

    def _verify_account(self, account_id: str, pin: str) -> dict:
        conn = connect(self.db_path)
        try:
            row, err = self._account(conn, account_id)
            if err:
                return err
            # Take one attempt before checking, in one statement, so parallel calls cannot share an attempt.
            attempt = conn.execute("UPDATE accounts SET pin_failures = pin_failures + 1 "
                                   "WHERE account_id=? AND pin_failures < ?", (account_id, MAX_PIN_FAILURES))
            if attempt.rowcount == 0:
                return {"ok": False, "error": "account_locked"}
            if not isinstance(pin, str) or not pin_matches(pin, row["pin_salt"], row["pin_hash"]):
                return {"ok": False, "error": "pin_mismatch"}
            conn.execute("UPDATE accounts SET pin_failures = 0 WHERE account_id=?", (account_id,))
            self.verified.add(account_id)
            return {"ok": True, "verified": True}
        finally:
            conn.close()

    def _explain_bill(self, account_id: str) -> dict:
        conn = connect(self.db_path)
        try:
            row, err = self._account(conn, account_id)
            if err:
                return err
            if account_id not in self.verified:
                return {"ok": False, "error": "not_verified"}
            bill = conn.execute("SELECT * FROM bills WHERE account_id=?", (account_id,)).fetchone()
            return {"ok": True, "amount": bill["amount"], "prev_amount": bill["prev_amount"],
                    "due_day": bill["due_day"], "reason": bill["reason"]}
        finally:
            conn.close()

    def _list_slots(self, account_id: str) -> dict:
        conn = connect(self.db_path)
        try:
            row, err = self._account(conn, account_id)
            if err:
                return err
            taken = {r["slot"] for r in conn.execute("SELECT slot FROM bookings WHERE area=?", (row["area"],))}
            return {"ok": True, "area": row["area"], "open": [s for s in SLOT_KEYS if s not in taken]}
        finally:
            conn.close()

    def _book_technician(self, account_id: str, slot: str, confirmed: bool = False) -> dict:
        if slot not in SLOT_KEYS:
            return {"ok": False, "error": "invalid_slot"}
        conn = connect(self.db_path)
        try:
            row, err = self._account(conn, account_id)
            if err:
                return err
            mine = conn.execute("SELECT slot FROM bookings WHERE account_id=?", (account_id,)).fetchone()
            if mine:
                return {"ok": False, "error": "already_booked", "slot": mine["slot"]}
            if conn.execute("SELECT 1 FROM bookings WHERE area=? AND slot=?", (row["area"], slot)).fetchone():
                return {"ok": False, "error": "slot_taken"}
            if not confirmed:
                self.proposal = (account_id, slot, self.turn_no)
                return {"ok": True, "status": "needs_confirmation", "slot": slot}
            if not self.proposal or self.proposal[:2] != (account_id, slot) or self.proposal[2] >= self.turn_no:
                return {"ok": False, "error": "caller_confirmation_required"}
            try:  # UNIQUE(area, slot) and UNIQUE(account_id) make the race safe across processes
                cur = conn.execute("INSERT INTO bookings (account_id, area, slot) VALUES (?,?,?)",
                                   (account_id, row["area"], slot))
            except sqlite3.IntegrityError:
                return {"ok": False, "error": "slot_taken"}
            self.proposal = None
            return {"ok": True, "status": "booked", "slot": slot, "ref": f"CV{cur.lastrowid:05d}"}
        finally:
            conn.close()

    def _handoff_to_human(self, reason: str) -> dict:
        if reason not in HANDOFF_REASONS:
            return {"ok": False, "error": "invalid_reason"}
        return {"ok": True, "status": "queued_for_human", "reason": reason}
