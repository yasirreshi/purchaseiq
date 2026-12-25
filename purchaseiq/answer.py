"""Checks the final answer of the LLM against the evidence, before the user sees it.

The LLM explains the decision in its own words, so this looks for the ways in which such words go wrong: an amount that
no tool returned, another verdict or store than the decision, and praise that nothing supports.
"""
import json
import re

from .match import rx

SAYS = {  # words that an answer with this verdict must contain at least once
    "AVOID": rx(r"avoid|(don'?t|do not|not) (buy|recommend)|not worth|skip|stay away|misleading"),
    "WAIT": rx(r"wait|hold off|not (buy )?(yet|now)|later|out of stock|budget|(not|un)\s?available"),
    "INSUFFICIENT EVIDENCE": rx(r"insufficient|not enough|no other store|not proven|unproven|could ?n[o']t|cannot|can'?t|missing"),
}
QUALITY = rx(r"\b(comfort(able|y)?|durab(le|ility)|sturdy|robust|well[- ](made|built)|long[- ]lasting|(high|top|great|excellent|superior|premium)[- ]quality|premium|genuine|authentic)\b")
TRUST = rx(r"\b(reliable|trusted|trustworthy|reputable|dependable|safe|legitimate|established|well[- ]known|renowned|verified)\s+(?:\w+\s+){0,2}?(seller|store|retailer|shop|source|platform|dealer)\b")
OPINION = rx(r"\b(buyers?|reviews?|reviewers?|customers?|users?|owners?)\b")
DENIED = rx(r"\b(not|no|never|unknown|cannot|unverified|whether)\b|n't\b")


def objection_to(answer: str, history: list[dict], context, may_be_incomplete=False) -> str | None:
    """What is wrong with a final answer, or None. `may_be_incomplete`: there is no time left for more checks, so the answer only has to say so."""
    if context.next_step and not may_be_incomplete:
        return f"Evidence is still missing. {context.next_step}"
    results = " ".join(json.dumps(p["function_response"]["response"], ensure_ascii=False) for p in user_parts(history) if "function_response" in p)
    questions = " ".join(p["text"] for p in user_parts(history) if "text" in p)
    return unknown_amounts(answer, f"{results} {questions}") or other_verdict(answer, context.decision) or other_store(answer, context) or unsupported_praise(answer, results)


def user_parts(history):
    return [p for message in history if message["role"] == "user" for p in message["parts"]]


def unknown_amounts(answer: str, evidence: str) -> str | None:
    known = set(re.findall(r"\d+", re.sub(r"(\d),(?=\d)", r"\1", evidence)))
    unknown = [amount.rstrip(",") for amount, number in re.findall(r"(₹\s?(\d[\d,]*))", answer) if number.replace(",", "") not in known]
    if not unknown:
        return None
    return f"{' and '.join(unknown)} {'are' if len(unknown) > 1 else 'is'} not in any tool result. Answer again with amounts copied from the results, or call a tool that works it out."


def other_verdict(answer: str, decision: dict | None) -> str | None:
    words = SAYS.get(decision["verdict"]) if decision else None
    if not words or words.search(answer):
        return None
    return f"The decision is {decision['verdict']}, but your answer does not say so. Reason: {decision['because']} Say this in the first sentence."


def other_store(answer: str, context) -> str | None:
    """The decision says where to buy, so the first store that the answer names has to be that one. The store of the open page may come first."""
    decision = context.decision
    if not decision or decision["verdict"] not in ("BUY", "BUY ELSEWHERE"):
        return None
    here = next((l.store for l in context.listings.values() if l.own_tab), None)
    text = answer.lower()
    named = sorted({l.store for l in context.listings.values() if l.store.lower() in text and (l.store == decision["store"] or l.store != here)}, key=lambda s: text.index(s.lower()))
    if named and named[0] == decision["store"]:
        return None
    return f"The decision is to buy at {decision['store']}, but your answer {f'names {named[0]} first' if named else 'does not name that store'}. Name {decision['store']} in the first sentence, and do not send the user to another store."


def unsupported_praise(answer: str, results: str) -> str | None:
    """"Comfortable" is fine if buyers wrote it and the answer says so. "A reliable seller" is never something that a page can prove."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n", answer):
        if DENIED.search(sentence):
            continue
        if found := TRUST.search(sentence):
            return f'No tool can prove "{found[0]}". Give the fact instead, for example the seller\'s rating or the return policy.'
        found = QUALITY.search(sentence)
        if found and not re.search(re.escape(found[0]), results, re.I):
            return f'Nothing that was read supports "{found[0]}". Leave it out, or name a fact from the results.'
        if found and not OPINION.search(sentence):
            return f'"{found[0]}" is an opinion from the reviews. Say that buyers write it, or leave it out.'
    return None
