"""How good is the evidence, what do we really pay, and what do buyers write?"""
import time

from purchaseiq.evidence import BUYERS, CLAIM, PAGE, claims_of, overall, warranty_months, weigh
from purchaseiq.listings import Listing
from purchaseiq.prices import offer_note, offers_of, payable, read_offer, your_banks
from purchaseiq.quality import better_product, buyers_report, category_of, compare_specs, disagree, opinion, product_facts


def at(store, price=1000, **more):
    return Listing(**{"id": store, "store": store, "url": f"https://{store}", "title": "Sony X5 Headphones", "price": price, "read_at": time.time(), **more})


# ---------- Evidence ----------

def test_evidence_gets_stronger_with_more_stores_and_weaker_with_age():
    fresh, old = at("a"), at("a", read_at=time.time() - 3600)
    assert weigh(CLAIM, fresh) == {"basis": "stated by the store", "verified": "one source", "confidence": "medium"}
    assert weigh(CLAIM, fresh, stores=2)["confidence"] == "high"
    assert weigh(PAGE, old)["confidence"] == "medium" and weigh(PAGE, old)["old"] == "read 60 minutes ago"
    assert weigh(PAGE, fresh, conflict=True) == {"basis": PAGE, "verified": "the stores disagree", "confidence": "low"}
    assert weigh(BUYERS, fresh, stores=3, weak=True)["confidence"] == "low"


def test_a_decision_is_not_surer_than_its_weakest_needed_check():
    strong, weak = {"evidence": {"confidence": "high"}}, {"evidence": {"confidence": "low"}}
    assert [overall([strong, strong], "high"), overall([strong, weak], "high"), overall([weak], "low"), overall([{}], "medium")] == ["high", "medium", "low", "medium"]


def test_what_the_store_claims_is_confirmed_contradicted_or_unverified():
    deal = {"claimed_discount_percent": 64, "discount_against_other_stores_percent": -8, "countdown": "restarted", "stock": "rose"}
    page = at("shop", mrp=2800, deal=deal, stock_note="Only 2 left", warranty="1 Year Warranty", offers=["No Cost EMI"], emi={"extra_over_paying_now": 865})
    claims = {c["claim"]: (c["status"], c["how"]) for c in claims_of(page, [at("Amazon", mrp=1999, warranty="12 months warranty"), at("Flipkart", mrp=1990)])}
    assert claims["64% off"] == ("contradicted", "It is 8% more expensive than the other listings of this product.")
    assert claims["MRP ₹2,800"] == ("contradicted", "Amazon states ₹1,999, Flipkart states ₹1,990.")
    assert claims["The offer ends soon"][0] == claims["Only 2 left"][0] == "contradicted"
    assert claims["No cost EMI"] == ("contradicted", "The plan that was calculated costs ₹865 more than paying now.")
    assert claims["1 Year Warranty"] == ("stores agree", "Amazon states the same.")  # both copy it from the maker
    ordinary = at("shop", deal={"claimed_discount_percent": 25, "discount_against_other_stores_percent": 0})
    assert claims_of(ordinary, [at("Amazon")]) == [{"claim": "25% off", "status": "exaggerated", "how": "It is the same price as the other listings of this product."}]
    alone = {c["claim"]: c["status"] for c in claims_of(at("shop", mrp=2800, warranty="1 Year Warranty"), [])}
    assert alone == {"MRP ₹2,800": "unverified", "1 Year Warranty": "unverified"}


def test_warranties_are_compared_in_months():
    assert [warranty_months(t) for t in ("1 Year Limited Warranty", "24 months brand warranty", "Lifetime", None)] == [12, 24, None, None]


# ---------- Prices ----------

def test_offers_are_read_with_their_condition():
    assert read_offer("Upto ₹419.00 cashback as Amazon Pay Balance with ICICI Bank Credit Cards") == {
        "offer": "Upto ₹419.00 cashback as Amazon Pay Balance with ICICI Bank Credit Cards", "kind": "cashback", "saves": 419, "at_most": True}
    assert read_offer("Min. purchase of ₹5,000: ₹300 off with coupon SAVE")["saves"] == 300
    assert read_offer("₹750 off")["kind"] == "condition not stated"
    assert read_offer("EMI: ₹2,399 x 12 m") == {"offer": "EMI: ₹2,399 x 12 m", "kind": "EMI"}  # paying in parts saves nothing
    assert read_offer("You pay ₹1,074.10 with coupon (limited sizes)", 1092) == {"offer": "You pay ₹1,074.10 with coupon (limited sizes)", "kind": "coupon", "saves": 17.9, "at_most": False}
    assert len(offers_of(at("a", offers=["₹750 off", "₹750 off View EMI offers", "₹750 off"]))) == 2


def test_only_the_price_that_everyone_pays_counts():
    page = at("a", 1000, fees=["+₹49 packing fee"], offers=["₹200 off with HDFC Bank Credit Card", "₹300 off with SBI Card", "₹100 off with coupon X"])
    everyone = payable(page)
    assert (everyone["listed_price"], everyone["fees"], everyone["you_pay"]) == (1000, 49, 1049)
    assert "with_your_card" not in everyone and len(everyone["not_counted"]) == 3
    mine = payable(page, "HDFC credit card, Axis")
    assert (mine["with_your_card"], len(mine["not_counted"])) == (849, 2)
    assert your_banks("HDFC credit card, SBI ,") == ["hdfc", "sbi"]


def test_an_offer_that_could_change_the_winner_is_mentioned_but_not_counted():
    pick, other = at("a", 1000), at("b", 1100, offers=["₹200 off with SBI Card"])
    assert offer_note(pick, [pick, other]) == 'b could cost ₹900 with an offer ("₹200 off with SBI Card"). It is not counted, because it needs a certain card.'
    assert offer_note(pick, [pick, other], "SBI").startswith("With your card, b could cost ₹900, less than here")
    assert offer_note(pick, [pick, at("b", 1300, offers=["₹200 off with SBI Card"])]) is None  # still more expensive


# ---------- The product ----------

def test_stores_can_agree_or_disagree_about_a_fact():
    a = at("Amazon", specs={"Battery Average Life": "30 Hours", "Item Weight": "250 g", "Package Weight": "900 g"})
    b = at("Flipkart", specs={"Battery life": "50 hrs", "Weight": "0.25 kg"})
    facts = {f["fact"]: (f["value"], f["verified"]) for f in product_facts([a, b])}
    assert facts["battery life"] == ("30 Hours (Amazon); 50 hrs (Flipkart)", "the stores disagree")
    assert facts["weight"] == ("250 g", "2 stores agree")
    assert product_facts([at("Amazon", title="Sony X5 Headphones, 30 Hours Battery")]) == [{"fact": "battery life", "value": "30 Hours", "verified": "stated by Amazon only"}]
    speaker = product_facts([at("Flipkart", title="Marshall Emberton II 30+Hour Playtime, 20 W Bluetooth Speaker"), at("Amazon", title="Marshall Emberton II Speaker, 30 Hours")])
    assert [(f["fact"], f["value"], f["verified"]) for f in speaker] == [("battery life", "30+Hour", "2 stores agree"), ("output power", "20 W", "stated by Flipkart only")]
    phone = product_facts([at("Flipkart", title="Samsung Galaxy S25 5G (Icyblue, 256 GB) (12 GB RAM)")])
    assert [(f["fact"], f["value"]) for f in phone] == [("memory", "12 GB RAM"), ("storage", "256 GB")]
    shirts = [at(store, title="Arrow Men Shirt", sizes=[{}], fabric=fabric) for store, fabric in (("Myntra", "Cotton Blend"), ("Amazon", "60% Cotton, 40% Polyester"))]
    assert product_facts(shirts) == [{"fact": "fabric", "value": "Cotton Blend", "verified": "stated by 2 stores, in other words"}]
    assert not disagree("IP67", "Yes, water resistant") and not disagree("Up to 30 hours with ANC, 50 hours without", "50 Hours")


def test_each_category_has_its_own_key_facts():
    names = {t: category_of(at("a", title=t)).name for t in ("Sony WH-CH720N Headphones", "Marshall Emberton II Bluetooth Speaker", "Apple iPhone 15 (128 GB)", "HP 15s Laptop", "LG 7 kg Washing Machine", "Puma Men Running Shoes", "Prestige Pressure Cooker")}
    assert list(names.values()) == ["headphones", "speaker", "phone or tablet", "laptop", "home appliance", "clothes and shoes", "product"]


def test_opinions_in_reviews():
    assert [opinion(t) for t in ("the sound is great", "not good at all", "no issues so far", "poor battery", "it is black", "great sound poor mic")] == [1, -1, 1, -1, 0, 0]


def test_what_buyers_praise_criticise_and_report_as_broken():
    def review(text, stars=5):
        return {"stars": stars, "text": text}

    group = [at("a", reviews_read=True, reviews=[
        review("Great sound and bass, but the battery is weak."),
        review("The sound is excellent. Sound, sound, sound: perfect sound."),  # counts once
        review("Stopped working after a month.", 1),
        review("My old ones were broken, these are great.", 5),  # not about this product
    ]), at("b", reviews=[review("never read by the agent")])]
    report = buyers_report(group)
    assert report == {"reviews_read": 4, "praised": {"sound": 2}, "criticised": {"battery": 1}, "failures": 1}


def test_a_better_product_needs_a_clear_difference():
    def product(name, score, price, rating):
        return {"product": name, "product_score": score, "lowest_price": price, "rating": rating, "sellers": [{"listing_id": name, "store": "a", "price": price}]}

    mine, close, better = product("Mine", 70, 1000, 4.0), product("Close", 73, 900, 4.1), product("Better", 82, 1200, 4.6)
    assert better_product(mine, [close, mine]) is None
    assert better_product(mine, [better, mine])["why"] == "score 82 against 70: rated 4.6 against 4.0, ₹200 more expensive"


def test_specifications_side_by_side_come_from_the_pages():
    pages = {"a": at("a", specs={"Battery Average Life": "30 Hours", "Item Weight": "250 g", "Weight": "249 g"}), "b": at("b", specs={"Battery life": "40 Hours"})}
    products = [{"product": id.upper(), "sellers": [{"listing_id": id}]} for id in "ab"]

    def rows(*names):
        return compare_specs(list(names), products, pages.get)

    assert rows("battery life", "weight", "driver size") == [{"specification": "battery life", "A": "30 Hours", "B": "40 Hours"}]  # one page or none states the others
    pages["a"].specs["Codec Version"] = "5.2"
    pages["b"].specs["CODEC VERSION"] = "5.4"
    assert {"specification": "codec version", "A": "5.2", "B": "5.4"} in rows()  # found without being asked
