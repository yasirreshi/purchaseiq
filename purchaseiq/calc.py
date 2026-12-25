"""Everything that must be exact is worked out here, in plain code, never by the LLM:
what does it really cost, is the deal real, which option scores best. (match.py: is it the same product?)
"""
import re
from collections import Counter
from statistics import median

from .match import condition
from .money import exact_round, rupees

# ---------- What does it really cost? ----------

def yearly_interest(price: float, monthly: float, months: int) -> float:
    """The yearly interest rate, in percent, at which `months` payments of `monthly` pay back `price`."""
    if monthly * months <= price:
        return 0
    low, high = 0.0, 1.0  # a month; 1 is 100%
    for _ in range(60):
        rate = (low + high) / 2
        paid_back = monthly * (1 - (1 + rate) ** -months) / rate
        if paid_back > price:
            low = rate
        else:
            high = rate
    return exact_round(low * 12 * 100, 1)


def true_cost(price, delivery_fee=0, offer_discount=0, emi_monthly=None, emi_months=None) -> dict:
    everyone = price + delivery_fee
    result = {"price": price, "delivery_fee": delivery_fee, "everyone_pays": everyone}
    if offer_discount:
        result["with_offer"] = everyone - offer_discount
    if emi_monthly and emi_months:
        total = emi_monthly * emi_months + delivery_fee
        result["emi"] = {
            "total_paid": total,
            "extra_over_paying_now": total - everyone,
            "yearly_interest_percent": yearly_interest(price, emi_monthly, emi_months),
        }
    return result


CONDITIONAL_FEE = re.compile(r"below|under|above|over|less than|more than|up ?to|orders?\b|\bif\b|free|optional", re.I)


def fees_of(l) -> int:
    """Fees that everyone pays on top of the price, e.g. "+₹149 Protect Promise Fee". Not those with a condition: "₹40 fee on orders below ₹499"."""
    found = {}  # by name, because a page can show one fee twice
    for fee in l.fees or []:
        if CONDITIONAL_FEE.search(fee):
            continue
        amount = re.search(r"₹\s*([\d,]+)", fee)
        found[re.sub("[^a-z]", "", fee.lower())] = int(amount[1].replace(",", "") or 0) if amount else 0
    return sum(found.values())


# ---------- Is the deal real? ----------

def judge_deal(first, second, others: list, history: list | None = None) -> dict:
    """Compare two readings of the same page with each other, and with the other listings of the same product."""
    findings = []
    misleading = False
    countdown = stock = None

    if first.timer and second.timer:
        ends = [r.read_at + r.timer["seconds_left"] for r in (first, second)]
        moved = exact_round(ends[1] - ends[0])
        misleading = moved > 5
        countdown = "restarted" if misleading else "steady"
        findings.append(
            f"The countdown restarted: after a reload it ends {moved} seconds later than before. A real deadline does not move." if misleading
            else "The countdown kept the same end time after a reload.")
    else:
        findings.append("No countdown timer found.")

    left = [int(n[0]) if (n := re.search(r"\d+", r.stock_note or "")) else None for r in (first, second)]
    if all(left):
        misleading = misleading or left[1] > left[0]
        stock = "rose" if left[1] > left[0] else "steady"
        findings.append(f'The stock message changed after a reload: "{first.stock_note}" became "{second.stock_note}".' if left[0] != left[1]
                        else f'The stock message stayed the same: "{first.stock_note}".')

    if first.price != second.price:
        findings.append(f"The price changed after a reload: {rupees(first.price)} became {rupees(second.price)}.")

    # A discount is counted from the MRP, so an MRP that no other store states makes it look bigger.
    mrps = [l.mrp for l in others if l.mrp]
    if first.mrp and mrps and first.mrp > max(mrps) * 1.05:
        findings.append(f"The MRP on this page is {rupees(first.mrp)}, but other stores state at most {rupees(max(mrps))}. That makes the discount look bigger.")

    lowest = min(history or [], key=lambda h: h["price"], default=None)
    if lowest and lowest["price"] < first.price:
        findings.append(f"This browser has recorded a lower price for it before: {rupees(lowest['price'])}.")

    claimed = exact_round((1 - first.price / first.mrp) * 100) if first.mrp else None
    real = None
    if others:
        real = exact_round((1 - first.price / median(l.price for l in others)) * 100)
        claim = "No discount is claimed" if claimed is None else f"The page claims {claimed}% off its MRP"
        against = f"the middle price of {len(others)} other listings of this product" if len(others) > 1 else "the only other listing found of this product"
        gap = f"{abs(real)}% {'cheaper' if real > 0 else 'more expensive'}" if real else "equally expensive"
        findings.append(f"{claim}. Against {against}, it is {gap}.")
    else:
        findings.append("No other price for this product is known, so the discount could not be checked.")

    verdict = "not enough data"
    if misleading:
        verdict = "misleading"
    elif real is not None:
        verdict = "good price" if real >= 5 else "overpriced" if real <= -5 else "ordinary price"
    return {"verdict": verdict, "claimed_discount_percent": claimed, "discount_against_other_stores_percent": real, "findings": findings,
            "countdown": countdown, "stock": stock}


# ---------- Do the reviews look normal? ----------

def review_signals(reviews: list[dict]) -> list[str]:
    """Patterns worth a second look. They are signals, not proof that a review is fake."""
    if not reviews:
        return ["This page shows no reviews."]
    if len(reviews) < 5:
        return [f"Only {len(reviews)} reviews are visible, too few to judge a pattern."]

    def share(test) -> float:
        return sum(1 for r in reviews if test(r)) / len(reviews)

    most_a_day = max(Counter(r.get("date") or "" for r in reviews).values())
    signals = []
    if share(lambda r: r["stars"] == 5) > 0.9:
        signals.append("More than 90% of the visible reviews give 5 stars.")
    if share(lambda r: len(r["text"]) < 40) > 0.5:
        signals.append("More than half of the visible reviews are only a few words long.")
    if most_a_day >= 3 and most_a_day / len(reviews) > 0.5:
        signals.append("More than half of the visible reviews were written on the same day.")
    if any(r.get("verified") is not None for r in reviews) and share(lambda r: r.get("verified")) < 0.5:
        signals.append("Fewer than half of the visible reviews are from verified buyers.")
    return signals or ["No unusual pattern in the visible reviews."]


# ---------- What should worry you about this listing? ----------

def seller_concerns(l) -> list[tuple[str, int, str]]:
    """Each concern: (text, how many points it costs, what it is about)."""
    returns = l.returns or ""
    concerns = []
    if re.search(r"non-?returnable", returns, re.I):
        concerns.append(("Cannot be returned.", 25, "returns"))
    elif re.search("not permitted", returns, re.I) or (re.search("replacement", returns, re.I) and not re.search(r"refund|\breturn", returns, re.I)):
        concerns.append(("Only replacement, no refund.", 8, "returns"))
    elif l.checked and not returns:
        concerns.append(("The page does not state a return policy.", 15, "returns"))  # unknown: worse than a replacement, better than nothing
    if l.seller_rating and l.seller_rating < 4:
        concerns.append((f"The seller is rated only {l.seller_rating:g}.", 20, "seller"))
    if l.checked and not l.seller:
        concerns.append(("The page does not name the seller.", 10, "unnamed"))  # unknown: worse than a good seller, better than a bad one
    if l.domain_age_years is not None and l.domain_age_years < 1:
        concerns.append(("The website is less than a year old.", 35, "seller"))
    if l.in_stock is False:
        concerns.append(("Out of stock.", 50, "stock"))
    if l.your_size and l.your_size["in_stock"] is False:
        concerns.append((f"Your size {l.your_size['size']} is not available.", 50, "stock"))
    if l.deal and l.deal["verdict"] == "misleading":
        concerns.append(("Its deal claims are misleading.", 30, "deal"))
    if condition(l.title) != "new":
        concerns.append((f"This is {condition(l.title)}, not new.", 30, "product"))
    return concerns


# ---------- Which option is best? ----------

UNCHECKED = 60  # starting trust of a seller that check_retailer has not looked at
WEIGHTS = {"balanced": (0.6, 0.4), "quality": (0.8, 0.2), "price": (0.3, 0.7)}  # (rating, price)


def rank_options(listings: list, priority="balanced", trust: float = 0.5) -> dict:
    """Two separate questions: which product, then which seller of that product.

    Listings with the same `model` are the same product. The order of `listings` never matters.
    priority   a name from WEIGHTS, or the two weights themselves
    trust      how much the seller's trust counts next to the price (decision.py tries other values)
    """
    groups: dict[str, list] = {}
    for l in listings:
        groups.setdefault(l.model or l.id, []).append(l)
    cheapest = min(l.price for l in listings)
    products = [rank_sellers(group, cheapest, priority, trust) for group in groups.values()]
    products.sort(key=lambda p: (-p["product_score"], p["lowest_price"], p["product"]))
    if len(products) == 1:
        return {"products": products}

    def pick(p, seller=None):
        s = seller or p["sellers"][0]
        return f"{p['product']} from {s['store']} ({s['listing_id']}) at {rupees(s['price'])}"

    well_rated = [p for p in products if (p["rating"] or 0) >= 4]
    budget = min(well_rated, key=lambda p: p["lowest_price"], default=None)
    return {
        "products": products,
        "best_overall": pick(products[0]),
        "best_value": pick(max(products, key=lambda p: p["value"])),
        "budget": pick(budget, min(budget["sellers"], key=lambda s: s["price"])) if budget else "none: no compared product has a rating of 4.0 or more",
    }


def rank_sellers(group: list, cheapest: float, priority, trust: float) -> dict:
    """Score one product, and the offers for it."""
    # Two listings in one store that show the same ratings (often two colours) count once.
    rated = {(l.store, l.rating, l.rating_count): l for l in group if l.rating and l.rating_count}.values()
    count = sum(l.rating_count for l in rated)
    lowest = min(l.price for l in group)
    # A rating from few people is pulled towards 4.0, so 5.0 from 3 people does not beat 4.5 from 5,000.
    rating = (sum(l.rating * l.rating_count for l in rated) + 4 * 50) / (count + 50) if count else None
    rating_score = max(0, ((3.5 if rating is None else rating) - 3) / 2) * 100  # unknown counts as below average, and is shown as unknown
    price_score = cheapest / lowest * 100

    def score(p):
        for_rating, for_price = WEIGHTS[p] if isinstance(p, str) else p
        return exact_round(for_rating * rating_score + for_price * price_score)

    sellers = []
    for l in group:
        concerns = seller_concerns(l)
        penalty = sum(points for _, points, _ in concerns)

        def seller_score(start):
            return exact_round((1 - trust) * (lowest / l.price) * 100 + trust * max(0, start - penalty))

        sellers.append({
            "listing_id": l.id,
            "store": l.store,
            "price": l.price,
            "price_on_page": l.price_on_page,  # only if fees come on top
            "seller_score": seller_score(100 if l.checked else UNCHECKED),  # unknown is not the same as good
            "score_if_all_is_well": None if l.checked else seller_score(100),
            "seller_checked": bool(l.checked),
            "concerns": [text for text, _, _ in concerns],
        })
    sellers.sort(key=lambda s: (-s["seller_score"], s["price"], s["listing_id"]))
    return {
        "product": group[0].model or group[0].title[:60],
        "rating": exact_round(rating, 1) if rating else None,
        "rating_count": count,
        "lowest_price": lowest,
        "product_score": score(priority),
        "value": score("price"),
        "sellers": sellers,
    }
