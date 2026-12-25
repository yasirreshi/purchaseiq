"""The purchase decision, worked out from the evidence in plain code. The LLM collects the evidence and explains the
decision, but it does not make it.

There are five verdicts: BUY, BUY ELSEWHERE, WAIT, AVOID and INSUFFICIENT EVIDENCE.
"""
import re
from dataclasses import replace
from datetime import datetime
from math import floor
from statistics import median

from .calc import WEIGHTS, rank_options, review_signals, seller_concerns
from .evidence import BUYERS, CLAIM, CODE, REGISTER, YOU, basis_of, claims_of, overall, weigh
from .match import condition, is_fashion, other_colour, size_label, sizes
from .money import exact_round, grouped, rupees
from .prices import offer_note, payable
from .quality import better_product, buyers_report, category_of, in_words, product_facts

NEEDED = ["Same product", "Price", "Seller"]  # without these there is no recommendation
SHOW_REVIEWS = ("Amazon", "Flipkart")  # these two show the most reviews
DAY = 86400


def decide(listings: list, products: list[dict], *, priority="balanced", budget=None, cards=None, untried=lambda product: [], related=()) -> tuple[dict, list[str]]:
    """Returns the decision, and what the agent can still find out.

    listings   what the tools found out about each option (one of them may be the open page: own_tab)
    products   the ranking of those listings, from rank_options
    untried    the stores that were not searched yet for a product: model -> ["amazon", …]
    related    listings that look like the article but are another colour, or could not be proven to be the same
    """
    by_id = {l.id: l for l in listings}
    open_page = next((l for l in listings if l.own_tab), None)
    product, here, pick = choose(listings, products)
    group = [by_id[s["listing_id"]] for s in product["sellers"]]
    report = buyers_report(group)

    checks = [check for check in (
        same_product(pick, group), price(pick, group), rating(product, group), what_buyers_report(report, group), seller(pick),
        returns_and_warranty(pick), extra_costs(pick), your_size(pick),
    ) if check]
    unknown = [c for c in checks if c["status"] == "unknown"]
    missing = [c for c in unknown if c["check"] in NEEDED]
    to_do = what_to_do(product, pick, open_page if here else None, group, untried)
    only_price_missing = [c["check"] for c in missing] == ["Price"]  # everything was tried, and no other store has it
    unfinished = bool(to_do) or (bool(missing) and not only_price_missing)  # a check that could still change the answer

    verdict, because = judge(pick, open_page if here else None, checks, missing, unfinished, only_price_missing, budget)
    firm = {} if unfinished else how_firm(listings, products, priority, pick)
    confidence = "low" if unfinished or only_price_missing else "medium" if unknown or firm["close_call"] else "high"
    low = cheapest(group)
    others = [p for p in products if p is not product][:3]
    seen = open_page if here else pick  # the page whose claims are judged: the one the user looks at
    claims = claims_of(seen, [l for l in group if l is not seen])
    decision = {
        "verdict": verdict,
        "because": because,
        "product": product["product"],
        "store": pick.store,
        "listing_id": pick.id,
        "price": pick.price,
        **fee_note(pick),
        **({"open_page": open_page_note(open_page, pick)} if here else {}),
        **({"colour": colour_note(open_page, pick, group)} if here and other_colour(open_page, pick) else {}),
        **({"cheaper_option": f"{low.store} is {rupees(pick.price - low.price)} cheaper, but: {catch_of(low)}"} if low.price < pick.price else {}),
        **({"offers": note} if (note := offer_note(pick, group, cards)) else {}),
        **({"better_product": better} if (better := better_product(product, products)) else {}),
        "evidence": f"{len(checks) - len(unknown)} of {len(checks)} checks",
        "confidence": overall([c for c in checks if c["check"] in NEEDED], confidence),
        **firm,
        **({} if unfinished else {"what_could_change": what_could_change(listings, priority, product, pick, unknown)}),
        "checks": checks,
        **({"claims_by": seen.store, "store_claims": claims} if claims else {}),
        "category": category_of(pick).name,
        **({"key_facts": facts} if (facts := product_facts(group)) else {}),
        **({"buyers": report} if report["reviews_read"] else {}),
        **related_offers(related, product["product"], group),
        **({"alternatives": [alternative(p) for p in others]} if others else {}),
        "payable": payable(pick, cards),
    }
    return decision, to_do


def judge(pick, open_page, checks, missing, unfinished, only_price_missing, budget) -> tuple[str, str]:
    """The verdict and the one reason that settles it. The first rule that applies wins."""
    bad = {c["check"]: c["finding"] for c in checks if c["status"] == "bad"}
    if unfinished:
        return "INSUFFICIENT EVIDENCE", f"Not checked yet: {', '.join(c['check'].lower() for c in missing)}." if missing else "A check that could change the answer is not done yet."
    if pick.in_stock is False:
        return "WAIT", "The best offer is out of stock."
    if "Your size" in bad:
        return "WAIT", f"The best offer does not have your size. {bad['Your size']}"
    for name in ("Same product", "Customer rating", "Seller"):
        if name in bad:
            return "AVOID", bad[name]
    if pick.deal and pick.deal["verdict"] == "misleading":
        return "AVOID", "Its deal claims are misleading."
    if only_price_missing:
        return "INSUFFICIENT EVIDENCE", "No other store was proven to sell exactly this, so its price could not be compared. The other checks were done."
    if budget and pick.price > budget:
        return "WAIT", f"The best offer is {rupees(pick.price - budget)} over your budget of {rupees(budget)}."
    if before := cheaper_before(pick):
        return "WAIT", before
    if not open_page or pick is open_page:
        finding = next(c["finding"] for c in checks if c["check"] == "Price")
        return "BUY", f"{'This page has the best offer. ' if open_page else ''}{finding}"
    where = "Another listing in the same store" if pick.store == open_page.store else pick.store
    saves = open_page.price - pick.price
    if saves > 0:
        return "BUY ELSEWHERE", f"{where} is {rupees(saves)} cheaper than this page."
    return "BUY ELSEWHERE", f"{where} is the safer choice. This page: {catch_of(open_page)}"


def choose(listings: list, products: list[dict]):
    """The product and the offer to decide about: the product the user is looking at or, without one, the best product."""
    by_id = {l.id: l for l in listings}
    open_page = next((l for l in listings if l.own_tab), None)
    product = next((p for p in products if open_page and any(s["listing_id"] == open_page.id for s in p["sellers"])), products[0])
    here = next((s for s in product["sellers"] if open_page and s["listing_id"] == open_page.id), None)
    first = product["sellers"][0]
    top = [s for s in product["sellers"] if s["seller_score"] == first["seller_score"] and s["price"] == first["price"]]
    best = next((s for s in top if open_page and not other_colour(open_page, by_id[s["listing_id"]])), top[0])  # a tie: the colour of the open page
    stay = here and here["price"] <= best["price"] * 1.01 and here["seller_score"] >= best["seller_score"] - 1  # too small a gain to change stores
    return product, here, by_id[(here if stay else best)["listing_id"]]


def cheapest(group: list):
    return min(group, key=lambda l: l.price)


# ---------- The checks ----------
# Each is good, caution, bad or unknown, with its finding, the listing it comes from, and how good the evidence is.

def result(check, status, finding, listing, evidence=None) -> dict:
    return {"check": check, "status": status, "finding": finding, "source": listing.id, **({"evidence": evidence} if evidence else {})}


def same_product(pick, group):
    check = "Same product"
    if condition(pick.title) != "new":
        return result(check, "bad", f"This is {condition(pick.title)}, not new.", pick, weigh(CLAIM, pick))
    if not pick.model:
        return result(check, "unknown", "Not compared with the same product in other stores.", pick)
    if pick.article:
        proven = pick if pick.proof else next((l for l in group if l.proof), None)
        if not proven:
            return result(check, "good", "This is the article itself. No other store was proven to sell it.", pick, weigh(basis_of(pick), pick))
        by_user = proven.proof == ["confirmed by you"]
        whose = "" if proven is pick else f" for {proven.store}"
        return result(check, "good", f"Proven{whose}: {', '.join(proven.proof)}.", proven, weigh(YOU if by_user else CODE, proven))
    size = next(filter(None, (size_label(sizes(l.title)) for l in group)), "")
    if size and not size_label(sizes(pick.title)):
        return result(check, "caution", f"Same model, but the listing does not state the size ({size}).", pick, weigh(CODE, pick, weak=True))
    others = [l.price for l in group if l is not pick]
    if len(others) > 1 and pick.price < median(others) * 0.6:
        return result(check, "caution", f"The name matches ({pick.model}), but it costs much less than the others. Make sure that it is the same product.", pick, weigh(CODE, pick, weak=True))
    return result(check, "good", f"Exact match: {pick.model}.", pick, weigh(CODE, pick))


def price(pick, group):
    check = "Price"
    stores = len({l.store for l in group})
    if pick.in_stock is False:
        return result(check, "bad", "Out of stock.", pick, weigh(basis_of(pick), pick))
    if stores < 2:
        return result(check, "unknown", "Found in one store only, so there is nothing to compare with.", pick)
    low = cheapest(group)
    if low.price == pick.price:
        return result(check, "good", f"The lowest of {stores} stores.", pick, weigh(basis_of(pick), pick))
    status = "caution" if pick.price > low.price * 1.05 else "good"
    return result(check, status, f"{rupees(pick.price - low.price)} above the lowest of {stores} stores ({low.store}).", low, weigh(basis_of(low), low, pick))


def rating(product, group):
    check, stars, count = "Customer rating", product["rating"], product["rating_count"]
    most = max(group, key=lambda l: l.rating_count or 0)
    if not stars:
        return result(check, "unknown", "No rating found.", most)
    patterns = [p for l in group if l.reviews_read for p in review_signals(l.reviews) if re.match("(More|Fewer) than", p)]
    stores = len({l.store for l in group if l.rating and l.rating_count})
    finding = f"{stars:g} from {grouped(count)} ratings{f' at {stores} stores together' if stores > 1 else ''}."
    evidence = weigh(BUYERS, most, stores=stores, weak=count < 50 or bool(patterns))
    if count < 50:
        return result(check, "caution", f"{finding} Too few to rely on.", most, evidence)
    if stars < 3.5:
        return result(check, "bad", finding, most, evidence)
    if patterns:
        return result(check, "caution", f"{finding} {patterns[0]}", most, evidence)
    return result(check, "good" if stars >= 4 else "caution", finding, most, evidence)


def what_buyers_report(report, group):
    check, n = "What buyers report", report["reviews_read"]
    source = max(group, key=lambda l: len(l.reviews or []) if l.reviews_read else -1)
    if not n:
        return result(check, "unknown", "No review of this product could be read." if source.reviews_read else "No reviews were read.", source)
    evidence = weigh(BUYERS, source, stores=len({l.store for l in group if l.reviews_read and l.reviews}), weak=n < 8)
    praised, criticised = report["praised"], report["criticised"]
    finding = f"In {n} visible reviews" if n > 1 else "In the only visible review"
    parts = ([f"praise for {in_words(praised)}"] if praised else []) + ([f"criticism of {in_words(criticised)}"] if criticised else [])
    finding += f": {'; '.join(parts)}." if parts else ", no part of the product stands out."
    if report["failures"]:
        finding += f" {report['failures']} of them {'reports' if report['failures'] == 1 else 'report'} a failure."
    worst = next((name for name, count in criticised.items() if count >= 3 and count > praised.get(name, 0)), None)
    if (report["failures"] >= 2 and report["failures"] / n >= 0.15) or worst:
        return result(check, "caution", finding, source, evidence)
    return result(check, "good", finding, source, evidence)


def seller(pick):
    check = "Seller"
    if not pick.checked:
        return result(check, "unknown", "The seller was not checked.", pick)
    concerns = [text for text, _, about in seller_concerns(pick) if about == "seller"]
    if concerns:
        return result(check, "bad", " ".join(concerns), pick, weigh(REGISTER if "website" in concerns[-1] else CLAIM, pick))
    age = f" The website is {pick.domain_age_years} years old." if pick.domain_age_years else ""
    if not pick.seller:
        return result(check, "caution", f"The page does not name the seller.{age}", pick, weigh(REGISTER if age else CLAIM, pick, weak=not age))
    rated = f", rated {pick.seller_rating:g}" if pick.seller_rating else ""
    return result(check, "good", f"Sold by {pick.seller}{rated}.{age}", pick, weigh(CLAIM, pick))


def returns_and_warranty(pick):
    check = "Returns and warranty"
    if not pick.returns:
        return result(check, "unknown", "The page does not state a return policy." if pick.checked else "Not checked.", pick)
    concern = next(((text, points) for text, points, about in seller_concerns(pick) if about == "returns"), None)
    clothes = is_fashion(pick)  # clothes have no warranty
    warranty = f" {pick.warranty.rstrip('.')}." if pick.warranty else "" if clothes else " No warranty stated."
    evidence = weigh(CLAIM, pick)
    if concern:
        return result(check, "bad" if concern[1] >= 25 else "caution", concern[0] + warranty, pick, evidence)
    return result(check, "good" if pick.warranty or clothes else "caution", f"{pick.returns[:80].rstrip('.')}.{warranty}", pick, evidence)


def extra_costs(pick):
    check = "Extra costs"
    if not pick.checked and not pick.own_tab:
        return result(check, "unknown", "Its page was not opened.", pick)
    offers = " Card and bank offers are not counted in the price." if pick.offers else ""
    if pick.fees:
        return result(check, "caution", f"{', '.join(pick.fees)}{', counted in the price here' if pick.price_on_page else ''}.{offers}", pick, weigh(basis_of(pick), pick))
    return result(check, "good", f"No extra fee shown on the page.{offers}", pick, weigh(basis_of(pick), pick))


def your_size(pick):
    """Only for clothes and shoes."""
    if not is_fashion(pick):
        return None
    check = "Your size"
    if pick.your_size:
        there = pick.your_size["in_stock"]
        return result(check, "good" if there else "bad", f"Size {pick.your_size['size']} is {'offered' if there else 'not available'}.", pick, weigh(basis_of(pick), pick))
    offered = [s["size"] for s in pick.sizes or [] if s["in_stock"]]
    if not offered:
        return result(check, "unknown", "The sizes could not be read on the page.", pick)
    return result(check, "unknown", f"Add your size in Settings to check it. Offered: {', '.join(offered[:8])}.", pick)


# ---------- How firm is it? ----------

def how_firm(listings, products, priority, pick) -> dict:
    """The decision again under slightly different circumstances. Which other offers would win?"""
    for_rating, for_price = WEIGHTS[priority]

    def pick_with(changed, weights=priority, trust=0.5):
        return choose(changed, rank_options(changed, weights, trust)["products"])[2].id

    picks = [
        *(pick_with(listings, trust=trust) for trust in (0.4, 0.6)),
        *(pick_with(listings, (for_rating + d, for_price - d)) for d in (-0.1, 0.1)),
        *(pick_with([replace(x, price=exact_round(x.price * 0.98)) if x is l else x for x in listings]) for l in listings if l is not pick),
    ]
    by_id = {l.id: l for l in listings}
    rivals = [l for l in (by_id[id] for id in dict.fromkeys(picks))
              if l is not pick and not (l.store == pick.store and l.price == pick.price and l.model == pick.model)]  # a store can list one item twice
    if not rivals:
        return {"close_call": False, "firmness": "Firm: it stays the same if another price drops by 2%, or if price, rating and seller count a little more or less." if len(listings) > 1 else "There was nothing to compare it with."}
    names = [f"{f'{l.model} at ' if l.model and l.model != pick.model else ''}{l.store} ({rupees(l.price)})" for l in rivals[:2]]
    return {"close_call": True, "firmness": f"Close call: {' and '.join(names)} {'are' if len(rivals) > 1 else 'is'} about as good."}


def what_could_change(listings, priority, product, pick, unknown) -> list[str]:
    """At most three things that would change the decision, each worked out by deciding again."""
    by_id = {l.id: l for l in listings}

    def wins_with(rival, **change):
        changed = [replace(l, **change) if l is rival else l for l in listings]
        return choose(changed, rank_options(changed, priority)["products"])[2].id == rival.id

    rivals = [by_id[s["listing_id"]] for s in product["sellers"] if s["listing_id"] != pick.id]
    lines = [f"If {l.store} confirms that you can return it, {l.store} wins at {rupees(l.price)}."
             for l in rivals if not l.returns and l.price <= pick.price and wins_with(l, returns="7 days return", checked=True)]
    closest = next((l for l in rivals if l.checked and l.in_stock is not False and l.store != pick.store), None)
    if closest:
        for off in range(1, 16):
            lower = floor(closest.price * (100 - off) / 100)
            if wins_with(closest, price=lower):
                lines.append(f"If {closest.store} drops to about {rupees(lower)} ({off}% less), it wins.")
                break
    lines += [f"{c['check']} is unknown: look at it on the page before you pay." for c in unknown if c["check"] != "Price"]
    return lines[:3]


# ---------- Details ----------

def fee_note(l) -> dict:
    """The page shows a lower price if fees come on top."""
    if not l.price_on_page:
        return {}
    return {"price_includes": f"{rupees(l.price_on_page)} on the page and {rupees(l.price - l.price_on_page)} in fees"}


def open_page_note(open_page, pick) -> dict:
    difference = open_page.price - pick.price
    deal = open_page.deal or {}
    note = {"price": open_page.price, **fee_note(open_page)}
    if open_page is not pick:
        note["recommended_is"] = f"{rupees(abs(difference))} {'cheaper' if difference > 0 else 'more expensive'}" if difference else "the same price"
    note["deal"] = deal.get("verdict", "not tested")
    if deal:
        proof = next((f for f in deal["findings"] if deal["verdict"] == "misleading" and re.search("restarted|became", f)), None)
        note["finding"] = proof or deal["findings"][-1]
    return note


def colour_note(open_page, pick, group) -> str:
    """The same model in another colour can have another price. Say so, and give the best price in the colour of the open page."""
    low = cheapest([l for l in group if not other_colour(open_page, l)])
    colour = re.sub(r"^\W+", "", (pick.colour or "").replace(pick.model or "", ""))[:30]
    return f"This offer is another colour than your page{f' ({colour})' if colour else ''}. In the colour of your page the lowest price is {rupees(low.price)} at {low.store}."


def related_offers(related, article, group) -> dict:
    """The same article in other colours, and offers that look the same but were not proven. The user can judge those by the photos."""
    def row(l):
        return {"listing_id": l.id, "store": l.store, "price": l.price}

    colours = [{**row(l), "colour": l.colour or "another colour"} for l in related if l.other_colour_of == article][:4]
    alike = sorted((l for l in related if l.looks_like == article and l.store not in {g.store for g in group}), key=lambda l: -l.likeness)
    closest = {}  # one per store
    for l in alike:
        closest.setdefault(l.store, {**row(l), "not_proven": l.why})
    return {**({"other_colours": colours} if colours else {}), **({"looks_alike": list(closest.values())[:3]} if closest else {})}


def alternative(p) -> dict:
    offer = p["sellers"][0]
    return {"product": p["product"], "store": offer["store"], "listing_id": offer["listing_id"], "price": offer["price"], "rating": p["rating"], "product_score": p["product_score"]}


def catch_of(l) -> str:
    concerns = [text for text, _, _ in seller_concerns(l)]
    return " ".join(concerns) or ("it scored slightly lower." if l.checked else "its seller was not checked.")


def cheaper_before(l) -> str | None:
    """Only from prices this browser recorded itself: at least a week of them, and a clearly lower one."""
    history = l.history or []
    if len(history) < 3 or history[-1]["at"] - history[0]["at"] < 7 * DAY:
        return None
    low = min(history, key=lambda h: h["price"])
    if low["price"] > (l.price_on_page or l.price) * 0.95:
        return None
    day = datetime.fromtimestamp(low["at"])
    return f"It was {rupees(low['price'])} on {day.day} {day:%b}."


def what_to_do(product, pick, open_page, group, untried) -> list[str]:
    """What the agent can still find out. Things it already tried without success are not asked for again."""
    by_id = {l.id: l for l in group}
    steps = []
    stores = untried(pick.model) if pick.model else []
    if stores:
        how = f"Call find_same_item there with listing_id {pick.first_seen}." if pick.article else "Call search_store there with this model."
        steps.append(f"{product['product']} was not searched in {' and '.join(stores)} yet. {how}")
    best = next(s for s in product["sellers"] if s["listing_id"] == pick.id)
    unchecked = [s for s in product["sellers"] if not by_id[s["listing_id"]].check_tried and not s["seller_checked"]]

    def could_win(margin):
        return [s for s in unchecked if s is best or s["score_if_all_is_well"] > best["seller_score"] - margin]

    if could_win(0):  # the runners-up too: a check can lower the best one
        ids = [s["listing_id"] for s in could_win(10)]
        steps.append(f"{' and '.join(ids)} could rank first, but the seller was not checked. Call check_retailer{f' for all {len(ids)} in one turn' if len(ids) > 1 else ''}.")
    if open_page and not open_page.deal and not open_page.deal_tried:
        steps.append(f"The deal on the open page was not tested. Call test_deal with {open_page.id}.")
    unread = [l for l in group if l.rating_count and not l.reviews_tried]
    if unread and not any(l.reviews_read and l.reviews for l in group):
        most = max(unread, key=lambda l: (l.store in SHOW_REVIEWS, l.rating_count))
        tried = sum(l.reviews_tried for l in group)
        if not tried or (tried == 1 and most.store in SHOW_REVIEWS):  # a page without reviews: try one more, where there are many
            steps.append(f"No reviews of {product['product']} were read. Call read_reviews with {most.id}.")
    return steps
