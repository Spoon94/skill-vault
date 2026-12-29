"""Issue #52 round 3 characterization baseline (must stay green)."""
import hashlib
import json
import os
import unittest
from unittest import mock

import test_task_review as _TR


class TestRound3Characterization(_TR._IssueBase):
    STATUS_KEYS = {"pane_id", "label", "agent", "agent_status", "name",
                   "role", "tier", "group", "tasks", "next", "processes",
                   "waiters", "machine", "presence"}

    def test_ordinary_status_14_keys_and_review_summary(self):
        w = self.fresh()
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.case.state}):
            _TR.led_mod.Ledger().write_running(
                "c123456789ab", target="w1:p2", token="hao-" + "1" * 16)
        rc, out, err = self.run_env(w, ["status", "w1:p2"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out)
        self.assertEqual(set(data), self.STATUS_KEYS)
        w = self.fresh()
        info = self._claim_payment(w)
        rc2, out2, err2 = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc2, 0, (out2, err2))
        st = self._json_one(out2, err2)
        self.assertGreaterEqual(st["review"].get("pending_review", 0), 1)
        self.assertIs(info["wait"].get("ok"), True)
        self.assertEqual(info["wait"].get("status"), "done")
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", info["sid"], "--timeout", "1", "--json"],
            "w1:p1")
        self.assertEqual(rc_w, 3, (out_w, err_w))
        self.assertEqual(self._json_one(out_w, err_w),
                         {"ok": False, "error": "task not found", "exit": 3})

    def test_build_prompt_hash(self):
        h = _TR.hao
        with mock.patch.object(h, "hao_command", return_value="FIXED_HAO_CMD"):
            prompt = h.build_prompt(
                "fixed task", "hao-" + "a" * 16, result_path=None,
                text_only=False, tier="mid", max_lines=None, role="developer")
        self.assertEqual(
            hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "a5d998d7181e550eae3d5d48dd821d72854a44ba8b6d33a13f2dc088a7e0c3c0")


if __name__ == "__main__":
    unittest.main()
