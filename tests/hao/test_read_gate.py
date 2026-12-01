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

TOKEN = "hao-" + "aabbccdd" + "eeff0011"
SID = TOKEN[4:16]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class ReadGateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()
        self.clock = Clock()
        Ledger().write_running(SID, token=TOKEN, target="w2:p9")

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        self.tmp.cleanup()

    def run_wait(self, status, timeout, revisions=None, mode="sentinel"):
        calls = {"read": 0, "wait_output": 0, "get_rev": 0}
        revisions = revisions or {}
        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": status, "state_change_seq": 1}}}), ""
            if args[:2] == ["agent", "wait"]:
                self.clock.t += 2
                return 1, "", '{"error":{"code":"timeout"}}'
            if args[:2] == ["pane", "get"]:
                calls["get_rev"] += 1
                if revisions.get("fail"):
                    return 1, "", "no"
                return 0, json.dumps({"result": {"pane": {
                    "revision": revisions.get("value", 1) + (
                        calls["get_rev"] if revisions.get("animate") else 0)}}}), ""
            if args[:2] == ["pane", "wait-output"]:
                calls["wait_output"] += 1
                return 1, "", '{"error":{"code":"timeout"}}'
            if args[:2] == ["pane", "read"]:
                calls["read"] += 1
                return 0, '{"result":{"read":{"text":""}}}', ""
            return 0, "{}", ""
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                mock.patch.object(hao.time, "time", self.clock.time), \
                mock.patch.object(hao.time, "sleep", self.clock.sleep):
            rc = hao.cmd_wait("w2:p9", TOKEN, timeout, mode=mode)
        return rc, calls


class TestReadGate(ReadGateCase):
    def test_unit_busy_and_state_change(self):
        g = hao._ReadGate()
        with mock.patch.object(hao, "_pane_quiet", return_value=True), \
                mock.patch.object(hao.time, "time", self.clock.time):
            self.assertFalse(g.allow("working", 1, None))
            self.assertTrue(g.allow("done", 1, None))
            g.note_read("done", 1)
            self.assertFalse(g.allow("done", 1, None))
            self.assertTrue(g.allow("done", 2, None))
        self.assertFalse(g.allow("blocked", 2, None))

    def test_working_peer_is_never_read(self):
        rc, calls = self.run_wait("working", 20)
        self.assertEqual(rc, 4)
        self.assertEqual(calls["read"], 0)
        self.assertEqual(calls["wait_output"], 0)

    def test_animating_settled_pane_is_not_read(self):
        rc, calls = self.run_wait("done", 10, revisions={"animate": True})
        self.assertEqual(rc, 4)
        self.assertEqual(calls["read"], 0)
        self.assertEqual(calls["wait_output"], 0)

    def test_missing_revision_allows_reads(self):
        rc, calls = self.run_wait("done", 6, revisions={"fail": True})
        self.assertEqual(rc, 4)
        self.assertGreaterEqual(calls["wait_output"], 1)

    def test_lifecycle_working_is_never_read(self):
        rc, calls = self.run_wait("working", 10, mode="lifecycle")
        self.assertEqual(rc, 4)
        self.assertEqual(calls["read"], 0)
        self.assertEqual(calls["wait_output"], 0)


if __name__ == "__main__":
    unittest.main()
