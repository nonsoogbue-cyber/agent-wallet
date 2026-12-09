# Agent Wallet

A demo where you give an AI agent a budget and set spending rules: limits, budgets, allowed categories, blocked merchants, approval thresholds and a rate limit. The simulated agent then tries to buy things, and every purchase is **approved**, **held for your approval** or **blocked**, with the reason shown.

All funds are simulated. Nothing connects to real payments.

## Run it

```powershell
python -m http.server 5173
```

Then open http://localhost:5173. Opening `index.html` directly from disk also works.

## Try this
1. **Normal day**: small purchases go through.
2. **Big ticket**: the flight and hotel wait in "Needs your approval"; the $1,295 chair is blocked.
3. **Shady merchant**: gambling, gift cards and a blocked shop are all stopped.
4. **Runaway loop**: the hourly cap stops an agent that keeps repeating a purchase.
5. Change a rule, or pause the agent, and run again.

Click any activity row to see every rule that was checked.

## Files
- `PRD.md`: product requirements
- `js/policy.js`: the rules engine, as pure functions
- `js/agent.js`: the scripted agent and scenarios
- `js/app.js`: the user interface and saving to browser storage
- `tests/policy.test.html`: tests for the rules engine (open it in a browser)
