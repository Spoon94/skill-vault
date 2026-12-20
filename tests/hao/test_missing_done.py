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

SID = "aabbccddeeff"


class MissingDoneCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()
        Ledger().write_running(SID, target="w2:p9")

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        hao._JSON_OUTPUT = False
        self.tmp.cleanup()

    def status(self, status):
        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": status}}}), ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{"pane_id":"w2:p9"}}}', ""
            return 0, "{}", ""
        out = io.StringIO()
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                contextlib.redirect_stdout(out):
            rc = hao.cmd_status("w2:p9")
        return rc, json.loads(out.getvalue()), out.getvalue()


class TestStatusMissingDone(MissingDoneCase):
    def test_settled_peer_flags_running_task_and_next(self):
        rc, data, _ = self.status("done")
        item = data["tasks"]["running"][0]
        self.assertEqual(rc, 0)
        self.assertTrue(item["suspected_missing_done"])
        self.assertTrue(data["next"].endswith("herdr pane read w2:p9"))

    def test_working_peer_has_no_flag_or_next(self):
        _, data, _ = self.status("working")
        item = data["tasks"]["running"][0]
        self.assertFalse(item["suspected_missing_done"])
        self.assertNotIn("next", data)

    def test_text_mode_prints_actionable_line(self):
        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, '{"result":{"agent":{"agent_status":"done"}}}', ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{"pane_id":"w2:p9"}}}', ""
            return 0, "{}", ""
        out = io.StringIO()
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                contextlib.redirect_stdout(out):
            rc = hao.cmd_status("w2:p9", text_mode=True)
        self.assertEqual(rc, 0)
        self.assertIn("may have missed the completion signal", out.getvalue())
        self.assertIn("herdr pane read w2:p9", out.getvalue())


class TestWaitMissingDone(MissingDoneCase):
    def test_timeout_flag_only_after_working_then_settled(self):
        self.assertTrue(hao._wait_timeout(True, "done", 5, True))
        self.assertTrue(hao._WAIT_MISSING_DONE)
        hao._wait_timeout(True, "working", 5, True)
        self.assertFalse(hao._WAIT_MISSING_DONE)

    def test_wait_json_carries_flag(self):
        def fake(*args, **kwargs):
            hao._WAIT_MISSING_DONE = True
            return 4
        out = io.StringIO()
        with mock.patch.object(hao, "_wait_sentinel", side_effect=fake), \
                contextlib.redirect_stdout(out):
            rc = hao.main(["wait", "w2:p9", SID, "--timeout", "5", "--json"])
        data = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual(rc, 4)
        self.assertTrue(data["suspected_missing_done"])

    def test_always_working_has_no_flag(self):
        with mock.patch.object(hao, "_wait_sentinel", return_value=4), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            rc = hao.main(["wait", "w2:p9", SID, "--timeout", "5", "--json"])
        data = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual(rc, 4)
        self.assertNotIn("suspected_missing_done", data)


if __name__ == "__main__":
    unittest.main()
