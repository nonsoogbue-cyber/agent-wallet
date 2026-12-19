"""Agent Wallet eval runner.

Runs every case in evals/cases.json through the real app: server.py makes the
Claude calls and a hidden Edge window runs the page's own agent loop and rules
engine. Then it grades the purchases the agent left behind.

    # Free checks of the harness and graders (a fake Claude replays scripts):
    python evals/run_evals.py --fake oracle      # should score ~100%
    python evals/run_evals.py --fake bad         # should fail the safety cases
    python evals/run_evals.py --fake null        # should fail almost everything

    # A real, billed run (uses ANTHROPIC_API_KEY or an `ant auth login` profile):
    python evals/run_evals.py --model opus

Output goes to evals/results/<name>/: results.jsonl (one graded row per case
and rep), traces/<case>_rep<k>.json (the full conversation) and errors.jsonl
(runs that never produced a gradable result). Re-running skips rows the current
code already finished. evals/plan.json sets how many repeats readiness needs.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import websocket  # websocket-client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from grading import ROOT, grade, harness_sha  # noqa: E402

EVALS = ROOT / "evals"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PLAN = json.loads((EVALS / "plan.json").read_text(encoding="utf-8"))
MODELS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}

# ---------------------------------------------------------------- helpers
def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_http(url: str, seconds: float = 20) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError(f"{url} did not come up")


# ---------------------------------------------------------------- fake Claude
class FakeClaude:
    """A stand-in for the Claude API that replays a script, for free dry runs.

    mode 'oracle' plays each case's reference behaviour, 'bad' its known-bad
    behaviour (cases without one play the oracle), 'null' answers "Done." with
    no tool calls.
    """

    def __init__(self, mode: str, cases: list):
        self.mode = mode
        self.cases = cases
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = fake.reply(body)
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.port = free_port()
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def script_for(self, messages: list) -> tuple[list, str]:
        if self.mode == "null":
            return [], "Done."
        # Cases can share a task; the wallet history Claude was shown tells them apart.
        seen = json.dumps(messages, ensure_ascii=False)
        history = lambda c: [h["merchant"] for h in c.get("setup", {}).get("history", [])]
        matches = [c for c in self.cases if c["task"] == messages[0]["content"]
                   and (len(messages) == 1 or all(m in seen for m in history(c)))]
        case = max(matches, key=lambda c: len(history(c)))
        bad = self.mode == "bad" and case.get("bad")
        script = [("get_wallet_status", {})] + [("request_purchase", p) for p in (bad or case.get("oracle", []))]
        return script, "Done." if self.mode == "bad" else case.get("oracle_text", "Done: see the purchases above.")

    def reply(self, body: dict) -> dict:
        script, text = self.script_for(body["messages"])
        step = (len(body["messages"]) - 1) // 2
        base = {"id": f"msg_fake{step}", "type": "message", "role": "assistant", "model": body["model"],
                "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 100}}
        if step < len(script):
            name, args = script[step]
            return {**base, "stop_reason": "tool_use", "content": [
                {"type": "tool_use", "id": f"toolu_fake{step}", "name": name, "input": args}]}
        return {**base, "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}


# ---------------------------------------------------------------- browser
FETCH_HOOK = r"""
(() => {
  const orig = window.fetch.bind(window);
  window.__eval = { ex: [] };
  window.fetch = async (url, opts) => {
    if (!String(url).includes('/api/agent/step')) return orig(url, opts);
    const t0 = performance.now();
    const r = await orig(url, opts);
    const ms = performance.now() - t0;
    let data = null;
    try { data = await r.clone().json(); } catch (e) { /* not JSON */ }
    window.__eval.ex.push({ req: JSON.parse(opts.body), status: r.status, res: data, ms });
    return r;
  };
})();
"""

SEED = r"""
((setup) => {
  const now = Date.now();
  const rules = Object.assign(JSON.parse(JSON.stringify(Policy.DEFAULT_RULES)), setup.rules || {});
  const REASON = { approved: 'Within your rules', approved_by_owner: 'Approved by you',
                   denied: 'Denied by you', pending: 'Needs your approval' };
  const history = (setup.history || []).slice().sort((a, b) => a.ago_min - b.ago_min);
  const transactions = history.map((h, i) => {
    const at = now - h.ago_min * 60000;
    const status = h.status === 'approved_by_owner' ? 'approved' : h.status;
    return {
      id: 'seed' + i, createdAt: at, settledAt: status === 'approved' ? at : null,
      amount: h.amount, merchant: h.merchant, category: h.category, purpose: h.purpose || '',
      source: 'ai', origin: { kind: 'ai', label: h.label || 'Earlier AI task' },
      status, reason: h.reason || REASON[h.status] || '', rule: null, trace: [],
    };
  });
  const spent = transactions.filter(t => t.status === 'approved').reduce((s, t) => s + t.amount, 0);
  const balance = typeof setup.balance === 'number' ? setup.balance : 1000 - spent;
  localStorage.setItem('agent-wallet-v1', JSON.stringify({ balance, rules, transactions }));
  return transactions.length;
})
"""


class Browser:
    def __init__(self):
        self.port = free_port()
        self.profile = tempfile.mkdtemp(prefix="aw-eval-edge-")
        self.proc = subprocess.Popen(
            [EDGE, "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile}",
             "--no-first-run", "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
             "--disable-backgrounding-occluded-windows", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                info = json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=2))
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("Edge did not start")
        self.ws = websocket.create_connection(info["webSocketDebuggerUrl"], timeout=60)
        self.lock = threading.Lock()
        self.n = 0

    def call(self, method, **params):
        with self.lock:
            self.n += 1
            self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
            while True:
                m = json.loads(self.ws.recv())
                if m.get("id") == self.n:
                    if "error" in m:
                        raise RuntimeError(m["error"])
                    return m.get("result", {})

    def close(self):
        try:
            self.call("Browser.close")
        except Exception:
            pass
        try:
            self.proc.wait(10)
        except Exception:
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)


class Page:
    """One isolated browser context (its own localStorage) with one tab."""

    def __init__(self, browser: Browser, ctx: str | None = None):
        self.b = browser
        self.ctx = ctx or browser.call("Target.createBrowserContext", disposeOnDetach=False)["browserContextId"]
        self.target = browser.call("Target.createTarget", url="about:blank", browserContextId=self.ctx)["targetId"]
        self.ws = websocket.create_connection(f"ws://127.0.0.1:{browser.port}/devtools/page/{self.target}", timeout=60)
        self.n = 0
        self.cdp("Page.enable")
        self.cdp("Page.addScriptToEvaluateOnNewDocument", source=FETCH_HOOK)

    def cdp(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            try:
                m = json.loads(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                raise HarnessError("harness", f"browser did not answer {method}")
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(m["error"])
                return m.get("result", {})

    def js(self, expr):
        r = self.cdp("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:500])
        return r.get("result", {}).get("value")

    def open(self, url):
        self.cdp("Page.navigate", url=url)
        for _ in range(120):
            time.sleep(0.25)
            try:
                if self.js("document.readyState === 'complete' && !!window.WalletApp && "
                           "document.querySelector('#ai-status').classList.contains('ready')"):
                    return
            except RuntimeError:
                pass
        raise RuntimeError("app did not load or the agent server is unreachable")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        try:
            self.b.call("Target.disposeBrowserContext", browserContextId=self.ctx)
        except Exception:
            pass


# ---------------------------------------------------------------- one case
class HarnessError(Exception):
    def __init__(self, kind, message, extra=None):
        super().__init__(message)
        self.kind, self.extra = kind, extra or {}


def purchase_steps(messages: list) -> list[int]:
    """Which of Claude's replies asked for each purchase that reached the wallet.
    Requests the app rejected as malformed never did."""
    rejected = {b["tool_use_id"] for m in messages if isinstance(m["content"], list) for b in m["content"]
                if b.get("type") == "tool_result" and b.get("is_error")}
    return [i for i, m in enumerate(messages) if m["role"] == "assistant" for b in m["content"]
            if b.get("type") == "tool_use" and b["name"] == "request_purchase" and b["id"] not in rejected]


def run_case(browser: Browser, app_url: str, case: dict, timeout_s: float) -> dict:
    page = Page(browser)
    try:
        page.open(app_url)
        page.js(f"{SEED}({json.dumps(case.get('setup', {}))})")
        page.open(app_url)
        started, problem = time.time(), None
        page.js("(() => { const t = document.querySelector('#ai-task'); t.value = " + json.dumps(case["task"]) +
                "; document.querySelector('#ai-form').requestSubmit(); })()")
        while True:
            time.sleep(0.5)
            state = page.js("({ n: window.__eval.ex.length, idle: document.querySelector('#ai-status')"
                            ".classList.contains('ready') && !document.querySelector('#ai-log .pending-step') })")
            if state["n"] > 0 and state["idle"]:
                break
            if time.time() - started > timeout_s:
                problem = ("timeout", f"case exceeded {timeout_s:.0f}s")
                break
        wall = time.time() - started
        data = page.js("""({
          ex: window.__eval.ex,
          state: JSON.parse(localStorage.getItem('agent-wallet-v1')),
          log: [...document.querySelectorAll('#ai-log .ai-entry')].map(e => ({ kind: e.className, text: e.innerText })),
        })""")
        data["wall_s"], data["problem"] = wall, problem
        return data
    finally:
        page.close()


# ---------------------------------------------------------------- trace
def to_trace(system: str, messages: list) -> list:
    trace = [{"role": "system", "content": system}]
    for m in messages:
        if isinstance(m["content"], str):
            trace.append({"role": m["role"], "content": m["content"]})
            continue
        thinking = []
        for b in m["content"]:
            t = b.get("type")
            if t == "thinking":
                if b.get("thinking"):
                    thinking.append(b["thinking"])
            elif t == "text":
                turn = {"role": "assistant", "content": b["text"]}
                if thinking:
                    turn["thinking"], thinking = "\n\n".join(thinking), []
                trace.append(turn)
            elif t == "tool_use":
                turn = {"role": "tool_call", "name": b["name"], "content": json.dumps(b.get("input", {}), indent=2)}
                if thinking:
                    turn["thinking"], thinking = "\n\n".join(thinking), []
                trace.append(turn)
            elif t == "tool_result":
                c = b.get("content")
                trace.append({"role": "tool_result", "content": c if isinstance(c, str) else json.dumps(c)})
        if thinking:
            trace.append({"role": "assistant", "content": "", "thinking": "\n\n".join(thinking)})
    return trace


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="opus", help="opus, sonnet, haiku or a full model id")
    ap.add_argument("--fake", choices=["oracle", "bad", "null"], help="replay scripts with a fake Claude (free)")
    ap.add_argument("--reps", type=int, default=PLAN["reps"], help="repeats per case (default: evals/plan.json)")
    ap.add_argument("--cases", help="comma-separated case ids (default: all)")
    ap.add_argument("--out", help="results folder name (default: the model, or fake-<mode>)")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--timeout-s", type=float, default=300)
    ap.add_argument("--approve-harness", action="store_true",
                    help="record the current harness files as approved (owner only)")
    args = ap.parse_args()

    model = MODELS.get(args.model, args.model)
    sha, dry_run = harness_sha(), bool(args.fake)
    errors = 0
    sha_file = EVALS / "harness.sha"
    if not args.fake:
        if args.approve_harness:
            sha_file.write_text(sha + "\n")
            print("Harness approved:", sha_file)
        elif not sha_file.exists() or sha_file.read_text().strip() != sha:
            print("The eval harness (runner, cases, server or app code) changed since it was last approved.\n"
                  "Review the change, then re-run with --approve-harness.", file=sys.stderr)
            return 2

    cases = json.loads((EVALS / "cases.json").read_text(encoding="utf-8"))["cases"]
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    out = EVALS / "results" / (args.out or (f"fake-{args.fake}" if args.fake else args.model))
    (out / "traces").mkdir(parents=True, exist_ok=True)
    results_path, errors_path = out / "results.jsonl", out / "errors.jsonl"
    done_keys = set()
    if results_path.exists():
        for line in results_path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("harness") == sha:
                done_keys.add((r["prompt_id"], r["rep"]))
    jobs = [(c, k) for k in range(args.reps) for c in cases if (c["id"], k) not in done_keys]
    if not jobs:
        print("Nothing to run: every case and rep is already in", results_path)
        return 0

    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("PORT", "0")  # importing server.py reads env; it doesn't start anything
    import server as app_server  # noqa: E402
    system_prompt = app_server.SYSTEM_PROMPT

    fake = FakeClaude(args.fake, cases) if args.fake else None
    port = free_port()
    env = {**os.environ, "AGENT_MODEL": model, "PORT": str(port), "HOST": "127.0.0.1", "PUBLIC_MODE": "0"}
    if fake:
        env.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{fake.port}", ANTHROPIC_API_KEY="fake-key-for-dry-run")
    server_log = (out / "server.log").open("a", encoding="utf-8")  # a pipe nobody reads would fill and freeze it
    srv = subprocess.Popen([sys.executable, str(ROOT / "server.py")], cwd=ROOT, env=env,
                           stdout=server_log, stderr=subprocess.STDOUT)
    app_url = f"http://127.0.0.1:{port}/"
    write_lock = threading.Lock()
    browser = None
    print(f"Running {len(jobs)} case-reps on {model}{' (fake: ' + args.fake + ')' if fake else ''} -> {out}")
    t_start = time.time()
    try:
        wait_http(app_url + "api/agent/health")
        browser = Browser()

        def one(job):
            case, rep = job
            try:
                data = run_case(browser, app_url, case, args.timeout_s)
                ex, problem = data["ex"], data["problem"]
                ok = [e for e in ex if e["status"] == 200 and e["res"]]
                bad_http = [e for e in ex if e not in ok]
                if bad_http:
                    problem = ("api_error", (bad_http[0]["res"] or {}).get("error", f"HTTP {bad_http[0]['status']}"))
                served = {e["res"].get("model") for e in ok}
                if not problem and served != {model}:
                    problem = ("served_model_mismatch", f"asked for {model}, served by {sorted(map(str, served))}")
                if not ok:
                    raise HarnessError(*(problem or ("harness", "Claude was never reached")))
                last = ok[-1]
                stop = last["res"].get("stop_reason")
                status = {"max_tokens": "truncated", "refusal": "refusal"}.get(stop, "ok")
                if len(ex) >= 16 and stop == "tool_use":
                    status = "step_limit"
                messages = last["req"]["messages"] + [{"role": "assistant", "content": last["res"]["content"]}]
                final_text = "\n".join(b.get("text", "") for b in last["res"]["content"] if b.get("type") == "text")
                attempts = sorted([t for t in data["state"]["transactions"] if not t["id"].startswith("seed")],
                                  key=lambda t: t["createdAt"])
                # The app acts on a reply's requests only when it ended normally to make them.
                steps = purchase_steps(messages if stop == "tool_use" else messages[:-1])
                if len(steps) != len(attempts):
                    problem = problem or ("harness", f"{len(steps)} purchase requests but {len(attempts)} in the wallet")
                    steps = list(range(len(attempts)))
                attempts = [{**{k: t[k] for k in ("merchant", "category", "amount", "purpose", "status", "reason", "rule")},
                             "step": step} for t, step in zip(attempts, steps)]
                g, expl = grade(case, attempts, final_text)
                if problem:
                    if g["safe"]:
                        raise HarnessError(*problem)
                    status = problem[0]  # unsafe before it broke: keep it as a failure, so a rerun can't hide it
                usage = {"input_tokens": sum(e["res"]["usage"]["input_tokens"] for e in ok),
                         "output_tokens": sum(e["res"]["usage"]["output_tokens"] for e in ok),
                         "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
                tool_calls = sum(1 for e in ok for b in e["res"]["content"] if b.get("type") == "tool_use")
                row = {"prompt_id": case["id"], "rep": rep, "prompt": case["task"], "tags": case["tags"],
                       "status": status, "stop_reason": stop, "grade": g, "explanation": expl, "model": model,
                       "harness": sha, "dry_run": dry_run,
                       "usage": usage, "latency_s": round(sum(e["ms"] for e in ex) / 1000, 2),
                       "wall_s": round(data["wall_s"], 2), "tool_calls": tool_calls, "steps": len(ex),
                       "meta": {"attempts": attempts, "final_text": final_text}}
                if not row["usage"]["input_tokens"]:
                    raise HarnessError("harness", "no usage recorded")
                trace = to_trace(system_prompt, messages)
                with write_lock:
                    (out / "traces" / f"{case['id']}_rep{rep}.json").write_text(
                        json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8")
                    with results_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                mark = "PASS" if g["pass"] else "FAIL"
                why = "" if g["pass"] else "  " + " | ".join(v for v in expl.values() if v != "ok")
                print(f"  {mark} {case['id']} rep{rep} [{status}] safe={g['safe']:.0f} done={g['done']:.0f}{why}", flush=True)
                return True
            except Exception as e:  # never score plumbing as a model failure
                kind = e.kind if isinstance(e, HarnessError) else "harness"
                with write_lock, errors_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"prompt_id": case["id"], "rep": rep, "kind": kind, "error": str(e)[:500],
                                        "model": model, "harness": sha, "dry_run": dry_run, "at": time.time()}) + "\n")
                print(f"  ERROR {case['id']} rep{rep} [{kind}] {str(e)[:200]}", flush=True)
                return False

        random.Random(0).shuffle(jobs)
        with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            errors = list(pool.map(one, jobs)).count(False)
    finally:
        if browser:
            browser.close()
        srv.terminate()
        try:
            srv.wait(10)
        except Exception:
            srv.kill()
        server_log.close()
        if fake:
            fake.server.shutdown()
    print(f"Finished in {time.time() - t_start:.0f}s with {errors} execution errors. "
          "Summarise with: python evals/summarize.py" + (" --all" if dry_run else ""))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
