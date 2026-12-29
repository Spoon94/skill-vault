"""Pure tests for dispatch_plan bundles and planning helpers."""
import os
import sys
import types
import unittest
from dataclasses import FrozenInstanceError
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.realpath(os.path.join(HERE, "..", "..", "hao", "scripts"))
sys.path.insert(0, SCRIPTS)
import boundary  # noqa: E402
import dispatch_plan  # noqa: E402
import names  # noqa: E402
import review  # noqa: E402

_loader = SourceFileLoader("hao_dispatch_plan_test",
                           os.path.join(SCRIPTS, "hao"))
hao = types.ModuleType("hao_dispatch_plan_test")
_loader.exec_module(hao)
PLAN_KEYS = {"positive_text", "constraints", "ordered", "matched", "roles",
             "selected_role", "role_priority", "selected_group"}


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

    def test_build_role_plan_contract_before_refactor_scenarios(self):
        plan = dispatch_plan.build_role_plan("审查 PR", None, names)
        self.assertEqual(set(plan), PLAN_KEYS)
        self.assertEqual(plan["positive_text"], "审查 PR")
        self.assertEqual(plan["constraints"], [])
        self.assertTrue(plan["matched"])
        self.assertEqual(plan["ordered"][0][0], "Verification & Review")
        self.assertEqual(plan["ordered"][0][1], 2)
        self.assertEqual(plan["ordered"][0][2], ["审查"])
        self.assertEqual([r["role"] for r in plan["roles"]], ["reviewer"])
        self.assertEqual(plan["selected_role"], "reviewer")
        self.assertEqual(plan["role_priority"].get("reviewer"), 3)
        self.assertEqual(plan["selected_group"], "Design Review")
        ordered_scores = [row[1] for row in plan["ordered"]]
        self.assertEqual(ordered_scores, sorted(ordered_scores, reverse=True))
        self.assertTrue(all(len(row[2]) == len(set(row[2]))
                            for row in plan["ordered"]))

    def test_build_role_plan_explicit_constraints_cap_and_negation(self):
        plan = dispatch_plan.build_role_plan(
            "撰写运营公告和活动文案，禁止发布", "copywriter", names)
        self.assertEqual(plan["positive_text"], "撰写运营公告和活动文案")
        self.assertEqual(plan["constraints"], ["禁止发布"])
        self.assertEqual(plan["selected_role"], "copywriter")
        self.assertEqual(plan["roles"][0]["role"], "copywriter")
        self.assertLessEqual(len(plan["roles"]), 4)
        self.assertEqual(plan["role_priority"].get("copywriter"), 3)
        injected = dispatch_plan.build_role_plan(
            "审查 PR", "copywriter", names)
        self.assertEqual(injected["selected_role"], "copywriter")
        self.assertEqual(injected["roles"][0]["role"], "copywriter")
        self.assertEqual(injected["roles"][0]["matched_by"],
                         ["explicit_role"])
        neg = dispatch_plan.build_role_plan("禁止发布，不得上线", None, names)
        self.assertEqual(neg["positive_text"], "")
        self.assertEqual(neg["constraints"], ["禁止发布", "不得上线"])
        self.assertFalse(neg["matched"])
        self.assertEqual(neg["roles"], [])
        self.assertIsNone(neg["selected_role"])
        self.assertIsNone(neg["selected_group"])
        self.assertEqual(neg["role_priority"], {})
        missing = dispatch_plan.build_role_plan("审查 PR", "missing", names)
        self.assertEqual(missing["selected_role"], "reviewer")

    def test_old_plan_route_removed_and_boundary_route_matrix(self):
        self.assertFalse(hasattr(dispatch_plan, "plan_route"))
        self.assertFalse(hasattr(dispatch_plan, "_TRUSTED_CALLER"))
        self.assertFalse(hasattr(dispatch_plan, "_ALLOWED_ROUTES"))
        cases = [
            ({"kind": "trusted_coordinator"},
             {"kind": "trusted_coordinator"}, "ask", {},
             True, "trusted_to_trusted_free"),
            ({"kind": "trusted_coordinator"},
             {"kind": "untrusted"}, "ask", {},
             True, "trusted_to_untrusted_default"),
            ({"kind": "untrusted"},
             {"kind": "untrusted"}, "ask", {},
             True, "untrusted_to_untrusted"),
            ({"kind": "trusted_coordinator"},
             {"kind": "untrusted"}, "ask",
             {"classification": "ordinary", "card": {}, "enhanced": True},
             True, "coord_to_untrusted_card"),
            ({"kind": "untrusted"},
             {"kind": "trusted_coordinator"}, "ask", {},
             False, "denied"),
            ({}, {}, "ask", {}, False, "denied"),
        ]
        for caller, target, cmd, kw, allowed, route in cases:
            with self.subTest(caller=caller, target=target, kw=kw):
                got = boundary.decide_route(caller, target, cmd, **kw)
                self.assertIs(got["allowed"], allowed)
                self.assertEqual(got["route_class"], route)


class TestRoleRecommendationPlanning(unittest.TestCase):
    def test_cmd_suggest_calls_build_role_plan_once_and_uses_result(self):
        calls = []
        real = dispatch_plan.build_role_plan

        def wrapped(*a, **k):
            calls.append((a, k))
            return real(*a, **k)
        with mock.patch.object(dispatch_plan, "build_role_plan",
                               side_effect=wrapped):
            out = hao.cmd_suggest("审查 PR", True, live_names=[],
                                  label_roles=[])
        self.assertEqual(len(calls), 1)
        self.assertEqual(out["group"], "Verification & Review")
        self.assertEqual([r["role"] for r in out["roles"]], ["reviewer"])
        stub_plan = {
            "positive_text": "stub task",
            "constraints": ["stub-constraint"],
            "ordered": [("Verification & Review", 7, ["stub"]),
                        ("Planning & Orchestration", 1, [])],
            "matched": True,
            "roles": [{"role": "copywriter", "tier": "low",
                       "group": "Support", "duty": "d", "forbid": "f",
                       "deliverable": "Injected Deliverable",
                       "matched_by": ["stub"]}],
            "selected_role": "copywriter",
            "role_priority": {"copywriter": 3},
            "selected_group": "Support",
        }
        with mock.patch.object(dispatch_plan, "build_role_plan",
                               return_value=stub_plan) as patched:
            out2 = hao.cmd_suggest("审查 PR", True, live_names=["hawk"],
                                   label_roles=[], role="developer",
                                   task_card=True)
        patched.assert_called_once()
        self.assertEqual(out2["group"], "Verification & Review")
        self.assertEqual(out2["reason"], "keywords matched 7")
        self.assertEqual(out2["matched_keywords"], ["stub"])
        self.assertEqual([r["role"] for r in out2["roles"]], ["copywriter"])
        self.assertEqual(out2["roles"][0]["deliverable"],
                         "Injected Deliverable")
        self.assertEqual(out2["task_card"]["objective"], "stub task")
        self.assertEqual(out2["task_card"]["deliverables"],
                         ["Injected Deliverable"])
        self.assertEqual(out2["task_card"]["constraints"], ["stub-constraint"])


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
