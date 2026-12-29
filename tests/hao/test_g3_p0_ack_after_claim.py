"""G3 P0: post-claim ACK timeout must never drop the one-time result body."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_remote_peer as RP
from test_pull_lifecycle import PullCase


class PostClaimAckCase(unittest.TestCase):
    def setUp(self):
        self.spec = {
            "objective": "Reconcile synthetic rows",
            "constraints": ["Read only"],
            "scope": "A(1,1) B(2,1)",
            "deliverables": ["Differences"],
            "acceptance": ["All rows checked", "Net verified"],
        }
        self.f = PullCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)

    def ask(self):
        rc, out, err = self.f.run_side(
            "o", ["ask", RP.R_PANE, json.dumps(self.spec), "--task",
                  "--machine", RP.M, "--json"])
        self.assertEqual(rc, 0, (rc, out, err))
        return json.loads(out.strip().splitlines()[-1])["shortid"]

    def stage(self, sid, summary="Net -1 only"):
        rc, out, err = self.f.r_done(sid, summary)
        self.assertEqual(rc, 0, (rc, out, err))

    def _run_post_claim_ack_failure(self, mode):
        sid = self.ask()
        self.stage(sid)
        original = self.f._fake
        state = {"armed": True}

        def fake(which, args, machine=None):
            if (which == "o" and state["armed"]
                    and self.f.o_record(sid).get("status") == "consumed"):
                state["armed"] = False
                if mode == "slow":
                    time.sleep(0.2)
                    raise RP.hao._WaitBudgetExpired()
                if mode == "timeout":
                    return 8, "", "herdr command timed out after 5s: pane get"
                raise RP.hao._WaitBudgetExpired()
            return original(which, args, machine)

        self.f._fake = fake
        try:
            rc, out, err = self.f.o_wait(sid, timeout=10)
        finally:
            self.f._fake = original
        self.assertEqual(rc, 0, (rc, out, err))
        payload = self.f.last_json(out, err)
        self.assertEqual(payload.get("summary"), "Net -1 only")
        self.assertEqual(out.count("Net -1 only"), 1)
        self.assertNotIn("Net -1 only", err)
        rec = self.f.o_record(sid)
        self.assertEqual(rec.get("status"), "consumed")
        self.assertIn("pull_ack", rec)
        self.assertNotIn("summary", rec)
        other = str(Path(self.f.tmp.name) / "other")
        rc2, out2, err2 = self.f.o_wait(
            sid, timeout=10, extra_env={"HAO_STATE_DIR": other})
        self.assertEqual(rc2, 3, (rc2, out2, err2))
        self.assertNotIn("Net -1 only", out2 + err2)
        rec2 = self.f.o_record(sid)
        self.assertNotIn("pull_ack", rec2)
        remote = json.loads(
            Path(self.f.r_registry_path(sid)).read_text())
        self.assertEqual(remote.get("status"), "acked")
        self.assertNotIn("summary", remote)

    def test_post_claim_ack_budget_expired_returns_body_once(self):
        self._run_post_claim_ack_failure("expired")

    def test_post_claim_ack_timeout_returns_body_once(self):
        self._run_post_claim_ack_failure("timeout")

    def test_post_claim_ack_slow_returns_body_once(self):
        self._run_post_claim_ack_failure("slow")

    def test_post_claim_slow_occupancy_release_returns_body_once(self):
        sid = self.ask()
        self.stage(sid)
        self.ask()
        self.assertEqual(self.f.o_record(sid).get("status"), "done")
        lock_path = (Path(self.f.o_domain) / "receipt-occupancy"
                     / ".occupancy.lock")
        self.assertTrue(lock_path.exists(), lock_path)
        timeout = 2
        started = time.monotonic()
        holder = {}
        orig_prepare = RP.hao._prepare_claim_review
        orig_promote = RP.hao._promote_claim_review
        holder_code = (
            "import fcntl, os, sys, time\n"
            "fd = os.open(sys.argv[1], os.O_RDWR)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n"
            "print('LOCKED', flush=True)\n"
            "time.sleep(float(sys.argv[2]))\n"
            "fcntl.flock(fd, fcntl.LOCK_UN)\n"
            "os.close(fd)\n")

        def slow_prepare(*a, **k):
            out = orig_prepare(*a, **k)
            target = started + timeout - 0.35
            left = target - time.monotonic()
            if left > 0:
                time.sleep(left)
            return out

        def promote_with_holder(*a, **k):
            out = orig_promote(*a, **k)
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", holder_code,
                 str(lock_path), "1.4"],
                stdout=subprocess.PIPE, text=True)
            holder["proc"] = proc
            line = proc.stdout.readline().strip()
            self.assertEqual(line, "LOCKED")
            time.sleep(0.6)
            return out

        try:
            with mock.patch.object(RP.hao, "_prepare_claim_review",
                                   side_effect=slow_prepare), \
                    mock.patch.object(RP.hao, "_promote_claim_review",
                                      side_effect=promote_with_holder):
                rc, out, err = self.f.o_wait(sid, timeout=timeout)
        finally:
            proc = holder.get("proc")
            if proc is not None:
                proc.wait(timeout=5)
                if proc.stdout is not None:
                    proc.stdout.close()
        self.assertEqual(rc, 0, (out, err))
        payload = self.f.last_json(out, err)
        self.assertEqual(payload.get("summary"), "Net -1 only")
        self.assertEqual(out.count("Net -1 only"), 1)
        self.assertNotIn("Net -1 only", err)
        self.assertEqual(self.f.o_record(sid).get("status"), "consumed")
        rc2, out2, err2 = self.f.o_wait(sid, timeout=10)
        self.assertEqual(rc2, 3, (rc2, out2, err2))
        self.assertNotIn("Net -1 only", out2 + err2)

    def test_wait_restores_paused_alarm_after_claim(self):
        sid = self.ask()
        self.stage(sid)
        saved_handler = signal.getsignal(signal.SIGALRM)
        saved_timer = signal.getitimer(signal.ITIMER_REAL)
        try:
            with mock.patch.object(
                    RP.hao, "_disarm_wait_alarm", side_effect=lambda old: None):
                rc, out, err = self.f.o_wait(sid, timeout=10)
            remaining, _interval = signal.getitimer(signal.ITIMER_REAL)
        finally:
            signal.setitimer(signal.ITIMER_REAL, saved_timer[0],
                             saved_timer[1])
            signal.signal(signal.SIGALRM, saved_handler)
        self.assertEqual(rc, 0, (out, err))
        self.assertGreater(remaining, 1.0)
        self.assertLessEqual(remaining, 12.0)
        sid2 = self.ask()
        rc2, out2, err2 = self.f.o_wait(sid2, timeout=1)
        self.assertEqual(rc2, 4, (out2, err2))


if __name__ == "__main__":
    unittest.main()
