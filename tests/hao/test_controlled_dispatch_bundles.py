"""R2-C: controlled dispatch bundles, resolved dispatch, and validation."""
import inspect
import json
import unittest
from unittest import mock

import test_issue43_default_and_cross_tier as T43

hao = T43.hao
PLAN = hao._load_module("dispatch_plan", "dispatch_plan.py")


class TestBundleContractAndCommandBehavior(T43.Issue43Case):
    def test_fixed_parent_command_behavior_green(self):
        w = self.seed_into_state()
        rc, out, err = self.run_env(
            w, ["ask", "w1:p3", "fixed behavior check", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        recs = self.controlled_records()
        self.assertTrue(any(
            r.get("target_pane") == "w1:p3" or r.get("target") == "w1:p3"
            for r in recs), (recs, out))
        prompts = [p for p in w.prompt_calls() if p[1] == "w1:p3"]
        self.assertTrue(prompts)

    def test_bundle_contract_and_thin_shells_removed(self):
        self.assertTrue(hasattr(PLAN, "ResolvedDispatch"))
        fields = tuple(PLAN.ResolvedDispatch.__dataclass_fields__)
        self.assertEqual(fields, ("pane", "label", "workspace", "role",
                                  "tier", "caller", "route_class"))
        self.assertTrue(PLAN.ResolvedDispatch.__dataclass_params__.frozen)
        self.assertEqual(
            tuple(inspect.signature(hao._dispatch_controlled_task).parameters),
            ("req", "card", "resolved"))
        self.assertEqual(
            tuple(inspect.signature(hao._dispatch_remote_trusted_peer).parameters),
            ("req", "card", "resolved"))
        self.assertFalse(hasattr(hao, "_dispatch_trusted_peer_controlled"))
        self.assertFalse(hasattr(hao, "_dispatch_cross_tier_controlled"))

    def test_cmd_ask_signature_unchanged(self):
        self.assertEqual(
            tuple(inspect.signature(hao.cmd_ask).parameters),
            ("target", "text", "wait", "mode", "wake", "timeout", "machine",
             "strict_ledger", "text_only", "max_lines", "classification",
             "as_human", "intent", "ref", "card", "card_fields",
             "card_stdin", "thread", "feedback", "task", "task_spec",
             "task_explicit", "rework_meta", "protect_result",
             "_preflight_evidence"))

    def _capture(self, argv, caller="w1:p1"):
        w = self.seed_into_state()
        captured = []
        orig = hao._dispatch_controlled_task

        def wrapper(*args, **kwargs):
            captured.append((args, kwargs))
            return orig(*args, **kwargs)

        with mock.patch.object(hao, "_dispatch_controlled_task",
                               side_effect=wrapper):
            rc, out, err = self.run_env(w, argv, caller)
        self.assertEqual(rc, 0, (out, err))
        return captured

    def test_explicit_task_passes_effective_three_bundles(self):
        raw = json.dumps({
            "objective": "Bundle objective",
            "deliverables": ["Return OK"],
            "acceptance": ["OK"],
            "constraints": ["Read only"],
        }, ensure_ascii=False)
        argv = ["ask", "w1:p3", raw, "--task", "--json"]
        captured = self._capture(argv)
        self.assertEqual(len(captured), 1)
        args, kwargs = captured[0]
        self.assertEqual(kwargs, {})
        self.assertEqual(len(args), 3, args)
        req, card, resolved = args
        self.assertIsInstance(req, PLAN.DispatchRequest)
        self.assertIsInstance(card, PLAN.CardContext)
        self.assertIsInstance(resolved, PLAN.ResolvedDispatch)
        self.assertEqual(req.target, "w1:p3")
        self.assertEqual(req.text, "Bundle objective")
        self.assertFalse(req.wait)
        self.assertFalse(req.text_only)
        self.assertEqual(card.task_spec["objective"], "Bundle objective")
        self.assertEqual(card.task_spec["constraints"], ["Read only"])
        self.assertTrue(card.task_explicit)
        self.assertIsInstance(card.task_spec, dict)
        self.assertEqual(resolved.pane, "w1:p3")
        self.assertEqual(resolved.route_class, "trusted_to_trusted_free")
        self.assertEqual(resolved.role, "reviewer")
        self.assertEqual(resolved.tier, "high")
        self.assertIsInstance(resolved.caller, dict)
        self.assertIn("kind", resolved.caller)
        self.assertEqual(argv[2], raw)

    def test_private_result_flag_reaches_card_bundle(self):
        raw = json.dumps({
            "objective": "Private objective",
            "deliverables": ["Return OK"],
            "acceptance": ["OK"],
        }, ensure_ascii=False)
        captured = self._capture(
            ["ask", "w1:p3", raw, "--task", "--protect-result", "--json"])
        args, _kwargs = captured[0]
        req, card, _resolved = args
        self.assertTrue(req.protect_result)
        self.assertEqual(card.rework_meta,
                         {"result_policy": "private"})
        self.assertEqual(card.task_spec["objective"], "Private objective")

    def test_auto_json_text_and_ordinary_capture(self):
        raw = json.dumps({
            "objective": "Auto JSON objective",
            "deliverables": ["Return OK"],
            "acceptance": ["OK"],
        }, ensure_ascii=False)
        captured = self._capture(["ask", "w1:p3", raw, "--json"])
        args, _kwargs = captured[0]
        req, card, _resolved = args
        self.assertEqual(req.text, "Auto JSON objective")
        self.assertEqual(card.task_spec["objective"], "Auto JSON objective")
        self.assertFalse(card.task_explicit)

    def test_remote_peer_receives_same_three_bundles(self):
        req, card = PLAN.bundle_ask_params(
            target="w1:p2", text="task", machine="lab", timeout=5,
            max_lines=40, task_spec={"objective": "x"})
        resolved = PLAN.ResolvedDispatch(
            pane="w1:p2", label="hao-raven-analyst-#trusted",
            workspace=None, role="analyst", tier="mid",
            caller={"kind": "trusted_coordinator", "binding": "active",
                    "pane": "w1:p1", "grant_id": "a" * 32},
            route_class="trusted_to_trusted_free")
        calls = []
        with mock.patch.object(hao, "_dispatch_remote_trusted_peer",
                               side_effect=lambda *a, **k: calls.append((a, k)) or 0):
            rc = hao._dispatch_controlled_task(req, card, resolved)
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(kwargs, {})
        self.assertEqual(args, (req, card, resolved))


if __name__ == "__main__":
    unittest.main()
