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
from ledger import Ledger, pane_result_path  # noqa: E402

TOKEN = "hao-" + "aabbccdd" + "eeff0011"
SID = TOKEN[4:16]
PANE = "w2:p9"
OTHER_TOKEN = "hao-" + "11223344" + "55667788"
OTHER_SID = OTHER_TOKEN[4:16]
TIMEOUT_JSON = '{"error":{"code":"timeout"}}'


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class PaneStub:
    """run_herdr double: one pane, counted reads, optional status script."""

    def __init__(self, clock, status="idle", visible="", deep="",
                 revision=100, bump_on_deep=0, seq=1, statuses=None):
        self.clock = clock
        self.status = status
        self.statuses = list(statuses) if statuses else None
        self.visible = visible
        self.deep = deep
        self.revision = revision
        self.bump_on_deep = bump_on_deep
        self.seq = seq
        self.calls = {"visible": 0, "deep": 0, "pane_get": 0,
                      "wait_output": 0, "agent_wait": 0}

    def _status(self):
        if self.statuses:
            if len(self.statuses) > 1:
                return self.statuses.pop(0)
            return self.statuses[0]
        return self.status

    def __call__(self, args, machine=None):
        if args[:2] == ["agent", "get"]:
            return 0, json.dumps({"result": {"agent": {
                "agent_status": self._status(),
                "state_change_seq": self.seq}}}), ""
        if args[:2] == ["agent", "wait"]:
            self.calls["agent_wait"] += 1
            self.clock.t += 2
            return 1, "", TIMEOUT_JSON
        if args[:2] == ["pane", "get"]:
            self.calls["pane_get"] += 1
            return 0, json.dumps({"result": {"pane": {
                "revision": self.revision}}}), ""
        if args[:2] == ["pane", "wait-output"]:
            self.calls["wait_output"] += 1
            return 1, "", TIMEOUT_JSON
        if args[:2] == ["pane", "read"]:
            source = args[args.index("--source") + 1] if "--source" in args else ""
            if source == "visible":
                self.calls["visible"] += 1
                text = self.visible
            else:
                self.calls["deep"] += 1
                self.revision += self.bump_on_deep
                text = self.deep
            return 0, json.dumps({"result": {"read": {"text": text}}}), ""
        return 0, "{}", ""


class ScrollDeadwaitCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()
        self.old_warned = hao._LEDGER_WARNED
        hao._LEDGER_WARNED = False
        hao._ERROR_DETAIL = None
        hao._WAIT_DIAG = None
        hao._WAIT_MISSING_DONE = False

    def tearDown(self):
        self.env.stop()
        hao._LEDGER_WARNED = self.old_warned
        hao._ERROR_DETAIL = None
        hao._WAIT_DIAG = None
        hao._WAIT_MISSING_DONE = False
        self.tmp.cleanup()

    def seed_record(self, sid=SID, token=TOKEN, **fields):
        Ledger().write_running(sid, token=token, target=PANE, **fields)

    def run_wait(self, stub, timeout, mode="sentinel", no_agent=False):
        clock = stub.clock
        start = clock.t
        with mock.patch.object(hao, "run_herdr", side_effect=stub), \
                mock.patch.object(hao, "FAST_PATH_SECONDS", 30), \
                mock.patch.object(hao.time, "time", clock.time), \
                mock.patch.object(hao.time, "sleep", clock.sleep):
            if mode == "file":
                rc = hao.cmd_wait(PANE, TOKEN, timeout, mode="file")
            else:
                rc = hao.cmd_wait(PANE, TOKEN, timeout, mode=mode,
                                  no_agent=no_agent)
        return rc, clock.t - start


class TestScrollGate(ScrollDeadwaitCase):
    def test_steady_idle_deep_scan_runs_once_for_file_and_sentinel(self):
        for mode in ("file", "sentinel"):
            with self.subTest(mode=mode):
                self.seed_record()
                clock = FakeClock()
                stub = PaneStub(clock, status="idle")
                rc, _elapsed = self.run_wait(stub, timeout=10, mode=mode)
                self.assertEqual(rc, 4)
                self.assertEqual(stub.calls["deep"], 1)

    def test_deep_read_revision_bump_is_absorbed_by_note_read(self):
        clock = FakeClock()
        stub = PaneStub(clock, status="idle", bump_on_deep=4)
        gate = hao._ReadGate(PANE)
        with mock.patch.object(hao, "run_herdr", side_effect=stub), \
                mock.patch.object(hao.time, "time", clock.time), \
                mock.patch.object(hao.time, "sleep", clock.sleep):
            self.assertTrue(gate.allow("idle", 1))
            self.assertTrue(gate.allow_deep_scan(1))
            stub.revision = 104  # the --lines 200 page-back bump
            gate.note_read("idle", 1, deep=True)
            self.assertFalse(gate.allow("idle", 1))

    def test_visible_hit_never_runs_deep_scan_including_confirm(self):
        self.seed_record()
        clock = FakeClock()
        stub = PaneStub(clock, status="idle",
                        visible="HAO_DONE " + TOKEN)
        result, _elapsed = self.run_wait(stub, timeout=10)
        self.assertIsInstance(result, dict)
        self.assertEqual(result["status"], "done")
        self.assertEqual(stub.calls["deep"], 0)
        self.assertGreaterEqual(stub.calls["visible"], 2)  # scan + confirm

    def test_deep_only_sentinel_is_confirmed_and_completes(self):
        self.seed_record()
        clock = FakeClock()
        stub = PaneStub(clock, status="idle", visible="",
                        deep="HAO_DONE " + TOKEN)
        result, _elapsed = self.run_wait(stub, timeout=10)
        self.assertIsInstance(result, dict)
        self.assertEqual(result["status"], "done")
        self.assertEqual(stub.calls["visible"], 2)  # scan + confirm
        self.assertEqual(stub.calls["deep"], 2)  # scan + confirm


class TestDeadLedger(ScrollDeadwaitCase):
    def test_missing_record_idle_exits_3_only_after_ten_seconds(self):
        clock = FakeClock()
        stub = PaneStub(clock, status="idle")
        rc, elapsed = self.run_wait(stub, timeout=5)
        self.assertEqual(rc, 4)
        self.assertLess(elapsed, 10)

        for mode in ("sentinel", "file"):
            with self.subTest(mode=mode):
                clock = FakeClock()
                stub = PaneStub(clock, status="idle")
                rc, elapsed = self.run_wait(stub, timeout=3600, mode=mode)
                self.assertEqual(rc, 3)
                self.assertGreaterEqual(
                    elapsed, hao.MISSING_RECORD_GRACE_SECONDS)
                self.assertLess(
                    elapsed, hao.MISSING_RECORD_GRACE_SECONDS + 3)
                self.assertIn("not found in a healthy ledger",
                              hao._ERROR_DETAIL or "")

    def test_missing_record_with_newer_running_exits_10_and_keeps_new_result(
            self):
        for mode in ("sentinel", "file"):
            with self.subTest(mode=mode):
                self.seed_record(sid=OTHER_SID, token=OTHER_TOKEN)
                result_path = pane_result_path(PANE)
                with open(result_path, "w") as f:
                    f.write("newer task result")
                clock = FakeClock()
                stub = PaneStub(clock, status="idle")
                rc, elapsed = self.run_wait(stub, timeout=3600, mode=mode)
                self.assertEqual(rc, 10)
                self.assertLess(elapsed, 3)
                self.assertIn("superseded by a newer running task",
                              hao._ERROR_DETAIL or "")
                self.assertTrue(os.path.isfile(result_path))
                self.assertIsNotNone(Ledger().get(OTHER_SID))


class TestDegradedLedger(ScrollDeadwaitCase):
    def _run_degraded(self, stub):
        with mock.patch.object(hao, "run_herdr", side_effect=stub), \
                mock.patch.object(hao.time, "sleep", stub.clock.sleep), \
                mock.patch.object(hao.time, "time", stub.clock.time):
            return hao.cmd_wait(PANE, TOKEN, 5, mode="sentinel")

    def test_r9_2_degraded_ledger_still_completes_from_pane(self):
        clock = FakeClock()
        stub = PaneStub(clock, status="idle",
                        visible="HAO_DONE " + TOKEN)
        with mock.patch.object(Ledger, "get", side_effect=OSError("perm")):
            result = self._run_degraded(stub)
        self.assertIsInstance(result, dict)
        self.assertEqual(result["status"], "done")

        if os.geteuid() == 0:
            self.skipTest("chmod 000 is not enforced for root")
        os.makedirs(self.state)
        os.chmod(self.state, 0)
        try:
            clock = FakeClock()
            stub = PaneStub(clock, status="idle",
                            visible="HAO_DONE " + TOKEN)
            result = self._run_degraded(stub)
        finally:
            os.chmod(self.state, 0o700)
        self.assertIsInstance(result, dict)
        self.assertEqual(result["status"], "done")


class TestShortIdle(ScrollDeadwaitCase):
    def test_short_idle_window_does_not_trigger_exit_3(self):
        clock = FakeClock()
        stub = PaneStub(
            clock, statuses=["working", "working", "working",
                             "idle", "idle", "idle", "working"])
        rc, _elapsed = self.run_wait(stub, timeout=15)
        self.assertEqual(rc, 4)


class TestNoAgent(ScrollDeadwaitCase):
    def test_no_agent_shell_pane_is_not_killed_by_missing_record_fast_fail(
            self):
        clock = FakeClock()
        stub = PaneStub(clock, status="unknown")
        rc, _elapsed = self.run_wait(stub, timeout=12, no_agent=True)
        self.assertEqual(rc, 4)


if __name__ == "__main__":
    unittest.main()
