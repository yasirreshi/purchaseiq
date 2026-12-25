"""The Gemini client: Google's real SDK against a fake server."""
import pytest
from fake_gemini import FakeGemini, call, thought

from purchaseiq import llm
from purchaseiq.llm import Gemini
from purchaseiq.tools import TOOLS

ASK = [{"role": "user", "parts": [{"text": "Should I buy this?"}]}]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    waited = []

    async def sleep(seconds):
        waited.append(seconds)

    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    return waited


def client(fake, monkeypatch):
    monkeypatch.setenv("GEMINI_BASE_URL", fake.url)
    return Gemini("test-key", "test-model")


async def test_a_reply_goes_back_unchanged_with_the_next_query(monkeypatch):
    parts = [thought("First I read the page."), {"text": "I will read it."}, call("read_product")]
    with FakeGemini(parts, [{"text": "Buy it."}]) as fake:
        gemini = client(fake, monkeypatch)
        reply = await gemini(ASK, "Be brief.", TOOLS)
        assert (reply.thinking, reply.text) == ("First I read the page.", "I will read it.")
        assert [(c.name, c.args) for c in reply.tool_calls] == [("read_product", {})]
        assert reply.tokens == {"input": 5000, "cached": 4000, "output": 100}

        result = {"role": "user", "parts": [{"function_response": {"name": "read_product", "response": {"price": 5}}}]}
        assert (await gemini([*ASK, reply.content, result], "Be brief.", TOOLS)).text == "Buy it."
    first, second = fake.requests
    assert "test-model:generateContent" in fake.path
    assert second["contents"][:1] == first["contents"]
    assert second["contents"][1] == {"role": "model", "parts": parts}  # Gemini 3 refuses calls without their signature
    assert second["contents"][2]["parts"][0]["functionResponse"]["response"] == {"price": 5}
    assert second["systemInstruction"]["parts"][0]["text"] == "Be brief."
    declared = second["tools"][0]["functionDeclarations"]
    assert [d["name"] for d in declared] == list(TOOLS)
    assert declared[0]["parameters_json_schema"] == TOOLS["read_product"].parameters


async def test_without_tools_none_are_declared(monkeypatch):
    with FakeGemini([{"text": "Hello."}]) as fake:
        await client(fake, monkeypatch)(ASK, "Be brief.", {})
    assert "tools" not in fake.requests[0]


async def test_a_busy_model_is_tried_again_after_the_time_it_asks_for(monkeypatch, no_waiting):
    told = []
    with FakeGemini((429, "Quota exceeded for requests per minute. Please retry in 7.4s."), (503, "Overloaded"), [{"text": "Hi."}]) as fake:
        reply = await client(fake, monkeypatch)(ASK, "", {}, told.append)
    assert reply.text == "Hi." and len(fake.requests) == 3
    assert told == no_waiting == [9, 6]


async def test_errors_that_waiting_cannot_fix_are_reported_at_once(monkeypatch, no_waiting):
    with FakeGemini((400, "API key not valid.")) as fake:
        with pytest.raises(RuntimeError, match="Gemini: API key not valid."):
            await client(fake, monkeypatch)(ASK, "", {})
        assert len(fake.requests) == 1
    with FakeGemini((429, "Quota exceeded for metric GenerateRequestsPerDayPerProjectPerModel-FreeTier. Please retry in 5s.")) as fake:
        with pytest.raises(RuntimeError, match="free limit for today is used up"):
            await client(fake, monkeypatch)(ASK, "", {})
    assert no_waiting == []


async def test_it_gives_up_after_five_attempts(monkeypatch):
    with FakeGemini((500, "Internal error")) as fake:
        with pytest.raises(RuntimeError, match="Internal error"):
            await client(fake, monkeypatch)(ASK, "", {})
    assert len(fake.requests) == 5
    monkeypatch.setattr(llm, "ATTEMPTS", 1)
    monkeypatch.setenv("GEMINI_BASE_URL", "http://127.0.0.1:9")  # nobody listens there
    with pytest.raises(RuntimeError, match="Gemini: "):
        await Gemini("test-key")(ASK, "", {})
