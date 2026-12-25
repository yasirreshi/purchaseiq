"""Does the matcher tell the same product from its look-alikes? Measured on examples that were labelled by hand before.

A wrong "same" is the worst mistake: it promises a saving on another product. A missed "same" only means less to compare.
See the result with: pytest tests/test_benchmark.py -s
"""
import json
from pathlib import Path

import numpy as np
import pytest
from shops import SHIRTS

from purchaseiq.listings import Listing
from purchaseiq.match import compare_articles, condition, match_model
from purchaseiq.photo import compare_photos

CASES = json.loads((Path(__file__).parent / "benchmark.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("cases", ["models", "second_set", "third_set"])
def test_products_with_a_model_name(cases):
    wrong, missed, total = [], [], 0
    for case in CASES[cases]:
        def is_same(title):
            return condition(title) == "new" and match_model(title, case["model"], case["open"]) == "exact"

        wrong += [f"{case['model']}: {title[:90]} ({why})" for title, why in case["not"].items() if is_same(title)]
        missed += [f"{case['model']}: {title[:90]}" for title in case["same"] if not is_same(title)]
        total += len(case["not"]) + len(case["same"])
    report(f"Titles, {cases}", total, wrong, missed)
    # Known misses: "AirPods Pro 2" = "AirPods Pro (2nd Generation)", and "QP 2724/10 OneBlade" = "OneBlade QP2724".
    assert not wrong and len(missed) <= 1


def test_accessories_are_not_taken_for_the_product():
    for title in ["Charging Case for AirPods Pro", "iPhone 15 Back Skin", "Screen Guard Compatible with Google Pixel 9"]:
        assert condition(title) == "accessory"
    for title in ["Logitech G502 X Mouse, Compatible with PC/macOS", "Philips OneBlade, for Skin Comfort"]:
        assert condition(title) == "new"


def test_generations_must_agree():
    first, second = "Bose QuietComfort Ultra Earbuds (Black)", "Bose QuietComfort Ultra Earbuds (2nd Gen)"
    assert match_model(second, "QuietComfort Ultra Earbuds", first) == match_model(first, "QuietComfort Ultra Earbuds", second) == "variant"
    assert match_model("Echo Dot (5th Gen)", "Echo Dot", "Amazon Echo Dot 5th Gen") == "exact"


def test_clothes_without_a_model_name():
    wrong, missed = [], []
    pixels = {name: np.array([[paint(x, y) for x in range(120)] for y in range(160)], float) for name, paint in SHIRTS.items()}
    for case in CASES["articles"]:
        a, b = (Listing(url="", **case[side]) for side in "ab")
        photo = compare_photos(*(pixels[name] for name in case["photos"])) if case["photos"] else None
        got = compare_articles(a, b, photo)["match"]
        if got != case["expected"]:
            (wrong if got == "same" else missed).append(f"{case['case']}: {got}, not {case['expected']}")
    report("Articles", len(CASES["articles"]), wrong, missed)
    assert not wrong and len(missed) <= 1  # known: the same picture in another colour is called "unproven", which is the safe mistake


def report(name, total, wrong, missed):
    print(f"\n{name}: {total - len(wrong) - len(missed)} of {total} right, {len(wrong)} wrongly called the same, {len(missed)} other mistakes")
    for line in [*wrong, *missed]:
        print("  ", line)
