"""K4 status --tasks: five-state read-only task list for the coordinator."""
import hashlib
import json
import os
import unittest
from unittest import mock

import test_task_review as TR

ROW_KEYS = {
    "shortid", "root_sid", "parent_sid", "round", "card_id",
    "root_card_id", "target", "machine", "role", "task_state",
    "review_state", "next_step", "next_hint", "created_at", "expires_at",
}
STATUS_KEYS = {"pane_id", "label", "agent", "agent_status", "name",
               "role", "tier", "group", "tasks", "next", "processes",
               "waiters", "machine", "presence"}


class StatusTasksCase(unittest.TestCase):
    def setUp(self):
        self.h = TR._IssueBase("runTest")
        self.h.setUp()
        self.addCleanup(self.h.tearDown)

    def _json(self, out, err=""):
        lines = [ln for ln in (out or "").splitlines() if ln.strip()]
        self.assertTrue(lines, (out, err))
        return json.loads(lines[-1])

    def _hashes(self, root):
        out = {}
        for base, dirs, files in os.walk(root):
            dirs.sort()
            for name in sorted(files):
                p = os.path.join(base, name)
                with open(p, "rb") as fh:
                    out[os.path.relpath(p, root)] = hashlib.sha256(
                        fh.read()).hexdigest()
        return out

    def test_two_card_flow_readonly_refresh_and_claim(self):
        w = self.h.fresh()
        marker = "SUMMARY-SECRET-4412"
        spec_a = TR._copy_spec()
        a = self.h._ask_task(w, spec_a, target="w1:p2")
        sid_a = a["shortid"]
        self.h._done(w, sid_a, "w1:p2", marker)
        spec_b = TR._copy_spec({"objective": "second running task"})
        b = self.h._ask_task(w, spec_b, target="w1:p2")
        sid_b = b["shortid"]
        rc, out, err = self.h.run_env(
            w, ["status", "--tasks", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self._json(out, err)
        self.assertEqual(set(data), {"ok", "read_only", "tasks"})
        self.assertIs(data["ok"], True)
        self.assertIs(data["read_only"], True)
        by = {r.get("shortid"): r for r in data["tasks"]}
        self.assertEqual(set(by[sid_a]), ROW_KEYS)
        self.assertEqual(by[sid_a]["task_state"], "awaiting_claim")
        self.assertEqual(by[sid_a]["next_step"], "claim_result")
        self.assertEqual(by[sid_b]["task_state"], "running")
        self.assertEqual(by[sid_b]["next_step"], "wait_result")
        self.assertNotIn(marker, out + err)
        self.assertNotIn("receipt_ref", out + err)
        self.assertNotIn("task_spec", out + err)
        self.assertNotIn(spec_a["objective"], out + err)
        before = self._hashes(self.h.case.state)
        for _ in range(5):
            rc2, out2, err2 = self.h.run_env(
                w, ["status", "--tasks", "--json"], "w1:p1")
            self.assertEqual(rc2, 0, (out2, err2))
            self.assertEqual(json.loads(out2), data)
        self.assertEqual(self._hashes(self.h.case.state), before)
        self.h._wait(w, sid_a, target="w1:p2")
        rc3, out3, err3 = self.h.run_env(
            w, ["status", "--tasks", "--json"], "w1:p1")
        self.assertEqual(rc3, 0, (out3, err3))
        data3 = self._json(out3, err3)
        by3 = {r.get("shortid"): r for r in data3["tasks"]}
        self.assertEqual(by3[sid_a]["task_state"], "awaiting_review")
        self.assertEqual(by3[sid_a]["next_step"], "review_result")
        self.assertEqual(by3[sid_b]["task_state"], "running")
        rc_t, out_t, err_t = self.h.run_env(
            w, ["status", "--tasks"], "w1:p1")
        self.assertEqual(rc_t, 0, (out_t, err_t))
        self.assertIn(sid_b, out_t)
        self.assertIn("running", out_t)
        self.assertIn("next=wait_result", out_t)
        self.assertNotIn(marker, out_t + err_t)

    def test_rework_row_root_round_and_unknown(self):
        w = self.h.fresh()
        info = self.h._claim_payment(w)
        sid = info["sid"]
        rc, out, err = self.h._review(
            w, sid, "rework", "w1:p1", stdin_text=self.h._rework_json())
        self.assertEqual(rc, 0, (out, err))
        child = self._json(out, err).get("new_shortid")
        rc2, out2, err2 = self.h.run_env(
            w, ["status", "--tasks", "--json"], "w1:p1")
        self.assertEqual(rc2, 0, (out2, err2))
        rows = self._json(out2, err2)["tasks"]
        by = {r.get("shortid"): r for r in rows}
        self.assertNotIn(sid, by)
        self.assertIn(child, by)
        row = by[child]
        self.assertEqual(row["task_state"], "reworking")
        self.assertEqual(row["root_sid"], sid)
        self.assertEqual(row["parent_sid"], sid)
        self.assertEqual(row["round"], 2)
        self.assertEqual(row["next_step"], "wait_rework")
        path = self.h._task_path(child)
        rec = self.h._read_json(path, "child")
        rec["delivery_state"] = "registration_unverified"
        self.h._write_json_600(path, rec)
        rc3, out3, err3 = self.h.run_env(
            w, ["status", "--tasks", "--json"], "w1:p1")
        self.assertEqual(rc3, 0, (out3, err3))
        row3 = {r.get("shortid"): r for r in
                self._json(out3, err3)["tasks"]}.get(child)
        self.assertEqual(row3["task_state"], "unknown")
        self.assertEqual(row3["next_step"], "verify_original")

    def test_pull_ack_residue_keeps_awaiting_review(self):
        w = self.h.fresh()
        info = self.h._claim_payment(w)
        sid = info["sid"]
        path = self.h._task_path(sid)
        rec = self.h._read_json(path, "task")
        rec["pull_ack"] = {"ok": True}
        self.h._write_json_600(path, rec)
        rc, out, err = self.h.run_env(
            w, ["status", "--tasks", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        row = {r.get("shortid"): r for r in
               self._json(out, err)["tasks"]}.get(sid)
        self.assertEqual(row["task_state"], "awaiting_review")
        self.assertEqual(row["next_step"], "review_result")

    def test_auth_conflicts_and_default_status_keys(self):
        w = self.h.fresh()
        a = self.h._ask_task(w, TR._copy_spec(), target="w1:p2")
        sid = a["shortid"]
        rc_low, out_low, err_low = self.h.run_env(
            w, ["status", "--tasks", "--json"], "w1:p2")
        self.assertEqual(rc_low, 0, (out_low, err_low))
        low_rows = self._json(out_low, err_low).get("tasks", [])
        self.assertFalse([r for r in low_rows if r.get("shortid") == sid],
                         low_rows)
        with mock.patch.object(
                TR.hao, "_caller_actor",
                return_value={"kind": "trusted_coordinator",
                              "binding": "revoked", "pane": "w1:p1",
                              "grant_id": "g"}):
            rc_rev, out_rev, err_rev = self.h.run_env(
                w, ["status", "--tasks", "--json"], "w1:p1")
        self.assertEqual(rc_rev, 11, (out_rev, err_rev))
        for argv in (["status", "w1:p2", "--tasks", "--json"],
                     ["status", "--tasks", "--show-trust", "--json"]):
            rc_c, out_c, err_c = self.h.run_env(w, argv, "w1:p1")
            self.assertEqual(rc_c, 2, (argv, out_c, err_c))
        w2 = self.h.fresh()
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.h.case.state}):
            TR.led_mod.Ledger().write_running(
                "c123456789ab", target="w1:p2", token="hao-" + "1" * 16)
        rc_d, out_d, err_d = self.h.run_env(
            w2, ["status", "w1:p2"], "w1:p1")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.assertEqual(set(json.loads(out_d)), STATUS_KEYS)


if __name__ == "__main__":
    unittest.main()
