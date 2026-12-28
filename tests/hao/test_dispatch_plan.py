"""Pure tests for dispatch_plan bundles and planning helpers."""
import os
import sys
import unittest
from dataclasses import FrozenInstanceError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "hao", "scripts"))
import dispatch_plan  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
