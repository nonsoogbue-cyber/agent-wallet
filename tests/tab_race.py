"""How often can two tabs buying at the same instant break a limit? A measurement, not a pass/fail test.

    python tests/tab_race.py [tries]

Each try: two tabs of one browser each ask for four $99 purchases at the same instant.
The hourly cap is 5, so 5 of the 8 should be approved and all 8 recorded.
"""
import sys
import time

import test_app as T

BUY = ("(async () => { while (Date.now() < %d); const r = []; for (let i = 0; i < 4; i++) "
       "r.push(window.WalletApp.submit({ merchant: 'AWS', category: 'Software', amount: 99, purpose: '' }, 'you'));"
       "window.__done = (await Promise.all(r)).map(t => t.status); })()")


def main(tries: int) -> None:
    T.setUpModule()
    over = lost = 0
    try:
        a = T.Page(T.browser)
        b = T.Page(T.browser, a.ctx)
        for _ in range(tries):
            a.open(T.url)
            a.js(T.CLEAR)
            for tab in (a, b):
                tab.open(T.url)
            at = a.js("Date.now()") + 150
            for tab in (a, b):
                tab.js(f"window.__done = null; setTimeout(() => {BUY % at}, {at} - Date.now() - 20); 0")
            seen = []
            for tab in (a, b):
                end = time.time() + 10
                while not tab.js("!!window.__done") and time.time() < end:
                    time.sleep(0.02)
                seen += tab.js("window.__done") or []
            time.sleep(0.2)
            saved = a.js("JSON.parse(localStorage.getItem('agent-wallet-v1')).transactions.length")
            over += seen.count("approved") > 5
            lost += saved < 8
    finally:
        T.tearDownModule()
    print(f"{tries} tries: limit broken in {over}, a record lost in {lost}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
