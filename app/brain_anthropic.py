"""LLM brain using the `anthropic` SDK with tool use.

UNTESTED against the real API: the build environment had no ANTHROPIC_API_KEY. The tool loop
is covered by one unit test with a fake client. Prompt quality, latency and cost are unverified.
Select with BRAIN=anthropic after `pip install anthropic==2.25.0`. Reads ANTHROPIC_API_KEY and MODEL (default claude-haiku-5-5).
"""
import os

from .brain import BrainReply, CallState
from .db import AREAS, SLOT_KEYS
from .tools import HANDOFF_REASONS, ToolBox

_ACCT = {"type": "string", "description": "Five digit account number"}


def _tool(name, desc, props, required):
    return {"name": name, "description": desc,
            "input_schema": {"type": "object", "properties": props, "required": required}}


TOOLS = [
    _tool("check_outage", "Check for a known outage by area or by account.",
          {"area": {"type": "string", "enum": list(AREAS)}, "account_id": _ACCT}, []),
    _tool("verify_account", "Verify the caller with their four digit PIN. Required before explain_bill.",
          {"account_id": _ACCT, "pin": {"type": "string"}}, ["account_id", "pin"]),
    _tool("explain_bill", "Read the current bill. Fails unless the account is verified.",
          {"account_id": _ACCT}, ["account_id"]),
    _tool("list_slots", "List open technician slots for the account's area.", {"account_id": _ACCT}, ["account_id"]),
    _tool("book_technician", "Book a technician. Call first with confirmed=false, ask the caller to "
          "confirm, then call again with confirmed=true in the next turn.",
          {"account_id": _ACCT, "slot": {"type": "string", "enum": list(SLOT_KEYS)},
           "confirmed": {"type": "boolean"}}, ["account_id", "slot"]),
    _tool("handoff_to_human", "Transfer the call to a human agent.",
          {"reason": {"type": "string", "enum": list(HANDOFF_REASONS)}}, ["reason"]),
]
SYSTEM = (
    "You are the phone support agent for Corvanet, a broadband provider. Reply in the caller's "
    "language (code: {lang}; for hi, write Devanagari). Keep replies under 40 words because they are "
    "spoken aloud. You can only check outages, explain a bill after PIN verification, and book a "
    "technician. Never state bill details before verify_account succeeds. Never book without the "
    "caller saying yes. For anger, a request for a person, or anything else, call handoff_to_human.")


class AnthropicBrain:
    def __init__(self, client=None, model: str | None = None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
        self.client = client
        self.model = model or os.environ.get("MODEL", "claude-haiku-5-5")
        self.history: dict[int, list] = {}  # message history per call, keyed by id(state)

    def respond(self, text: str, lang: str, state: CallState, tools: ToolBox) -> BrainReply:
        messages = self.history.setdefault(id(state), [])
        messages.append({"role": "user", "content": text})
        state.last_user = text
        tok_in = tok_out = 0
        for _ in range(6):  # hard cap on tool rounds per turn
            resp = self.client.messages.create(model=self.model, max_tokens=400, tools=TOOLS,
                                               system=SYSTEM.format(lang=lang), messages=messages)
            tok_in += resp.usage.input_tokens
            tok_out += resp.usage.output_tokens
            messages.append({"role": "assistant", "content": resp.content})
            uses = [b for b in resp.content if b.type == "tool_use"]
            if not uses:
                break
            results = []
            for use in uses:
                result = tools.call(use.name, **use.input)
                self._track(state, use.name, use.input, result)
                results.append({"type": "tool_result", "tool_use_id": use.id, "content": str(result)})
            messages.append({"role": "user", "content": results})
        reply = " ".join(b.text for b in resp.content if b.type == "text").strip()
        return BrainReply(reply, state.intents[-1] if state.intents else "llm", tok_in, tok_out, False)

    @staticmethod
    def _track(state: CallState, name: str, args: dict, result: dict) -> None:
        """Mirror tool outcomes into CallState so summaries and outcomes work for both brains."""
        if name in ("check_outage", "explain_bill", "book_technician"):
            state.intents.append(name)
        state.account_id = args.get("account_id", state.account_id)
        if not result.get("ok"):
            return
        if name in ("check_outage", "explain_bill"):
            state.resolved = True
        elif result.get("status") == "booked":
            state.booked = True
        elif name == "handoff_to_human":
            state.handoff_reason, state.ended = args["reason"], True
