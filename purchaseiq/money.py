"""Numbers as people round and write them."""
import re
from decimal import ROUND_HALF_UP, Decimal


def exact_round(n: float, digits: int = 0) -> float:
    """Round half up, as people do. Python's own round() turns 2.5 into 2."""
    value = Decimal(n).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)
    return float(value) if digits else int(value)


def grouped(n: float) -> str:
    """123456 -> '1,23,456', the Indian way to group digits."""
    whole, _, rest = f"{exact_round(abs(n), 2):.2f}".rstrip("0").rstrip(".").partition(".")
    head, tail = whole[:-3], whole[-3:]
    head = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head)
    return ("-" if n < 0 else "") + (f"{head},{tail}" if head else tail) + (f".{rest}" if rest else "")


def rupees(n: float) -> str:
    return f"₹{grouped(n)}"
