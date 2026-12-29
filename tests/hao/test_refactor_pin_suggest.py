"""PR1-R pin: suggest CLI and _NamespaceCtx real behavior before refactor."""
import contextlib
import io
import json
import os
import sys
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "..", "hao")
_loader = SourceFileLoader("hao_pin_suggest", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao_pin_suggest")
_loader.exec_module(hao)

GOLDEN = {
    'review_pr': '{"group": "Verification & Review", "reason": "keywords matched 2", "candidates": ["hawk", "lens", "prism"], "matched": true, "matched_keywords": ["审查"], "roles": [{"role": "reviewer", "tier": "mid", "group": "Design Review", "duty": "Initial review and code review", "forbid": "Never edit code yourself or pass untested changes", "deliverable": "Code review findings categorized by blocking severity", "matched_by": ["审查", "pr"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": false, "suggested_roles": [], "candidates": [], "separation": "distinct_pane"}}',
    'explicit_hit': '{"group": "Planning & Orchestration", "reason": "keywords matched 0", "candidates": ["atlas", "north", "lumen"], "matched": false, "matched_keywords": [], "roles": [{"role": "copywriter", "tier": "low", "group": "Support", "duty": "Write product marketing copy, taglines, and channel variants", "forbid": "Never publish copy or fabricate unverified product claims", "deliverable": "Channel-ready copy drafts and claims needing fact verification", "matched_by": ["文案", "活动文案"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "no domain keywords matched; showing general fallback candidates", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": true, "suggested_roles": ["reviewer", "auditor"], "candidates": [], "separation": "distinct_pane"}}',
    'explicit_miss': '{"group": "Verification & Review", "reason": "keywords matched 2", "candidates": ["hawk", "lens", "prism"], "matched": true, "matched_keywords": ["审查"], "roles": [{"role": "developer", "tier": "low", "group": "Implementation", "duty": "Implement features", "forbid": "Never change files outside the task card or merge branches yourself", "deliverable": "Scoped feature implementation and passing unit tests", "matched_by": ["explicit_role"]}, {"role": "reviewer", "tier": "mid", "group": "Design Review", "duty": "Initial review and code review", "forbid": "Never edit code yourself or pass untested changes", "deliverable": "Code review findings categorized by blocking severity", "matched_by": ["审查", "pr"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": true, "suggested_roles": ["reviewer", "auditor"], "candidates": [], "separation": "distinct_pane"}}',
    'tie_zero': '{"group": "Planning & Orchestration", "reason": "keywords matched 0", "candidates": ["atlas", "north", "lumen"], "matched": false, "matched_keywords": [], "roles": [], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "no domain keywords matched; showing general fallback candidates", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": true, "suggested_roles": ["reviewer", "auditor"], "candidates": [], "separation": "distinct_pane"}}',
    'negation': '{"group": "Planning & Orchestration", "reason": "keywords matched 0", "candidates": ["atlas", "north", "lumen"], "matched": false, "matched_keywords": [], "roles": [], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "no domain keywords matched; showing general fallback candidates", "constraints": ["禁止发布", "不得上线"], "reuse_candidates": [], "review_recommendation": {"required": true, "suggested_roles": ["reviewer", "auditor"], "candidates": [], "separation": "distinct_pane"}}',
    'page': '{"group": "Verification & Review", "reason": "keywords matched 2", "candidates": ["prism"], "matched": true, "matched_keywords": ["审查"], "roles": [{"role": "reviewer", "tier": "mid", "group": "Design Review", "duty": "Initial review and code review", "forbid": "Never edit code yourself or pass untested changes", "deliverable": "Code review findings categorized by blocking severity", "matched_by": ["审查", "pr"]}], "alternatives": [], "available_count": 50, "offset": 2, "has_more": true, "exhausted": false, "note": "", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": false, "suggested_roles": [], "candidates": [], "separation": "distinct_pane"}}',
    'page_exhausted': '{"group": "Verification & Review", "reason": "keywords matched 2", "candidates": [], "matched": true, "matched_keywords": ["审查"], "roles": [{"role": "reviewer", "tier": "mid", "group": "Design Review", "duty": "Initial review and code review", "forbid": "Never edit code yourself or pass untested changes", "deliverable": "Code review findings categorized by blocking severity", "matched_by": ["审查", "pr"]}], "alternatives": [], "available_count": 50, "offset": 99, "has_more": false, "exhausted": true, "note": "no available names remain in this group at the requested offset; pass --offset 0, try an alternative domain, or free occupied names", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": false, "suggested_roles": [], "candidates": [], "separation": "distinct_pane"}}',
    'task_card': '{"group": "Verification & Review", "reason": "keywords matched 2", "candidates": ["hawk", "lens", "prism"], "matched": true, "matched_keywords": ["审查"], "roles": [{"role": "reviewer", "tier": "mid", "group": "Design Review", "duty": "Initial review and code review", "forbid": "Never edit code yourself or pass untested changes", "deliverable": "Code review findings categorized by blocking severity", "matched_by": ["审查", "pr"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": false, "suggested_roles": [], "candidates": [], "separation": "distinct_pane"}, "task_card": {"objective": "审查 PR", "deliverables": ["Code review findings categorized by blocking severity"], "acceptance": ["Deliverables cover the stated objective and acceptance scope", "Results are verified by an independent reviewer pane"], "constraints": []}}',
    'trusted_off': '{"group": "Planning & Orchestration", "reason": "keywords matched 0", "candidates": ["atlas", "north", "lumen"], "matched": false, "matched_keywords": [], "roles": [{"role": "copywriter", "tier": "low", "group": "Support", "duty": "Write product marketing copy, taglines, and channel variants", "forbid": "Never publish copy or fabricate unverified product claims", "deliverable": "Channel-ready copy drafts and claims needing fact verification", "matched_by": ["文案", "活动文案"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "no domain keywords matched; showing general fallback candidates", "constraints": [], "reuse_candidates": [{"pane_id": "w1:p2", "name": "reed", "role": "copywriter", "group": "Support", "tier": "low", "machine": null, "agent_status": "idle", "trust_marker": null, "match_reason": "exact_role"}, {"pane_id": "w1:p1", "name": "ruth", "role": "copywriter", "group": "Support", "tier": "low", "machine": null, "agent_status": "idle", "trust_marker": "trusted", "match_reason": "exact_role"}], "review_recommendation": {"required": true, "suggested_roles": ["reviewer", "auditor"], "candidates": [], "separation": "distinct_pane"}}',
    'trusted_on': '{"group": "Planning & Orchestration", "reason": "keywords matched 0", "candidates": ["atlas", "north", "lumen"], "matched": false, "matched_keywords": [], "roles": [{"role": "copywriter", "tier": "low", "group": "Support", "duty": "Write product marketing copy, taglines, and channel variants", "forbid": "Never publish copy or fabricate unverified product claims", "deliverable": "Channel-ready copy drafts and claims needing fact verification", "matched_by": ["文案", "活动文案"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "no domain keywords matched; showing general fallback candidates", "constraints": [], "reuse_candidates": [{"pane_id": "w1:p1", "name": "ruth", "role": "copywriter", "group": "Support", "tier": "low", "machine": null, "agent_status": "idle", "trust_marker": "trusted", "match_reason": "exact_role"}], "review_recommendation": {"required": true, "suggested_roles": ["reviewer", "auditor"], "candidates": [], "separation": "distinct_pane"}}',
}

KEY_ORDER = ["group", "reason", "candidates", "matched", "matched_keywords",
             "roles", "alternatives", "available_count", "offset",
             "has_more", "exhausted", "note", "constraints",
             "reuse_candidates", "review_recommendation"]

CLI_GOLDEN = [
    (['suggest', '审查 PR', '--live-names', '--live-labels', '--json'], 0, '{"group": "Verification & Review", "reason": "keywords matched 2", "candidates": ["hawk", "lens", "prism"], "matched": true, "matched_keywords": ["审查"], "roles": [{"role": "reviewer", "tier": "mid", "group": "Design Review", "duty": "Initial review and code review", "forbid": "Never edit code yourself or pass untested changes", "deliverable": "Code review findings categorized by blocking severity", "matched_by": ["审查", "pr"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": false, "suggested_roles": [], "candidates": [], "separation": "distinct_pane"}}\n', ''),
    (['suggest', '审查 PR', '--live-names', '--live-labels'], 0, 'Verification & Review: hawk, lens, prism\n', ''),
    (['suggest', 'x', '--live-names', '--live-labels', '--custom', 'hover', '--json'], 0, '{"group": "custom", "reason": "custom name", "candidates": ["hover"]}\n', ''),
    (['suggest', 'x', '--live-names', '--live-labels', '--custom', 'hover'], 0, 'custom: hover\n', ''),
    (['suggest', '审查 PR', '--live-names', '--live-labels', '--count', '0', '--json'], 2, '{"ok": false, "error": "count must be an integer from 1 to 20", "exit": 2}\n', 'hao suggest: count must be an integer from 1 to 20 (exit 2)\n'),
    (['suggest', '审查 PR', '--live-names', '--live-labels', '--offset', '-1', '--json'], 2, '{"ok": false, "error": "offset must be a non-negative integer", "exit": 2}\n', 'hao suggest: offset must be a non-negative integer (exit 2)\n'),
    (['suggest', '审查 PR', '--live-names', '--live-labels', '--role', 'bogus', '--json'], 2, '{"ok": false, "error": "unknown role", "exit": 2}\n', 'hao suggest: unknown role (exit 2)\n'),
    (['suggest', '审查 PR', '--live-names', '--live-labels', '--task-card', '--json'], 0, '{"group": "Verification & Review", "reason": "keywords matched 2", "candidates": ["hawk", "lens", "prism"], "matched": true, "matched_keywords": ["审查"], "roles": [{"role": "reviewer", "tier": "mid", "group": "Design Review", "duty": "Initial review and code review", "forbid": "Never edit code yourself or pass untested changes", "deliverable": "Code review findings categorized by blocking severity", "matched_by": ["审查", "pr"]}], "alternatives": [], "available_count": 50, "offset": 0, "has_more": true, "exhausted": false, "note": "", "constraints": [], "reuse_candidates": [], "review_recommendation": {"required": false, "suggested_roles": [], "candidates": [], "separation": "distinct_pane"}, "task_card": {"objective": "审查 PR", "deliverables": ["Code review findings categorized by blocking severity"], "acceptance": ["Deliverables cover the stated objective and acceptance scope", "Results are verified by an independent reviewer pane"], "constraints": []}}\n', ''),
    (['suggest', '审查 PR', '--live-names', '--live-labels', '--task-card'], 0, '{"objective": "审查 PR", "deliverables": ["Code review findings categorized by blocking severity"], "acceptance": ["Deliverables cover the stated objective and acceptance scope", "Results are verified by an independent reviewer pane"], "constraints": []}\n', ''),
]

class PinSuggestTests(unittest.TestCase):
    def _offline(self, task, **kw):
        kw.setdefault("live_names", [])
        kw.setdefault("label_roles", [])
        with mock.patch.object(hao, "run_herdr",
                               side_effect=AssertionError("no herdr")):
            return hao.cmd_suggest(task, True, **kw)

    def _assert_golden(self, out, name):
        self.assertIsInstance(out, dict, out)
        self.assertEqual(list(out.keys()), KEY_ORDER)
        if name != "task_card" and "task_card" in GOLDEN[name]:
            pass
        self.assertEqual(json.dumps(out, ensure_ascii=False), GOLDEN[name])

    def test_review_pr_golden_json_and_key_order(self):
        out = self._offline("审查 PR")
        self._assert_golden(out, "review_pr")
        self.assertEqual(out["group"], "Verification & Review")
        self.assertEqual([r["role"] for r in out["roles"]], ["reviewer"])
        self.assertFalse(out["review_recommendation"]["required"])

    def test_explicit_tie_empty_negation_pagination_goldens(self):
        cases = [
            ("explicit_hit", "撰写活动文案", {"role": "copywriter"}),
            ("explicit_miss", "审查 PR", {"role": "developer"}),
            ("tie_zero", "zzxqkv blorf 998877", {}),
            ("negation", "禁止发布，不得上线", {}),
            ("page", "审查 PR", {"count": 1, "offset": 2}),
            ("page_exhausted", "审查 PR", {"count": 3, "offset": 99}),
        ]
        for name, task, kw in cases:
            with self.subTest(name=name):
                out = self._offline(task, **kw)
                self._assert_golden(out, name)
        hit = self._offline("撰写活动文案", role="copywriter")
        self.assertEqual(hit["roles"][0]["role"], "copywriter")
        miss = self._offline("审查 PR", role="developer")
        self.assertEqual(miss["roles"][0]["role"], "developer")
        self.assertEqual(miss["roles"][0]["matched_by"], ["explicit_role"])
        self.assertFalse(self._offline("zzxqkv blorf 998877")["matched"])
        self.assertEqual(
            self._offline("禁止发布，不得上线")["constraints"],
            ["禁止发布", "不得上线"])
        self.assertEqual(
            self._offline("审查 PR", count=1, offset=2)["candidates"],
            ["prism"])
        exh = self._offline("审查 PR", count=3, offset=99)
        self.assertTrue(exh["exhausted"])
        self.assertEqual(exh["candidates"], [])

    def test_task_card_off_and_on_key_order(self):
        base = self._offline("审查 PR")
        self.assertEqual(list(base.keys()), KEY_ORDER)
        self.assertNotIn("task_card", base)
        card = self._offline("审查 PR", task_card=True)
        self.assertEqual(list(card.keys()), KEY_ORDER + ["task_card"])
        self.assertEqual(json.dumps(card, ensure_ascii=False),
                         GOLDEN["task_card"])
        self.assertEqual(card["task_card"]["objective"], "审查 PR")
        self.assertEqual(card["task_card"]["deliverables"],
                         ["Code review findings categorized by blocking severity"])
        self.assertEqual(card["task_card"]["constraints"], [])

    def test_require_trusted_off_and_on_output_order(self):
        agents = [
            {"pane_id": "w1:p1", "name": "ruth", "agent_status": "idle"},
            {"pane_id": "w1:p2", "name": "reed", "agent_status": "idle"},
        ]
        panes = [
            {"pane_id": "w1:p1", "label": "hao-ruth-copywriter-#trusted"},
            {"pane_id": "w1:p2", "label": "hao-reed-copywriter"},
        ]

        def fake_herdr(args, machine=None):
            a = list(args)
            if a[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": agents}}), ""
            if a[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {"panes": panes}}), ""
            raise AssertionError(a)

        def binding(pane_id, pane, agent, machine, machine_entries):
            return ({"binding": "active"}
                    if pane.get("label", "").endswith("#trusted")
                    else {"binding": "inactive"})
        with mock.patch.object(hao, "run_herdr", side_effect=fake_herdr), \
                mock.patch.object(hao, "_status_binding_fields",
                                  side_effect=binding):
            off = hao.cmd_suggest("撰写活动文案", True)
            on = hao.cmd_suggest("撰写活动文案", True, require_trusted=True)
        for name, out in (("trusted_off", off), ("trusted_on", on)):
            with self.subTest(name=name):
                self.assertEqual(json.dumps(out, ensure_ascii=False),
                                 GOLDEN[name])
                self.assertEqual(list(out.keys()), KEY_ORDER)
        self.assertEqual({r["pane_id"] for r in off["reuse_candidates"]},
                         {"w1:p1", "w1:p2"})
        self.assertEqual({r["pane_id"] for r in on["reuse_candidates"]},
                         {"w1:p1"})

    def test_custom_early_return_and_argument_validation(self):
        out = hao.cmd_suggest("anything", True, live_names=[], label_roles=[],
                              custom="hover")
        self.assertEqual(out, {"group": "custom", "reason": "custom name",
                               "candidates": ["hover"]})
        self.assertEqual(hao.cmd_suggest(
            "x", True, live_names=[], label_roles=[],
            custom="hover", task_card=True), 2)
        self.assertEqual(hao.cmd_suggest(
            "x", True, live_names=[], label_roles=[],
            custom="BAD"), 2)
        self.assertEqual(hao.cmd_suggest(
            "x", True, live_names=[], label_roles=[], role="bogus"), 2)

    def test_cli_stdout_stderr_bytes(self):
        for argv, want_rc, want_out, want_err in CLI_GOLDEN:
            with self.subTest(argv=argv):
                out, err = io.StringIO(), io.StringIO()
                try:
                    with contextlib.redirect_stdout(out), \
                            contextlib.redirect_stderr(err):
                        rc = hao.main(argv)
                finally:
                    hao._ERROR_DETAIL = None
                    hao._POLICY_ERROR = None
                    hao._JSON_OUTPUT = False
                    hao._JSON_HANDLED = False
                self.assertEqual(rc, want_rc)
                self.assertEqual(out.getvalue(), want_out)
                self.assertEqual(err.getvalue(), want_err)


class PinNamespaceCtxTests(unittest.TestCase):
    def test_dynamic_read_patch_and_set_global(self):
        ctx = hao._waiting_ctx()
        sentinel = object()
        self.assertIs(ctx.run_herdr, hao.run_herdr)
        self.assertIs(ctx["run_herdr"], hao.run_herdr)
        with mock.patch.object(hao, "run_herdr", sentinel):
            self.assertIs(ctx.run_herdr, sentinel)
            self.assertIs(ctx["run_herdr"], sentinel)
        self.assertIs(ctx.run_herdr, hao.run_herdr)
        old = getattr(hao, "_WAIT_DIAG", None)
        try:
            ctx.set_global("_WAIT_DIAG", "pin-diag")
            self.assertEqual(hao._WAIT_DIAG, "pin-diag")
            self.assertEqual(ctx._WAIT_DIAG, "pin-diag")
            self.assertEqual(ctx["_WAIT_DIAG"], "pin-diag")
        finally:
            hao._WAIT_DIAG = old


if __name__ == "__main__":
    unittest.main()
