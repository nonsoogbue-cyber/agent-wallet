# Agent Wallet

A demo where you give an AI agent a budget and set spending rules: limits, budgets, allowed categories, blocked merchants, approval thresholds and a rate limit. The agent then tries to buy things, and every purchase is **approved**, **held for your approval** or **blocked**, with the reason shown.

There are two agents:
- **Scripted agent:** four preset scenarios. Needs no setup.
- **AI agent:** Claude (`claude-opus-5-5`). You give it a task, such as "book my travel to Austin", and it plans and shops on its own. Every purchase it makes goes through your rules.

All funds are simulated. Nothing connects to real payments.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The AI agent needs Anthropic API credentials, billed to your Claude Console account (separate from a claude.ai plan). Either:
- create a key at https://platform.claude.com/settings/keys and set it in the terminal you start the server from:
  ```powershell
  $env:ANTHROPIC_API_KEY = "<your key>"
  ```
- or sign in with the `ant` CLI (`ant auth login`). On Windows, get `ant` from https://github.com/anthropics/anthropic-cli/releases.

## Run

```powershell
.venv\Scripts\python.exe server.py
```

Then open http://localhost:5173. Without credentials the app still works; only the AI agent panel reports an error.

## Try this
The scripted scenarios are in the collapsed **Simulated agent** section at the bottom:

1. **Normal day**: small purchases go through.
2. **Big ticket**: the flight and hotel wait in "Needs your approval"; the $1,295 chair is blocked.
3. **Shady merchant**: gambling, gift cards and a blocked shop are all stopped.
4. **Runaway loop**: the hourly cap stops an agent that keeps repeating a purchase.
5. **AI agent** (top of the page): run one of the example tasks. Approve or deny held purchases right in the run, or in "Needs your approval", where they are grouped by task. Try "Gift card request" and "Credit top-ups" to watch Claude meet your rules.
6. Change a rule, or pause the agent, and run again.

Click any activity row to see every rule that was checked.

## How the AI agent works

`server.py` makes one Claude call per step and holds your credentials. The page runs the loop: when Claude calls `request_purchase`, the page checks it with the same rules engine (`js/policy.js`) and sends the result back to Claude. Claude never touches the wallet directly. The server fixes the model, prompt and tools, and listens only on your own computer.

Claude's tools:
- `get_wallet_status`: balance, budgets left, limits, allowed categories, and the last week's purchases with your decisions on them, so Claude won't rebuy what you denied or duplicate what's already bought or waiting. Not the blocked-merchant list.
- `request_purchase`: merchant, category, amount and purpose. Returns approved, pending or blocked.

A run stops after 16 steps, or when you press Stop.

## Files
- `PRD.md`: product requirements
- `server.py`: serves the app and makes the Claude calls
- `js/policy.js`: the rules engine, as pure functions
- `js/agent.js`: the scripted agent and scenarios
- `js/ai-agent.js`: the Claude agent loop and its panel
- `js/app.js`: the user interface and saving to browser storage
- `tests/policy.test.html`: tests for the rules engine (open http://localhost:5173/tests/policy.test.html)
