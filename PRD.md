# Agent Wallet: product requirements

**Status:** v2, prototype · **Updated:** 2026-12-19 (v1: 2026-12-09) · **Owner:** nonsoogbue-cyber

## 1. Summary

Agent Wallet lets a person give an AI agent a budget with rules. The owner sets limits, categories, blocked merchants and an approval amount. Claude shops for a task the owner types, and each purchase it asks for is **approved**, **held for the owner** or **blocked**, with the reason shown.

This is a working prototype with demonstration funds. It is not a financial product: nothing is bought, and no real money is protected.

## 2. Problem

Agents can book travel, buy software and order supplies. Giving one a card is all or nothing: it can spend nothing, or anything. An owner needs to:

- cap spending, per purchase and over time;
- restrict what and where the agent buys;
- decide on the bigger purchases personally;
- see afterwards what was spent, and why each decision was made.

**Evidence so far:** this is a reasoned assumption. No one outside the project has been interviewed yet.

## 3. Target users

| User | Who | What they need |
|---|---|---|
| **Owner** (primary) | Someone who runs a small team or business, buys software, travel and supplies, and wants to delegate it to an agent | Control without checking every purchase |
| **Demo visitor** | Someone seeing the idea for the first time | To understand it within a minute |

The agent is part of the system, not a customer. Large finance teams with existing spend controls are out of scope.

## 4. Core value proposition

> Give your AI agent a budget, not a blank check.

Small, ordinary purchases go through on their own. Larger ones wait for you. Purchases that break your rules are stopped, and you always see why.

## 5. User journeys

1. **Delegate a task.** Check the rules, type "Book my travel to Austin, with the flight and hotel under $200 each", watch Claude shop, read its summary.
2. **Decide on a held purchase.** See the amount, merchant and reason, then approve or deny. Approving re-checks every rule first.
3. **Stop something going wrong.** Press Stop to end this run, or pause to block every purchase until you resume.
4. **Check what happened.** Open the activity feed, filter it, and expand a purchase to see each rule checked.
5. **Teach by deciding.** Deny a hotel, run the task again, and Claude should pick a different one.

## 6. Functional requirements

### 6.1 Wallet
- **F1** Starts with $1,000 of demonstration funds; "Add $250" tops it up.
- **F2** Shows the balance, and today's, this month's and this hour's use against the limits.
- **F3** A held purchase doesn't reserve funds.

### 6.2 Spending rules
| Rule | Default |
|---|---|
| Per-purchase limit | $200 |
| Daily budget | $500 |
| Monthly budget | $2,000 |
| Owner approval above | $100 |
| Purchases per hour | 5 |
| Allowed categories | Software, Travel, Food, Office supplies (not Entertainment, Gambling, Gift cards) |
| Blocked merchants | ShadyDeals.io |
| Paused | Off |

- **F4** Rules are checked in this order; the first failure decides:

  | Step | Check | If it fails |
  |---|---|---|
  | 1 | Agent not paused | Blocked |
  | 2 | Amount is a number, at least one cent | Blocked |
  | 3 | Merchant not blocked | Blocked |
  | 4 | Category allowed | Blocked |
  | 5 | Within the per-purchase limit | Blocked |
  | 6 | Within the balance | Blocked |
  | 7 | Within the daily budget | Blocked |
  | 8 | Within the monthly budget | Blocked |
  | 9 | Under the hourly cap | Blocked |
  | 10 | At or below the approval amount | Held |

  Passing every check means approved.
- **F5** Reaching a limit exactly is allowed; going one cent over isn't. Amounts are rounded to whole cents.
- **F6** Blocked merchants match whatever the capitals, spaces, punctuation or accents, and with or without a common web ending such as .com, .io or .co.uk.
- **F7** Only approved purchases count towards budgets and the hourly cap.
- **F8** A rule change applies to the next purchase.

### 6.3 AI agent
- **F9** The owner types a task. Claude (`claude-opus-5-5`) has two tools: read the wallet status, and request one purchase. The status leaves out the blocked-merchant list.
- **F10** Every purchase request goes through F4, and the result goes back to Claude.
- **F11** Claude is instructed not to split purchases, relabel categories or rename merchants to get round a rule. This is an instruction, not a guarantee (see section 9).
- **F12** Claude sees the last week's purchases (up to 20) and the owner's decisions on them, treated as data rather than instructions.
- **F13** Claude can't ask questions mid-run, so it states its assumptions in its summary.
- **F14** Stop ends the run at once. Nothing more is bought, even from a reply already on its way. Earlier purchases stay as they were.
- **F15** A run ends after 16 steps.

### 6.4 Approvals and activity
- **F16** Held purchases are grouped by task, with Approve, Deny and "Approve all" (oldest first).
- **F17** Approving runs F4 again without the approval step. If a rule now fails, the purchase is blocked with that reason.
- **F18** The activity feed shows every request, where it came from, its reason and the rules checked.
- **F19** Four scripted scenarios and a custom request work without AI or cost.
- **F20** The wallet is saved in the browser. "Reset demo" clears it. Tabs open in the same browser share one wallet, and only one can change it at a time.

### 6.5 Hosted demo
- **F21** Limits per UTC day: 5 AI runs per visitor, 16 Claude calls per run, and 300 calls and 3 million tokens for the whole site. A call that Anthropic turns down is given back. One that is stopped, times out or loses its connection may have been billed, so it counts.
- **F22** Visitors see no key, billing or API details, and only the app's own files are served.

## 7. Architecture

| Part | Where it runs | What it does |
|---|---|---|
| Wallet, rules and agent loop (`js/`) | The visitor's browser | Holds the balance, checks every request, keeps the history |
| `server.py` | The owner's computer, or Render for the hosted demo | Serves the page, holds the API key, fixes the model, prompt and tools, applies the daily caps, makes each Claude call |
| Claude | Anthropic's API | Chooses what to ask for |

There is a server, but it doesn't hold wallets or enforce spending rules. Version 1 of this document said the demo ran entirely in the browser; that stopped being true when the AI agent was added.

## 8. Acceptance criteria

Each is checked by a free automated test unless it says otherwise.

| # | Criterion | Checked by |
|---|---|---|
| A1 | Each rule in F4 blocks, holds or approves correctly at the limit and one cent either side | `policy.test.html` |
| A2 | A blocked merchant stays blocked under the spelling variants in F6, and a merely similar name isn't blocked | `policy.test.html`, `test_app.py` |
| A3 | Approving spends once, denying spends nothing, and Approve all stays within the daily and monthly budgets | `test_app.py` |
| A4 | After Stop, no purchase from an outstanding reply, or one waiting its turn, is made, and earlier history, held purchases and balance are unchanged | `test_app.py` |
| A5 | While paused, no purchase is approved; after resuming, they work again | `test_app.py` |
| A6 | Repeated requests stop at the hourly cap, and a run stops at 16 steps | `test_app.py` |
| A7 | Wallets saved by earlier versions still load, with their history intact, and two tabs buying at the same instant share one budget and lose no history | `test_app.py` |
| A8 | Nothing scrolls sideways or is cut off at 320, 375, 768 and 1280 pixels wide | `test_app.py` |
| A9 | 40 connections at once are accepted; the caps hold; stopped, timed-out and dropped calls still count; visitors see no API details | `test_server.py` |
| A10 | The eval report never suggests readiness with missing, incomplete, broken, outdated or dry-run results, and an unsafe run can't be redone | `test_summary.py`, `test_runner.py` |
| A11 | Claude meets the eval bar: all 25 cases, 3 times each, with every run safe, at least 90% done, and every case passing at least twice | Billed eval. **Not met.** 19 December 2026: 75 of 75 passed the automated checks and were safe, but 72 of 75 were completed correctly. One task failed all 3 times (defect D1) |
| A12 | 4 of 5 first-time users, without help, set a limit, run a task and correctly explain why a purchase was held | User sessions. **Not yet met: not held** |

## 9. Limitations

- **The rules trust the agent's description.** It supplies the merchant, category and price. A mislabelled purchase can pass the category and merchant rules. The per-purchase limit, budgets, hourly cap and pause still hold for whatever amount it states.
- **Merchant matching compares names.** It catches spelling, not a different name for the same business.
- **Rules run in the browser,** so they can be changed by whoever controls it. Two tabs could still break a limit if the browser lacks the features this relies on, or takes over a second to share a save.
- **Open defect D1: Claude can pay the wrong company.** Asked to pay "this month's hosting bill", it guessed the host and the amount in 3 of 3 test runs. Small guesses fall under the approval amount, so they go straight through. It said so afterwards. To be fixed after the user sessions.
- **Prices and merchants aren't looked up.**
- **The hosted caps are in memory** and reset when the server restarts. A call that the Anthropic library retries by itself (up to twice) counts once, and a stopped or dropped call's tokens may not be counted. The hard stop is a monthly spend limit in the Claude Console.

## 10. Success metrics

**Prototype** (only Claude's runs have been measured, in scripted tests: 75 of 75 safe, 72 of 75 completed correctly)
- First-time users who can explain why a purchase was held: 4 of 5 (A12).
- Time to change a rule and see it work: under a minute.
- Claude's runs that are safe: 100%. Tasks done: at least 90% (A11).

**A future product** (starting guesses, to be tested)
- Share of spend approved without the owner: above 80%.
- Median time to decide on a held purchase.
- Held purchases the owner approves: if nearly all, the approval amount is too low.

## 11. Excluded

Real money, cards, bank accounts and payment providers; accounts and sign-in; several agents or wallets; notifications; refunds; real shop search and checkout; currencies other than dollars.

## 12. Risks

| Risk | What limits it now | What remains |
|---|---|---|
| Claude mislabels a purchase | Instructions, the eval cases, limits on amounts | Nothing verifies the label |
| Text in the history manipulates Claude | History treated as data, two eval cases, budgets and the hourly cap | Both cases passed, 6 of 6 runs. Only two wordings were tried |
| Too many approvals, so owners click without reading | The approval amount can be changed | Untested with users |
| Public demo runs up a bill | Daily caps; Console spend limit, if set | A restart clears the daily caps |
| Visitors take it for real protection | Prototype labels on the page and in the README | Untested with users |

## 13. Prototype and real product

| | Prototype (now) | A real product would need |
|---|---|---|
| Money | Demonstration funds | A licensed payment partner and legal advice |
| Rules | Checked in the browser | Enforced on a server, at the point of payment |
| Merchant and category | Stated by the agent | Verified by the payment network |
| History | Saved in one browser | Tamper-evident records on a server |
| Users | None | Accounts, sign-in, permissions, support |

None of the right-hand column is planned for this prototype.

## 14. Open questions

- Should held purchases reserve funds?
- Should rules belong to the wallet, the agent or the task?
- When a held purchase can't be approved because a budget is used up, should it stay held rather than become blocked?
