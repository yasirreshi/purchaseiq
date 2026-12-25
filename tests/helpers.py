"""Stand-ins for the two things that are not Python: the browser and the LLM."""
import copy
import time

from purchaseiq.listings import Context, Listing, register
from purchaseiq.llm import LLMReply, ToolCall


class FakeBrowser:
    """Answers like the extension would. `pages`: address -> what page.js read there."""

    def __init__(self, pages=None, own_tab=None, results=None):
        self.pages, self.own_tab, self.results = pages or {}, own_tab, results or {}
        self.opened, self.saved = [], {}

    async def read_product(self, url):
        self.opened.append(url)
        page = self.pages.get(url)
        return page and {"url": url, "title": "Sony WH-1000XM5 Headphones", "read_at": time.time(), **page}

    async def read_results(self, url, product_path):
        self.opened.append(url)
        found = next((rows for part, rows in self.results.items() if part in url), [])
        return found if isinstance(found, dict) else {"results": copy.deepcopy(found), "blocked": False}

    async def read_own_tab(self):
        return {"read_at": time.time(), **self.own_tab}

    async def reload_own_tab(self):
        return {"read_at": time.time(), **self.own_tab}

    async def track(self, listing, target):
        self.saved[listing["url"]] = {**listing, "target": target, "history": [{"at": time.time(), "price": listing["price"]}]}
        return self.saved[listing["url"]]

    async def tracked(self):
        return self.saved

    async def photo(self, url):
        return None


def context(**options) -> Context:
    return Context(browser=FakeBrowser(**options))


def add(c: Context, prefix: str, store: str, **page) -> Listing:
    """A listing the agent already found. Fields that only tools set can be given too."""
    listing = register(prefix, store, page, c)
    return listing.update(page)


def sony(**options) -> Context:
    """A context that already searched all stores for one pair of headphones."""
    c = context(**options)
    add(c, "amazon", "Amazon", url="https://www.amazon.in/dp/B000000001", title="Sony WH-1000XM5 Black", price=23499, rating=4.4, rating_count=17618, reviews_tried=True)
    add(c, "flipkart", "Flipkart", url="https://www.flipkart.com/p/itm1", title="SONY WH1000XM5", price=24499)
    c.models.append("WH-1000XM5")
    c.searched["WH-1000XM5"] = ["amazon", "flipkart", "vijaysales", "tatacliq"]
    return c


def says(text: str = "", *calls: ToolCall) -> LLMReply:
    parts = ([{"text": text}] if text else []) + [{"function_call": {"name": c.name, "args": c.args}} for c in calls]
    return LLMReply(content={"role": "model", "parts": parts}, text=text, tool_calls=list(calls), tokens={"input": 100, "cached": 0, "output": 10})


def call(name: str, id: str | None = None, **args) -> ToolCall:
    return ToolCall(name, args, id)


class ScriptedLLM:
    """Replies with its script in order, and keeps a copy of what each query contained."""

    def __init__(self, *replies):
        self.replies, self.queries = replies, []

    async def __call__(self, history):
        self.queries.append(copy.deepcopy(history))
        return self.replies[min(len(self.queries), len(self.replies)) - 1]
