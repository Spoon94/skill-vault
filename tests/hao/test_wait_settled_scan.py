import contextlib
import io
import json
import os
import sys
import tempfile
import time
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
STALE = "hao-" + "11111111" + "22222222"


def wait_output_timeout(args, machine=None):
    return 1, "", '{"error":{"code":"timeout"}}'


def wrapped(token):
    return "answer\n  HAO_DONE\n  " + token


class SettledScanCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        self.tmp.cleanup()

    def stub(self, status, read_text):
        calls = {"read": 0}

        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": status}}}), ""
            if args[:2] == ["pane", "wait-output"]:
                return wait_output_timeout(args, machine)
            if args[:2] == ["pane", "read"]:
                calls["read"] += 1
                return 0, json.dumps({"result": {"read": {
                    "text": read_text}}}), ""
            return 0, "{}", ""
        return fake, calls

    def run_wait(self, fake, timeout=5):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = hao.main(["wait", "w2:p9", TOKEN, "--timeout",
                           str(timeout), "--json"])
        data = None
        for line in out.getvalue().splitlines():
            if line.strip():
                data = json.loads(line)
        return rc, data, err.getvalue()


class TestSettledScan(SettledScanCase):
    def test_settled_wrapped_sentinel_found_within_short_timeout(self):
        fake, _ = self.stub("done", wrapped(TOKEN))
        start = time.time()
        rc, data, _ = self.run_wait(fake)
        elapsed = time.time() - start
        self.assertEqual(rc, 0, data)
        self.assertEqual(data["status"], "done")
        self.assertLess(elapsed, 5)

    def test_working_peer_gets_no_extra_pane_read(self):
        fake, calls = self.stub("working", wrapped(TOKEN))
        with mock.patch.object(hao, "run_herdr", side_effect=fake):
            rc = hao._wait_sentinel("w2:p9", SID, TOKEN, 0.01, None,
                                    False, False)
        self.assertEqual(rc, 4)
        self.assertEqual(calls["read"], 0)

    def test_settled_scan_rejects_stale_wrapped_sentinel(self):
        fake, _ = self.stub("done", wrapped(STALE))
        rc, data, _ = self.run_wait(fake, timeout=1)
        self.assertEqual(rc, 4, data)


if __name__ == "__main__":
    unittest.main()


class TestUnknownSettledScan(SettledScanCase):
    def test_unknown_shell_peer_scans_wrapped_sentinel(self):
        fake, calls = self.stub("unknown", wrapped(TOKEN))

        def no_agent(args, machine=None):
            if args[:2] == ["pane", "wait-output"]:
                return 1, "", '{"error":{"code":"timeout"}}'
            return fake(args, machine)
        import contextlib
        out = io.StringIO()
        with mock.patch.object(hao, "run_herdr", side_effect=no_agent), \
                mock.patch.object(hao.time, "sleep", return_value=None), \
                contextlib.redirect_stdout(out):
            rc = hao.main(["wait", "w2:p9", TOKEN, "--no-agent",
                           "--timeout", "5", "--json"])
        data = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual(rc, 0, data)
        self.assertGreaterEqual(calls["read"], 1)
