"""Is it the same product? Everything here is plain code, because a wrong "same" gives a wrong saving.

With a model number (headphones, phones):   match_model compares name, size and edition in the titles.
Without one (clothes, shoes, furniture):    compare_articles compares style code, photo and facts.
"""
import re

from .money import exact_round, rupees

# \w, \b and \d mean plain ASCII here, so that letters of other alphabets never join two words.
FLAGS = re.IGNORECASE | re.ASCII


def rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, FLAGS)


def find_in(table: dict[str, re.Pattern], text: str) -> str | None:
    """The first name in the table whose pattern occurs in the text."""
    return next((name for name, pattern in table.items() if pattern.search(text)), None)


# ---------- With a model number ----------

# Words right after a model name that make it another model.
VARIANT = rx(r"^[\s\-(),]*(pro|plus|max|mini|ultra|lite|fe|neo|se|air|slim|open(?! box)|elite|edge|prime|creator|lightspeed|v|gen ?\d)\b")
GENERATION = rx(r"^[\s\-(),]*(\d{1,2})(?:st|nd|rd|th)[ -]gen(?:eration)?\b(?! (?:intel|core|amd|ryzen))")  # "(2nd Gen)", but not "12th Gen Intel"
WITH_ANC = rx(r"^[\s\-(),]*(anc|active noise)\b")
NOISE_CANCELLING = rx(r"\banc\b|noise[\s-]?cancel")
SYSTEMS = r"(?:pc|mac|macos|windows|android|ios|linux|chrome ?os|alexa)\b"  # a mouse is "compatible with PC", a cover with one model
ACCESSORY = rx(rf"\b(case|cover|pouch|cable|charger|adapter|ear ?pads?|cushions?|skin(?! (comfort|care|friendly|types?|tones?)\b)|protector|tempered|stand|strap|compatible (with|for)(?! {SYSTEMS})|replacement (for|ear))\b")
USED = rx(r"\b(refurbished|renewed|pre-?owned|used|open box)\b")

# One name can stand for different kinds of product: Sennheiser ACCENTUM are earbuds and also headphones.
KINDS = {
    "headphones": rx(r"over[\s-]*(the[\s-]*)?ear|on[\s-]ear"),
    "neckband": rx(r"neck ?band"),
    "earbuds": rx(r"ear ?buds?|true wireless|\btws\b|in[\s-]ear|earphones?"),
    "headphones ": rx(r"head ?phones?|headset"),  # last, because "in-ear headphones" are earbuds
    "laptop": rx(r"laptop|notebook|macbook"),
    "tablet": rx(r"\btab(let)?\b|\bipad\b"),
    "watch": rx(r"smart ?watch"),
    "speaker": rx(r"speakers?\b|sound ?bar"),
}

# One model can be sold in editions with other parts and another price.
EDITIONS = {
    "Bluetooth only": rx(r"\bbluetooth edition\b|\bno usb\b|\bwithout (usb|receiver|dongle)\b"),
    "with SIM": rx(r"\bcellular\b|\bwi-?fi\s*\+\s*(4g|5g|lte)\b|\blte\b"),
    "for Mac": rx(r"\bfor mac\b"),
    "for business": rx(r"\bfor business\b"),
    "with a protection plan": rx(r"apple ?care|protection plan|extended warranty"),
    "body only": rx(r"\bbody only\b"),
}


def kind_of(title: str) -> str | None:
    kind = find_in(KINDS, title)
    return kind.strip() if kind else None


PACK = r"\b(?:pack|set|combo) of (\d+)\b|\b(\d+)[ -]pack\b"


def pack_of(title: str) -> int | None:
    """"(Pack of 2)", "2-pack" -> 2. None if the title does not say, which nearly always means one."""
    found = rx(PACK).search(str(title))
    return int(found[1] or found[2]) if found else None


BUNDLE = rx(r"\bgift (box|set|pack|hamper)\b|\bbundle\b")


def edition_of(title: str) -> str | None:
    edition, pack = find_in(EDITIONS, title), pack_of(title) or 1
    if edition == "with SIM" and not rx(r"\b(tab(let)?|pad|ipad|watch)\b").search(title):
        edition = None  # every phone has one
    return ", ".join(filter(None, [edition, BUNDLE.search(title) and "bundle", pack > 1 and f"pack of {pack}"])) or None


def spelled_out(text: str) -> str:
    """"Tab S10 FE+" -> "Tab S10 FE plus". Not in "Wi-Fi+5G" or "8GB + 128GB"."""
    return re.sub(r"(?<=[A-Za-z0-9])\+(?!\w)", " plus", str(text))


INCH = r'inch(?:es)?\b|["″”]'
LITRE = r"l\b|ltrs?\b|lit(?:re|er)s?\b"
SIZE = rx(rf"\d+(?:\.\d+)?\s*-?\s*(?:[gt]b\b(?:\s*(?:ram|rom|storage|ssd)\b)?|{INCH}|cm\b|{LITRE}|kg\b|tons?\b|mah\b)|{PACK}")


def sizes(title: str) -> dict[str, float]:
    """The sizes in a title that make it another product at another price: storage, screen, capacity. Colour does not."""
    text = rx(r"(expandable|up ?to)[^|,)]*").sub(" ", str(title))

    def every(unit: str) -> list[float]:
        numbers = [float(n) for n in rx(rf"(\d+(?:\.\d+)?)\s*-?\s*(?:{unit})").findall(text)]
        return [int(n) if n == int(n) else n for n in numbers]

    def first(unit: str) -> float | None:
        return next(iter(every(unit)), None)

    memory = sorted([*every(r"gb\b"), *(n * 1024 for n in every(r"tb\b"))])
    ram = first(r"gb\s*(?:\w+\s+)?ram\b")
    if not ram and len(memory) == 2 and memory[0] <= 64:
        ram = memory[0]  # "(8GB, 256GB)"
    memory = [n for n in memory if n != ram]
    cm = first(r"cm\b")
    found = {
        "ram": ram,
        "storage": memory[-1] if memory else None,
        "inch": first(INCH) or (cm and exact_round(cm / 2.54, 1)),
        "litre": first(LITRE),
        "kg": first(r"kg\b"),
        "ton": first(r"tons?\b"),
        "mAh": first(r"mah\b"),
    }
    return {name: n for name, n in found.items() if n}


def same_size(a: dict, b: dict) -> bool:
    """Sizes clash only when both titles state one and they differ."""
    return all(not b.get(k) or abs(a[k] - b[k]) < (1 if k == "inch" else 0.01) for k in a if a[k])


def size_label(size: dict) -> str:
    def words(name, n):
        if name == "storage":
            return f"{n / 1024:g} TB" if n >= 1024 else f"{n:g} GB"
        return f"{n:g} GB RAM" if name == "ram" else f"{n:g} {name}"

    return ", ".join(words(name, n) for name, n in size.items())


def base_model(model: str) -> str:
    """"iPhone 15 128 GB" -> "iPhone 15". Titles put the size in another place, so it is compared separately."""
    base = rx(r"(\s\+|[\s,()/-])+$|^[\s,()/+-]+").sub("", SIZE.sub(" ", str(model)))
    base = re.sub(r"\s+", " ", base)
    return base if rx("[a-z0-9]").search(base) else str(model)


def generation_in(after: str) -> str | None:
    """"(2nd Gen)" right after the model name -> "2"."""
    found = GENERATION.search(after)
    return found[1] if found else None


def match_model(title: str, model: str, like: str = "") -> str:
    """"exact", "variant" (iPhone 15 Pro or another size, when asked for iPhone 15 128 GB) or "other".

    Spaces and dashes do not matter: WH1000XM5 = WH-1000XM5. `like` is the title of the product to match, if there is one.
    """
    title = spelled_out(title)
    parts = re.findall(r"[a-z]+|\d+", spelled_out(base_model(model)).lower())
    if not parts:
        return "other"
    between = r"[\W_]*(?:(?:true |truly )?(?:wireless|bluetooth)[\W_]+)?"  # "QuietComfort Ultra Wireless Earbuds"
    name = rx(rf"(?<![a-z0-9]){between.join(parts)}(?![a-z0-9])")
    found = name.search(title)
    if not found:
        return "other"
    after = title[found.end():]
    in_like = name.search(spelled_out(like))
    if VARIANT.search(after) or (WITH_ANC.search(after) and like and not NOISE_CANCELLING.search(like)):
        return "variant"
    if generation_in(after) != (generation_in(spelled_out(like)[in_like.end():]) if in_like else None):
        return "variant"
    if kind_of(title) and kind_of(like) and kind_of(title) != kind_of(like):
        return "variant"
    asked = like or (model if pack_of(model) else "")
    if asked and edition_of(title) != edition_of(asked):
        return "variant"
    return "exact" if same_size(sizes(title), {**sizes(like), **sizes(model)}) else "variant"


def condition(title: str) -> str:
    if USED.search(title):
        return "used or refurbished"
    if ACCESSORY.search(title):
        return "accessory"
    return "new"


# ---------- Without a model number ----------

GARMENTS = {
    "t-shirt": rx(r"\bt-?\s?shirts?\b|\btees?\b|\bpolos?\b(?! assn)"),
    "sweatshirt": rx(r"\bsweat ?shirts?\b|\bhoodies?\b"),
    "shirt": rx(r"\bshirts?\b"),
    "shorts": rx(r"\bshorts\b"),
    "leggings": rx(r"\bleggings?\b|\btights\b|\bjeggings?\b"),
    "trousers": rx(r"\btrousers?\b|\bchinos?\b|\btrack ?pants?\b|\bjoggers?\b|\bpants?\b|\bcargos?\b"),
    "jacket": rx(r"\bjackets?\b|\bcoats?\b|\bblazers?\b"),
    "sweater": rx(r"\bsweaters?\b|\bpullovers?\b|\bcardigans?\b"),
    "kurta": rx(r"\bkurt[ai]s?\b"),
    "saree": rx(r"\bsarees?\b"),
    "dress": rx(r"\bdress(es)?\b|\bgowns?\b"),
    "skirt": rx(r"\bskirts?\b"),
    "top": rx(r"\btops?\b|\bblouses?\b|\btunics?\b"),
    "shoes": rx(r"\bshoes?\b|\bsneakers?\b|\bsandals?\b|\bboots?\b|\bheels\b|\bloafers?\b|\bslippers?\b"),
    "innerwear": rx(r"\bbriefs?\b|\bboxers?\b|\btrunks?\b|\bvests?\b|\bbras?\b"),
    "jeans": rx(r"\bjeans\b"),  # last: it is also part of brand names, as in "Pepe Jeans Men Shirt"
}
BOTTOMS = ["jeans", "trousers", "shorts", "leggings", "skirt"]
FOR_WHOM = {"women": rx(r"\b(women|womens|ladies)\b"), "men": rx(r"\b(men|mens)\b"), "girls": rx(r"\bgirls?\b"), "boys": rx(r"\bboys?\b")}
FIT = rx(r"super ?skinny|skinny|slim|regular|relaxed|straight|boot ?cut|flared|loose|oversized|baggy|athletic")

# Shops name colours differently, so each name belongs to one or more basic colours.
COLOURS = {
    "black": rx(r"black|charcoal|graphite|onyx"),
    "white": rx(r"white|ivory|cream|\becru\b"),
    "grey": rx(r"gr[ea]y|silver|charcoal|graphite|melange|taupe"),
    "blue": rx(r"blue|blu\b|navy|indigo|teal|turquoise|aqua|denim"),
    "green": rx(r"green|olive|teal|turquoise|aqua|mint|sage|khaki|\blime\b"),
    "red": rx(r"\bred\b|maroon|burgundy|\bwine\b|\brust\b|coral|crimson"),
    "pink": rx(r"pink|\brose\b|peach|magenta|fuchsia|coral|mauve"),
    "purple": rx(r"purple|violet|lavender|lilac|mauve|\bplum\b|magenta|burgundy|\bwine\b|maroon"),
    "yellow": rx(r"yellow|mustard|\bgold(en)?\b"),
    "orange": rx(r"orange|\brust\b|coral|peach"),
    "brown": rx(r"brown|\btan\b|coffee|chocolate|camel|bronze|\brust\b|khaki|taupe|maroon|olive|mustard"),
    "beige": rx(r"beige|cream|\bnude\b|\bsand\b|taupe|khaki|\btan\b|camel|\becru\b"),
}


def plain(text) -> str:
    """Only letters and digits: "Levi's" -> "levis"."""
    return re.sub(r"[^a-z0-9]", "", rx(r"['’]s?\b").sub("s", str(text or "").lower()))


def garment(title: str) -> str | None:
    """The main garment: in "Kurta with Trousers" that is the kurta."""
    return find_in(GARMENTS, rx(r"\bwith\b").split(title)[0]) or find_in(GARMENTS, title)


def is_fashion(l) -> bool:
    """Clothes and shoes: a garment in the title, and a second sign, so that a "top load washing machine" is not a top."""
    return bool(garment(l.title)) and bool(find_in(FOR_WHOM, l.title) or l.sizes or "%" in (l.fabric or ""))


def basic_colours(l) -> list[str]:
    """The basic colours of a listing: from its stated colour and from the colour words in its title."""
    text = f"{l.colour or ''} {l.title.replace(l.brand or '', '', 1)}"  # "Red Tape" is a brand
    return [name for name, pattern in COLOURS.items() if pattern.search(text)]


def other_colour(a, b) -> bool:
    """Different only if both are known and have nothing in common: "Navy" and "Blue" can be the same."""
    x, y = basic_colours(a), basic_colours(b)
    return bool(x and y) and not set(x) & set(y)


def same_brand(a, b) -> bool:
    """"Levi's" = "LEVIS"; "U.S. Polo Assn." = "U.S. POLO ASSN. Denim Co." """
    x, y = (plain(l.brand) or plain(l.title.split(" ")[0]) for l in (a, b))
    return x.startswith(y) or y.startswith(x) or (bool(a.brand) and plain(a.brand) in plain(b.title))


def plain_code(code) -> str:
    """The maker's code without spaces, dashes, pack notes and a colour name: "9025497-Rhododendron" -> "9025497"."""
    text = rx(r"(?<=\d)\s*-\s*[a-z ]+$").sub("", str(code or ""))
    return re.sub(r"PACKOF\d+$", "", re.sub(r"[^A-Z0-9]", "", text.upper()))


def named_in_photo(l, code: str) -> bool:
    """Nykaa Fashion does not print the code, but its photo files are named after it: "c805a96UDTSH3786_1.jpg". Only used as proof, never against."""
    long_enough = len(code) >= (6 if re.search("[A-Z]", code) else 8)
    return long_enough and code in plain_code((l.photo or "").split("?")[0].split("/")[-1])


FIBRES = rx(r"(\d{1,3})\s?%\s?(?:[a-z-]+ ){0,2}?(cotton|polyester|elastane|spandex|lycra|viscose|rayon|modal|linen|nylon|polyamide|wool)")


def fibres(fabric) -> dict[str, int] | None:
    """"82% cotton, 17% polyester, 1% elastane" -> {cotton: 82, …}. Without percentages there is nothing to compare."""
    names = {"spandex": "elastane", "lycra": "elastane", "rayon": "viscose", "polyamide": "nylon"}
    found = {names.get(f.lower(), f.lower()): int(n) for n, f in FIBRES.findall(fabric or "")}
    if not found and rx("pure cotton").search(fabric or ""):
        return {"cotton": 100}
    return found or None


def fits(l) -> list[str]:
    words = FIT.findall(l.fit or "") or FIT.findall(l.title)
    return [re.sub("baggy|oversized|relaxed", "loose", w.lower()) for w in words]  # shops mix these names


def compare_articles(a, b, photo: dict | None = None) -> dict:
    """Are two listings without a model number the same article? Three honest answers and a clear no:

    same       proven: the maker's style code, or the same photo and at least one more equal fact
    variant    the same style in another colour
    unproven   nothing contradicts it, but nothing proves it either
    different  something contradicts it
    What a shop does not state never counts as equal.
    """
    def no(match, why):
        return {"match": match, "proof": [], "why": why}

    for_a, for_b = (find_in(FOR_WHOM, l.title) for l in (a, b))
    kind_a, kind_b = garment(a.title), garment(b.title)
    size_a, size_b = sizes(a.title), sizes(b.title)
    titled_a, titled_b = pack_of(a.title), pack_of(b.title)
    pack_a, pack_b = titled_a or a.pack, titled_b or b.pack
    if not same_brand(a, b):
        return no("different", "another brand")
    if condition(a.title) != condition(b.title):
        return no("different", f"one is {next(c for c in (condition(a.title), condition(b.title)) if c != 'new')}")
    if for_a and for_b and for_a != for_b:
        return no("different", f"for {for_b}, not for {for_a}")
    if kind_a and kind_b and kind_a != kind_b:
        return no("different", f"a {kind_b}, not a {kind_a}")
    if (titled_a or 1) != (titled_b or 1) and not (pack_a and pack_b):
        return no("different", "only one of them is a pack")
    if pack_a and pack_b and pack_a != pack_b:
        return no("different", f"a pack of {pack_b:g}, not of {pack_a:g}")
    if not same_size(size_a, size_b):
        return no("different", "another size of the product")

    code_a, code_b = plain_code(a.style_code), plain_code(b.style_code)
    same_code = (bool(code_a) and code_a == code_b) or named_in_photo(a, code_b) or named_in_photo(b, code_a)
    # "TP2244T" and "TP2244T-47": some shops add the size or the colour to the code.
    related_code = not same_code and min(len(code_a), len(code_b)) >= 4 and (code_a.startswith(code_b) or code_b.startswith(code_a))

    if other_colour(a, b) or (photo and photo["match"] > 0.9 and photo["colour"] > 30):
        if same_code or related_code:
            alike = True
        elif code_a and code_b:
            alike = code_a[:-2] == code_b[:-2]  # PMTX07268-F6 and -B6
        else:
            alike = bool(photo) and photo["match"] > 0.9
        return no("variant" if alike else "different", "another colour")
    if code_a and code_b and not same_code and not related_code:
        return no("different", f"another style code: {b.style_code}, not {a.style_code}")

    proof, against = [], []

    def compare(x, y, equal, text, otherwise=None):
        if x and y:
            if equal(x, y):
                proof.append(text)
            elif otherwise:
                against.append(otherwise)

    compare(a.mrp, b.mrp, lambda x, y: abs(x - y) <= 1, f"same list price {rupees(a.mrp or 0)}")
    compare(fibres(a.fabric), fibres(b.fabric), lambda x, y: all(abs(x.get(f, 0) - y.get(f, 0)) <= 5 for f in {**x, **y}), "same fabric", "another fabric mix")
    compare(fits(a), fits(b), lambda x, y: bool(set(x) & set(y)), "same fit", "another fit")
    if related_code and len(plain(a.colour)) > 5:
        compare(plain(a.colour), plain(b.colour), lambda x, y: x == y, f"same colour name {a.colour}")

    same_photo = bool(photo) and photo["same"]
    if same_code:
        return {"match": "same", "proof": [f"same style code {a.style_code or b.style_code}", *proof], "why": None}
    if not against and ((same_photo and proof) or (related_code and (same_photo or len(proof) >= 2))):
        first = ([f"matching style code {b.style_code}"] if related_code else []) + (["same photo"] if same_photo else [])
        return {"match": "same", "proof": [*first, *proof], "why": None}
    missing = []
    if not code_a or not code_b:
        missing.append("no style code in both shops")
    if not same_photo:
        missing.append("another photo" if photo else "the photos could not be compared")
    return {"match": "unproven", "proof": proof, "why": ", ".join([*missing, *against])}


# ---------- Clothing sizes ----------

def plain_size(size) -> str:
    text = re.sub(r"\s|^(UK|IND?|SIZE)", "", str(size).upper())
    return {"XXL": "2XL", "XXXL": "3XL"}.get(text, text)


def my_size(l, mine: dict | None) -> dict | None:
    """The user's own size on this listing: {size, in_stock, price}, or None if it is not known. `mine`: {tops: 'M, 40', bottoms: '32'}"""
    kind = "bottoms" if garment(l.title) in BOTTOMS else "shoes" if garment(l.title) == "shoes" else "tops"
    wanted = [s for s in re.split(r"[,/ ]+", (mine or {}).get(kind) or "") if s]
    if not wanted or not l.sizes:
        return None
    found = [o for o in l.sizes if plain_size(o["size"]) in map(plain_size, wanted)]
    return next((o for o in found if o["in_stock"]), None) or next(iter(found), None) or {"size": " or ".join(wanted), "in_stock": False}
