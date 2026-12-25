# PurchaseIQ

**Don't just shop. Investigate.** PurchaseIQ is an AI agent for Indian online stores. Open a product page and press "Should I buy this?". It finds the same item in other stores, tests whether the deal is real, checks the seller and the reviews, and gives one clear decision with the evidence behind it.

**▶ [Watch the demo on YouTube](https://youtu.be/XD2v8fPRAsE)** (8 minutes, with subtitles and no sound)

<img src="docs/card.png" width="390" alt="The decision card: BUY ELSEWHERE. Amazon is 2,639 rupees cheaper than this page. 23,499 rupees at Amazon. Evidence: 7 of 7 checks, medium confidence.">

*The result of a real run with Gemini on live store pages, on 25 December 2026: [log 8](logs/8-headphones-again.md).*

- **Python thinks.** The agent loop, the nine tools, all calculations and the decision are Python.
- **A small Chrome extension is its eyes and hands.** It shows the side panel and reads store pages in your own browser.
- **The verdict comes from code, not from the LLM.** It is always BUY, BUY ELSEWHERE, WAIT, AVOID or INSUFFICIENT EVIDENCE. The LLM collects the evidence and explains the result.

How it works inside, with diagrams: **[ARCHITECTURE.md](ARCHITECTURE.md)**

## Which tools the agent used

Each example is a real run with Gemini (`gemini-3.5-flash-lite`): logs 1 to 7 on 23 December 2026, and log 8 on 25 December. The logs are what **Copy log** gives you, without changes.

| Example | LLM queries | Tool calls | Tools used | Result |
|---|---|---|---|---|
| **[1. A dishonest shop](logs/1-demo-shop.md)**<br/>"Should I buy this?", then "What would the EMI on this page really cost me?" in our [demo shop](demo) | 7 + 2 | 12 + 1 | `read_product`, `search_store`, `check_retailer`, `test_deal`, `read_reviews`, `rank_options`, `calculate_cost` | **Buy elsewhere:** Amazon is ₹1,699 cheaper. The countdown restarts and the MRP is inflated. The EMI costs ₹3,789 extra, 26.9% a year |
| **[2. Headphones on Flipkart](logs/2-flipkart-page.md)**<br/>"Should I buy this?" | 8 | 13 | `read_product`, `search_store`, `read_reviews`, `check_retailer`, `test_deal`, `calculate_cost`, `rank_options` | **Buy elsewhere:** Amazon is ₹2,639 cheaper. The "26% off" is 10% more than other listings cost |
| **[3. Find the best](logs/3-find-the-best.md)**<br/>"Find me the best noise cancelling headphones under ₹20,000, and tell me where to buy them." | 11 | 16 | `search_store`, `read_reviews`, `check_retailer`, `rank_options` | **Buy:** of three models in four stores, the JBL Tune 770NC, ₹5,499 at Amazon. See the note below |
| **[4. Without tools](logs/4-no-tools.md)**<br/>"Should I buy this? Compare other stores and tell me if the deal is real." | 1 | 0 | none | The LLM cannot see the page. It asks for the name or a link |
| **[5. Watch a price](logs/5-track-the-price.md)**<br/>"Tell me when this drops to ₹24,000." | 3 | 2 | `read_product`, `track_price` | The price is checked every 6 hours, from ₹25,989 |
| **[6. The same trousers](logs/6-same-trousers.md)**<br/>"Should I buy this?" for a size 32 on Nykaa Fashion | 6 | 11 | `read_product`, `find_same_item`, `read_reviews`, `check_retailer`, `test_deal`, `rank_options` | **Buy elsewhere:** the same article is ₹185 cheaper on Flipkart, and in stock in size 32 |
| **[7. The run in the video](logs/7-headphones-with-follow-ups.md)** ([watch it](https://youtu.be/XD2v8fPRAsE))<br/>"Should I buy this?", then "What would the EMI of ₹1,013 for 24 months at Vijay Sales really cost?" and "Tell me when it drops to ₹22,000 at Amazon." | 6 + 2 + 2 | 11 + 1 + 1 | `read_product`, `search_store`, `read_reviews`, `test_deal`, `check_retailer`, `rank_options`, `calculate_cost`, `track_price` | **Buy elsewhere:** Amazon is ₹2,639 cheaper. The EMI costs ₹1,322 extra, 5.4% a year. The price is watched |
| **[8. The same headphones, two days later](logs/8-headphones-again.md)**<br/>"Should I buy this?" | 6 | 11 | `read_product`, `search_store`, `read_reviews`, `check_retailer`, `test_deal`, `rank_options` | **Buy elsewhere:** the same decision as in logs 2 and 7. Amazon is ₹2,639 cheaper |

**About log 3:** Gemini ranked these models with the priority "balanced", although the user asked for the best. So the price counted a lot, and the cheapest model won. We changed the code after this run: the word "best" now always sets the priority "quality". With the same data, the Sony WH-CH720N would now rank first. The other logs are not affected.

**Changes since the logs:** A few small code changes came after the first runs, for example a higher limit of queries. These came after logs 1 to 7:

- The matcher knows more look-alikes, and `search_store` tells the LLM when it shortened a model name.
- The card says "stores agree" instead of "confirmed" for the MRP and the warranty.
- A seller without a name loses points.

We decided these seven runs again with the new rules. The verdicts, the recommended stores and the close calls are the same, and only the scores of sellers without a name are 5 points lower. Log 8 was recorded with the new rules.

One fix came after log 8. Under "Not counted", the card listed a coupon price that was higher than the price of the headphones, so it belonged to another product on the page. Such lines are now left out. This did not affect the price or the decision.

### The reasoning chain

The panel shows every step while the agent works: what it wants to find out, each tool call, and each result. Here `rank_options` answers "Not final yet", because four sellers were not checked. In the next query, the agent corrects its plan and checks them:

<img src="docs/reasoning.png" width="526" alt="The side panel. The result of rank_options says: Not final yet, four sellers could rank first, but the seller was not checked. Below it: query 4 sends 7 messages to the LLM. The agent says that it is checking the retailers, and calls check_retailer for the listing vijaysales-1.">

*From the [video](https://youtu.be/XD2v8fPRAsE) and [log 7](logs/7-headphones-with-follow-ups.md#llm-response-3).*

If a tool cannot do its job, its error tells the LLM what to try next. In [log 3](logs/3-find-the-best.md#llm-response-2), one search found nothing: "Tata CLiQ showed no results for "Sony ULT Wear WH-ULT900N". Try a shorter query, or go on with the other stores."

## How the agent works

An LLM alone cannot see your page, does not know today's prices, and cannot find out if a countdown is fake. Here it works in a loop with nine tools, until there is enough evidence for a decision. The picture follows one question from start to end. It says what happens at each step, which file does it, and what happened in a real run:

<a href="docs/architecture.png"><img src="docs/architecture.png" width="1000" alt="The picture has three parts. The parts: you, the Chrome extension and the Python server on your computer, and the Gemini LLM at Google. The extension reads six online stores. The flow in ten steps: 1 Ask, 2 Remember, 3 Reason, 4 Act with nine tools, 5 Read store pages, 6 Judge with rules in code, 7 Observe. Steps 2 to 7 repeat until there is enough evidence. Then 8 Check the answer, 9 Show the decision, 10 Keep watching the price. Each step names its files and gives an example from a real run. Last, the rest of the project."></a>

Click the picture to enlarge it. More about each step: [ARCHITECTURE.md](ARCHITECTURE.md)

What makes it an agent, and where you can see it in the recorded runs:

| | Agentic feature | What happens | See it |
|---|---|---|---|
| **1** | Memory | Every query carries the question, all earlier tool calls and all results. Follow-up questions build on them | [Log 1](logs/1-demo-shop.md#user-what-would-the-emi-on-this-page-really-cost-me): the second question uses the page that was read for the first |
| **2** | Its own plan | No order of steps is fixed in the code. Gemini decides what to find out next, and says why | [Log 5](logs/5-track-the-price.md) needs 2 tool calls, [log 2](logs/2-flipkart-page.md) needs 13 |
| **3** | Tools and parallel work | It calls several tools in one turn, and one call can search four stores at the same time | [Log 2, response 2](logs/2-flipkart-page.md#llm-response-2): five tools in one turn |
| **4** | It corrects its plan | A ranking can answer "Not final yet" and name the missing check. The agent does it and ranks again | [Log 1, response 3](logs/1-demo-shop.md#llm-response-3), then five more checks in [response 4](logs/1-demo-shop.md#llm-response-4) |
| **5** | It checks itself | An answer with an unknown amount, another verdict or praise without a source goes back to the LLM | [Log 1, response 6](logs/1-demo-shop.md#llm-response-6): "established seller" is refused |
| **6** | It knows its limits | The verdict comes from code. If the evidence is too thin, it says INSUFFICIENT EVIDENCE. You decide, and it can never buy | [Log 2, response 3](logs/2-flipkart-page.md#llm-response-3): the sellers were not checked yet, so there is no verdict |
| **7** | It works on after the chat | It watches a price in the background and alerts you | [Log 7, last question](logs/7-headphones-with-follow-ups.md#user-tell-me-when-it-drops-to-22000-at-amazon) |

Where to look next:

| If you want to see | Look at |
|---|---|
| What the tools add to a plain LLM | [Log 4](logs/4-no-tools.md) has no tools. Compare it with [log 2](logs/2-flipkart-page.md): live prices, a tested deal, checked sellers and exact costs |
| The loop, where every query carries the whole conversation | [The agent loop](ARCHITECTURE.md#the-agent-loop), [agent.py](purchaseiq/agent.py) |
| The full reasoning, with every tool call and result | The side panel while it runs, and the [logs](logs) |
| How a tool is made, with its schema and its helpful errors | [Nine tools](ARCHITECTURE.md#the-nine-tools), [tools.py](purchaseiq/tools.py) |

## Set it up

It takes about five minutes and costs nothing. You need:

- **Python 3.11 or later** ([download](https://www.python.org/downloads/))
- **Google Chrome 123 or later**, on a computer. Everything was tested on Windows 11. The start script for macOS and Linux has not been tested yet
- **A Google account**, for a free Gemini API key

**1. Get the files.** On the GitHub page of this repository, click **Code**, then **Download ZIP**, and unzip it. Or run `git clone https://github.com/yasirreshi/purchaseiq.git`.

**2. Get a Gemini key.** Open [Google AI Studio](https://aistudio.google.com/apikey), sign in, create an API key and copy it.

**3. Start the Python server.**

| Windows | macOS and Linux |
|---|---|
| Double-click `start.bat` | Run `./start.sh` in a terminal |

The first start creates a Python environment in the folder `.venv` and installs the packages, which takes about a minute. Then it asks for your key: paste it into the file `.env` after `GEMINI_API_KEY=`, and save. On macOS and Linux, run `./start.sh` again after that. When you see "PurchaseIQ is running", leave the window open.

**4. Load the extension in Chrome.**
   1. Open `chrome://extensions`.
   2. Switch on **Developer mode**, at the top right.
   3. Click **Load unpacked** and choose the folder `extension`.
   4. Click the puzzle icon in the toolbar, and pin **PurchaseIQ**.

**5. Ask.** Open a product page, for example on Flipkart or Myntra, and click the PurchaseIQ icon. Press **Should I buy this?**, or type your own question. Store tabs open and close by themselves while the agent works.

Under **Settings** you can save a budget, preferred brands, the banks of your cards, and your sizes for clothes and shoes. Next time, only step 3 is needed: start the server.

Something does not work? See [Troubleshooting](ARCHITECTURE.md#troubleshooting). What the agent cannot do is listed under [Limits](ARCHITECTURE.md#limits).

### Try it on a dishonest shop

While the server runs, open <http://127.0.0.1:8765/demo/>. The countdown and the stock message of this shop are fake on purpose, so you can see the agent catch them. To compare with a plain LLM, tick **No tools** in the panel.

### Run the tests

The tests use a fake Gemini and fake stores, so they need no key and make no Gemini calls. In the folder of the repository, on Windows:

```bat
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python -m pytest
```

On macOS and Linux, write `.venv/bin/python` instead. The second line downloads a browser for the four tests that use the real extension. Without it, run `pytest -m "not browser"`.

## What it costs

**Nothing on the free tier.** `gemini-3.5-flash-lite` has no charge there, but Google limits the calls per minute and per day. A question about a product takes 6 to 11 calls, and a follow-up takes 2. Google also uses what is sent on the free tier to improve its products.

On the paid tier, "Should I buy this?" costs 1 to 2 US cents, and a search for the best product about 5. Details: [Cost and limits](ARCHITECTURE.md#cost-and-limits).
