"""The tools around the calculations: arguments, errors and what the agent remembers."""
import time

import pytest
from helpers import add, context, sony

from purchaseiq import tools
from purchaseiq.listings import article_of, for_user, model_of, register, untried_stores
from purchaseiq.match import match_model
from purchaseiq.tools import TOOLS, run_tool


async def error_of(name, args, c=None):
    ok, result = await run_tool(name, args, c or sony())
    assert not ok
    return result["error"]


async def result_of(name, args, c):
    ok, result = await run_tool(name, args, c)
    assert ok, result
    return result


def test_every_tool_and_every_argument_is_described():
    assert len(TOOLS) == 9
    for tool in TOOLS.values():
        assert len(tool.description) > 60, tool.name
        assert all(rule["description"] for rule in tool.parameters["properties"].values()), tool.name


async def test_bad_calls_come_back_as_errors_that_say_what_to_fix():
    assert (await error_of("buy_now", {})).startswith('Unknown tool "buy_now". Available tools: read_product, search_store')
    assert 'needs "query": What to type' in await error_of("search_store", {"store": "amazon"})
    assert "must be one of: amazon, flipkart, vijaysales, tatacliq" in await error_of("search_store", {"store": "croma", "query": "x"})
    assert "must be of type integer" in await error_of("search_store", {"store": "amazon", "query": "x", "max_price": "20000"})
    assert 'Unknown listing_id "amazon-7". Known ids: amazon-1, flipkart-1' in await error_of("read_reviews", {"listing_id": "amazon-7"})
    assert 'has no argument "page"' in await error_of("read_reviews", {"listing_id": "amazon-1", "page": 2})
    assert "must be of type array" in await error_of("rank_options", {"listing_ids": "amazon-1", "priority": "price"})


async def test_read_product_reads_the_open_page_and_gives_its_address_once():
    c = context(own_tab={"url": "https://www.flipkart.com/x/p/itm9?pid=A", "title": "Sony X5 Headphones 30 Hours", "price": 8000, "fees": ["+₹149 Protect Promise Fee"], "specs": {"Weight": "250 g", "Colour": "Black"}})
    page = await result_of("read_product", {}, c)
    assert (page["listing_id"], page["store"], page["you_pay"], page["category"]) == ("page-1", "Flipkart", 8149, "headphones")
    assert page["key_facts"] == {"battery life": "30 Hours", "weight": "250 g"}
    assert page["source"].startswith("https://www.flipkart.com")
    assert "source" not in await result_of("read_product", {}, c)  # every query carries the whole conversation
    with pytest.raises(AssertionError, match="No price was found"):
        await result_of("read_product", {}, context(own_tab={"url": "https://example.com", "title": "News", "price": None}))


async def test_search_store_marks_the_exact_model_and_survives_a_store_that_fails():
    rows = [
        {"url": "https://www.amazon.in/dp/B1", "title": "Sony WH-1000XM5 Black Headphones", "price": 23499},
        {"url": "https://www.amazon.in/dp/B2", "title": "Sony WH-1000XM5 Black Headphones", "price": 23499},  # the same again
        {"url": "https://www.amazon.in/dp/B3", "title": "Case for Sony WH-1000XM5", "price": 499},
        {"url": "https://www.amazon.in/dp/B4", "title": "Sony WH-1000XM4 Headphones", "price": 19990},
    ]
    c = context(results={"amazon.in": rows, "vijaysales": {"results": [], "blocked": True}})
    found = {s["store"]: s for s in (await result_of("search_store", {"query": "Sony WH1000XM5", "model": "WH1000XM5"}, c))["stores"]}
    assert [(l["listing_id"], l["match"]) for l in found["Amazon"]["listings"]] == [("amazon-1", "exact")]
    assert "Vijay Sales blocked the automatic check. Do not try it again." in found["Vijay Sales"]["error"]
    assert "showed no results" in found["Flipkart"]["error"]
    others = await result_of("search_store", {"query": "headphones", "store": "amazon", "max_price": 20000}, c)
    assert [l["price"] for l in others["listings"]] == [19990]


async def test_a_shortened_model_name_is_noticed():
    rows = [{"url": "https://www.amazon.in/dp/B1", "title": "Amazon Echo Dot (5th Gen) Speaker, Black", "price": 5499}, {"url": "https://www.amazon.in/dp/B2", "title": "Amazon Echo Dot (4th Gen) Speaker", "price": 3999}]
    c = context(own_tab={"url": "https://www.flipkart.com/x/p/itm9", "title": "Amazon Echo Dot (5th Gen) Speaker", "price": 5999}, results={"amazon.in": rows})
    await result_of("read_product", {}, c)
    short = await result_of("search_store", {"query": "Echo Dot", "model": "Echo Dot", "store": "amazon"}, c)
    assert 'not exactly "Echo Dot" but another version: "Amazon Echo Dot (5th Gen)' in short["note"]
    full = await result_of("search_store", {"query": "Echo Dot", "model": "Echo Dot 5th Gen", "store": "amazon"}, c)
    assert "note" not in full and [(l["price"], l["match"]) for l in full["listings"]] == [(5499, "exact")]
    assert model_of(c.listings["page-1"], c) == "Echo Dot 5th Gen"


async def test_find_same_item_proves_an_article_by_its_style_code():
    shirt = {"title": "Arrow Men Slim Fit Shirt", "brand": "Arrow", "mrp": 1999, "colour": "Blue", "sizes": [{"size": "40", "in_stock": True}]}
    here, same, other = "https://www.myntra.com/1/buy", "https://www.amazon.in/dp/B1", "https://www.amazon.in/dp/B2"
    c = context(
        own_tab={"url": here, **shirt, "price": 1300, "style_code": "AR1234"},
        pages={same: {**shirt, "price": 1100, "style_code": "AR 1234"}, other: {**shirt, "price": 900, "style_code": "ZZ9999"}},
        results={"amazon.in": [{"url": same, "title": shirt["title"], "price": 1100}, {"url": other, "title": shirt["title"], "price": 900}]},
    )
    await run_tool("read_product", {}, c)
    found = await result_of("find_same_item", {"listing_id": "page-1", "store": "amazon"}, c)
    assert found["stores"][0]["finding"] == "Found the same article."
    assert [(l["price"], l["proof"][0]) for l in found["stores"][0]["listings"]] == [(1100, "same style code AR1234")]
    assert "another style code: ZZ9999" in found["stores"][0]["ruled_out"][0]
    assert {l.url for l in c.listings.values() if l.article} == {here, same}


async def test_read_reviews_summarises_what_buyers_say():
    url = "https://www.amazon.in/dp/B000000001"
    c = sony(pages={url: {"price": 23499, "reviews": [{"stars": 5, "date": "1 May", "verified": True, "text": "Great sound."}, {"stars": 1, "date": "2 May", "verified": True, "text": "Poor battery, it died."}]}})
    result = await result_of("read_reviews", {"listing_id": "amazon-1"}, c)
    assert (result["praised"], result["criticised"], result["failures_reported"]) == ({"sound": 1}, {"battery": 1}, 1)
    assert len(result["reviews"]) == 2 and "opinions of buyers" in result["note"]
    c = context(pages={"https://www.flipkart.com/p/itm1": {"price": 5}})
    add(c, "flipkart", "Flipkart", url="https://www.flipkart.com/p/itm1", title="X", price=5)
    assert "shows no rating or reviews" in await error_of("read_reviews", {"listing_id": "flipkart-1"}, c)


async def test_test_deal_reads_a_known_store_in_the_background(monkeypatch):
    monkeypatch.setattr(tools, "RESTART", 0)
    url = "https://www.flipkart.com/x/p/itm9"
    timer = {"text": "Ends in 00:10:00", "seconds_left": 600}
    page = {"url": url, "title": "Sony WH-1000XM5", "price": 24000, "mrp": 40000, "timer": timer}
    c = sony(own_tab={**page, "read_at": time.time() - 30}, pages={url: {**page, "price": 24100, "fees": ["+₹149 Protect Promise Fee"]}})
    await run_tool("read_product", {}, c)
    result = await result_of("test_deal", {"listing_id": "page-1"}, c)
    assert c.browser.opened == [url]  # the user's own tab was not touched
    assert result["verdict"] == "misleading" and "The countdown restarted" in result["findings"][0]
    assert result["discount_against_other_stores_percent"] == 0
    assert (c.listings["page-1"].price, c.listings["page-1"].fees) == (24000, ["+₹149 Protect Promise Fee"])  # what the first reading missed


async def test_calculate_cost_takes_the_price_from_the_listing_and_checks_the_amounts():
    c = sony()
    result = await result_of("calculate_cost", {"listing_id": "amazon-1", "offer_discount": 1000, "offer_condition": "HDFC card only"}, c)
    assert (result["with_offer"], result["with_offer_is"], result["evidence"]) == (22499, "estimated, only for: HDFC card only", "calculated")
    assert "must be less than the price" in await error_of("calculate_cost", {"listing_id": "amazon-1", "offer_discount": 23499})
    assert "needs offer_condition" in await error_of("calculate_cost", {"listing_id": "amazon-1", "offer_discount": 500})
    assert "must be sent together" in await error_of("calculate_cost", {"listing_id": "amazon-1", "emi_monthly": 2000})
    assert "cannot be negative" in await error_of("calculate_cost", {"listing_id": "amazon-1", "delivery_fee": -5})


def rank(c, *ids, priority="balanced"):
    return result_of("rank_options", {"listing_ids": list(ids), "priority": priority}, c)


async def test_rank_options_groups_listings_of_the_same_model():
    result = await rank(sony(), "amazon-1", "flipkart-1")
    assert [len(p["offers"]) for p in result["products"]] == [2]
    assert (result["decision"]["product"], result["decision"]["price"]) == ("WH-1000XM5", 23499)
    assert "best_value" not in result  # one product: no separate picks


async def test_rank_options_compares_what_the_user_really_pays():
    c = sony()
    amazon, flipkart = c.listings.values()
    checked = {"checked": True, "check_tried": True, "returns": "7 days return"}
    amazon.update({"price": 8190, "fees": ["+₹149 Protect Promise Fee"], **checked})
    flipkart.update({"price": 8250, **checked})
    result = await rank(c, "amazon-1", "flipkart-1")
    assert result["decision"]["store"] == "Flipkart"  # ₹8,250 is less than ₹8,190 + ₹149
    assert [(o["price"], o.get("price_on_page")) for o in result["products"][0]["offers"]] == [(8250, None), (8339, 8190)]
    assert amazon.price == 8190  # what was read stays as it is

    flipkart.price = 9000
    decision = (await rank(c, "amazon-1", "flipkart-1"))["decision"]
    assert (decision["price"], decision["price_includes"]) == (8339, "₹8,190 on the page and ₹149 in fees")
    assert "₹149 Protect Promise Fee, counted in the price here" in decision["checks"]["Extra costs"]


async def test_rank_options_asks_for_a_check_of_the_winner():
    c = sony()
    assert "amazon-1 and flipkart-1 could rank first" in (await rank(c, "amazon-1", "flipkart-1", priority="price"))["next_step"]
    assert c.next_step  # agent.py looks at this before the answer
    c.listings["amazon-1"].update({"checked": True, "seller": "Good Seller", "returns": "10 days return"})
    assert "next_step" not in await rank(c, "amazon-1", "flipkart-1", priority="price")
    assert c.next_step is None


async def test_rank_options_counts_offers_that_were_found_but_left_out():
    c = sony()
    add(c, "flipkart", "Flipkart", url="https://www.flipkart.com/p/itm9", title="SONY WH1000XM5 Blue", price=22000)
    offers = (await rank(c, "amazon-1"))["products"][0]["offers"]
    assert sorted(o["listing_id"] for o in offers) == ["amazon-1", "flipkart-2"]  # the cheapest one of that store


async def test_a_failed_ranking_cannot_be_followed_by_an_answer():
    c = sony()
    await error_of("rank_options", {"listing_ids": ["vijaysales-1"], "priority": "balanced"}, c)
    assert "rank_options call failed" in c.next_step


async def test_rank_options_asks_once_for_a_comparison_between_stores():
    c = context()
    add(c, "amazon", "Amazon", url="https://www.amazon.in/dp/B3", title="Boat Rockerz 550", price=1999, checked=True, returns="7 days")
    assert "amazon-1 was not compared between stores" in (await rank(c, "amazon-1"))["next_step"]
    assert "next_step" not in await rank(c, "amazon-1")


async def test_rank_options_keeps_two_sizes_of_one_model_apart():
    c = context()
    add(c, "page", "Flipkart", url="https://www.flipkart.com/p/itm2", title="Apple iPhone 15 (Black, 128 GB)", price=59999, own_tab=True)
    add(c, "amazon", "Amazon", url="https://www.amazon.in/dp/B4", title="Apple iPhone 15 (256 GB) - Blue", price=69999)
    add(c, "tatacliq", "Tata CLiQ", url="https://www.tatacliq.com/p-mp1", title="Apple iPhone 15 128 GB (Pink)", price=58999)
    c.models.append("iPhone 15")
    result = await rank(c, "page-1", "amazon-1", "tatacliq-1")
    assert sorted((p["product"], len(p["offers"])) for p in result["products"]) == [("iPhone 15 128 GB", 2), ("iPhone 15 256 GB", 1)]
    assert result["decision"]["product"] == "iPhone 15 128 GB"


async def test_a_pack_of_two_is_not_compared_with_a_single_one():
    double = "Amazon Echo Dot 5th Gen Smart Speaker (Pack of 2)"
    assert match_model("Amazon Echo Dot 5th Gen Smart Speaker", "Echo Dot 5th Gen", double) == "variant"
    assert match_model("Echo Dot 5th Gen, 2-Pack, Black", "Echo Dot 5th Gen", double) == "exact"
    assert match_model("Echo Dot 5th Gen, Pack of 1", "Echo Dot 5th Gen", "Echo Dot 5th Gen") == "exact"
    assert match_model("Echo Dot 5th Gen", "Echo Dot 5th Gen pack of 2") == "variant"
    c = context()
    add(c, "page", "Flipkart", url="https://www.flipkart.com/p/itm3", title=double, price=9999, own_tab=True)
    add(c, "amazon", "Amazon", url="https://www.amazon.in/dp/B5", title="Amazon Echo Dot 5th Gen Smart Speaker", price=5499)
    c.models.append("Echo Dot 5th Gen")
    decision = (await rank(c, "page-1", "amazon-1"))["decision"]
    assert decision["product"] == "Echo Dot 5th Gen (pack of 2)" and decision["price"] == 9999  # no false saving of 4500 rupees


def test_offers_for_other_products_on_the_page_are_left_out():
    page = {"url": "https://www.amazon.in/dp/B6", "title": "Sony WH-1000XM5 Headphones", "price": 23499}
    offers = ["You pay ₹6,199.00 with coupon", "Get this for only ₹21,599", "Upto ₹2,000.00 discount on select Credit Cards", "EMI starts at ₹826"]
    assert for_user({**page, "offers": offers}, context())["offers"] == offers[1:]
    offers = ["You pay ₹34,989.00 with coupon", "Pay ₹24,900 in 12 EMIs", "Pay ₹22,000 • No Cost EMI", "₹1,300 off"]  # an EMI plan can cost more than the price, a coupon cannot
    assert for_user({**page, "offers": offers}, context())["offers"] == offers[1:]


async def test_an_old_price_is_read_again_before_the_decision():
    url = "https://www.amazon.in/dp/B000000001"
    c = sony(pages={url: {"price": 21999}})
    c.listings["amazon-1"].read_at = time.time() - 3600
    assert (await rank(c, "amazon-1", "flipkart-1"))["decision"]["price"] == 21999


def test_one_name_for_two_kinds_of_product_or_two_editions():
    c = context()
    buds = add(c, "amazon", "Amazon", url="https://www.amazon.in/dp/B000000001", title="Sennheiser ACCENTUM True Wireless Earbuds", price=10990)
    over = add(c, "amazon", "Amazon", url="https://www.amazon.in/dp/B000000002", title="Sennheiser ACCENTUM Wireless Noise Cancelling Over Ear Headphones", price=12990)
    c.models.append("ACCENTUM")
    assert [model_of(l, c) for l in (buds, over)] == ["ACCENTUM earbuds", "ACCENTUM headphones"]
    c.searched["ACCENTUM"] = ["amazon", "flipkart"]
    assert untried_stores("ACCENTUM headphones", c) == ["vijaysales", "tatacliq"]
    mice = [add(c, "amazon", "Amazon", url=f"https://www.amazon.in/dp/M00000000{i}", title=t, price=8000) for i, t in enumerate(("Logitech MX Master 3S Mouse", "Logitech MX Master 3S Bluetooth Edition Mouse"))]
    c.models.append("MX Master 3S")
    assert [model_of(l, c) for l in mice] == ["MX Master 3S (standard edition)", "MX Master 3S (Bluetooth only)"]


def test_the_longest_matching_model_name_counts():
    c = context()
    c.models += ["Buds", "Buds 3 Pro"]
    assert model_of(add(c, "a", "A", url="https://a/1", title="Samsung Buds 3 Pro White", price=1), c) == "Buds 3 Pro"
    assert model_of(add(c, "a", "A", url="https://a/2", title="Sony WH-1000XM5", price=1), c) is None


async def test_clothes_need_proof_and_not_just_the_same_name():
    c = context()

    def jeans(store, n, price, **more):
        return add(c, store, store, url=f"https://www.{store}.com/{n}/buy", title="Levi's Men 511 Slim Fit Jeans", price=price, checked=True, check_tried=True, returns="7 days return", **more)

    open_page = jeans("myntra", 1, 1700, own_tab=True, deal={"verdict": "ordinary price", "findings": ["ok"]})
    proven, alike = jeans("flipkart", 2, 1500), jeans("amazon", 3, 900)
    c.models.append("511 Slim Fit Jeans")
    assert model_of(open_page, c) is None
    assert article_of(open_page, c) == "Levi's Men 511 Slim Fit Jeans"
    proven.update({"article": open_page.article, "first_seen": open_page.id, "proof": ["same photo"]})
    alike.update({"looks_like": open_page.article, "why": "another photo"})
    c.searched[open_page.article] = ["myntra", "nykaafashion", "flipkart", "amazon", "tatacliq"]
    result = await rank(c, open_page.id, alike.id, priority="price")
    assert "next_step" not in result
    assert result["decision"]["price"] == 1500  # the proven offer, which the LLM forgot; not the cheaper look-alike
    assert result["decision"]["looks_alike"][0]["listing_id"] == alike.id


async def test_the_priority_stays_the_same_during_one_question():
    c = sony()
    first = await rank(c, "amazon-1", "flipkart-1", priority="quality")
    second = await rank(c, "amazon-1", "flipkart-1", priority="price")
    assert first["products"][0]["product_score"] == second["products"][0]["product_score"]


async def test_the_users_own_words_set_the_priority():
    c = sony()
    c.new_question("Find me the best headphones under ₹30,000")
    assert (await rank(c, "amazon-1", "flipkart-1", priority="balanced"))["priority"] == "quality"
    c.new_question("Which one is the cheapest?")
    assert (await rank(c, "amazon-1", "flipkart-1", priority="balanced"))["priority"] == "price"
    for open_question in ["Should I buy this?", "Who has the best seller?", "The best cheap headphones?"]:  # here the LLM decides
        c.new_question(open_question)
        assert (await rank(c, "amazon-1", "flipkart-1", priority="balanced"))["priority"] == "balanced"


async def test_track_price_saves_the_listing_and_refuses_what_it_cannot_do():
    c = sony()
    result = await result_of("track_price", {"listing_id": "amazon-1", "target_price": 22000}, c)
    assert (result["alert_at_or_below"], result["lowest_seen"]) == (22000, 23499)
    assert "already at or below ₹24,000" in await error_of("track_price", {"listing_id": "amazon-1", "target_price": 24000})
    c = context()
    add(c, "page", "Croma", url="https://www.croma.com/p/1", title="X", price=5)
    assert "Only pages of Amazon, Flipkart" in await error_of("track_price", {"listing_id": "page-1"}, c)


def test_the_same_page_keeps_its_id_and_what_is_known_about_it():
    c = sony()
    c.listings["amazon-1"].update({"checked": True, "seller": "Good Seller"})
    again = register("amazon", "Amazon", {"url": "https://www.amazon.in/dp/B000000001?ref=x", "title": "Sony WH-1000XM5 Black", "price": 22999}, c)
    assert (again.id, again.price, again.checked, again.seller) == ("amazon-1", 22999, True, "Good Seller")
    assert register("amazon", "Amazon", {"url": "https://www.amazon.in/dp/B000000002", "title": "Other", "price": 1}, c).id == "amazon-2"
