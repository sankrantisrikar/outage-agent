"""One call = one CallSession. turn() runs: audio -> STT -> language detection -> agent -> TTS -> audio."""
import asyncio
import os
import time

from . import metrics
from .brain import Brain, CallState, OfflineBrain, do_handoff, say
from .langdetect import detect
from .speech import SpeechToText, TextToSpeech
from .tools import ToolBox


def make_brain() -> Brain:
    """BRAIN=offline (default) | anthropic"""
    if os.environ.get("BRAIN", "offline") == "anthropic":
        from .brain_anthropic import AnthropicBrain
        return AnthropicBrain()
    return OfflineBrain()


class CallSession:
    def __init__(self, call_id: str, stt: SpeechToText, tts: TextToSpeech, brain: Brain, db_path: str,
                 agent_enabled=lambda: True):
        self.call_id, self.stt, self.tts, self.brain = call_id, stt, tts, brain
        self.agent_enabled = agent_enabled
        self.state = CallState()
        self.tools = ToolBox(db_path)
        self.turns: list[dict] = []
        self.usage = {"audio_in_s": 0.0, "audio_out_s": 0.0, "tokens_in": 0, "tokens_out": 0, "estimated": True}

    async def turn(self, audio: bytes) -> dict:
        ms = lambda start: (time.perf_counter() - start) * 1000
        t_total = time.perf_counter()
        self.tools.turn_no += 1
        t = time.perf_counter()
        text = (await self.stt.transcribe(audio, self.state.lang if self.turns else None)).text
        stt_ms = ms(t)

        t = time.perf_counter()
        det = detect(text, prior=self.state.lang if self.turns else None)
        if det["confident"] or not self.turns:
            self.state.lang = det["lang"]
        lang_ms = ms(t)

        t = time.perf_counter()
        if self.agent_enabled():
            reply = await asyncio.to_thread(self.brain.respond, text, self.state.lang, self.state, self.tools)
            reply_text, intent = reply.text, reply.intent
            self.usage["tokens_in"] += reply.tokens_in
            self.usage["tokens_out"] += reply.tokens_out
            self.usage["estimated"] = reply.tokens_estimated
        else:  # kill switch: no agent logic, every caller goes to a human
            self.state.last_user = text
            reply_text, intent = do_handoff(self.state, self.tools, "agent_disabled"), "none"
        agent_ms = ms(t)
        tool_ms = sum(c["ms"] for c in self.tools.log if c["turn"] == self.tools.turn_no)

        t = time.perf_counter()
        audio_out = await self.tts.synthesize(reply_text, self.state.lang)
        tts_ms = ms(t)

        self.usage["audio_in_s"] += metrics.audio_seconds(text)
        self.usage["audio_out_s"] += metrics.audio_seconds(reply_text)
        timings = {"stt_ms": stt_ms, "lang_detect_ms": lang_ms, "agent_ms": agent_ms, "tool_ms": tool_ms,
                   "tts_ms": tts_ms, "total_ms": ms(t_total)}
        record = {"turn": self.tools.turn_no, "user_text": text, "lang": self.state.lang, "script": det["script"],
                  "intent": intent, "reply_text": reply_text, "audio_out_bytes": len(audio_out),
                  "tools": [c["name"] for c in self.tools.log if c["turn"] == self.tools.turn_no],
                  "timings": timings, "ended": self.state.ended, "handoff": self.state.handoff_reason is not None,
                  "outcome": self.outcome()}
        if record["handoff"]:
            record["handoff_summary"] = self.summary()
        self.turns.append(record)
        return record

    def greeting(self, lang: str = "en") -> str:
        return say(lang, "greeting")

    def outcome(self) -> str:
        st = self.state
        if st.handoff_reason:
            return "handed_off"
        return "booked" if st.booked else "resolved" if st.resolved else "no_action"

    def summary(self) -> dict:
        """Call summary for the human agent. Always in English, built from state and the tool log."""
        st = self.state
        done = []
        for c in self.tools.log:
            if c["name"] != "handoff_to_human":
                res = c["result"]
                done.append(f"{c['name']}: {res.get('status') or ('ok' if res['ok'] else res['error'])}")
        open_issue = {"anger": "Caller is upset. Needs a person.",
                      "explicit_request": "Caller asked for a person.",
                      "out_of_scope": "Request is outside what the agent supports.",
                      "repeated_misunderstanding": "Agent failed to understand the caller twice.",
                      "verification_failed": "PIN check failed twice. Verify identity manually.",
                      "agent_disabled": "Agent is switched off. No automated handling was attempted.",
                      "no_slots": "No open technician slots in the caller's area."}.get(st.handoff_reason, "None")
        if st.handoff_reason and st.task:
            open_issue += f" Unfinished task: {st.task}."
        return {"call_id": self.call_id, "language": st.lang, "verified": bool(self.tools.verified),
                "account_id": st.account_id, "area": st.area,
                "intent": st.intents[-1] if st.intents else "unknown", "intents_seen": list(dict.fromkeys(st.intents)),
                "what_was_done": done, "outcome": self.outcome(), "handoff_reason": st.handoff_reason,
                "open_issue": open_issue, "last_caller_utterance": st.last_user, "turns": self.tools.turn_no}

    def cost(self) -> dict:
        u = self.usage
        return metrics.call_cost(u["audio_in_s"], u["audio_out_s"], u["tokens_in"], u["tokens_out"],
                                 len(self.tools.log), u["estimated"])
