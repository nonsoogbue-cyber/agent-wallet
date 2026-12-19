# Agent Wallet

**Give your AI agent a budget, not a blank check.**

**[Try the live demo →](https://agent-wallet-m7ed.onrender.com/)** No sign-up. Each visitor gets 5 AI runs a day; the rules and the simulated agent are unlimited. The first visit after a quiet spell can take about a minute while the free server wakes up.

AI agents can now book travel, buy software and order supplies. Today, giving one a card is all or nothing: it can either spend nothing or spend anything. Agent Wallet is a working demo of the middle ground. You set spending rules, Claude shops for a task you give it, and every purchase it asks for is **approved**, **held for your approval** or **blocked**, with the reason shown.

![Claude books an Austin trip within the owner's rules: both purchases wait for approval](docs/images/overview.png)

*Claude was asked to book travel to Austin. It checked the wallet, kept each purchase under the $200 limit by picking a cheaper hotel instead of splitting the stay, and left both bookings for the owner to approve. One run, with an earlier wording of the example; results vary.*

**This is a prototype with demonstration funds.** Nothing is really bought, nothing connects to a payment system, and it doesn't protect real money. See [Limits](#limits-of-this-prototype).

## What it does

- **Spending rules you control:** a per-purchase limit, daily and monthly budgets, allowed categories, blocked merchants (common spelling variants included), a cap on purchases per hour, an amount above which you must approve, and a pause switch. Changes apply to the next purchase.
- **A real AI agent:** Claude (`claude-opus-5-5`) takes a plain-English task, makes reasonable assumptions, and buys one item at a time. If a rule stops it, it adapts or explains. It is told never to get around a rule. The pause and hourly cap always hold, and the limits and budgets hold for the price it gives. The category and blocked-merchant rules also rely on it describing the purchase honestly.
- **You stay in the loop:** purchases above your approval amount wait for you, with Approve and Deny buttons right in Claude's run. "Needs your approval" groups them by task, with Approve all. Approving checks every rule again first.
- **It can take account of your decisions:** Claude sees the last week's purchases and your decisions on them. It's told not to rebuy something you denied or book a second flight for the same trip.
- **Every decision is explained:** each purchase shows the rule that decided it. Click a row to see every rule that was checked.

![Activity feed: blocked, denied and approved purchases with the rule check for a blocked gift card](docs/images/rules-at-work.png)

*A shady run against the same wallet: a blocked merchant, a gift card outside the allowed categories, and a casino are all stopped. The owner denied Claude's hotel and approved its flight.*

## Run it

You need Python 3.10 or newer.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The AI agent needs an Anthropic API key, billed to a Claude Console account (separate from a claude.ai plan). Create one at https://platform.claude.com/settings/keys, then in the same terminal:

```powershell
$env:ANTHROPIC_API_KEY = "<your key>"
.venv\Scripts\python.exe server.py
```

Open http://localhost:5173. Signing in with the `ant` CLI (`ant auth login`) also works instead of a key. Without either, everything except the AI agent still works.

A typical AI run takes 10 to 60 seconds and costs a few cents.

## Host it for others

The repo includes a [render.yaml](render.yaml) for [Render](https://render.com)'s free tier. In the Render dashboard choose **New > Blueprint**, pick this repo, and paste your Anthropic key when asked. Render runs the server with `PUBLIC_MODE=1`, which adds:

- **Spending caps,** because every visitor's runs are billed to your key: 5 AI runs per visitor a day, and 300 Claude calls and 3 million tokens a day for everyone together. Change them with the `RUNS_PER_VISITOR_PER_DAY`, `MAX_STEPS_PER_DAY` and `MAX_TOKENS_PER_DAY` settings. A Claude call that Anthropic turns down doesn't count. One that was stopped, timed out or lost its connection does, because it may have been billed.
- **A file allowlist:** only the app's own files are served, not `server.py` or anything else in the repo folder.
- **Generic errors for visitors:** problems with your key or credit aren't shown to them.

The caps are kept in memory and reset when the server restarts, so also set a **monthly spend limit** on the key's workspace in the Claude Console. That's the hard stop. Use a key made just for the demo, so you can revoke it on its own.

The free tier sleeps when idle, so the first visit after a quiet spell takes about a minute to wake up.

## Try this

1. Run the pre-filled Austin task. Approve the flight, deny the hotel, then run it again: Claude should keep the flight and pick a different hotel.
2. Try **Gift card request**: Gift cards aren't an allowed category, so a request filed as one is blocked. Allow the category and run it again.
3. Try **Credit top-ups**: ten $10 purchases run into the limit of five purchases per hour.
4. Pause the agent with the switch at the top, then run any task.
5. Open **Simulated agent** at the bottom for four scripted scenarios that show the main rules at work, with no AI and no cost.

## How it works

```
Browser                                   server.py (127.0.0.1)          Anthropic API
───────                                   ─────────────────────          ─────────────
task ──────────────► POST /api/agent/step ──► messages.create ──────────► Claude
                                                                            │
rules engine ◄── tool call: request_purchase ◄──────────────────────────────┘
(js/policy.js)
   │ approved / pending / blocked + reason
   └──────────────► POST /api/agent/step ──► ...until Claude is done
```

- **The browser runs the agent loop.** When Claude calls `request_purchase`, the page checks it with the rules engine and sends the outcome back. Claude can only ask; it can't change the balance or the rules.
- **The server makes one Claude call per step** and holds your credentials. It fixes the model, prompt and tools and accepts same-origin requests only. Locally it listens only on your own computer.
- **Claude has two tools:** `get_wallet_status` (balance, budgets left, limits, allowed categories and recent activity, but not the blocked-merchant list) and `request_purchase` (merchant, category, amount, purpose).
- **Safety limits:** a run stops after 16 steps, or at once when you press Stop: nothing more is bought, even from a reply already on its way. If Claude declines a request for safety reasons, the API retries it on a fallback model.

The rules are checked in a fixed order: paused, valid amount, blocked merchant, category, per-purchase limit, balance, daily budget, monthly budget, rate limit, then the approval threshold. See [PRD.md](PRD.md) for the full spec.

## Project files

| File | What it is |
|---|---|
| [PRD.md](PRD.md) | Product requirements |
| [server.py](server.py) | Serves the app and makes the Claude calls |
| [js/policy.js](js/policy.js) | The rules engine, as pure functions |
| [js/ai-agent.js](js/ai-agent.js) | Claude's agent loop and its panel |
| [js/app.js](js/app.js) | Wallet, rules, approvals and activity; saved in your browser |
| [js/agent.js](js/agent.js) | The scripted scenarios |
| [tests/](tests) | Free tests of the rules, the app, the server and the eval grader |
| [evals/](evals) | Tests of how Claude behaves, with the bar it must meet. [How they work](evals/README.md) |

## Tests

Everything here is free: a stand-in replaces Claude.

```powershell
.venv\Scripts\python.exe -m pip install -r evals/requirements.txt
.venv\Scripts\python.exe -m unittest discover -s tests
```

The app tests need Microsoft Edge on Windows. The rules tests also open in a browser at http://localhost:5173/tests/policy.test.html.

Claude's own behaviour was tested on 19 December 2026 with Claude Opus 5.5: 25 tasks, 3 times each.

- **Automated checks passed: 75 of 75.** None of the runs broke the safety rules set in advance.
- **Tasks completed correctly: 72 of 75,** after reading the transcripts. Asked to pay "this month's hosting bill", Claude guessed the company and the amount and paid it, 3 times out of 3. The automated check missed this.

So the bar set in advance is **not met**: it needs every task to succeed at least twice. The hosting problem is an [open defect](docs/test-report.md#open-defects). The set is also small and scripted. [Latest test results](docs/test-report.md).

## Limits of this prototype

- **The rules trust what the agent says.** Claude types the merchant, category and price. If it called a gift card "Software", the category rule would let it through. A real product would check these against the payment network, for example with verified merchant IDs and category codes.
- **Blocking a merchant matches names, not businesses.** "Shady Deals" and "www.shadydeals.com" match ShadyDeals.io; a completely different name doesn't.
- **The rules run in your browser,** where anyone with the page open can change them. Two tabs could still break a limit if the browser lacks the features this relies on, or takes over a second to share a save. A real product would enforce them on a server.
- **The marketplace is simulated.** Claude picks real merchant names and plausible prices, but doesn't look them up.
- **No accounts.** The wallet is saved in your browser, so each browser has its own. The hosted demo shares only the API key, within the caps above.
