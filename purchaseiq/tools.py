"""The agent's nine tools. Each is a Python function with a name, a description and a schema.

The LLM reads names, descriptions and schemas on every query and asks for a call. Our code checks the arguments and
runs the function; the LLM never runs anything. `context` is what the agent knows so far, see listings.py.
"""
import asyncio
import json
import re
import time
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from math import log
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from . import listings as ls
from .calc import fees_of, judge_deal, rank_options as rank, review_signals, seller_concerns, true_cost
from .decision import decide
from .listings import Context, Listing, get_listing, model_of, visit
from .match import base_model, compare_articles, condition, is_fashion, match_model, plain, same_brand, spelled_out
from .money import rupees
from .photo import compare_photos
from .prices import payable
from .quality import buyers_report, category_of, compare_specs, product_facts
from .stores import ELECTRONICS_STORES, FASHION_STORES, STORES, store_key


# ---------- What a tool is ----------

@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict  # JSON schema
    run: Callable[..., Awaitable[dict]]


TOOLS: dict[str, Tool] = {}


def arg(type: str, description: str, *, required=False, options=None) -> dict:
    """The schema of one argument."""
    schema = {"type": type, "description": description}
    if type == "array":
        schema["items"] = {"type": "string"}
    if options:
        schema["enum"] = list(options)
    return {"schema": schema, "required": required}


def tool(description: str, **args: dict):
    """Make a function a tool: @tool("what it does", name=arg("string", "what it is"))."""
    def register(run):
        parameters = {"type": "object", "properties": {name: a["schema"] for name, a in args.items()}}
        if required := [name for name, a in args.items() if a["required"]]:
            parameters["required"] = required
        TOOLS[run.__name__] = Tool(run.__name__, description, parameters, run)
        return run
    return register


async def run_tool(name: str, args: dict | None, context: Context, tools: dict[str, Tool] = TOOLS) -> tuple[bool, dict]:
    """Run one tool call of the LLM: (worked, result). It never raises, because the LLM can fix an error that it can read."""
    try:
        if name not in tools:
            raise ValueError(f'Unknown tool "{name}". Available tools: {", ".join(tools)}.')
        check_args(tools[name], args or {})
        return True, await tools[name].run(context, **(args or {}))
    except Exception as e:
        return False, {"error": str(e) or type(e).__name__}


IS_TYPE = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == int(v),
    "array": lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v),
}


def check_args(tool: Tool, args: dict) -> None:
    """The LLM can leave out an argument, invent one or send the wrong type, so check before running."""
    properties = tool.parameters["properties"]
    for name in tool.parameters.get("required", []):
        if args.get(name) in (None, ""):
            raise ValueError(f'{tool.name} needs "{name}": {properties[name]["description"]}')
    for name, value in args.items():
        rule = properties.get(name)
        if not rule:
            raise ValueError(f'{tool.name} has no argument "{name}". It takes: {", ".join(properties)}.')
        if not IS_TYPE[rule["type"]](value):
            raise ValueError(f'"{name}" must be of type {rule["type"]}. You sent {json.dumps(value, ensure_ascii=False)}.')
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError(f'"{name}" must be one of: {", ".join(rule["enum"])}. You sent "{value}".')


LISTING_ID = 'The listing_id from read_product or search_store, e.g. "amazon-1" or "page-1".'


# ---------- 1. read_product ----------

@tool(
    "Read one product page: title, price, MRP, rating, seller, offers, extra fees, delivery, returns, warranty, key facts and, for clothes, colour, fabric and sizes. "
    'Without listing_id it reads the page the user has open. Use this first when the question is about "this" product.',
    listing_id=arg("string", f"{LISTING_ID} Leave out to read the page the user has open."),
)
async def read_product(context: Context, listing_id: str | None = None) -> dict:
    l = await visit(listing_id, context) if listing_id else await ls.read_own_tab(context)
    pay = payable(l, context.prefs.get("cards"))
    page = {
        "listing_id": l.id, "store": l.store,
        **facts(l, "title", "brand", "price", "mrp", "rating", "rating_count", "seller", "seller_rating", "seller_years", "fees"),
        **known(you_pay=pay["you_pay"] if pay["you_pay"] != l.price else None, with_your_card=pay.get("with_your_card")),
        **facts(l, "offers", "delivery", "returns", "warranty", "in_stock", "stock_note", "colour"),
        **known(countdown=(l.timer or {}).get("text")),
    }
    if is_fashion(l):
        page |= facts(l, "style_code", "fabric", "fit", "your_size")
        page |= known(sizes=[s["size"] for s in l.sizes or [] if s["in_stock"]])
        page["to_compare"] = f"Clothes with the same name are often different articles. Call find_same_item with {l.id} to look in the other clothing stores."
    else:
        page["category"] = category_of(l).name
        page |= known(key_facts={f["fact"]: f["value"] for f in product_facts([l])}, more_specifications=dict(list((l.specs or {}).items())[:12]))
    return {**page, **source("observed", context, l)}


# ---------- 2. search_store ----------

@tool(
    'Search stores and return their listings with price and rating. Give "model" to find the same product: each result then says whether it is the exact model, and all four electronics stores are searched at once. '
    'To find alternatives, search for a type of product instead, e.g. "noise cancelling headphones": Amazon and Flipkart are searched. '
    'Give "store" only to search another or a single store. '
    "Myntra and Nykaa Fashion sell clothes, shoes and bags; Vijay Sales sells electronics; the others sell both.",
    store=arg("string", "Optional. Leave it out to search all stores that matter with one call.", options=STORES),
    query=arg("string", 'What to type in the store\'s search box, e.g. "Sony WH-1000XM5".', required=True),
    model=arg("string", 'Optional. Only the model name and, if it has one, its size, without brand or colour, e.g. "WH-1000XM5" or "iPhone 15 128 GB".'),
    max_price=arg("integer", "Optional. Leave out listings above this price in rupees, e.g. 25000."),
)
async def search_store(context: Context, query: str, store: str | None = None, model: str | None = None, max_price: int | None = None) -> dict:
    def search(s):
        return search_one(s, query, model, max_price, context)

    if store or model:
        found = await search(store) if store else await in_all_stores(ELECTRONICS_STORES, search)
        return {**found, **wrong_name(model, context)}
    return {
        **await in_all_stores(["amazon", "flipkart"], search),
        "to_compare": 'These are different products. Choose three good ones from at least two brands, and search for each of them again with its "model" (clothes: find_same_item), all in one turn.',
    }


def wrong_name(model: str | None, context: Context) -> dict:
    """The LLM may shorten a name: "Echo Dot" for the "Echo Dot (5th Gen)" on the open page. That is another product, so tell it."""
    open_page = next((l for l in context.listings.values() if l.own_tab), None)
    if not model or not open_page or match_model(open_page.title, model) != "variant":
        return {}
    return {"note": f'The open page is not exactly "{model}" but another version: "{open_page.title[:80]}". If you look for that product, search again with its full model name, including generation, size or edition.'}


async def in_all_stores(stores: list[str], run) -> dict:
    """The same call for several stores at once. A store that fails is reported, and does not stop the others."""
    done = await asyncio.gather(*map(run, stores), return_exceptions=True)
    if all(isinstance(d, Exception) for d in done):
        raise done[0]
    return {"stores": [{"store": STORES[s].name, "error": str(d)} if isinstance(d, Exception) else d for s, d in zip(stores, done)]}


async def search_one(store: str, query: str, model: str | None, max_price: int | None, context: Context) -> dict:
    name = STORES[store].name
    base = None
    if model:
        base = next((m for m in context.models if plain(spelled_out(m)) == plain(spelled_out(base_model(model)))), base_model(model))  # WH1000XM5 = WH-1000XM5
        ls.mark_searched(base, store, context)
    results, url = await search_page(store, query, context)
    if model and sum(map(is_fashion, results)) > len(results) / 2:
        raise ValueError('These are clothes: the same name does not mean the same article. Search without "model" to see what there is, or call find_same_item with the listing_id of one article.')
    if model and base not in context.models:
        context.models.append(base)

    # The size of the open page counts too: next to a 128 GB phone, the 256 GB one is a variant.
    open_page = next((l for l in context.listings.values() if l.own_tab), None)
    like = open_page.title if model and open_page and match_model(open_page.title, model) == "exact" else ""
    found = [(match_model(r.title, model, like) if model else None, r) for r in results if condition(r.title) != "accessory" and not (max_price and r.price > max_price)]
    if not found:
        raise ValueError(f'{name} has results for "{query}", but none {f"up to {rupees(max_price)}" if max_price else "that are the product itself"}. Change the query or the price limit.')
    if model:
        found.sort(key=lambda x: (["exact", "variant", "other"].index(x[0]), x[1].price))
    exact = [x for x in found if x[0] == "exact"]
    useful = {}  # stores list each colour separately; one per title and price is enough
    for match, r in exact or found:
        useful.setdefault((r.title[:80], r.price), (match, r))
    rows = []
    for match, r in list(useful.values())[:4 if model else 8]:
        l = ls.register(store, name, r.stated(), context)
        rows.append({"listing_id": l.id, **facts(r, "title", "price", "mrp", "rating", "rating_count"), **known(condition=None if condition(r.title) == "new" else condition(r.title), match=match)})
    return {
        "store": name,
        **({"warning": f'No listing is exactly "{model}". Do not compare these as the same product.'} if model and not exact else {}),
        "listings": rows,
        **source("observed", url=url),
    }


async def search_page(store: str, query: str, context: Context) -> tuple[list[Listing], str]:
    """Search one store, as a person would."""
    s = STORES[store]
    url = s.search(query)
    context.searching += 1
    try:
        page = await context.browser.read_results(url, s.product_path)
    finally:
        context.searching -= 1
    if page and page.get("blocked"):
        raise ValueError(ls.blocked_message(s.name))
    if not page or not page["results"]:
        raise ValueError(f'{s.name} showed no results for "{query}". Try a shorter query, or go on with the other stores.')
    return [Listing.of(r) for r in page["results"]], url


# ---------- 3. find_same_item ----------

@tool(
    "Find the same article in another store when it has no model number: clothes, shoes, bags. It searches the store, opens the closest pages, and compares brand, style code, photo, list price, fabric and fit. "
    'Each result is "same" (proven), "variant" (the same style in another colour) or "unproven" (looks alike, but it may be another article). Without "store" it searches all clothing stores at once.',
    listing_id=arg("string", f"The article to find. {LISTING_ID}", required=True),
    store=arg("string", "Leave it out to search all clothing stores at once.", options=[s for s in STORES if s != "vijaysales"]),
    query=arg("string", 'Optional. What to type in the search box if the title is not good enough, e.g. "Levis 511 slim jeans navy men".'),
)
async def find_same_item(context: Context, listing_id: str, store: str | None = None, query: str | None = None) -> dict:
    context.searching += 1
    try:
        wanted = await visit(listing_id, context)
        stores = [store] if store else [s for s in FASHION_STORES if STORES[s].name != wanted.store]
        article = ls.article_of(wanted, context)
        found = await in_all_stores(stores, lambda s: find_article_in(s, wanted, query, context))
        compared = [c for s in found["stores"] for c in s.get("compared", [])]
        await prove_by_others(compared, context)
        for c in compared:
            l = c["listing"]
            if c["match"] == "same":
                l.article, l.first_seen, l.proof, l.looks_like = article, wanted.first_seen, c["proof"], None
            elif c["match"] == "variant":
                l.other_colour_of = article
            elif c["match"] == "unproven":
                l.looks_like, l.why = article, c["why"]
        return {"looking_for": article, "stores": [s if "error" in s else article_report(s) for s in found["stores"]]}
    finally:
        context.searching -= 1


async def find_article_in(store: str, wanted: Listing, query: str | None, context: Context) -> dict:
    """Look for one article in one store: search, open the closest pages, compare."""
    name = STORES[store].name
    ls.mark_searched(wanted.article, store, context)
    code = wanted.style_code if store == "amazon" else None  # only Amazon finds style codes
    brand = wanted.brand if wanted.brand and wanted.brand.lower() not in wanted.title.lower() else None
    results, url = await search_page(store, query or " ".join(filter(None, [brand, wanted.title[:90], code])), context)
    of_brand = [r for r in results if same_brand(wanted, r)]

    async def compare(r: Listing) -> dict:
        l = ls.register(store, name, r.stated(), context)
        try:
            await visit(l.id, context)
        except Exception as e:
            return {"listing": l, "match": "could not check", "proof": [], "why": str(e)}
        return {"listing": l, **compare_articles(wanted, l, await photo_match(wanted, l, context))}

    compared = await asyncio.gather(*map(compare, await closest(wanted, of_brand, context)))
    return {"store": name, "url": url, "of_brand": len(of_brand), "compared": compared}


async def prove_by_others(compared: list[dict], context: Context) -> None:
    """If the article is proven at one store, an offer that is proven to be the same as that one is proven too: by its style code, for example."""
    proven = [c["listing"] for c in compared if c["match"] == "same"]
    for c in [c for c in compared if c["match"] == "unproven"]:
        for l in proven:
            found = compare_articles(l, c["listing"], await photo_match(l, c["listing"], context))
            if found["match"] == "same":
                c |= {"match": "same", "proof": [*found["proof"], f"compared with the offer at {l.store}"], "why": None}


def article_report(found: dict) -> dict:
    store, compared = found["store"], found["compared"]
    alike = [c for c in compared if c["match"] != "different"]
    if not found["of_brand"]:
        looked = "No result is of this brand."
    elif compared:
        looked = f"Results of this brand: {found['of_brand']}; opened and compared: {len(compared)}."
    else:
        looked = f"Results of this brand: {found['of_brand']}, but none is the same kind of article in this colour."
    return {
        "store": store,
        "finding": "Found the same article." if any(c["match"] == "same" for c in alike) else f"{store} was not proven to sell this article. {looked}",
        "listings": [{"listing_id": c["listing"].id, "match": c["match"], **facts(c["listing"], "title", "price", "mrp", "colour", "your_size"), **known(proof=c["proof"], why=c["why"])} for c in alike],
        **known(ruled_out=[f"{c['listing'].title[:60]}: {c['why']}" for c in compared if c["match"] == "different"]),
        **source("observed", url=found["url"]),
    }


async def closest(wanted: Listing, results: list[Listing], context: Context) -> list[Listing]:
    """The three search results most like the article: by photo, list price, colour and words in the title."""
    def words(l):
        return set(re.findall(r"[a-z0-9]{3,}", l.title.lower()))

    async def likeness(r):
        photo = await photo_match(wanted, r, context)
        by_photo = 0 if not photo else 3 if photo["same"] else 1 if photo["match"] > 0.9 else 0
        return by_photo + (2 if r.mrp and r.mrp == wanted.mrp else 0) + len(words(r) & words(wanted)) / max(1, len(words(wanted)))

    possible = [r for r in results if compare_articles(wanted, r)["match"] != "different"]
    for r, score in zip(possible, await asyncio.gather(*map(likeness, possible))):
        r.likeness = score
    return sorted(possible, key=lambda r: (-r.likeness, r.price))[:3]


async def photo_match(a: Listing, b: Listing, context: Context) -> dict | None:
    x, y = await asyncio.gather(context.browser.photo(a.photo), context.browser.photo(b.photo))
    return None if x is None or y is None else await asyncio.to_thread(compare_photos, x, y)  # in a thread: it is a tenth of a second of arithmetic


# ---------- 4. read_reviews ----------

@tool(
    "Read the customer reviews shown on one product page, with the overall rating, what buyers praise and criticise, reported failures, and unusual patterns. "
    "Use it to judge the quality of a product. Amazon and Flipkart show the most reviews.",
    listing_id=arg("string", LISTING_ID, required=True),
)
async def read_reviews(context: Context, listing_id: str) -> dict:
    get_listing(listing_id, context).reviews_tried = True
    l = await visit(listing_id, context)
    l.reviews_read = True
    if not l.reviews and not l.rating:
        raise ValueError(f"{listing_id} shows no rating or reviews. Try a listing of the same product on Amazon or Flipkart.")
    report = buyers_report([l])
    return {
        "listing_id": listing_id,
        **facts(l, "rating", "rating_count"),
        **known(praised=report["praised"], criticised=report["criticised"], failures_reported=report["failures"] if l.reviews else None),
        "patterns": review_signals(l.reviews),
        "reviews": [known(**{**r, "text": r["text"][:260]}) for r in l.reviews],
        "note": "These are the reviews the page shows first, not all of them. They are opinions of buyers.",
        **source("observed", context, l),
    }


# ---------- 5. check_retailer ----------

@tool(
    "Check who sells one listing and how safe it is to buy there: seller name and rating, returns, warranty, how old the website is, and a list of concerns. "
    "Use this before recommending a store.",
    listing_id=arg("string", LISTING_ID, required=True),
)
async def check_retailer(context: Context, listing_id: str) -> dict:
    get_listing(listing_id, context).check_tried = True
    l = await visit(listing_id, context)
    address = urlsplit(l.url)
    since = await domain_since(address.hostname)
    l.checked = True
    if since:
        l.domain_age_years = int((datetime.now(timezone.utc) - since).days / 365.25)
    return {
        "listing_id": listing_id,
        "store": l.store,
        "seller": l.seller or "not named on the page",
        **facts(l, "seller_rating", "seller_years"),
        "returns": l.returns or "not stated on the page",
        "warranty": l.warranty or "not stated on the page",
        "website_age_years": "could not check" if l.domain_age_years is None else l.domain_age_years,
        "secure_connection": address.scheme == "https",
        "concerns": [text for text, _, _ in seller_concerns(l)],
        "note": "Seller rating, returns and warranty are stated by the store itself. The website age comes from the public domain register.",
        **source("observed", context, l),
    }


# ---------- 6. test_deal ----------

RESTART = 8  # seconds between the two readings, so that a restarted countdown shows


@tool(
    "Test whether a deal is real. Loads the page a second time and checks if the countdown restarts, or if the stock message or price changes, "
    "and compares the claimed discount and MRP with the other stores. Search the other stores for the same model first.",
    listing_id=arg("string", LISTING_ID, required=True),
)
async def test_deal(context: Context, listing_id: str) -> dict:
    get_listing(listing_id, context).deal_tried = True
    first = replace(await visit(listing_id, context))
    await asyncio.sleep(max(0, RESTART - (time.time() - (first.read_at or 0))))
    second = await ls.read_again(first, context)
    while context.searching:  # searches started in the same turn bring the prices to compare with
        await asyncio.sleep(0.2)
    l = get_listing(listing_id, context)
    l.update({name: value for name, value in second.stated().items() if getattr(l, name) in (None, [], {})})  # shops show some parts late, for example a fee
    model = model_of(l, context)
    others = [x for x in context.listings.values() if x is not l and model and model_of(x, context) == model and condition(x.title) == "new"]
    l.deal = judge_deal(first, second, others, await recorded_prices(l, context))
    return {"listing_id": listing_id, **known(**{k: v for k, v in l.deal.items() if k not in ("countdown", "stock")}), **source("calculated", context, l)}


async def recorded_prices(l: Listing, context: Context) -> list[dict]:
    """The prices that price tracking in this browser has recorded for a page."""
    return (await context.browser.tracked()).get(l.url, {}).get("history", [])


# ---------- 7. calculate_cost ----------

@tool(
    "Calculate what one listing really costs: with delivery, with an offer, and the hidden interest in an EMI plan. The price is taken from the listing. "
    "Always use this instead of doing the arithmetic yourself.",
    listing_id=arg("string", LISTING_ID, required=True),
    delivery_fee=arg("number", "Optional. Delivery and other fees in rupees, e.g. 149."),
    offer_discount=arg("number", "Optional. Rupees saved with one bank, card or coupon offer shown on the page, e.g. 1175."),
    offer_condition=arg("string", 'Who gets that offer, e.g. "HDFC credit card only". Needed with offer_discount.'),
    emi_monthly=arg("number", "Optional. EMI per month in rupees, e.g. 1854. Needs emi_months."),
    emi_months=arg("integer", "Optional. Number of months, e.g. 12. Needs emi_monthly."),
)
async def calculate_cost(context: Context, listing_id: str, delivery_fee=0, offer_discount=0, offer_condition=None, emi_monthly=None, emi_months=None) -> dict:
    l = get_listing(listing_id, context)
    if any((n or 0) < 0 for n in (delivery_fee, offer_discount, emi_monthly, emi_months)):
        raise ValueError("Amounts cannot be negative.")
    if offer_discount >= l.price:
        raise ValueError(f"offer_discount ({offer_discount}) must be less than the price ({l.price}). Send the rupees saved, not the final price.")
    if offer_discount and not offer_condition:
        raise ValueError("offer_discount needs offer_condition: who can use this offer?")
    if bool(emi_monthly) != bool(emi_months):
        raise ValueError("emi_monthly and emi_months must be sent together.")
    cost = true_cost(l.price, delivery_fee, offer_discount, emi_monthly, emi_months and int(emi_months))
    l.emi = cost.get("emi", l.emi)
    return {
        "listing_id": listing_id,
        **cost,
        **({"with_offer_is": f"estimated, only for: {offer_condition}"} if offer_condition else {}),
        **source("calculated", context, l),
    }


# ---------- 8. rank_options ----------

@tool(
    "Rank the listings you investigated and get the purchase decision: verdict, price with fees, the checks with their findings and evidence, how firm the decision is, and alternatives. "
    "Use this after the other checks and before the final answer. Include the open page and every listing that is a real option. "
    "If it returns a next_step, evidence is missing: do that step and call this again.",
    listing_ids=arg("array", 'The listings to compare, e.g. ["page-1", "amazon-1", "flipkart-2"].', required=True),
    priority=arg("string", 'What matters most to the user: "quality" if they ask for the best, "price" if they ask for the cheapest, otherwise their saved preference or "balanced".', required=True, options=["balanced", "quality", "price"]),
    compare=arg("array", 'Optional, for different products: the 3 to 5 specifications that matter most for this kind of product, e.g. ["battery life", "weight"]. The values are taken from the stores\' pages.'),
)
async def rank_options(context: Context, listing_ids: list[str], priority: str, compare: list[str] | None = None) -> dict:
    priority = context.priority = context.priority or priority  # one question, one priority: otherwise the winner changes on the way
    context.next_step = "The last rank_options call failed. Fix it."  # stays if this raises
    context.decision = None
    if not listing_ids:
        raise ValueError("listing_ids is empty. Send at least one listing_id.")
    asked = [get_listing(id, context) for id in dict.fromkeys(listing_ids)]
    await asyncio.gather(*(visit(l.id, context) for l in asked if ls.is_old(l)), return_exceptions=True)  # an old price is read again; if that fails, its age is shown

    # Offers in another colour, or not proven to be the same, are shown but not ranked.
    articles = {l.article for l in asked if l.article}
    related = [l for l in context.listings.values() if not l.article and articles & {l.other_colour_of, l.looks_like}]
    tracked = await context.browser.tracked()
    found = [
        replace(l, **with_fees(l), model=model_of(l, context), history=tracked.get(l.url, {}).get("history"))
        for l in [*asked, *ls.left_out(asked, context)] if l not in related
    ] or [replace(l, **with_fees(l)) for l in asked]
    ranking = rank(found, priority)
    products = ranking.pop("products")
    decision, to_do = decide(
        found, products, priority=priority, budget=context.prefs.get("budget"), cards=context.prefs.get("cards"),
        untried=lambda product: ls.untried_stores(product, context), related=related,
    )
    if len(products) > 1:
        decision["specifications"] = compare_specs(compare or [], products, context.listings.get)

    # Tell the LLM what is still missing. This steers it better than more rules in the prompt.
    one_store = [l for l in asked if l not in related and not model_of(l, context) and not l.asked]
    for l in one_store:
        l.asked = True  # ask once, in case no store has it
    if one_store:
        how = "Call find_same_item with it for the other stores." if any(map(is_fashion, one_store)) else 'Call search_store in the other stores with its "model".'
        to_do.insert(0, f"The price of {', '.join(l.id for l in one_store)} was not compared between stores. {how}")
    if brands := other_brands(asked, context):
        to_do.append(f"Only {len(products)} {'product was' if len(products) == 1 else 'products were'} compared. Also compare the best of other brands, for example {' or '.join(f'{l.id} ({l.title[:40]})' for l in brands)}.")
    context.next_step = f"{' '.join(to_do)} Then call rank_options again." if to_do else None
    context.decision = {**decision, "products": products}  # for the card in the panel, and agent.py compares the final answer with it
    return {
        **({"next_step": f"Not final yet. {context.next_step}"} if to_do else {}),
        "decision": for_llm(decision),
        "priority": priority,
        **ranking,
        "products": [{**{k: v for k, v in p.items() if k not in ("value", "sellers")}, "offers": [offer_row(s) for s in p["sellers"]]} for p in products],
        **source("calculated"),
    }


def for_llm(decision: dict) -> dict:
    """The decision without the parts that only the card needs. The LLM gets every result again on each query, so it is kept short."""
    checks = {c["check"]: f"{c['status']}: {c['finding']}" + (f" [{c['evidence']['basis']}, {c['evidence']['confidence']} confidence]" if "evidence" in c else "") for c in decision["checks"]}
    claims = [f"{c['claim']}: {c['status']}. {c['how']}" for c in decision.get("store_claims", [])]
    facts = {f["fact"]: f"{f['value']} ({f['verified']})" for f in decision.get("key_facts", [])}
    return {k: v for k, v in {**decision, "checks": checks, "store_claims": claims, "key_facts": facts}.items() if v and k not in ("payable", "buyers", "category")}


def offer_row(s: dict) -> dict:
    return known(listing_id=s["listing_id"], store=s["store"], price=s["price"], price_on_page=s["price_on_page"], score=s["seller_score"], seller_checked=s["seller_checked"], concerns=s["concerns"])


def with_fees(l: Listing) -> dict:
    """Offers are compared by what the user really pays. A fee is known once the offer's own page was read."""
    fees = fees_of(l)
    return {"price": l.price + fees, "price_on_page": l.price} if fees else {}


def other_brands(asked: list[Listing], context: Context) -> list[Listing]:
    """For "find me the best …": well rated products of other brands that were found but not compared. Asked once."""
    compared = {model_of(l, context) or l.id for l in asked}
    several_brands = any(not same_brand(l, asked[0]) for l in asked)
    if context.asked_brands or any(l.own_tab for l in asked) or (len(compared) >= 3 and several_brands):
        return []
    budget = context.prefs.get("budget")
    others = [
        l for l in context.listings.values()
        if not model_of(l, context) and (l.rating or 0) >= 4 and condition(l.title) == "new" and not (budget and l.price > budget) and not any(same_brand(a, l) for a in asked)
    ]
    context.asked_brands = bool(others)
    return sorted(others, key=lambda l: -l.rating * log(l.rating_count or 1))[:2]


# ---------- 9. track_price ----------

@tool(
    "Keep watching the price of one listing after this chat, and alert the user when it is at or below a target. The browser checks it every 6 hours while Chrome is open. "
    "Use this only when the user asks to track a price or to be told about a drop.",
    listing_id=arg("string", LISTING_ID, required=True),
    target_price=arg("integer", "Optional. Alert at or below this price in rupees, e.g. 22000. Leave out to alert at any lower price."),
)
async def track_price(context: Context, listing_id: str, target_price: int | None = None) -> dict:
    l = get_listing(listing_id, context)
    if not store_key(l.url):
        raise ValueError(f"Only pages of {', '.join(s.name for s in STORES.values())} can be tracked. Offer to track the same product there.")
    if target_price is not None and target_price >= l.price:
        raise ValueError(f"The price is {rupees(l.price)}, already at or below {rupees(target_price)}. Tell the user, or send a lower target_price.")
    item = await context.browser.track(facts(l, "url", "title", "store", "price"), l.price - 1 if target_price is None else target_price)
    return {
        "listing_id": listing_id, "tracking": l.title, "store": l.store, "price_now": l.price, "alert_at_or_below": item["target"],
        "lowest_seen": min(h["price"] for h in item["history"]), "readings": len(item["history"]),
        "checks": 'every 6 hours while Chrome is open; the list is under "Tracked prices" in the panel',
        **source("observed", context, l),
    }


# ---------- Helpers ----------

def known(**values) -> dict:
    """Leave out what the page did not say, so the LLM sees only facts."""
    return {k: v for k, v in values.items() if v is not None and v != [] and v != {}}


def facts(l: Listing, *names: str) -> dict:
    return known(**{name: getattr(l, name) for name in names})


def source(kind: str, context: Context | None = None, l: Listing | None = None, url: str | None = None) -> dict:
    """Where a result comes from: read from a page ("observed") or worked out by our code ("calculated"), and when.
    The address of a listing is given once: the LLM works with ids, and every query carries the whole conversation."""
    if l and l.id not in context.linked:
        context.linked.add(l.id)
        url = l.url
    when = datetime.fromtimestamp((l and l.read_at) or time.time())
    return {"evidence": kind, **known(source=url), "checked_at": f"{when:%I:%M %p}".lower()}


_domains: dict[str, datetime] = {}


async def domain_since(hostname: str) -> datetime | None:
    """When a website's domain was registered, from RDAP, the public domain register. None is reported as "could not check"."""
    key = store_key(f"https://{hostname}")
    domain = STORES[key].domain if key else hostname.removeprefix("www.")
    if domain not in _domains:
        since = await asyncio.to_thread(look_up, domain)
        if not since:
            return None  # and try again next time
        _domains[domain] = since
    return _domains[domain]


def look_up(domain: str) -> datetime | None:
    try:
        request = urllib.request.Request(f"https://rdap.org/domain/{domain}", headers={"User-Agent": "PurchaseIQ", "Accept": "application/rdap+json"})
        with urllib.request.urlopen(request, timeout=10) as answer:
            events = json.load(answer)["events"]
        date = next(e["eventDate"] for e in events if e["eventAction"] == "registration")
        return datetime.fromisoformat(date[:10]).replace(tzinfo=timezone.utc)
    except Exception:
        return None
