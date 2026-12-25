"""What do you really pay? Three amounts that shops like to mix up:

you pay          price and fees. Everyone pays this, and only this counts when offers are compared
with your card   an offer for a bank that you named in Settings
not counted      offers with a condition that nobody checked: other cards, coupons, cashback, exchange, EMI
"""
import re

from .calc import fees_of
from .match import find_in, rx
from .money import exact_round, rupees

KINDS = {
    "EMI": rx(r"\bemis?\b|₹\s*[\d,]+ x \d+|/mo(nth)?\b"),
    "exchange": rx(r"exchange"),
    "cashback": rx(r"cashback"),
    "coupon": rx(r"coupon|use code|promo"),
    "card": rx(r"card|bank|upi"),
}
AMOUNT = rx(r"(up ?to\s*)?(?:₹|rs\.?)\s*(\d[\d,]*(?:\.\d+)?)")
FINAL = rx(r"\b(you pay|pay|get (it|this)( at| for)?|price|now at|for only)\W{0,3}(just )?$")  # "You pay ₹1,074 with coupon": a price, not a saving
MINIMUM = rx(r"(min(imum)?\.?|above|over|orders? of|purchase of)[^₹]{0,25}$")


def read_offer(text: str, price: float = 0) -> dict:
    """"Upto ₹419.00 cashback … ICICI Bank Credit Cards" -> {kind: 'cashback', saves: 419, at_most: True, …}. `price`: without the offer."""
    kind = find_in(KINDS, text) or "condition not stated"
    amounts = [m for m in AMOUNT.finditer(text) if not MINIMUM.search(text[:m.start()])]
    offer = {"offer": text[:110], "kind": kind}
    if amounts and kind != "EMI":
        amount = float(amounts[0][2].replace(",", ""))
        saves = price - amount if FINAL.search(text[:amounts[0].start()]) else amount
        if saves > 0:
            offer |= {"saves": exact_round(saves, 2), "at_most": bool(amounts[0][1])}
    return offer


def of_another_product(text: str, price: float) -> bool:
    """"You pay ₹6,199 with coupon" or "You pay ₹34,989 with coupon" next to headphones for ₹23,499: the price of something else that the page advertises."""
    found = AMOUNT.search(text)
    if not found or not FINAL.search(text[:found.start()]):
        return False
    amount = float(found[2].replace(",", ""))
    return amount < price / 2 or (amount > price and not KINDS["EMI"].search(text))  # only paying in parts can cost more than the price


def offers_of(l) -> list[dict]:
    """The offers on a page. Pages repeat themselves: the same kind and amount counts once."""
    found = {}
    for offer in (read_offer(text, l.price_on_page or l.price) for text in l.offers or []):
        found.setdefault((offer["kind"], offer.get("saves")) if "saves" in offer else offer["offer"], offer)
    return list(found.values())


def your_banks(cards: str | None) -> list[str]:
    """"HDFC credit card, SBI" -> ["hdfc", "sbi"]"""
    names = (rx(r"\b(credit|debit|card|cards|bank)\b").sub("", part).strip().lower() for part in (cards or "").split(","))
    return [n for n in names if n]


def payable(l, cards: str | None = None) -> dict:
    """The three amounts for one listing. `l.price` may already include the fees (see with_fees in tools.py)."""
    listed = l.price_on_page or l.price
    you_pay = listed + fees_of(l)
    offers = offers_of(l)
    yours = [o for o in offers if o.get("saves") and any(re.search(rf"\b{re.escape(bank)}\b", o["offer"].lower()) for bank in your_banks(cards))]
    best = max(yours, key=lambda o: o["saves"], default=None)  # shops accept one card offer, not several
    return {
        "listed_price": listed,
        **({"fees": you_pay - listed} if you_pay > listed else {}),
        "you_pay": you_pay,
        **({"with_your_card": you_pay - best["saves"], "card_offer": best["offer"], "at_most": best["at_most"]} if best else {}),
        "not_counted": [o for o in offers if o is not best],
    }


def lowest_possible(l) -> tuple[float, dict] | None:
    """The price with the best single offer, if you meet its condition. EMI plans and exchanges are not discounts."""
    offers = [o for o in offers_of(l) if o.get("saves") and o["kind"] not in ("EMI", "exchange") and o["saves"] < l.price / 2]  # more than half off is a misread text
    if not offers:
        return None
    best = max(offers, key=lambda o: o["saves"])
    return l.price - best["saves"], best


def offer_note(pick, group: list, cards: str | None = None) -> str | None:
    """Could an offer that is not counted make another store cheaper? Say so, and leave it to the user."""
    mine = payable(pick, cards).get("with_your_card", pick.price)
    with_card = [(p["with_your_card"], l, p) for l in group if "with_your_card" in (p := payable(l, cards))]
    price, l, p = min(with_card, key=lambda x: x[0], default=(None, None, None))
    if l is not None and l is not pick and price < mine:
        return f"With your card, {l.store} could cost {rupees(price)}, less than here ({p['card_offer']}). Check at the checkout that it applies."
    if l is pick:
        return f"With your card it could cost {rupees(price)} ({p['card_offer']}). Check at the checkout that it applies."
    rivals = [(found[0], x, found[1]) for x in group if x.store != pick.store and (found := lowest_possible(x)) and found[0] < pick.price]
    if not rivals:
        return None
    price, l, offer = min(rivals, key=lambda x: x[0])
    needs = {"card": "a certain card", "cashback": "a certain payment method, and comes later as credit", "coupon": "a coupon"}.get(offer["kind"], "something the page does not explain")
    return f"{l.store} could cost {rupees(price)} with an offer (\"{offer['offer'][:70]}\"). It is not counted, because it needs {needs}."
