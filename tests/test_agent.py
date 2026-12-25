"""The loop and the check of the final answer, with a scripted model instead of a real LLM."""
import asyncio

import pytest
from helpers import ScriptedLLM, add, call, context, says, sony

from purchaseiq.agent import MAX_QUERIES, run_agent, system_prompt
from purchaseiq.answer import objection_to
from purchaseiq.log import to_markdown


def shop():
    """A context that already knows one listing."""
    c = context()
    add(c, "shop", "Test Shop", url="https://shop.example/p/1", title="Phone X1", price=1000)
    return c


async def run(llm, c, question="Should I buy it?", history=None):
    events = []

    async def on_event(event):
        events.append(event)

    answer = await run_agent(question, history if history is not None else [], llm, c, on_event=on_event)
    return answer, events


async def test_loops_until_there_is_an_answer_and_every_query_carries_all_past_interaction():
    llm = ScriptedLLM(
        says("I will work out the cost.", call("calculate_cost", id="a1", listing_id="shop-1", delivery_fee=50)),
        says("", call("calculate_cost", listing_id="shop-1")),
        says("Buy it."),
    )
    history = []
    answer, events = await run(llm, shop(), history=history)
    assert answer == "Buy it."
    assert [len(q) for q in llm.queries] == [1, 3, 5]
    assert llm.queries[2][:3] == llm.queries[1]  # nothing is lost or rewritten
    result = llm.queries[1][2]["parts"][0]["function_response"]
    assert (result["id"], result["response"]["everyone_pays"]) == ("a1", 1050)
    assert [e["type"] for e in events] == [
        "question", "query", "response", "reason", "tool_call", "tool_result",
        "query", "response", "tool_call", "tool_result", "query", "response", "answer"]
    log = to_markdown(events, "test-model")
    assert all(part in log for part in ("## Query 3", "**Tool call:** `calculate_cost`", "Tokens: 100 in, 10 out.", "**Final answer:**"))

    follow_up = ScriptedLLM(says("It is a phone."))
    await run(follow_up, shop(), "What is it?", history)
    assert len(follow_up.queries[0]) == 7  # the next question carries the first one too


async def test_a_bad_tool_call_goes_back_as_an_error_and_the_loop_continues():
    llm = ScriptedLLM(says("", call("read_reviews", listing_id="amazon-9")), says("Done."))
    await run(llm, context())
    assert 'Unknown listing_id "amazon-9"' in llm.queries[1][2]["parts"][0]["function_response"]["response"]["error"]


async def test_tools_of_one_turn_run_together_and_their_results_keep_the_order():
    llm = ScriptedLLM(says("", call("calculate_cost", listing_id="shop-1"), call("read_reviews", listing_id="x")), says("Done."))
    await run(llm, shop())
    assert [p["function_response"]["name"] for p in llm.queries[1][2]["parts"]] == ["calculate_cost", "read_reviews"]


async def test_an_answer_is_sent_back_while_evidence_is_missing_or_an_amount_is_made_up():
    llm = ScriptedLLM(
        says("", call("rank_options", listing_ids=["shop-1"], priority="price")),
        says("Buy it."),  # the seller was never checked
        says("You pay ₹1,100 in total."),  # a second objection
        says("Whatever."),  # after two objections, the answer is accepted as it is
    )
    answer, events = await run(llm, shop())
    checks = [e["text"] for e in events if e["type"] == "check"]
    assert answer == "Whatever." and len(checks) == 2
    assert checks[0].startswith("Evidence is still missing.")
    assert llm.queries[-1][-1]["parts"][0]["text"].startswith("Do not answer yet.")


def objection(answer, c=None, *results):
    history = [{"role": "user", "parts": [{"text": "Is it below ₹900?"}]}, *({"role": "user", "parts": [{"function_response": {"name": "t", "response": r}}]} for r in results)]
    return objection_to(answer, history, c or context())


async def test_the_llm_is_told_to_finish_when_few_queries_are_left():
    look = says("", call("calculate_cost", listing_id="shop-1"))
    c = shop()
    c.next_step = "Call test_deal."
    llm = ScriptedLLM(*[look] * (MAX_QUERIES - 2), says("Not everything could be checked. It costs ₹1,000."))
    answer, events = await run(llm, c)
    assert answer.startswith("Not everything") and len(llm.queries) == MAX_QUERIES - 1  # accepted, although a check is missing
    told = [any("Give the final answer now" in p.get("text", "") for p in query[-1]["parts"]) for query in llm.queries]
    assert told == [False] * (MAX_QUERIES - 2) + [True]
    assert [e["type"] for e in events].count("note") == 1 and "**Note to the LLM:** Only a few queries are left." in to_markdown(events, "test")


def test_amounts_have_to_come_from_a_tool_or_the_user():
    assert objection("It costs ₹1,05,000, not ₹900.", None, {"price": 105000}) is None
    assert objection("It costs ₹1,100.", None, {"price": 1050}).startswith("₹1,100 is not in any tool result.")


def decided(verdict, store="Amazon"):
    c = sony()
    c.decision = {"verdict": verdict, "store": store, "because": "The countdown restarted."}
    return c


def test_the_answer_cannot_contradict_the_decision():
    assert "The decision is AVOID, but your answer does not say so. Reason: The countdown restarted." in objection("A great deal, go for it.", decided("AVOID"))
    assert objection("Do not buy it here: the countdown restarted.", decided("AVOID")) is None
    assert objection("I would wait, it was cheaper last week.", decided("WAIT")) is None
    assert objection("There is not enough evidence.", decided("INSUFFICIENT EVIDENCE")) is None
    assert "your answer names Flipkart first" in objection("Buy it at Flipkart, not Amazon.", decided("BUY ELSEWHERE"))
    assert objection("Buy it at Amazon instead of Flipkart.", decided("BUY ELSEWHERE")) is None


def test_praise_needs_support():
    review = {"reviews": [{"text": "Very comfortable for long flights"}]}
    assert 'No tool can prove "reliable seller"' in objection("It comes from a reliable seller.", None, {"seller_rating": 4.6})
    assert "established retailer" in objection("It is cheaper there and sold by an established retailer.", None, {"website_age_years": 21})
    assert 'Nothing that was read supports "durable"' in objection("They are durable.", None, review)
    assert '"comfortable" is an opinion from the reviews' in objection("They are comfortable.", None, review)
    assert objection("Buyers find them comfortable.", None, review) is None
    assert objection("It could not be checked whether this is a trusted seller.", None, review) is None


async def test_an_empty_reply_is_reported_to_the_model():
    llm = ScriptedLLM(says(""), says("Here is the answer."))
    answer, _ = await run(llm, context())
    assert answer == "Here is the answer."
    assert "Your last reply was empty" in llm.queries[1][-1]["parts"][0]["text"]


async def test_a_run_that_fails_or_is_stopped_leaves_the_history_valid():
    history = [{"role": "user", "parts": [{"text": "earlier"}]}]
    with pytest.raises(RuntimeError, match=f"Stopped after {MAX_QUERIES}"):
        await run(ScriptedLLM(says("", call("calculate_cost", listing_id="shop-1"))), shop(), history=history)
    assert len(history) == 1

    async def hangs(history):
        await asyncio.sleep(60)

    task = asyncio.create_task(run(hangs, shop(), history=history))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(history) == 1


def test_the_prompt_contains_the_preferences():
    prompt = system_prompt({"budget": 20000, "priority": "quality", "brands": "Sony", "cards": "HDFC", "sizes": {"tops": "M", "shoes": ""}})
    assert "a budget of ₹20000; quality matters most; preferred brands: Sony; has cards of: HDFC; size for tops: M." in prompt
    assert "preferences: none." in system_prompt({})
