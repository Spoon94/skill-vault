"""Regression tests for PR #45 review comments (P1 identity/precheck, P2 cards/ops, P3 boundaries)."""
import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_boundary_routing as R
import test_issue43_default_and_cross_tier as T43

hao = T43.hao


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


led_mod = hao._load_module("hao_ledger", "ledger.py")


_DONE_CMD_RE = r'(?m)^python3 "\$\{CLAUDE_SKILL_DIR:-<skill-dir>\}/scripts/hao" done [0-9a-f]{12} --summary='


def _done_cmd_line(prompt_text):
    lines = [l for l in prompt_text.splitlines()
             if l.startswith("python3 ") and " done " in l and "--summary=" in l]
    if len(lines) != 1:
        raise AssertionError("expected one python3 done command line, got: " + repr(lines))
    return lines[0]


def _done_shortid_arg(prompt_text):
    argv = shlex.split(_done_cmd_line(prompt_text))
    di = argv.index("done")
    return argv[di + 1]


def _local_skill_root():
    script_path = os.path.abspath(hao._hao_script())
    root = os.path.dirname(os.path.dirname(script_path))
    assert os.path.isfile(os.path.join(root, "SKILL.md")), root
    assert os.path.isfile(os.path.join(root, "scripts", "hao")), root
    return root


def _parse_card_block(text):
    if "--- HAO CARD START ---" not in text or "--- HAO CARD END ---" not in text:
        raise AssertionError("no HAO CARD block found in: " + text[:160])
    body = text.split("--- HAO CARD START ---", 1)[1].split("--- HAO CARD END ---", 1)[0]
    out = {}
    for line in body.strip().splitlines():
        line = line.strip()
        if not line or ": " not in line:
            continue
        k, v = line.split(": ", 1)
        v = v.strip()
        if v.startswith('"') and v.endswith('"'):
            try:
                v = json.loads(v)
            except ValueError:
                pass
        out[k.strip()] = v
    return out, body


class PR45Case(T43.Issue43Case):
    def _one_rec(self, kind, status=None):
        rows = [r for r in self.controlled_records()
                if r.get("record_kind") == kind
                and (status is None or r.get("status") == status)]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def _seed_muse_trusted_pane(self):
        w = self.seed_into_state()
        w.panes[None].append({"pane_id": "w1:p8", "label": "hao-muse-developer-#trusted",
                              "agent": "claude", "cwd": "repo", "workspace_id": w.pane("w1:p1").get("workspace_id")})
        w.agents[None].append({"pane_id": "w1:p8", "name": "muse", "agent_status": "idle"})
        w.widths["w1:p8"] = 120
        w.seed_fixture = True
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            os.environ.pop("HERDR_PANE_ID", None)
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            R._seed_fixture_bindings(w)
        w.seed_fixture = False
        return w

    def _binding_keys(self):
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            tbl = led_mod.load_trust_bindings() or {}
        return set((tbl.get("bindings") or {}).keys())


class TestP1IdentityConflictAndTerminal(PR45Case):
    def test_agent_only_session_change_blocks_done_and_wait(self):
        # Stage done: only agent get session changes
        w = self.seed_into_state()
        rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p2", "public task", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0, (out_a, err_a))
        rec = self._one_rec("cross_tier_downlink")
        w.agent("w1:p2")["agent_session"]["value"] = "sess-agent-only-new"
        rc_d, out_d, err_d = self.run_env(
            w, ["done", rec["token"], "--summary", "reply under conflicting session", "--json"], "w1:p2")
        self.assertNotEqual(rc_d, 0, (out_d, err_d))
        cur = json.load(open(self._sid_path_for(rec), encoding="utf-8"))
        self.assertEqual(cur.get("status"), "running", cur)

        # Stage wait: conflict introduced AFTER done, before wait
        w2 = self.seed_into_state()
        rc_a2, out_a2, err_a2 = self.run_env(w2, ["ask", "w1:p2", "public task 2", "--json"], "w1:p1")
        self.assertEqual(rc_a2, 0, (out_a2, err_a2))
        rec2 = self._one_rec("cross_tier_downlink")
        rc_d2, _, _ = self.run_env(
            w2, ["done", rec2["token"], "--summary", "reply before conflict", "--json"], "w1:p2")
        self.assertEqual(rc_d2, 0)
        w2.agent("w1:p2")["agent_session"]["value"] = "sess-agent-after-done"
        rc_w, out_w, err_w = self.run_env(
            w2, ["wait", "w1:p2", rec2["token"], "--timeout", "1", "--json"], "w1:p1")
        self.assertNotEqual(rc_w, 0, (out_w, err_w))
        self.assertNotIn("reply before conflict", out_w)

    def test_terminal_change_without_native_session_blocks_done_and_wait(self):
        # Stage done
        w = self.seed_into_state()
        for holder in (w.pane("w1:p2"), w.agent("w1:p2")):
            holder["agent_session"] = {}
            holder["terminal_id"] = "term-initial-A"
        rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p2", "task without session", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0, (out_a, err_a))
        rec = self._one_rec("cross_tier_downlink")
        for holder in (w.pane("w1:p2"), w.agent("w1:p2")):
            holder["terminal_id"] = "term-new-B"
        rc_d, out_d, err_d = self.run_env(
            w, ["done", rec["token"], "--summary", "reply after new terminal", "--json"], "w1:p2")
        self.assertNotEqual(rc_d, 0, (out_d, err_d))
        self.assertNotIn("reply after new terminal", out_d)

        # Stage wait
        w2 = self.seed_into_state()
        for holder in (w2.pane("w1:p2"), w2.agent("w1:p2")):
            holder["agent_session"] = {}
            holder["terminal_id"] = "term-initial-A"
        rc_a2, _, _ = self.run_env(w2, ["ask", "w1:p2", "task 2 no session", "--json"], "w1:p1")
        self.assertEqual(rc_a2, 0)
        rec2 = self._one_rec("cross_tier_downlink")
        rc_d2, _, _ = self.run_env(
            w2, ["done", rec2["token"], "--summary", "reply before term change", "--json"], "w1:p2")
        self.assertEqual(rc_d2, 0)
        for holder in (w2.pane("w1:p2"), w2.agent("w1:p2")):
            holder["terminal_id"] = "term-after-done-C"
        rc_w, out_w, err_w = self.run_env(
            w2, ["wait", "w1:p2", rec2["token"], "--timeout", "1", "--json"], "w1:p1")
        self.assertNotEqual(rc_w, 0, (out_w, err_w))
        self.assertNotIn("reply before term change", out_w)

    def test_dispatch_refuses_pane_agent_session_conflict(self):
        w = self.seed_into_state()
        w.agent("w1:p2")["agent_session"]["value"] = "sess-agent-differs-from-pane"
        n_before = len(w.prompt_calls())
        rc, out, err = self.run_env(w, ["ask", "w1:p2", "conflicting target session", "--json"], "w1:p1")
        self.assertNotEqual(rc, 0, (out, err))
        self.assertEqual(len(w.prompt_calls()), n_before)
        self.assertEqual(self.controlled_records(), [])

    def _sid_path_for(self, rec):
        return os.path.join(self.state, (rec.get("shortid") or rec["_shortid"]) + ".json")


class TestP1UntrustLegacyName(PR45Case):
    def test_untrust_legacy_cli_kind_name_removes_trust_and_revokes_authority(self):
        w = self._seed_muse_trusted_pane()
        keys_before = self._binding_keys()
        self.assertIn("local|w1:p8", keys_before, sorted(keys_before))

        with mock.patch.object(hao, "_trust_gate", return_value=None) as gate:
            rc, out, err = self.run_world(
                w, ["name", "w1:p8", "muse", "--untrusted", "--json"],
                env={"HERDR_PANE_ID": None, "HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(gate.called, "human trust gate must still be invoked")
        new_label = w.pane("w1:p8")["label"]
        self.assertNotIn("#", new_label, new_label)
        self.assertEqual(new_label, "hao-muse-developer", new_label)
        self.assertNotIn("local|w1:p8", self._binding_keys())

        # Old authority immediately unusable: actor is not active trusted and low->high ask refused.
        w.reset_calls()
        rc_up, out_up, err_up = self.run_env(
            w, ["ask", "w1:p3", "post untrust upward ask", "--json"], "w1:p8")
        self.assertNotEqual(rc_up, 0, (out_up, err_up))
        self.assertFalse(any(p[1] == "w1:p3" for p in w.prompt_calls()), w.prompt_calls())

    def test_untrust_does_not_bypass_deny_for_rename_regrant_or_role_change(self):
        cases = [
            ["name", "w1:p8", "muse", "--trusted", "--json"],
            ["name", "w1:p8", "cursor", "--untrusted", "--json"],
            ["name", "w1:p8", "muse", "--untrusted", "--role", "strategist", "--json"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                w = self._seed_muse_trusted_pane()
                before_keys = self._binding_keys()
                rc, out, err = self.run_world(
                    w, argv, env={"HERDR_PANE_ID": None, "HAO_EGRESS_CONFIG": None})
                self.assertEqual(rc, 2, (rc, out, err))
                self.assertIn("#trusted", w.pane("w1:p8")["label"])
                self.assertEqual(self._binding_keys(), before_keys)
                renames = [c for c in w.calls if tuple(c[1][:2]) in (("pane", "rename"), ("agent", "rename"))]
                self.assertEqual(renames, [], renames)

    def test_untrust_legacy_name_refused_when_human_gate_denies(self):
        w = self._seed_muse_trusted_pane()
        with mock.patch.object(hao, "_trust_gate", return_value="E_TRUST_AUTHORITY") as gate:
            rc, out, err = self.run_world(
                w, ["name", "w1:p8", "muse", "--untrusted", "--json"],
                env={"HERDR_PANE_ID": None, "HAO_EGRESS_CONFIG": None})
        self.assertTrue(gate.called)
        self.assertEqual(rc, 11, (rc, out, err))
        self.assertIn("#trusted", w.pane("w1:p8")["label"])
        self.assertIn("local|w1:p8", self._binding_keys())
        renames = [c for c in w.calls if tuple(c[1][:2]) in (("pane", "rename"), ("agent", "rename"))]
        self.assertEqual(renames, [], renames)


class TestP2LegacyRoleOps(PR45Case):
    def test_legacy_ops_label_high_to_low_ask_completes_without_keyerror(self):
        w = self.seed_into_state()
        w.pane("w1:p2")["label"] = "hao-birch-ops"
        try:
            rc, out, err = self.run_env(w, ["ask", "w1:p2", "review legacy label task", "--json"], "w1:p1")
        except KeyError as exc:
            self.fail(f"KeyError on legacy role label ops: {exc}")
        self.assertEqual(rc, 0, (out, err))
        rec = self._one_rec("cross_tier_downlink")
        rc_d, out_d, err_d = self.run_env(
            w, ["done", rec["token"], "--summary", "reply on legacy role label", "--json"], "w1:p2")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", rec["token"], "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc_w, 0, (out_w, err_w))
        self.assertIn("reply on legacy role label", out_w)

    def test_build_controlled_prompt_skips_unknown_role_metadata(self):
        tok = "hao-" + "a" * 16
        try:
            p = hao.build_controlled_prompt("check legacy role", tok, tier="low", role="ops")
        except KeyError as exc:
            self.fail(f"KeyError building controlled prompt for role ops: {exc}")
        self.assertIsInstance(p, str)
        self.assertNotIn("[ROLE ops", p)
        self.assertIn("check legacy role", p)


class TestP3CJKAdjacentAbbrev(PR45Case):
    def _suggest_roles(self, task):
        with mock.patch.object(hao, "run_herdr", side_effect=AssertionError("no backend calls expected")):
            r = hao.cmd_suggest(task, True, live_names=[], label_roles=[], count=3, offset=0)
        self.assertIsInstance(r, dict)
        return r

    def test_cjk_adjacent_sql_and_nda_match_same_role_as_spaced(self):
        for spaced, compact, want_role in (
                ("优化 SQL", "优化SQL", "databaseengineer"),
                ("审阅 NDA", "审阅NDA", "contractreviewer")):
            with self.subTest(spaced=spaced, compact=compact):
                r_sp = self._suggest_roles(spaced)
                r_cp = self._suggest_roles(compact)
                self.assertTrue(r_sp["roles"], r_sp)
                self.assertTrue(r_cp["roles"], r_cp)
                self.assertEqual(r_sp["roles"][0]["role"], want_role, r_sp["roles"])
                self.assertEqual(r_cp["roles"][0]["role"], want_role, r_cp["roles"])
                self.assertEqual(r_sp["group"], r_cp["group"])

    def test_english_internal_word_still_not_matched_as_boundary_keyword(self):
        r = self._suggest_roles("rapid prototype with apiary framework")
        self.assertNotIn("api", r.get("matched_keywords") or [])


class TestP2StandardCards(PR45Case):
    def _last_prompt_to(self, w, pane):
        ps = [p for p in w.prompt_calls() if p[1] == pane]
        self.assertTrue(ps, (pane, w.prompt_calls()))
        return ps[-1][2]

    def test_peer_say_sends_message_card_without_task_or_credentials(self):
        w = self.seed_into_state()
        rc, out, err = self.run_env(w, ["say", "w1:p3", "同步一下发布窗口", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        p = self._last_prompt_to(w, "w1:p3")
        card, body = _parse_card_block(p)
        self.assertEqual(card.get("type"), "message", card)
        self.assertTrue(card.get("card_id"), card)
        self.assertIn("同步一下发布窗口", card.get("body", "") or body)
        self.assertNotIn("HAO_STATE_DIR", p)
        self.assertNotIn(self.state, p)
        self.assertNotIn(" done hao-", p)
        self.assertEqual(self.controlled_records(), [])

    def test_question_and_task_cards_ids_and_clean_visible_card(self):
        # question card for peer ask
        w = self.seed_into_state()
        rc_q, out_q, err_q = self.run_env(w, ["ask", "w1:p4", "请审查这份设计方案", "--json"], "w1:p1")
        self.assertEqual(rc_q, 0, (out_q, err_q))
        ask_q = json.loads(out_q.strip().splitlines()[-1])
        self.assertTrue(ask_q.get("card_id"), ask_q)
        rec_q = self._one_rec("trusted_peer")
        p_q = self._last_prompt_to(w, "w1:p4")
        card_q, _ = _parse_card_block(p_q)
        self.assertEqual(card_q.get("type"), "question", card_q)
        self.assertEqual(card_q.get("card_id"), ask_q["card_id"])
        self.assertIn("请审查这份设计方案", json.dumps(card_q, ensure_ascii=False))
        self.assertNotIn(rec_q["token"], p_q.split("--- HAO CARD END ---")[0].split("--- HAO CARD START ---")[-1])
        self.assertNotIn("HAO_STATE_DIR", p_q)
        self.assertNotIn(self.state, p_q)

        # task card for high->low ask
        w2 = self.seed_into_state()
        rc_t, out_t, err_t = self.run_env(
            w2, ["ask", "w1:p2", "根据公开接口补充测试用例", "--timeout", "120", "--json"], "w1:p1")
        self.assertEqual(rc_t, 0, (out_t, err_t))
        ask_t = json.loads(out_t.strip().splitlines()[-1])
        rec_t = self._one_rec("cross_tier_downlink")
        p_t = self._last_prompt_to(w2, "w1:p2")
        card_t, _ = _parse_card_block(p_t)
        self.assertEqual(card_t.get("type"), "task", card_t)
        self.assertEqual(card_t.get("card_id"), ask_t.get("card_id"))
        self.assertIn("根据公开接口补充测试用例", json.dumps(card_t, ensure_ascii=False))
        card_region = p_t.split("--- HAO CARD END ---")[0].split("--- HAO CARD START ---")[-1]
        self.assertNotIn(rec_t["token"], card_region)
        self.assertNotIn("HAO_STATE_DIR", p_t)
        self.assertNotIn(w2.state if hasattr(w2, "state") else self.state, p_t)
        # completion command outside visible card uses shortid and no credential hint
        self.assertNotIn(rec_t["token"], p_t)
        self.assertNotIn("hao-<16hex>", p_t)
        self.assertRegex(p_t, _DONE_CMD_RE)

    def test_parallel_results_linked_by_reply_to_and_type_result(self):
        w = self.seed_into_state()
        rc1, out1, err1 = self.run_env(w, ["ask", "w1:p2", "task alpha branch", "--json"], "w1:p1")
        rc2, out2, err2 = self.run_env(w, ["ask", "w1:p5", "task beta branch", "--json"], "w1:p1")
        self.assertEqual((rc1, rc2), (0, 0), (out1, out2))
        cid1 = json.loads(out1.strip().splitlines()[-1]).get("card_id")
        cid2 = json.loads(out2.strip().splitlines()[-1]).get("card_id")
        self.assertTrue(cid1 and cid2 and cid1 != cid2, (cid1, cid2))
        recs = [r for r in self.controlled_records() if r.get("status") == "running"]
        rec_a = next(r for r in recs if (r.get("target") or r.get("target_pane")) == "w1:p2")
        rec_b = next(r for r in recs if (r.get("target") or r.get("target_pane")) == "w1:p5")
        # complete out of order
        self.run_env(w, ["done", rec_b["token"], "--summary", "beta result payload", "--json"], "w1:p5")
        self.run_env(w, ["done", rec_a["token"], "--summary", "alpha result payload", "--json"], "w1:p2")
        rc_wa, out_wa, err_wa = self.run_env(
            w, ["wait", "w1:p2", rec_a["token"], "--timeout", "2", "--json"], "w1:p1")
        rc_wb, out_wb, err_wb = self.run_env(
            w, ["wait", "w1:p5", rec_b["token"]], "w1:p1")  # without --json
        self.assertEqual((rc_wa, rc_wb), (0, 0), (out_wa, out_wb))
        wa = json.loads(out_wa.strip().splitlines()[-1])
        wb = json.loads(out_wb.strip().splitlines()[-1])
        self.assertEqual(wa.get("reply_to"), cid1, wa)
        self.assertEqual(wb.get("reply_to"), cid2, wb)
        self.assertEqual(wa.get("summary"), "alpha result payload")
        self.assertEqual(wb.get("summary"), "beta result payload")
        self.assertTrue(wa.get("card_id") and wa.get("card_id") != cid1)
        self.assertTrue(wb.get("card_id") and wb.get("card_id") != cid2)
        self.assertEqual(wa.get("type"), "result", wa)
        self.assertEqual(wb.get("type"), "result", wb)

    def test_feedback_flow_links_result_card_and_rejects_non_originator_and_low_upward(self):
        w = self.seed_into_state()
        rc1, out1, err1 = self.run_env(w, ["ask", "w1:p2", "实现功能第一版", "--json"], "w1:p1")
        self.assertEqual(rc1, 0, (out1, err1))
        task_cid = json.loads(out1.strip().splitlines()[-1]).get("card_id")
        self.assertTrue(task_cid, out1)
        rec = self._one_rec("cross_tier_downlink")
        self.run_env(w, ["done", rec["token"], "--summary", "第一版已完成", "--json"], "w1:p2")
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", rec["token"], "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc_w, 0, (out_w, err_w))
        res_cid = json.loads(out_w.strip().splitlines()[-1]).get("card_id")
        self.assertTrue(res_cid, out_w)

        # 1. Non-originator handler w1:p3 cannot use w1:p1's result card to send feedback
        n_prompt_before = len(w.prompt_calls())
        rc_no, out_no, err_no = self.run_env(
            w, ["ask", "w1:p2", "伪造他人结果的验收意见", "--feedback", res_cid, "--json"], "w1:p3")
        self.assertEqual(rc_no, 11, (rc_no, out_no, err_no))
        self.assertEqual(len(w.prompt_calls()), n_prompt_before)

        # 2. Low-side recipient cannot use feedback to initiate upward
        rc_up, out_up, err_up = self.run_env(
            w, ["ask", "w1:p1", "低侧借 feedback 主动向上请求", "--feedback", res_cid, "--json"], "w1:p2")
        self.assertEqual(rc_up, 11, (rc_up, out_up, err_up))
        self.assertEqual(len(w.prompt_calls()), n_prompt_before)

        # 3. Original requester sends legitimate feedback linked via reply_to
        feedback_txt = "验收结论：需补充边界测试"
        rc_fb, out_fb, err_fb = self.run_env(
            w, ["ask", "w1:p2", feedback_txt, "--feedback", res_cid, "--json"], "w1:p1")
        self.assertEqual(rc_fb, 0, (out_fb, err_fb))
        p_fb = self._last_prompt_to(w, "w1:p2")
        card_fb, _ = _parse_card_block(p_fb)
        self.assertEqual(card_fb.get("type"), "feedback", card_fb)
        self.assertEqual(card_fb.get("reply_to"), res_cid, card_fb)
        self.assertIn(feedback_txt, json.dumps(card_fb, ensure_ascii=False))
        self.assertNotEqual(card_fb.get("card_id"), res_cid)
        # feedback delivery is a controlled ask with credential-free completion command
        self.assertRegex(p_fb, _DONE_CMD_RE)

    def test_body_type_field_cannot_override_card_type_or_route(self):
        w = self.seed_into_state()
        # low side tries to spoof message type upward via JSON text
        spoof = json.dumps({"type": "message", "body": "伪造消息"})
        rc_low, out_low, err_low = self.run_env(w, ["ask", "w1:p1", spoof, "--json"], "w1:p2")
        self.assertEqual(rc_low, 11, (rc_low, out_low, err_low))
        self.assertEqual(w.prompt_calls(), [])
        # high->low task text containing JSON type: result must still render a task card
        inner = json.dumps({"type": "result", "objective": "补充支付幂等测试"})
        rc_h, out_h, err_h = self.run_env(w, ["ask", "w1:p2", inner, "--json"], "w1:p1")
        self.assertEqual(rc_h, 0, (out_h, err_h))
        p = self._last_prompt_to(w, "w1:p2")
        card, _ = _parse_card_block(p)
        self.assertEqual(card.get("type"), "task", card)
        self.assertIn("补充支付幂等测试", json.dumps(card, ensure_ascii=False))

    def test_ask_help_has_feedback_flag_within_line_cap_and_readme_documents_it(self):
        p = hao.build_parser()
        self.assertLessEqual(len(p.format_help().splitlines()), 40)
        import argparse
        ask_sp = next(sp for sa in p._actions if isinstance(sa, argparse._SubParsersAction)
                      for k, sp in sa.choices.items() if k == "ask")
        help_txt = ask_sp.format_help()
        self.assertLessEqual(len(help_txt.splitlines()), 40, help_txt)
        self.assertIn("--feedback", help_txt)
        readme = open(os.path.join(os.path.dirname(hao.__file__), "..", "README.md"), encoding="utf-8").read()
        self.assertIn("--feedback", readme)


class TestG3ReviewDeltaClosure(PR45Case):
    def test_pure_untrust_rejects_clear_role_and_occupied_blocked_name(self):
        # 1) --role "" explicit clear must NOT qualify for legacy blocked-name exemption
        w = self._seed_muse_trusted_pane()
        with mock.patch.object(hao, "_trust_gate", return_value=None):
            rc, out, err = self.run_world(
                w, ["name", "w1:p8", "muse", "--untrusted", "--role", "", "--json"],
                env={"HERDR_PANE_ID": None, "HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc, 2, (rc, out, err))
        self.assertNotIn("muse", (out + err).lower())
        self.assertEqual(w.pane("w1:p8")["label"], "hao-muse-developer-#trusted")
        self.assertIn("local|w1:p8", self._binding_keys())

        # 2) Blocked name requested for --untrusted that belongs to ANOTHER pane/agent
        # must still return fixed exit 2 without echo (not conflict exit 6 with name).
        w2 = self._seed_muse_trusted_pane()
        w2.panes[None].append({"pane_id": "w1:p9", "label": "hao-cursor-developer",
                               "agent": "claude", "cwd": "repo"})
        w2.agents[None].append({"pane_id": "w1:p9", "name": "cursor", "agent_status": "idle"})
        w2.widths["w1:p9"] = 120
        rc2, out2, err2 = self.run_world(
            w2, ["name", "w1:p8", "cursor", "--untrusted", "--json"],
            env={"HERDR_PANE_ID": None, "HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc2, 2, (rc2, out2, err2))
        self.assertNotIn("cursor", (out2 + err2).lower())
        self.assertEqual(w2.pane("w1:p8")["label"], "hao-muse-developer-#trusted")
        self.assertIn("local|w1:p8", self._binding_keys())
        renames = [c for c in w2.calls if tuple(c[1][:2]) in (("pane", "rename"), ("agent", "rename"))]
        self.assertEqual(renames, [], renames)

    def test_empty_pane_session_falls_back_to_agent_session(self):
        w = self.seed_into_state()
        w.pane("w1:p2")["agent_session"] = {}
        w.agent("w1:p2")["agent_session"]["value"] = "sess-real-agent-1"
        rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p2", "task pane empty session", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0, (out_a, err_a))
        rec = self._one_rec("cross_tier_downlink")
        # Only agent session changes; pane session stays empty dict
        w.agent("w1:p2")["agent_session"]["value"] = "sess-real-agent-2"
        rc_d, out_d, err_d = self.run_env(
            w, ["done", rec["token"], "--summary", "reply after agent-only session change", "--json"], "w1:p2")
        self.assertNotEqual(rc_d, 0, (out_d, err_d))
        self.assertNotIn("reply after agent-only session change", out_d)

    def test_session_appearing_after_dispatch_blocks_done_and_wait(self):
        # done stage
        w = self.seed_into_state()
        for h in (w.pane("w1:p2"), w.agent("w1:p2")):
            h["agent_session"] = {}
        rc_a, _, _ = self.run_env(w, ["ask", "w1:p2", "task initially no session", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0)
        rec = self._one_rec("cross_tier_downlink")
        for h in (w.pane("w1:p2"), w.agent("w1:p2")):
            h["agent_session"] = {"agent": "claude", "kind": "id", "source": "herdr:claude", "value": "sess-late-1"}
        rc_d, out_d, err_d = self.run_env(
            w, ["done", rec["token"], "--summary", "late session reply", "--json"], "w1:p2")
        self.assertNotEqual(rc_d, 0, (out_d, err_d))

        # wait stage (session appears consistently after done)
        w2 = self.seed_into_state()
        for h in (w2.pane("w1:p2"), w2.agent("w1:p2")):
            h["agent_session"] = {}
        rc_a2, _, _ = self.run_env(w2, ["ask", "w1:p2", "task initially no session 2", "--json"], "w1:p1")
        self.assertEqual(rc_a2, 0)
        rec2 = self._one_rec("cross_tier_downlink")
        rc_d2, _, _ = self.run_env(
            w2, ["done", rec2["token"], "--summary", "done under no session", "--json"], "w1:p2")
        self.assertEqual(rc_d2, 0)
        for h in (w2.pane("w1:p2"), w2.agent("w1:p2")):
            h["agent_session"] = {"agent": "claude", "kind": "id", "source": "herdr:claude", "value": "sess-late-2"}
        rc_w, out_w, err_w = self.run_env(
            w2, ["wait", "w1:p2", rec2["token"], "--timeout", "1", "--json"], "w1:p1")
        self.assertNotEqual(rc_w, 0, (out_w, err_w))
        self.assertNotIn("done under no session", out_w)

    def test_feedback_after_consume_rejects_regrant_and_target_session_change(self):
        # A: after consume tombstone, requester re-granted with new grant_id
        w = self.seed_into_state()
        rc1, out1, err1 = self.run_env(w, ["ask", "w1:p2", "first feedback subject", "--json"], "w1:p1")
        self.assertEqual(rc1, 0, (out1, err1))
        res_cid = None
        rec = self._one_rec("cross_tier_downlink")
        self.run_env(w, ["done", rec["token"], "--summary", "reply for feedback check", "--json"], "w1:p2")
        rc_w, out_w, err_w = self.run_env(w, ["wait", "w1:p2", rec["token"], "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc_w, 0, (out_w, err_w))
        res_cid = json.loads(out_w.strip().splitlines()[-1]).get("card_id")
        self.assertTrue(res_cid)

        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            old_tbl = led_mod.load_trust_bindings()
            old_rec = dict(old_tbl["bindings"]["local|w1:p1"])
            hao._trust_binding_remove("local", "w1:p1")
            fresh = led_mod.load_trust_bindings() or {
                "schema_version": 1, "salt": old_tbl["salt"], "bindings": {}}
            fresh["bindings"]["local|w1:p1"] = dict(old_rec, grant_id="9" * 32)
            led_mod.write_trust_bindings(fresh)
        n_before = len(w.prompt_calls())
        rc_fb, out_fb, err_fb = self.run_env(
            w, ["ask", "w1:p2", "重授信后引用旧结果", "--feedback", res_cid, "--json"], "w1:p1")
        self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
        self.assertEqual(len(w.prompt_calls()), n_before)

        # B: after consume tombstone, original target pane gets a new native session (same pane)
        w2 = self.seed_into_state()
        rc1b, _, _ = self.run_env(w2, ["ask", "w1:p2", "second feedback subject", "--json"], "w1:p1")
        self.assertEqual(rc1b, 0)
        rec_b = self._one_rec("cross_tier_downlink")
        self.run_env(w2, ["done", rec_b["token"], "--summary", "result B", "--json"], "w1:p2")
        rc_wb, out_wb, _ = self.run_env(w2, ["wait", "w1:p2", rec_b["token"], "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc_wb, 0)
        res_cid_b = json.loads(out_wb.strip().splitlines()[-1]).get("card_id")
        for h in (w2.pane("w1:p2"), w2.agent("w1:p2")):
            h["agent_session"]["value"] = "sess-target-replaced-after-result"
        n_before_b = len(w2.prompt_calls())
        rc_fbb, out_fbb, err_fbb = self.run_env(
            w2, ["ask", "w1:p2", "发给已被替换会话的接收方", "--feedback", res_cid_b, "--json"], "w1:p1")
        self.assertEqual(rc_fbb, 11, (rc_fbb, out_fbb, err_fbb))
        self.assertEqual(len(w2.prompt_calls()), n_before_b)

    def test_structured_card_decoded_fields_are_content_scanned(self):
        b = hao._boundary()
        marker = "秘密标记词"
        # Escaped in raw JSON text (\u79d8...), decoded inside card fields
        # Peer question case
        w = self.seed_into_state()
        raw_q = json.dumps({"question": marker}, ensure_ascii=True)
        self.assertNotIn(marker, raw_q)
        with mock.patch.object(b, "scan_root_secrets", side_effect=lambda s: marker in s):
            rc_q, out_q, err_q = self.run_env(w, ["ask", "w1:p4", raw_q, "--json"], "w1:p1")
        self.assertNotEqual(rc_q, 0, (out_q, err_q))
        self.assertEqual(w.prompt_calls(), [])

        # Cross-tier task list field case
        w2 = self.seed_into_state()
        raw_t = json.dumps({"objective": "普通公开目标", "constraints": [marker]}, ensure_ascii=True)
        self.assertNotIn(marker, raw_t)
        def fake_final_guard(s, deny, **kw):
            if marker in s:
                raise b.PolicyError("E_SECRET_REF_ONLY", None, "payload_scan")
            return True
        with mock.patch.object(b, "check_final_egress_payload", side_effect=fake_final_guard):
            rc_t, out_t, err_t = self.run_env(w2, ["ask", "w1:p2", raw_t, "--json"], "w1:p1")
        self.assertNotEqual(rc_t, 0, (out_t, err_t))
        self.assertEqual(w2.prompt_calls(), [])


class TestFeedbackAnchorTOCTOU(PR45Case):
    def test_feedback_target_identity_window_never_follows_new_session(self):
        for old_state in ("done", "consumed"):
            for change in ("none", "session", "terminal"):
                with self.subTest(old_state=old_state, change=change):
                    w = self.seed_into_state()
                    rc1, out1, err1 = self.run_env(
                        w, ["ask", "w1:p2", "subject for feedback toctou", "--json"], "w1:p1")
                    self.assertEqual(rc1, 0, (out1, err1))
                    rec = self._one_rec("cross_tier_downlink")
                    sid = rec.get("shortid") or rec.get("_shortid")
                    res_cid = "res-" + sid
                    rc_d, out_d, err_d = self.run_env(
                        w, ["done", rec["token"], "--summary", "body for toctou feedback", "--json"], "w1:p2")
                    self.assertEqual(rc_d, 0, (out_d, err_d))
                    if old_state == "consumed":
                        rc_w, _, _ = self.run_env(
                            w, ["wait", "w1:p2", rec["token"], "--timeout", "2", "--json"], "w1:p1")
                        self.assertEqual(rc_w, 0)
                    n_tasks_before = len(self.controlled_records())
                    n_prompts_before = len(w.prompt_calls())

                    orig_ck = hao._controlled_caller_kind
                    fired = [False]

                    def hooked_ck(p, _orig=orig_ck, _chg=change, _f=fired, _w=w):
                        if not _f[0]:
                            _f[0] = True
                            if _chg != "none":
                                for h in (_w.pane("w1:p2"), _w.agent("w1:p2")):
                                    if _chg == "session":
                                        h["agent_session"]["value"] = "sess-switched-between-samples"
                                    else:
                                        h["terminal_id"] = "term-switched-between-samples"
                        return _orig(p)

                    with mock.patch.object(hao, "_controlled_caller_kind", side_effect=hooked_ck):
                        rc_fb, out_fb, err_fb = self.run_env(
                            w, ["ask", "w1:p2", "验收反馈窗口测试", "--feedback", res_cid, "--json"], "w1:p1")
                    self.assertTrue(fired[0])
                    if change == "none":
                        self.assertEqual(rc_fb, 0, (out_fb, err_fb))
                        self.assertEqual(len(self.controlled_records()), n_tasks_before + 1)
                    else:
                        self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
                        self.assertEqual(len(self.controlled_records()), n_tasks_before)
                        self.assertEqual(len(w.prompt_calls()), n_prompts_before)


class TestPR45Round2Review(PR45Case):
    def test_feedback_refuses_process_or_label_change_with_same_terminal(self):
        for old_state in ("done", "consumed"):
            for mode in ("process_only_restart", "process_and_label_change"):
                with self.subTest(old_state=old_state, mode=mode):
                    w = self.seed_into_state()
                    for h in (w.pane("w1:p2"), w.agent("w1:p2")):
                        h["agent_session"] = {}
                        h["terminal_id"] = "term-shared-constant"
                    rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p2", "task for new member test", "--json"], "w1:p1")
                    self.assertEqual(rc_a, 0, (out_a, err_a))
                    rec = self._one_rec("cross_tier_downlink")
                    sid = rec.get("shortid") or rec.get("_shortid")
                    res_cid = "res-" + sid
                    self.run_env(w, ["done", rec["token"], "--summary", "reply from original member", "--json"], "w1:p2")
                    if old_state == "consumed":
                        rc_w, _, _ = self.run_env(w, ["wait", "w1:p2", rec["token"], "--timeout", "2", "--json"], "w1:p1")
                        self.assertEqual(rc_w, 0)
                    # Simulate process restart (change pids and start times)
                    base = self._proc_state["gen"]["w1:p2"]
                    base["a"] += 4444
                    base["s"] += 4444
                    base["start_a"] = "start-a-restarted-member"
                    base["start_s"] = "start-s-restarted-member"
                    if mode == "process_and_label_change":
                        w.agent("w1:p2")["name"] = "newcomer"
                        w.pane("w1:p2")["label"] = "hao-newcomer-factchecker"
                    n_prompts = len(w.prompt_calls())
                    n_recs = len(self.controlled_records())
                    rc_fb, out_fb, err_fb = self.run_env(
                        w, ["ask", "w1:p2", "旧成员验收反馈", "--feedback", res_cid, "--json"], "w1:p1")
                    self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
                    self.assertEqual(len(w.prompt_calls()), n_prompts)
                    self.assertEqual(len(self.controlled_records()), n_recs)

    def test_feedback_unchanged_target_still_allowed(self):
        w = self.seed_into_state()
        self.run_env(w, ["ask", "w1:p2", "positive feedback control", "--json"], "w1:p1")
        rec = self._one_rec("cross_tier_downlink")
        sid = rec.get("shortid") or rec.get("_shortid")
        self.run_env(w, ["done", rec["token"], "--summary", "original reply", "--json"], "w1:p2")
        res_cid = "res-" + sid
        rc_fb, out_fb, err_fb = self.run_env(
            w, ["ask", "w1:p2", "验收通过，请收尾", "--feedback", res_cid, "--json"], "w1:p1")
        self.assertEqual(rc_fb, 0, (out_fb, err_fb))

    def test_feedback_refuses_trusted_target_regrant(self):
        for old_state in ("done", "consumed"):
            with self.subTest(old_state=old_state):
                w = self.seed_into_state()
                rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p4", "peer task for regrant test", "--json"], "w1:p1")
                self.assertEqual(rc_a, 0, (out_a, err_a))
                rec = self._one_rec("trusted_peer")
                sid = rec.get("shortid") or rec.get("_shortid")
                res_cid = "res-" + sid
                self.run_env(w, ["done", rec["token"], "--summary", "peer reply", "--json"], "w1:p4")
                if old_state == "consumed":
                    self.run_env(w, ["wait", "w1:p4", rec["token"], "--timeout", "2", "--json"], "w1:p1")
                with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
                    old_tbl = led_mod.load_trust_bindings()
                    old_rec = dict(old_tbl["bindings"]["local|w1:p4"])
                    hao._trust_binding_remove("local", "w1:p4")
                    fresh = led_mod.load_trust_bindings() or {
                        "schema_version": 1, "salt": old_tbl["salt"], "bindings": {}}
                    fresh["bindings"]["local|w1:p4"] = dict(old_rec, grant_id="7" * 32)
                    led_mod.write_trust_bindings(fresh)
                n_prompts = len(w.prompt_calls())
                rc_fb, out_fb, err_fb = self.run_env(
                    w, ["ask", "w1:p4", "反馈给重授信接收方", "--feedback", res_cid, "--json"], "w1:p1")
                self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
                self.assertEqual(len(w.prompt_calls()), n_prompts)

    def test_feedback_refuses_cleared_agent_name_with_same_label(self):
        w = self.seed_into_state()
        rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p2", "task before name clear", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0, (out_a, err_a))
        rec = self._one_rec("cross_tier_downlink")
        sid = rec.get("shortid") or rec.get("_shortid")
        res_cid = "res-" + sid
        self.run_env(w, ["done", rec["token"], "--summary", "reply before name clear", "--json"], "w1:p2")
        for cleared in (None, ""):
            with self.subTest(cleared=cleared):
                w.agent("w1:p2")["name"] = cleared
                n_prompts = len(w.prompt_calls())
                n_recs = len(self.controlled_records())
                rc_fb, out_fb, err_fb = self.run_env(
                    w, ["ask", "w1:p2", "名称被清空后的反馈", "--feedback", res_cid, "--json"], "w1:p1")
                self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
                self.assertEqual(len(w.prompt_calls()), n_prompts)
                self.assertEqual(len(self.controlled_records()), n_recs)

    def test_done_locates_task_across_different_ledger_dirs_both_ways(self):
        fake_tmp_d1 = os.path.join(os.path.dirname(os.path.realpath(self.state)), "fake-tmp-d1")
        os.makedirs(fake_tmp_d1, mode=0o700, exist_ok=True)
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp_d1):
            # Direction 1: requester has custom dir A (self.state); peer has custom env B != A
            w = self.seed_into_state()
            peer_dir = os.path.join(os.path.dirname(os.path.realpath(self.state)), "peer-custom-tasks")
            os.makedirs(peer_dir, mode=0o700, exist_ok=True)
            rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p2", "cross ledger task A", "--json"], "w1:p1")
            self.assertEqual(rc_a, 0, (out_a, err_a))
            rec = self._one_rec("cross_tier_downlink")
            sid = rec.get("shortid") or rec.get("_shortid")
            p = [x for x in w.prompt_calls() if x[1] == "w1:p2"][-1][2]
            self.assertNotIn(rec["token"], p)
            self.assertNotIn("HAO_STATE_DIR", p)
            self.assertNotIn(os.path.realpath(self.state), p)
            self.assertNotIn("hao done", p)
            cmd_lines = [_done_cmd_line(p)]
            self.assertEqual(len(cmd_lines), 1, p)
            argv_line = shlex.split(cmd_lines[0])
            self.assertEqual(argv_line[0], "python3", argv_line)
            self.assertEqual(argv_line[argv_line.index("done") + 1], sid, (argv_line, sid))
            rc_d, out_d, err_d = self.run_world(
                w, ["done", argv_line[argv_line.index("done") + 1], "--summary", "cross-dir reply works", "--json"],
                env={"HERDR_PANE_ID": "w1:p2", "HAO_STATE_DIR": peer_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_d, 0, (out_d, err_d))
            self.assertFalse(os.path.exists(os.path.join(peer_dir, sid + ".json")),
                             "peer's own ledger must not receive the done record")
            rc_w, out_w, err_w = self.run_world(
                w, ["wait", "w1:p2", rec["token"], "--timeout", "1", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": self.state, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_w, 0, (out_w, err_w))
            self.assertIn("cross-dir reply works", out_w)

            # Direction 2: task lives in DEFAULT user dir (fake tmp root); peer uses custom HAO_STATE_DIR
            fake_tmp = os.path.join(os.path.dirname(os.path.realpath(self.state)), "fake-tmp-root")
            os.makedirs(fake_tmp, mode=0o700, exist_ok=True)
            with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
                uid = getattr(os, "getuid", lambda: "user")()
                default_dir = os.path.join(fake_tmp, f"hao-{uid}", "tasks")
                os.makedirs(default_dir, mode=0o700, exist_ok=True)
                # Seed bindings into default dir
                w_def = R.World(
                    seed_fixture=False,
                    local_panes=[
                        {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted", "agent": "claude", "cwd": "repo"},
                        {"pane_id": "w1:p2", "label": "hao-birch-developer", "agent": "claude", "cwd": "repo"},
                    ],
                    local_agents=[
                        {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
                        {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
                    ],
                    widths={"w1:p1": 120, "w1:p2": 120})
                with mock.patch.dict(os.environ, {"HAO_STATE_DIR": default_dir}):
                    os.environ.pop("HERDR_PANE_ID", None)
                    w_def.seed_fixture = True
                    R._seed_fixture_bindings(w_def)
                # Dispatch in default dir (HAO_STATE_DIR unset -> default_dir)
                env_req = {"HERDR_PANE_ID": "w1:p1"}
                with mock.patch.dict(os.environ, {"HAO_STATE_DIR": default_dir}):
                    # run_world sets env HAO_STATE_DIR from dict; pop inside e via explicit None value
                    rc_d2, out_d2, err_d2 = self.run_world(
                        w_def, ["ask", "w1:p2", "task in default dir", "--json"],
                        env={"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": None, "HAO_STATE_DIR": None})
                # Find task record inside default_dir
                dfiles = [f for f in os.listdir(default_dir) if f.endswith(".json")]
                self.assertTrue(dfiles, (default_dir, out_d2, err_d2))
                with open(os.path.join(default_dir, dfiles[0]), encoding="utf-8") as fh:
                    rdef = json.load(fh)
                tok_def = rdef["token"]
                # Peer runs done with custom HAO_STATE_DIR=peer_dir (not default)
                p_def = [x for x in w_def.prompt_calls() if x[1] == "w1:p2"][-1][2]
                cl_def = [_done_cmd_line(p_def)]
                self.assertEqual(len(cl_def), 1, p_def)
                argv_def = shlex.split(cl_def[0])
                self.assertEqual(argv_def[0], "python3", argv_def)
                self.assertEqual(argv_def[argv_def.index("done") + 1], os.path.basename(dfiles[0])[:-5], (argv_def, dfiles))
                with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
                    rc_p, out_p, err_p = self.run_world(
                        w_def, ["done", argv_def[argv_def.index("done") + 1], "--summary", "default dir located reply", "--json"],
                        env={"HERDR_PANE_ID": "w1:p2", "HAO_STATE_DIR": peer_dir, "HAO_EGRESS_CONFIG": None})
                self.assertEqual(rc_p, 0, (out_p, err_p))
                self.assertFalse(os.path.exists(os.path.join(peer_dir, os.path.basename(dfiles[0]))))
                with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
                    rc_wq, out_wq, err_wq = self.run_world(
                        w_def, ["wait", "w1:p2", tok_def, "--timeout", "1", "--json"],
                        env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": None, "HAO_EGRESS_CONFIG": None})
                self.assertEqual(rc_wq, 0, (out_wq, err_wq))
                self.assertIn("default dir located reply", out_wq)

    def test_done_locates_two_unrelated_custom_dirs_and_cleans_pointer(self):
        fake_tmp = os.path.join(os.path.dirname(os.path.realpath(self.state)), "fake-tmp-ptr")
        alpha_dir = os.path.join(fake_tmp, "alpha_caller")
        beta_dir = os.path.join(fake_tmp, "beta_recv")
        os.makedirs(alpha_dir, mode=0o700, exist_ok=True)
        os.chmod(alpha_dir, 0o700)
        os.makedirs(beta_dir, mode=0o700, exist_ok=True)
        os.chmod(beta_dir, 0o700)
        uid = getattr(os, "getuid", lambda: "user")()
        default_dir = os.path.join(fake_tmp, f"hao-{uid}", "tasks")
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            w = R.World(
                seed_fixture=False,
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted", "agent": "claude", "cwd": "repo"},
                    {"pane_id": "w1:p2", "label": "hao-birch-developer", "agent": "claude", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
                    {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
                ],
                widths={"w1:p1": 120, "w1:p2": 120})
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
                os.environ.pop("HERDR_PANE_ID", None)
                w.seed_fixture = True
                R._seed_fixture_bindings(w)
            w.seed_fixture = False

            # Case A: requester in custom alpha_dir; receiver with HAO_STATE_DIR unset
            rc_a1, out_a1, err_a1 = self.run_world(
                w, ["ask", "w1:p2", "unrelated custom dirs case A", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_a1, 0, (out_a1, err_a1))
            files_a = []
            for fn in os.listdir(alpha_dir):
                if not fn.endswith(".json"):
                    continue
                with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                    rr = json.load(fh)
                if isinstance(rr, dict) and rr.get("status") == "running":
                    files_a.append(rr.get("shortid"))
            self.assertEqual(len(files_a), 1, (alpha_dir, os.listdir(alpha_dir)))
            sid_a = files_a[0]
            ptr_a = os.path.join(default_dir, ".loc-" + sid_a)
            p_a = [x for x in w.prompt_calls() if x[1] == "w1:p2"][-1][2]
            cmd_a = [_done_cmd_line(p_a)]
            self.assertEqual(len(cmd_a), 1, p_a)
            argv_a = _done_shortid_arg(p_a)
            self.assertEqual(argv_a, sid_a)
            rc_d1, out_d1, err_d1 = self.run_world(
                w, ["done", argv_a, "--summary", "case A cross custom ok", "--json"],
                env={"HERDR_PANE_ID": "w1:p2", "HAO_STATE_DIR": None, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_d1, 0, (out_d1, err_d1))
            self.assertFalse(os.path.exists(ptr_a), "pointer must be removed once done")
            self.assertFalse(os.path.exists(os.path.join(default_dir, sid_a + ".json")))
            with open(os.path.join(alpha_dir, sid_a + ".json"), encoding="utf-8") as fh:
                rec_a = json.load(fh)
            self.assertEqual(rec_a.get("status"), "done")
            self.assertEqual(rec_a.get("summary"), "case A cross custom ok")
            rc_w1, out_w1, err_w1 = self.run_world(
                w, ["wait", "w1:p2", sid_a, "--timeout", "1", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_w1, 0, (out_w1, err_w1))
            self.assertIn("case A cross custom ok", out_w1)

            # Case B: requester alpha_dir; receiver unrelated custom beta_dir (neither sibling tasks)
            rc_a2, out_a2, err_a2 = self.run_world(
                w, ["ask", "w1:p2", "unrelated custom dirs case B", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_a2, 0, (out_a2, err_a2))
            files_b = []
            for fn in os.listdir(alpha_dir):
                if not fn.endswith(".json"):
                    continue
                with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                    rr = json.load(fh)
                if isinstance(rr, dict) and rr.get("status") == "running" and rr.get("shortid") != sid_a:
                    files_b.append(rr.get("shortid"))
            self.assertEqual(len(files_b), 1, (alpha_dir, os.listdir(alpha_dir)))
            sid_b = files_b[0]
            ptr_b = os.path.join(default_dir, ".loc-" + sid_b)
            p_b = [x for x in w.prompt_calls() if x[1] == "w1:p2"][-1][2]
            argv_b = _done_shortid_arg(p_b)
            rc_d2, out_d2, err_d2 = self.run_world(
                w, ["done", argv_b, "--summary", "case B cross custom ok", "--json"],
                env={"HERDR_PANE_ID": "w1:p2", "HAO_STATE_DIR": beta_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_d2, 0, (out_d2, err_d2))
            self.assertEqual(os.listdir(beta_dir), [], "receiver beta_dir must stay completely untouched")
            self.assertFalse(os.path.exists(ptr_b), "pointer must be removed after done")
            rc_w2, out_w2, err_w2 = self.run_world(
                w, ["wait", "w1:p2", sid_b, "--timeout", "1", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_w2, 0, (out_w2, err_w2))
            self.assertIn("case B cross custom ok", out_w2)

    def test_locator_pointer_rejects_symlink_and_group_readable(self):
        fake_tmp = os.path.join(os.path.dirname(os.path.realpath(self.state)), "fake-tmp-ptr-sec")
        alpha_dir = os.path.join(fake_tmp, "alpha_priv")
        os.makedirs(alpha_dir, mode=0o700, exist_ok=True)
        os.chmod(alpha_dir, 0o700)
        uid = getattr(os, "getuid", lambda: "user")()
        default_dir = os.path.join(fake_tmp, f"hao-{uid}", "tasks")
        os.makedirs(default_dir, mode=0o700, exist_ok=True)
        os.chmod(default_dir, 0o700)
        led = led_mod
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            self.assertTrue(hasattr(led, "read_locator_target"), "read_locator_target helper missing")
            self.assertTrue(hasattr(led, "write_locator_pointer"), "write_locator_pointer helper missing")
            # Symlink pointer must be rejected even if contents point to valid dir
            valid_target = json.dumps({"shortid": "abcdef123456", "dir": os.path.realpath(alpha_dir)}).encode()
            real_file = os.path.join(default_dir, "real-target.json")
            with open(real_file, "wb") as fh:
                fh.write(valid_target)
            os.chmod(real_file, 0o600)
            sym_ptr = os.path.join(default_dir, ".loc-abcdef123456")
            os.symlink(real_file, sym_ptr)
            self.assertIsNone(led.read_locator_target("abcdef123456"))
            os.unlink(sym_ptr)
            # Group-readable pointer must be rejected
            fd = os.open(sym_ptr, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.write(fd, valid_target)
            os.close(fd)
            os.chmod(sym_ptr, 0o644)
            self.assertIsNone(led.read_locator_target("abcdef123456"))
            # Proper 0600 regular pointer is accepted
            os.chmod(sym_ptr, 0o600)
            self.assertEqual(led.read_locator_target("abcdef123456"), os.path.realpath(alpha_dir))
            # write_locator_pointer writes 0600 and removes cleanly
            os.unlink(sym_ptr)
            self.assertTrue(led.write_locator_pointer("abcdef123456", alpha_dir))
            wp = os.path.join(default_dir, ".loc-abcdef123456")
            self.assertTrue(os.path.isfile(wp))
            self.assertEqual(oct(os.stat(wp).st_mode & 0o777), "0o600")
            self.assertEqual(led.read_locator_target("abcdef123456"), os.path.realpath(alpha_dir))
            led.remove_locator_pointer("abcdef123456")
            self.assertFalse(os.path.exists(wp))
            # Target dir with permissive 0755 mode must be rejected
            os.chmod(alpha_dir, 0o755)
            self.assertIsNone(led.read_locator_target("abcdef123456"))
            os.chmod(alpha_dir, 0o700)

    def test_feedback_refuses_change_between_precheck_and_dispatch(self):
        # Hook 1: after read-only precheck (at _controlled_caller_kind) -> before second sample & L2
        # Hook 2: inside L2 at _recheck_caller_grant(in_trust_lock=True) -> before target verify & prompt
        for old_state in ("done", "consumed"):
            for stage in ("after_precheck", "inside_l2"):
                for change in ("process_restart", "name_cleared"):
                    with self.subTest(old_state=old_state, stage=stage, change=change):
                        w = self.seed_into_state()
                        rc_a, out_a, err_a = self.run_env(w, ["ask", "w1:p2", "window anchor task", "--json"], "w1:p1")
                        self.assertEqual(rc_a, 0, (out_a, err_a))
                        rec = self._one_rec("cross_tier_downlink")
                        sid = rec.get("shortid") or rec.get("_shortid")
                        res_cid = "res-" + sid
                        self.run_env(w, ["done", rec["token"], "--summary", "window anchor reply", "--json"], "w1:p2")
                        if old_state == "consumed":
                            self.run_env(w, ["wait", "w1:p2", rec["token"], "--timeout", "2", "--json"], "w1:p1")

                        fired = [False]
                        after_ck = [False]

                        def mutate_target():
                            if change == "process_restart":
                                base = self._proc_state["gen"]["w1:p2"]
                                base["a"] += 5555
                                base["s"] += 5555
                                base["start_a"] = "start-a-window-new"
                                base["start_s"] = "start-s-window-new"
                            else:
                                w.agent("w1:p2")["name"] = None

                        orig_ck = hao._controlled_caller_kind
                        orig_rcg = hao._recheck_caller_grant

                        def hooked_ck(p, _orig=orig_ck):
                            after_ck[0] = True
                            if stage == "after_precheck" and not fired[0]:
                                fired[0] = True
                                mutate_target()
                            return _orig(p)

                        def hooked_rcg(*a, **kw):
                            if stage == "inside_l2" and after_ck[0] and not fired[0]:
                                fired[0] = True
                                mutate_target()
                            return orig_rcg(*a, **kw)

                        n_prompts = len(w.prompt_calls())
                        n_recs = len(self.controlled_records())
                        with mock.patch.object(hao, "_controlled_caller_kind", side_effect=hooked_ck), \
                                mock.patch.object(hao, "_recheck_caller_grant", side_effect=hooked_rcg):
                            rc_fb, out_fb, err_fb = self.run_env(
                                w, ["ask", "w1:p2", "窗口内锚点反馈", "--feedback", res_cid, "--json"], "w1:p1")
                        self.assertTrue(fired[0], (stage, change))
                        self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
                        self.assertEqual(len(w.prompt_calls()), n_prompts)
                        self.assertEqual(len(self.controlled_records()), n_recs)

        # Trusted peer re-grant after read-only precheck (outside L2 hook so lock never re-enters)
        for old_state in ("done", "consumed"):
            with self.subTest(kind="trusted_peer", old_state=old_state):
                w = self.seed_into_state()
                self.run_env(w, ["ask", "w1:p4", "trusted window regrant task", "--json"], "w1:p1")
                rec = self._one_rec("trusted_peer")
                sid = rec.get("shortid") or rec.get("_shortid")
                res_cid = "res-" + sid
                self.run_env(w, ["done", rec["token"], "--summary", "trusted window reply", "--json"], "w1:p4")
                if old_state == "consumed":
                    self.run_env(w, ["wait", "w1:p4", rec["token"], "--timeout", "2", "--json"], "w1:p1")
                orig_ck = hao._controlled_caller_kind
                fired = [False]

                def hooked_regrant_ck(p, _orig=orig_ck):
                    if not fired[0]:
                        fired[0] = True
                        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
                            tbl = led_mod.load_trust_bindings()
                            k = "local|w1:p4"
                            old_r = dict(tbl["bindings"][k])
                            hao._trust_binding_remove("local", "w1:p4")
                            fresh = led_mod.load_trust_bindings() or {"schema_version": 1, "salt": tbl["salt"], "bindings": {}}
                            fresh["bindings"][k] = dict(old_r, grant_id="8" * 32)
                            led_mod.write_trust_bindings(fresh)
                    return _orig(p)

                n_prompts = len(w.prompt_calls())
                n_recs = len(self.controlled_records())
                with mock.patch.object(hao, "_controlled_caller_kind", side_effect=hooked_regrant_ck):
                    rc_fb, out_fb, err_fb = self.run_env(
                        w, ["ask", "w1:p4", "重授信窗口反馈", "--feedback", res_cid, "--json"], "w1:p1")
                self.assertTrue(fired[0])
                self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
                self.assertEqual(len(w.prompt_calls()), n_prompts)
                self.assertEqual(len(self.controlled_records()), n_recs)

    def test_feedback_refuses_legacy_tombstone_missing_process_or_name_anchor(self):
        for drop_kind in ("process", "agent_name", "trusted_grant"):
            with self.subTest(drop_kind=drop_kind):
                target = "w1:p4" if drop_kind == "trusted_grant" else "w1:p2"
                expected_kind = "trusted_peer" if drop_kind == "trusted_grant" else "cross_tier_downlink"
                w = self.seed_into_state()
                self.run_env(w, ["ask", target, "legacy tombstone task", "--json"], "w1:p1")
                rec = self._one_rec(expected_kind)
                sid = rec.get("shortid")
                res_cid = "res-" + sid
                self.run_env(w, ["done", rec["token"], "--summary", "legacy tombstone reply", "--json"], target)
                self.run_env(w, ["wait", target, rec["token"], "--timeout", "2", "--json"], "w1:p1")
                # Rewrite tombstone to exact pre-TC-15 legacy shape (no target_anchor / target_agent_name / ...)
                tpath = os.path.join(self.state, sid + ".json")
                with open(tpath, encoding="utf-8") as fh:
                    tomb = json.load(fh)
                legacy_keys = (
                    "record_kind", "target", "target_pane", "machine", "target_machine",
                    "caller_pane", "caller_grant_id", "target_grant_id", "target_label",
                    "target_terminal_id", "target_session_digest")
                legacy = {k: tomb.get(k) for k in legacy_keys if k in tomb}
                if drop_kind == "trusted_grant":
                    legacy.pop("target_grant_id", None)
                legacy.update({
                    "shortid": sid, "status": "consumed",
                    "consumed_at": time.time(), "updated": time.time(), "token": None,
                })
                with open(tpath, "w", encoding="utf-8") as fh:
                    json.dump(legacy, fh)
                # Same terminal & label, simulate restarted process on low side too
                base = self._proc_state["gen"][target]
                base["a"] += 7777
                base["s"] += 7777
                base["start_a"] = "legacy-restarted-start-a"
                base["start_s"] = "legacy-restarted-start-s"
                n_prompts = len(w.prompt_calls())
                n_recs = len(self.controlled_records())
                rc_fb, out_fb, err_fb = self.run_env(
                    w, ["ask", target, "历史墓碑反馈应拒绝", "--feedback", res_cid, "--json"], "w1:p1")
                self.assertEqual(rc_fb, 11, (rc_fb, out_fb, err_fb))
                self.assertEqual(len(w.prompt_calls()), n_prompts)
                self.assertEqual(len(self.controlled_records()), n_recs)

    def test_cross_dir_done_preserves_receiver_records_and_created_at_matches(self):
        fake_tmp = os.path.join(os.path.dirname(os.path.realpath(self.state)), "fake-tmp-cd-post")
        alpha_dir = os.path.join(fake_tmp, "caller-custom-ledger")
        beta_dir = os.path.join(fake_tmp, "receiver-custom-ledger")
        os.makedirs(alpha_dir, mode=0o700, exist_ok=True)
        os.chmod(alpha_dir, 0o700)
        os.makedirs(beta_dir, mode=0o700, exist_ok=True)
        os.chmod(beta_dir, 0o700)
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            w = R.World(
                seed_fixture=False,
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted", "agent": "claude", "cwd": "repo"},
                    {"pane_id": "w1:p2", "label": "hao-birch-developer", "agent": "claude", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
                    {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
                ],
                widths={"w1:p1": 120, "w1:p2": 120})
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
                os.environ.pop("HERDR_PANE_ID", None)
                w.seed_fixture = True
                R._seed_fixture_bindings(w)
            w.seed_fixture = False

            # Pre-existing cancelled ordinary record in receiver's own beta_dir (eligible for tidy)
            old_sid = "aaaaaaaaaaaa"
            old_rec = {
                "shortid": old_sid, "status": "cancelled", "target": "w1:p2", "pane": "w1:p2",
                "created": time.time() - 8000, "updated": time.time() - 7200,
                "cancelled_at": time.time() - 7200, "summary": None,
            }
            old_path = os.path.join(beta_dir, old_sid + ".json")
            with open(old_path, "w", encoding="utf-8") as fh:
                json.dump(old_rec, fh)
            with open(old_path, "rb") as fh:
                before_bytes = fh.read()

            # Task 1: cross-dir done --json then wait --json -> created_at equal & equals done_at, receiver preserved
            rc1, out1, err1 = self.run_world(
                w, ["ask", "w1:p2", "created-at consistency task 1", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc1, 0, (out1, err1))
            run1 = []
            for fn in os.listdir(alpha_dir):
                if not fn.endswith(".json"):
                    continue
                with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                    rr = json.load(fh)
                if isinstance(rr, dict) and rr.get("status") == "running":
                    run1.append(rr.get("shortid"))
            self.assertEqual(len(run1), 1, (run1, os.listdir(alpha_dir)))
            sid1 = run1[0]
            fixed_ts1 = time.time() + 25
            with mock.patch("time.time", return_value=fixed_ts1):
                rc_d1, out_d1, err_d1 = self.run_world(
                    w, ["done", sid1, "--summary", "consistency body one", "--json"],
                    env={"HERDR_PANE_ID": "w1:p2", "HAO_STATE_DIR": beta_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_d1, 0, (out_d1, err_d1))
            self.assertEqual(_read_bytes(old_path), before_bytes,
                             "outer tidy must NOT delete cancelled records in receiver ledger")
            d_json1 = json.loads(out_d1.strip().splitlines()[-1])
            self.assertEqual(d_json1.get("type"), "result")
            # Check committed done_at equals fixed_ts1
            with open(os.path.join(alpha_dir, sid1 + ".json"), encoding="utf-8") as fh:
                rec_done1 = json.load(fh)
            self.assertEqual(rec_done1.get("done_at"), fixed_ts1)
            expect_iso1 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(fixed_ts1))
            self.assertEqual(d_json1.get("created_at"), expect_iso1, (d_json1, rec_done1.get("created")))

            rc_w1, out_w1, err_w1 = self.run_world(
                w, ["wait", "w1:p2", rec_done1["token"], "--timeout", "2", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_w1, 0, (out_w1, err_w1))
            w_json1 = json.loads(out_w1.strip().splitlines()[-1])
            self.assertEqual(w_json1.get("created_at"), d_json1.get("created_at"), (w_json1, d_json1))

            # Task 2: wait WITHOUT --json still carries identical created_at
            rc2, out2, err2 = self.run_world(
                w, ["ask", "w1:p2", "created-at consistency task 2", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc2, 0, (out2, err2))
            sids_now = []
            for fn in os.listdir(alpha_dir):
                if not fn.endswith(".json"):
                    continue
                with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                    rr = json.load(fh)
                if isinstance(rr, dict) and rr.get("status") == "running" and rr.get("shortid") != sid1:
                    sids_now.append(rr.get("shortid"))
            self.assertEqual(len(sids_now), 1, (sids_now, os.listdir(alpha_dir)))
            sid2 = sids_now[0]
            fixed_ts2 = time.time() + 31
            with mock.patch("time.time", return_value=fixed_ts2):
                rc_d2, out_d2, err_d2 = self.run_world(
                    w, ["done", sid2, "--summary", "consistency body two", "--json"],
                    env={"HERDR_PANE_ID": "w1:p2", "HAO_STATE_DIR": beta_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_d2, 0, (out_d2, err_d2))
            self.assertEqual(_read_bytes(old_path), before_bytes)
            d_json2 = json.loads(out_d2.strip().splitlines()[-1])
            expect_iso2 = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(fixed_ts2))
            self.assertEqual(d_json2.get("created_at"), expect_iso2)
            rc_w2, out_w2, err_w2 = self.run_world(
                w, ["wait", "w1:p2", sid2, "--timeout", "2"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_w2, 0, (out_w2, err_w2))
            w_nojson = json.loads(out_w2.strip().splitlines()[-1])
            self.assertEqual(w_nojson.get("created_at"), expect_iso2, (w_nojson, out_w2))
            self.assertEqual(w_nojson.get("created_at"), d_json2.get("created_at"))

    def _make_isolated_ptr_env(self):
        fake_tmp = os.path.join(os.path.dirname(os.path.realpath(self.state)), "fake-tmp-tc18")
        alpha_dir = os.path.join(fake_tmp, "alpha-custom-ledger")
        beta_dir = os.path.join(fake_tmp, "beta-custom-ledger")
        for d in (fake_tmp, alpha_dir, beta_dir):
            os.makedirs(d, mode=0o700, exist_ok=True)
            os.chmod(d, 0o700)
        uid = getattr(os, "getuid", lambda: "user")()
        default_dir = os.path.join(fake_tmp, f"hao-{uid}", "tasks")
        return fake_tmp, alpha_dir, beta_dir, default_dir

    def _seed_alpha_world(self, alpha_dir):
        w = R.World(
            seed_fixture=False,
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted", "agent": "claude", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-birch-developer", "agent": "claude", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
            ],
            widths={"w1:p1": 120, "w1:p2": 120})
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
            os.environ.pop("HERDR_PANE_ID", None)
            w.seed_fixture = True
            R._seed_fixture_bindings(w)
        w.seed_fixture = False
        return w

    def test_pointer_strict_modes_reject_0400_0700_ptr_and_0500_dirs(self):
        fake_tmp, alpha_dir, beta_dir, default_dir = self._make_isolated_ptr_env()
        led = led_mod
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            self.assertTrue(led.write_locator_pointer("abcdef123456", alpha_dir))
            ptr = os.path.join(default_dir, ".loc-abcdef123456")
            self.assertEqual(oct(os.stat(ptr).st_mode & 0o7777), "0o600")
            self.assertEqual(oct(os.stat(default_dir).st_mode & 0o7777), "0o700")
            self.assertEqual(led.read_locator_target("abcdef123456"), os.path.realpath(alpha_dir))
            for bad_mode in (0o400, 0o700, 0o644):
                os.chmod(ptr, bad_mode)
                self.assertIsNone(led.read_locator_target("abcdef123456"), oct(bad_mode))
            os.chmod(ptr, 0o600)
            self.assertEqual(led.read_locator_target("abcdef123456"), os.path.realpath(alpha_dir))
            for bad_dir_mode in (0o500, 0o750, 0o755):
                os.chmod(alpha_dir, bad_dir_mode)
                self.assertIsNone(led.read_locator_target("abcdef123456"), oct(bad_dir_mode))
            os.chmod(alpha_dir, 0o700)
            os.chmod(default_dir, 0o500)
            self.assertIsNone(led.read_locator_target("abcdef123456"))
            self.assertFalse(led.write_locator_pointer("123456abcdef", alpha_dir))
            os.chmod(default_dir, 0o700)
            self.assertEqual(led.read_locator_target("abcdef123456"), os.path.realpath(alpha_dir))

    def test_pointer_publish_failure_aborts_dispatch_zero_prompt_and_recovers(self):
        fake_tmp, alpha_dir, beta_dir, default_dir = self._make_isolated_ptr_env()
        w = self._seed_alpha_world(alpha_dir)
        # Pre-existing unrelated record in alpha_dir must not be touched
        pre_path = os.path.join(alpha_dir, "bbbbbbbbbbbb.json")
        with open(pre_path, "w", encoding="utf-8") as fh:
            json.dump({"shortid": "bbbbbbbbbbbb", "status": "cancelled", "target": "w1:p5",
                       "created": time.time() - 9000, "updated": time.time() - 9000,
                       "cancelled_at": time.time() - 9000}, fh)
        with open(pre_path, "rb") as fh:
            pre_bytes = fh.read()

        orig_link = os.link

        def fail_only_ptr_link(src, dst, *a, **kw):
            if os.path.basename(str(dst)).startswith(".loc-"):
                raise OSError("simulated locator pointer publish failure")
            return orig_link(src, dst, *a, **kw)

        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            n_prompts = len(w.prompt_calls())
            with mock.patch("os.link", side_effect=fail_only_ptr_link):
                rc, out, err = self.run_world(
                    w, ["ask", "w1:p2", "pointer failure dispatch test", "--json"],
                    env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertNotEqual(rc, 0, (rc, out, err))
            self.assertEqual(len(w.prompt_calls()), n_prompts, "no prompt may be sent when pointer publish fails")
            with open(pre_path, "rb") as fh:
                self.assertEqual(fh.read(), pre_bytes, "pre-existing record must be untouched")
            running_recs = []
            for fn in os.listdir(alpha_dir):
                if fn.endswith(".json"):
                    with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                        rec = json.load(fh)
                    if isinstance(rec, dict) and rec.get("status") == "running":
                        running_recs.append(rec)
            self.assertEqual(running_recs, [], "no running record left after failed pointer publish")
            leftover_ptrs = [f for f in os.listdir(default_dir) if f.startswith(".loc-")] if os.path.isdir(default_dir) else []
            self.assertEqual(leftover_ptrs, [], "no partial/stale pointer left behind")

            # Immediate retry after cause removed must succeed end-to-end
            rc2, out2, err2 = self.run_world(
                w, ["ask", "w1:p2", "retry after pointer failure", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc2, 0, (out2, err2))
            run_sids = []
            for fn in os.listdir(alpha_dir):
                if fn.endswith(".json"):
                    with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                        rec = json.load(fh)
                    if isinstance(rec, dict) and rec.get("status") == "running":
                        run_sids.append(rec)
            self.assertEqual(len(run_sids), 1, run_sids)
            rec1 = run_sids[0]
            rc_d, out_d, err_d = self.run_world(
                w, ["done", rec1["shortid"], "--summary", "delivered after retry", "--json"],
                env={"HERDR_PANE_ID": "w1:p2", "HAO_STATE_DIR": beta_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_d, 0, (out_d, err_d))
            self.assertFalse(os.path.exists(os.path.join(default_dir, ".loc-" + rec1["shortid"])))

            # Default-ledger task record needs no pointer: create_controlled_exclusive succeeds
            os.makedirs(default_dir, mode=0o700, exist_ok=True)
            os.chmod(default_dir, 0o700)
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": default_dir}):
                with mock.patch("os.link", side_effect=fail_only_ptr_link):
                    drec = led_mod.Ledger().create_controlled_exclusive(
                        "c123456789ab", {"status": "running", "token": "hao-" + "1" * 16})
                self.assertEqual(drec["shortid"], "c123456789ab")
            self.assertTrue(os.path.exists(os.path.join(default_dir, "c123456789ab.json")))
            self.assertFalse(os.path.exists(os.path.join(default_dir, ".loc-c123456789ab")))

    def test_clean_all_expired_removes_pointer_only_on_actual_removal(self):
        fake_tmp, alpha_dir, beta_dir, default_dir = self._make_isolated_ptr_env()
        w = self._seed_alpha_world(alpha_dir)
        led = led_mod
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            rc, out, err = self.run_world(
                w, ["ask", "w1:p2", "cleanup pointer test", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc, 0, (out, err))
            run1 = []
            for fn in os.listdir(alpha_dir):
                if fn.endswith(".json"):
                    with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                        rec = json.load(fh)
                    if isinstance(rec, dict) and rec.get("status") == "running":
                        run1.append((fn, rec))
            self.assertEqual(len(run1), 1)
            fn1, rec1 = run1[0]
            sid1 = rec1["shortid"]
            rec_path = os.path.join(alpha_dir, fn1)
            ptr_path = os.path.join(default_dir, ".loc-" + sid1)
            self.assertTrue(os.path.isfile(ptr_path))

            # 1. dry-run on expired record must keep both record and pointer
            with open(rec_path, encoding="utf-8") as fh:
                rmod = json.load(fh)
            rmod["expires_at"] = time.time() - 50
            rmod["updated"] = time.time() - 100
            with open(rec_path, "w", encoding="utf-8") as fh:
                json.dump(rmod, fh)
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
                st_dry = led.Ledger().cleanup(ttl_s=0, dry_run=True, all_=True)
            self.assertTrue(os.path.exists(rec_path) and os.path.exists(ptr_path), st_dry)

            # 2. unexpired running record not removed by non-all cleanup -> pointer kept
            rmod["expires_at"] = time.time() + 3600
            rmod["updated"] = time.time() - 5
            with open(rec_path, "w", encoding="utf-8") as fh:
                json.dump(rmod, fh)
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
                led.Ledger().cleanup(ttl_s=0, dry_run=False, all_=False)
            self.assertTrue(os.path.exists(rec_path) and os.path.exists(ptr_path))

            # 3. expired, actual os.remove fails (non-writable dir 0500) -> pointer NOT removed early
            rmod["expires_at"] = time.time() - 50
            with open(rec_path, "w", encoding="utf-8") as fh:
                json.dump(rmod, fh)
            os.chmod(alpha_dir, 0o500)
            try:
                with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
                    led.Ledger().cleanup(ttl_s=0, dry_run=False, all_=True)
            finally:
                os.chmod(alpha_dir, 0o700)
            self.assertTrue(os.path.exists(rec_path), "record must still exist when remove failed")
            self.assertTrue(os.path.exists(ptr_path), "pointer must not be removed when record removal failed")

            # 4. expired, removal succeeds -> both record and pointer removed
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
                st_ok = led.Ledger().cleanup(ttl_s=0, dry_run=False, all_=True)
            self.assertFalse(os.path.exists(rec_path), st_ok)
            self.assertFalse(os.path.exists(ptr_path), st_ok)

            # 5. consume() actually deleting a record also removes pointer
            rc3, out3, err3 = self.run_world(
                w, ["ask", "w1:p2", "consume pointer test", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": alpha_dir, "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc3, 0, (out3, err3))
            run3 = []
            for fn in os.listdir(alpha_dir):
                if fn.endswith(".json"):
                    with open(os.path.join(alpha_dir, fn), encoding="utf-8") as fh:
                        rec = json.load(fh)
                    if isinstance(rec, dict) and rec.get("status") == "running":
                        run3.append(rec)
            self.assertEqual(len(run3), 1)
            sid3 = run3[0]["shortid"]
            ptr3 = os.path.join(default_dir, ".loc-" + sid3)
            self.assertTrue(os.path.exists(ptr3))
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": alpha_dir}):
                removed3 = led.Ledger().consume(sid3)
            self.assertTrue(removed3)
            self.assertFalse(os.path.exists(ptr3))

    def test_yaml_strings_all_quoted_exact_roundtrip_and_result_created_at(self):
        tricky = ['123', 'null', 'true', 'hello # comment', '  padded  ', 'quote " slash \\ line\nbreak']
        card = {
            "type": "task",
            "card_id": "card-roundtrip-1",
            "created_at": "2026-12-25T12:00:00Z",
            "objective": tricky[0],
            "context": tricky[3],
            "constraints": tricky,
        }
        txt = hao._render_card_yaml(card)
        lines = [l for l in txt.splitlines() if l.strip() and not l.startswith("---")]
        kv = {}
        list_items = {}
        for l in lines:
            if l.startswith("  - "):
                last_k = list(list_items.keys())[-1]
                list_items[last_k].append(l[4:].strip())
            elif ": " in l:
                k, v = l.split(": ", 1)
                kv[k] = v
                last_k = k
            elif l.endswith(":"):
                last_k = l[:-1]
                list_items[last_k] = []
        self.assertTrue(kv.get("objective", "").startswith('"') and kv["objective"].endswith('"'), kv.get("objective"))
        self.assertEqual(json.loads(kv["objective"]), "123")
        self.assertEqual(json.loads(kv["context"]), "hello # comment")
        decoded_list = [json.loads(x) for x in list_items["constraints"]]
        self.assertEqual(decoded_list, tricky)

        w = self.seed_into_state()
        self.run_env(w, ["ask", "w1:p2", "created_at check task", "--json"], "w1:p1")
        rec = self._one_rec("cross_tier_downlink")
        rc_d, out_d, err_d = self.run_env(
            w, ["done", rec["token"], "--summary", "result with created_at", "--json"], "w1:p2")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        dj = json.loads(out_d.strip().splitlines()[-1])
        self.assertIsInstance(dj.get("created_at"), str, dj)
        self.assertTrue(dj["created_at"])
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", rec["token"], "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc_w, 0, (out_w, err_w))
        wj = json.loads(out_w.strip().splitlines()[-1])
        self.assertIsInstance(wj.get("created_at"), str, wj)
        self.assertEqual(wj["card_id"], dj["card_id"])
        self.assertEqual(wj["reply_to"], dj["reply_to"])


class TestPR45Round3Review(PR45Case):
    def test_prompt_completion_runs_in_clean_posix_shell_no_global_hao(self):
        skill_root = _local_skill_root()
        for kind_name, target in (("trusted_peer", "w1:p4"), ("cross_tier_downlink", "w1:p2")):
            for use_claude_env in (True, False):
                with self.subTest(kind=kind_name, claude_skill_dir=use_claude_env):
                    w = self.seed_into_state()
                    rc_a, out_a, err_a = self.run_env(
                        w, ["ask", target, f"shell command check {kind_name}", "--json"], "w1:p1")
                    self.assertEqual(rc_a, 0, (out_a, err_a))
                    p = [x for x in w.prompt_calls() if x[1] == target][-1][2]
                    raw_cmd = p.strip().splitlines()[-1]
                    rec = self._one_rec(kind_name)
                    self.assertNotIn(rec["token"], raw_cmd)
                    self.assertNotIn(os.path.dirname(os.path.abspath(hao._hao_script())), raw_cmd)
                    self.assertIn("done ", raw_cmd)

                    base_tmp = os.path.join(os.path.dirname(os.path.realpath(self.state)), "shell-env")
                    clean_bin = os.path.join(base_tmp, f"bin-{kind_name}-{use_claude_env}")
                    cwd_dir = os.path.join(base_tmp, f"cwd-{kind_name}-{use_claude_env}")
                    tdir = os.path.join(base_tmp, f"tmp-{kind_name}-{use_claude_env}")
                    for d in (clean_bin, cwd_dir, tdir):
                        os.makedirs(d, mode=0o700, exist_ok=True)
                    py_link = os.path.join(clean_bin, "python3")
                    if not os.path.exists(py_link):
                        os.symlink(os.path.realpath(sys.executable), py_link)
                    clean_path = clean_bin
                    self.assertIsNone(shutil.which("hao", path=clean_path))
                    self.assertIsNotNone(shutil.which("python3", path=clean_path))

                    if use_claude_env:
                        cmd = raw_cmd.replace("<结论正文>", "clean shell check")
                    else:
                        self.assertIn("<skill-dir>", raw_cmd)
                        cmd = raw_cmd.replace("<skill-dir>", skill_root).replace("<结论正文>", "clean shell check")

                    env = {
                        "PATH": clean_path,
                        "TMPDIR": tdir,
                        "HOME": tdir,
                        "HAO_TRUST_DIR": self.trust_root,
                        "HAO_TRUST_DOMAIN": "local",
                        "HERDR_PANE_ID": target,
                    }
                    if use_claude_env:
                        env["CLAUDE_SKILL_DIR"] = skill_root
                    else:
                        env.pop("CLAUDE_SKILL_DIR", None)
                    proc = subprocess.run(
                        ["/bin/sh", "-c", cmd], cwd=cwd_dir, env=env,
                        capture_output=True, text=True, timeout=60)
                    self.assertNotEqual(proc.returncode, 127, (proc.returncode, proc.stdout, proc.stderr))
                    self.assertNotIn("command not found", proc.stderr)
                    self.assertNotIn("can't open file", proc.stderr)
                    self.assertIn("hao done:", proc.stderr, (proc.returncode, proc.stdout, proc.stderr))
                    with open(os.path.join(self.state, rec["shortid"] + ".json"), encoding="utf-8") as fh:
                        rec_disk = json.load(fh)
                    self.assertEqual(rec_disk.get("status"), "running")

    def test_prompt_completion_args_deliver_all_four_trust_and_ledger_combos(self):
        skill_root = _local_skill_root()
        for kind_name, target in (("trusted_peer", "w1:p4"), ("cross_tier_downlink", "w1:p2")):
            for same_ledger in (True, False):
                with self.subTest(kind=kind_name, same_ledger=same_ledger):
                    tmp_root = os.path.join(
                        os.path.dirname(os.path.realpath(self.state)),
                        f"combo-{kind_name}-{same_ledger}")
                    req_dir = os.path.join(tmp_root, "req-ledger")
                    peer_dir = os.path.join(tmp_root, "peer-ledger")
                    for d in (req_dir, peer_dir):
                        os.makedirs(d, mode=0o700, exist_ok=True)
                        os.chmod(d, 0o700)
                    with mock.patch.object(self, "state", req_dir):
                        w = self.seed_into_state()

                    rc_a, out_a, err_a = self.run_world(
                        w, ["ask", target, f"4-combo {kind_name} same={same_ledger}", "--json"],
                        env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": req_dir, "HAO_EGRESS_CONFIG": None})
                    self.assertEqual(rc_a, 0, (out_a, err_a))
                    out_a_json = json.loads(out_a.strip().splitlines()[-1])
                    p = [x for x in w.prompt_calls() if x[1] == target][-1][2]
                    self.assertNotIn(out_a_json["token"], p)
                    line = _done_cmd_line(p)
                    argv = shlex.split(line)
                    self.assertEqual(argv[0], "python3")
                    di = argv.index("done")
                    sid_arg = argv[di + 1]
                    self.assertTrue(any(a.startswith("--summary=") for a in argv[di+2:]), argv)
                    script_rel = argv[1]
                    script_resolved = script_rel.replace("${CLAUDE_SKILL_DIR:-<skill-dir>}", skill_root).replace("<skill-dir>", skill_root)
                    self.assertTrue(script_resolved.endswith("scripts/hao") and os.path.isfile(script_resolved), script_resolved)

                    recv_env_dir = req_dir if same_ledger else peer_dir
                    summary_text = f"combo {kind_name} {same_ledger} summary ok"
                    rc_d, out_d, err_d = self.run_world(
                        w, ["done", sid_arg, "--summary", summary_text, "--json"],
                        env={"HERDR_PANE_ID": target, "HAO_STATE_DIR": recv_env_dir, "HAO_EGRESS_CONFIG": None})
                    self.assertEqual(rc_d, 0, (out_d, err_d))
                    if not same_ledger:
                        self.assertFalse(os.path.exists(os.path.join(peer_dir, sid_arg + ".json")))
                    rc_w, out_w, err_w = self.run_world(
                        w, ["wait", target, sid_arg, "--timeout", "2", "--json"],
                        env={"HERDR_PANE_ID": "w1:p1", "HAO_STATE_DIR": req_dir, "HAO_EGRESS_CONFIG": None})
                    self.assertEqual(rc_w, 0, (out_w, err_w))
                    self.assertIn(summary_text, out_w)
