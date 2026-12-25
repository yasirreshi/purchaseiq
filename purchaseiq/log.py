"""Turns the events of a chat into the LLM log: Query 1, LLM response, tool call, tool result, Query 2 …"""
import json
from datetime import datetime, timezone


def to_markdown(events: list[dict], model: str) -> str:
    lines = [f"Model: {model}", f"Date: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", ""]

    def code(value):
        return ["```json", json.dumps(value, ensure_ascii=False, indent=2), "```", ""]

    for e in events:
        match e["type"]:
            case "question":
                lines += [f"# User: {e['text']}", ""]
            case "query":
                lines += [f"## Query {e['n']}", "", f"Sent to the LLM: the whole conversation so far ({e['messages']} {'message' if e['messages'] == 1 else 'messages'}).", ""]
            case "response":
                lines += [f"## LLM response {e['n']}", "", f"Tokens: {in_words(e['tokens'])}.", ""]
            case "thinking":
                lines += ["**Thinking** (summary from the model):", "", *(f"> {line}".rstrip() for line in e["text"].split("\n")), ""]
            case "reason":
                lines += [f"**Reason for the next step:** {e['text']}", ""]
            case "tool_call":
                lines += [f"**Tool call:** `{e['name']}`", "", *code(e["args"])]
            case "tool_result":
                lines += [f"**Tool result{'' if e['ok'] else ' (error)'}:** `{e['name']}`", "", *code(e["content"])]
            case "check":
                lines += [f"**Answer sent back to the LLM:** {e['text']}", ""]
            case "note":
                lines += [f"**Note to the LLM:** {e['text']}", ""]
            case "answer":
                lines += ["**Final answer:**", "", e["text"], ""]
            case "error":
                lines += [f"**Run stopped:** {e['text']}", ""]
    return "\n".join(lines)


def in_words(tokens: dict) -> str:
    if not tokens:
        return "not reported"
    cached = f" ({tokens['cached']:,} of them cached)" if tokens["cached"] else ""
    return f"{tokens['input']:,} in{cached}, {tokens['output']:,} out"
