"""How good is the evidence? Every finding says what it rests on, who confirms it, how old it is and how far to trust it.

A finding is only as good as its source: a price that was read a minute ago on the store's own page is strong,
a seller rating is the store's claim about itself, and a review is one buyer's opinion.
"""
import time

from .match import rx
from .money import rupees

FRESH = 30 * 60  # seconds; after that, prices count as old
LEVELS = ["low", "medium", "high"]

# What a finding can rest on, and how far one such source is trusted.
PAGE = "read on the store's page"
SEARCH = "seen in search results only"
CLAIM = "stated by the store"
BUYERS = "written by buyers"
REGISTER = "public domain register"
CODE = "compared by our code"
YOU = "confirmed by you"
TRUST = {PAGE: "high", SEARCH: "medium", CLAIM: "medium", BUYERS: "medium", REGISTER: "high", CODE: "high", YOU: "high"}


def weigh(basis: str, *listings, stores: int = 1, conflict: bool = False, weak: bool = False) -> dict:
    """The evidence behind one finding.

    stores    how many stores say the same; two or more confirm each other
    conflict  the sources contradict each other
    weak      too little of it, for example only a few ratings
    """
    level = LEVELS.index(TRUST[basis])
    if stores > 1:
        level += 1
    old = [l for l in listings if age(l) > FRESH]
    if old:
        level -= 1
    if conflict or weak:
        level = 0
    return {
        "basis": basis,
        "verified": "the stores disagree" if conflict else f"{stores} stores" if stores > 1 else "one source",
        "confidence": LEVELS[max(0, min(level, 2))],
        **({"old": f"read {int(age(old[0]) / 60)} minutes ago"} if old else {}),
    }


def basis_of(listing) -> str:
    """Was the page itself opened, or was the offer only seen in search results?"""
    return PAGE if listing.read_at else SEARCH


def age(listing) -> float:
    """Seconds since the listing was last read."""
    return time.time() - (listing.read_at or listing.seen_at or time.time())


def overall(needed: list[dict], confidence: str) -> str:
    """The decision cannot be surer than the checks it needs: weak evidence for one of them lowers it by one step."""
    weak = any(c["evidence"]["confidence"] == "low" for c in needed if c.get("evidence"))
    return LEVELS[max(0, LEVELS.index(confidence) - weak)]


# ---------- What the store claims, and what we found ----------

AGREE = "stores agree"  # not "confirmed": stores copy the MRP and the warranty from the maker
NO_COST_EMI = rx(r"no[\s-]?cost emi")


def claims_of(listing, others: list) -> list[dict]:
    """The selling claims on a page, each confirmed, agreed by stores, exaggerated, contradicted or unverified. `others`: the same product in other listings."""
    claims = []

    def add(claim, status, how):
        claims.append({"claim": claim, "status": status, "how": how})

    deal = listing.deal or {}
    claimed, real = deal.get("claimed_discount_percent"), deal.get("discount_against_other_stores_percent")
    if claimed:
        if real is None:
            add(f"{claimed}% off", "unverified", "No price of another store to compare it with.")
        else:
            against = f"{real}% cheaper than" if real > 0 else f"{-real}% more expensive than" if real else "the same price as"
            status = "confirmed" if real >= claimed - 5 else "exaggerated" if real > -5 else "contradicted"  # from an MRP that nobody asks, every price is a discount
            add(f"{claimed}% off", status, f"It is {against} the other listings of this product.")
    if listing.mrp:
        mrps = {l.store: l.mrp for l in others if l.mrp and l.store != listing.store}
        same = [store for store, mrp in mrps.items() if abs(mrp - listing.mrp) <= listing.mrp * 0.01]
        if same:
            add(f"MRP {rupees(listing.mrp)}", AGREE, f"{' and '.join(same)} {'state' if len(same) > 1 else 'states'} the same.")
        elif mrps:
            add(f"MRP {rupees(listing.mrp)}", "contradicted", ", ".join(f"{store} states {rupees(mrp)}" for store, mrp in mrps.items()) + ".")
        else:
            add(f"MRP {rupees(listing.mrp)}", "unverified", "No other store states one.")
    if deal.get("countdown"):
        add("The offer ends soon", "contradicted" if deal["countdown"] == "restarted" else "unverified",
            "The countdown restarted when the page was loaded again." if deal["countdown"] == "restarted" else "The countdown kept its end time; what happens after it is not known.")
    if listing.stock_note:
        changed = deal.get("stock") == "rose"
        add(listing.stock_note, "contradicted" if changed else "unverified", "The number went up when the page was loaded again." if changed else "Only the store knows its stock.")
    if listing.emi:
        extra = listing.emi["extra_over_paying_now"]
        if any(NO_COST_EMI.search(offer) for offer in listing.offers or []):
            add("No cost EMI", "contradicted" if extra > 0 else "confirmed", f"The plan that was calculated costs {rupees(extra)} more than paying now." if extra > 0 else "The payments add up to the price.")
    if listing.warranty:
        months = warranty_months(listing.warranty)
        stated = {l.store: warranty_months(l.warranty) for l in others if l.store != listing.store and warranty_months(l.warranty)}
        same = [store for store, n in stated.items() if n == months]
        if same:
            add(listing.warranty.rstrip("."), AGREE, f"{' and '.join(same)} {'state' if len(same) > 1 else 'states'} the same.")
        elif stated:
            add(listing.warranty.rstrip("."), "contradicted", ", ".join(f"{store} states {n} months" for store, n in stated.items()) + ".")
        else:
            add(listing.warranty.rstrip("."), "unverified", "Only this store states it.")
    return claims


def warranty_months(text: str | None) -> int | None:
    found = rx(r"(\d+)\s*-?\s*(year|month)").search(text or "")
    return int(found[1]) * (12 if found[2].lower() == "year" else 1) if found else None
