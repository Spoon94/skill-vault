"""Pure tests for dispatch_plan bundles and planning helpers."""
import os
import sys
import unittest
from dataclasses import FrozenInstanceError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "hao", "scripts"))
import dispatch_plan  # noqa: E402
import review  # noqa: E402


class TestDispatchPlan(unittest.TestCase):
    def test_bundle_defaults_and_mapping(self):
        req, ctx = dispatch_plan.bundle_ask_params()
        self.assertEqual(req.target, "")
        self.assertIsNone(req.text)
        self.assertFalse(req.wait)
        self.assertEqual(req.timeout, 1800)
        self.assertIsNone(ctx.classification)
        self.assertFalse(ctx.task)
        req2, ctx2 = dispatch_plan.bundle_ask_params(
            target="w1:p2", text="do it", wait=True, timeout=5,
            machine="lab", protect_result=True, classification="ordinary",
            card_fields=["a=b"], task=True, task_spec={"objective": "x"},
            rework_meta={"round": 2})
        self.assertEqual(req2.target, "w1:p2")
        self.assertEqual(req2.text, "do it")
        self.assertTrue(req2.wait)
        self.assertEqual(req2.timeout, 5)
        self.assertEqual(req2.machine, "lab")
        self.assertTrue(req2.protect_result)
        self.assertEqual(ctx2.classification, "ordinary")
        self.assertEqual(ctx2.card_fields, ["a=b"])
        self.assertTrue(ctx2.task)
        self.assertEqual(ctx2.task_spec, {"objective": "x"})
        self.assertEqual(ctx2.rework_meta, {"round": 2})
        with self.assertRaises(FrozenInstanceError):
            req2.target = "other"
        with self.assertRaises(TypeError):
            dispatch_plan.bundle_ask_params(unknown_key=1)

    def test_build_role_plan_pure(self):
        plan = dispatch_plan.build_role_plan(
            "  撰写公告文案 ", ["禁止发布"], {"copywriter": {}, "reviewer": {}},
            selected_role="copywriter", max_roles=2)
        self.assertEqual(plan["positive_text"], "撰写公告文案")
        self.assertEqual(plan["constraints"], ["禁止发布"])
        self.assertEqual(plan["selected_role"], "copywriter")
        self.assertEqual(plan["ordered_roles"], ["copywriter", "reviewer"])
        plan2 = dispatch_plan.build_role_plan(
            "x", None, ["a", "b"], selected_role="missing")
        self.assertIsNone(plan2["selected_role"])
        self.assertEqual(plan2["constraints"], [])

    def test_plan_route_categories_and_denials(self):
        self.assertEqual(
            dispatch_plan.plan_route({"caller_kind": "trusted_coordinator",
                                      "target_kind": "trusted_coordinator"}),
            {"allowed": True, "route_class": "trusted_to_trusted_free",
             "reason": "ok"})
        self.assertEqual(
            dispatch_plan.plan_route({"caller_kind": "trusted_coordinator",
                                      "target_kind": "untrusted"}),
            {"allowed": True, "route_class": "trusted_to_untrusted_default",
             "reason": "ok"})
        self.assertEqual(
            dispatch_plan.plan_route({"caller_kind": "untrusted",
                                      "target_kind": "untrusted"}),
            {"allowed": True, "route_class": "untrusted_to_untrusted",
             "reason": "ok"})
        self.assertEqual(
            dispatch_plan.plan_route({"caller_kind": "trusted_coordinator",
                                      "target_kind": "untrusted",
                                      "card": True}),
            {"allowed": True, "route_class": "coord_to_untrusted_card",
             "reason": "ok"})
        self.assertFalse(dispatch_plan.plan_route(
            {"caller_kind": "trusted_coordinator",
             "target_kind": "untrusted", "pull_state": "executor"})["allowed"])
        self.assertFalse(dispatch_plan.plan_route(
            {"caller_kind": "untrusted",
             "target_kind": "trusted_coordinator"})["allowed"])
        self.assertFalse(dispatch_plan.plan_route(None)["allowed"])


class TestRoleRecommendationPlanning(unittest.TestCase):
    def test_plan_role_ordering_and_constraints(self):
        plan = dispatch_plan.build_role_plan(
            "撰写运营公告和活动文案", ["禁止发布"], ["copywriter", "reviewer"],
            selected_role="copywriter")
        self.assertEqual(plan["positive_text"], "撰写运营公告和活动文案")
        self.assertEqual(plan["constraints"], ["禁止发布"])
        self.assertEqual(plan["ordered_roles"][0], "copywriter")
        self.assertEqual(plan["selected_role"], "copywriter")


class TestDecideRework(unittest.TestCase):
    def _snap(self, **kw):
        d = {"task_exists": True, "task_status": "consumed", "sid": "c" + "1" * 11,
             "latest_sid": "c" + "1" * 11, "state_round": 1,
             "state_review_state": "pending_review",
             "review_state": "pending_review", "rework_shortid": None,
             "round": 1}
        d.update(kw)
        return d

    def test_reject_replay_reconcile_and_reserve(self):
        d = review.decide_rework(self._snap(task_exists=True,
                                            task_status="running"),
                                 "d" * 64, None)
        self.assertEqual(d["action"], "reject")
        self.assertEqual(d["reason"], "review_not_ready")
        reserved = {"status": "reserved", "digest": "d" * 64}
        self.assertEqual(
            review.decide_rework(self._snap(), "d" * 64, reserved)["reason"],
            "rework_in_progress")
        pending = {"status": "pending_verification", "child_sid": "c" + "2" * 11,
                   "round": 2}
        d2 = review.decide_rework(self._snap(), "d" * 64, pending)
        self.assertEqual((d2["reason"], d2["child_sid"]),
                         ("rework_pending_verification", "c" + "2" * 11))
        completed = {"status": "completed", "child_sid": "c" + "3" * 11,
                     "round": 2}
        d3 = review.decide_rework(self._snap(), "d" * 64, completed)
        self.assertEqual(d3["action"], "reconcile")
        self.assertEqual(d3["child_sid"], "c" + "3" * 11)
        snap = self._snap(latest_sid="c" + "3" * 11, state_round=2,
                          state_review_state="rework_requested",
                          review_state="rework_requested",
                          rework_shortid="c" + "3" * 11)
        d4 = review.decide_rework(snap, "d" * 64, completed)
        self.assertEqual((d4["action"], d4["reason"]), ("replay", "already"))
        d5 = review.decide_rework(self._snap(), "d" * 64, {"status": "failed"})
        self.assertEqual((d5["action"], d5["round"]), ("reserve", 2))
        d6 = review.decide_rework(self._snap(latest_sid="c" + "4" * 11),
                                  "d" * 64, None)
        self.assertEqual(d6["reason"], "superseded_round")
        d7 = review.decide_rework(self._snap(review_state="accepted"),
                                  "d" * 64, None)
        self.assertEqual(d7["reason"], "review_already_decided")
        d8 = review.decide_rework(self._snap(), "d" * 64, None)
        self.assertEqual((d8["action"], d8["round"]), ("reserve", 2))


if __name__ == "__main__":
    unittest.main()
