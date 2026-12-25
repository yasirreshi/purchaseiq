"""The local server between the Chrome extension and the agent. One WebSocket connection is one chat.

From the panel:  start {question, plain, prefs}, stop, confirm_same {listing_id}, log, browser_result {id, ok, value}
To the panel:    hello {model, ready}, every step of the agent, card {decision, listings}, wait {seconds}, done, log {text}, browser {id, action, …}
"""
import asyncio
import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from .agent import plain_prompt, run_agent, system_prompt
from .browser import Browser
from .listings import Context, Listing
from .llm import DEFAULT_MODEL, Gemini
from .log import to_markdown
from .stores import store_key
from .tools import TOOLS, run_tool

ROOT = Path(__file__).parent.parent
RUNS = ROOT / "runs"  # the log of every chat; not in Git
load_dotenv(ROOT / ".env")

app = FastAPI(title="PurchaseIQ")
app.mount("/demo", StaticFiles(directory=ROOT / "demo", html=True))  # a shop with a fake countdown, to see the agent catch it


def model_name() -> str:
    return os.getenv("GEMINI_MODEL") or DEFAULT_MODEL


@app.get("/")
def status() -> dict:
    return {"app": "PurchaseIQ", "model": model_name(), "key_found": bool(os.getenv("GEMINI_API_KEY"))}


@app.websocket("/agent")
async def agent(socket: WebSocket) -> None:
    # Only a browser extension may connect. Otherwise any open website could use the agent and the key.
    if not (socket.headers.get("origin") or "").startswith("chrome-extension://"):
        return await socket.close(1008)
    await socket.accept()
    chat = Chat(socket)
    try:
        await chat.listen()
    except WebSocketDisconnect:
        chat.open = False
        chat.stop()


class Chat:
    def __init__(self, socket: WebSocket):
        self.socket = socket
        self.open = True
        self.history: list[dict] = []  # the conversation that the LLM sees
        self.events: list[dict] = []  # every step, for the log
        self.browser = Browser(self.send)
        self.context = Context(browser=self.browser)  # the listings the agent has found
        self.running: asyncio.Task | None = None
        self.log_file = RUNS / f"{datetime.now():%Y-%m-%d-%H%M%S}.md"

    async def send(self, message: dict) -> None:
        if self.open:
            await self.socket.send_json(message)

    async def listen(self) -> None:
        await self.send({"type": "hello", "model": model_name(), "ready": bool(os.getenv("GEMINI_API_KEY"))})
        while True:
            message = await self.socket.receive_json()
            match message["type"]:
                case "browser_result":
                    self.browser.answered(message)
                case "start" if not self.running:
                    self.running = asyncio.create_task(self.run(message))
                case "stop":
                    self.stop()
                case "confirm_same":
                    self.confirm_same(message["listing_id"])
                case "log":
                    await self.send({"type": "log", "text": to_markdown(self.events, model_name())})

    def stop(self) -> None:
        if self.running:
            self.running.cancel()

    async def run(self, message: dict) -> None:
        """One question: run the agent, and send each step to the panel as it happens."""
        try:
            await self.answer(message["question"], message.get("plain", False), message.get("prefs") or {})
        except asyncio.CancelledError:
            await self.step({"type": "error", "text": "Stopped by you."})
            await self.show_evidence_so_far()
        except Exception as e:
            await self.step({"type": "error", "text": str(e) or type(e).__name__})
            await self.show_evidence_so_far()
        finally:
            self.running = None
            await self.send({"type": "done"})

    async def answer(self, question: str, plain: bool, prefs: dict) -> None:
        gemini = Gemini(os.environ["GEMINI_API_KEY"], model_name())
        tools = {} if plain else TOOLS
        system = plain_prompt() if plain else system_prompt(prefs)
        self.context.prefs = prefs

        def on_wait(seconds):
            asyncio.create_task(self.send({"type": "wait", "seconds": seconds}))

        await run_agent(
            question,
            history=[] if plain else self.history,
            call_llm=lambda history: gemini(history, system, tools, on_wait),
            context=self.context,
            tools=tools,
            on_event=self.step,
        )

    async def step(self, event: dict) -> None:
        self.events.append(event)
        await self.send(event)
        if event["type"] == "tool_result" and event["ok"] and event["name"] == "rank_options":
            await self.show_card()
        if event["type"] in ("answer", "error"):
            self.save_log()

    def save_log(self) -> None:
        try:
            RUNS.mkdir(parents=True, exist_ok=True)
            self.log_file.write_text(to_markdown(self.events, model_name()), encoding="utf-8")
        except OSError as e:
            print(f"The log could not be saved: {e}")  # the answer is more important

    async def show_card(self) -> None:
        """The decision card. Everything in it comes from pages that were read and from plain code, not from the LLM."""
        await self.send({"type": "card", "decision": self.context.decision, "listings": {id: for_card(l) for id, l in self.context.listings.items()}})

    async def show_evidence_so_far(self) -> None:
        """If the run ends half-way, decide from what was already collected: that needs no LLM."""
        if self.open and len(self.context.listings) >= 2:
            ok, _ = await run_tool("rank_options", {"listing_ids": list(self.context.listings), "priority": "balanced"}, self.context)
            if ok:
                await self.show_card()

    def confirm_same(self, listing_id: str) -> None:
        """The user compared the photos of two articles that could not be proven to be the same."""
        listing = self.context.listings.get(listing_id)
        if listing and listing.looks_like:
            first = next(l for l in self.context.listings.values() if l.article == listing.looks_like)
            listing.update({"article": listing.looks_like, "first_seen": first.first_seen, "looks_like": None, "proof": ["confirmed by you"]})


def for_card(l: Listing) -> dict:
    return {"url": l.url, "store": l.store, "title": l.title, "price": l.price, "photo": l.photo, "first_seen": l.first_seen, "can_track": bool(store_key(l.url)), "read_at": (l.read_at or l.seen_at or 0) * 1000}
