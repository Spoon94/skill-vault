"""Wait budget exhaustion must report timeout and preserve the original task."""
import json
from pathlib import Path
import threading
import time
import unittest

import test_remote_peer as RP
import test_task_pull as pull


class WaitBudgetCase(unittest.TestCase):
    def setUp(self):
        self.f = RP.RemotePeerCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        pull.configure(self.f)
        self.spec = {
            "objective": "Reconcile synthetic rows",
            "constraints": ["Read only"],
            "scope": "A(1,1) B(2,1)",
            "deliverables": ["Differences"],
            "acceptance": ["All rows checked", "Net verified"],
        }

    def call(self, side, args, data=b"", expected=0):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        proc = pull.invoke(self.f, side, [*args, "--json"], data)
        self.assertEqual(proc.returncode, expected,
                         (args, proc.stdout, proc.stderr))
        lines = [ln for ln in proc.stdout.decode("utf-8").splitlines()
                 if ln.strip()]
        return json.loads(lines[-1]) if lines else {}

    def ask(self, expected=0):
        return self.call("o", ["ask", RP.R_PANE, "--task", "--machine", RP.M],
                         self.spec, expected=expected)

    def wait(self, sid, timeout, expected=0):
        return self.call(
            "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                  "--timeout", str(timeout)], b"", expected=expected)

    def stage(self, sid, summary=b"B -1, net -1"):
        return self.call(
            "r", ["done", sid, "--summary-stdin", "--share-result"], summary)

    def set_slow(self, op, delay):
        self.f.o_world["slow"] = {"op": op, "delay": delay}
        self.f.save_worlds()

    def prompt_count(self):
        log = Path(self.f.o_log)
        if not log.exists():
            return 0
        return len(log.read_text(encoding="utf-8").splitlines())

    def record(self, sid):
        return self.f.o_record(sid)

    def bytes_of(self, sid):
        return (Path(self.f.o_record_path(sid)).read_bytes(),
                Path(self.f.r_registry_path(sid)).read_bytes())

    def check_budget_timeout(self, op):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.set_slow(op, 2.3)
        result = self.wait(sid, 2, expected=4)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.prompt_count(), 1)
        return sid

    def test_t1_metadata_delay_exhausts_wait_budget(self):
        self.check_budget_timeout("metadata")

    def test_t2_layout_delay_exhausts_wait_budget(self):
        self.check_budget_timeout("layout")

    def test_t3_readback_delay_exhausts_wait_budget(self):
        self.check_budget_timeout("readback")

    def test_t4_recovery_single_claim_and_seat_kept_after_budget(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.set_slow("metadata", 2.3)
        self.wait(sid, 2, expected=4)
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.prompt_count(), 1)
        self.ask(expected=6)
        self.assertEqual(self.prompt_count(), 1)
        self.assertEqual(len(self.f.o_task_files()), 1)

        self.f.o_world.pop("slow", None)
        self.f.save_worlds()
        self.assertEqual(self.stage(sid)["status"], "ready")
        result = self.wait(sid, 10)
        self.assertEqual(result["summary"], "B -1, net -1")
        again = self.wait(sid, 10, expected=3)
        self.assertNotIn("summary", json.dumps(again))
        self.assertEqual(self.record(sid)["status"], "consumed")
        self.assertEqual(self.prompt_count(), 1)

    def test_t5_single_probe_budget_recovers_without_early_timeout(self):
        sid = self.ask()["shortid"]
        self.set_slow("metadata", 5.5)
        box = {}
        start = time.monotonic()

        def run_wait():
            box["proc"] = pull.invoke(
                self.f, "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                              "--timeout", "8", "--json"], b"")

        waiter = threading.Thread(target=run_wait)
        waiter.start()
        time.sleep(5.2)
        self.assertEqual(self.stage(sid)["status"], "ready")
        waiter.join(20)
        self.assertFalse(waiter.is_alive())
        proc = box["proc"]
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
        elapsed = time.monotonic() - start
        self.assertGreaterEqual(elapsed, 4.5)
        result = json.loads(
            [ln for ln in proc.stdout.decode("utf-8").splitlines()
             if ln.strip()][-1])
        self.assertEqual(result["summary"], "B -1, net -1")
        self.assertEqual(self.record(sid)["status"], "consumed")
        self.assertEqual(self.prompt_count(), 1)

    def test_t6_real_adapter_rejection_is_still_11(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.f.o_world["panes"][RP.M][pull.ADAPTER]["terminal_id"] = "changed"
        self.f.save_worlds()
        result = self.wait(sid, 2, expected=11)
        text = json.dumps(result)
        self.assertIn("E_CHANNEL_DENIED", text)
        self.assertNotIn("summary", text)
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.prompt_count(), 1)

    def test_t7_lost_register_response_is_still_8(self):
        self.f.o_world["fault"] = "lost"
        self.f.save_worlds()
        result = self.ask(expected=8)
        self.assertEqual(result.get("status"), "registration_unverified")
        files = self.f.o_task_files()
        self.assertEqual(len(files), 1)
        sid = files[0][:-5]
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.prompt_count(), 0)
        remote_files = [name for name in self.f.r_files()
                        if name.endswith(".json")]
        self.assertEqual(len(remote_files), 1)


if __name__ == "__main__":
    unittest.main()
