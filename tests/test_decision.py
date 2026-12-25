"""The purchase decision, without a browser and without an LLM."""
import re
import time

from purchaseiq.calc import rank_options
from purchaseiq.decision import decide
from purchaseiq.listings import Listing

BASE = dict(title="Sony X5 Headphones", model="X5", rating=4.4, rating_count=5000, checked=True, check_tried=True, seller="Good Seller", domain_age_years=20,
            returns="10 days return", warranty="1 year warranty", reviews_read=True, reviews_tried=True)


def reviews(*texts, stars=None):
    return [{"stars": stars or 5 - i % 2, "date": str(i), "verified": True, "text": text} for i, text in enumerate(texts)]


GOOD = reviews(*(f"The sound is great and the battery is good, says buyer number {i}" for i in range(6)), *(f"The mic is poor for calls, says buyer number {i}" for i in range(2)))


def at(id, price, **more):
    return Listing(**{"id": id, "store": id, "url": f"https://{id}", "price": price, "read_at": time.time(), "reviews": GOOD, **BASE, **more})


def page(price, **more):
    return at("page", price, **{"own_tab": True, "deal": {"verdict": "ordinary price", "findings": ["fine"]}, **more})


def decide_on(listings, priority="balanced", **options):
    return decide(listings, rank_options(listings, priority)["products"], priority=priority, **options)


def verdict(listings, **options):
    return decide_on(listings, **options)[0]["verdict"]


def check(decision, name):
    return next(c for c in decision["checks"] if c["check"] == name)


# ---------- The five verdicts ----------

def test_buy_elsewhere_with_the_exact_difference():
    decision, to_do = decide_on([page(25989, deal={"verdict": "overpriced", "findings": ["It is 10% more expensive."]}), at("amazon", 23499)])
    assert (decision["verdict"], decision["because"]) == ("BUY ELSEWHERE", "amazon is ₹2,490 cheaper than this page.")
    assert decision["open_page"] == {"price": 25989, "recommended_is": "₹2,490 cheaper", "deal": "overpriced", "finding": "It is 10% more expensive."}
    assert (decision["evidence"], decision["confidence"], to_do) == ("7 of 7 checks", "high", [])


def test_buy_here_when_the_open_page_is_best_or_nearly():
    decision, _ = decide_on([page(20000), at("amazon", 23499)])
    assert (decision["verdict"], decision["because"]) == ("BUY", "This page has the best offer. The lowest of 2 stores.")
    assert decide_on([page(20010), at("amazon", 20000)])[0]["listing_id"] == "page"  # ₹10 is no reason to change stores


def test_a_safer_store_can_win_although_it_costs_more():
    decision, _ = decide_on([page(20000, returns="Product Non-Returnable"), at("amazon", 20900)])
    assert decision["verdict"] == "BUY ELSEWHERE"
    assert decision["because"] == "amazon is the safer choice. This page: Cannot be returned."


def test_avoid_a_product_seller_or_deal_with_a_real_problem():
    assert verdict([at("a", 900, rating=2.9), at("b", 1000, rating=2.9)]) == "AVOID"
    new_website = decide_on([at("a", 900, domain_age_years=0), at("b", 950, domain_age_years=0)])[0]
    assert (new_website["verdict"], new_website["because"]) == ("AVOID", "The website is less than a year old.")
    assert verdict([page(900, deal={"verdict": "misleading", "findings": ["The countdown restarted."]}), at("b", 2000)]) == "AVOID"
    assert verdict([at("a", 900, title="Renewed Sony X5"), at("b", 1900)]) == "AVOID"


def test_wait_for_stock_budget_or_a_price_that_was_lower_before():
    assert decide_on([at("a", 900, in_stock=False), at("b", 950, in_stock=False)])[0]["because"] == "The best offer is out of stock."
    two = [at("a", 1000), at("b", 1100)]
    assert decide_on(two, budget=999)[0]["because"] == "The best offer is ₹1 over your budget of ₹999."
    assert verdict(two, budget=1000) == "BUY"
    day = 86400

    def with_history(days, low):
        return [at("a", 1000, history=[{"at": 0, "price": 1000}, {"at": day, "price": low}, {"at": days * day, "price": 1000}]), at("b", 1100)]

    wait = decide_on(with_history(10, 800))[0]
    assert wait["verdict"] == "WAIT" and wait["because"].startswith("It was ₹800 on")
    assert verdict(with_history(3, 800)) == "BUY"  # too short to judge
    assert verdict(with_history(10, 980)) == "BUY"  # hardly cheaper


def test_insufficient_evidence_says_what_to_do():
    alone, to_do = decide_on([page(20000)], untried=lambda product: ["amazon", "flipkart"])
    assert (alone["verdict"], alone["confidence"]) == ("INSUFFICIENT EVIDENCE", "low")
    assert to_do[0] == "X5 was not searched in amazon and flipkart yet. Call search_store there with this model."
    assert verdict([page(20000), at("amazon", 21000)], untried=lambda product: ["vijaysales"]) == "INSUFFICIENT EVIDENCE"  # it could be cheaper there

    not_checked = dict(checked=False, check_tried=False)
    decision, to_do = decide_on([page(25000), at("amazon", 20000, **not_checked), at("flipkart", 20900, **not_checked)])
    assert decision["verdict"] == "INSUFFICIENT EVIDENCE"
    assert to_do[0].startswith("amazon and flipkart could rank first")  # both in one step
    assert decide_on([at("a", 900, **not_checked), at("b", 950, **not_checked)])[0]["because"] == "Not checked yet: seller."
    assert decide_on([page(20000), at("amazon", 21000, **not_checked)])[1] == []  # cannot win anyway

    unread = dict(reviews_read=False, reviews_tried=False)
    _, to_do = decide_on([page(20000, **unread), at("amazon", 21000, store="Amazon", rating_count=9, **unread)])
    assert to_do == ["No reviews of X5 were read. Call read_reviews with amazon."]
    empty = dict(reviews_read=True, reviews_tried=True, reviews=[])
    _, to_do = decide_on([page(20000, **empty), at("amazon", 21000, store="Amazon", rating_count=9, **unread)])
    assert to_do == ["No reviews of X5 were read. Call read_reviews with amazon."]  # the open page showed none, but Amazon does
    assert decide_on([page(20000, **empty), at("amazon", 21000, store="Amazon", rating_count=9, **empty)])[1] == []  # and not a third time


def test_what_was_tried_without_success_is_not_asked_for_again():
    decision, to_do = decide_on([page(20000, deal=None, deal_tried=True)])
    assert (decision["verdict"], decision["confidence"], to_do) == ("INSUFFICIENT EVIDENCE", "low", [])
    assert "No other store was proven to sell exactly this" in decision["because"]


# ---------- How sure is it? ----------

def test_a_near_tie_is_a_close_call_and_a_clear_winner_is_firm():
    tie, _ = decide_on([at("a", 1000), at("b", 1000)])
    assert (tie["firmness"], tie["confidence"]) == ("Close call: b (₹1,000) is about as good.", "medium")
    assert decide_on([at("a", 1000), at("a2", 1000, store="a"), at("b", 1300)])[0]["close_call"] is False  # the same store lists it twice
    clear, _ = decide_on([at("a", 1000), at("b", 1300)])
    assert clear["firmness"].startswith("Firm:") and clear["confidence"] == "high"


def test_what_would_change_the_decision_is_true():
    offers = [at("a", 1000, returns=None), at("b", 1050), at("c", 1100)]
    decision, _ = decide_on(offers)
    assert decision["store"] == "b"
    first, second = decision["what_could_change"][:2]
    assert first == "If a confirms that you can return it, a wins at ₹1,000."
    store, price = re.search(r"If (\w) drops to about ₹([\d,]+)", second).groups()
    next(l for l in offers if l.id == store).price = int(price.replace(",", ""))
    assert decide_on(offers)[0]["store"] == store


def test_every_check_says_what_it_rests_on():
    decision, _ = decide_on([page(25000), at("amazon", 20000)])
    basis = {c["check"]: (c["evidence"]["basis"], c["evidence"]["confidence"]) for c in decision["checks"]}
    assert basis["Same product"] == ("compared by our code", "high")
    assert basis["Price"] == ("read on the store's page", "high")
    assert basis["Seller"] == ("stated by the store", "medium")
    assert basis["What buyers report"][0] == "written by buyers"
    assert check(decision, "Customer rating")["evidence"]["verified"] == "2 stores"


def test_weak_or_old_evidence_lowers_the_confidence():
    cheap, _ = decide_on([at("a", 5000), at("b", 12000), at("c", 13000)])
    assert check(cheap, "Same product")["status"] == "caution"
    assert "costs much less than the others" in check(cheap, "Same product")["finding"]
    assert cheap["confidence"] == "medium"  # everything was checked, but one needed check rests on weak evidence
    old, _ = decide_on([at("a", 1000, read_at=time.time() - 3000), at("b", 1300)])
    assert check(old, "Price")["evidence"] == {"basis": "read on the store's page", "verified": "one source", "confidence": "medium", "old": "read 50 minutes ago"}


def test_unknown_stays_unknown_and_is_not_shown_as_good():
    decision, _ = decide_on([at("a", 900, returns=None, seller=None), at("b", 1000)])
    assert decision["store"] == "b"  # ₹100 more, but its return policy is known
    assert decision["cheaper_option"] == "a is ₹100 cheaper, but: The page does not state a return policy. The page does not name the seller."
    only, _ = decide_on([at("a", 900, returns=None, seller=None), at("b", 1300)])
    assert check(only, "Returns and warranty")["status"] == "unknown" and "evidence" not in check(only, "Returns and warranty")
    assert check(only, "Seller")["status"] == "caution"
    assert (only["evidence"], only["confidence"]) == ("6 of 7 checks", "medium")


# ---------- The checks ----------

def test_the_rating_says_how_many_stores_it_covers_and_shared_ratings_count_once():
    def finding(*listings):
        return check(decide_on(list(listings))[0], "Customer rating")["finding"]

    two = page(25000), at("amazon", 20000, rating_count=1000)
    assert finding(*two) == "4.4 from 6,000 ratings at 2 stores together."
    assert finding(*two, at("amazon-2", 21000, store="amazon", rating_count=1000)) == "4.4 from 6,000 ratings at 2 stores together."  # another colour
    assert finding(page(25000), at("amazon", 20000, rating=None, rating_count=None)) == "4.4 from 5,000 ratings."


def test_what_buyers_report_can_warn():
    finding = check(decide_on([at("a", 900), at("b", 1300)])[0], "What buyers report")
    assert finding["status"] == "good"
    assert finding["finding"] == "In 8 visible reviews: praise for sound (6), battery (6); criticism of calls (2)."
    broken = reviews("It stopped working after two weeks", "Defective, the left side is dead", stars=1) + GOOD
    warning = check(decide_on([at("a", 900, reviews=broken), at("b", 1300, reviews=[])])[0], "What buyers report")
    assert warning["status"] == "caution" and "2 of them report a failure" in warning["finding"]


def test_fees_few_ratings_and_a_missing_size_are_pointed_out():
    decision, _ = decide_on([
        at("a", 900, title="Apple iPhone 15", model="iPhone 15 128 GB", fees=["+₹149 Protect Promise Fee"], rating_count=12),
        at("b", 1000, title="Apple iPhone 15 (128 GB)", model="iPhone 15 128 GB", rating_count=8),
    ])
    assert [check(decision, name)["status"] for name in ("Same product", "Customer rating", "Extra costs")] == ["caution"] * 3
    assert "₹149" in check(decision, "Extra costs")["finding"]


def test_another_colour_of_the_same_model_is_allowed_but_said():
    decision, _ = decide_on([
        page(1300, store="shop", title="Sony X5 Headphones (Pink)"), at("black", 1000, store="shop", title="Sony X5 Headphones (Black)"), at("other", 1250, title="Sony X5 Headphones Pink"),
    ])
    assert (decision["verdict"], decision["because"]) == ("BUY ELSEWHERE", "Another listing in the same store is ₹300 cheaper than this page.")
    assert "another colour than your page" in decision["colour"] and "lowest price is ₹1,250 at other" in decision["colour"]


SHIRT = dict(title="Arrow Men Slim Fit Shirt", model="Arrow Men Slim Fit Shirt", article="Arrow Men Slim Fit Shirt", first_seen="page", warranty=None)


def test_clothes_the_proof_the_size_and_offers_that_were_not_proven():
    def shops(*in_stock):
        size = [{"your_size": {"size": "40", "in_stock": yes}} for yes in in_stock]
        return [page(1300, **SHIRT, **size[0]), at("nykaa", 1100, **SHIRT, **size[1], proof=["same photo", "same list price ₹1,999"])]

    related = [at("tata", 900, looks_like=SHIRT["article"], why="another photo"), at("amazon", 950, other_colour_of=SHIRT["article"], colour="Blue")]
    decision, _ = decide_on(shops(True, True), related=related)
    assert (decision["verdict"], decision["price"]) == ("BUY ELSEWHERE", 1100)  # not the cheaper look-alike
    assert check(decision, "Same product")["finding"] == "Proven: same photo, same list price ₹1,999."
    assert check(decision, "Your size")["status"] == check(decision, "Returns and warranty")["status"] == "good"  # clothes have no warranty
    assert decision["looks_alike"] == [{"listing_id": "tata", "store": "tata", "price": 900, "not_proven": "another photo"}]
    assert decision["other_colours"][0]["colour"] == "Blue"
    assert verdict(shops(True, False)) == "BUY"  # the cheaper shop does not have the size
    assert decide_on(shops(False, False))[0]["because"] == "The best offer does not have your size. Size 40 is not available."


def test_an_article_that_no_other_shop_is_proven_to_sell():
    decision, _ = decide_on([page(1300, **SHIRT, sizes=[{"size": "40", "in_stock": True}])])
    assert decision["verdict"] == "INSUFFICIENT EVIDENCE"
    assert check(decision, "Your size")["finding"] == "Add your size in Settings to check it. Offered: 40."
    _, to_do = decide_on([page(1300, **SHIRT)], untried=lambda product: ["myntra"])
    assert "Call find_same_item there with listing_id page" in to_do[0]


# ---------- The best product, not just the cheapest offer ----------

def test_another_product_that_is_clearly_better_is_named():
    decision, _ = decide_on([page(9000, rating=3.9), at("a", 9500, rating=3.9), at("b", 7000, title="JBL T7 Headphones", model="T7", rating=4.6)])
    assert decision["product"] == "X5"  # the question was about this one
    better = decision["better_product"]
    assert (better["product"], better["price"]) == ("T7", 7000)
    assert "rated 4.6 against 3.9, ₹2,000 cheaper" in better["why"]
    assert "better_product" not in decide_on([page(9000), at("a", 9500), at("b", 9000, title="JBL T7 Headphones", model="T7", rating=4.3)])[0]
