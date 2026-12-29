"""Issue #52 item 4: deliverable role suggestion, negation and member reuse."""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "..", "hao")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
_loader = SourceFileLoader("hao_k3", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao_k3")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

import test_task_review as _TR  # noqa: E402


class SuggestCase(unittest.TestCase):
    def _suggest(self, task, **kw):
        try:
            return hao.cmd_suggest(task, True, **kw)
        except TypeError as exc:
            self.fail(f"cmd_suggest missing new parameter: {exc}")

    def _offline(self, task, **kw):
        kw.setdefault("live_names", [])
        kw.setdefault("label_roles", [])
        return self._suggest(task, **kw)

    def _roles(self, out):
        return [r.get("role") for r in out.get("roles", [])]

    def test_copywriter_review_table_and_negation_constraints(self):
        cases = [
            ("撰写运营公告和活动文案", "copywriter"),
            ("撰写活动文案，禁止发布", "copywriter"),
            ("活动文案撰写", "copywriter"),
            ("不要发布，撰写一份运营公告文案", "copywriter"),
            ("撰写活动公告文案，不得对外发布", "copywriter"),
            ("撰写活动文案但禁止发布", "copywriter"),
        ]
        for task, expected in cases:
            with self.subTest(task=task):
                out = self._offline(task)
                roles = self._roles(out)
                self.assertTrue(roles, out)
                self.assertEqual(roles[0], expected, roles)
        out = self._offline("撰写活动文案，禁止发布")
        self.assertIn("禁止发布", out.get("constraints", []))
        out2 = self._offline("灰度发布演练")
        self.assertIn("releaseengineer", self._roles(out2))

    def test_english_negation_and_copy_files_canary(self):
        for task, clause in (
                ("write launch announcement copy, do not publish",
                 "do not publish"),
                ("write campaign copy and never publish", "never publish"),
        ):
            with self.subTest(task=task):
                out = self._offline(task)
                self.assertEqual((self._roles(out) or [None])[0],
                                 "copywriter", out)
                cons = out.get("constraints", [])
                self.assertTrue(any(clause in c for c in cons), cons)
        bad = self._offline("copy files")
        roles = self._roles(bad)
        self.assertFalse(roles and roles[0] == "copywriter", roles)

    def test_role_and_custom_argument_validation(self):
        out = self._offline("撰写运营公告和活动文案", role="copywriter")
        self.assertEqual((self._roles(out) or [None])[0], "copywriter")
        out2 = self._offline("撰写运营公告和活动文案", role="reviewer")
        self.assertEqual((self._roles(out2) or [None])[0], "reviewer")
        self.assertLessEqual(len(out2.get("roles", [])), 4)
        rc = hao.cmd_suggest("x", True, live_names=[], label_roles=[],
                             role="bogus")
        self.assertEqual(rc, 2)
        rc2 = hao.cmd_suggest("x", True, live_names=[], label_roles=[],
                              custom="hover", role="copywriter")
        self.assertEqual(rc2, 2)

    def test_split_task_clauses_boundaries(self):
        nm = hao._load_module("names", "names.py")
        fn = getattr(nm, "split_task_clauses", None)
        if not callable(fn):
            self.fail("names.split_task_clauses missing")
        pos, cons = fn("不要发布，撰写一份运营公告文案")
        self.assertEqual(pos, "撰写一份运营公告文案")
        self.assertEqual(cons, ["不要发布"])
        pos2, cons2 = fn("撰写活动公告文案，不得对外发布")
        self.assertNotIn("不得", pos2)
        self.assertIn("不得对外发布", cons2)
        pos3, cons3 = fn("write launch announcement copy, do not publish")
        self.assertEqual(pos3, "write launch announcement copy")
        self.assertEqual(cons3, ["do not publish"])
        pos4, cons4 = fn("禁止发布，严禁上线")
        self.assertEqual(pos4, "")
        self.assertEqual(cons4, ["禁止发布", "严禁上线"])
        pos5, cons5 = fn("禁止发布，禁止发布，写文案")
        self.assertEqual(pos5, "写文案")
        self.assertEqual(cons5, ["禁止发布"])
        for original in ("撰写运营公告和活动文案", "审查 PR"):
            self.assertEqual(fn(original), (original, []))
        out = self._offline("禁止发布，不得上线")
        self.assertEqual(out.get("roles"), [])
        self.assertFalse(out.get("matched"))

    def test_reuse_candidates_and_review_recommendation(self):
        agents = [
            {"pane_id": "w1:p1", "name": "ruth", "agent_status": "idle"},
            {"pane_id": "w1:p2", "name": "reed", "agent_status": "done"},
            {"pane_id": "w1:p3", "name": "hawk", "agent_status": "idle"},
            {"pane_id": "w1:p4", "name": "wise", "agent_status": "done"},
            {"pane_id": "w1:p5", "name": "muse", "agent_status": "working"},
        ]
        panes = [
            {"pane_id": "w1:p1", "label": "hao-ruth-copywriter-#trusted"},
            {"pane_id": "w1:p2", "label": "hao-reed-copywriter"},
            {"pane_id": "w1:p3", "label": "hao-hawk-reviewer-#trusted"},
            {"pane_id": "w1:p4", "label": "hao-wise-auditor"},
            {"pane_id": "w1:p5", "label": "hao-muse-copywriter-#trusted"},
        ]

        def _full_pane(p):
            out = dict(p)
            out.setdefault("workspace_id", "w1")
            out.setdefault("agent", "claude")
            out.setdefault("terminal_id", "term-" + out.get("pane_id", ""))
            out.setdefault("agent_session", {
                "agent": "claude", "kind": "id", "source": "herdr:agent",
                "value": "sess-" + out.get("pane_id", "")})
            return out

        def _full_agent(a):
            out = dict(a)
            out.setdefault("workspace_id", "w1")
            out.setdefault("agent", "claude")
            out.setdefault("terminal_id", "term-" + out.get("pane_id", ""))
            out.setdefault("agent_session", {
                "agent": "claude", "kind": "id", "source": "herdr:agent",
                "value": "sess-" + out.get("pane_id", "")})
            return out

        agents = [_full_agent(a) for a in agents]
        panes = [_full_pane(p) for p in panes]

        def fake_herdr(args, machine=None):
            a = list(args)
            if a[:3] == ["machine", "list", "--json"]:
                return 0, json.dumps({"result": {"machines": [
                    {"id": "lab", "label": "lab", "enabled": True}]}}), ""
            self.assertEqual(machine, "lab")
            if a[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": agents}}), ""
            if a[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {"panes": panes}}), ""
            self.fail(f"unexpected herdr call: {a}")

        with tempfile.TemporaryDirectory() as td:
            os.environ["HAO_TRUST_DIR"] = td
            salt = "1" * 64
            table = {"schema_version": 1, "salt": salt, "bindings": {}}
            for pane in panes:
                parsed = hao._parse_label(pane["label"])
                if parsed.get("trust_marker") != "trusted":
                    continue
                key = "machine:lab|" + pane["pane_id"]
                table["bindings"][key] = {
                    "grant_id": "a" * 31 + str(len(table["bindings"])),
                    "machine": "machine:lab", "pane_id": pane["pane_id"],
                    "name": parsed.get("name"), "role": parsed.get("role"),
                    "agent_kind": "claude", "anchor_kind": "session",
                    "session": {
                        "agent": "claude", "kind": "id",
                        "source": "herdr:agent",
                        "value": hao._trust_digest(
                            salt, key, "session.value.id",
                            pane["agent_session"]["value"])},
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z",
                }
            led = hao._load_module("hao_ledger", "ledger.py")
            led.write_trust_bindings(table)
            before = sorted(os.listdir(td))
            with mock.patch.object(hao, "run_herdr", side_effect=fake_herdr):
                out = self._suggest(
                    "撰写运营公告和活动文案，禁止发布", machine="lab",
                    role="copywriter")
            with mock.patch.object(hao, "run_herdr", side_effect=fake_herdr):
                trusted = self._suggest(
                    "撰写运营公告和活动文案", machine="lab",
                    require_trusted=True)
            self.assertEqual(sorted(os.listdir(td)), before)
        self.assertIn("constraints", out)
        reuse = out.get("reuse_candidates", [])
        self.assertTrue(reuse, out)
        self.assertLessEqual(len(reuse), 3)
        by_pane = {r.get("pane_id"): r for r in reuse}
        self.assertNotIn("w1:p5", by_pane)
        self.assertIn("w1:p1", by_pane)
        self.assertEqual(by_pane["w1:p1"].get("machine"), "lab")
        self.assertEqual(by_pane["w1:p1"].get("trust_marker"), "trusted")
        self.assertEqual(by_pane["w1:p1"].get("match_reason"), "exact_role")
        self.assertEqual(set(by_pane["w1:p1"]),
                         {"pane_id", "name", "role", "group", "tier",
                          "machine", "agent_status", "trust_marker",
                          "match_reason"})
        rec = out.get("review_recommendation", {})
        self.assertIs(rec.get("required"), True)
        self.assertEqual(rec.get("suggested_roles"), ["reviewer", "auditor"])
        self.assertEqual(rec.get("separation"), "distinct_pane")
        cands = rec.get("candidates", [])
        self.assertTrue(cands, rec)
        self.assertFalse({c.get("pane_id") for c in cands}
                         & {r.get("pane_id") for r in reuse})
        self.assertTrue(all(c.get("role") in ("reviewer", "auditor")
                            for c in cands))

        self.assertTrue(trusted.get("reuse_candidates"))
        self.assertTrue(all(r.get("trust_marker") == "trusted"
                            for r in trusted["reuse_candidates"]))

        with mock.patch.object(hao, "run_herdr",
                               side_effect=AssertionError("no herdr")):
            offline = self._offline("撰写运营公告和活动文案")
        self.assertEqual(offline.get("reuse_candidates"), [])
        self.assertEqual(
            offline.get("review_recommendation", {}).get("candidates"), [])

    def test_reviewer_executor_needs_no_review_recommendation(self):
        agents = [{"pane_id": "w1:p1", "name": "ruth",
                   "agent_status": "idle"}]
        panes = [{"pane_id": "w1:p1", "label": "hao-ruth-copywriter"}]

        def fake_herdr(args, machine=None):
            if args[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": agents}}), ""
            if args[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {"panes": panes}}), ""
            return 0, "{}", ""
        with mock.patch.object(hao, "run_herdr", side_effect=fake_herdr):
            out = self._suggest("代码评审", role="reviewer", machine="lab")
        rec = out.get("review_recommendation", {})
        self.assertIs(rec.get("required"), False)
        self.assertEqual(rec.get("suggested_roles"), [])
        self.assertEqual(rec.get("candidates"), [])


class TestTaskCardPipeline(_TR._IssueBase):
    def test_task_card_validates_and_feeds_ask_once(self):
        from importlib.machinery import SourceFileLoader as SL
        h = types.ModuleType("hao_k3_card")
        SL("hao_k3_card", os.path.join(SKILL, "scripts", "hao")).exec_module(h)
        try:
            out = h.cmd_suggest("撰写运营公告和活动文案，禁止发布", True,
                                live_names=[], label_roles=[], task_card=True)
        except TypeError as exc:
            self.fail(f"cmd_suggest missing task_card: {exc}")
        card = out.get("task_card")
        self.assertIsInstance(card, dict)
        self.assertEqual(set(card), {"objective", "deliverables",
                                     "acceptance", "constraints"})
        tc = hao._load_module("hao_taskcard", "taskcard.py")
        parsed = tc.parse_task_spec(card)
        self.assertTrue(parsed)
        self.assertIn("禁止发布", card["constraints"])
        self.assertTrue(card["deliverables"])
        self.assertTrue(card["acceptance"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = h.cmd_suggest("撰写运营公告和活动文案，禁止发布", False,
                               live_names=[], label_roles=[], task_card=True)
        self.assertEqual(rc, 0)
        lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, lines)
        card_line = lines[0]
        json.loads(card_line)

        w = self.fresh()
        rc2, out2, err2 = self.run_env(
            w, ["ask", "w1:p2", card_line, "--task", "--json"], "w1:p1")
        self.assertEqual(rc2, 0, (out2, err2))
        data = json.loads(out2.strip().splitlines()[-1])
        sid = data["shortid"]
        rec = self._read_json(self._task_path(sid), "task")
        self.assertIn("禁止发布", rec["task_spec"]["constraints"])
        prompts = [p for p in w.prompt_calls() if p[1] == "w1:p2"]
        self.assertEqual(len(prompts), 1, prompts)
        self.assertIn("禁止发布", prompts[0][2])


class SuggestConsecutiveNegationTests(SuggestCase):
    def test_outer_consecutive_negation_task_card(self):
        out = self._offline("撰写文案，不能发布，也不要做故障处置",
                            task_card=True)
        plain = self._offline("撰写文案")
        self.assertEqual([r.get("role") for r in out.get("roles", [])][0],
                         "copywriter")
        self.assertEqual([r.get("role") for r in out.get("roles", [])],
                         [r.get("role") for r in plain.get("roles", [])])
        self.assertEqual(out.get("candidates"), plain.get("candidates"))
        self.assertEqual(out.get("constraints"),
                         ["不能发布", "也不要做故障处置"])
        card = out.get("task_card")
        self.assertIsInstance(card, dict)
        self.assertEqual(card.get("objective"), "撰写文案")
        self.assertEqual(card.get("constraints"),
                         ["不能发布", "也不要做故障处置"])
        tc = hao._load_module("hao_taskcard", "taskcard.py")
        tc.parse_task_spec(card)

    def test_unpunctuated_parallel_dedup_and_positive_ye_need(self):
        unpunct = self._offline("撰写文案不能发布也不要做故障处置",
                                task_card=True)
        self.assertEqual(unpunct.get("constraints"),
                         ["不能发布", "也不要做故障处置"])
        self.assertEqual([r.get("role") for r in unpunct.get("roles", [])][0],
                         "copywriter")
        ucard = unpunct.get("task_card")
        self.assertEqual(ucard.get("objective"), "撰写文案")
        self.assertEqual(ucard.get("constraints"),
                         ["不能发布", "也不要做故障处置"])
        self.assertNotIn("发布", ucard.get("objective"))
        self.assertNotIn("故障处置", ucard.get("objective"))
        hao._load_module("hao_taskcard", "taskcard.py").parse_task_spec(ucard)
        out = self._offline("撰写文案，不能发布也不要做故障处置")
        self.assertEqual(out.get("constraints"),
                         ["不能发布", "也不要做故障处置"])
        self.assertEqual([r.get("role") for r in out.get("roles", [])][0],
                         "copywriter")
        card = self._offline(
            "撰写文案，不能发布也不要做故障处置", task_card=True)["task_card"]
        self.assertEqual(card.get("objective"), "撰写文案")
        self.assertNotIn("发布", card.get("objective"))
        self.assertNotIn("故障处置", card.get("objective"))
        pure = self._offline("不能发布也不要做故障处置")
        self.assertEqual(pure.get("constraints"),
                         ["不能发布", "也不要做故障处置"])
        parallel = self._offline("撰写运营公告不要发布也不要改配置",
                                 task_card=True)
        self.assertEqual(parallel.get("constraints"),
                         ["不要发布", "也不要改配置"])
        pcard = parallel.get("task_card")
        self.assertEqual(pcard.get("objective"), "撰写运营公告")
        self.assertEqual(pcard.get("constraints"),
                         ["不要发布", "也不要改配置"])
        hao._load_module("hao_taskcard", "taskcard.py").parse_task_spec(pcard)
        multi = self._offline("撰写文案，禁止发布，严禁上线，不得外传")
        self.assertEqual(multi.get("constraints"),
                         ["禁止发布", "严禁上线", "不得外传"])
        dedup = self._offline(
            "撰写文案，不能发布，不能发布，也不要做故障处置，也不要做故障处置")
        self.assertEqual(dedup.get("constraints"),
                         ["不能发布", "也不要做故障处置"])
        need = self._offline("撰写文案也需要做故障处置", task_card=True)
        self.assertEqual(need.get("constraints"), [])
        self.assertEqual(need["task_card"].get("objective"),
                         "撰写文案也需要做故障处置")
        self.assertIn("故障处置", need["task_card"].get("objective"))
        self.assertIn("也需要做", need["task_card"].get("objective"))

    def test_parallel_first_prohibition_object_containing_negation_stem(self):
        cases = [
            ("撰写文案不能提及服务不可用也不要发布", "撰写文案",
             ["不能提及服务不可用", "也不要发布"]),
            ("复盘服务不可用的原因也不要改配置", "复盘服务不可用的原因",
             ["也不要改配置"]),
            ("撰写文档不能引用不可靠的来源也不要省略引用", "撰写文档",
             ["不能引用不可靠的来源", "也不要省略引用"]),
        ]
        tc = hao._load_module("hao_taskcard", "taskcard.py")
        for task, objective, constraints in cases:
            with self.subTest(task=task):
                out = self._offline(task, task_card=True)
                self.assertEqual(out.get("constraints"), constraints)
                card = out.get("task_card")
                self.assertEqual(card.get("objective"), objective)
                self.assertEqual(card.get("constraints"), constraints)
                tc.parse_task_spec(card)
                if task.startswith("撰写文案"):
                    self.assertEqual(
                        [r.get("role") for r in out.get("roles", [])][0],
                        "copywriter")

    def test_conjunction_combination_keeps_also_and_positive_domains(self):
        for task in ("撰写文案但也禁止发布", "撰写文案同时也禁止发布"):
            with self.subTest(task=task):
                out = self._offline(task, task_card=True)
                self.assertEqual(out.get("constraints"), ["也禁止发布"])
                self.assertEqual(out["task_card"].get("objective"), "撰写文案")
        for task in ("故障处置与根因排查", "灰度发布演练"):
            with self.subTest(task=task):
                out = self._offline(task)
                self.assertEqual(out.get("constraints"), [])
                self.assertTrue(out.get("roles"), out)
                self.assertTrue(out.get("matched"), out)


    def test_positive_buke_yong_and_qing_prefix_constraints(self):
        nm = hao._load_module("names", "names.py")
        self.assertEqual(nm.split_task_clauses("复盘服务不可用的原因"),
                         ("复盘服务不可用的原因", []))
        out = self._offline("复盘服务不可用的原因", task_card=True)
        self.assertEqual(out.get("constraints"), [])
        card = out.get("task_card")
        self.assertEqual(card.get("objective"), "复盘服务不可用的原因")
        self.assertEqual(card.get("constraints"), [])
        out2 = self._offline(
            "撰写文案，请不要发布，也不要做故障处置", task_card=True)
        self.assertEqual([r.get("role") for r in out2.get("roles", [])][0],
                         "copywriter")
        self.assertEqual(out2.get("constraints"),
                         ["请不要发布", "也不要做故障处置"])
        card2 = out2.get("task_card")
        self.assertEqual(card2.get("objective"), "撰写文案")
        self.assertEqual(card2.get("constraints"),
                         ["请不要发布", "也不要做故障处置"])
        self.assertEqual(out2.get("constraints"),
                         card2.get("constraints"))
        tc = hao._load_module("hao_taskcard", "taskcard.py")
        tc.parse_task_spec(card2)


if __name__ == "__main__":
    unittest.main()
