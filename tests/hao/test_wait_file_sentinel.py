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

SID = "5e1f0a2b3c4d"
TOKEN = "hao-" + "5e1f0a2b" + "3c4d9a7b"


class FileSentinelCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        hao._JSON_OUTPUT = False
        self.tmp.cleanup()

    def run_wait(self, stub, timeout=5):
        out = io.StringIO()
        with mock.patch.object(hao, "run_herdr", side_effect=stub), \
                mock.patch.object(hao.time, "sleep", return_value=None), \
                contextlib.redirect_stdout(out):
            rc = hao.main(["wait", "w2:p9", TOKEN, "--mode", "file",
                           "--timeout", str(timeout), "--json"])
        data = json.loads(out.getvalue().splitlines()[-1]) if out.getvalue() else None
        return rc, data

    def stub(self, status="done", screen="answer\nHAO_DONE " + TOKEN):
        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": status}}}), ""
            if args[:2] == ["pane", "read"]:
                return 0, json.dumps({"result": {"read": {"text": screen}}}), ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{}}}', ""
            return 0, "{}", ""
        return fake


class TestFileSentinel(FileSentinelCase):
    def test_file_mode_completes_on_text_sentinel(self):
        Ledger().write_running(SID, target="w2:p9", mode="file",
                               result_path=os.path.join(self.state, SID, "x.md"))
        rc, data = self.run_wait(self.stub())
        self.assertEqual(rc, 0, data)
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["via"], "sentinel")
        self.assertEqual(data["tail"], "answer")

    def test_file_mode_still_prefers_result_file(self):
        rp = os.path.join(self.state, SID, "result.md")
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        with open(rp, "w") as f:
            f.write("file answer")
        Ledger().write_running(SID, target="w2:p9", mode="file",
                               result_path=rp)
        rc, data = self.run_wait(self.stub())
        self.assertEqual(rc, 0, data)
        self.assertEqual(data["via"], "file")
        self.assertEqual(data["tail"], "file answer")

    def test_file_mode_shell_pane_does_not_scan(self):
        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{}}}', ""
            if args[:2] == ["pane", "read"]:
                return 0, json.dumps({"result": {"read": {
                    "text": "echo HAO_DONE " + TOKEN}}}), ""
            return 0, "{}", ""
        Ledger().write_running(SID, target="w2:p9", mode="file",
                               result_path=os.path.join(self.state, SID, "x.md"))
        rc, _ = self.run_wait(fake, timeout=1)
        self.assertEqual(rc, 4)


if __name__ == "__main__":
    unittest.main()
