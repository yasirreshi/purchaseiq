"""What the agent knows so far. All tools of one chat share one Context.

The LLM only passes listing ids around. Prices and scores are always taken from what was read on the page,
so the LLM cannot change or invent them.
"""
import asyncio
import re
import time
from dataclasses import dataclass, field, fields
from urllib.parse import parse_qs, urlsplit

from .browser import Browser, BrowserError
from .evidence import FRESH, age
from .match import condition, edition_of, is_fashion, kind_of, match_model, my_size, same_size, size_label, sizes
from .prices import of_another_product
from .stores import ELECTRONICS_STORES, FASHION_STORES, STORES, store_key


@dataclass(eq=False)
class Listing:
    """One offer in one store: what its page said, and what the tools found out about it. None means "not stated"."""
    url: str
    title: str
    id: str = ""
    store: str = ""
    # Read from the page (extension/page.js)
    site: str | None = None
    brand: str | None = None
    price: float | None = None
    mrp: float | None = None
    rating: float | None = None
    rating_count: int | None = None
    seller: str | None = None
    seller_rating: float | None = None
    seller_years: int | None = None
    returns: str | None = None
    warranty: str | None = None
    delivery: str | None = None
    fees: list[str] | None = None
    in_stock: bool | None = None
    stock_note: str | None = None
    offers: list[str] | None = None
    style_code: str | None = None
    colour: str | None = None
    fabric: str | None = None
    fit: str | None = None
    pack: int | None = None
    photo: str | None = None
    sizes: list[dict] | None = None
    specs: dict[str, str] | None = None
    timer: dict | None = None
    reviews: list[dict] | None = None
    read_at: float | None = None  # when its own page was read, in seconds; None: only seen on a search page
    seen_at: float | None = None  # when it was found
    # Found out by the tools
    own_tab: bool = False  # the page the user has open
    your_size: dict | None = None
    checked: bool = False  # by check_retailer
    check_tried: bool = False
    domain_age_years: int | None = None
    deal: dict | None = None  # by test_deal
    deal_tried: bool = False
    emi: dict | None = None  # by calculate_cost
    reviews_read: bool = False
    reviews_tried: bool = False
    article: str | None = None  # clothes: the name of the article that this was proven to be
    first_seen: str | None = None  # clothes: the listing the article was first seen in
    proof: list[str] | None = None
    looks_like: str | None = None
    why: str | None = None
    other_colour_of: str | None = None
    likeness: float = 0
    asked: bool = False
    reading: asyncio.Task | None = None
    # Only for one ranking
    model: str | None = None
    price_on_page: float | None = None
    history: list[dict] | None = None

    @classmethod
    def names(cls) -> set[str]:
        return {f.name for f in fields(cls)}

    @classmethod
    def of(cls, page: dict) -> "Listing":
        return cls(**{k: v for k, v in page.items() if k in cls.names()})

    def stated(self) -> dict:
        """Only what is known: without the empty fields, so that they do not overwrite anything."""
        return {name: value for name, value in vars(self).items() if value not in (None, False, "", 0)}

    def update(self, values: dict) -> "Listing":
        for name, value in values.items():
            if name in self.names():
                setattr(self, name, value)
        return self


@dataclass
class Context:
    browser: Browser | None = None
    prefs: dict = field(default_factory=dict)  # budget, priority, brands and sizes
    listings: dict[str, Listing] = field(default_factory=dict)
    models: list[str] = field(default_factory=list)  # the model names searched so far
    searched: dict[str, list[str]] = field(default_factory=dict)  # model or article -> stores already searched for it
    searching: int = 0  # searches still running
    next_step: str | None = None  # what rank_options still wants; agent.py checks it before the answer
    priority: str | None = None
    decision: dict | None = None  # the last one of rank_options
    asked_brands: bool = False
    linked: set[str] = field(default_factory=set)  # listings whose address the LLM has already seen

    def new_question(self, question: str = "") -> None:
        self.next_step = self.decision = None
        self.priority = priority_in(question)


def priority_in(question: str) -> str | None:
    """What matters to the user, if the question says it: "the best headphones" or "the cheapest". The LLM decides only if it does not."""
    best = re.search(r"\b(best|top[- ]rated|highest[- ]rated)\b(?! (price|deal|offer|value|budget|time|way|store|shop|place|seller))", question, re.I)
    cheap = re.search(r"\b(cheap|cheaper|cheapest|(best|lowest) (price|deal|offer))\b", question, re.I)
    return None if best and cheap else "quality" if best else "price" if cheap else None


def blocked_message(store: str) -> str:
    return f'{store} blocked the automatic check. Do not try it again. Report {store} as "could not check"; the user can open its page and ask there.'


def page_key(address: str) -> str:
    """One product page has many addresses: only the part that names the product (and its colour) counts."""
    if not store_key(address):
        return address
    parts = urlsplit(address)
    amazon = re.search(r"/dp/\w{10}", parts.path)
    return parts.hostname + (amazon[0] if amazon else parts.path + "".join(parse_qs(parts.query).get("pid", [])))


def register(prefix: str, store: str, page: dict, context: Context) -> Listing:
    """Remember a listing. The same page always keeps the same id."""
    known = next((l for l in context.listings.values() if page_key(l.url) == page_key(page["url"])), None)
    if known:  # its own page says more than a search page
        return known.update(page) if page.get("own_tab") or not (known.own_tab or known.reading) else known
    n = sum(1 for id in context.listings if id.startswith(f"{prefix}-")) + 1
    listing = Listing.of({**page, "id": f"{prefix}-{n}", "store": store, "seen_at": time.time()})
    context.listings[listing.id] = listing
    return listing


def get_listing(id: str, context: Context) -> Listing:
    if id not in context.listings:
        known = ", ".join(context.listings) or "none yet; call read_product or search_store first"
        raise ValueError(f'Unknown listing_id "{id}". Known ids: {known}.')
    return context.listings[id]


# ---------- Which product is it? ----------

def model_of(listing: Listing, context: Context) -> str | None:
    """Clothes: the article that find_same_item proved. Other products: the longest searched model name in the title, plus its size.

    Listings with the same answer are the same product. A 128 GB and a 256 GB phone are not.
    """
    if listing.article or is_fashion(listing):
        return listing.article  # clothes with the same name are often different articles

    def name_of(l):
        return max((m for m in context.models if match_model(l.title, m) == "exact"), key=len, default=None)

    name = name_of(listing)
    if not name:
        return None
    family = [l for l in context.listings.values() if name_of(l) == name]
    label = name
    if len({kind_of(l.title) for l in family} - {None}) > 1:  # earbuds and headphones can share one name
        label += f" {kind_of(listing.title) or '(kind not stated)'}"
    if len({edition_of(l.title) for l in family}) > 1:
        label += f" ({edition_of(listing.title) or 'standard edition'})"
    stated = [s for s in (sizes(l.title) for l in family) if s]
    size = sizes(listing.title)
    if size:
        size = next((s for s in stated if same_size(s, size)), size)
    elif stated and all(same_size(s, stated[0]) for s in stated):
        size = stated[0]  # a title without a size joins the others only if they all agree
    return f"{label} {size_label(size)}" if size else label


def article_of(listing: Listing, context: Context) -> str:
    """Give an article a name, the first time it is looked for in another shop. Its own shop needs no search."""
    if not listing.article:
        name = listing.title[:70].strip()
        taken = sum(1 for l in context.listings.values() if (l.article or "").startswith(name))
        listing.article = f"{name} ({taken + 1})" if taken else name  # two articles can have the same title
        listing.first_seen = listing.id
        context.searched[listing.article] = [store_key(listing.url)]
    return listing.article


def mark_searched(name: str, store: str, context: Context) -> None:
    context.searched.setdefault(name, []).append(store)


def untried_stores(product: str, context: Context) -> list[str]:
    """The stores that were not searched yet for a product."""
    article = next((l for l in context.listings.values() if l.article == product), None)
    if article:
        done, stores = context.searched.get(product, []), FASHION_STORES if is_fashion(article) else ["amazon", "flipkart", "tatacliq"]
    else:  # the searched name is without kind and size
        name = max((m for m in context.searched if product == m or product.startswith(f"{m} ")), key=len, default=None)
        done, stores = context.searched.get(name, []), ELECTRONICS_STORES
    return [s for s in stores if s not in done]


def left_out(asked: list[Listing], context: Context) -> list[Listing]:
    """The LLM may leave out offers it has already found. The decision counts them: each store's cheapest."""
    added = []
    for product in dict.fromkeys(filter(None, (model_of(l, context) for l in asked))):
        same = sorted((l for l in context.listings.values() if model_of(l, context) == product and condition(l.title) == "new"), key=lambda l: l.price)
        for l in same:
            if not any(x is l or (x.store == l.store and model_of(x, context) == product and x.price <= l.price) for x in [*asked, *added]):
                added.append(l)
    return added


# ---------- Reading product pages ----------

def is_old(listing: Listing) -> bool:
    return age(listing) > FRESH


async def visit(id: str, context: Context) -> Listing:
    """Read a listing's own page, once. Tools that need the same page share the reading. An old reading is repeated."""
    listing = get_listing(id, context)
    if listing.own_tab and not (is_old(listing) and store_key(listing.url)):
        return listing
    if listing.reading is None or (listing.reading.done() and is_old(listing)):
        listing.reading = asyncio.create_task(open_product(listing, context))
    try:
        page = await listing.reading
    except BaseException:
        listing.reading = None  # so that it can be tried again
        raise
    # Keep the search page's value where the product page does not show one.
    listing.update({k: v for k, v in page.items() if v is not None and k != "url"})
    listing.reviews = listing.reviews or []
    return listing


async def open_product(listing: Listing, context: Context) -> dict:
    """Read a product page in a background tab."""
    page = await context.browser.read_product(listing.url)
    if page and page.get("blocked"):
        raise ValueError(blocked_message(listing.store))
    if not page or page.get("price") is None:
        raise ValueError(f"The {listing.store} page did not load properly. Try once more, or use another listing.")
    return for_user(page, context)


async def read_own_tab(context: Context) -> Listing:
    try:
        page = await context.browser.read_own_tab()
    except BrowserError:
        raise ValueError("This tab cannot be read. Tell the user to open a product page, click the PurchaseIQ icon on it, and ask again.") from None
    if page.get("price") is None:
        raise ValueError("No price was found on the open page, so it may not be a product page. Ask the user for a product, or use search_store.")
    key = store_key(page["url"])
    store = STORES[key].name if key else page.get("site") or urlsplit(page["url"]).hostname
    for l in context.listings.values():
        l.own_tab = False  # the user may have gone to another page since the last question
    return register("page", store, {**for_user(page, context), "own_tab": True}, context)


async def read_again(listing: Listing, context: Context) -> Listing:
    """The same page a second time. A known store's page opens in the background, so the user's own tab is not disturbed."""
    if store_key(listing.url):
        return Listing.of(await open_product(listing, context))
    page = await context.browser.reload_own_tab()  # another website: the extension may only read the tab that the user has open
    if not page or page.get("price") is None:
        raise ValueError("The page did not load again, so the deal could not be tested.")
    return Listing.of(for_user(page, context))


def for_user(page: dict, context: Context) -> dict:
    """Leave out offers for other products on the page. For clothes: is the user's size there, and does it have its own price?"""
    page = {**page, "offers": [o for o in page.get("offers") or [] if not of_another_product(o, page["price"])]}
    if not is_fashion(Listing.of(page)):
        return {**page, "sizes": None}
    mine = my_size(Listing.of(page), context.prefs.get("sizes"))
    return {**page, "your_size": mine, "price": (mine or {}).get("price") or page["price"]}
