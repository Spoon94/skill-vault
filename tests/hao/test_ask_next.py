import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(__file__)
SKILL = os.path.join(HERE, "..", "..", "hao")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)
from ledger import Ledger  # noqa: E402


def ask_stub(calls):
    def fake(args, machine=None):
        calls.append(list(args))
        if args[:2] == ["agent", "get"]:
            return 0, json.dumps({"result": {"agent": {
                "agent_status": "idle", "state_change_seq": 1}}}), ""
        if args[:2] == ["pane", "layout"]:
            return 1, "", '{"error":{"code":"pane_not_found"}}'
        if args[:2] == ["pane", "get"]:
            return 0, '{"result":{"pane":{"pane_id":"w2:p9"}}}', ""
        if args[:2] == ["agent", "prompt"]:
            return 0, '{"result":{}}', ""
        return 0, "{}", ""
    return fake


class AskNextCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        self.tmp.cleanup()

    def ask(self, **kwargs):
        calls = []
        with mock.patch.object(hao, "run_herdr", side_effect=ask_stub(calls)):
            return hao.cmd_ask("w2:p9", "task", False, wake=None, **kwargs), calls


class TestAskNext(AskNextCase):
    def test_next_has_mode_timeout_json_and_shortid(self):
        result, _ = self.ask(mode="sentinel", timeout=1800)
        expected = (f"{hao.hao_command()} wait w2:p9 "
                    f"--token {result['shortid']} --mode sentinel "
                    f"--timeout 1800 --json")
        self.assertEqual(result["next"], expected)

    def test_timeout_zero_is_preserved(self):
        result, _ = self.ask(mode="sentinel", timeout=0)
        self.assertIn("--timeout 0 --json", result["next"])

    def test_file_mode_and_machine_are_preserved(self):
        result, _ = self.ask(mode="file", timeout=300, machine="m2")
        self.assertIn("--mode file --timeout 300 --json --machine m2",
                      result["next"])

    def test_wake_text_carries_file_mode(self):
        token = "hao-" + "aabbccdd" + "eeff0011"
        sid = token[4:16]
        Ledger().write_running(sid, token=token, target="w2:p9",
                               mode="file", wake="w2:p1")
        calls = []

        def fake(args, machine=None):
            calls.append(list(args))
            return 0, "{}", ""
        out = io.StringIO()
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                contextlib.redirect_stdout(out):
            rc = hao.main(["done", token, "--summary", "answer"])
        self.assertEqual(rc, 0)
        prompt = next(c[3] for c in calls if c[:2] == ["agent", "prompt"])
        self.assertIn("--mode file", prompt)
        self.assertNotIn("answer", prompt)

    def test_full_brief_says_done_is_the_only_immediate_channel(self):
        prompt = hao.build_prompt("task", "hao-" + "aabbccdd" + "eeff0011")
        self.assertIn("This is the only channel that lets the waiter return immediately", prompt)


if __name__ == "__main__":
    unittest.main()
