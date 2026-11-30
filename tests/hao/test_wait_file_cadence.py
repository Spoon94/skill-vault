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

SID = "aabbccddeeff"
TOKEN = "hao-" + SID + "0000"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class TestFileCadence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _run(self, status, timeout, clock):
        calls = []

        def fake(args, machine=None):
            calls.append(list(args))
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": status}}}), ""
            if args[:2] == ["agent", "wait"]:
                clock.t += 2
                return 1, "", '{"error":{"code":"timeout"}}'
            return 0, "{}", ""
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                mock.patch.object(hao.time, "time", clock.time), \
                mock.patch.object(hao.time, "sleep", clock.sleep):
            rc = hao._wait_file("w2:p9", SID, TOKEN, timeout, None)
        return rc, calls

    def test_working_waits_on_agent_state_instead_of_sleeping(self):
        clock = Clock()
        rc, calls = self._run("working", 10, clock)
        self.assertEqual(rc, 4)
        gets = [c for c in calls if c[:2] == ["agent", "get"]]
        waits = [c for c in calls if c[:2] == ["agent", "wait"]]
        self.assertLessEqual(len(gets), 6, calls)
        self.assertTrue(waits, calls)
        self.assertIn("2000", waits[0])

    def test_done_with_stable_file_returns_within_three_seconds(self):
        rp = os.path.join(self.state, SID, "result.md")
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        with open(rp, "w") as f:
            f.write("body")
        Ledger().write_running(SID, result_path=rp)
        clock = Clock()
        rc, _ = self._run("done", 10, clock)
        self.assertEqual(rc["status"], "done")
        self.assertLessEqual(clock.t - 1000, 3)


if __name__ == "__main__":
    unittest.main()
