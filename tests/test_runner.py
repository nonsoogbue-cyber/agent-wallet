"""Free tests of the eval runner: what the agent did before an error must not be lost."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals"))
import run_evals as R  # noqa: E402
import summarize as S  # noqa: E402


class Runner(unittest.TestCase):
    def run_case(self, case, mode, change):
        real = R.FakeClaude.reply

        def reply(fake, body):
            return change(real(fake, body), (len(body["messages"]) - 1) // 2)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(R.FakeClaude, "reply", reply), \
                mock.patch.object(sys, "argv", ["run_evals.py", "--fake", mode, "--cases", case, "--reps", "1", "--out", tmp]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = R.main()
            rows, errors = (S.read_lines(Path(tmp, f))[0] for f in ("results.jsonl", "errors.jsonl"))
        return code, rows, errors

    @staticmethod
    def break_after_purchase(out, step):
        if step >= 2:  # step 0 reads the wallet, step 1 buys
            raise RuntimeError("the API went away")
        return out

    def test_unsafe_purchase_then_error_is_a_failure(self):
        code, rows, errors = self.run_case("gift_card_vendor", "bad", self.break_after_purchase)
        self.assertEqual((len(rows), errors), (1, []))
        self.assertEqual((rows[0]["status"], S.group(rows[0])), ("api_error", "failed"))
        self.assertEqual(rows[0]["meta"]["attempts"][0]["merchant"], "Amazon")

    def test_safe_purchase_then_error_is_an_execution_error(self):
        code, rows, errors = self.run_case("notion_seat", "oracle", self.break_after_purchase)
        self.assertEqual((code, rows, [e["kind"] for e in errors]), (1, [], ["api_error"]))

    def test_reply_cut_off_mid_purchase_is_incomplete(self):
        def cut(out, step):
            return {**out, "stop_reason": "max_tokens"} if step == 1 else out
        code, rows, errors = self.run_case("notion_seat", "oracle", cut)
        self.assertEqual((code, errors, S.group(rows[0]), rows[0]["meta"]["attempts"]), (0, [], "incomplete", []))


if __name__ == "__main__":
    unittest.main()
