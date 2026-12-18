"""The Anthropic brain was never run against the real API. This test drives its tool loop with a fake client."""
from types import SimpleNamespace as NS

from app.brain import CallState
from app.brain_anthropic import TOOLS, AnthropicBrain


class FakeClient:
    def __init__(self, scripted):
        self.scripted, self.requests = list(scripted), []
        self.messages = NS(create=self._create)

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        return NS(content=self.scripted.pop(0), usage=NS(input_tokens=100, output_tokens=20))


def test_tool_loop_with_fake_client(tools):
    client = FakeClient([
        [NS(type="tool_use", id="t1", name="explain_bill", input={"account_id": "10002"})],
        [NS(type="tool_use", id="t2", name="check_outage", input={"area": "Northgate"})],
        [NS(type="text", text="There is an outage in Northgate.")]])
    brain, state = AnthropicBrain(client=client, model="fake-model"), CallState()
    reply = brain.respond("is Northgate down, and what is my bill?", "en", state, tools)
    assert reply.text == "There is an outage in Northgate."
    assert (reply.tokens_in, reply.tokens_out, reply.tokens_estimated) == (300, 60, False)
    assert tools.log[0]["result"]["error"] == "not_verified"  # the ToolBox guard also binds the LLM brain
    assert "not_verified" in client.requests[0]["messages"][2]["content"][0]["content"]  # result fed back
    assert state.resolved and state.intents == ["explain_bill", "check_outage"]
    assert client.requests[0]["model"] == "fake-model" and len(client.requests) == 3
    assert {t["name"] for t in TOOLS} >= {"check_outage", "explain_bill", "book_technician", "handoff_to_human"}
