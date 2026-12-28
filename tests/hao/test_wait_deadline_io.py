"""K4 wait budget propagation and unified WaitBudget policy tests."""
import json
import time
import unittest
from unittest import mock

import test_remote_peer as RP
import test_wait_budget as WB


class WaitDeadlineIOCase(unittest.TestCase):
    def setUp(self):
        self.wb = WB.WaitBudgetCase("runTest")
        self.wb.setUp()
        self.addCleanup(self.wb.doCleanups)

    def test_timeout2_metadata_8s_bounded_returns4_and_recovers(self):
        sid = self.wb.ask()["shortid"]
        before = self.wb.bytes_of(sid)
        self.wb.set_slow("metadata", 8.0)
        start = time.monotonic()
        result = self.wb.wait_long_outer(sid, 2, expected=4)
        elapsed = time.monotonic() - start
        self.assertLessEqual(elapsed, 4.5, elapsed)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.wb.bytes_of(sid), before)
        self.assertEqual(self.wb.record(sid)["status"], "running")
        self.assertEqual(self.wb.prompt_count(), 1)
        self.wb.f.o_world.pop("slow", None)
        self.wb.f.save_worlds()
        self.assertEqual(self.wb.stage(sid)["status"], "ready")
        recovered = self.wb.wait(sid, 15)
        self.assertEqual(recovered.get("summary"), "B -1, net -1")
        again = self.wb.wait(sid, 5, expected=3)
        self.assertNotIn("summary", json.dumps(again))
        self.assertEqual(self.wb.record(sid)["status"], "consumed")

    def test_wait_budget_policy_class_shared_three_paths(self):
        mod = RP.hao._load_module("hao_waiting", "waiting.py")
        cls = getattr(mod, "WaitBudget", None)
        self.assertIsNotNone(cls)
        class FakeTime:
            def __init__(self):
                self.v = 100.0
            def time(self):
                return self.v
            def sleep(self, s):
                self.v += s
        tm = FakeTime()
        b = cls(102.0, tm)
        self.assertLessEqual(b.probe_timeout(True), 2.0)
        self.assertIsNotNone(b.probe_timeout(False))
        b2 = cls(100.5, tm)
        self.assertIsNone(b2.probe_timeout(False))
        state = {"budget_count": 0}
        b3 = cls(200.0, tm)
        self.assertIsNone(b3.handle_exhausted(
            state, True, lambda rc, msg: rc, tm.sleep))
        self.assertEqual(state["budget_count"], 1)
        self.assertEqual(tm.v, 100.5)

    def test_budget_contextvar_expired_prevents_popen_and_resets(self):
        ctxvar = getattr(RP.hao, "_WAIT_BUDGET_END", None)
        exc = getattr(RP.hao, "_WaitBudgetExpired", None)
        self.assertIsNotNone(ctxvar)
        self.assertIsNotNone(exc)
        self.assertIsNone(ctxvar.get())
        tok = ctxvar.set(time.monotonic() - 1.0)
        try:
            real_run = getattr(RP.hao, "_TEST_REAL_RUN_HERDR",
                               RP.hao.run_herdr)
            with mock.patch.object(RP.hao.subprocess, "Popen",
                                   side_effect=AssertionError("no popen")):
                with self.assertRaises(exc):
                    real_run(["pane", "get", "w2:p9"])
        finally:
            ctxvar.reset(tok)
        self.assertIsNone(ctxvar.get())

    def test_timeout0_unresponsive_returns_8_without_context_budget(self):
        sid_a, sid_b = self.wb.imported_then_running()
        self.wb.f.o_world["hang_readback"] = True
        self.wb.f.save_worlds()
        result = self.wb.wait(sid_a, 0, expected=8)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.wb.record(sid_a)["status"], "done")


if __name__ == "__main__":
    unittest.main()
