"""One Gemini call, with Google's own Python SDK: the whole conversation goes in, the model's next message comes out."""
import asyncio
import os
import re
from dataclasses import dataclass, field

import httpx2
from google import genai
from google.genai import errors, types

DEFAULT_MODEL = "gemini-3.5-flash-lite"
TIME_LIMIT = 40  # seconds for one request
ATTEMPTS = 5


@dataclass
class ToolCall:
    name: str
    args: dict
    id: str | None = None


@dataclass
class LLMReply:
    content: dict | None  # the reply exactly as received: it goes back unchanged with the next query
    text: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens: dict = field(default_factory=dict)  # {input, cached, output}


class Gemini:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL):
        self.model = model
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=TIME_LIMIT * 1000,
            base_url=os.getenv("GEMINI_BASE_URL"),  # only for the tests, which use a fake Gemini
        ))

    async def __call__(self, history: list[dict], system: str, tools: dict, on_wait=lambda seconds: None) -> LLMReply:
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.parameters) for t in tools.values()
            ])] if tools else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),  # our own loop runs the tools
            thinking_config=types.ThinkingConfig(include_thoughts=True, thinking_level="MEDIUM"),
        )
        for attempt in range(1, ATTEMPTS + 1):
            try:
                return read_reply(await self._client.aio.models.generate_content(model=self.model, contents=history, config=config))
            except (errors.APIError, httpx2.TransportError) as e:
                seconds = wait_before_retry(e, attempt)
                if seconds is None:
                    raise RuntimeError(f"Gemini: {explain(e)}") from None
                on_wait(seconds)
                await asyncio.sleep(seconds)


def read_reply(response) -> LLMReply:
    content = response.candidates[0].content if response.candidates else None
    parts = (content and content.parts) or []
    usage = response.usage_metadata

    def join(thought):
        return "".join(p.text for p in parts if p.text and bool(p.thought) == thought).strip()

    return LLMReply(
        content=content.model_dump(exclude_none=True) if content else None,
        text=join(False),
        thinking=join(True),
        tool_calls=[ToolCall(p.function_call.name, p.function_call.args or {}, p.function_call.id) for p in parts if p.function_call],
        tokens={
            "input": usage.prompt_token_count or 0,
            "cached": usage.cached_content_token_count or 0,  # Gemini recognised the start of the conversation and charges less for it
            "output": (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
        } if usage else {},
    )


def used_up(e) -> bool:
    """The free limit of the day, not of the minute: waiting a few seconds does not help."""
    return getattr(e, "code", None) == 429 and "perday" in re.sub(r"[\s_-]", "", str(e)).lower()


def wait_before_retry(e, attempt: int) -> int | None:
    """Seconds to wait, or None if another try cannot help."""
    code = getattr(e, "code", None) or 0  # 0: no answer in time, or no connection
    if attempt == ATTEMPTS or used_up(e) or not (code in (0, 429) or code >= 500):
        return None
    hint = re.search(r"retry in ([\d.]+)s", str(e), re.I)  # Gemini says how long to wait after too many calls in a minute
    return int(float(hint[1])) + 2 if hint else attempt * 3


def explain(e) -> str:
    if used_up(e):
        return "the free limit for today is used up for this model. It starts again at midnight Pacific time. Another model has its own limit: set GEMINI_MODEL in the .env file."
    if isinstance(e, httpx2.TimeoutException):
        return "no answer in time."
    return getattr(e, "message", None) or str(e) or type(e).__name__
