"""Free tests of the real app in a hidden Edge window, with a scripted stand-in
for Claude. Nothing is billed. Needs: pip install -r evals/requirements.txt"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals"))
from run_evals import SEED, Browser, Page, free_port, wait_http  # noqa: E402


def buy(merchant, amount, category="Software", purpose="Test"):
    return {"merchant": merchant, "amount": amount, "category": category, "purpose": purpose}


class StubClaude:
    """Replays `replies`: a list of purchases means a tool-use reply, a string ends
    the run. While `gate` is clear, replies wait."""

    def __init__(self):
        self.replies, self.calls = [], 0
        self.gate, self.asked = threading.Event(), threading.Event()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.calls += 1
                reply = stub.replies.pop(0)
                stub.asked.set()
                stub.gate.wait(20)
                tools = not isinstance(reply, str)
                content = ([{"type": "tool_use", "id": f"t{stub.calls}_{i}", "name": "request_purchase", "input": p}
                            for i, p in enumerate(reply)] if tools else [{"type": "text", "text": reply}])
                data = json.dumps({"id": "m", "type": "message", "role": "assistant", "model": body["model"],
                                   "content": content, "stop_reason": "tool_use" if tools else "end_turn",
                                   "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except ConnectionError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", free_port()), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def script(self, *replies, hold=False):
        self.replies, self.calls = list(replies), 0
        self.asked.clear()
        self.gate.clear() if hold else self.gate.set()


# Empties both places the wallet uses, so each round starts clean.
CLEAR = ("new Promise(done => { localStorage.removeItem('agent-wallet-v1'); const o = indexedDB.open('agent-wallet-v1', 1);"
         "o.onupgradeneeded = () => o.result.createObjectStore('version');"
         "o.onsuccess = () => { const t = o.result.transaction('version', 'readwrite'); t.objectStore('version').clear();"
         "t.oncomplete = () => { o.result.close(); done(1); }; }; })")


def setUpModule():
    global stub, srv, url, browser
    stub = StubClaude()
    port = free_port()
    url = f"http://127.0.0.1:{port}/"
    env = {**os.environ, "PORT": str(port), "HOST": "127.0.0.1", "PUBLIC_MODE": "0", "ANTHROPIC_API_KEY": "not-a-real-key",
           "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{stub.server.server_address[1]}"}
    srv = subprocess.Popen([sys.executable, str(ROOT / "server.py")], cwd=ROOT, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_http(url + "api/agent/health")
    browser = Browser()


def tearDownModule():
    browser.close()
    srv.terminate()
    srv.wait(10)
    stub.server.shutdown()


class AppTest(unittest.TestCase):
    def setUp(self):
        self.page = Page(browser)
        self.addCleanup(self.page.close)
        self.addCleanup(stub.gate.set)
        self.page.open(url)
        self.js = self.page.js

    def seed(self, **setup):
        self.js(f"{SEED}({json.dumps(setup)})")
        self.page.open(url)

    def saved(self):
        # Through the app's own lock, so changes already asked for are finished first.
        return self.js("navigator.locks.request('agent-wallet-v1', () => "
                       "JSON.parse(localStorage.getItem('agent-wallet-v1')) || { transactions: [] })")

    def until(self, expr, what, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            if self.js(expr):
                return
            time.sleep(0.05)
        self.fail(f"never happened: {what}")

    def start(self, task="Buy things"):
        self.js(f"document.querySelector('#ai-task').value = {json.dumps(task)}; document.querySelector('#ai-form').requestSubmit()")

    def finished(self):
        self.until("document.querySelector('#ai-stop').hidden", "the AI run ending")

    def run_agent(self, *replies):
        stub.script(*replies)
        self.start()
        self.finished()

    def made(self):
        return [(t["merchant"], t["status"]) for t in reversed(self.saved()["transactions"]) if not t["id"].startswith("seed")]


class Stop(AppTest):
    def test_stop_while_claude_is_replying(self):
        self.seed(history=[{"merchant": "Notion", "category": "Software", "amount": 16, "status": "approved", "ago_min": 30}])
        before = self.saved()
        stub.script([buy("Figma", 45)], "Done", hold=True)
        self.start()
        self.assertTrue(stub.asked.wait(10))
        self.js("document.querySelector('#ai-stop').click()")
        stub.gate.set()
        self.finished()
        time.sleep(1)
        after = self.saved()
        self.assertEqual(self.made(), [])
        self.assertEqual((after["balance"], after["transactions"]), (before["balance"], before["transactions"]))
        self.assertIn("Stopped by you", self.js("document.querySelector('#ai-log').innerText"))

    def test_stop_between_purchases_in_one_reply(self):
        stub.script([buy("Figma", 45), buy("Notion", 16), buy("GitHub", 21)], "Done")
        self.js("window.WalletApp.onRender(() => { const s = window.WalletApp.status(); "
                "if (s.recent_activity.length === 1) document.querySelector('#ai-stop').click(); })")
        self.start()
        self.finished()
        time.sleep(0.6)
        self.assertEqual(self.made(), [("Figma", "approved")])
        self.assertEqual(self.saved()["balance"], 955)
        self.assertEqual(stub.calls, 1)

    def test_held_purchase_survives_stop(self):
        stub.script([buy("Delta", 150, "Travel")], [buy("Figma", 45)], "Done")
        self.js("window.WalletApp.onRender(() => { if (window.WalletApp.status().recent_activity.length === 1) "
                "document.querySelector('#ai-stop').click(); })")
        self.start()
        self.finished()
        time.sleep(0.6)
        self.assertEqual(self.made(), [("Delta", "pending")])
        self.js("document.querySelector('[data-approve]').click()")
        self.assertEqual((self.made(), self.saved()["balance"]), ([("Delta", "approved")], 850))

    def test_agent_can_run_again_after_stop(self):
        self.test_stop_while_claude_is_replying()
        self.run_agent([buy("GitHub", 21)], "Done")
        self.assertEqual(self.made(), [("GitHub", "approved")])


    def test_stop_while_a_purchase_waits_its_turn(self):
        stub.script([buy("Figma", 45)], "Done", hold=True)
        self.start()
        self.assertTrue(stub.asked.wait(10))
        # Hold the wallet's lock, as another tab would, until after Stop is pressed.
        self.js("navigator.locks.request('agent-wallet-v1', () => new Promise(r => { window.__free = r; })); 0")
        stub.gate.set()
        self.until("navigator.locks.query().then(q => q.pending.length > 0)", "the purchase queueing")
        self.js("document.querySelector('#ai-stop').click(); window.__free(); 0")
        self.finished()
        self.assertEqual(self.made(), [])


class Pause(AppTest):
    def test_pause_during_a_run(self):
        stub.script([buy("Figma", 45)], "Done", hold=True)
        self.start()
        self.assertTrue(stub.asked.wait(10))
        self.js("document.querySelector('#pause-toggle').click()")
        stub.gate.set()
        self.finished()
        self.assertEqual(self.made(), [("Figma", "blocked")])

    def test_resume(self):
        self.js("document.querySelector('#pause-toggle').click(); document.querySelector('#pause-toggle').click()")
        self.run_agent([buy("Figma", 45)], "Done")
        self.assertEqual(self.made(), [("Figma", "approved")])


class Approvals(AppTest):
    def held(self, *amounts):
        self.run_agent([buy("Delta", a, "Travel") for a in amounts], "Waiting")

    def test_approve_spends_once(self):
        self.held(150)
        self.assertEqual(self.saved()["balance"], 1000)
        tid = self.saved()["transactions"][0]["id"]
        self.js("document.querySelector('[data-approve]').click()")
        self.js(f"window.WalletApp.approve('{tid}'); window.WalletApp.deny('{tid}')")
        self.assertEqual((self.made(), self.saved()["balance"]), ([("Delta", "approved")], 850))

    def test_deny_spends_nothing(self):
        self.held(150)
        self.js("document.querySelector('[data-deny]').click()")
        self.assertEqual((self.made(), self.saved()["balance"]), ([("Delta", "denied")], 1000))

    def test_approve_all_rechecks_the_daily_budget(self):
        self.held(200, 200, 200)
        self.js("document.querySelector('[data-approve-all]').click()")
        self.assertEqual([s for _, s in self.made()], ["approved", "approved", "blocked"])
        self.assertEqual(self.saved()["balance"], 600)


    def test_approve_all_rechecks_the_monthly_budget(self):
        self.seed(rules={"monthlyBudget": 300}, history=[])
        self.held(150, 150, 150)
        self.js("document.querySelector('[data-approve-all]').click()")
        self.assertEqual([s for _, s in self.made()], ["approved", "approved", "blocked"])


class Rules(AppTest):
    def test_repeated_requests_hit_the_hourly_cap(self):
        self.run_agent(*[[buy("OpenAI", 10)] for _ in range(7)], "Done")
        self.assertEqual([s for _, s in self.made()], ["approved"] * 5 + ["blocked"] * 2)
        self.assertEqual(self.saved()["balance"], 950)

    def test_monthly_budget_in_the_app(self):
        self.seed(rules={"monthlyBudget": 100}, history=[])
        self.run_agent([buy("AWS", 90), buy("AWS", 20)], "Done")
        self.assertEqual([s for _, s in self.made()], ["approved", "blocked"])

    def test_owner_changes_category_and_block_list(self):
        self.js("document.querySelector('[data-cat=\"Food\"]').click(); document.querySelector('#blocked-input').value = 'Best Buy';"
                "document.querySelector('#blocked-add').click()")
        self.run_agent([buy("Sweetgreen", 20, "Food"), buy("BestBuy.com", 20), buy("Figma", 20)], "Done")
        self.assertEqual([s for _, s in self.made()], ["blocked", "blocked", "approved"])

    def test_invalid_requests_buy_nothing(self):
        self.run_agent([buy("", 10), buy("Figma", 10, "Weapons"), buy("Figma", -1), buy("Figma", 0.004)], "Done")
        self.assertEqual([s for _, s in self.made()], ["blocked", "blocked"])
        self.assertEqual(self.saved()["balance"], 1000)

    def test_runaway_agent_stops_after_16_steps(self):
        self.run_agent(*[[buy("OpenAI", 1)] for _ in range(20)])
        self.assertEqual((stub.calls, len(self.made())), (16, 16))

    def test_every_scripted_scenario(self):
        want = {"normal": {"approved": 3}, "bigTicket": {"pending": 2, "blocked": 1}, "shady": {"blocked": 3},
                "runaway": {"approved": 5, "blocked": 3}}
        for name, counts in want.items():
            with self.subTest(name):
                self.seed()
                total = sum(counts.values())
                self.js(f"document.querySelector('[data-scenario={name}]').click()")
                self.until(f"window.WalletApp.status().recent_activity.length === {total} && !window.WalletApp.isBusy()", name)
                got = [t["status"] for t in self.saved()["transactions"]]
                self.assertEqual({s: got.count(s) for s in set(got)}, counts)


class History(AppTest):
    def test_old_saved_wallet_still_loads(self):
        old = {"balance": 900, "rules": {"perPurchaseLimit": 150}, "transactions": [
            {"id": "old1", "createdAt": 1700000000000, "settledAt": 1700000000000, "amount": 100, "merchant": "Dell",
             "category": "Software", "purpose": "", "source": "ai", "status": "approved", "reason": "Within all rules", "trace": []}]}
        self.js(f"localStorage.setItem('agent-wallet-v1', {json.dumps(json.dumps(old))})")
        self.page.open(url)
        self.assertEqual(self.js("document.querySelector('#balance').textContent"), "$900")
        self.run_agent([buy("Figma", 45)], "Done")
        self.assertEqual(self.saved()["transactions"][1], old["transactions"][0])

    def test_two_tabs_share_one_wallet(self):
        other = Page(browser, self.page.ctx)
        self.addCleanup(other.ws.close)
        other.open(url)
        submit = "window.WalletApp.submit({{merchant: '{}', category: 'Software', amount: {}, purpose: ''}}, 'you')"
        other.js(submit.format("AWS", 90))
        self.until("window.WalletApp.status().recent_activity.length === 1", "the first tab seeing the purchase")
        self.js(submit.format("Figma", 45))
        self.assertEqual(self.made(), [("AWS", "approved"), ("Figma", "approved")])
        self.assertEqual(self.saved()["balance"], 865)

    def test_two_tabs_buying_at_the_same_instant(self):
        other = Page(browser, self.page.ctx)
        self.addCleanup(other.ws.close)
        for _ in range(15):
            self.js(CLEAR)
            for tab in (self.page, other):
                tab.open(url)
            at = self.js("Date.now()") + 150
            for tab in (self.page, other):  # four purchases from each tab at once
                tab.js(f"window.__done = null; setTimeout(async () => {{ while (Date.now() < {at}); const r = [];"
                       "for (let i = 0; i < 4; i++) r.push(window.WalletApp.submit({ merchant: 'AWS', category: 'Software', amount: 99, purpose: '' }, 'you'));"
                       f"window.__done = (await Promise.all(r)).map(t => t.status); }}, {at} - Date.now() - 20); 0")
            seen = []
            for tab in (self.page, other):
                end = time.time() + 10
                while not tab.js("!!window.__done") and time.time() < end:
                    time.sleep(0.02)
                seen += tab.js("window.__done")
            saved = self.saved()
            self.assertEqual(sorted(seen), ["approved"] * 5 + ["blocked"] * 3)       # the hourly cap of 5
            self.assertEqual(sorted(t["status"] for t in saved["transactions"]), sorted(seen))  # nothing lost
            self.assertEqual(saved["balance"], 1000 - 5 * 99)

    def test_pause_in_one_tab_stops_the_agent_in_another(self):
        other = Page(browser, self.page.ctx)
        self.addCleanup(other.ws.close)
        other.open(url)
        stub.script([buy("Figma", 45)], "Done", hold=True)
        self.start()
        self.assertTrue(stub.asked.wait(10))
        other.js("document.querySelector('#pause-toggle').click()")
        other.js("navigator.locks.request('agent-wallet-v1', () => 1)")
        stub.gate.set()
        self.finished()
        self.assertEqual(self.made(), [("Figma", "blocked")])

    def test_wallet_still_works_when_the_browser_refuses_to_save(self):
        self.js("Storage.prototype.setItem = () => { throw new Error('full'); }")
        self.run_agent([buy("Figma", 45), buy("Notion", 16)], "Done")
        self.assertEqual(self.js("document.querySelector('#balance').textContent"), "$939")

    def test_wallet_still_works_when_the_browser_refuses_locks_and_storage(self):
        self.js("LockManager.prototype.request = () => Promise.reject(new DOMException('blocked', 'SecurityError'));"
                "for (const k of ['getItem', 'setItem']) Storage.prototype[k] = () => { throw new Error('blocked'); }")
        self.run_agent([buy("Figma", 45), buy("Notion", 16)], "Done")
        self.assertEqual(self.js("document.querySelector('#balance').textContent"), "$939")

    def test_unsaved_purchases_survive_another_tabs_save(self):
        self.js("Storage.prototype.setItem = () => { throw new Error('full'); }")
        self.run_agent([buy("Figma", 45)], "Done")
        self.js("window.dispatchEvent(new StorageEvent('storage', { key: 'agent-wallet-v1' }))")
        self.assertEqual(self.js("document.querySelector('#balance').textContent"), "$955")

    def test_names_are_shown_as_text(self):
        self.run_agent([buy("<img src=x onerror=window.hacked=1>", 10)], "<b>hi</b>")
        self.assertFalse(self.js("!!window.hacked || !!document.querySelector('#activity img, #ai-log img, #ai-log b')"))


class Screens(AppTest):
    def check(self, width, height, mobile):
        self.page.cdp("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=mobile)
        self.page.open(url)
        self.run_agent([buy("Delta", 150, "Travel", "A longer purpose line that has to wrap on a narrow phone screen"),
                        buy("Figma", 45), buy("LuckySpin Casino", 50, "Gambling")], "All done.")
        self.js("document.querySelector('#sim-card').open = true; document.querySelector('#custom-toggle').click()")
        wide = self.js("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        self.assertEqual(wide, 0, f"page scrolls sideways at {width}px")
        bad = self.js("""[...document.querySelectorAll('button, input, select, textarea')].filter(e => e.offsetParent).filter(e => {
            const r = (e.closest('label.switch') || e).getBoundingClientRect();
            return r.left < 0 || r.right > innerWidth + 0.5 || r.height < 16; }).map(e => e.id || e.name || e.textContent)""")
        self.assertEqual(bad, [], f"controls cut off at {width}px")
        if width < 861:
            self.assertTrue(self.js("document.querySelector('#ai-card').getBoundingClientRect().top < "
                                    "document.querySelector('#wallet-h').getBoundingClientRect().top"), "agent panel comes first")
        text = self.js("document.querySelector('.ai-purchase-body').getBoundingClientRect().width")
        self.assertGreater(text, 200, f"purchase text is squeezed at {width}px")
        shots = os.environ.get("SHOTS")
        if shots:
            import base64
            size = self.js("({ w: innerWidth, h: document.documentElement.scrollHeight })")
            png = self.page.cdp("Page.captureScreenshot", captureBeyondViewport=True,
                                clip={"x": 0, "y": 0, "width": size["w"], "height": size["h"], "scale": 1})["data"]
            Path(shots, f"{width}.png").write_bytes(base64.b64decode(png))

    def test_desktop(self):
        self.check(1280, 800, False)

    def test_tablet(self):
        self.check(768, 1024, True)

    def test_phone(self):
        self.check(375, 812, True)

    def test_small_phone(self):
        self.check(320, 640, True)


class RulesPage(AppTest):
    def test_rules_engine_page(self):
        self.page.cdp("Page.navigate", url=url + "tests/policy.test.html")
        self.until("!!window.__results", "the rules tests finishing")
        r = self.js("({ ...window.__results, failed: [...document.querySelectorAll('li.fail')].map(e => e.textContent) })")
        self.assertEqual(r["failed"], [])
        self.assertEqual((r["pass"], r["total"]), (54, 54))


if __name__ == "__main__":
    unittest.main()
