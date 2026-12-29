"""E1 round-3 guards: commit deadline, adapter proofs/locks, remote rework gate."""
import fcntl
import io
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

import test_adapter_lifecycle as AL
import test_remote_peer as RP
import test_task_pull as TP
import test_wait_budget as WB
from test_pull_lifecycle import PullCase


class ClaimCommitDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.wb = WB.WaitBudgetCase("runTest")
        self.wb.setUp()
        self.addCleanup(self.wb.doCleanups)

    def _done_task(self):
        sid_a, _sid_b = self.wb.imported_then_running()
        self.assertEqual(self.wb.record(sid_a)["status"], "done")
        return sid_a

    def test_review_root_lock_past_deadline_returns4_unconsumed_then_recovers(self):
        sid = self._done_task()
        rec = self.wb.record(sid)
        root_sid = rec.get("root_sid") or sid
        led = RP.hao._load_module("hao_ledger", "ledger.py")
        state_dir = self.wb.f.o_state
        led.review_ensure_dirs(state_dir, root_sid)
        lock_path = os.path.join(
            led.review_root_dir(state_dir, root_sid), "root.lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        os.chmod(lock_path, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        started = time.monotonic()
        try:
            result = self.wb.wait(sid, 2, expected=4)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        elapsed = time.monotonic() - started
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.wb.record(sid)["status"], "done")
        self.assertLess(elapsed, 6.0)
        recovered = self.wb.wait(sid, 10)
        self.assertEqual(recovered.get("summary"), "B -1, net -1")
        again = self.wb.wait(sid, 10, expected=3)
        self.assertNotIn("summary", json.dumps(again))


class _ClaimedPullCase(unittest.TestCase):
    def setUp(self):
        self.f = PullCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.spec = {
            "objective": "Reconcile synthetic rows",
            "constraints": ["Read only"],
            "scope": "A(1,1) B(2,1)",
            "deliverables": ["Differences"],
            "acceptance": ["All rows checked", "Net verified"],
        }

    def ask(self):
        rc, out, err = self.f.run_side(
            "o", ["ask", RP.R_PANE, json.dumps(self.spec), "--task",
                  "--machine", RP.M, "--json"])
        self.assertEqual(rc, 0, (rc, out, err))
        return self.f.last_json(out, err)["shortid"]

    def stage(self, sid, summary="Net -1 only"):
        rc, out, err = self.f.r_done(sid, summary)
        self.assertEqual(rc, 0, (rc, out, err))


class DelayedSnapshotCommitTests(_ClaimedPullCase):
    def test_delayed_snapshot_read_returns4_unreplaced_then_recovers(self):
        sid_a = self.ask()
        self.stage(sid_a)
        _sid_b = self.ask()
        self.assertEqual(self.f.o_record(sid_a)["status"], "done")
        rec_path = Path(self.f.o_record_path(sid_a))
        before_bytes = rec_path.read_bytes()
        before_mtime = os.lstat(rec_path).st_mtime_ns
        led = RP.hao._load_module("hao_ledger", "ledger.py")
        orig = led._review_claim_snapshot_binding

        def slow_snapshot(*a, **k):
            out = orig(*a, **k)
            time.sleep(2.5)
            return out

        started = time.monotonic()
        with mock.patch.object(led, "_review_claim_snapshot_binding",
                               side_effect=slow_snapshot):
            rc, out, err = self.f.o_wait(sid_a, timeout=2)
        elapsed = time.monotonic() - started
        self.assertEqual(rc, 4, (rc, out, err))
        self.assertNotIn("Net -1 only", out + err)
        self.assertEqual(self.f.o_record(sid_a)["status"], "done")
        self.assertEqual(rec_path.read_bytes(), before_bytes)
        self.assertEqual(os.lstat(rec_path).st_mtime_ns, before_mtime)
        self.assertLess(elapsed, 6.0)
        rc2, out2, err2 = self.f.o_wait(sid_a, timeout=10)
        self.assertEqual(rc2, 0, (rc2, out2, err2))
        payload = self.f.last_json(out2, err2)
        self.assertEqual(payload.get("summary"), "Net -1 only")
        self.assertEqual(self.f.o_record(sid_a)["status"], "consumed")
        rc3, out3, err3 = self.f.o_wait(sid_a, timeout=10)
        self.assertEqual(rc3, 3, (rc3, out3, err3))
        self.assertNotIn("Net -1 only", out3 + err3)


if __name__ == "__main__":
    unittest.main()
