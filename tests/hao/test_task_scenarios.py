"""End-to-end synthetic task-card scenarios on local high->low and high->high routes.

Covers payment reconciliation and announcement review (direct pass and linked
rework), plus authorization, self-check evidence, designated human reviewer,
idempotency/superseded rounds, cross-directory occupancy, expiry isolation,
and legacy feedback coexistence. Cross-machine pull uses independent local processes and a simulated Herdr adapter
(stub-verified only).
"""
import copy
import json
import os
import tempfile
import time
import unittest

import test_task_review as TR

hao = TR.hao

LOCAL_ROUTES = (
    ("high_to_low", "w1:p2", "untrusted"),
    ("high_to_high", "w1:p3", "trusted"),
)

PAYMENT_SPEC = {
    "objective": "核对三笔合成付款，找出金额差异",
    "deliverables": ["差异行编号、带符号的差额和净差额"],
    "acceptance": [
        "逐行复算，差异行无遗漏，方向正确",
        "净差额等于三行差额之和",
    ],
    "constraints": [
        "按实付减应付计算，单位为分",
        "只读，不查询真实流水",
    ],
    "scope": "A(1020,1020) B(390,389) C(810,812)",
}
PAYMENT_ROWS = (("A", 1020, 1020), ("B", 390, 389), ("C", 810, 812))
P0_SUMMARY = "净差额 +1 分"
P1_SUMMARY = "B -1 分、C +2 分，净差额 +1 分"
PR_INPUT = {
    "checks": [
        {"id": "A1", "state": "failed", "note": "缺差异行编号及带符号差额"},
        {"id": "A2", "state": "verified", "evidence_ref": "net-original"},
    ],
    "reason": "仅补齐差异行编号及带符号差额",
}
PV_INPUT = {
    "checks": [
        {"id": "A1", "state": "verified", "evidence_ref": "rows-final"},
        {"id": "A2", "state": "verified", "evidence_ref": "net-final"},
    ],
}

ANNOUNCE_SPEC = {
    "objective": "起草维护通知草稿",
    "deliverables": ["通知草稿", "发布前检查清单"],
    "acceptance": [
        "时间与时区一致",
        "影响范围与联系人齐全",
        "指定审核人确认",
    ],
    "constraints": ["只读草稿，禁止发布"],
    "scope": (
        "合成维护窗口 2027-01-08 02:00–03:00 UTC+08:00，"
        "仅沙盒报表，联系人值班甲，审核人 ops-approver"
    ),
}
N0_SUMMARY = (
    "草稿：2027-01-08 02:00–03:00 维护，仅沙盒报表受影响，联系值班甲。"
    "清单：范围、联系人已核，时区待补，待审核，禁止发布。"
)
N1_SUMMARY = (
    "草稿：2027-01-08 02:00–03:00 UTC+08:00 维护，仅沙盒报表受影响，联系值班甲。"
    "清单：时间、时区、范围、联系人已核，待审核，禁止发布。"
)
NR_INPUT = {
    "checks": [
        {"id": "A1", "state": "failed", "note": "草稿缺时区"},
        {"id": "A2", "state": "verified", "evidence_ref": "scope-original"},
        {"id": "A3", "state": "unverified", "note": "由协调者另取人工意见"},
    ],
    "reviewer": "ops-approver",
    "reason": "补时区并重交草稿和清单，禁止发布",
}
HOLD_INPUT = {
    "checks": [
        {"id": "A1", "state": "verified", "evidence_ref": "window-final"},
        {"id": "A2", "state": "verified", "evidence_ref": "scope-final"},
        {"id": "A3", "state": "unverified", "note": "待指定人确认本版"},
    ],
    "reviewer": "ops-approver",
}
NV_INPUT = {
    "checks": [
        {"id": "A1", "state": "verified", "evidence_ref": "window-final"},
        {"id": "A2", "state": "verified", "evidence_ref": "scope-final"},
        {"id": "A3", "state": "verified", "evidence_ref": "approval-final"},
    ],
    "reviewer": "ops-approver",
    "opinion_ref": "ops-ok-final",
}


def _j(obj):
    return json.dumps(obj, ensure_ascii=False)


def _recompute_payment(rows):
    diffs = {}
    net = 0
    for row_id, payable, actual in rows:
        delta = actual - payable
        net += delta
        if delta != 0:
            diffs[row_id] = delta
    return diffs, net


class _ScenarioBase(TR._IssueBase):
    def _assert_prompt_card(self, world, pane, sid, spec, expected_changes=None):
        prompt = self._last_prompt(world, pane)
        card, _ = TR._parse_card_block(prompt)
        self.assertEqual(card.get("type"), "task", card)
        self.assertEqual(card.get("task_id"), sid, card)
        for key in ("objective", "deliverables", "acceptance",
                    "constraints", "scope"):
            self.assertEqual(card.get(key), spec.get(key), (key, card))
        if expected_changes is not None:
            changes = card.get("changes")
            self.assertIsInstance(changes, list, card)
            joined = "\n".join(changes)
            for item in expected_changes:
                self.assertIn(item, joined, (item, changes))
        return card

    def _assert_claimed_round(self, world, target, sid, card_id, root_card_id,
                              round_num, expected_trust, root_sid=None):
        rc_pre, out_pre, err_pre = self._review(world, sid, "show", "w1:p1")
        self._assert_error(rc_pre, out_pre, err_pre, 3, "not_found")
        wdata = self._wait(world, sid, target)
        self.assertEqual(wdata.get("status"), "done", wdata)
        self.assertEqual(wdata.get("type"), "result", wdata)
        self.assertEqual(wdata.get("shortid"), sid, wdata)
        self.assertEqual(wdata.get("card_id"), "res-" + sid, wdata)
        self.assertEqual(wdata.get("reply_to"), card_id, wdata)
        self.assertEqual(wdata.get("root_card_id"), root_card_id, wdata)
        self.assertEqual(wdata.get("round"), round_num, wdata)
        self.assertIs(wdata.get("requires_review"), True, wdata)
        self.assertEqual(wdata.get("review_state"), "pending_review", wdata)
        self.assertEqual(wdata.get("reply_trust"), expected_trust, wdata)

        ledger_rec = self._read_json(self._task_path(sid), "ledger")
        self.assertEqual(ledger_rec.get("status"), "consumed", ledger_rec)
        rev_rec = self._review_record(sid, root_sid=root_sid or sid)
        self.assertEqual(rev_rec.get("claim_state"), "claimed", rev_rec)
        return wdata

    def _assert_accept_clean_and_seat_free(self, world, target, sid, accept_obj,
                                           expected_prompts, root_sid=None):
        tasks_before = self._task_files()
        rc, out, err = self._review(
            world, sid, "accept", "w1:p1", stdin_text=_j(accept_obj))
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        self.assertIs(data.get("accepted"), True, data)
        self.assertEqual(data.get("review_state"), "accepted", data)
        self.assertIs(data.get("requires_reply"), False, data)
        self.assertEqual(self._prompt_count(world, target), expected_prompts)
        self.assertEqual(self._task_files(), tasks_before)
        state = self._state_record(root_sid or sid)
        self.assertEqual(state.get("review_state"), "accepted", state)
        self.assertEqual(state.get("latest_sid"), sid, state)

        # Follow-up task on the same seat must succeed immediately (no seat hold).
        nxt = self._ask_task(
            world, {"objective": "同席后续确认任务"}, target=target)
        self.assertTrue(nxt.get("shortid"), nxt)
        return data


class TestPaymentScenarios(_ScenarioBase):
    def test_payment_direct_pass_both_local_routes(self):
        diffs, net = _recompute_payment(PAYMENT_ROWS)
        self.assertEqual(diffs, {"B": -1, "C": 2})
        self.assertEqual(net, 1)

        for route_name, target, trust in LOCAL_ROUTES:
            with self.subTest(route=route_name, target=target):
                w = self.fresh()
                spec = copy.deepcopy(PAYMENT_SPEC)
                asked = self._ask_task(w, spec, target=target)
                s1, c1 = asked["shortid"], asked["card_id"]
                self._assert_prompt_card(w, target, s1, spec)
                self._done(w, s1, target, P1_SUMMARY)
                self._assert_claimed_round(w, target, s1, c1, c1, 1, trust)
                self._assert_accept_clean_and_seat_free(
                    w, target, s1, PV_INPUT, expected_prompts=1)

    def test_payment_partial_delivery_rework_then_accept_both_local_routes(self):
        for route_name, target, trust in LOCAL_ROUTES:
            with self.subTest(route=route_name, target=target):
                w = self.fresh()
                spec = copy.deepcopy(PAYMENT_SPEC)
                a1 = self._ask_task(w, spec, target=target)
                s1, c1 = a1["shortid"], a1["card_id"]
                self._assert_prompt_card(w, target, s1, spec)
                self._done(w, s1, target, P0_SUMMARY)
                self._assert_claimed_round(w, target, s1, c1, c1, 1, trust)

                # Hold round 1 with A1 failed and A2 verified; accept must fail 6.
                rc_h, out_h, err_h = self._review(
                    w, s1, "hold", "w1:p1", stdin_text=_j(PR_INPUT))
                self.assertEqual(rc_h, 0, (out_h, err_h))
                rc_bad, out_bad, err_bad = self._review(
                    w, s1, "accept", "w1:p1", stdin_text=_j(PR_INPUT))
                self._assert_error(rc_bad, out_bad, err_bad, 6, "review_incomplete")

                tomb1_before = self._read_bytes(self._task_path(s1))
                rc_rw, out_rw, err_rw = self._review(
                    w, s1, "rework", "w1:p1", stdin_text=_j(PR_INPUT))
                self.assertEqual(rc_rw, 0, (out_rw, err_rw))
                rw = self._json_one(out_rw, err_rw)
                s2 = rw.get("new_shortid")
                c2 = rw.get("card_id")
                self.assertEqual(rw.get("previous_shortid"), s1, rw)
                self.assertEqual(rw.get("shortid"), s2, rw)
                self.assertNotEqual(s2, s1)
                self.assertNotEqual(c2, c1)
                self.assertEqual(rw.get("round"), 2, rw)
                self.assertEqual(rw.get("failed_items"), ["A1"], rw)
                self.assertEqual(self._read_bytes(self._task_path(s1)), tomb1_before)

                # Verify child prompt preserves all 5 fields and highlights only A1.
                self._assert_prompt_card(
                    w, target, s2, spec,
                    expected_changes=("A1", "缺差异行编号及带符号差额",
                                      PR_INPUT["reason"]))
                child_pre = self._read_json(self._task_path(s2), "child ledger")
                self.assertEqual(child_pre.get("root_sid"), s1, child_pre)
                self.assertEqual(child_pre.get("parent_sid"), s1, child_pre)
                self.assertEqual(child_pre.get("root_card_id"), c1, child_pre)
                self.assertEqual(child_pre.get("reply_to"), c1, child_pre)

                parent_rev = self._review_record(s1, root_sid=s1)
                self.assertEqual(parent_rev.get("rework_shortid"), s2, parent_rev)
                self.assertEqual(
                    self._state_record(s1).get("review_state"), "rework_requested")

                # Complete round 2 and accept.
                self._done(w, s2, target, P1_SUMMARY)
                self._assert_claimed_round(
                    w, target, s2, c2, c1, 2, trust, root_sid=s1)
                r2_rev = self._review_record(s2, root_sid=s1)
                self.assertEqual(r2_rev.get("round"), 2)
                st_mid = self._state_record(s1)
                self.assertEqual(st_mid.get("latest_sid"), s2)
                self.assertEqual(st_mid.get("review_state"), "pending_review")

                self._assert_accept_clean_and_seat_free(
                    w, target, s2, PV_INPUT, expected_prompts=2, root_sid=s1)

                # Parent round stays rework_requested and keeps A2 net-original evidence.
                rc_p, out_p, err_p = self._review(w, s1, "show", "w1:p1")
                self.assertEqual(rc_p, 0, (out_p, err_p))
                p_show = self._json_one(out_p, err_p)
                self.assertEqual(p_show.get("review_state"), "rework_requested")
                a2_checks = [c for c in p_show.get("checks", []) if c["id"] == "A2"]
                self.assertEqual(a2_checks[0].get("evidence_ref"), "net-original")

    def test_payment_recomputation_detects_extra_row_sign_flip_and_wrong_net(self):
        diffs, net = _recompute_payment(PAYMENT_ROWS)
        cases = (
            ("extra_row_A", {"A": 0, "B": -1, "C": 2}, 1, "A1"),
            ("inverted_sign_B", {"B": 1, "C": 2}, 1, "A1"),
            ("wrong_net", {"B": -1, "C": 2}, 2, "A2"),
        )
        for name, reported_diffs, reported_net, fail_id in cases:
            with self.subTest(case=name):
                a1_ok = (reported_diffs == diffs)
                a2_ok = (reported_net == net)
                self.assertFalse(a1_ok and a2_ok)
                w = self.fresh()
                claim = self._claim_payment(w, target="w1:p2", summary=f"bad:{name}")
                checks = [
                    {"id": "A1", "state": "verified" if a1_ok else "failed",
                     **({"evidence_ref": "rows-ok"} if a1_ok else {"note": name})},
                    {"id": "A2", "state": "verified" if a2_ok else "failed",
                     **({"evidence_ref": "net-ok"} if a2_ok else {"note": name})},
                ]
                self.assertEqual(
                    [c["id"] for c in checks if c["state"] == "failed"],
                    [fail_id],
                )
                rc, out, err = self._review(
                    w, claim["sid"], "accept", "w1:p1",
                    stdin_text=_j({"checks": checks}))
                self._assert_error(rc, out, err, 6, "review_incomplete")
                self.assertEqual(
                    self._state_record(claim["sid"]).get("review_state"),
                    "pending_review",
                )


class TestAnnouncementScenarios(_ScenarioBase):
    def test_announcement_direct_pass_with_human_gate_both_local_routes(self):
        for route_name, target, trust in LOCAL_ROUTES:
            with self.subTest(route=route_name, target=target):
                w = self.fresh()
                spec = copy.deepcopy(ANNOUNCE_SPEC)
                a1 = self._ask_task(w, spec, target=target)
                s1, c1 = a1["shortid"], a1["card_id"]
                self._assert_prompt_card(w, target, s1, spec)
                self._done(w, s1, target, N1_SUMMARY)
                self._assert_claimed_round(w, target, s1, c1, c1, 1, trust)

                rc_h, out_h, err_h = self._review(
                    w, s1, "hold", "w1:p1", stdin_text=_j(HOLD_INPUT))
                self.assertEqual(rc_h, 0, (out_h, err_h))
                self.assertEqual(
                    self._state_record(s1).get("review_state"), "pending_review")

                # Changing designated reviewer on hold must fail 6 reviewer_mismatch.
                wrong_hold = copy.deepcopy(HOLD_INPUT)
                wrong_hold["reviewer"] = "other-approver"
                rc_mm, out_mm, err_mm = self._review(
                    w, s1, "hold", "w1:p1", stdin_text=_j(wrong_hold))
                self._assert_error(rc_mm, out_mm, err_mm, 6, "reviewer_mismatch")

                # Missing opinion_ref, missing reviewer, wrong reviewer, or A3 unverified -> 6.
                for bad_label, mut in (
                    ("no_opinion_ref", lambda d: d.pop("opinion_ref")),
                    ("no_reviewer", lambda d: d.pop("reviewer")),
                    ("wrong_reviewer", lambda d: d.__setitem__("reviewer", "other-approver")),
                    ("a3_unverified", lambda d: d["checks"][2].__setitem__("state", "unverified")),
                ):
                    with self.subTest(bad=bad_label):
                        bad = copy.deepcopy(NV_INPUT)
                        mut(bad)
                        rc_b, out_b, err_b = self._review(
                            w, s1, "accept", "w1:p1", stdin_text=_j(bad))
                        self.assertEqual(rc_b, 6, (bad_label, out_b, err_b))
                        self.assertEqual(
                            self._state_record(s1).get("review_state"),
                            "pending_review",
                        )

                # Valid manual opinion_ref completes acceptance without prompting executor.
                acc = self._assert_accept_clean_and_seat_free(
                    w, target, s1, NV_INPUT, expected_prompts=1)
                self.assertEqual(acc.get("opinion_ref"), "ops-ok-final")

    def test_announcement_rework_then_hold_and_accept_both_local_routes(self):
        for route_name, target, trust in LOCAL_ROUTES:
            with self.subTest(route=route_name, target=target):
                w = self.fresh()
                spec = copy.deepcopy(ANNOUNCE_SPEC)
                a1 = self._ask_task(w, spec, target=target)
                s1, c1 = a1["shortid"], a1["card_id"]
                self._assert_prompt_card(w, target, s1, spec)
                self._done(w, s1, target, N0_SUMMARY)
                self._assert_claimed_round(w, target, s1, c1, c1, 1, trust)

                rc_h1, out_h1, err_h1 = self._review(
                    w, s1, "hold", "w1:p1", stdin_text=_j(NR_INPUT))
                self.assertEqual(rc_h1, 0, (out_h1, err_h1))

                rc_rw, out_rw, err_rw = self._review(
                    w, s1, "rework", "w1:p1", stdin_text=_j(NR_INPUT))
                self.assertEqual(rc_rw, 0, (out_rw, err_rw))
                rw = self._json_one(out_rw, err_rw)
                s2, c2 = rw["new_shortid"], rw["card_id"]
                self.assertEqual(rw.get("previous_shortid"), s1)
                self.assertEqual(rw.get("round"), 2)
                self.assertEqual(rw.get("failed_items"), ["A1", "A3"])
                self._assert_prompt_card(
                    w, target, s2, spec,
                    expected_changes=("A1", "草稿缺时区", NR_INPUT["reason"]))

                self._done(w, s2, target, N1_SUMMARY)
                self._assert_claimed_round(
                    w, target, s2, c2, c1, 2, trust, root_sid=s1)

                # Hold round 2 pending opinion on revised draft (no extra prompt).
                rc_h2, out_h2, err_h2 = self._review(
                    w, s2, "hold", "w1:p1", stdin_text=_j(HOLD_INPUT))
                self.assertEqual(rc_h2, 0, (out_h2, err_h2))
                self.assertEqual(self._prompt_count(w, target), 2)

                nv_no_op = copy.deepcopy(NV_INPUT)
                nv_no_op.pop("opinion_ref")
                rc_no, out_no, err_no = self._review(
                    w, s2, "accept", "w1:p1", stdin_text=_j(nv_no_op))
                self._assert_error(rc_no, out_no, err_no, 6, "review_incomplete")
                self.assertEqual(
                    self._state_record(s1).get("review_state"), "pending_review")

                self._assert_accept_clean_and_seat_free(
                    w, target, s2, NV_INPUT, expected_prompts=2, root_sid=s1)


class TestScenarioCrossCuttingGuards(_ScenarioBase):
    def test_self_check_claim_and_invalid_review_inputs_refused(self):
        w = self.fresh()
        claim = self._claim_payment(w, target="w1:p2", summary="自检通过")
        sid = claim["sid"]

        unverified = {
            "checks": [
                {"id": "A1", "state": "unverified", "note": "仅自检声明，无复算依据"},
                {"id": "A2", "state": "unverified", "note": "仅自检声明，无复算依据"},
            ]
        }
        rc_h, _, _ = self._review(w, sid, "hold", "w1:p1", stdin_text=_j(unverified))
        self.assertEqual(rc_h, 0)
        self.assertEqual(self._state_record(sid).get("review_state"), "pending_review")

        rc_a1, out_a1, err_a1 = self._review(
            w, sid, "accept", "w1:p1", stdin_text=_j(unverified))
        self._assert_error(rc_a1, out_a1, err_a1, 6, "review_incomplete")

        no_ev = {
            "checks": [
                {"id": "A1", "state": "verified"},
                {"id": "A2", "state": "verified", "evidence_ref": "net-final"},
            ]
        }
        rc_a2, out_a2, err_a2 = self._review(
            w, sid, "accept", "w1:p1", stdin_text=_j(no_ev))
        self._assert_error(rc_a2, out_a2, err_a2, 6, "review_incomplete")

        # Invalid review schemas must exit 2.
        bad_payloads = (
            ("accept", {"checks": [{"id": "A1", "state": "verified", "evidence_ref": "ok"}]}),
            ("accept", {"checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "ok"},
                {"id": "A1", "state": "verified", "evidence_ref": "ok"},
            ]}),
            ("accept", {"checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "ok"},
                {"id": "A2", "state": "verified", "evidence_ref": "ok"},
                {"id": "A3", "state": "verified", "evidence_ref": "ok"},
            ]}),
            ("rework", {"checks": PV_INPUT["checks"], "reason": "all verified rework"}),
            ("rework", {"checks": PR_INPUT["checks"]}),
        )
        for action, payload in bad_payloads:
            with self.subTest(action=action, payload=payload):
                rc, out, err = self._review(
                    w, sid, action, "w1:p1", stdin_text=_j(payload))
                self._assert_error(rc, out, err, 2, "invalid_review")

    def test_unauthorized_actors_cannot_claim_or_review(self):
        w = self.fresh()
        a1 = self._ask_task(w, copy.deepcopy(PAYMENT_SPEC), target="w1:p2")
        s1 = a1["shortid"]
        self._done(w, s1, "w1:p2", P1_SUMMARY)

        # Non-originator cannot steal claim before O claims.
        for intruder in ("w1:p3", "w1:p2"):
            rc_w, out_w, err_w = self.run_env(
                w, ["wait", "w1:p2", s1, "--timeout", "1", "--json"], intruder)
            self.assertEqual(rc_w, 11, (intruder, out_w, err_w))
            self.assertNotIn(P1_SUMMARY, out_w + err_w)

        # Originator O still claims cleanly.
        self._wait(w, s1, "w1:p2")
        rev_bytes = self._read_bytes(self._round_path(s1))
        prompts_before = self._prompt_count(w)

        for intruder in ("w1:p2", "w1:p3"):
            for action, body in (
                ("show", None),
                ("hold", _j(PR_INPUT)),
                ("accept", _j(PV_INPUT)),
                ("rework", _j(PR_INPUT)),
            ):
                rc, out, err = self._review(
                    w, s1, action, intruder, stdin_text=body)
                self.assertEqual(rc, 11, (intruder, action, out, err))
        self.assertEqual(self._read_bytes(self._round_path(s1)), rev_bytes)
        self.assertEqual(self._prompt_count(w), prompts_before)

    def test_idempotency_superseded_round_and_late_old_done_isolation(self):
        w = self.fresh()
        a1 = self._ask_task(w, copy.deepcopy(PAYMENT_SPEC), target="w1:p2")
        s1 = a1["shortid"]
        self._done(w, s1, "w1:p2", P0_SUMMARY)
        self._wait(w, s1, "w1:p2")

        # Second wait exits 3.
        rc_w2, _, _ = self.run_env(
            w, ["wait", "w1:p2", s1, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_w2, 3)

        rc_rw1, out_rw1, err_rw1 = self._review(
            w, s1, "rework", "w1:p1", stdin_text=_j(PR_INPUT))
        self.assertEqual(rc_rw1, 0, (out_rw1, err_rw1))
        s2 = self._json_one(out_rw1, err_rw1)["new_shortid"]

        # Identical rework retry returns rc 0 already=True with same child sid.
        rc_rw2, out_rw2, err_rw2 = self._review(
            w, s1, "rework", "w1:p1", stdin_text=_j(PR_INPUT))
        self.assertEqual(rc_rw2, 0, (out_rw2, err_rw2))
        rw2 = self._json_one(out_rw2, err_rw2)
        self.assertIs(rw2.get("already"), True, rw2)
        self.assertEqual(rw2.get("new_shortid"), s2, rw2)

        # Late done on superseded S1 must fail non-zero and leave S2 untouched.
        s2_before = self._read_bytes(self._task_path(s2))
        rc_late, _, _ = self.run_env(
            w, ["done", s1, "--summary", "stale-late", "--json"], "w1:p2")
        self.assertNotEqual(rc_late, 0)
        self.assertEqual(self._read_bytes(self._task_path(s2)), s2_before)

        # Complete and claim S2; old S1 cannot hold/accept/rework with different body.
        self._done(w, s2, "w1:p2", P1_SUMMARY)
        self._wait(w, s2, "w1:p2")
        diff_rw = copy.deepcopy(PR_INPUT)
        diff_rw["reason"] = "不同的返工说明"
        for action, body in (
            ("hold", _j(PR_INPUT)),
            ("accept", _j(PV_INPUT)),
            ("rework", _j(diff_rw)),
        ):
            rc_sup, out_sup, err_sup = self._review(
                w, s1, action, "w1:p1", stdin_text=body)
            self._assert_error(rc_sup, out_sup, err_sup, 6, "superseded_round")

        # Accept S2, verify idempotent retry and refusal of post-accept mutation.
        rc_ok, out_ok, err_ok = self._review(
            w, s2, "accept", "w1:p1", stdin_text=_j(PV_INPUT))
        self.assertEqual(rc_ok, 0, (out_ok, err_ok))
        rc_ok2, out_ok2, err_ok2 = self._review(
            w, s2, "accept", "w1:p1", stdin_text=_j(PV_INPUT))
        self.assertEqual(rc_ok2, 0, (out_ok2, err_ok2))
        self.assertIs(self._json_one(out_ok2, err_ok2).get("already"), True)
        rc_mut, out_mut, err_mut = self._review(
            w, s2, "rework", "w1:p1", stdin_text=_j(PR_INPUT))
        self._assert_error(rc_mut, out_mut, err_mut, 6, "review_already_decided")

    def test_cross_dir_occupancy_parallel_seats_and_expiry_isolation(self):
        w = self.fresh()
        a1 = self._ask_task(w, copy.deepcopy(PAYMENT_SPEC), target="w1:p2")
        s1 = a1["shortid"]

        # Wait timeout exits 4 without consuming; task remains running.
        rc_to, _, _ = self.run_env(
            w, ["wait", "w1:p2", s1, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_to, 4)

        # Cross-directory dispatch to same busy seat w1:p2 exits 6 with no prompt.
        prompts_before = self._prompt_count(w, "w1:p2")
        with tempfile.TemporaryDirectory() as other_t:
            os.chmod(other_t, 0o700)
            rc_dup, out_dup, err_dup = self.run_env(
                w, ["ask", "w1:p2", _j(PAYMENT_SPEC), "--task", "--json"],
                "w1:p1", extra_env={"HAO_STATE_DIR": other_t})
            self.assertEqual(rc_dup, 6, (out_dup, err_dup))
            self.assertEqual(self._prompt_count(w, "w1:p2"), prompts_before)

        # Different seat w1:p3 can run in parallel.
        a_par = self._ask_task(w, copy.deepcopy(ANNOUNCE_SPEC), target="w1:p3")
        self.assertTrue(a_par.get("shortid"))

        # Expire S1 on disk and occupancy; done/wait must refuse 11, status drops S1,
        # and a new task on w1:p2 succeeds cleanly.
        past = time.time() - 30.0
        tpath = self._task_path(s1)
        rec = self._read_json(tpath, "task")
        rec["expires_at"] = past
        self._write_json_600(tpath, rec)
        opath = self._occ_path("w1:p2")
        if os.path.isfile(opath):
            orec = self._read_json(opath, "occ")
            orec["expires_at"] = past
            self._write_json_600(opath, orec)

        rc_ed, _, _ = self.run_env(
            w, ["done", s1, "--summary", "too-late", "--json"], "w1:p2")
        self.assertEqual(rc_ed, 11)
        rc_ew, _, _ = self.run_env(
            w, ["wait", "w1:p2", s1, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_ew, 11)
        rc_st, out_st, err_st = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_st, 0, (out_st, err_st))
        running_sids = [
            r.get("shortid")
            for r in self._json_one(out_st, err_st).get("tasks", {}).get("running", [])
        ]
        self.assertNotIn(s1, running_sids)

        # Fresh task on w1:p2 succeeds; claimed task stays reviewable after expires_at.
        a_new = self._ask_task(w, copy.deepcopy(PAYMENT_SPEC), target="w1:p2")
        s_new = a_new["shortid"]
        self._done(w, s_new, "w1:p2", P1_SUMMARY)
        self._wait(w, s_new, "w1:p2")
        tnew = self._task_path(s_new)
        rec_new = self._read_json(tnew, "claimed task")
        rec_new["expires_at"] = past
        self._write_json_600(tnew, rec_new)
        rc_acc, out_acc, err_acc = self._review(
            w, s_new, "accept", "w1:p1", stdin_text=_j(PV_INPUT))
        self.assertEqual(rc_acc, 0, (out_acc, err_acc))

    def test_legacy_feedback_coexists_and_ordinary_question_preserved(self):
        w = self.fresh()
        a1 = self._ask_task(w, copy.deepcopy(PAYMENT_SPEC), target="w1:p2")
        s1 = a1["shortid"]
        self._done(w, s1, "w1:p2", P1_SUMMARY)
        self._wait(w, s1, "w1:p2")

        # Mixing --task and --feedback exits 2.
        rc_mix, out_mix, err_mix = self.run_env(
            w, ["ask", "w1:p2", _j(PAYMENT_SPEC), "--task",
                "--feedback", "res-" + s1, "--json"], "w1:p1")
        self.assertEqual(rc_mix, 2, (out_mix, err_mix))

        # Sending --feedback against a claimed explicit --task assignment is
        # refused (exit 11 E_ROUTE_DENIED) without mutating review state.
        rev_before = self._read_bytes(self._round_path(s1))
        state_before = self._read_bytes(self._state_path(s1))
        prompts_before = self._prompt_count(w, "w1:p2")
        rc_fb_ex, out_fb_ex, err_fb_ex = self.run_env(
            w, ["ask", "w1:p2", "追问补充说明", "--feedback", "res-" + s1,
                "--json"], "w1:p1")
        self.assertEqual(rc_fb_ex, 11, (out_fb_ex, err_fb_ex))
        self.assertEqual(
            self._json_one(out_fb_ex, err_fb_ex).get("error_code"),
            "E_ROUTE_DENIED",
        )
        self.assertEqual(self._prompt_count(w, "w1:p2"), prompts_before)
        self.assertEqual(self._read_bytes(self._round_path(s1)), rev_before)
        self.assertEqual(self._read_bytes(self._state_path(s1)), state_before)

        # Interactive --feedback still works on a legacy (non---task) controlled
        # result: occupies the seat until feedback done releases it.
        w2 = self.fresh()
        rc_p, out_p, err_p = self.run_env(
            w2, ["ask", "w1:p2", "普通受控检查任务", "--json"], "w1:p1")
        self.assertEqual(rc_p, 0, (out_p, err_p))
        psid = self._json_one(out_p, err_p)["shortid"]
        self._done(w2, psid, "w1:p2", "普通受控结果")
        self._wait(w2, psid, "w1:p2")

        rc_fb, out_fb, err_fb = self.run_env(
            w2, ["ask", "w1:p2", "追问补充说明", "--feedback", "res-" + psid,
                 "--json"], "w1:p1")
        self.assertEqual(rc_fb, 0, (out_fb, err_fb))
        fb_sid = self._json_one(out_fb, err_fb)["shortid"]
        fb_card, _ = TR._parse_card_block(self._last_prompt(w2, "w1:p2"))
        self.assertEqual(fb_card.get("type"), "feedback")
        self.assertEqual(fb_card.get("reply_to"), "res-" + psid)

        rc_busy, _, _ = self.run_env(
            w2, ["ask", "w1:p2", _j(PAYMENT_SPEC), "--task", "--json"], "w1:p1")
        self.assertEqual(rc_busy, 6)
        self._done(w2, fb_sid, "w1:p2", "已补充说明")
        self._wait(w2, fb_sid, "w1:p2")
        nxt = self._ask_task(w2, {"objective": "反馈释放后新单"}, target="w1:p2")
        self.assertTrue(nxt.get("shortid"))

        # Ordinary natural-language high->high question remains preserved.
        rc_q, out_q, err_q = self.run_env(
            w2, ["ask", "w1:p3", "请确认当前状态", "--json"], "w1:p1")
        self.assertEqual(rc_q, 0, (out_q, err_q))
        q_card, _ = TR._parse_card_block(self._last_prompt(w2, "w1:p3"))
        self.assertEqual(q_card.get("type"), "question")


class TestRemoteScenarios(unittest.TestCase):
    def test_payment_and_announcement_on_pull_route(self):
        from test_pull_lifecycle import PullCase
        import test_remote_peer as RP

        for spec, partial, complete, correction, decision in (
                (PAYMENT_SPEC, P0_SUMMARY, P1_SUMMARY, PR_INPUT, PV_INPUT),
                (ANNOUNCE_SPEC, N0_SUMMARY, N1_SUMMARY, NR_INPUT, NV_INPUT)):
            for rework in (False, True):
                with self.subTest(objective=spec["objective"], rework=rework):
                    f = PullCase("runTest")
                    f.setUp()
                    try:
                        rc, out, err = f.run_side("o", ["ask", RP.R_PANE, _j(spec),
                                                  "--task", "--machine", RP.M, "--json"])
                        self.assertEqual(rc, 0, (out, err))
                        task = json.loads(out)
                        sid = task["shortid"]
                        self.assertEqual(f.r_done(sid, partial if rework else complete)[0], 0)
                        rc, out, err = f.o_wait(sid)
                        self.assertEqual(rc, 0, (out, err))
                        self.assertEqual(json.loads(out)["review_state"], "pending_review")
                        if rework:
                            rc, out, err = self.review(f, sid, "rework", correction)
                            self.assertEqual(rc, 0, (out, err))
                            child = json.loads(out)["new_shortid"]
                            rec = f.o_record(child)
                            self.assertEqual(rec["parent_sid"], sid)
                            self.assertEqual(rec["task_spec"], spec)
                            self.assertEqual(rec["root_card_id"], task["card_id"])
                            sid = child
                            self.assertEqual(f.r_done(sid, complete)[0], 0)
                            rc, out, err = f.o_wait(sid)
                            self.assertEqual(rc, 0, (out, err))
                            self.assertEqual(json.loads(out)["round"], 2)
                        if spec == ANNOUNCE_SPEC:
                            self.assertEqual(self.review(f, sid, "hold", HOLD_INPUT)[0], 0)
                            without_opinion = dict(decision)
                            without_opinion.pop("opinion_ref")
                            self.assertEqual(self.review(f, sid, "accept", without_opinion)[0], 6)
                        rc, out, err = self.review(f, sid, "accept", decision)
                        self.assertEqual(rc, 0, (out, err))
                        self.assertEqual(json.loads(out)["review_state"], "accepted")
                        self.assertEqual(f.o_wait(sid)[0], 3)
                        with open(f.o_log, encoding="utf-8") as prompts:
                            self.assertEqual(len(prompts.readlines()), 2 if rework else 1)
                    finally:
                        f.tearDown()

    def review(self, fixture, sid, action, decision):
        import io
        import sys
        from unittest import mock
        with mock.patch.object(sys, "stdin", io.StringIO(_j(decision))):
            return fixture.run_side("o", ["review", sid, action, "--json"])


if __name__ == "__main__":
    unittest.main()
