"""The whole app in a real Chromium: the extension, the Python server and the agent. Only Gemini and the store pages are made up.

Run them alone with: pytest -m browser          See what happens: SHOW=1 pytest -m browser
"""
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest
import uvicorn
from fake_gemini import FakeGemini, call
from shops import Shops, product_page, results_page

from purchaseiq import server, tools

playwright = pytest.importorskip("playwright.sync_api", reason="needs: pip install -r requirements-dev.txt")
pytestmark = pytest.mark.browser
EXTENSION = Path(__file__).parent.parent / "extension"


@contextmanager
def python_server(port=0):
    running = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.05)
    try:
        yield running.servers[0].sockets[0].getsockname()[1]
    finally:
        running.should_exit = True
        thread.join(10)


@pytest.fixture
def chromium(tmp_path, monkeypatch):
    """Starts a Chromium with the extension, in which all addresses lead to the given shops."""
    monkeypatch.setattr(server, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(tools, "look_up", lambda domain: datetime(2010, 1, 1, tzinfo=timezone.utc))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    close = []
    with playwright.sync_playwright() as p:
        def start(shops: Shops):
            browser = p.chromium.launch_persistent_context(
                tmp_path / "profile", channel="chromium", headless=not os.getenv("SHOW"), viewport={"width": 420, "height": 900},
                args=[f"--disable-extensions-except={EXTENSION}", f"--load-extension={EXTENSION}", *shops.browser_flags])
            close.extend([browser.close, shops.close])
            return browser

        yield start
        for step in close:
            step()


def open_panel(browser, port, shop_url=None):
    """The side panel next to the page of a shop. (Here it is a tab, because a test cannot click the toolbar icon.)"""
    worker = browser.service_workers[0] if browser.service_workers else browser.wait_for_event("serviceworker")
    tab, tab_id = None, ""
    if shop_url:
        tab = browser.new_page()
        tab.goto(shop_url)
        tab_id = worker.evaluate("async (url) => (await chrome.tabs.query({})).find((t) => t.url === url).id", tab.url)
    panel = browser.new_page()
    panel.goto(f"chrome-extension://{worker.url.split('/')[2]}/sidepanel.html?port={port}&tabId={tab_id}")
    playwright.expect(panel.locator("#server, #status.offline").last).not_to_be_empty()  # connected, or it says why not
    return panel, tab


def ask(panel, question):
    panel.fill("#question", question)
    panel.click("#send")
    return finished(panel)


def finished(panel, runs=1):
    """Wait until the last question is answered, and return its section."""
    expect = playwright.expect
    expect(panel.locator(".run")).to_have_count(runs)
    run = panel.locator(".run").last
    expect(run.locator(".answer, .error")).to_have_count(1, timeout=60_000)
    expect(panel.locator("#send")).to_have_text("Run")
    return run


DENIED = "<title>Access Denied</title><h1>Access Denied</h1>"
REVIEWS = [(5, "The sound is great and the bass is deep."), (4, "Good sound, but the headband hurts after two hours."), (5, "Excellent battery, it lasts for days."), (2, "The microphone is poor for calls.")] * 3


def test_a_product_page_from_question_to_decision(chromium, monkeypatch):
    here = "https://www.flipkart.com/sony-x5/p/itm1"
    page = {"title": "Sony WH-X5 Wireless Headphones", "brand": "Sony", "warranty": "1 Year Warranty", "seller": "GoodSeller", "returns": "7 days return", "rating": 4.4}
    browser = chromium(Shops({
        "www.flipkart.com": {
            "/sony-x5/p/itm1": product_page(**page, price=24999, mrp=49999, count=900, countdown=600, offers=["Flat ₹3,000 instant discount on HDFC Bank Credit Card"], specs={"Battery Life": "30 Hours", "Weight": "250 g"}),
            "/search": results_page(("/sony-x5/p/itm1", page["title"], 24999, "x5.png")),
        },
        "www.amazon.in": {
            "/dp/B0000000X5": product_page(**page, price=22490, mrp=29999, count=5000, reviews=REVIEWS, specs={"Battery Average Life": "50 Hours", "Item Weight": "250 Grams"}),
            "/s": results_page(("/dp/B0000000X5", page["title"], 22490, "x5.png"), ("/dp/B0000000C1", "Case for Sony WH-X5", 499, "case.png")),
        },
        "www.vijaysales.com": {"/search-listing": results_page(("/p/P1/other", "Boat Rockerz 450 Headphones", 1499, "boat.png"))},
        "www.tatacliq.com": {"/search/": DENIED},
    }))
    script = [
        [call("read_product")],
        [{"text": "It is a Sony WH-X5 at ₹24,999. I will compare the other stores and test the deal."}, call("search_store", query="Sony WH-X5", model="WH-X5"), call("test_deal", listing_id="page-1")],
        [call("read_reviews", listing_id="amazon-1"), call("check_retailer", listing_id="amazon-1"), call("check_retailer", listing_id="page-1")],
        [call("rank_options", listing_ids=["page-1", "amazon-1"], priority="balanced")],
        [{"text": "Buy it at Amazon for ₹22,490, from a reliable seller."}],
        [{"text": "Buy it at Amazon for ₹22,490. The deal here is not real: its countdown restarts."}],
    ]
    with FakeGemini(*script) as gemini, python_server() as port:
        monkeypatch.setenv("GEMINI_BASE_URL", gemini.url)
        panel, tab = open_panel(browser, port, here)
        loaded = tab.evaluate("performance.timeOrigin")
        run = ask(panel, "Should I buy this?")

        card = run.locator(".decision")
        assert card.locator(".verdict").inner_text() == "BUY ELSEWHERE"
        assert card.locator(".because").inner_text() == "Amazon is ₹2,509 cheaper than this page."
        assert card.locator(".pick").inner_text() == "₹22,490 at Amazon"
        playwright.expect(card.locator(".verdict")).to_be_in_viewport(ratio=1)  # the panel scrolls back to it at the end
        assert card.locator("details[open]").count() == 0  # the decision first, the evidence on a click
        text = card.evaluate("(e) => e.textContent")
        assert "“50% off” contradicted" in text and "“The offer ends soon” contradicted" in text and "“1 Year Warranty” stores agree" in text
        assert "50 Hours (Amazon); 30 Hours (Flipkart)the stores disagree" in text and "250 Gramsall" not in text
        assert "4 visible reviews. Buyers praise sound (2), battery (1). Buyers criticise comfort (1), calls (1)." in text  # the same text counts once
        assert run.locator(".answer").inner_text().endswith("its countdown restarts.")
        assert 'No tool can prove "reliable seller"' in run.locator(".check").inner_text()
        assert run.locator(".tool_call").count() == 7 and run.locator(".step.query:has-text('Query')").count() == 6
        assert "blocked the automatic check" in run.inner_text()  # Tata CLiQ: reported, not worked around

        assert tab.evaluate("performance.timeOrigin") == loaded  # the second reading did not reload the user's page
        assert len(browser.pages) == 3  # the empty first tab, the shop and the panel: every background tab is closed again

        if folder := os.getenv("SCREENSHOTS"):
            panel.screenshot(path=f"{folder}/card.png")
            panel.evaluate("document.querySelectorAll('.decision details').forEach((d) => (d.open = true))")
            panel.set_viewport_size({"width": 420, "height": 2300})
            panel.screenshot(path=f"{folder}/card-open.png")


def test_clothes_a_look_alike_is_decided_by_the_user(chromium, monkeypatch):
    here = "https://www.myntra.com/shirts/arrow/1/buy"
    shirt = {"title": "Arrow Men Slim Fit Cotton Shirt", "brand": "Arrow", "mrp": 1999, "returns": "14 days return", "seller": "Fashion Ltd", "rating": 4.2, "count": 300, "sizes": [("40", True), ("42", False)]}
    browser = chromium(Shops({
        "www.myntra.com": {"/shirts/arrow/1/buy": product_page(**shirt, price=1499, photo="blue.png")},
        "www.amazon.in": {
            "/s": results_page(("/dp/B0000000A1", shirt["title"], 1299, "blue-cut.png")),
            "/dp/B0000000A1": product_page(**shirt, price=1299, photo="blue-cut.png"),  # the same photo, cut differently, and the same list price
        },
        "www.flipkart.com": {
            "/search": results_page(("/arrow/p/itm2", shirt["title"], 999, "blue-striped.png")),
            "/arrow/p/itm2": product_page(**shirt, price=999, photo="blue-striped.png"),  # the same outline and colour, but striped
        },
        "www.nykaafashion.com": {"/catalogsearch/result/": DENIED},
        "www.tatacliq.com": {"/search/": DENIED},
    }))
    rank = [call("rank_options", listing_ids=["page-1", "amazon-1", "flipkart-1"], priority="price")]
    script = [
        [call("read_product")],
        [call("find_same_item", listing_id="page-1"), call("test_deal", listing_id="page-1")],
        [call("check_retailer", listing_id="amazon-1"), call("check_retailer", listing_id="page-1"), call("read_reviews", listing_id="amazon-1")],
        rank, [{"text": "Buy it at Amazon for ₹1,299."}],
        [call("check_retailer", listing_id="flipkart-1"), call("read_reviews", listing_id="flipkart-1")], rank, [{"text": "Buy it at Flipkart for ₹999."}],
    ]
    with FakeGemini(*script) as gemini, python_server() as port:
        monkeypatch.setenv("GEMINI_BASE_URL", gemini.url)
        panel, _ = open_panel(browser, port, here)
        panel.evaluate("document.querySelector('#settings').open = true")
        panel.fill("#size-tops", "40")
        run = ask(panel, "Is this shirt cheaper elsewhere?")
        assert run.locator(".pick").inner_text() == "₹1,299 at Amazon"
        text = run.locator(".decision").evaluate("(e) => e.textContent")
        assert "Proven: same photo, same list price ₹1,999, same fit." in text and "Size 40 is offered." in text
        assert "Flipkart ₹999" in run.locator(".alike").inner_text()  # cheaper, but it is another shirt as far as anyone can prove

        run.locator(".alike button").click()  # the user compares the photos and says that it is the same
        run = finished(panel, runs=2)
        assert run.locator(".pick").inner_text() == "₹999 at Flipkart"
        assert "confirmed by you" in run.locator(".decision").evaluate("(e) => e.textContent")
        assert len(gemini.requests[-1]["contents"]) > len(gemini.requests[4]["contents"])  # the second question carries the first


def read(browser, html):
    """What page.js reads on a page. The product page is read as Chrome shows it: with its styles, but without the extension."""
    page = browser.new_page()
    page.goto("https://www.amazon.in/empty")
    page.set_content(html)
    page.add_script_tag(path=EXTENSION / "page.js")
    return page.evaluate("purchaseIQ.readProduct()")


def test_the_page_reader_is_not_misled(chromium):
    browser = chromium(Shops({"www.amazon.in": {"/empty": "<title>x</title>"}}))
    advert = '<a href="/other/p/2"><div style="font-size:40px">₹14,999</div><s>₹64,990</s></a>'
    page = read(browser, product_page("Marshall Emberton II Speaker", 13999, mrp=19999) + advert)
    assert (page["price"], page["mrp"]) == (13999, 19999)  # not those of the advert, although it is larger
    delivery = "<p>Bank offers</p><p>₹49 off</p><p>Delivery by 26 Dec</p><p>Order in 01h 59m 54s</p>"
    assert read(browser, product_page("Park Avenue Men Trousers", 965) + delivery)["timer"] is None  # the end of the day at the warehouse, not of a deal
    assert read(browser, product_page("Park Avenue Men Trousers", 965) + "<p>Offer ends in 01h 59m 54s</p>")["timer"]["seconds_left"] == 7194
    one_line = read(browser, product_page("Park Avenue Men Trousers", 965) + "<div>DealBazaar Park Avenue Trousers 4.9 (212 Ratings)<br>Hurry! This deal ends in <b>09:59</b></div>")["timer"]["text"]
    assert one_line.endswith("This deal ends in 09:59") and len(one_line) < 50  # not half of the page
    blocked = read(browser, "<title>Access Denied</title><h1>Access Denied</h1>")
    assert blocked["blocked"] and blocked["price"] is None


def test_the_panel_waits_for_the_server_and_can_stop_a_run(chromium, monkeypatch):
    browser = chromium(Shops({"www.amazon.in": {"/s": results_page()}}))
    with python_server() as port:
        pass  # a free port, where nobody listens any more
    panel, _ = open_panel(browser, port)
    playwright.expect(panel.locator("#status")).to_contain_text("The Python server is not running")
    assert panel.locator("#send").is_disabled()
    with FakeGemini([call("search_store", store="amazon", query="headphones")]) as gemini, python_server(port):
        monkeypatch.setenv("GEMINI_BASE_URL", gemini.url)
        playwright.expect(panel.locator("#send")).to_be_enabled(timeout=15_000)  # it connects by itself
        panel.fill("#question", "Find me headphones")
        panel.click("#send")
        panel.wait_for_selector(".tool_call")
        panel.click("#send")  # now it says Stop
        panel.wait_for_selector(".error")
        assert panel.locator(".error").inner_text() == "Stopped by you."
        assert panel.locator("#send").inner_text() == "Run"
        panel.click("#reset")
        assert panel.locator(".run").count() == 0 and panel.locator("#examples").is_visible()
