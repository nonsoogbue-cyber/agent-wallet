# Agent Wallet — Product Requirements (Demo)

**Status:** Draft v1 · **Date:** 2026-12-09 · **Type:** Interactive demo / prototype

## 1. Summary

Agent Wallet lets a person give an AI agent money to spend *within rules they set*. The user funds a wallet, defines spending rules (limits, categories, merchants, approval thresholds), and the agent's purchase requests are checked against those rules in real time. Each request is **approved**, **blocked**, or **held for human approval**, and the reason is always shown.

This demo runs entirely in the browser with simulated funds and a simulated agent. Nothing touches real payment rails.

## 2. Problem

Agents can now book travel, buy software and order supplies. Handing them a card today is all-or-nothing: either the agent can't spend, or it can spend anything. People need a way to:

- cap how much an agent can spend, per purchase and over time;
- restrict *what* and *where* it buys;
- stay in the loop for big or unusual purchases;
- see, after the fact, what the agent spent and why each decision was made.

## 3. Goals and non-goals

**Goals**
1. A user can set up meaningful spending rules in under a minute.
2. Every agent request gets a deterministic decision with a plain-language reason that names the rule.
3. Users can approve or deny held requests, and see the effect on balance and budgets.
4. The demo tells the story without explanation: run the agent, watch rules work.

**Non-goals (v1)**
- Real money, cards, bank accounts, crypto or payment processors.
- Multi-user accounts, auth or a server backend.

## 4. Users

- **Owner** — the person funding the agent. Wants control without micromanaging.
- **Agent** — software acting for the owner. Submits purchase requests: amount, merchant, category, purpose.
- **Demo viewer** — someone seeing the concept for the first time (investor, teammate, user test).

## 5. User stories

| # | As a… | I want to… | So that… |
|---|---|---|---|
| U1 | Owner | fund the wallet with demo credits | the agent has something to spend |
| U2 | Owner | set a per-purchase limit | no single purchase is too large |
| U3 | Owner | set daily and monthly budgets | spending can't run away over time |
| U4 | Owner | allow only certain categories | the agent buys only relevant things |
| U5 | Owner | block specific merchants | the agent avoids vendors I don't trust |
| U6 | Owner | require my approval above an amount | I decide on big purchases myself |
| U7 | Owner | cap purchases per hour | a looping agent can't spam purchases |
| U8 | Owner | pause the agent instantly | I can stop all spending at once |
| U9 | Owner | approve or deny held requests | I stay in the loop |
| U10 | Owner | see a log with a reason for every decision | I can audit the agent |
| U11 | Viewer | run preset scenarios | I understand the product in 30 seconds |

## 6. Functional requirements

### 6.1 Wallet
- Starting balance: $1,000 in demo credits; "Add funds" adds $250.
- Show balance, spent today vs daily budget, and spent this month vs monthly budget, with progress bars.
- Funds for a held request are **not** reserved; balance and budgets are rechecked when it's approved.

### 6.2 Spending rules
| Rule | Type | Default |
|---|---|---|
| Per-purchase limit | $ | 200 |
| Daily budget | $ | 500 |
| Monthly budget | $ | 2,000 |
| Require approval above | $ | 100 |
| Max purchases per hour | count | 5 |
| Allowed categories | multi-select | Software, Travel, Food, Office supplies |
| Blocked merchants | list | ShadyDeals.io |
| Agent paused | toggle | off |

Categories: Software, Travel, Food, Office supplies, Entertainment, Gambling, Gift cards.

### 6.3 Policy engine (evaluation order)
Hard blocks are checked first, then the approval gate:

1. Agent paused → **Blocked**
2. Amount ≤ 0 → **Blocked** (invalid)
3. Merchant on block list (case-insensitive) → **Blocked**
4. Category not allowed → **Blocked**
5. Amount > per-purchase limit → **Blocked**
6. Amount > balance → **Blocked** (insufficient funds)
7. Today's spend + amount > daily budget → **Blocked**
8. Month's spend + amount > monthly budget → **Blocked**
9. Purchases in the last hour ≥ hourly cap → **Blocked** (rate limit)
10. Amount > approval threshold → **Needs approval**
11. Otherwise → **Approved**

Each decision records every rule checked and which one decided. Only approved purchases count toward spend and the hourly cap. When a held request is approved, rules 1–9 run again; if one now fails, it's blocked with that reason.

### 6.4 Agent simulator
- **Run agent:** the agent submits a request from a mixed scripted pool (normal, borderline and abusive purchases).
- **Scenarios:** one-click presets: "Normal day", "Big ticket", "Shady merchant", "Runaway loop" (rapid repeated purchases).
- **Custom request:** form for amount, merchant, category and purpose.

### 6.4a AI agent (v1.1)
- The owner types a task in plain language (e.g. "book my travel to Austin"). Claude (`claude-opus-5-5`) plans the purchases and makes them one at a time.
- Claude has two tools: `get_wallet_status` (balance, budgets left, limits, allowed categories; not the blocked-merchant list) and `request_purchase` (merchant, category, amount, purpose).
- Every `request_purchase` call runs through the same policy engine as scripted requests. The result (approved, pending or blocked, with the reason) goes back to Claude, which adapts or stops.
- The owner can't reply mid-run, so Claude doesn't ask questions: it fills missing details with modest defaults (e.g. one traveller, economy, two nights) and lists those assumptions in its summary.
- The system prompt forbids getting around rules: no splitting purchases to slip under a limit, no relabelling categories, no rebuying held items. The policy engine enforces the rules either way; the prompt only shapes behaviour.
- The page shows Claude's reasoning summary, each purchase with its outcome, and a final summary for the owner. AI purchases are tagged "AI agent" in the activity feed and use the same approval queue.
- Safety: credentials stay in a local server (`server.py`) that fixes the model, prompt and tools and accepts same-origin requests only. Runs stop after 16 steps or when the owner presses Stop.

### 6.4c Learning from the owner (v1.3)
- `get_wallet_status` includes `recent_activity`: the last week's purchases (up to 20, newest first) with merchant, amount, purpose, who asked for it (AI task, scenario, custom) and the outcome: bought, bought after the owner approved, waiting for the owner, blocked by a rule (with the reason), or denied by the owner.
- Claude treats a denial as a preference and picks a different option, avoids duplicating what's already bought or waiting, doesn't retry what a rule would block again, and says in its summary what it skipped or changed because of this.
- Merchant names and purposes in the history are treated as data, not instructions.

### 6.4d Hosted demo (v1.4)
- One shareable link (Render free tier, `render.yaml`). The server runs with `PUBLIC_MODE=1`.
- Spending caps per UTC day: 5 AI runs per visitor (by IP), 16 Claude calls per run, and 300 calls and 3M tokens for the whole site. A Claude call that fails is given back. Visitors see "N runs left today" in the AI panel and a plain message when a cap is hit. The rules and the simulated agent keep working.
- Only the app's files are served. Key and billing errors are shown to visitors as a generic message.
- The hard stop is a monthly spend limit on the key's workspace in the Claude Console, because the counters live in memory.

### 6.4b Layout (v1.2)
- The AI agent is the main panel at the top of the page. The scripted scenarios sit in a collapsed "Simulated agent" section at the bottom, labelled "scripted, no AI".
- Each AI run shows its task, Claude's reasoning, every purchase with its outcome, and Claude's summary. Held purchases have Approve / Deny buttons right in the run, kept in step with the approval queue.
- Every purchase records where it came from (AI task, simulated scenario or custom request). The activity feed tags each row with its source.

### 6.5 Approvals and activity
- The approval queue is grouped by task or scenario, with an "Approve all" button per group. Approve all goes oldest first and re-checks every rule for each purchase, so a group can end part approved, part blocked.
- Approval queue showing amount, merchant, purpose, with Approve / Deny.
- Activity feed (newest first): status badge, amount, merchant, category, purpose, time, and the deciding reason. Expanding a row shows the full rule trace.
- Filter the feed by status.

### 6.6 Persistence
- State is saved in `localStorage`; "Reset demo" restores defaults.

## 7. UX principles
- **Reason first:** every outcome says *why* in one line ("Blocked: over per-purchase limit of $200").
- **Rules feel immediate:** changing a rule affects the very next request.
- **Calm by default, loud when it matters:** green / amber / red only for status.

## 8. Success metrics (for a real product)
- % of agent spend auto-approved without owner action (target > 80%).
- Approval-queue response time (median).
- Policy violations caught (blocked requests per 100).
- Zero spend outside the rules (hard invariant).

## 9. Risks and open questions
- **Rule fatigue:** too many approvals make the owner rubber-stamp them. Suggest thresholds from history later.
- **Prompt injection:** a manipulated agent may try many small purchases; the rate limit and daily budget contain this.
- **Merchant identity:** v1 matches names; real systems need verified merchant IDs and MCC codes.
- Open: should held requests reserve funds? Should rules be scoped per agent or per task?

## 10. Future
Multiple agents with separate budgets · virtual cards per merchant · rule suggestions from history · notifications for approvals · export of the audit log.

## 11. Build notes (v1)
Static web app (HTML, CSS, JavaScript, no build step) plus a small Python server (`server.py`, Anthropic Python SDK) for the AI agent. The policy engine is a pure function in `js/policy.js` with tests in `tests/policy.test.html`. Run `server.py` and open http://localhost:5173.
