"""The exact calculations."""
from purchaseiq.calc import fees_of, judge_deal, rank_options, review_signals, seller_concerns, true_cost
from purchaseiq.listings import Listing
from purchaseiq.money import exact_round, rupees


def at(id, price, **more):
    return Listing(**{"id": id, "store": id, "url": f"https://{id}", "title": "Phone X1", "price": price, **more})


def test_money_is_rounded_and_written_as_people_do():
    assert exact_round(2.5) == 3 and exact_round(0.25, 1) == 0.3  # Python's own round() gives 2 and 0.2
    assert [rupees(n) for n in (965, 13999, 123456, 12345678, 2799.8, -500)] == ["₹965", "₹13,999", "₹1,23,456", "₹1,23,45,678", "₹2,799.8", "₹-500"]


def test_true_cost_with_fees_an_offer_and_an_emi():
    cost = true_cost(14999, delivery_fee=149, offer_discount=750, emi_monthly=661, emi_months=24)
    assert (cost["everyone_pays"], cost["with_offer"]) == (15148, 14398)
    assert cost["emi"] == {"total_paid": 16013, "extra_over_paying_now": 865, "yearly_interest_percent": 5.4}
    assert true_cost(12000, emi_monthly=1000, emi_months=12)["emi"]["yearly_interest_percent"] == 0  # really no cost


def test_only_fees_that_everyone_pays_are_counted():
    assert fees_of(at("a", 1, fees=["+₹149 Protect Promise Fee", "+ ₹149 Protect Promise Fee"])) == 149  # shown twice
    assert fees_of(at("a", 1, fees=["₹40 delivery fee on orders below ₹499", "Free delivery, fee ₹0", "Handling fee ₹9"])) == 9


def test_a_countdown_that_restarts_is_misleading():
    first = at("a", 1000, mrp=2000, read_at=0, timer={"seconds_left": 600})
    again = at("a", 1000, read_at=20, timer={"seconds_left": 600})
    deal = judge_deal(first, again, [at("b", 1000)])
    assert deal["verdict"] == "misleading" and deal["countdown"] == "restarted"
    assert "ends 20 seconds later" in deal["findings"][0]
    honest = judge_deal(first, at("a", 1000, read_at=20, timer={"seconds_left": 580}), [at("b", 1000)])
    assert honest["verdict"] == "ordinary price" and honest["countdown"] == "steady"


def test_the_claimed_discount_is_compared_with_other_stores():
    deal = judge_deal(at("a", 1000, mrp=4000), at("a", 1000), [at("b", 990, mrp=2000), at("c", 1010)])
    assert (deal["claimed_discount_percent"], deal["discount_against_other_stores_percent"], deal["verdict"]) == (75, 0, "ordinary price")
    assert "The MRP on this page is ₹4,000, but other stores state at most ₹2,000." in " ".join(deal["findings"])
    assert judge_deal(at("a", 900), at("a", 900), [at("b", 1000)])["verdict"] == "good price"
    assert judge_deal(at("a", 900), at("a", 900), [])["verdict"] == "not enough data"


def test_the_recorded_history_can_contradict_a_deal():
    deal = judge_deal(at("a", 1000), at("a", 1000), [at("b", 1000)], history=[{"at": 0, "price": 850}])
    assert "This browser has recorded a lower price for it before: ₹850." in deal["findings"]


def test_review_patterns():
    review = {"stars": 5, "date": "1 May", "verified": True, "text": "x" * 80}
    assert review_signals([]) == ["This page shows no reviews."]
    assert "too few" in review_signals([review] * 3)[0]
    assert len(review_signals([review] * 6)) == 2  # all five stars, all on one day
    mixed = [{**review, "stars": n, "date": str(n)} for n in (5, 4, 3, 5, 2, 1)]
    assert review_signals(mixed) == ["No unusual pattern in the visible reviews."]


def test_concerns_about_a_listing():
    def about(**more):
        return [text for text, _, _ in seller_concerns(at("a", 1, checked=True, **{"returns": "10 days return", "seller": "A Shop", **more}))]

    assert about() == []
    assert about(returns="This product is non-returnable") == ["Cannot be returned."]
    assert about(returns="10 days Service Centre Replacement") == ["Only replacement, no refund."]
    assert about(returns=None) == ["The page does not state a return policy."]
    assert about(seller=None) == ["The page does not name the seller."]
    assert about(seller_rating=3.5, domain_age_years=0, in_stock=False) == ["The seller is rated only 3.5.", "The website is less than a year old.", "Out of stock."]


def test_an_unnamed_seller_ranks_between_a_good_and_a_bad_one():
    known = dict(price=1000, model="X", checked=True, returns="7 days return")
    options = [at("bad", seller="B", seller_rating=3.9, **known), at("unnamed", **known), at("good", seller="G", seller_rating=4.8, **known)]
    assert [s["store"] for s in rank_options(options)["products"][0]["sellers"]] == ["good", "unnamed", "bad"]


def test_ranking_chooses_a_product_and_then_a_seller():
    options = [
        at("a", 1000, model="X", rating=4.5, rating_count=5000, checked=True, returns="7 days return"),
        at("b", 990, model="X", checked=True, returns="non-returnable"),
        at("c", 800, model="Y", rating=5, rating_count=3, checked=True, returns="7 days return"),
    ]
    ranking = rank_options(options, "quality")
    assert [p["product"] for p in ranking["products"]] == ["X", "Y"]  # 5.0 from 3 people does not beat 4.5 from 5,000
    assert ranking["products"][0]["sellers"][0]["store"] == "a"  # ₹10 more, but it can be returned
    assert ranking["best_overall"] == "X from a (a) at ₹1,000"
    assert rank_options(options[::-1], "quality") == ranking  # the order does not matter
