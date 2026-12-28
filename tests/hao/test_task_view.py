"""Pure tests for task_view five-state rows and rendering."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "hao", "scripts"))
import task_view  # noqa: E402


def rec(sid, **kw):
    d = {"shortid": sid, "status": "running", "target": "w1:p2",
         "role": "developer", "created": 100.0, "expires_at": 9999999999.0,
         "card_id": "card-" + sid}
    d.update(kw)
    return d


class TestTaskView(unittest.TestCase):
    def test_unknown_and_filters(self):
        now = 1000.0
        rows = task_view.collect_task_rows([
            rec("c00000000001", delivery="pending"),
            rec("c00000000002", delivery_state="registration_unverified"),
            rec("c00000000003", status="cancelled"),
        ], {}, now=now)
        self.assertEqual([r["shortid"] for r in rows], ["c00000000001",
                                                        "c00000000002"])
        self.assertTrue(all(r["task_state"] == "unknown" and
                            r["next_step"] == "verify_original"
                            for r in rows))

    def test_awaiting_claim_review_and_pull_ack(self):
        now = 1000.0
        records = [
            rec("c00000000011", status="done"),
            rec("c00000000012", status="consumed", pull_ack={"ok": True}),
            rec("c00000000013", status="consumed"),
            rec("c00000000014", status="done", expires_at=500.0),
        ]
        infos = {"c00000000012": {"review": {
            "review_state": "pending_review", "card_id": "card-c00000000012"}}}
        rows = task_view.collect_task_rows(records, infos, now=now)
        by = {r["shortid"]: r for r in rows}
        self.assertEqual(set(by), {"c00000000011", "c00000000012"})
        self.assertEqual(by["c00000000011"]["task_state"], "awaiting_claim")
        self.assertEqual(by["c00000000012"]["task_state"], "awaiting_review")
        self.assertEqual(by["c00000000012"]["next_step"], "review_result")
        self.assertEqual(by["c00000000012"]["review_state"],
                         "pending_review")
        for row in rows:
            self.assertEqual(set(row), set(task_view.ROW_KEYS))

    def test_reworking_child_root_and_parent_suppression(self):
        now = 1000.0
        parent = rec("c00000000021", status="consumed")
        child = rec("c00000000022", status="running", round=2,
                    parent_sid="c00000000021", root_sid="c00000000021",
                    created=101.0)
        infos = {"c00000000021": {
            "review": {"review_state": "rework_requested"},
            "state": {"review_state": "rework_requested"}}}
        rows = task_view.collect_task_rows([parent, child], infos, now=now)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["shortid"], "c00000000022")
        self.assertEqual(row["root_sid"], "c00000000021")
        self.assertEqual(row["parent_sid"], "c00000000021")
        self.assertEqual(row["round"], 2)
        self.assertEqual(row["task_state"], "reworking")
        self.assertEqual(row["next_step"], "wait_rework")

    def test_plain_running_and_root_rework_unknown(self):
        now = 1000.0
        rows = task_view.collect_task_rows([
            rec("c00000000031"),
            rec("c00000000032", status="running", created=101.0),
        ], {}, now=now)
        self.assertEqual([r["task_state"] for r in rows],
                         ["running", "running"])
        root = rec("c00000000033", status="consumed")
        infos = {"c00000000033": {
            "review": {"review_state": "rework_requested"},
            "state": {"review_state": "rework_requested"}}}
        rows2 = task_view.collect_task_rows([root], infos, now=now)
        self.assertEqual(len(rows2), 1)
        self.assertEqual(rows2[0]["task_state"], "unknown")
        self.assertEqual(rows2[0]["next_step"], "verify_original")

    def test_render_json_text_and_summary(self):
        rows = task_view.collect_task_rows([rec("c00000000041")], {},
                                           now=999.0)
        payload = task_view.render_task_list_json(rows)
        self.assertEqual(set(payload), {"ok", "read_only", "tasks"})
        self.assertIs(payload["ok"], True)
        text = task_view.render_task_list_text(rows)
        self.assertEqual(
            text,
            "c00000000041  running  r1  root=c00000000041  "
            "target=w1:p2  next=wait_result\n")
        self.assertEqual(task_view.render_task_list_text([]),
                         "no active tasks\n")
        self.assertEqual(task_view.summarize_review_states(
            {"a": "pending_review", "b": "accepted", "c": "pending_review"}),
            {"pending_review": 2, "accepted": 1})


if __name__ == "__main__":
    unittest.main()
