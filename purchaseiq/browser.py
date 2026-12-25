"""Python has no hands in the browser. It asks the extension to open and read pages, and waits for the answer.

Each request has a number, so several can run at the same time over the one connection:
    Python -> extension   {"type": "browser", "id": 7, "action": "read_page", "url": …}
    extension -> Python   {"type": "browser_result", "id": 7, "ok": true, "value": …}
"""
import asyncio
import base64
from typing import Awaitable, Callable

import numpy as np

MAX_TABS = 4  # open at the same time
PATIENCE = 45  # seconds for one page; the extension itself gives up after 18


class BrowserError(Exception):
    """The extension could not do it."""


class Browser:
    def __init__(self, send: Callable[[dict], Awaitable[None]]):
        self._send = send
        self._waiting: dict[int, asyncio.Future] = {}
        self._count = 0
        self._tabs = asyncio.Semaphore(MAX_TABS)
        self._photos: dict[str, asyncio.Task] = {}

    async def ask(self, action: str, **details):
        self._count += 1
        id = self._count
        self._waiting[id] = asyncio.get_running_loop().create_future()
        try:
            await self._send({"type": "browser", "id": id, "action": action, **details})
            return await asyncio.wait_for(self._waiting[id], PATIENCE)
        except TimeoutError:
            raise BrowserError("The browser did not answer in time.") from None
        finally:
            del self._waiting[id]

    def answered(self, message: dict) -> None:
        """Called by server.py when an answer of the extension arrives."""
        future = self._waiting.get(message["id"])
        if future and not future.done():
            if message["ok"]:
                future.set_result(message.get("value"))
            else:
                future.set_exception(BrowserError(message.get("error") or "The browser could not do that."))

    # ---------- What the extension can do ----------

    async def read_product(self, url: str) -> dict | None:
        async with self._tabs:
            return as_page(await self.ask("read_page", url=url, what="product"))

    async def read_results(self, url: str, product_path: str) -> dict | None:
        async with self._tabs:
            return as_page(await self.ask("read_page", url=url, what="results", path=product_path))

    async def read_own_tab(self) -> dict:
        return as_page(await self.ask("read_own_tab"))

    async def reload_own_tab(self) -> dict | None:
        return as_page(await self.ask("reload_own_tab"))

    async def track(self, listing: dict, target: float) -> dict:
        return await self.ask("track", listing=listing, target=target)

    async def tracked(self) -> dict:
        """The tracked prices, by address."""
        tracked = await self.ask("tracked")
        return {url: {**item, "history": [{**h, "at": h["at"] / 1000} for h in item["history"]]} for url, item in tracked.items()}

    async def photo(self, url: str | None) -> np.ndarray | None:
        """A small copy of a photo as rows x columns x 3 colours. Each photo is loaded once; a failure is tried again next time."""
        if not url:
            return None
        if url not in self._photos:
            self._photos[url] = asyncio.create_task(self._load_photo(url))
        pixels = await self._photos[url]
        if pixels is None:
            self._photos.pop(url, None)
        return pixels

    async def _load_photo(self, url: str) -> np.ndarray | None:
        try:
            photo = await self.ask("photo", url=url)
        except BrowserError:
            return None
        if not photo:
            return None
        rgba = np.frombuffer(base64.b64decode(photo["rgba"]), np.uint8).reshape(photo["height"], photo["width"], 4)
        return rgba[:, :, :3].astype(np.float64)


def as_page(page: dict | None) -> dict | None:
    """JavaScript counts time in milliseconds, Python in seconds."""
    if page and page.get("read_at"):
        page["read_at"] /= 1000
    return page
