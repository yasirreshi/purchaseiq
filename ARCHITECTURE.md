# How PurchaseIQ works

What it is, how to set it up and which tools it used in each example: see [README.md](README.md).

**Contents:** [Architecture](#architecture) · [The technology of each part](#the-technology-of-each-part) · [The agent's interactions](#the-agents-interactions) · [The agent loop](#the-agent-loop) · [An example run](#an-example-run) · [The nine tools](#the-nine-tools) · [Evidence and trust](#evidence-and-trust) · [Is it the same item?](#is-it-the-same-item) · [What do you really pay?](#what-do-you-really-pay) · [Is it a good product?](#is-it-a-good-product) · [How the decision is made](#how-the-decision-is-made) · [Reading store pages](#reading-store-pages) · [Price tracking](#price-tracking) · [When something goes wrong](#when-something-goes-wrong) · [Cost and limits](#cost-and-limits) · [Permissions and privacy](#permissions-and-privacy) · [Troubleshooting](#troubleshooting) · [Limits](#limits) · [Files and tests](#files-and-tests)

## Architecture

The picture shows the whole project: the parts and where they run, how one question flows through them, and which file does what. The example on the right is a real run, [log 2](logs/2-flipkart-page.md).

<a href="docs/architecture.png"><img src="docs/architecture.png" width="1080" alt="The picture has three parts. The parts: you, the Chrome extension and the Python server on your computer, and the Gemini LLM at Google. The extension reads six online stores. The flow in ten steps: 1 Ask, 2 Remember, 3 Reason, 4 Act with nine tools, 5 Read store pages, 6 Judge with rules in code, 7 Observe. Steps 2 to 7 repeat until there is enough evidence. Then 8 Check the answer, 9 Show the decision, 10 Keep watching the price. Each step names its files and gives an example from a real run. Last, the rest of the project."></a>

Why it is split this way: only an extension can show a side panel and read pages in your own browser, and Chrome runs extensions in JavaScript. Everything that thinks is Python.

| Part | Decides or does | Never does |
|---|---|---|
| **The LLM** | Which tool to call next, what to compare, how to explain the result | Arithmetic, scores or the verdict |
| **Python** | Runs the loop and the tools, proves that two offers are the same item, calculates costs, weighs the evidence, works out the verdict, checks the LLM's answer | Choose the next step |
| **The extension** | Shows the panel, reads pages when Python asks for it, checks tracked prices | Compare, calculate or decide, or click and type on a store page |
| **You** | Decide and buy. You can also confirm a look-alike that the code could not prove | |

The LLM names a listing by its id, such as `amazon-1`, and never passes its price. The price always comes from the page that was read, so the LLM cannot change or invent it in a calculation. It does pass the EMI, fee and offer amounts that it read in an earlier result.

## The technology of each part

### Chrome extension: steps 1, 5, 9 and 10

This is all you see: a panel next to the shop page. The extension is also the only part that touches web pages.

| Component | Technology | What it does, and why we chose it |
|---|---|---|
| [Side panel](extension/sidepanel.js) | HTML, CSS, JavaScript, `chrome.sidePanel` | Stays open next to the shop page, and shows the decision card and every step. Chrome loads the folder as it is, without a build step |
| Settings | `chrome.storage` | Keeps your budget, brands, cards, sizes and tracked prices in this browser. So there is no database |
| Page reader: [browser.js](extension/browser.js), [page.js](extension/page.js) | `chrome.tabs`, `chrome.scripting` | Opens a store page in a background tab, and reads it when it is complete. A real browser also sees the parts that a store fills in later |
| [Price tracker](extension/track.js) | `chrome.alarms`, `chrome.notifications` | Checks tracked prices every 6 hours while Chrome is open. It needs neither the LLM nor Python |

### Python server, the connection: between all steps

| Component | Technology | What it does, and why we chose it |
|---|---|---|
| [Local server](purchaseiq/server.py) | FastAPI, Uvicorn, `python-dotenv` | Accepts only this computer, and only browser extensions. It reads the Gemini key from the file `.env`, so the key never reaches the browser |
| Channel | WebSocket with JSON messages | Both sides can send at any time. Python shows each step live, and can ask for a page while your question is running |
| [Log](purchaseiq/log.py) | Markdown file | Saves each chat with every query, tool call and result |

### Python server, the agent: steps 2, 3, 7 and 8

Here the reasoning happens. The LLM chooses each step, and Python carries it out.

| Component | Technology | What it does, and why we chose it |
|---|---|---|
| [Agent loop](purchaseiq/agent.py) | Python 3.11+, `asyncio` | Our own loop, without an agent framework, so every step is visible. The tools of one turn run at the same time |
| Memory | Python list | Holds the whole conversation. It is sent with every query, because the LLM keeps nothing itself |
| [LLM](purchaseiq/llm.py) | `gemini-3.5-flash-lite`, `google-genai` SDK | Reads the evidence, and replies with tool calls or an answer. It has a free tier. The SDK could run tools by itself, but we switched that off: our loop does it |
| [Answer check](purchaseiq/answer.py) | Python | Compares the LLM's answer with the evidence before you see it |

### Python server, tools and rules: steps 4 and 6

The tools are what the LLM can do. The rules are what it must not do itself: calculate and decide.

| Component | Technology | What it does, and why we chose it |
|---|---|---|
| [Nine tools](purchaseiq/tools.py) | Python functions, JSON schemas | The schema tells the LLM what a tool needs. The same schema checks the input before the tool runs |
| Rules: [match](purchaseiq/match.py), [costs](purchaseiq/calc.py), [evidence](purchaseiq/evidence.py), [decision](purchaseiq/decision.py) | Python | Prove that two offers are the same item, work out the costs and give the verdict. The same facts always give the same result, and that can be tested |
| [Photo comparison](purchaseiq/photo.py) | NumPy | Finds out if two stores show the same photo, without a second AI model |
| Website age | [rdap.org](https://rdap.org) | A public service without a key. The age is one sign of whether a shop can be trusted |

The tests use **pytest** and **Playwright**, and cover all parts except the 6-hour price check and its alert. See [Files and tests](#files-and-tests).

## The agent's interactions

Who talks to whom, in the order of time. The numbers are the steps in the [picture](#architecture):

```mermaid
%%{init: {"sequence": {"actorMargin": 24, "width": 130}}}%%
sequenceDiagram
    actor Y as You, in the panel
    participant A as Agent loop
    participant L as LLM
    participant T as Tools, rules
    participant B as Browser

    Y->>A: 1. "Should I buy this?"
    loop until there is enough evidence
        A->>L: 2. conversation<br/>and tool list
        L-->>A: 3. a reason,<br/>and tool calls
        A-->>Y: every step, live
        A->>T: 4. run the calls, at the same time
        T->>B: 5. read these<br/>store pages
        B-->>T: prices, sellers,<br/>reviews
        T->>T: 6. judge them
        T-->>A: 7. facts, an error, or "Not final yet"
    end
    L-->>A: an answer,<br/>no tool calls
    A->>A: 8. check it
    A-->>Y: 9. decision card, answer
    B-->>Y: 10. an alert when the price drops, if you want
```

**What the agent exchanges with each partner:**

| Partner | The agent sends | It gets back | Connection |
|---|---|---|---|
| **You** | Each step, the decision card, the answer | A question, your settings, **Stop**, or "this is the same item" | WebSocket |
| **LLM** | Instructions, the whole conversation, nine tool schemas | A reason and tool calls, or an answer | HTTPS |
| **Tools** | The name of a tool and its input | Facts, findings, a next step, or an error | Python calls |
| **Browser**, through the tools | The address of a page, a photo, or a price to watch | Prices, sellers, offers, reviews, small copies of photos | The same WebSocket |
| **rdap.org**, through a tool | The name of the shop's website | The date when it was registered | HTTPS |

A click on the icon opens the panel, and gives the extension access to this one tab. Python reaches the browser through the open panel, so the panel has to stay open while the agent works.

**The agent corrects itself in three of these exchanges:**

- **A wrong tool call:** the tool does not run, and its error says what to change. See [the nine tools](#the-nine-tools).
- **Missing evidence:** `rank_options` replies "Not final yet" and names the check. See [log 1, response 3](logs/1-demo-shop.md#llm-response-3).
- **An answer without proof:** it goes back to the LLM with the reason. See [log 1, response 6](logs/1-demo-shop.md#llm-response-6).

## The agent loop

```mermaid
flowchart TB
    q(["Your question"]) --> send
    send["<b>Query</b><br/>The whole conversation<br/>and the list of tools"] --> reply["<b>LLM response</b><br/>Tool calls, or an answer?"]
    reply -->|an answer| check["<b>Check the answer</b><br/>Is the evidence complete?<br/>Every amount from a tool?<br/>Same verdict and store?<br/>No praise without a source?"]
    reply -->|tool calls| run["<b>Tool calls</b><br/>Run all calls of this turn<br/>at the same time"]
    run --> result["<b>Tool results</b><br/>Add each result or error<br/>to the conversation"]
    result -->|next query| send
    check -->|fine| answer(["<b>Final answer</b>"])
    check -->|"not fine: back<br/>with the reason"| send
```

This is the core of [agent.py](purchaseiq/agent.py), shortened:

```python
for n in range(1, MAX_QUERIES + 1):
    reply = await call_llm(history)          # the whole conversation, every time
    history.append(reply.content)            # the LLM's own words, unchanged

    if not reply.tool_calls:                 # no tool call means: this is the answer
        objection = objection_to(reply.text, history, context)
        if not objection:
            return reply.text
        history.append(user_text(f"Do not answer yet. {objection}"))
        continue

    results = [await run_tool(call) for call in reply.tool_calls]
    history.append({"role": "user", "parts": results})
```

- **The conversation is the agent's only memory of what happened.** The LLM keeps nothing between queries, so everything is sent each time: the question, each LLM response, each tool call and each result.
- **The LLM is in charge of the steps.** No order is fixed in the code. The instructions give advice, and `rank_options` returns a `next_step` when something important has not been checked.
- **It ends when the LLM answers without calling a tool.** There is a limit of 18 queries. When only two are left, the LLM is told to answer with what it has, and to say what could not be checked.
- **Follow-up questions continue the same conversation**, until you press **New chat**.

**An answer is checked before you see it.** It goes back to the LLM with the reason, at most twice, in these cases:

| The answer … | Example |
|---|---|
| comes too early | The deal on the open page was not tested |
| has an amount that no tool returned | A saving of ₹2,639 rounded to ₹2,600 |
| hides the verdict, or names another store first | The decision is AVOID, but the answer does not say so |
| praises without a source | "An established seller", which no page can prove. "Comfortable", if no review says it |

## An example run

This is the first question of [log 1](logs/1-demo-shop.md): "Should I buy this?" in our dishonest [demo shop](demo). It is a real run with Gemini, and the four other stores are live.

```mermaid
sequenceDiagram
    actor You
    participant A as Agent loop
    participant L as LLM (Gemini)
    participant T as Tools

    You->>A: Should I buy this?
    A->>L: Query 1 (1 message)
    L-->>A: read_product
    A->>T: read the open page
    T-->>A: Sony WH-1000XM5, ₹24,999 plus a<br/>₹199 fee, "50% off", a countdown

    A->>L: Query 2 (3 messages)
    L-->>A: search_store, test_deal,<br/>check_retailer, read_reviews
    A->>T: four tools at the same time
    T-->>A: The countdown restarts. Other stores<br/>are cheaper. This page has no reviews

    A->>L: Query 3 (5 messages)
    L-->>A: rank_options
    A->>T: rank five offers
    T-->>A: Not final yet: check four sellers,<br/>and read reviews at Amazon

    A->>L: Query 4 (7 messages)
    L-->>A: check_retailer ×4, read_reviews
    A->>T: do the missing checks
    T-->>A: Amazon only replaces. Tata CLiQ<br/>takes nothing back

    A->>L: Query 5 (9 messages)
    L-->>A: rank_options
    A->>T: rank again
    T-->>A: Buy elsewhere:<br/>Amazon, ₹1,699 cheaper

    A->>L: Query 6 (11 messages)
    L-->>A: an answer that praises<br/>an "established seller"
    Note over A: No tool can prove that:<br/>the answer goes back

    A->>L: Query 7 (13 messages)
    L-->>A: a better answer
    A->>You: No. Buy it at Amazon
```

The agent corrected itself twice here: in query 4, because evidence was missing, and in query 7, because its own answer said too much. The input grew from 2,685 tokens in query 1 to 10,356 in query 7, because each query carries everything before it.

## The nine tools

| Tool | Input | What it does |
|---|---|---|
| `read_product` | a listing, or nothing for the open page | Reads the price, MRP, seller, offers, fees, returns, warranty and key facts. For clothes also colour, fabric, fit and sizes |
| `search_store` | query, model, store, highest price | Finds a product by its model in four stores at once, and tells the exact model from other sizes, variants, accessories and used items. Without a model it finds alternatives |
| `find_same_item` | a listing, store, query | Finds the same clothes, shoes or bag in the other stores, and says if that is proven, another colour, or only a look-alike |
| `read_reviews` | a listing | Reads the visible reviews: what buyers praise and criticise, reported failures, and unusual patterns |
| `check_retailer` | a listing | Checks the seller's rating, the return policy and the age of the website, and lists concerns |
| `test_deal` | a listing | Loads the page again to see if the countdown restarts, and compares the discount and the MRP with other stores |
| `calculate_cost` | a listing, fees, offer, EMI | Adds fees, keeps conditional offers apart, and finds the interest hidden in an EMI |
| `rank_options` | listings, priority, specifications to compare | Scores products and sellers, and returns the decision, or what still has to be checked |
| `track_price` | a listing, a target price | Watches the price after the chat and alerts you |

A tool is a Python function with a description and a schema. This is all that is needed to add one:

```python
@tool(
    "Check who sells one listing and how safe it is to buy there: seller name and rating, returns, …",
    listing_id=arg("string", 'The listing_id from read_product or search_store, e.g. "amazon-1".', required=True),
)
async def check_retailer(context: Context, listing_id: str) -> dict:
    ...
```

**Errors are written for the LLM, so that it can fix its own call.** The input is checked before a tool runs, and the error says what to change:

```text
LLM    calculate_cost {"listing_id": "page-1", "offer_discount": 1300}
Tool   error: "offer_discount needs offer_condition: who can use this offer?"
```

## Evidence and trust

Shops, sellers and reviewers all claim things. So each finding on the card says what it rests on, who confirms it, when it was read, and how far to trust it. This is worked out in [evidence.py](purchaseiq/evidence.py):

<img src="docs/evidence.png" width="377" alt="The section The evidence: seven checks, each with its source, the number of sources, a confidence level and the time.">

| A finding rests on | One such source counts as |
|---|---|
| The store's own page, for example a price | high confidence |
| The public domain register, our own comparison, or your confirmation | high |
| Search results only: the page was not opened | medium |
| What the store states about itself, for example the seller rating or the return policy | medium |
| What buyers write | medium |

- **Ratings and reviews from two or more stores** raise the confidence by one step, because different buyers wrote them. Stores that repeat the same MRP or warranty do not, because they often copy it from the maker.
- **Old readings lower it.** A price that is older than 30 minutes is read again before the ranking. If that fails, the card shows its age.
- **Contradictions and thin evidence** count as low, for example a rating from fewer than 50 people.
- **The decision is never surer than its evidence.** Low confidence in the product match, the price or the seller lowers the confidence of the decision.

**The store's selling claims are checked one by one:** the discount, the MRP, the countdown, the stock message, "No Cost EMI" and the warranty. Each is confirmed, exaggerated, contradicted or unverified. For the MRP and the warranty, the best result is "stores agree": it shows that the stores say the same, not that it is true. For example, "26% off" is contradicted if the page is more expensive than the other stores.

## Is it the same item?

A saving is only real if both offers are the same thing. This is decided in [match.py](purchaseiq/match.py) and [photo.py](purchaseiq/photo.py), never by the LLM.

**Electronics and appliances** have a model name. Spaces and dashes are ignored, so WH1000XM5 matches WH-1000XM5. An iPhone 15 Pro is a *variant* of an iPhone 15, and so are another storage size, another generation, a pack of two, a gift box, or a tablet with a SIM slot. Cases, cables and refurbished items are recognised. If the LLM shortens a name, for example "Echo Dot" for an Echo Dot (5th Gen), `search_store` tells it to use the full name. Colours count as the same product. If the offer has another colour than your page, the card says so.

**Clothes, shoes and bags** usually have no model name, and one brand can sell several different "regular fit beige trousers". So `find_same_item` needs proof:

```mermaid
flowchart TB
    offer["An offer of the same brand<br/>in another store"] --> against["Does anything differ?<br/>Garment, pack, code …"]
    against -->|yes| out(["<b>Ruled out</b>"])
    against -->|no| colour["Another colour?"]
    colour -->|yes| variant(["<b>Variant</b><br/>shown with its price"])
    colour -->|no| code["Same style code<br/>of the maker?"]
    code -->|yes| same(["<b>Same item</b><br/>compared as an offer"])
    code -->|not stated| photo["Same photo, and same<br/>list price, fabric or fit?"]
    photo -->|yes| same
    photo -->|no| unproven(["<b>Not proven</b><br/>shown with both photos"])
```

Brands give all stores the same pictures, so a photo is good evidence. Stores crop them differently, so the code searches one photo inside the other and compares the picture, the colour and the pattern. **Not proven is an honest answer:** you see both photos side by side, and can press **It is the same item**.

### How well does it work?

A wrong "same" is the worst mistake, because it promises a saving on another product. We labelled real titles from store searches by hand, and then ran the matcher on them:

| Test | First run | Now |
|---|---|---|
| 95 titles for 13 products | 88 right, 7 wrongly called the same | 95 right |
| 37 new titles for 10 other products, labelled after those fixes | 35 right, 1 wrongly called the same, 1 match missed | 36 right, 1 match missed |
| 50 new titles for 10 products chosen beforehand, drawn at random from the first results of four stores | 41 right, 5 wrongly called the same, 4 matches missed | 49 right, 1 match missed |
| 17 pairs of clothes, shoes and bags, with drawn test pictures | 15 right, 1 wrongly called the same | 16 right, 1 colour variant called "not proven" |

Only the first runs are blind. The numbers under "Now" include fixes made for these very cases, so they say little about new products. The first run with the 50 random titles is the fairest guide: it called a cheaper model (Phone 3a Lite), a newer generation, a wireless version and a gift box the same product. These four kinds of mistake are fixed.

Two limits: we wrote both the labels and the matcher, and many of the 50 titles are easy, for example a headset in a search for a shaver. The cases are in [benchmark.json](tests/benchmark.json), and `pytest tests/test_benchmark.py -s` runs them.

## What do you really pay?

Shops mix three amounts. [prices.py](purchaseiq/prices.py) keeps them apart:

| Amount | Made of | Used to compare offers? |
|---|---|---|
| **You pay** | The price and the fees that everyone pays | Yes |
| **With your card** | Also one offer of a bank that you named in Settings | No, only shown |
| **Not counted** | Coupons, cashback, exchange, EMI and offers for other cards | No, listed with their condition |

If an offer that is not counted could make another store cheaper, the card says so.

**Is the deal real?** `test_deal` reads the page twice, at least 8 seconds apart:

```mermaid
flowchart TB
    two["Read the page,<br/>and read it again"] --> fake["Countdown restarted,<br/>or more stock than before?"]
    fake -->|yes| misleading(["<b>misleading</b>"])
    fake -->|no| prices["Compare with the middle<br/>of the other prices"]
    prices -->|5% or more<br/>below it| good(["<b>good price</b>"])
    prices -->|less than<br/>5% apart| ordinary(["<b>ordinary price</b>"])
    prices -->|5% or more<br/>above it| over(["<b>overpriced</b>"])
    prices -->|no other<br/>price| unknown(["<b>not enough data</b>"])
```

It also reports an MRP that is higher than in all other stores, and a lower price that this browser has recorded before. In the six supported stores, the second reading happens in a background tab, so your own tab is not disturbed.

**What does the EMI cost?** The code looks for the interest rate at which the monthly payments pay back the price. For ₹2,399 × 12 on ₹24,999 that is 26.9% a year.

## Is it a good product?

The cheapest offer is no help if the product is bad. [quality.py](purchaseiq/quality.py) looks at what matters for each kind of product:

| Category | Key facts |
|---|---|
| Headphones, speakers | battery life, water resistance, weight, Bluetooth, and noise cancelling or output power |
| Phones, tablets, laptops, watches | memory, storage, processor, screen, battery, camera, weight or GPS, depending on the kind |
| Televisions, home appliances | screen, resolution and refresh rate, or capacity, energy rating, noise and power |
| Clothes and shoes | fabric and fit |

<img src="docs/product.png" width="377" alt="The sections What Flipkart claims and The product: key facts such as battery life, each with the stores that state it.">

- **Facts are compared between stores.** In this example the stores disagree about the battery life, and the card says so. The picture is older than the wording "stores agree", so it still shows "confirmed" for the MRP and the warranty.
- **Reviews are sorted by topic:** what buyers praise, what they criticise, and how many report a failure.
- **A better product is suggested** if another compared product scores at least 5 points higher in rating and price together.
- **There is no quality score of our own.** Nothing was tested by PurchaseIQ, so facts stay "stated by the stores" and opinions stay "written by buyers".

## How the decision is made

[decision.py](purchaseiq/decision.py) works out seven checks for the recommended offer, and an eighth for clothes. Each one is good, a caution, bad or unknown:

| Check | Looks at | Needed for a verdict |
|---|---|---|
| **Same product** | Exact model and size, or the proof for clothes, and new | yes |
| **Price** | Difference to the lowest price of all stores, with fees | yes |
| **Seller** | Name, rating, age of the website. A seller that the page does not name costs 10 points of trust | yes |
| **Customer rating** | Stars and number of ratings from all compared stores | |
| **What buyers report** | Praise, criticism and failures in the visible reviews | |
| **Returns and warranty** | Refund, replacement only, none, or not stated | |
| **Extra costs** | Fees shown on the page | |
| **Your size** | Only for clothes and shoes: is it offered? | |

The first rule that applies gives the verdict:

```mermaid
flowchart TB
    rank["Best offer for the product<br/>on the open page"] --> need["Is a check still open that<br/>could change the answer?"]
    need -->|yes| more(["<b>INSUFFICIENT EVIDENCE</b><br/>and what to do next"])
    need -->|no| stock["Is it, and your<br/>size, in stock?"]
    stock -->|no| wait1(["<b>WAIT</b>"])
    stock -->|yes| bad["Bad rating or seller, not<br/>new, or a misleading deal?"]
    bad -->|yes| avoid(["<b>AVOID</b>"])
    bad -->|no| other["Found in a<br/>second store?"]
    other -->|no| alone(["<b>INSUFFICIENT EVIDENCE</b><br/>nothing to compare with"])
    other -->|yes| budget["Above your budget, or<br/>clearly cheaper before?"]
    budget -->|yes| wait2(["<b>WAIT</b>"])
    budget -->|no| here["Is your page<br/>the best offer?"]
    here -->|yes| buy(["<b>BUY</b>"])
    here -->|no| elsewhere(["<b>BUY ELSEWHERE</b>"])
```

**Which offer is best?** Two scores out of 100 answer two questions:

| Score | Made of |
|---|---|
| **Product** | Rating and price: 60/40 for a balanced choice, 80/20 for quality, 30/70 for price. "The best" or "the cheapest" in your question sets this, otherwise the LLM chooses. Ratings from few people count less |
| **Seller** | Half price, half trust. Trust starts at 100 for a checked seller and at 60 for an unchecked one. Each concern lowers it, for example "Cannot be returned" by 25 |

**How firm is it?** The code decides again under slightly different conditions: another price 2% lower, or price, rating and trust a little more or less important. If another offer would win, the card says **close call** and names it. It also says what could change the decision, for example: "If Flipkart drops to about ₹23,411 (1% less), it wins."

- **Unknown is never shown as good.** Confidence is high only if every check has an answer and the decision is firm.
- **WAIT because of the price needs facts.** It appears only if this browser has recorded the price for at least a week and saw it at least 5% lower.
- **Without an open product page** the decision is about the best product found.

## Reading store pages

```mermaid
flowchart LR
    ask["Python asks<br/>for a page"] --> open["Open a<br/>background tab"]
    open --> read["page.js<br/>reads it"]
    read --> same["Complete, and<br/>same as the<br/>last reading?"]
    same -->|"no: wait<br/>0.8 s"| read
    same -->|yes| save(["Facts go<br/>to Python"])
    same -->|"blocked, or no<br/>price after 18 s"| no(["Error for<br/>the LLM"])
```

At most four tabs are open at a time, and each one is closed after reading. Stores fill in parts of a page after it loads, so a page counts as complete only when two readings in a row are equal. The price is the rupee amount in the largest type, leaving out crossed-out prices, EMIs and savings. Ratings come first from the structured data that stores publish for search engines.

## Price tracking

```mermaid
flowchart LR
    start["Save the page<br/>and the target"] --> timer["Every 6 hours"]
    timer --> read["Read the page,<br/>save the price"]
    read --> hit["At or below<br/>the target?"]
    hit -->|no| timer
    hit -->|yes| alert(["Notification"])
```

Tracking starts with the `track_price` tool or the button on the card. It runs in the extension ([track.js](extension/track.js)), so it needs neither the LLM nor the Python server, only an open Chrome. The list is under **Tracked prices** in the panel. The recorded prices also help the decision: they show if a "sale" was cheaper before.

## When something goes wrong

| Problem | What happens |
|---|---|
| The LLM sends a wrong or missing argument | The tool does not run. The error says what to fix, and the LLM tries again |
| The LLM sends an empty reply | The loop tells it so and asks again |
| The LLM's answer is not supported by the evidence | The answer goes back with the reason |
| Gemini is busy, rate-limited or silent for 40 seconds | Up to 5 attempts. The panel says how long it waits |
| The free limit of the day is used up | No more attempts. The message says when the limit starts again |
| Gemini fails for good, or all 18 queries are used | If at least two offers were found, you still get a card from the evidence so far. It needs no LLM |
| A store blocks the check or does not load | The error says so. The agent goes on with the other stores, and says what it could not check |
| You press **Stop** | The run ends and its tabs close. Earlier questions in the chat are kept |
| The Python server is not running | The panel says so, and connects by itself when it starts |
| A web page contains instructions for the AI | The instructions say to treat page text as data. The tools also cannot buy, click or log in |

## Cost and limits

**Free tier.** Input and output of `gemini-3.5-flash-lite` are free of charge. Google limits the requests per minute, the input tokens per minute and the requests per day. The limits count per Google project, not per key, and the daily one starts again at midnight Pacific time. Google does not publish the exact numbers for this model. [Google AI Studio](https://aistudio.google.com/rate-limit) shows yours.

**Paid tier.** The standard price is $0.30 for 1 million input tokens and $2.50 for 1 million output tokens, including the model's thinking. "Should I buy this?" used 32,000 to 53,000 input tokens and 1,100 to 2,600 output tokens in our [recorded runs](logs). That is 1.3 to 2.1 US cents. "Find me the best ..." compared three models and used 127,000 input tokens, or 4.6 US cents. Gemini had already cached between a third and two thirds of the input, which can lower the price further.

Sources, read on 23 December 2026: Google's [price list](https://ai.google.dev/gemini-api/docs/pricing) and [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits).

**How the number of tokens is kept low:**

- The whole conversation is sent on every query, because that is the agent's memory. So the results are kept short instead: the address of a page is given once, empty fields are left out, and the parts of the decision that only the card needs are not sent to the LLM.
- The instructions and the nine schemas are about 2,700 tokens per query.
- One call can search all stores, and several calls fit into one query.
- The panel and the logs show the tokens of each query, and how many of them Gemini had cached.

## Permissions and privacy

| Permission of the extension | Used for |
|---|---|
| `activeTab`, `scripting` | Read the tab where you clicked the icon, on any shop |
| Six store websites | Read their pages in background tabs while it answers a question, and tracked pages every 6 hours |
| Four picture servers of these stores | Load product photos to compare them |
| `storage` | Keep your settings and tracked prices in this browser |
| `alarms`, `notifications` | Check tracked prices, and tell you about a drop |
| `sidePanel` | Show the panel |

- **Your key** stays in the file `.env` on your computer. Git ignores this file, the browser never sees the key, and it is sent only to Google.
- **What goes to Gemini:** the text that the agent reads on product pages, your question and your settings. On the free tier, Google uses this to improve its products, so do not type anything private. Photos are compared on your computer.
- **What goes to rdap.org:** the name of the shop's website, to look up its age.
- **The server accepts only your computer and only browser extensions.** It listens on `127.0.0.1`, and refuses connections from websites.
- **The log of each chat** is saved in the folder `runs` on your computer. Git ignores this folder too.

## Troubleshooting

| You see | Do this |
|---|---|
| "The Python server is not running." | Start it with `start.bat` or `./start.sh`. The panel connects by itself |
| "Put your Gemini key in the .env file …" | Open `.env`, paste the key after `GEMINI_API_KEY=`, save, and restart the server |
| A message that the API key is not valid | Copy the whole key again from Google AI Studio |
| "The free limit for today is used up …" | Wait until the next day, or set another model as `GEMINI_MODEL` in `.env` |
| "PurchaseIQ needs Python 3.11 or newer" | Install it from [python.org](https://www.python.org/downloads/) and start again |
| The agent says that it cannot read this tab | Click the PurchaseIQ icon while the product page is open, and ask again |
| A store could not be checked | The store blocked the check. Open the product page there yourself and ask on it |
| No price alerts | Keep Chrome open, and allow Chrome notifications in your system settings |
| You changed the code | Python: restart the server. Extension: click the reload arrow on its card in `chrome://extensions` |

## Limits

- Stores change their pages, so reading can break. If a store blocks the check, the agent does not work around it. For any other store, open its product page and ask there.
- Many clothes cannot be proven to be the same, because stores leave out the style code or use their own photos. Then you get look-alikes instead of a comparison.
- A store can leave out a fee. In one of our runs, Flipkart did not show its ₹149 fee, so the price of that offer was too low by this amount.
- Two names of one product can be missed. "AirPods Pro 2" and "AirPods Pro (2nd Generation)" are not recognised as one, and neither are "OneBlade QP2724" and "QP 2724/10 OneBlade".
- On a shop outside the six stores, `test_deal` reloads the tab you have open.
- It sees only the reviews a page shows first. Unusual patterns are signals, not proof of fake reviews.
- The seller is checked, not verified: the agent sees only what the store shows and how old the website is. It also does not judge brands, because there is no free and reliable source for that.
- The check of the LLM's answer looks for typical mistakes. It cannot catch every wrong word. The card does not depend on it.

## Files and tests

| File | Role |
|---|---|
| [run.py](run.py), [start.bat](start.bat), [start.sh](start.sh) | Start the server. The start scripts also create the environment |
| **Python** | |
| [agent.py](purchaseiq/agent.py), [answer.py](purchaseiq/answer.py) | The loop and the instructions, and the check of the answer |
| [llm.py](purchaseiq/llm.py) | One Gemini call, with a time limit and retries |
| [tools.py](purchaseiq/tools.py) | The nine tools, argument checks and error messages |
| [listings.py](purchaseiq/listings.py), [stores.py](purchaseiq/stores.py) | What the agent has found so far, and the six stores |
| [match.py](purchaseiq/match.py), [photo.py](purchaseiq/photo.py) | Is it the same item? |
| [evidence.py](purchaseiq/evidence.py) | How good is the evidence, and are the store's claims true? |
| [calc.py](purchaseiq/calc.py), [prices.py](purchaseiq/prices.py), [money.py](purchaseiq/money.py) | Costs, offers, the deal test and the scores |
| [quality.py](purchaseiq/quality.py) | Key facts per category, and what buyers write |
| [decision.py](purchaseiq/decision.py) | The checks, the verdict and how firm it is |
| [server.py](purchaseiq/server.py), [browser.py](purchaseiq/browser.py), [log.py](purchaseiq/log.py) | The connection to the panel, requests to the extension, and the log |
| **Extension** | |
| [manifest.json](extension/manifest.json), [background.js](extension/background.js) | Permissions, the toolbar icon and the timer |
| [sidepanel.html](extension/sidepanel.html), [.css](extension/sidepanel.css), [.js](extension/sidepanel.js) | The panel: the decision card and each step |
| [browser.js](extension/browser.js), [page.js](extension/page.js), [track.js](extension/track.js) | Open and read pages, and track prices |
| **Other** | |
| [demo](demo), [tests](tests) | The dishonest demo shop, and the tests |

There are 101 tests, and none of them calls Gemini or a real store:

- **97 fast tests** cover the loop, the tools, the calculations, the evidence, the decision and the server. They use a scripted LLM, and a fake Gemini server for the real SDK. The matching benchmark is among them.
- **4 browser tests** start a real Chromium with the extension, the Python server and fake stores. They go from the question to the decision card, for headphones and for clothes. They also check that background tabs are closed, that your own tab is not reloaded, and that **Stop** works.
