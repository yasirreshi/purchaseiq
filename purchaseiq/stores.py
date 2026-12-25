"""The six stores: how to search them, and how to recognise their pages."""
from dataclasses import dataclass
from typing import Callable
from urllib.parse import quote, urlsplit
import re


@dataclass(frozen=True)
class Store:
    name: str
    domain: str
    product_path: str  # part of the address of every product page
    search: Callable[[str], str]


STORES = {
    "amazon": Store("Amazon", "amazon.in", "/dp/", lambda q: f"https://www.amazon.in/s?k={quote(q)}"),
    "flipkart": Store("Flipkart", "flipkart.com", "/p/itm", lambda q: f"https://www.flipkart.com/search?q={quote(q)}"),
    "vijaysales": Store("Vijay Sales", "vijaysales.com", "/p/", lambda q: f"https://www.vijaysales.com/search-listing?q={quote(q)}"),
    "tatacliq": Store("Tata CLiQ", "tatacliq.com", "/p-mp", lambda q: f"https://www.tatacliq.com/search/?searchCategory=all&text={quote(q)}"),
    "myntra": Store("Myntra", "myntra.com", "/buy", lambda q: f"https://www.myntra.com/{re.sub(r'[^A-Za-z0-9_]+', '-', q)}?rawQuery={quote(q)}"),
    "nykaafashion": Store("Nykaa Fashion", "nykaafashion.com", "/p/", lambda q: f"https://www.nykaafashion.com/catalogsearch/result/?q={quote(q)}"),
}

# The stores that are worth searching for a kind of product.
ELECTRONICS_STORES = ["amazon", "flipkart", "vijaysales", "tatacliq"]
FASHION_STORES = ["myntra", "nykaafashion", "flipkart", "amazon", "tatacliq"]


def store_key(url: str) -> str | None:
    """'https://www.amazon.in/dp/…' -> 'amazon'. None for any other website."""
    host = urlsplit(url).hostname or ""
    return next((key for key, s in STORES.items() if host == s.domain or host.endswith("." + s.domain)), None)
