"""Agent brain interface plus the deterministic offline implementation (state machine)."""
import math
from dataclasses import dataclass, field
from typing import Protocol

from .config import TEMPLATES
from .nlu import TASKS, parse
from .tools import ToolBox

MAX_FAILS = 2  # failed turns in a row before handoff
DETAIL_QUESTIONS = ("ask_area_or_account", "ask_account", "ask_pin", "ask_slot")


@dataclass
class CallState:
    lang: str = "en"
    account_id: str | None = None
    area: str | None = None
    day: str | None = None
    period: str | None = None
    task: str | None = None
    awaiting: str | None = None  # info | confirm_booking | offer_booking | anything_else
    last_question: str = ""
    asked: str | None = None  # template key of the last question
    fails: int = 0
    pin_fails: int = 0
    intents: list = field(default_factory=list)
    last_user: str = ""
    resolved: bool = False
    booked: bool = False
    handoff_reason: str | None = None
    ended: bool = False


@dataclass
class BrainReply:
    text: str
    intent: str
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_estimated: bool = True


class Brain(Protocol):
    def respond(self, text: str, lang: str, state: CallState, tools: ToolBox) -> BrainReply: ...


def say(lang: str, key: str, **kw) -> str:
    return TEMPLATES[lang][key].format(**kw)


def slot_words(lang: str, slot: str) -> dict:
    day, period = slot.split("-")
    return {"day": TEMPLATES[lang]["day"][day], "period": TEMPLATES[lang]["period"][period]}


def do_handoff(state: CallState, tools: ToolBox, reason: str) -> str:
    tools.call("handoff_to_human", reason=reason)
    state.handoff_reason, state.ended = reason, True
    return say(state.lang, "handoff")


def ask_again(state: CallState, tools: ToolBox, problem: str, reason: str) -> str:
    """Count one failed turn. The first repeats the question, the second in a row brings in a person."""
    state.fails += 1
    if state.fails >= MAX_FAILS:
        return do_handoff(state, tools, reason)
    return f"{say(state.lang, problem)} {state.last_question or say(state.lang, 'how_help')}"


class OfflineBrain:
    """Keyword NLU plus a small dialogue state machine. No network, no model."""

    def respond(self, text: str, lang: str, state: CallState, tools: ToolBox) -> BrainReply:
        nlu = parse(text)
        state.last_user = text
        if nlu.intent in TASKS:
            state.intents.append(nlu.intent)
        fails, asked = state.fails, state.asked
        reply = self._step(nlu, state, tools)
        if state.fails == fails and not state.ended:
            stuck = state.awaiting == "info" and state.asked == asked and asked in DETAIL_QUESTIONS
            if stuck:  # the caller answered, but the same detail is still missing: probably misheard
                reply = self._fail(state, tools)
            else:
                state.fails = 0
        # Token counts are ESTIMATES (characters / 4). The offline brain uses no tokens at all.
        return BrainReply(reply, nlu.intent, math.ceil(len(text) / 4), math.ceil(len(reply) / 4), True)

    def _step(self, nlu, st: CallState, tools: ToolBox) -> str:
        if nlu.angry:
            return do_handoff(st, tools, "anger")
        if nlu.intent == "human_handoff":
            return do_handoff(st, tools, "explicit_request")
        if nlu.oos_topic:
            return do_handoff(st, tools, "out_of_scope")
        for key in ("account_id", "area", "day", "period"):
            if nlu.slots.get(key):
                setattr(st, key, nlu.slots[key])
        new_task = nlu.intent in TASKS
        yes = nlu.affirm and not nlu.deny
        no = nlu.deny and not new_task
        progressed = new_task or (bool(nlu.slots) and st.task is not None)
        if st.awaiting == "confirm_booking" and not new_task:
            if yes:
                return self._book(st, tools, confirmed=True)
            if no:
                st.task = st.day = st.period = None
                return self._ask(st, "booking_cancelled", "anything_else")
        elif st.awaiting == "offer_booking" and not new_task:
            if yes:
                st.task, progressed = "book_technician", True
            elif no:
                return self._ask(st, "anything_else", "anything_else")
        elif st.task is None and not new_task:
            if nlu.intent == "goodbye" or (no and st.awaiting == "anything_else"):
                st.ended = True
                return say(st.lang, "goodbye")
            if nlu.intent in ("greeting", "affirm"):
                return say(st.lang, "greeting" if nlu.intent == "greeting" else "how_help")
        if nlu.intent == "goodbye" and not progressed:
            st.ended = True
            return say(st.lang, "goodbye")
        if new_task:
            st.task = nlu.intent
        if st.task is None or not progressed:
            return self._fail(st, tools)
        return getattr(self, "_" + st.task)(st, tools, nlu.slots.get("pin"))

    def _ask(self, st: CallState, key: str, awaiting: str, **kw) -> str:
        st.awaiting, st.asked, st.last_question = awaiting, key, say(st.lang, key, **kw)
        return st.last_question

    def _fail(self, st: CallState, tools: ToolBox) -> str:
        return ask_again(st, tools, "not_understood", "repeated_misunderstanding")

    def _done(self, st: CallState, key: str, **kw) -> str:
        st.task, st.resolved = None, True
        reply = self._ask(st, key, "anything_else", **kw)
        st.last_question = say(st.lang, "anything_else")  # if asked again, do not read the whole answer twice
        return reply

    def _bad_account(self, st: CallState, tools: ToolBox) -> str:
        st.account_id = None
        self._ask(st, "ask_account", "info")
        st.fails += 1
        if st.fails >= MAX_FAILS:
            return do_handoff(st, tools, "repeated_misunderstanding")
        return say(st.lang, "account_not_found")

    def _check_outage(self, st: CallState, tools: ToolBox, pin=None) -> str:
        if not (st.area or st.account_id):
            return self._ask(st, "ask_area_or_account", "info")
        args = {"area": st.area} if st.area else {"account_id": st.account_id}
        res = tools.call("check_outage", **args)
        if not res["ok"]:
            return self._bad_account(st, tools)
        st.area = res["area"]
        if res["outage"]:
            return self._done(st, "outage_active", area=st.area, eta=res["eta_hours"],
                              cause=TEMPLATES[st.lang]["cause"][res["cause"]])
        st.task, st.resolved = None, True
        return self._ask(st, "no_outage_offer", "offer_booking", area=st.area)

    def _explain_bill(self, st: CallState, tools: ToolBox, pin=None) -> str:
        if not st.account_id:
            return self._ask(st, "ask_account", "info")
        if st.account_id not in tools.verified:
            if not pin:
                return self._ask(st, "ask_pin", "info")
            res = tools.call("verify_account", account_id=st.account_id, pin=pin)
            if res.get("error") == "account_not_found":
                return self._bad_account(st, tools)
            if res.get("error") == "account_locked":
                return do_handoff(st, tools, "verification_failed")
            if not res["ok"]:
                st.pin_fails += 1
                if st.pin_fails >= 2:
                    return do_handoff(st, tools, "verification_failed")
                return self._ask(st, "pin_wrong", "info")
        res = tools.call("explain_bill", account_id=st.account_id)
        if not res["ok"]:
            return self._bad_account(st, tools)
        return self._done(st, "bill", amount=f"{res['amount']:.2f}", prev=f"{res['prev_amount']:.2f}",
                          due=res["due_day"], reason=TEMPLATES[st.lang]["reason"][res["reason"]])

    def _options(self, st: CallState, tools: ToolBox) -> str | None:
        res = tools.call("list_slots", account_id=st.account_id)
        if not res["ok"] or not res["open"]:
            return None
        return ", ".join("{day} {period}".format(**slot_words(st.lang, s)) for s in res["open"][:3])

    def _book_technician(self, st: CallState, tools: ToolBox, pin=None) -> str:
        if not st.account_id:
            return self._ask(st, "ask_account", "info")
        if not (st.day and st.period):
            options = self._options(st, tools)
            if options is None:
                return self._bad_account(st, tools)
            return self._ask(st, "ask_slot", "info", options=options)
        return self._book(st, tools, confirmed=False)

    def _book(self, st: CallState, tools: ToolBox, confirmed: bool) -> str:
        slot = f"{st.day}-{st.period}"
        res = tools.call("book_technician", account_id=st.account_id, slot=slot, confirmed=confirmed)
        if res.get("status") == "needs_confirmation":
            st.task = "book_technician"
            return self._ask(st, "confirm_booking", "confirm_booking", account=" ".join(st.account_id),
                             **slot_words(st.lang, slot))
        if res.get("status") == "booked":
            st.booked = True
            return self._done(st, "booked", ref=res["ref"], **slot_words(st.lang, slot))
        if res.get("error") == "already_booked":
            return self._done(st, "already_booked", **slot_words(st.lang, res["slot"]))
        if res.get("error") == "slot_taken":
            st.day = st.period = None
            options = self._options(st, tools)
            if options is None:
                return do_handoff(st, tools, "no_slots")
            st.task = "book_technician"
            return self._ask(st, "slot_taken", "info", options=options)
        return self._bad_account(st, tools)
