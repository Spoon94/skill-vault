"""F1: guard result variables stay bound when the prompt seam raises."""
import json
import os
import unittest
from unittest import mock

import test_pr49_ssh_unknown_r2 as R2
import test_pr49_ssh_unknown_delivery as U
import test_task_review as TR


class LocalControlledGuardExceptionTests(TR._IssueBase):
    def test_prompt_exception_is_unknown_pending_not_unbound(self):
        for name, exc in (("runtime", RuntimeError("prompt boom")),
                          ("oserror", OSError("prompt io boom"))):
            with self.subTest(name=name):
                w = self.fresh()
                try:
                    with mock.patch.object(
                            TR.hao, "_send_agent_prompt", side_effect=exc):
                        rc, out, err = self.run_env(
                            w, ["ask", "w1:p2", "ordinary task text",
                                "--json"], "w1:p1")
                except Exception as raised:
                    self.fail(f"ask raised {type(raised).__name__}: {raised}")
                self.assertEqual(rc, 8, (out, err))
                data = self._json_one(out, err)
                self.assertIs(data.get("ok"), False, data)
                self.assertEqual(data.get("status"), "pending_verification")
                self.assertEqual(data.get("delivery_state"),
                                 "pending_verification")
                self.assertEqual(data.get("task_status"), "running")
                sid = data.get("shortid")
                self.assertRegex(sid or "", r"^[0-9a-f]{12}$")
                rec = self._read_json(self._task_path(sid), "task record")
                self.assertEqual(rec.get("status"), "running")
                self.assertTrue(os.path.lexists(self._occ_path("w1:p2")),
                                "occupancy must remain for unknown delivery")


class RemoteTrustedPeerGuardExceptionTests(unittest.TestCase):
    def setUp(self):
        self.case = R2.PR49SSHUnknownR2Case("runTest")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def test_prompt_exception_is_unknown_pending_not_unbound(self):
        for name, exc in (("runtime", RuntimeError("prompt boom")),
                          ("oserror", OSError("prompt io boom"))):
            with self.subTest(name=name):
                self.case.u.reset_round()
                t = self.case.rf.state_dir("f1-" + name)
                try:
                    with mock.patch.object(
                            U.hao, "_send_agent_prompt", side_effect=exc):
                        rc, out, err = self.case.run_ask_raw(
                            t, "ordinary remote task", extra=("--json",),
                            machine=R2.M)
                except Exception as raised:
                    self.fail(f"ask raised {type(raised).__name__}: {raised}")
                self.assertEqual(rc, 8, (out, err))
                data = self.case.single_json_payload(out, err)
                self.assertIs(data.get("ok"), False, data)
                self.assertEqual(data.get("status"), "pending_verification")
                self.assertEqual(data.get("delivery_state"),
                                 "pending_verification")
                self.assertEqual(data.get("task_status"), "running")
                sid = data.get("shortid")
                self.assertRegex(sid or "", r"^[0-9a-f]{12}$")
                self.case.u.assert_pending_record(t, sid)
                self.assertTrue(os.path.lexists(self.case.rf.occ_path()),
                                "occupancy must remain for unknown delivery")


if __name__ == "__main__":
    unittest.main()
