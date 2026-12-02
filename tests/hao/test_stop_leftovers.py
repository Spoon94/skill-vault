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
PROCS = [
    {"pid": 101, "ppid": 1, "pgid": 101, "elapsed_s": 10, "command": "/bin/zsh"},
    {"pid": 102, "ppid": 101, "pgid": 101, "elapsed_s": 9, "command": "claude"},
    {"pid": 103, "ppid": 102, "pgid": 101, "elapsed_s": 8, "command": "sh -c sleep 60"},
    {"pid": 104, "ppid": 103, "pgid": 101, "elapsed_s": 7, "command": "sleep 60"},
    # a leftover wait the agent started in its background; it polls ANOTHER
    # pane, which is why the on-pane rule must not look at the target
    {"pid": 200, "ppid": 102, "pgid": 200, "elapsed_s": 20,
     "command": "python3 /x/scripts/hao wait w2:pCF --token aabbccddeeff"},
    {"pid": 201, "ppid": 200, "pgid": 200, "elapsed_s": 20,
     "command": "herdr pane wait-output w2:pCF --regex HAO_DONE"},
]


class StopCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()
        hao._JSON_OUTPUT = False

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        hao._JSON_OUTPUT = False
        self.tmp.cleanup()

    def stop(self, status="idle", procs=None, **kwargs):
        procs = PROCS if procs is None else procs
        def herdr(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent": "claude", "agent_status": status}}}), ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{}}}', ""
            if args[:2] == ["agent", "send-keys"]:
                return 0, "{}", ""
            return 0, "{}", ""
        hao._JSON_OUTPUT = True
        out = io.StringIO()
        with mock.patch.object(hao, "run_herdr", side_effect=herdr), \
                mock.patch.object(hao, "pane_processes", return_value=procs), \
                mock.patch.object(hao, "pane_waiters", return_value=[]), \
                mock.patch.object(hao, "os", wraps=hao.os) as real_os, \
                contextlib.redirect_stdout(out):
            real_os.kill.side_effect = lambda pid, sig: None
            rc = hao.cmd_stop("w2:p9", **kwargs)
        hao._JSON_OUTPUT = False
        data = json.loads(out.getvalue()) if out.getvalue() else None
        return rc, data, real_os.kill


class TestStopLeftovers(StopCase):
    def test_dry_run_lists_but_does_not_signal(self):
        rc, data, kill = self.stop(dry_run=True, waits=True, orphans=True)
        self.assertEqual(rc, 0)
        self.assertTrue(data["dry_run"])
        self.assertEqual({p["pid"] for p in data["leftovers"]}, {103, 104, 200, 201})
        self.assertEqual(sorted(data["would_end"]), [103, 104, 200, 201])
        self.assertTrue(all(p["will_end"] for p in data["leftovers"]))
        kill.assert_not_called()

    def test_orphans_dry_run_marks_only_the_shell_tree(self):
        rc, data, kill = self.stop(dry_run=True, orphans=True)
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(data["would_end"]), [103, 104])
        marks = {p["pid"]: p["will_end"] for p in data["leftovers"]}
        self.assertEqual(marks, {103: True, 104: True, 200: False, 201: False})
        kill.assert_not_called()

    def test_waits_cancels_records_and_kills_waiter(self):
        Ledger().write_running(SID, target="w2:p9")
        rc, data, kill = self.stop(waits=True)
        self.assertEqual(rc, 0)
        self.assertEqual(Ledger().get(SID)["status"], "cancelled")
        self.assertEqual(kill.call_args_list[0][0][0], 200)


    def test_waits_cancels_the_task_the_leftover_wait_was_waiting_on(self):
        # the leftover wait runs on w2:p9 but polls w2:pCF; its --token names
        # the record that must be cancelled, not records targeting w2:p9
        Ledger().write_running("aabbccddeeff", target="w2:pCF")
        rc, data, kill = self.stop(waits=True)
        self.assertEqual(rc, 0)
        self.assertEqual(Ledger().get("aabbccddeeff")["status"], "cancelled")
        killed = [c[0][0] for c in kill.call_args_list]
        self.assertIn(200, killed)
        self.assertIn(201, killed)

    def test_orphans_kills_shell_tree_only(self):
        rc, data, kill = self.stop(orphans=True)
        self.assertEqual(rc, 0)
        killed = [c[0][0] for c in kill.call_args_list]
        self.assertIn(103, killed)
        self.assertIn(104, killed)
        self.assertNotIn(101, killed)
        self.assertNotIn(102, killed)

    def test_orphans_without_agent_refuses(self):
        procs = [p for p in PROCS if p["pid"] != 102]
        rc, _, _ = self.stop(orphans=True, procs=procs)
        self.assertEqual(rc, 6)
        self.assertIn("cannot identify the agent process", hao._ERROR_DETAIL)

    def test_plain_stop_lists_leftovers_without_killing(self):
        rc, data, kill = self.stop(status="idle")
        self.assertEqual(rc, 0)
        self.assertEqual({p["pid"] for p in data["leftovers"]}, {103, 104, 200, 201})
        kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
