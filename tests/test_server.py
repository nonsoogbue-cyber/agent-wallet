"""Free tests for server.py in public mode. The Claude call is replaced by a stub."""
import http.client
import json
import os
import socket
import struct
import sys
import threading
import unittest
from pathlib import Path

os.environ.update(PUBLIC_MODE="1", PORT="0", RUNS_PER_VISITOR_PER_DAY="2", MAX_STEPS_PER_DAY="20", MAX_TOKENS_PER_DAY="1000")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import anthropic  # noqa: E402
import httpx2 as httpx  # noqa: E402
import server  # noqa: E402

TASK = {"messages": [{"role": "user", "content": "Buy a pen"}]}
OK = {"content": [{"type": "text", "text": "Done"}], "stop_reason": "end_turn", "model": "stub",
      "usage": {"input_tokens": 10, "output_tokens": 5}}


class ServerTest(unittest.TestCase):
    def setUp(self):
        server.LIMITS = server.Limits()
        server.agent_step = lambda messages: dict(OK)
        server.Handler.log_message = lambda *a: None
        self.srv = server.Server(("127.0.0.1", 0), server.Handler)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, args=(0.05,), daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def request(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        text = r.read().decode("utf-8", "replace")
        c.close()
        return r.status, text

    def step(self, body=TASK, **headers):
        status, text = self.request("POST", "/api/agent/step", body, **headers)
        return status, json.loads(text)

    def test_many_connections_at_once(self):
        srv = server.Server(("127.0.0.1", 0), server.Handler)  # not accepting yet, so they all queue
        socks = []
        try:
            for _ in range(40):
                socks.append(socket.create_connection(srv.server_address, timeout=3))
        finally:
            for s in socks:
                s.close()
            srv.server_close()
        self.assertEqual(len(socks), 40)

    def test_run_cap_per_visitor(self):
        self.assertEqual([self.step()[0] for _ in range(3)], [200, 200, 429])

    def test_site_token_cap(self):
        server.agent_step = lambda m: {**OK, "usage": {"input_tokens": 900, "output_tokens": 100}}
        self.assertEqual(self.step()[0], 200)
        self.assertEqual(self.step(**{"X-Forwarded-For": "9.9.9.9"})[0], 429)

    def test_failed_claude_call_is_given_back(self):
        def fail(messages):
            raise RuntimeError("boom")
        server.agent_step = fail
        self.assertEqual(self.step()[0], 503)
        self.assertEqual((server.LIMITS.runs_left("127.0.0.1"), server.LIMITS.total_steps), (2, 0))

    def test_timed_out_or_dropped_call_is_not_given_back(self):
        req = httpx.Request("POST", "https://example.test")
        for exc in (anthropic.APITimeoutError(request=req), anthropic.APIConnectionError(request=req)):
            def fail(messages, exc=exc):
                raise exc
            server.agent_step = fail
            self.assertEqual(self.step()[0], 503)
        self.assertEqual((server.LIMITS.runs_left("127.0.0.1"), server.LIMITS.total_steps), (0, 2))

    def test_visitor_who_leaves_is_still_counted(self):
        """The call is billed even if the visitor has gone, so it must not be refunded."""
        started, release, finished = threading.Event(), threading.Event(), threading.Event()

        def slow(messages):
            started.set()
            release.wait(5)
            return {**OK, "content": [{"type": "text", "text": "x" * 5_000_000}]}
        server.agent_step = slow
        real = server.Handler.finish

        def finish(handler):
            try:
                real(handler)
            finally:
                finished.set()
        server.Handler.finish = finish
        self.addCleanup(setattr, server.Handler, "finish", real)
        body = json.dumps(TASK).encode()
        s = socket.create_connection(("127.0.0.1", self.port))
        s.sendall(b"POST /api/agent/step HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        self.assertTrue(started.wait(5))
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh", 1, 0))  # drop the connection
        s.close()
        release.set()
        self.assertTrue(finished.wait(10))
        self.assertEqual((server.LIMITS.runs_left("127.0.0.1"), server.LIMITS.total_steps, server.LIMITS.total_tokens), (1, 1, 15))

    def test_visitors_do_not_see_api_details(self):
        for code, kind, shown in ((400, anthropic.BadRequestError, 503), (401, anthropic.AuthenticationError, 503),
                                  (429, anthropic.RateLimitError, 429), (500, anthropic.InternalServerError, 503)):
            def bad(messages):
                r = httpx.Response(code, request=httpx.Request("POST", "https://example.test"))
                raise kind("secret workspace detail", response=r, body=None)
            server.agent_step = bad
            status, data = self.step()
            self.assertEqual(status, shown)
            for word in ("secret", "Anthropic", "key", str(code)):
                self.assertNotIn(word, data["error"])

    def test_only_app_files_are_served(self):
        for path in ("/", "/js/policy.js", "/css/styles.css", "/tests/policy.test.html"):
            self.assertEqual(self.request("GET", path)[0], 200, path)
        for path in ("/server.py", "/PRD.md", "/tests/test_server.py", "/tests/", "/evals/cases.json", "/.git/config",
                     "/js/../server.py", "/js/%2e%2e/server.py", "/docs/case-study.md"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_bad_requests(self):
        self.assertEqual(self.step({"messages": []})[0], 400)
        self.assertEqual(self.step({"messages": [{"role": "system", "content": "x"}]})[0], 400)
        self.assertEqual(self.step({"messages": [TASK["messages"][0]] * 34})[0], 400)
        self.assertEqual(self.step(Origin="https://elsewhere.test")[0], 403)
        self.assertEqual(server.LIMITS.total_steps, 0)


if __name__ == "__main__":
    unittest.main()
