"""Is it a good product, and not just a cheap one? What matters differs per category, so each has its own key facts.

Nothing is tested here and no quality score is invented. There are two sources: what the stores state (do they agree?)
and what buyers write (what do they praise, criticise, and report as broken?).
"""
import re
from dataclasses import dataclass

from .match import is_fashion, plain, rx, size_label, sizes
from .money import rupees


@dataclass(frozen=True)
class Category:
    name: str
    title: re.Pattern  # words in the title
    facts: dict[str, re.Pattern]  # what matters: name -> how stores call it
    themes: tuple[str, ...]  # what buyers write about


BATTERY_LIFE = rx(r"battery (average )?life|play ?(back|time)|battery backup|talk ?time")
WATER = rx(r"water ?(proof|resist)|\bip ?rating|ingress")
WEIGHT = rx(r"^(item |net |product )?weight( \(?g(rams)?\)?)?$")
SCREEN = rx(r"(display|screen) size")
MEMORY, STORAGE = rx(r"\bram\b"), rx(r"internal storage|\bssd|storage capacity|\brom\b|hard (disk|drive) (size|capacity)")
PROCESSOR = rx(r"processor( name| type| brand)?$|\bcpu model|chipset")
ENERGY = rx(r"(energy|star|bee).{0,12}rating|energy efficiency")
GADGET = ("battery", "display", "camera", "speed", "heat", "sound", "build", "connection", "value")

CATEGORIES = [
    Category("headphones", rx(r"head ?phones?|ear ?buds?|earphones?|neck ?band|headset|\btws\b"), {
        "battery life": BATTERY_LIFE, "noise cancelling": rx(r"noise.?cancel|noise control"), "weight": WEIGHT,
        "Bluetooth": rx(r"bluetooth version"), "water resistance": WATER, "driver size": rx(r"driver (size|unit)"),
    }, ("sound", "noise cancelling", "battery", "comfort", "build", "connection", "calls", "value")),
    Category("speaker", rx(r"speakers?\b|sound ?bar"), {
        "battery life": BATTERY_LIFE, "output power": rx(r"(output|speaker).*(power|wattage)|^power output|rms|wattage"), "water resistance": WATER,
        "weight": WEIGHT, "Bluetooth": rx(r"bluetooth version"),
    }, ("sound", "battery", "build", "connection", "value")),
    Category("watch", rx(r"smart ?watch"), {"battery life": BATTERY_LIFE, "screen": SCREEN, "water resistance": WATER, "GPS": rx(r"\bgps\b")}, GADGET),
    Category("laptop", rx(r"laptop|notebook|macbook"), {
        "processor": PROCESSOR, "memory": MEMORY, "storage": STORAGE, "screen": SCREEN, "weight": WEIGHT, "battery life": BATTERY_LIFE,
    }, GADGET),
    Category("phone or tablet", rx(r"\biphone|smart ?phone|\bmobile\b|\b5g\b|\btab(let)?\b|\bipad\b|galaxy|redmi|oneplus"), {
        "memory": MEMORY, "storage": STORAGE, "battery": rx(r"battery (capacity|power)"), "screen": SCREEN, "processor": PROCESSOR, "camera": rx(r"(primary|rear|main).*camera"),
    }, GADGET),
    Category("television", rx(r"\btv\b|television"), {
        "screen": SCREEN, "resolution": rx(r"resolution"), "refresh rate": rx(r"refresh rate"), "sound": rx(r"(sound|speaker|audio).*(output|power|watt)"),
    }, ("display", "sound", "speed", "connection", "build", "value")),
    Category("home appliance", rx(r"refrigerator|fridge|washing machine|air conditioner|\bac\b|microwave|geyser|air fryer|purifier|vacuum"), {
        "capacity": rx(r"capacity"), "energy rating": ENERGY, "noise": rx(r"noise"), "power": rx(r"wattage|power consumption"),
    }, ("cooling", "noise", "build", "value")),
]
CLOTHES = Category("clothes and shoes", rx(r"$^"), {"fabric": rx(r"^(fabric|material)$"), "fit": rx(r"^fit$")}, ("fit", "fabric", "colour", "comfort", "build", "value"))
OTHER = Category("product", rx(r""), {"weight": WEIGHT, "power": rx(r"wattage|^power"), "capacity": rx(r"capacity")}, ("sound", "display", "battery", "comfort", "build", "connection", "value"))


def category_of(l) -> Category:
    return CLOTHES if is_fashion(l) else next((c for c in CATEGORIES if c.title.search(l.title)), OTHER)


# ---------- What the stores state ----------

UNITS = [  # unit, how it is written, factor
    ("hours", r"hours?|hrs?|h\b", 1), ("hours", r"minutes?|mins?", 1 / 60), ("hours", r"days?", 24),
    ("grams", r"kgs?|kilograms?", 1000), ("grams", r"g\b|gms?|grams?", 1),
    ("mAh", r"mah", 1), ("GB", r"tb", 1024), ("GB", r"gb", 1), ("cm", r"inch(?:es)?|[\"”]", 2.54), ("cm", r"cms?|centimet\w+", 1), ("mm", r"mm|millimet\w+", 1),
    ("Hz", r"hz|hertz", 1), ("watt", r"w\b|watts?", 1), ("litre", r"l\b|ltrs?|lit(?:re|er)s?", 1), ("star", r"stars?", 1),
]
MEASURES = [(name, rx(rf"(\d+(?:\.\d+)?)\s*[+-]?\s*(?:{unit})(?![a-z])"), factor) for name, unit, factor in UNITS]


def measures(value: str) -> dict[str, list[float]]:
    """"30 hrs with ANC, 50 without" -> {'hours': [30]}"""
    found: dict[str, list[float]] = {}
    for name, pattern, factor in MEASURES:
        found.setdefault(name, []).extend(float(n) * factor for n in pattern.findall(value))
    return {name: numbers for name, numbers in found.items() if numbers}


def disagree(a: str, b: str) -> bool:
    """Only a measured value can clash: "30 Hours" and "50 hrs". Other wording is not a contradiction."""
    x, y = measures(a), measures(b)
    return any(not any(abs(n - m) <= 0.05 * max(n, m) for n in x[unit] for m in y[unit]) for unit in x if unit in y)


def in_title(l, name: str) -> str | None:
    """Often only the title says it: "… 30+ Hours, 20 W, 8 GB RAM, 128 GB …"."""
    size = sizes(l.title)
    units = {"memory": ["ram"], "storage": ["storage"], "screen": ["inch"], "capacity": ["litre", "kg", "ton"]}.get(name, [])
    if found := {unit: size[unit] for unit in units if unit in size}:
        return size_label(found)
    pattern = {"battery life": r"\b\d+\s*\+?\s*-?\s*(?:hours?|hrs?|h)\b", "output power": r"\b\d+\s*w(?:atts?)?\b"}.get(name)
    match = pattern and rx(pattern).search(l.title)
    return match[0] if match else None


def stated(l, name: str, pattern: re.Pattern) -> str | None:
    """What one listing states about a key fact: in its specification table, on the page (clothes) or in its title."""
    rows = sorted((key, value) for key, value in (l.specs or {}).items() if pattern.search(key) and not re.search("pack", key, re.I))
    if rows:
        return min(rows, key=lambda row: len(row[0]))[1]
    if name in ("fabric", "fit"):
        return getattr(l, name)
    return in_title(l, name)


def agree(a: str, b: str) -> bool:
    return plain(a) in plain(b) or plain(b) in plain(a) or (bool(measures(a).keys() & measures(b).keys()) and not disagree(a, b))


def product_facts(group: list) -> list[dict]:
    """The key facts of one product, and whether the stores agree on them. Two colours in one store are one source."""
    facts = []
    for name, pattern in category_of(group[0]).facts.items():
        values = {}
        for l in group:
            if value := stated(l, name, pattern):
                values.setdefault(l.store, value)
        if not values:
            continue
        first, *rest = values.items()
        clash = [store for store, value in rest if disagree(first[1], value)]
        if len(values) == 1:
            verified = f"stated by {first[0]} only"
        else:
            verified = "the stores disagree" if clash else f"{len(values)} stores agree" if all(agree(first[1], v) for _, v in rest) else f"stated by {len(values)} stores, in other words"
        facts.append({
            "fact": name,
            "value": first[1] if not clash else "; ".join(f"{value} ({store})" for store, value in values.items()),
            "verified": verified,
        })
    return facts


# ---------- What buyers write ----------

THEMES = {
    "sound": r"sound\w*|audio|bass|treble|vocals?|music",
    "noise cancelling": r"\banc\b|noise[\s-]?cancel\w*",
    "battery": r"battery|charg\w+|backup",
    "comfort": r"comfort\w*|uncomfort\w*|ear ?(pads?|cushions?)|clamp\w*|headbands?|hurts?|heav(y|ier)|light ?weight",
    "build": r"build|plastic|hinges?|sturdy|durab\w+|flimsy|stitch\w*|finish\w*",
    "connection": r"bluetooth|connect\w*|pairing|disconnect\w*",
    "calls": r"\bmic\b|microphones?|\bcalls?\b",
    "display": r"display|screen|brightness|picture",
    "camera": r"camera|photos?",
    "speed": r"performance|speed|lag\w*|hangs?|slow",
    "heat": r"heat(s|ing|ed)?\b",
    "cooling": r"cool(s|ing)\b",
    "noise": r"nois[ey]\w*|silent|quiet",
    "fit": r"\bfit\w*|\bsiz(e|ing)\b|\bloose|\btight",
    "fabric": r"fabric|cloth|material|cotton",
    "colour": r"colou?rs?|faded?",
    "value": r"value|worth|money|\bprice",
}
GOOD = rx(r"\b(good|great|best|excellent|amazing|awesome|lov(e|ed|ely)|perfect\w*|super\w*|clear|nice|fantastic|phenomenal|comfort(able|y)|premium|worth|value for money|impress\w*|soft|solid|sturdy|decent|outstanding|happy|satisf\w+|recommend\w*|light ?weight|lasts?|crisp|smooth\w*)\b")
BAD = rx(r"\b(bad|poor\w*|worst|terrible|awful|issues?|problems?|disappoint\w*|uncomfort\w*|cheap(ly)?|weak|drain\w*|broken?|defect\w*|fail\w*|stopped|hurts?|pain\w*|flimsy|lag\w*|disconnect\w*|fade[sd]?|torn|overpriced|waste|heavy|worse|muffled|tight|loose)\b")
NOT = rx(r"\b(not?|never|without|hardly|zero|isn'?t|wasn'?t|don'?t|doesn'?t|didn'?t|can'?t|won'?t)\b")
FAILURE = rx(r"stopped (working|charging)|(not|isn'?t|doesn'?t|don'?t) work(ing)?\b|\bdied\b|\bdead\b|defective|\bbroke\b|\bbroken\b|malfunction\w*|\bfaulty\b|won'?t (turn|charge|start|switch)")


def opinion(clause: str) -> int:
    """1 for praise, -1 for criticism, 0 if unclear. "No issues" is praise, "not good" is criticism."""
    good, bad = bool(GOOD.search(clause)), bool(BAD.search(clause))
    if good == bad:
        return 0
    return (1 if good else -1) * (-1 if NOT.search(clause) else 1)


def buyers_report(group: list) -> dict:
    """What the visible reviews of one product praise, criticise and report as broken. Each review counts once per theme."""
    reviews = {r["text"]: r for l in group if l.reviews_read for r in l.reviews or []}.values()
    themes = {name: rx(THEMES[name]) for name in category_of(group[0]).themes}
    praised, criticised = dict.fromkeys(themes, 0), dict.fromkeys(themes, 0)
    failures = 0
    for review in reviews:
        text = review["text"].replace("’", "'")
        liked, disliked = set(), set()
        for clause in rx(r"[.!?;,\n]+|\b(?:but|however|although|though)\b").split(text):
            view = opinion(clause)
            for name, words in themes.items():
                if view and words.search(clause):
                    (liked if view > 0 else disliked).add(name)
        for name in themes:
            praised[name] += name in liked
            criticised[name] += name in disliked
        failures += bool(FAILURE.search(text)) and (review.get("stars") or 0) <= 3

    def most(counts):
        return {name: n for name, n in sorted(counts.items(), key=lambda x: -x[1]) if n}

    return {"reviews_read": len(reviews), "praised": most(praised), "criticised": most(criticised), "failures": failures}


def in_words(counts: dict[str, int], n: int = 3) -> str:
    return ", ".join(f"{name} ({count})" for name, count in list(counts.items())[:n])


# ---------- Is another product better? ----------

def better_product(product: dict, products: list[dict]) -> dict | None:
    """The user looks at one product, but another one that was compared scores clearly higher."""
    top = products[0]
    if top is product or top["product_score"] - product["product_score"] < 5:
        return None
    offer, gap = top["sellers"][0], product["lowest_price"] - top["lowest_price"]
    why = [f"rated {top['rating'] or 'unknown'} against {product['rating'] or 'unknown'}"]
    if gap:
        why.append(f"{rupees(abs(gap))} {'cheaper' if gap > 0 else 'more expensive'}")
    return {"product": top["product"], "listing_id": offer["listing_id"], "store": offer["store"], "price": offer["price"],
            "why": f"score {top['product_score']} against {product['product_score']}: {', '.join(why)}"}


NOT_USEFUL = rx(r"model|contents|colou?r|age|quantity|number of|dimension|warranty|weight.*pack|package")


def compare_specs(names: list[str], products: list[dict], listing_of) -> list[dict]:
    """The specifications of different products side by side: first the ones the LLM finds important, then the key facts of
    the category, then others with numbers that differ. The values are the stores' own. What no page states stays "not stated".
    """
    compared = products[:4]
    groups = [[listing_of(s["listing_id"]) for s in p["sellers"]] for p in compared]
    specs = [[row for l in group for row in (l.specs or {}).items()] for group in groups]
    key_facts = category_of(groups[0][0]).facts

    def words(text):
        return re.findall(r"[a-z0-9]+", text.lower())

    def value_of(name, i):
        if name in key_facts:
            return next(filter(None, (stated(l, name, key_facts[name]) for l in groups[i])), None)
        rows = [(key, value) for key, value in specs[i] if all(w in words(key) for w in words(name))]
        if rows:
            return min(rows, key=lambda row: len(row[0]))[1]
        if "battery" in name.lower():  # often only the title says it
            return next(filter(None, (stated(l, "battery life", BATTERY_LIFE) for l in groups[i])), None)
        return None

    table: dict[str, list] = {}

    def add(name):
        values = [value_of(name, i) or "not stated" for i in range(len(compared))]
        if sum(v != "not stated" for v in values) >= 2 and values not in table.values():
            table[name] = values

    for name in [*names[:5], *key_facts]:
        if len(table) < 6:
            add(name)
    for key, value in (row for rows in specs for row in rows):
        if len(table) >= 5:
            break
        if re.search(r"\d", value) and not NOT_USEFUL.search(key) and len({value_of(key, i) for i in range(len(compared))} - {None}) > 1:
            add(key)
    return [{"specification": name.lower() if name != "GPS" else name, **{p["product"]: value for p, value in zip(compared, values)}} for name, values in table.items()]
