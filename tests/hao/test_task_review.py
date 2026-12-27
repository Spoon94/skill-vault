"""Issue #50 Wave 2: task acceptance review separated from delivery."""
import argparse
import ast
import contextlib
import hashlib
import inspect
import io
import json
import os
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_issue43_default_and_cross_tier as T43
import test_remote_peer as RP

hao = T43.hao
led_mod = T43.led_mod

CARD_START = "--- HAO CARD START ---"
CARD_END = "--- HAO CARD END ---"
TOP_EXPECTED = "one of: checks, reviewer, opinion_ref, reason"
INNER_EXPECTED = "allowed check keys id, state, evidence_ref, note"
IDS_EXPECTED = "each acceptance item A1..An exactly once"
STATE_EXPECTED = "one of: verified, failed, unverified"
SHORTID_EXPECTED = "12-hex shortid or hao- token"

PAYMENT_SPEC = {
    "objective": "核对三笔合成付款，找出金额差异",
    "deliverables": ["差异行编号、带符号的差额和净差额"],
    "acceptance": ["逐行复算，差异行无遗漏，方向正确",
                   "净差额等于三行差额之和"],
    "constraints": ["按实付减应付计算，单位为分", "只读，不查询真实流水"],
    "scope": "A(1020,1020) B(390,389) C(810,812)",
}

ANNOUNCE_SPEC = {
    "objective": "起草维护通知草稿",
    "deliverables": ["通知草稿", "发布前检查清单"],
    "acceptance": ["时间与时区一致", "影响范围与联系人齐全", "指定审核人确认"],
    "constraints": ["只读草稿，禁止发布"],
    "scope": "维护窗口与联系人材料",
}


def _copy_spec(spec=None):
    return json.loads(json.dumps(spec or PAYMENT_SPEC, ensure_ascii=False))


def _parse_card_block(text):
    if CARD_START not in text or CARD_END not in text:
        raise AssertionError("no HAO CARD block in prompt: " + text[:200])
    parts = text.split(CARD_START, 1)
    if len(parts) != 2:
        raise AssertionError("no HAO CARD START")
    body = parts[1].split(CARD_END, 1)[0]
    out = {}
    current = None
    for raw in body.splitlines():
        line = raw.rstrip("\r\n")
        if not line:
            continue
        if line.startswith("  - "):
            if current is None or not isinstance(out.get(current), list):
                raise AssertionError("list item without list key: " + line)
            try:
                item = json.loads(line[4:].strip())
            except Exception as exc:
                raise AssertionError(f"bad list item {line!r}: {exc}")
            out[current].append(item)
            continue
        if line.endswith(":") and ": " not in line:
            current = line[:-1]
            if current in out:
                raise AssertionError("duplicate card key: " + current)
            out[current] = []
            continue
        if ": " in line:
            key, val = line.split(": ", 1)
            if key in out:
                raise AssertionError("duplicate card key: " + key)
            try:
                out[key] = json.loads(val.strip())
            except Exception as exc:
                raise AssertionError(f"bad card value for {key}: {exc}")
            current = key
            continue
        raise AssertionError("unrecognized card line: " + line)
    return out, body


class _NoReadSpy:
    def isatty(self):
        return False

    def read(self, *args, **kwargs):
        raise AssertionError("stdin.read must not be called")


class _TTYSpy:
    def isatty(self):
        return True

    def read(self, *args, **kwargs):
        raise AssertionError("stdin.read must not be called on TTY")


def _digest_input(checks, reason=None, reviewer=None, opinion_ref=None):
    out = {"checks": []}
    for item in checks:
        row = {"id": item["id"], "state": item["state"]}
        if "evidence_ref" in item:
            row["evidence_ref"] = item["evidence_ref"]
        if "note" in item:
            row["note"] = item["note"]
        out["checks"].append(row)
    for key, value in (("reviewer", reviewer),
                       ("opinion_ref", opinion_ref),
                       ("reason", reason)):
        if value is not None:
            out[key] = value
    raw = json.dumps(out, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class _IssueBase(unittest.TestCase):
    def setUp(self):
        self.case = T43.Issue43Case("runTest")
        self.case.setUp()

    def tearDown(self):
        try:
            self.case.tearDown()
        finally:
            try:
                self.case.doCleanups()
            finally:
                hao._ERROR_DETAIL = None
                hao._POLICY_ERROR = None
                hao._JSON_OUTPUT = False
                hao._JSON_HANDLED = False
                hao._LEDGER_WARNED = False
                hao._WAIT_DIAG = None
                hao._WAIT_MISSING_DONE = False

    def fresh(self):
        self.case.reset_state()
        return self.case.seed_into_state()

    def run_env(self, world, argv, caller="w1:p1", extra_env=None, stdin=None):
        if stdin is None:
            return self.case.run_env(world, argv, caller, extra_env=extra_env)
        with mock.patch.object(sys, "stdin", stdin):
            return self.case.run_env(world, argv, caller, extra_env=extra_env)

    def _review(self, world, sid, action, caller="w1:p1", stdin_text=None,
                stdin_obj=None, extra_env=None):
        obj = stdin_obj
        if obj is None:
            obj = io.StringIO(stdin_text if stdin_text is not None else "")
        return self.run_env(world, ["review", sid, action, "--json"], caller,
                            extra_env=extra_env, stdin=obj)

    def _json_one(self, out, err=""):
        text = (out or "").strip()
        if not text:
            self.fail(f"expected one JSON object, got empty stdout; err={err!r}")
        try:
            data = json.loads(text)
        except Exception as exc:
            self.fail(f"expected one JSON object on stdout: out={out!r} "
                      f"err={err!r} ({exc})")
        if not isinstance(data, dict):
            self.fail(f"expected JSON object, got {type(data).__name__}: "
                      f"{data!r}")
        return data

    def _assert_error(self, rc, out, err, expected_rc, error=None,
                      field=None, expected=None, shortid=None):
        data = self._json_one(out, err)
        self.assertIs(data.get("ok"), False, data)
        self.assertEqual(data.get("exit"), expected_rc, data)
        self.assertEqual(rc, expected_rc, (out, err, data))
        if error is not None:
            self.assertEqual(data.get("error"), error, data)
        if field is not None:
            self.assertEqual(data.get("field"), field, data)
        if expected is not None:
            self.assertEqual(data.get("expected"), expected, data)
        if shortid is not None:
            self.assertEqual(data.get("shortid"), shortid, data)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("hao review:", err)
        return data

    def _read_json(self, path, label="json"):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            self.fail(f"{label} unreadable at {path}: {exc!r}")
        if not isinstance(data, dict):
            self.fail(f"{label} is not an object: {data!r}")
        return data

    def _read_bytes(self, path):
        try:
            with open(path, "rb") as fh:
                return fh.read()
        except Exception as exc:
            self.fail(f"file unreadable at {path}: {exc!r}")

    def _write_json_600(self, path, data, raw=None):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            if raw is not None:
                fh.write(raw)
            else:
                json.dump(data, fh, ensure_ascii=False)
        os.chmod(path, 0o600)

    def _review_root(self, root_sid):
        return os.path.join(self.case.state, ".reviews", root_sid)

    def _round_path(self, sid, root_sid=None):
        return os.path.join(self._review_root(root_sid or sid),
                            f"round-{sid}.json")

    def _state_path(self, root_sid):
        return os.path.join(self._review_root(root_sid), "state.json")

    def _by_sid_path(self, sid):
        return os.path.join(self.case.state, ".reviews", "by-sid",
                            f"{sid}.json")

    def _review_record(self, sid, root_sid=None):
        return self._read_json(self._round_path(sid, root_sid), "review record")

    def _state_record(self, root_sid):
        return self._read_json(self._state_path(root_sid), "review state")

    def _task_path(self, sid):
        return os.path.join(self.case.state, sid + ".json")

    def _occ_path(self, pane):
        key = hashlib.sha256(
            ("local-seat-internal\n" + pane).encode("utf-8")).hexdigest()
        return os.path.join(self.case.trust_dir(), "receipt-occupancy",
                            "occ-" + key + ".json")

    def _rework_reservations(self, root_sid):
        root = self._review_root(root_sid)
        if not os.path.isdir(root):
            return []
        return sorted(fn for fn in os.listdir(root)
                      if fn.startswith("rework-") and fn.endswith(".json"))

    def _write_raw_600(self, path, raw):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(raw)
        os.chmod(path, 0o600)

    def _task_files(self, state_dir=None):
        state_dir = state_dir or self.case.state
        if not os.path.isdir(state_dir):
            return []
        return sorted(fn for fn in os.listdir(state_dir)
                      if fn.endswith(".json"))

    def _prompt_count(self, world, pane=None):
        calls = world.prompt_calls()
        if pane is None:
            return len(calls)
        return len([p for p in calls if p[1] == pane])

    def _last_prompt(self, world, pane):
        prompts = [p[2] for p in world.prompt_calls() if p[1] == pane]
        if not prompts:
            self.fail(f"no prompt sent to {pane}: {world.prompt_calls()!r}")
        return prompts[-1]

    def _ask_task(self, world, spec, target="w1:p2", caller="w1:p1"):
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self.run_env(
            world, ["ask", target, raw, "--task", "--json"], caller)
        self.assertEqual(rc, 0, (out, err))
        return self._json_one(out, err)

    def _done(self, world, sid, target, summary):
        rc, out, err = self.run_env(
            world, ["done", sid, "--summary", summary, "--json"], target)
        self.assertEqual(rc, 0, (out, err))
        return out

    def _wait(self, world, sid, target="w1:p2", caller="w1:p1",
              timeout=2):
        rc, out, err = self.run_env(
            world, ["wait", target, sid, "--timeout", str(timeout), "--json"],
            caller)
        self.assertEqual(rc, 0, (out, err))
        return self._json_one(out, err)

    def _claim_payment(self, world, target="w1:p2",
                       summary="净差额 +1 分（summary-marker-7491）",
                       spec=None):
        spec = _copy_spec(spec or PAYMENT_SPEC)
        asked = self._ask_task(world, spec, target)
        sid = asked.get("shortid")
        card_id = asked.get("card_id")
        self.assertTrue(isinstance(sid, str) and len(sid) == 12,
                        asked)
        self.assertTrue(isinstance(card_id, str) and card_id, asked)
        self._done(world, sid, target, summary)
        waited = self._wait(world, sid, target)
        return {"sid": sid, "card_id": card_id, "spec": spec,
                "ask": asked, "wait": waited, "summary": summary,
                "target": target}

    def _accept_checks(self, n=2, evidence=True):
        checks = []
        for i in range(1, n + 1):
            row = {"id": f"A{i}", "state": "verified"}
            if evidence:
                row["evidence_ref"] = f"ev-a{i}-r1"
            checks.append(row)
        return checks

    def _accept_json(self, n=2, reviewer=None, opinion_ref=None,
                     reason=None, evidence=True):
        obj = {"checks": self._accept_checks(n, evidence=evidence)}
        if reviewer is not None:
            obj["reviewer"] = reviewer
        if opinion_ref is not None:
            obj["opinion_ref"] = opinion_ref
        if reason is not None:
            obj["reason"] = reason
        return json.dumps(obj, ensure_ascii=False)

    def _rework_input(self):
        return {
            "checks": [
                {"id": "A1", "state": "failed",
                 "note": "缺差异行编号及带符号差额"},
                {"id": "A2", "state": "verified",
                 "evidence_ref": "recalc-net-v1"},
            ],
            "reason": "A1 缺少差异行编号和带符号的差额，请补齐",
        }

    def _rework_json(self):
        return json.dumps(self._rework_input(), ensure_ascii=False)


class TestReviewLifecycle(_IssueBase):
    def test_task_claim_creates_review_record_with_permissions_and_payload_fields(self):
        w = self.fresh()
        spec = _copy_spec()
        summary = "净差额 +1 分（summary-marker-7491）"
        asked = self._ask_task(w, spec)
        sid = asked.get("shortid")
        card_id = asked.get("card_id")
        self._done(w, sid, "w1:p2", summary)
        status_before = None
        rc_s, out_s, err_s = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        status_before = self._json_one(out_s, err_s)
        self.assertNotIn("review", status_before)
        self.assertEqual(list(status_before.get("tasks", {}).keys()),
                         ["running", "done", "cancelled"])
        rc_r, out_r, err_r = self._review(w, sid, "show", "w1:p1")
        self._assert_error(rc_r, out_r, err_r, 3, "not_found")
        wdata = self._wait(w, sid, "w1:p2")
        self.assertEqual(wdata.get("review_state"), "pending_review", wdata)
        self.assertEqual(wdata.get("round"), 1, wdata)
        self.assertEqual(wdata.get("root_card_id"), card_id, wdata)
        self.assertIs(wdata.get("requires_review"), True, wdata)
        rc_again, out_again, err_again = self.run_env(
            w, ["wait", "w1:p2", sid, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_again, 3, (out_again, err_again))
        review_path = self._round_path(sid)
        self.assertTrue(os.path.isfile(review_path), review_path)
        self.assertFalse(os.path.islink(review_path))
        fst = os.lstat(review_path)
        self.assertEqual(stat.S_IMODE(fst.st_mode), 0o600)
        for path in (os.path.join(self.case.state, ".reviews"),
                     self._review_root(sid),
                     os.path.join(self.case.state, ".reviews", "by-sid")):
            self.assertTrue(os.path.isdir(path), path)
            self.assertEqual(stat.S_IMODE(os.lstat(path).st_mode), 0o700,
                             path)
        rec = self._review_record(sid)
        self.assertEqual(rec.get("task_spec"), spec)
        self.assertEqual(rec.get("claim_state"), "claimed", rec)
        self.assertIsInstance(rec.get("claimed_at"), (int, float))
        raw_review = self._read_bytes(review_path).decode("utf-8")
        self.assertNotIn("summary-marker-7491", raw_review)
        self.assertNotIn(summary, raw_review)
        state = self._state_record(sid)
        self.assertEqual(state.get("latest_sid"), sid)
        self.assertEqual(state.get("round"), 1)
        self.assertEqual(state.get("review_state"), "pending_review")
        ptr = self._read_json(self._by_sid_path(sid), "by-sid pointer")
        self.assertEqual(ptr, {"root_sid": sid, "sid": sid})
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "consumed")

    def test_delivery_frees_executor_seat_before_acceptance_and_before_wait(self):
        w = self.fresh()
        spec = _copy_spec()
        asked = self._ask_task(w, spec)
        sid = asked.get("shortid")
        self._done(w, sid, "w1:p2", "first delivery summary")
        self.assertEqual(self._prompt_count(w, "w1:p2"), 1)
        spec2 = _copy_spec({"objective": "核对另一批合成样例",
                            "acceptance": ["结果正确"]})
        raw2 = json.dumps(spec2, ensure_ascii=False)
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", raw2, "--task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        second = self._json_one(out, err)
        self.assertNotEqual(second.get("shortid"), sid)
        self.assertEqual(self._prompt_count(w, "w1:p2"), 2)
        status1 = self._read_json(self._task_path(sid), "first record")
        self.assertEqual(status1.get("status"), "done")
        self.assertNotIn("review_state", status1)
        self.assertFalse(os.path.exists(self._round_path(sid)),
                         "review record must be created only at claim")

    def test_review_show_read_only_and_never_reads_stdin(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        paths = [self._round_path(sid), self._state_path(sid),
                 self._by_sid_path(sid)]
        before = [(self._read_bytes(p), os.lstat(p).st_mtime_ns)
                  for p in paths]
        prompts = self._prompt_count(w)
        rc, out, err = self._review(
            w, sid, "show", "w1:p1", stdin_obj=_NoReadSpy())
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        self.assertIs(data.get("ok"), True, data)
        self.assertEqual(data.get("review_state"), "pending_review", data)
        self.assertEqual(data.get("objective"), info["spec"]["objective"])
        self.assertEqual(data.get("constraints"), info["spec"]["constraints"])
        self.assertIs(data.get("scope_present"), True, data)
        self.assertEqual(data.get("scope"), info["spec"]["scope"])
        self.assertIs(data.get("requires_reply"), False, data)
        after = [(self._read_bytes(p), os.lstat(p).st_mtime_ns)
                 for p in paths]
        self.assertEqual(before, after)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_legacy_task_no_review_record_and_unchanged_wait_payload(self):
        w = self.fresh()
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", "ordinary natural task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        asked = self._json_one(out, err)
        sid = asked.get("shortid")
        self._done(w, sid, "w1:p2", "legacy body")
        wdata = self._wait(w, sid, "w1:p2")
        for key in ("review_state", "round", "root_card_id",
                    "requires_review"):
            self.assertNotIn(key, wdata)
        self.assertFalse(
            os.path.exists(os.path.join(self.case.state, ".reviews")),
            "legacy task must not create review store")
        rc_r, out_r, err_r = self._review(w, sid, "show", "w1:p1")
        self._assert_error(rc_r, out_r, err_r, 3, "not_found")


    def test_review_requires_claim_evidence_and_consumed_task_before_write(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        rec = self._review_record(sid)
        rec["claim_state"] = "pending"
        rec["claimed_at"] = None
        self._write_json_600(self._round_path(sid), rec)
        task_path = self._task_path(sid)
        task_rec = self._read_json(task_path, "task record")
        task_rec.pop("review_claim", None)
        self._write_json_600(task_path, task_rec)
        for action, stdin_text in (("show", ""),
                                   ("accept", self._accept_json())):
            with self.subTest(case="pending", action=action):
                rc, out, err = self._review(
                    w, sid, action, "w1:p1", stdin_text=stdin_text)
                self._assert_error(rc, out, err, 3, "not_found")
        w2 = self.fresh()
        info2 = self._claim_payment(w2)
        sid2 = info2["sid"]
        task_path = self._task_path(sid2)
        task_rec = self._read_json(task_path, "task record")
        task_rec["status"] = "done"
        self._write_json_600(task_path, task_rec)
        before = self._read_bytes(self._round_path(sid2))
        prompts = self._prompt_count(w2)
        rc, out, err = self._review(
            w2, sid2, "accept", "w1:p1", stdin_text=self._accept_json())
        self._assert_error(rc, out, err, 6, "review_not_ready")
        self.assertEqual(self._read_bytes(self._round_path(sid2)), before)
        self.assertEqual(self._prompt_count(w2), prompts)


class TestReviewAuthorization(_IssueBase):
    def test_non_origin_panes_refused_policy_11_zero_writes(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        paths = [self._round_path(sid), self._state_path(sid),
                 self._by_sid_path(sid)]
        before = [(self._read_bytes(p), os.lstat(p).st_mtime_ns)
                  for p in paths]
        prompts = self._prompt_count(w)
        marker = "note-non-origin-marker"
        hold_input = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "e1"},
                {"id": "A2", "state": "unverified", "note": marker},
            ],
            "reason": "hold",
        }, ensure_ascii=False)
        cases = [
            ("w1:p3", "show", ""),
            ("w1:p3", "hold", hold_input),
            ("w1:p3", "accept", self._accept_json()),
            ("w1:p3", "rework", self._rework_json()),
            ("w1:p2", "show", ""),
            ("w1:p2", "accept", self._accept_json()),
        ]
        for caller, action, stdin_text in cases:
            with self.subTest(caller=caller, action=action):
                rc, out, err = self._review(w, sid, action, caller,
                                            stdin_text=stdin_text)
                self._assert_error(rc, out, err, 11, "policy_blocked")
                self.assertNotIn(marker, out + err)
        after = [(self._read_bytes(p), os.lstat(p).st_mtime_ns)
                 for p in paths]
        self.assertEqual(before, after)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_trusted_handler_caller_refused_policy_11(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        rec = self._review_record(sid)
        gid = rec.get("caller_grant_id")
        actor = {"kind": "trusted_handler", "binding": "active",
                 "pane": "w1:p1", "grant_id": gid,
                 "label": "hao-cedar-techlead-#trusted"}
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        with mock.patch.object(hao, "_caller_actor",
                               return_value=actor):
            for action, stdin_text in (("show", ""),
                                       ("accept", self._accept_json()),
                                       ("hold", json.dumps({
                                           "checks": self._accept_checks()}))):
                with self.subTest(action=action):
                    rc, out, err = self._review(
                        w, sid, action, "w1:p1", stdin_text=stdin_text)
                    self._assert_error(rc, out, err, 11, "policy_blocked")
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_review_process_anchor_change_refused_policy_11(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        sample = self.case._sample_for("w1:p1", "claude")
        altered = dict(sample)
        altered["agent_pid"] = int(altered["agent_pid"]) + 999
        altered["pane_id"] = "w1:p1"
        with mock.patch.object(hao, "_caller_process_binding",
                               side_effect=lambda pane, kind=None: altered):
            rc, out, err = self._review(
                w, sid, "accept", "w1:p1",
                stdin_text=self._accept_json())
            self._assert_error(rc, out, err, 11, "policy_blocked")
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_review_revoked_grant_refused_policy_11_zero_writes(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        rec = self._review_record(sid)
        gid = rec.get("caller_grant_id")
        self.assertRegex(gid or "", r"^[0-9a-f]{32}$")
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        with mock.patch.dict(os.environ, {
                "HAO_TRUST_DIR": self.case.trust_root,
                "HAO_TRUST_DOMAIN": "local"}, clear=False):
            led_mod.record_revoked_grant(gid)
        for action, stdin_text in (("show", ""),
                                   ("accept", self._accept_json())):
            with self.subTest(action=action):
                rc, out, err = self._review(w, sid, action, "w1:p1",
                                            stdin_text=stdin_text)
                self._assert_error(rc, out, err, 11, "policy_blocked")
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_review_trust_domain_change_refused_policy_11_zero_writes(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        with mock.patch.object(led_mod, "trust_domain_id",
                               return_value="f" * 32):
            rc, out, err = self._review(
                w, sid, "accept", "w1:p1",
                stdin_text=self._accept_json())
            self._assert_error(rc, out, err, 11, "policy_blocked")
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_review_write_rechecks_identity_inside_l2(self):
        for action, stdin_text in (
                ("hold", self._accept_json()),
                ("accept", self._accept_json()),
                ("rework", self._rework_json())):
            with self.subTest(action=action):
                w = self.fresh()
                info = self._claim_payment(w)
                sid = info["sid"]
                rec = self._review_record(sid)
                gid = rec.get("caller_grant_id")
                good = {"kind": "trusted_coordinator", "binding": "active",
                        "pane": "w1:p1", "grant_id": gid,
                        "label": "hao-cedar-techlead-#trusted"}
                calls = []
                state = {"depth": 0}
                orig_lock = hao._trust_mutation_lock

                @contextlib.contextmanager
                def wrapped_lock(timeout=None, _orig=orig_lock,
                                 _state=state):
                    _state["depth"] += 1
                    try:
                        with _orig(timeout=timeout):
                            yield
                    finally:
                        _state["depth"] -= 1

                def chk(record, in_trust_lock=False, _calls=calls,
                        _good=good, _state=state):
                    _calls.append((in_trust_lock, _state["depth"]))
                    if len(_calls) == 1:
                        return _good, None
                    return None, "E_TRUST_AUTHORITY"

                before = self._read_bytes(self._round_path(sid))
                prompts = self._prompt_count(w)
                with mock.patch.object(hao, "_trust_mutation_lock",
                                       wrapped_lock), \
                        mock.patch.object(hao, "_controlled_caller_check",
                                          side_effect=chk):
                    rc, out, err = self._review(
                        w, sid, action, "w1:p1", stdin_text=stdin_text)
                    self._assert_error(rc, out, err, 11, "policy_blocked")
                self.assertGreaterEqual(len(calls), 2, calls)
                self.assertEqual(calls[1][0], True, calls)
                self.assertEqual(calls[1][1], 1, calls)
                self.assertEqual(self._read_bytes(self._round_path(sid)),
                                 before)
                self.assertEqual(self._prompt_count(w), prompts)


class TestReviewAccept(_IssueBase):
    def test_accept_incomplete_failed_or_unverified_refused_records_unchanged(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        cases = [
            json.dumps({"checks": [
                {"id": "A1", "state": "failed",
                 "note": "缺差异行编号及带符号差额"},
                {"id": "A2", "state": "verified",
                 "evidence_ref": "recalc-net-v1"},
            ]}, ensure_ascii=False),
            json.dumps({"checks": [
                {"id": "A1", "state": "unverified"},
                {"id": "A2", "state": "verified",
                 "evidence_ref": "recalc-net-v1"},
            ]}, ensure_ascii=False),
            json.dumps({"checks": [
                {"id": "A1", "state": "verified"},
                {"id": "A2", "state": "verified",
                 "evidence_ref": "recalc-net-v1"},
            ]}, ensure_ascii=False),
        ]
        for raw in cases:
            with self.subTest(raw=raw[:80]):
                rc, out, err = self._review(w, sid, "accept", "w1:p1",
                                            stdin_text=raw)
                self._assert_error(rc, out, err, 6, "review_incomplete")
                self.assertEqual(self._read_bytes(self._round_path(sid)),
                                 before)
                rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
                self.assertEqual(rc_s, 0, (out_s, err_s))
                self.assertEqual(self._json_one(out_s, err_s).get("review_state"),
                                 "pending_review")
        self.assertEqual(self._prompt_count(w), prompts)

    def test_review_accept_direct_pass_no_prompt_no_new_task_idempotent(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        summary = info["summary"]
        prompts = self._prompt_count(w)
        task_files = self._task_files()
        calls_before = len(w.calls)
        accept_raw = self._accept_json()
        with mock.patch.object(hao.subprocess, "Popen",
                               side_effect=AssertionError("spawn not allowed")):
            rc, out, err = self._review(w, sid, "accept", "w1:p1",
                                        stdin_text=accept_raw)
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        self.assertIs(data.get("ok"), True, data)
        self.assertIs(data.get("accepted"), True, data)
        self.assertEqual(data.get("review_state"), "accepted", data)
        self.assertIs(data.get("requires_reply"), False, data)
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), task_files)
        new_calls = w.calls[calls_before:]
        allowed_reads = (("pane", "get"), ("agent", "get"))
        for _m, cmd in new_calls:
            self.assertIn(tuple(cmd[:2]), allowed_reads,
                          f"accept must not invoke herdr actions: {cmd!r}")
        rec = self._review_record(sid)
        self.assertEqual(rec.get("review_state"), "accepted")
        self.assertIsInstance(rec.get("accepted_at"), (int, float))
        self.assertEqual(self._state_record(sid).get("review_state"),
                         "accepted")
        self.assertNotIn(summary, self._read_bytes(
            self._round_path(sid)).decode("utf-8"))
        rc_s, out_s, err_s = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        status = self._json_one(out_s, err_s)
        self.assertIn("review", status)
        self.assertGreaterEqual(status["review"].get("accepted", 0), 1)
        self.assertTrue(all(isinstance(v, int)
                            for v in status["review"].values()))
        rc_sh, out_sh, err_sh = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_sh, 0, (out_sh, err_sh))
        self.assertEqual(self._json_one(out_sh, err_sh).get("review_state"),
                         "accepted")
        round_bytes = self._read_bytes(self._round_path(sid))
        state_bytes = self._read_bytes(self._state_path(sid))
        round_mtime = os.lstat(self._round_path(sid)).st_mtime_ns
        state_mtime = os.lstat(self._state_path(sid)).st_mtime_ns
        rc_re, out_re, err_re = self._review(w, sid, "accept", "w1:p1",
                                             stdin_text=accept_raw)
        self.assertEqual(rc_re, 0, (out_re, err_re))
        re_data = self._json_one(out_re, err_re)
        self.assertIs(re_data.get("already"), True, re_data)
        self.assertEqual(self._read_bytes(self._round_path(sid)), round_bytes)
        self.assertEqual(self._read_bytes(self._state_path(sid)), state_bytes)
        self.assertEqual(os.lstat(self._round_path(sid)).st_mtime_ns,
                         round_mtime)
        self.assertEqual(os.lstat(self._state_path(sid)).st_mtime_ns,
                         state_mtime)
        different = self._accept_json(reason="different conclusion")
        rc_d, out_d, err_d = self._review(w, sid, "accept", "w1:p1",
                                          stdin_text=different)
        self._assert_error(rc_d, out_d, err_d, 6, "review_already_decided")
        rc_rw, out_rw, err_rw = self._review(w, sid, "rework", "w1:p1",
                                             stdin_text=self._rework_json())
        self._assert_error(rc_rw, out_rw, err_rw, 6,
                           "review_already_decided")
        self.assertEqual(self._read_bytes(self._round_path(sid)), round_bytes)
        spec2 = _copy_spec({"objective": "新的独立核对任务",
                            "acceptance": ["结果正确"]})
        rc2, out2, err2 = self.run_env(
            w, ["ask", "w1:p2", json.dumps(spec2, ensure_ascii=False),
                "--task", "--json"], "w1:p1")
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(self._prompt_count(w), prompts + 1)

    def test_review_accept_succeeds_after_execution_expiry(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        rec = self._read_json(self._task_path(sid), "task record")
        expires = rec.get("expires_at")
        future = (float(expires) + 1000.0
                  if isinstance(expires, (int, float)) else time.time() + 5000)
        with mock.patch.object(hao.time, "time", return_value=future):
            rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
            self.assertEqual(rc_s, 0, (out_s, err_s))
            rc, out, err = self._review(
                w, sid, "accept", "w1:p1",
                stdin_text=self._accept_json())
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(self._json_one(out, err).get("review_state"),
                             "accepted")
        self.assertEqual(self._review_record(sid).get("review_state"),
                         "accepted")

    def test_unclaimed_expired_task_creates_no_review_record(self):
        w = self.fresh()
        asked = self._ask_task(w, _copy_spec())
        sid = asked.get("shortid")
        rec_path = self._task_path(sid)
        rec = self._read_json(rec_path, "task record")
        rec["expires_at"] = time.time() - 5
        self._write_json_600(rec_path, rec)
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", sid, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_w, 11, (out_w, err_w))
        self.assertFalse(
            os.path.exists(os.path.join(self.case.state, ".reviews")))
        rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
        self._assert_error(rc_s, out_s, err_s, 3, "not_found")
        rc_a, out_a, err_a = self._review(
            w, sid, "accept", "w1:p1",
            stdin_text=self._accept_json())
        self._assert_error(rc_a, out_a, err_a, 3, "not_found")

    def test_status_review_summary_counts_and_omission_when_unauthorized(self):
        w = self.fresh()
        rc0, out0, err0 = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc0, 0, (out0, err0))
        st0 = self._json_one(out0, err0)
        self.assertNotIn("review", st0)
        self.assertEqual(set(st0.get("tasks", {}).keys()),
                         {"running", "done", "cancelled"})
        info = self._claim_payment(w)
        sid = info["sid"]
        rc1, out1, err1 = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc1, 0, (out1, err1))
        st1 = self._json_one(out1, err1)
        self.assertEqual(set(st1.get("tasks", {}).keys()),
                         {"running", "done", "cancelled"})
        self.assertIn("review", st1, st1)
        self.assertGreaterEqual(st1["review"].get("pending_review", 0), 1)
        self.assertTrue(all(isinstance(v, int)
                            for v in st1["review"].values()))
        self.assertNotIn(info["spec"]["objective"], json.dumps(st1))
        rc_u, out_u, err_u = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p2")
        self.assertEqual(rc_u, 0, (out_u, err_u))
        self.assertNotIn("review", self._json_one(out_u, err_u))
        rc_a, out_a, err_a = self._review(
            w, sid, "accept", "w1:p1", stdin_text=self._accept_json())
        self.assertEqual(rc_a, 0, (out_a, err_a))
        rc2, out2, err2 = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc2, 0, (out2, err2))
        st2 = self._json_one(out2, err2)
        self.assertGreaterEqual(st2.get("review", {}).get("accepted", 0), 1)
        self.assertNotIn("pending_review", st2.get("review", {}))

    def test_wrong_task_isolation_and_pointer_roots(self):
        w = self.fresh()
        info1 = self._claim_payment(w)
        sid1 = info1["sid"]
        spec2 = _copy_spec({"objective": "第二件独立核对",
                            "acceptance": ["独立正确"]})
        info2 = self._claim_payment(w, spec=spec2,
                                    summary="second body marker-9922")
        sid2 = info2["sid"]
        self.assertNotEqual(sid1, sid2)
        rec2_before = self._read_bytes(self._round_path(sid2))
        state2_before = self._read_bytes(self._state_path(sid2))
        rc, out, err = self._review(
            w, sid1, "accept", "w1:p1", stdin_text=self._accept_json())
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self._review_record(sid1).get("review_state"),
                         "accepted")
        self.assertEqual(self._review_record(sid2).get("review_state"),
                         "pending_review")
        self.assertEqual(self._read_bytes(self._round_path(sid2)),
                         rec2_before)
        self.assertEqual(self._read_bytes(self._state_path(sid2)),
                         state2_before)
        self.assertEqual(self._read_json(self._by_sid_path(sid1)),
                         {"root_sid": sid1, "sid": sid1})
        self.assertEqual(self._read_json(self._by_sid_path(sid2)),
                         {"root_sid": sid2, "sid": sid2})
        rc_s, out_s, err_s = self._review(w, sid2, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertEqual(self._json_one(out_s, err_s).get("review_state"),
                         "pending_review")

    def test_invalid_shortid_and_corrupt_review_file_clean_errors(self):
        w = self.fresh()
        for bad in ("../evil", "ZZZ", "hao-nothex"):
            with self.subTest(bad=bad):
                rc, out, err = self._review(w, bad, "show", "w1:p1")
                self._assert_error(rc, out, err, 2, "invalid_review",
                                   field="shortid",
                                   expected=SHORTID_EXPECTED)
        self.assertFalse(
            os.path.exists(os.path.join(self.case.state, ".reviews")))
        info = self._claim_payment(w)
        sid = info["sid"]
        self._write_json_600(self._round_path(sid), None, raw="not-json{{{")
        rc, out, err = self._review(w, sid, "show", "w1:p1")
        self._assert_error(rc, out, err, 8, "review_store_unavailable")
        self.assertNotIn("Traceback", out + err)
        self.assertNotIn(self.case.state, out + err)


class TestReviewHoldAndHumanGate(_IssueBase):
    def test_hold_records_designated_reviewer_and_refuses_mismatch(self):
        w = self.fresh()
        info = self._claim_payment(w, spec=_copy_spec(ANNOUNCE_SPEC),
                                   summary="草稿已交付")
        sid = info["sid"]
        prompts = self._prompt_count(w)
        files = self._task_files()
        hold_input = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "ev-1"},
                {"id": "A2", "state": "verified", "evidence_ref": "ev-2"},
                {"id": "A3", "state": "unverified",
                 "note": "等待指定审核人意见"},
            ],
            "reviewer": "ops-approver",
            "reason": "需指定人确认",
        }, ensure_ascii=False)
        rc, out, err = self._review(w, sid, "hold", "w1:p1",
                                    stdin_text=hold_input)
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        self.assertIs(data.get("held"), True, data)
        self.assertEqual(data.get("review_state"), "pending_review", data)
        self.assertEqual(data.get("reviewer"), "ops-approver", data)
        rec = self._review_record(sid)
        self.assertEqual(rec.get("designated_reviewer"), "ops-approver")
        self.assertEqual(rec.get("reviewer"), "ops-approver")
        self.assertEqual(rec.get("reason"), "需指定人确认")
        states = {c["id"]: c["state"] for c in rec.get("checks", [])}
        self.assertEqual(states, {"A1": "verified", "A2": "verified",
                                  "A3": "unverified"})
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        before = self._read_bytes(self._round_path(sid))
        bad = json.loads(hold_input)
        bad["reviewer"] = "intruder"
        rc2, out2, err2 = self._review(
            w, sid, "hold", "w1:p1",
            stdin_text=json.dumps(bad, ensure_ascii=False))
        self._assert_error(rc2, out2, err2, 6, "reviewer_mismatch")
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._review_record(sid).get("designated_reviewer"),
                         "ops-approver")
        self.assertEqual(self._prompt_count(w), prompts)

    def test_accept_requires_designated_reviewer_opinion_and_is_terminal(self):
        w = self.fresh()
        info = self._claim_payment(w, spec=_copy_spec(ANNOUNCE_SPEC),
                                   summary="草稿已交付")
        sid = info["sid"]
        hold_input = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "ev-1"},
                {"id": "A2", "state": "verified", "evidence_ref": "ev-2"},
                {"id": "A3", "state": "unverified",
                 "note": "等待指定审核人意见"},
            ],
            "reviewer": "ops-approver",
            "reason": "需指定人确认",
        }, ensure_ascii=False)
        rc_h, out_h, err_h = self._review(w, sid, "hold", "w1:p1",
                                          stdin_text=hold_input)
        self.assertEqual(rc_h, 0, (out_h, err_h))
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        files = self._task_files()
        unverified = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "ev-1"},
                {"id": "A2", "state": "verified", "evidence_ref": "ev-2"},
                {"id": "A3", "state": "unverified"},
            ],
            "reviewer": "ops-approver",
            "opinion_ref": "ops-ok-001",
        }, ensure_ascii=False)
        gated = [
            (unverified, 6),
            (self._accept_json(n=3, reviewer="ops-approver"), 6),
            (self._accept_json(n=3, reviewer="intruder",
                               opinion_ref="ops-ok-001"), 6),
            (self._accept_json(n=3, opinion_ref="ops-ok-001"), 6),
        ]
        for raw, expected in gated:
            with self.subTest(raw=raw[:70]):
                rc, out, err = self._review(w, sid, "accept", "w1:p1",
                                            stdin_text=raw)
                self._assert_error(rc, out, err, expected,
                                   "review_incomplete")
                self.assertEqual(self._read_bytes(self._round_path(sid)),
                                 before)
        ok = self._accept_json(n=3, reviewer="ops-approver",
                               opinion_ref="ops-ok-001")
        rc_a, out_a, err_a = self._review(w, sid, "accept", "w1:p1",
                                          stdin_text=ok)
        self.assertEqual(rc_a, 0, (out_a, err_a))
        data = self._json_one(out_a, err_a)
        self.assertIs(data.get("accepted"), True, data)
        self.assertEqual(data.get("review_state"), "accepted", data)
        self.assertEqual(data.get("reviewer"), "ops-approver", data)
        self.assertEqual(data.get("opinion_ref"), "ops-ok-001", data)
        self.assertIs(data.get("requires_reply"), False, data)
        rec = self._review_record(sid)
        self.assertEqual(rec.get("review_state"), "accepted")
        self.assertEqual(rec.get("reviewer"), "ops-approver")
        self.assertEqual(rec.get("opinion_ref"), "ops-ok-001")
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        after_accept_bytes = self._read_bytes(self._round_path(sid))
        rc_h2, out_h2, err_h2 = self._review(
            w, sid, "hold", "w1:p1", stdin_text=hold_input)
        self._assert_error(rc_h2, out_h2, err_h2, 6,
                           "review_already_decided")
        ann_rework = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "ev-1"},
                {"id": "A2", "state": "verified", "evidence_ref": "ev-2"},
                {"id": "A3", "state": "failed", "note": "needs redo"},
            ],
            "reason": "redo",
        }, ensure_ascii=False)
        rc_rw, out_rw, err_rw = self._review(
            w, sid, "rework", "w1:p1", stdin_text=ann_rework)
        self._assert_error(rc_rw, out_rw, err_rw, 6,
                           "review_already_decided")
        self.assertEqual(self._read_bytes(self._round_path(sid)),
                         after_accept_bytes)


class TestReviewInputAndStore(_IssueBase):
    def test_review_input_strict_json_schema_and_ttY_rejections(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        raw_cases = [
            ("hold", '{"checks": [{"id":"A1","state":"verified",'
                     '"evidence_ref":"e1","evidence_ref":"e2"},'
                     '{"id":"A2","state":"verified",'
                     '"evidence_ref":"e2"}]}', "<json>",
             "valid JSON object"),
            ("hold", '{"checks": [{"id":"A1","state":"verified",'
                     '"evidence_ref":"e1","note":NaN}]}',
             "<json>", "valid JSON object"),
            ("hold", '["x"]', "<json>", "valid JSON object"),
            ("hold", json.dumps({"checks": [{"id": "A1", "state": "verified",
                                             "evidence_ref": "e1",
                                             "note": "x" * 17000}]}),
             "<json>", "valid JSON object"),
            ("hold", '{"objective":"hacked"}', "objective", TOP_EXPECTED),
            ("hold", '{"checks":[]}', "checks",
             "nonempty list of check objects"),
            ("hold", '{"checks":[{"id":"A1","state":"verified",'
                     '"evidence_ref":"e1","unknown":1}]}',
             "checks", INNER_EXPECTED),
            ("hold", '{"checks":[{"id":"A1","state":"verified",'
                     '"evidence_ref":"e1"},{"id":"A1","state":"verified",'
                     '"evidence_ref":"e2"}]}', "checks", IDS_EXPECTED),
            ("hold", '{"checks":[{"id":"A1","state":"maybe",'
                     '"evidence_ref":"e1"},{"id":"A2","state":"verified",'
                     '"evidence_ref":"e2"}]}', "checks", STATE_EXPECTED),
            ("hold", '{"checks":[{"id":"A1","state":"verified",'
                     '"evidence_ref":"bad/path"},{"id":"A2","state":'
                     '"verified","evidence_ref":"e2"}]}',
             "evidence_ref", "safe reference token"),
            ("hold", '{"checks":[{"id":"A1","state":"verified",'
                     '"evidence_ref":"e1","note":"   "},'
                     '{"id":"A2","state":"verified","evidence_ref":"e2"}]}',
             "note", "short note text"),
            ("hold", json.dumps({"checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "e1",
                 "note": "x" * 501},
                {"id": "A2", "state": "verified", "evidence_ref": "e2"}]}),
             "note", "short note text"),
            ("hold", json.dumps({"checks": self._accept_checks(),
                                 "reason": "x" * 1001}),
             "reason", "short text"),
            ("hold", json.dumps({"checks": self._accept_checks(),
                                 "reviewer": "has space"}),
             "reviewer", "safe reference token"),
            ("hold", json.dumps({"checks": self._accept_checks(),
                                 "opinion_ref": "a/b"}),
             "opinion_ref", "safe reference token"),
            ("rework", json.dumps({
                "checks": [{"id": "A1", "state": "failed"},
                           {"id": "A2", "state": "verified",
                            "evidence_ref": "e2"}]}),
             "reason", "nonempty rework instruction"),
            ("rework", json.dumps({
                "checks": [{"id": "A1", "state": "failed"},
                           {"id": "A2", "state": "verified",
                            "evidence_ref": "e2"}],
                "reason": "   "}),
             "reason", "nonempty rework instruction"),
            ("rework", json.dumps({
                "checks": self._accept_checks(), "reason": "redo"}),
             "checks", "at least one failed or unverified check"),
            ("rework", json.dumps({
                "checks": [{"id": "A1", "state": "failed"},
                           {"id": "A2", "state": "verified",
                            "evidence_ref": "e2"}],
                "reason": "redo", "objective": "hacked"}),
             "objective", TOP_EXPECTED),
        ]
        for action, raw, field, expected in raw_cases:
            with self.subTest(action=action, field=field,
                              raw=raw[:40]):
                rc, out, err = self._review(
                    w, sid, action, "w1:p1", stdin_text=raw)
                self._assert_error(rc, out, err, 2, "invalid_review",
                                   field=field, expected=expected)
                self.assertNotIn("hacked", out)
                self.assertEqual(self._read_bytes(self._round_path(sid)),
                                 before)
        rc_tty, out_tty, err_tty = self._review(
            w, sid, "hold", "w1:p1", stdin_obj=_TTYSpy())
        self._assert_error(rc_tty, out_tty, err_tty, 2, "invalid_review",
                           field="stdin", expected="non-TTY JSON")
        rc_u, out_u, err_u = self._review(
            w, sid, "hold", "w1:p1", stdin_obj=io.BytesIO(b"\xff\xfe"))
        self._assert_error(rc_u, out_u, err_u, 2, "invalid_review",
                           field="<json>", expected="valid JSON object")
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_review_root_secret_scan_note_reason_policy_11_no_echo(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        b = hao._boundary()
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        marker = "SYNTHETIC_MARKER_TC41_NOTE"
        raw_hold = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "e1",
                 "note": "public " + marker},
                {"id": "A2", "state": "unverified"},
            ],
            "reason": "hold",
        }, ensure_ascii=False)
        with mock.patch.object(b, "scan_root_secrets",
                               side_effect=lambda s: marker in (s or "")):
            rc, out, err = self._review(w, sid, "hold", "w1:p1",
                                        stdin_text=raw_hold)
        self._assert_error(rc, out, err, 11, "policy_blocked")
        self.assertNotIn(marker, out + err)
        marker2 = "秘密标记词"
        raw_escaped = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "e1"},
                {"id": "A2", "state": "unverified", "note": marker2},
            ],
            "reason": "public hold",
        }, ensure_ascii=True)
        self.assertNotIn(marker2, raw_escaped)
        with mock.patch.object(b, "scan_root_secrets",
                               side_effect=lambda s: marker2 in (s or "")):
            rc2, out2, err2 = self._review(w, sid, "hold", "w1:p1",
                                           stdin_text=raw_escaped)
        self._assert_error(rc2, out2, err2, 11, "policy_blocked")
        self.assertNotIn(marker2, out2 + err2)
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._prompt_count(w), prompts)

    def test_review_store_permissions_lock_and_cleanup_preservation(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        hold_raw = json.dumps({
            "checks": self._accept_checks(),
            "reason": "hold",
        })
        rc, out, err = self._review(w, sid, "hold", "w1:p1",
                                    stdin_text=hold_raw)
        self.assertEqual(rc, 0, (out, err))
        lock_path = os.path.join(self._review_root(sid), "root.lock")
        self.assertTrue(os.path.isfile(lock_path), lock_path)
        self.assertEqual(stat.S_IMODE(os.lstat(lock_path).st_mode), 0o600)
        round_path = self._round_path(sid)
        state_path = self._state_path(sid)
        ptr_path = self._by_sid_path(sid)
        before = [(self._read_bytes(p), os.lstat(p).st_mtime_ns)
                  for p in (round_path, state_path, ptr_path)]
        rc_c, out_c, err_c = self.run_env(
            w, ["clean", "--all", "--json"], "w1:p1")
        self.assertEqual(rc_c, 0, (out_c, err_c))
        led = hao._load_module("hao_ledger", "ledger.py")
        with mock.patch.dict(os.environ, {
                "HAO_STATE_DIR": self.case.state}, clear=False):
            led.Ledger()._tidy()
        after = [(self._read_bytes(p), os.lstat(p).st_mtime_ns)
                 for p in (round_path, state_path, ptr_path)]
        self.assertEqual(before, after)
        self.assertTrue(os.path.isfile(lock_path))
        rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))

    def test_review_ledger_store_helpers_validate_paths_and_lock(self):
        led = hao._load_module("hao_ledger", "ledger.py")
        for name in ("review_ensure_dirs", "review_write_atomic",
                     "review_read_json", "review_root_lock",
                     "review_round_path", "review_by_sid_path",
                     "review_state_path", "review_rework_path"):
            self.assertTrue(callable(getattr(led, name, None)), name)
        t_dir = os.path.join(self.case.tmp.name, "review-store-unit")
        os.mkdir(t_dir, mode=0o700)
        os.chmod(t_dir, 0o700)
        sid = "a1b2c3d4e5f6"
        led.review_ensure_dirs(t_dir, sid)
        for path in (os.path.join(t_dir, ".reviews"),
                     os.path.join(t_dir, ".reviews", sid),
                     os.path.join(t_dir, ".reviews", "by-sid")):
            self.assertTrue(os.path.isdir(path), path)
            self.assertEqual(stat.S_IMODE(os.lstat(path).st_mode), 0o700)
        rpath = led.review_round_path(t_dir, sid, sid)
        led.review_write_atomic(rpath, {"x": 1})
        self.assertEqual(stat.S_IMODE(os.lstat(rpath).st_mode), 0o600)
        self.assertEqual(led.review_read_json(rpath), {"x": 1})
        self.assertIsNone(led.review_read_json(
            led.review_round_path(t_dir, sid, "ffffffffffff")))
        with led.review_root_lock(t_dir, sid):
            pass
        lock_path = os.path.join(t_dir, ".reviews", sid, "root.lock")
        self.assertTrue(os.path.isfile(lock_path))
        self.assertEqual(stat.S_IMODE(os.lstat(lock_path).st_mode), 0o600)
        bad = os.path.join(self.case.tmp.name, "review-store-bad")
        os.mkdir(bad, mode=0o700)
        os.chmod(bad, 0o700)
        os.mkdir(os.path.join(bad, ".reviews"), mode=0o755)
        os.chmod(os.path.join(bad, ".reviews"), 0o755)
        with self.assertRaises(led.ControlledTransitionError) as cm:
            led.review_ensure_dirs(bad, sid)
        self.assertEqual(cm.exception.exit_code, 8)
        self._write_json_600(rpath, None, raw="broken")
        with self.assertRaises(led.ControlledTransitionError) as cm2:
            led.review_read_json(rpath)
        self.assertEqual(cm2.exception.exit_code, 8)


class TestReviewRework(_IssueBase):
    def _prepare_round2(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid1 = info["sid"]
        prompt_before = self._prompt_count(w, "w1:p2")
        rc, out, err = self._review(w, sid1, "rework", "w1:p1",
                                    stdin_text=self._rework_json())
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        new_sid = data.get("new_shortid")
        self.assertTrue(isinstance(new_sid, str) and len(new_sid) == 12,
                        data)
        self.assertEqual(self._prompt_count(w, "w1:p2"), prompt_before + 1)
        return w, info, data

    def test_rework_preserves_fields_highlights_failed_and_is_idempotent(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid1 = info["sid"]
        card1 = info["card_id"]
        spec = info["spec"]
        old_task_bytes = self._read_bytes(self._task_path(sid1))
        rc, out, err = self._review(w, sid1, "rework", "w1:p1",
                                    stdin_text=self._rework_json())
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        new_sid = data.get("new_shortid")
        self.assertTrue(isinstance(new_sid, str) and len(new_sid) == 12,
                        data)
        self.assertNotEqual(new_sid, sid1)
        self.assertEqual(data.get("shortid"), new_sid)
        self.assertEqual(data.get("previous_shortid"), sid1)
        self.assertEqual(data.get("action"), "rework")
        self.assertEqual(data.get("round"), 2)
        self.assertEqual(data.get("root_card_id"), card1)
        self.assertEqual(data.get("review_state"), "rework_requested")
        self.assertIn("A1", data.get("failed_items", []))
        self.assertTrue(data.get("card_id"))
        self.assertEqual(self._prompt_count(w, "w1:p2"), 2)
        prompt = self._last_prompt(w, "w1:p2")
        card, body = _parse_card_block(prompt)
        self.assertEqual(card.get("type"), "task")
        for key, value in spec.items():
            self.assertEqual(card.get(key), value, (key, card))
        self.assertEqual(card.get("task_id"), new_sid)
        self.assertEqual(card.get("card_id"), data.get("card_id"))
        changes = card.get("changes")
        self.assertIsInstance(changes, list, card)
        self.assertTrue(any("A1" in str(item) for item in changes), changes)
        self.assertIn("A1", body)
        self.assertTrue(any("缺差异行编号及带符号差额" in str(item)
                            for item in changes), changes)
        reason = self._rework_input()["reason"]
        self.assertTrue(any(reason in str(item) for item in changes), changes)
        self.assertIn(reason, prompt)
        parent_rec = self._review_record(sid1)
        self.assertEqual(parent_rec.get("review_state"), "rework_requested")
        self.assertEqual(parent_rec.get("rework_shortid"), new_sid)
        state = self._state_record(sid1)
        self.assertEqual(state.get("latest_sid"), new_sid)
        self.assertEqual(state.get("round"), 2)
        self.assertEqual(state.get("review_state"), "rework_requested")
        self.assertEqual(self._read_bytes(self._task_path(sid1)),
                         old_task_bytes)
        child_rec = self._read_json(self._task_path(new_sid),
                                    "child task record")
        self.assertEqual(child_rec.get("task_version"), 2)
        self.assertEqual(child_rec.get("purpose"), "assignment")
        self.assertEqual(child_rec.get("task_spec"), spec)
        self.assertEqual(child_rec.get("root_card_id"), card1)
        self.assertEqual(child_rec.get("round"), 2)
        self.assertEqual(child_rec.get("parent_sid"), sid1)
        self.assertEqual(child_rec.get("root_sid"), sid1)
        self.assertEqual(child_rec.get("reply_to"), card1)
        self.assertEqual(child_rec.get("card_id"), data.get("card_id"))
        self.assertEqual(child_rec.get("card_type"), "task")
        rc_sup, out_sup, err_sup = self._review(
            w, sid1, "accept", "w1:p1", stdin_text=self._accept_json())
        self._assert_error(rc_sup, out_sup, err_sup, 6, "superseded_round")
        files_before = self._task_files()
        rc_re, out_re, err_re = self._review(
            w, sid1, "rework", "w1:p1", stdin_text=self._rework_json())
        self.assertEqual(rc_re, 0, (out_re, err_re))
        re_data = self._json_one(out_re, err_re)
        self.assertIs(re_data.get("already"), True, re_data)
        self.assertEqual(re_data.get("new_shortid"), new_sid)
        self.assertEqual(re_data.get("round"), 2)
        self.assertEqual(self._prompt_count(w, "w1:p2"), 2)
        self.assertEqual(self._task_files(), files_before)
        rc_sh, out_sh, err_sh = self._review(w, sid1, "show", "w1:p1")
        self.assertEqual(rc_sh, 0, (out_sh, err_sh))
        sh = self._json_one(out_sh, err_sh)
        self.assertEqual(sh.get("review_state"), "rework_requested")
        self.assertEqual(sh.get("rework_shortid"), new_sid)

    def test_rework_round2_claim_accept_and_old_round_late_done_bytes(self):
        w, info, rework_data = self._prepare_round2()
        sid1 = info["sid"]
        card1 = info["card_id"]
        new_sid = rework_data["new_shortid"]
        round2_body = "B -1 分、C +2 分，净差额 +1 分"
        rc_d2, out_d2, err_d2 = self.run_env(
            w, ["done", new_sid, "--summary", round2_body, "--json"],
            "w1:p2")
        self.assertEqual(rc_d2, 0, (out_d2, err_d2))
        rec2_bytes = self._read_bytes(self._task_path(new_sid))
        rc_late, out_late, err_late = self.run_env(
            w, ["done", sid1, "--summary", "late old delivery", "--json"],
            "w1:p2")
        self.assertNotEqual(rc_late, 0, (out_late, err_late))
        self.assertEqual(self._read_bytes(self._task_path(new_sid)),
                         rec2_bytes)
        waited = self._wait(w, new_sid, "w1:p2")
        self.assertEqual(waited.get("review_state"), "pending_review")
        self.assertEqual(waited.get("round"), 2)
        self.assertEqual(waited.get("root_card_id"), card1)
        self.assertIs(waited.get("requires_review"), True)
        rc_again, out_again, err_again = self.run_env(
            w, ["wait", "w1:p2", new_sid, "--timeout", "1", "--json"],
            "w1:p1")
        self.assertEqual(rc_again, 3, (out_again, err_again))
        state = self._state_record(sid1)
        self.assertEqual(state.get("latest_sid"), new_sid)
        self.assertEqual(state.get("round"), 2)
        self.assertEqual(state.get("review_state"), "pending_review")
        child_review = self._review_record(new_sid, root_sid=sid1)
        self.assertEqual(child_review.get("parent_sid"), sid1)
        self.assertEqual(child_review.get("root_sid"), sid1)
        self.assertEqual(child_review.get("task_spec"), info["spec"])
        self.assertEqual(self._read_json(self._by_sid_path(new_sid)),
                         {"root_sid": sid1, "sid": new_sid})
        accept_raw = self._accept_json(reason="第二轮补齐")
        prompts = self._prompt_count(w, "w1:p2")
        files = self._task_files()
        rc_a, out_a, err_a = self._review(
            w, new_sid, "accept", "w1:p1", stdin_text=accept_raw)
        self.assertEqual(rc_a, 0, (out_a, err_a))
        self.assertEqual(self._json_one(out_a, err_a).get("review_state"),
                         "accepted")
        self.assertEqual(self._prompt_count(w, "w1:p2"), prompts)
        self.assertEqual(self._task_files(), files)
        rc_s, out_s, err_s = self._review(w, new_sid, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertEqual(self._json_one(out_s, err_s).get("review_state"),
                         "accepted")
        rc_old, out_old, err_old = self._review(w, sid1, "show", "w1:p1")
        self.assertEqual(rc_old, 0, (out_old, err_old))
        old_data = self._json_one(out_old, err_old)
        self.assertEqual(old_data.get("review_state"), "rework_requested")
        self.assertEqual(old_data.get("rework_shortid"), new_sid)

    def test_rework_extra_objective_key_rejected_zero_side_effects(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        before = self._read_bytes(self._round_path(sid))
        prompts = self._prompt_count(w)
        files = self._task_files()
        bad = self._rework_input()
        bad["objective"] = "hacked"
        rc, out, err = self._review(
            w, sid, "rework", "w1:p1",
            stdin_text=json.dumps(bad, ensure_ascii=False))
        self._assert_error(rc, out, err, 2, "invalid_review",
                           field="objective", expected=TOP_EXPECTED)
        self.assertNotIn("hacked", out + err)
        self.assertEqual(self._read_bytes(self._round_path(sid)), before)
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)

    def test_rework_global_reservation_reserved_and_pending_block_dispatch(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        norm = self._rework_input()
        digest = _digest_input(norm["checks"], reason=norm["reason"])
        root_dir = self._review_root(sid)
        os.makedirs(root_dir, mode=0o700, exist_ok=True)
        os.chmod(root_dir, 0o700)
        res_dir = os.path.dirname(root_dir)
        if os.path.isdir(res_dir):
            try:
                os.chmod(res_dir, 0o700)
            except OSError:
                pass
        prompts = self._prompt_count(w)
        files = self._task_files()
        res_path = os.path.join(root_dir, f"rework-{digest}.json")
        self._write_json_600(res_path, {
            "status": "reserved", "digest": digest, "root_sid": sid,
            "parent_sid": sid, "round": 2, "child_sid": None,
            "created_at": time.time(), "updated_at": time.time(),
        })
        rc, out, err = self._review(w, sid, "rework", "w1:p1",
                                    stdin_text=self._rework_json())
        self._assert_error(rc, out, err, 6, "rework_in_progress")
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        os.remove(res_path)
        other_digest = _digest_input(
            [{"id": "A1", "state": "failed"},
             {"id": "A2", "state": "unverified"}],
            reason="another decision")
        other_path = os.path.join(root_dir, f"rework-{other_digest}.json")
        self._write_json_600(other_path, {
            "status": "reserved", "digest": other_digest, "root_sid": sid,
            "parent_sid": sid, "round": 2, "child_sid": None,
            "created_at": time.time(), "updated_at": time.time(),
        })
        rc2, out2, err2 = self._review(w, sid, "rework", "w1:p1",
                                       stdin_text=self._rework_json())
        self._assert_error(rc2, out2, err2, 6, "rework_in_progress")
        self.assertEqual(self._prompt_count(w), prompts)
        os.remove(other_path)
        child_sid = "d" * 12
        self._write_json_600(res_path, {
            "status": "pending_verification", "digest": digest,
            "root_sid": sid, "parent_sid": sid, "round": 2,
            "child_sid": child_sid, "created_at": time.time(),
            "updated_at": time.time(),
        })
        rc3, out3, err3 = self._review(w, sid, "rework", "w1:p1",
                                       stdin_text=self._rework_json())
        self._assert_error(rc3, out3, err3, 6, "rework_pending_verification",
                           shortid=child_sid)
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        rc_h, out_h, err_h = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_h, 0, (out_h, err_h))
        self.assertEqual(self._json_one(out_h, err_h).get("review_state"),
                         "pending_review")

    def test_rework_ambiguous_dispatch_pending_verification_never_redispatches(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        child_sid = "d" * 12
        self._write_json_600(self._task_path(child_sid), {
            "shortid": child_sid, "status": "running",
            "task_version": 2, "purpose": "assignment",
            "parent_sid": sid, "round": 2,
        })
        calls = []

        def fake_ask(*args, **kwargs):
            calls.append((args, kwargs))
            print(json.dumps({
                "ok": False,
                "error": "delivery unverified (pending verification): "
                         "check the original task first before retrying",
                "exit": 8,
                "shortid": child_sid,
                "status": "pending_verification",
                "delivery_state": "pending_verification",
                "task_status": "running",
            }, ensure_ascii=False))
            hao._JSON_HANDLED = True
            hao._ERROR_DETAIL = "delivery unverified (pending verification)"
            return 8

        prompts = self._prompt_count(w)
        with mock.patch.object(hao, "cmd_ask", side_effect=fake_ask):
            rc, out, err = self._review(w, sid, "rework", "w1:p1",
                                        stdin_text=self._rework_json())
            self._assert_error(rc, out, err, 8,
                               "rework_pending_verification",
                               shortid=child_sid)
            self.assertEqual(len(calls), 1)
            self.assertEqual(self._prompt_count(w), prompts)
            rc2, out2, err2 = self._review(
                w, sid, "rework", "w1:p1", stdin_text=self._rework_json())
            self._assert_error(rc2, out2, err2, 6,
                               "rework_pending_verification",
                               shortid=child_sid)
            self.assertEqual(len(calls), 1)
            self.assertEqual(self._prompt_count(w), prompts)
        rc_h, out_h, err_h = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_h, 0, (out_h, err_h))
        sh = self._json_one(out_h, err_h)
        self.assertEqual(sh.get("review_state"), "pending_review")
        norm = self._rework_input()
        digest = _digest_input(norm["checks"], reason=norm["reason"])
        res = self._read_json(
            os.path.join(self._review_root(sid),
                         f"rework-{digest}.json"), "reservation")
        self.assertEqual(res.get("status"), "pending_verification")
        self.assertEqual(res.get("child_sid"), child_sid)

    def test_rework_definite_failure_marks_failed_then_retry_succeeds(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        saved_panes = list(w.panes[None])
        saved_agents = list(w.agents[None])
        w.panes[None] = [p for p in w.panes[None]
                         if p.get("pane_id") != "w1:p2"]
        w.agents[None] = [a for a in w.agents[None]
                          if a.get("pane_id") != "w1:p2"]
        prompts = self._prompt_count(w)
        files = self._task_files()
        rc, out, err = self._review(w, sid, "rework", "w1:p1",
                                    stdin_text=self._rework_json())
        self._assert_error(rc, out, err, 11, "rework_dispatch_failed")
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        rc_h, out_h, err_h = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_h, 0, (out_h, err_h))
        self.assertEqual(self._json_one(out_h, err_h).get("review_state"),
                         "pending_review")
        norm = self._rework_input()
        digest = _digest_input(norm["checks"], reason=norm["reason"])
        res_path = os.path.join(self._review_root(sid),
                                f"rework-{digest}.json")
        res = self._read_json(res_path, "reservation")
        self.assertEqual(res.get("status"), "failed")
        w.panes[None] = saved_panes
        w.agents[None] = saved_agents
        rc2, out2, err2 = self._review(w, sid, "rework", "w1:p1",
                                       stdin_text=self._rework_json())
        self.assertEqual(rc2, 0, (out2, err2))
        data = self._json_one(out2, err2)
        new_sid = data.get("new_shortid")
        self.assertTrue(isinstance(new_sid, str) and len(new_sid) == 12,
                        data)
        self.assertEqual(self._prompt_count(w), prompts + 1)
        self.assertEqual(self._review_record(sid).get("review_state"),
                         "rework_requested")
        res2 = self._read_json(res_path, "reservation")
        self.assertEqual(res2.get("status"), "completed")
        self.assertEqual(res2.get("child_sid"), new_sid)


class TestReviewClaimAtomicityFix(_IssueBase):
    def test_claim_claimed_write_failure_keeps_result_and_review_recoverable(self):
        w = self.fresh()
        asked = self._ask_task(w, _copy_spec())
        sid = asked.get("shortid")
        summary = "recoverable answer marker-7711"
        self._done(w, sid, "w1:p2", summary)
        orig = led_mod.review_write_atomic

        def inject(path, obj):
            if (os.path.basename(path) == f"round-{sid}.json"
                    and obj.get("claim_state") == "claimed"):
                raise OSError("interrupted claimed write")
            return orig(path, obj)

        prompts = self._prompt_count(w)
        with mock.patch.object(led_mod, "review_write_atomic",
                               side_effect=inject):
            rc, out, err = self.run_env(
                w, ["wait", "w1:p2", sid, "--timeout", "2", "--json"],
                "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertIn(summary, out)
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "consumed")
        ev = task_rec.get("review_claim")
        self.assertIsInstance(ev, dict, task_rec)
        raw_ev = json.dumps(ev, ensure_ascii=False)
        self.assertNotIn(summary, raw_ev)
        self.assertNotIn("token", ev)
        self.assertNotIn("receipt_ref", ev)
        self.assertNotIn("summary", ev)
        self.assertEqual(self._review_record(sid).get("claim_state"),
                         "pending")
        rc2, out2, err2 = self.run_env(
            w, ["wait", "w1:p2", sid, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc2, 3, (out2, err2))
        self.assertNotIn(summary, out2)
        rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertEqual(self._json_one(out_s, err_s).get("review_state"),
                         "pending_review")
        rc_a, out_a, err_a = self._review(
            w, sid, "accept", "w1:p1", stdin_text=self._accept_json())
        self.assertEqual(rc_a, 0, (out_a, err_a))
        self.assertEqual(self._json_one(out_a, err_a).get("review_state"),
                         "accepted")
        self.assertEqual(self._prompt_count(w), prompts)

    def test_claim_pointer_write_failure_stays_done_and_retry_recovers(self):
        w = self.fresh()
        asked = self._ask_task(w, _copy_spec())
        sid = asked.get("shortid")
        summary = "pointer failure answer marker-8811"
        self._done(w, sid, "w1:p2", summary)
        orig = led_mod.review_write_atomic

        def inject(path, obj):
            if ("by-sid" in path
                    and os.path.basename(path) == f"{sid}.json"):
                raise OSError("interrupted pointer write")
            return orig(path, obj)

        with mock.patch.object(led_mod, "review_write_atomic",
                               side_effect=inject):
            rc, out, err = self.run_env(
                w, ["wait", "w1:p2", sid, "--timeout", "2", "--json"],
                "w1:p1")
        self.assertEqual(rc, 8, (out, err))
        self.assertNotIn(summary, out)
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "done")
        self.assertTrue(os.path.isfile(self._round_path(sid)))
        self.assertFalse(os.path.lexists(self._by_sid_path(sid)))
        rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
        self.assertNotEqual(rc_s, 0, (out_s, err_s))
        rc2, out2, err2 = self.run_env(
            w, ["wait", "w1:p2", sid, "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertIn(summary, out2)
        self.assertTrue(os.path.isfile(self._by_sid_path(sid)))
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "consumed")
        self.assertIsInstance(task_rec.get("review_claim"), dict)
        rc_s2, out_s2, err_s2 = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_s2, 0, (out_s2, err_s2))
        self.assertEqual(self._json_one(out_s2, err_s2).get("review_state"),
                         "pending_review")

    def test_claim_failure_after_snapshot_then_retry_recovers(self):
        w = self.fresh()
        asked = self._ask_task(w, _copy_spec())
        sid = asked.get("shortid")
        summary = "claim failure answer marker-9911"
        self._done(w, sid, "w1:p2", summary)
        orig = led_mod.Ledger.claim_and_consume_controlled
        fired = []

        def inject(self, *args, **kwargs):
            if not fired:
                fired.append(True)
                raise led_mod.ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "test")
            return orig(self, *args, **kwargs)

        with mock.patch.object(led_mod.Ledger,
                               "claim_and_consume_controlled", inject):
            rc, out, err = self.run_env(
                w, ["wait", "w1:p2", sid, "--timeout", "2", "--json"],
                "w1:p1")
        self.assertEqual(rc, 8, (out, err))
        self.assertNotIn(summary, out)
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "done")
        self.assertNotIn("review_claim", task_rec)
        self.assertTrue(os.path.isfile(self._round_path(sid)))
        self.assertTrue(os.path.isfile(self._by_sid_path(sid)))
        rc_show, out_show, err_show = self._review(w, sid, "show", "w1:p1")
        self.assertNotEqual(rc_show, 0, (out_show, err_show))
        rc2, out2, err2 = self.run_env(
            w, ["wait", "w1:p2", sid, "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertIn(summary, out2)
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "consumed")
        self.assertIsInstance(task_rec.get("review_claim"), dict)
        rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertEqual(self._json_one(out_s, err_s).get("review_state"),
                         "pending_review")

    def test_concurrent_claim_single_winner_and_evidence_review(self):
        w = self.fresh()
        asked = self._ask_task(w, _copy_spec())
        sid = asked.get("shortid")
        self._done(w, sid, "w1:p2", "concurrent claim answer")
        o_rec = self._read_json(self._task_path(sid), "task record")
        prepare = getattr(hao, "_prepare_claim_review", None)
        if not callable(prepare):
            self.fail("_prepare_claim_review missing")
        try:
            with mock.patch.dict(os.environ, {
                    "HAO_STATE_DIR": self.case.state,
                    "HAO_TRUST_DIR": self.case.trust_root,
                    "HAO_TRUST_DOMAIN": "local"}, clear=False):
                prepared = prepare(o_rec)
        except Exception as exc:
            self.fail(f"prepare claim review failed: {exc!r}")
        if isinstance(prepared, tuple):
            ev, rfail = prepared
        else:
            self.fail(f"unexpected prepare result: {prepared!r}")
        self.assertIsNone(rfail)
        self.assertIsInstance(ev, dict)
        self.assertTrue(os.path.isfile(self._round_path(sid)))
        self.assertTrue(os.path.isfile(self._by_sid_path(sid)))
        ledger_path = os.path.join(
            os.path.dirname(os.path.abspath(hao.__file__)), "ledger.py")
        spec = {
            "expected_kind": o_rec.get("record_kind"),
            "expected_token": o_rec.get("token"),
            "expected_caller_grant_id": o_rec.get("caller_grant_id"),
            "expected_target_grant_id": o_rec.get("target_grant_id"),
            "expected_snapshot": {
                "caller_pane": o_rec.get("caller_pane"),
                "target_pane": o_rec.get("target_pane"),
                "created": o_rec.get("created"),
                "expires_at": o_rec.get("expires_at"),
            },
            "expected_reply_version": o_rec.get("reply_version"),
            "review_claim": ev,
        }
        go_path = os.path.join(self.case.tmp.name, "claim-go")
        script = (
            "import importlib.machinery, importlib.util, json, os, sys, time\n"
            "ledger_path, sid, spec_json, go_path = sys.argv[1:5]\n"
            "spec = json.loads(spec_json)\n"
            "loader = importlib.machinery.SourceFileLoader("
            "'ledger_child', ledger_path)\n"
            "mod_spec = importlib.util.spec_from_loader("
            "'ledger_child', loader)\n"
            "mod = importlib.util.module_from_spec(mod_spec)\n"
            "loader.exec_module(mod)\n"
            "while not os.path.exists(go_path):\n"
            "    time.sleep(0.01)\n"
            "try:\n"
            "    res = mod.Ledger().claim_and_consume_controlled("
            "sid, **spec)\n"
            "    print(json.dumps({'ok': True, 'res': res}))\n"
            "except Exception as exc:\n"
            "    print(json.dumps({'ok': False, 'code': "
            "getattr(exc, 'exit_code', None), "
            "'type': type(exc).__name__}))\n"
        )
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HAO_STATE_DIR": self.case.state,
            "TMPDIR": self.case.tmp.name,
            "HOME": self.case.tmp.name,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        procs = []
        for _ in range(2):
            procs.append(subprocess.Popen(
                [sys.executable, "-c", script, ledger_path, sid,
                 json.dumps(spec), go_path],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                cwd=self.case.tmp.name, text=True))
        with open(go_path, "w", encoding="utf-8") as fh:
            fh.write("go")
        outputs = []
        try:
            for proc in procs:
                out_p, err_p = proc.communicate(timeout=15)
                lines = [ln for ln in out_p.splitlines() if ln.strip()]
                if not lines:
                    self.fail(f"child produced no output: {err_p!r}")
                try:
                    outputs.append(json.loads(lines[-1]))
                except Exception as exc:
                    self.fail(f"bad child output {out_p!r} {err_p!r}: {exc}")
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        winners = [o for o in outputs if o.get("ok") is True]
        losers = [o for o in outputs if o.get("ok") is False]
        self.assertEqual(len(winners), 1, outputs)
        self.assertEqual(len(losers), 1, outputs)
        self.assertEqual(losers[0].get("code"), 3, outputs)
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "consumed")
        self.assertEqual(task_rec.get("review_claim", {}).get("sid"), sid)
        self.assertEqual(self._review_record(sid).get("claim_state"),
                         "pending")
        rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertEqual(self._json_one(out_s, err_s).get("review_state"),
                         "pending_review")
        rc_a, out_a, err_a = self._review(
            w, sid, "accept", "w1:p1", stdin_text=self._accept_json())
        self.assertEqual(rc_a, 0, (out_a, err_a))

    def test_clean_after_promotion_failure_keeps_evidence_and_accept(self):
        w = self.fresh()
        asked = self._ask_task(w, _copy_spec())
        sid = asked.get("shortid")
        summary = "clean evidence answer marker-6611"
        self._done(w, sid, "w1:p2", summary)
        orig = led_mod.review_write_atomic

        def inject(path, obj):
            if (os.path.basename(path) == f"round-{sid}.json"
                    and obj.get("claim_state") == "claimed"):
                raise OSError("interrupted claimed write")
            return orig(path, obj)

        with mock.patch.object(led_mod, "review_write_atomic",
                               side_effect=inject):
            rc, out, err = self.run_env(
                w, ["wait", "w1:p2", sid, "--timeout", "2", "--json"],
                "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertIn(summary, out)
        rc_c, out_c, err_c = self.run_env(
            w, ["clean", "--all", "--json"], "w1:p1")
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertTrue(os.path.isfile(self._task_path(sid)),
                        "claim evidence tombstone must survive clean")
        task_rec = self._read_json(self._task_path(sid), "task record")
        self.assertEqual(task_rec.get("status"), "consumed")
        self.assertIsInstance(task_rec.get("review_claim"), dict)
        rc_s, out_s, err_s = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        rc_a, out_a, err_a = self._review(
            w, sid, "accept", "w1:p1", stdin_text=self._accept_json())
        self.assertEqual(rc_a, 0, (out_a, err_a))

    def test_review_rejects_missing_or_tampered_original_snapshot(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        round_orig = self._read_bytes(self._round_path(sid))
        task_orig = self._read_bytes(self._task_path(sid))
        prompts = self._prompt_count(w)
        for label, mutate in (
                ("missing-target-anchor",
                 lambda r: r.pop("target_anchor", None)),
                ("missing-version",
                 lambda r: r.pop("snapshot_version", None)),
                ("missing-tdir",
                 lambda r: r.pop("t_dir_hash", None)),
                ("wrong-digest",
                 lambda r: r.__setitem__("snapshot_digest", "0" * 64)),
                ("changed-target-label",
                 lambda r: r.__setitem__("target_label", "hao-other-role")),
                ("changed-round",
                 lambda r: r.__setitem__("round", 9)),
                ("changed-tdir",
                 lambda r: r.__setitem__("t_dir_hash", "f" * 64))):
            with self.subTest(case=label):
                rec = json.loads(round_orig.decode("utf-8"))
                mutate(rec)
                self._write_json_600(self._round_path(sid), rec)
                rc, out, err = self._review(w, sid, "accept", "w1:p1",
                                            stdin_text=self._accept_json())
                self.assertNotEqual(rc, 0, (label, out, err))
                self.assertEqual(self._read_bytes(self._task_path(sid)),
                                 task_orig)
                self._write_raw_600(self._round_path(sid), round_orig)
        for label, mutate in (
                ("wrong-evidence-digest",
                 lambda r: r["review_claim"].__setitem__(
                     "snapshot_digest", "0" * 64)),
                ("wrong-evidence-domain",
                 lambda r: r["review_claim"].__setitem__(
                     "domain_id", "1" * 32)),
                ("wrong-evidence-card",
                 lambda r: r["review_claim"].__setitem__(
                     "card_id", "card-" + "0" * 12))):
            with self.subTest(case=label):
                trec = json.loads(task_orig.decode("utf-8"))
                ev = trec.get("review_claim")
                if not isinstance(ev, dict):
                    self.fail("claim evidence missing from task record")
                mutate(trec)
                self._write_json_600(self._task_path(sid), trec)
                rc, out, err = self._review(w, sid, "show", "w1:p1")
                self.assertNotEqual(rc, 0, (label, out, err))
                self._write_raw_600(self._task_path(sid), task_orig)
        rc, out, err = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self._prompt_count(w), prompts)


class TestReviewReworkFix(_IssueBase):
    def test_rework_lost_response_keeps_child_sid_occupancy_and_no_redispatch(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        decision = self._rework_json()
        orig_fake = w.fake
        root_dir = self._review_root(sid)
        captured = {"reservation": None, "child": None}

        def fake(args, machine=None):
            if args[:2] == ["agent", "prompt"]:
                for fn in self._rework_reservations(sid):
                    captured["reservation"] = self._read_json(
                        os.path.join(root_dir, fn), "reservation")
                for fn in self._task_files():
                    rec = self._read_json(self._task_path(fn[:-5]),
                                          "task record")
                    if (rec.get("parent_sid") == sid
                            and rec.get("status") == "running"):
                        captured["child"] = rec
            result = orig_fake(args, machine)
            if args[:2] == ["agent", "prompt"]:
                return 8, "", "connection closed"
            return result

        with mock.patch.object(w, "fake", fake):
            rc, out, err = self._review(w, sid, "rework", "w1:p1",
                                        stdin_text=decision)
        self._assert_error(rc, out, err, 8,
                           "rework_pending_verification")
        data = self._json_one(out, err)
        child_sid = data.get("shortid")
        self.assertTrue(isinstance(child_sid, str) and len(child_sid) == 12,
                        data)
        prompts = self._prompt_count(w)
        self.assertEqual(prompts, 2)
        premade = captured.get("reservation")
        self.assertIsInstance(premade, dict, captured)
        self.assertEqual(premade.get("child_sid"), child_sid, premade)
        self.assertIn(premade.get("delivery_state"),
                      ("reserved", "maybe_sent"), premade)
        child_rec = captured.get("child")
        self.assertIsInstance(child_rec, dict, captured)
        self.assertEqual(child_rec.get("shortid"), child_sid)
        self.assertEqual(child_rec.get("status"), "running")
        now_child = self._read_json(self._task_path(child_sid),
                                    "child task record")
        self.assertEqual(now_child.get("status"), "running")
        self.assertEqual(now_child.get("delivery_state"),
                         "pending_verification")
        self.assertTrue(os.path.lexists(self._occ_path("w1:p2")),
                        "unknown delivery must keep executor occupancy")
        res_files = self._rework_reservations(sid)
        self.assertEqual(len(res_files), 1, res_files)
        res = self._read_json(os.path.join(root_dir, res_files[0]),
                              "reservation")
        self.assertEqual(res.get("status"), "pending_verification")
        self.assertEqual(res.get("child_sid"), child_sid)
        rc_h, out_h, err_h = self._review(w, sid, "show", "w1:p1")
        self.assertEqual(rc_h, 0, (out_h, err_h))
        self.assertEqual(self._json_one(out_h, err_h).get("review_state"),
                         "pending_review")
        files = self._task_files()
        rc2, out2, err2 = self._review(w, sid, "rework", "w1:p1",
                                       stdin_text=decision)
        self._assert_error(rc2, out2, err2, 6,
                           "rework_pending_verification",
                           shortid=child_sid)
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        self.assertTrue(os.path.lexists(self._occ_path("w1:p2")))
        self._done(w, child_sid, "w1:p2", "recovered delivery evidence")
        recovered = self._wait(w, child_sid, "w1:p2")
        self.assertEqual(recovered.get("review_state"), "pending_review")
        self.assertEqual(recovered.get("round"), 2)
        rc_a, out_a, err_a = self._review(
            w, child_sid, "accept", "w1:p1",
            stdin_text=self._accept_json())
        self.assertEqual(rc_a, 0, (out_a, err_a))
        self.assertEqual(self._json_one(out_a, err_a).get("review_state"),
                         "accepted")

    def test_rework_same_decision_on_next_round_creates_new_child(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        decision = self._rework_json()
        rc1, out1, err1 = self._review(
            w, sid, "rework", "w1:p1", stdin_text=decision)
        self.assertEqual(rc1, 0, (out1, err1))
        child = self._json_one(out1, err1).get("new_shortid")
        self._done(w, child, "w1:p2", "first rework evidence")
        self._wait(w, child, "w1:p2")
        rc2, out2, err2 = self._review(
            w, child, "rework", "w1:p1", stdin_text=decision)
        self.assertEqual(rc2, 0, (out2, err2))
        second = self._json_one(out2, err2)
        grand = second.get("new_shortid")
        self.assertTrue(isinstance(grand, str) and len(grand) == 12,
                        second)
        self.assertNotEqual(grand, child)
        self.assertEqual(second.get("round"), 3)
        self.assertNotEqual(second.get("already"), True)
        self.assertEqual(self._prompt_count(w), 3)
        rc3, out3, err3 = self._review(
            w, sid, "rework", "w1:p1", stdin_text=decision)
        self.assertEqual(rc3, 0, (out3, err3))
        replay = self._json_one(out3, err3)
        self.assertIs(replay.get("already"), True, replay)
        self.assertEqual(replay.get("new_shortid"), child)
        self.assertEqual(replay.get("round"), 2)
        self.assertEqual(self._prompt_count(w), 3)
        state = self._state_record(sid)
        self.assertEqual(state.get("latest_sid"), grand)
        self.assertEqual(state.get("round"), 3)
        self.assertGreaterEqual(len(self._rework_reservations(sid)), 2)
        rc_s, out_s, err_s = self._review(w, child, "show", "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        child_data = self._json_one(out_s, err_s)
        self.assertEqual(child_data.get("review_state"), "rework_requested")
        self.assertEqual(child_data.get("rework_shortid"), grand)

    def test_rework_prompt_exception_treated_unknown_no_redispatch(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        decision = self._rework_json()
        orig_fake = w.fake

        def fake(args, machine=None):
            result = orig_fake(args, machine)
            if args[:2] == ["agent", "prompt"]:
                raise RuntimeError("connection lost during prompt")
            return result

        with mock.patch.object(w, "fake", fake):
            try:
                rc, out, err = self._review(
                    w, sid, "rework", "w1:p1", stdin_text=decision)
            except Exception as exc:
                self.fail(f"rework leaked exception: {exc!r}")
        self._assert_error(rc, out, err, 8,
                           "rework_pending_verification")
        data = self._json_one(out, err)
        child_sid = data.get("shortid")
        self.assertTrue(isinstance(child_sid, str) and len(child_sid) == 12,
                        data)
        prompts = self._prompt_count(w)
        self.assertEqual(prompts, 2)
        files = self._task_files()
        rc2, out2, err2 = self._review(w, sid, "rework", "w1:p1",
                                       stdin_text=decision)
        self._assert_error(rc2, out2, err2, 6,
                           "rework_pending_verification",
                           shortid=child_sid)
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)

    def test_rework_completed_reservation_parent_write_failure_replay(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        decision = self._rework_json()
        orig = led_mod.review_write_atomic
        fired = []

        def inject(path, obj):
            if (os.path.basename(path) == f"round-{sid}.json"
                    and obj.get("review_state") == "rework_requested"
                    and not fired):
                fired.append(True)
                raise OSError("parent record write failed")
            return orig(path, obj)

        with mock.patch.object(led_mod, "review_write_atomic",
                               side_effect=inject):
            try:
                rc, out, err = self._review(
                    w, sid, "rework", "w1:p1", stdin_text=decision)
            except Exception as exc:
                self.fail(f"rework leaked exception: {exc!r}")
        self._assert_error(rc, out, err, 8, "review_store_unavailable")
        self.assertTrue(fired)
        prompts = self._prompt_count(w)
        self.assertEqual(prompts, 2)
        res_files = self._rework_reservations(sid)
        self.assertEqual(len(res_files), 1, res_files)
        res_path = os.path.join(self._review_root(sid), res_files[0])
        res = self._read_json(res_path, "reservation")
        self.assertEqual(res.get("status"), "completed")
        child_sid = res.get("child_sid")
        self.assertTrue(isinstance(child_sid, str) and len(child_sid) == 12,
                        res)
        rc_old, out_old, err_old = self._review(
            w, sid, "accept", "w1:p1", stdin_text=self._accept_json())
        self._assert_error(rc_old, out_old, err_old, 6, "superseded_round")
        self.assertEqual(self._prompt_count(w), prompts)
        files = self._task_files()
        rc2, out2, err2 = self._review(w, sid, "rework", "w1:p1",
                                       stdin_text=decision)
        self.assertEqual(rc2, 0, (out2, err2))
        data = self._json_one(out2, err2)
        self.assertIs(data.get("already"), True, data)
        self.assertEqual(data.get("new_shortid"), child_sid)
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        parent = self._review_record(sid)
        self.assertEqual(parent.get("review_state"), "rework_requested")
        self.assertEqual(parent.get("rework_shortid"), child_sid)
        state = self._state_record(sid)
        self.assertEqual(state.get("latest_sid"), child_sid)
        self.assertEqual(state.get("round"), 2)
        self.assertEqual(state.get("review_state"), "rework_requested")

    def test_rework_rejects_changed_target_identity_auth_and_process(self):
        with self.subTest(case="process-generation"):
            w = self.fresh()
            info = self._claim_payment(w)
            sid = info["sid"]
            self.case._proc_state["gen"]["w1:p2"]["start_a"] = "changed"
            prompts = self._prompt_count(w)
            for _ in range(2):
                rc, out, err = self._review(
                    w, sid, "rework", "w1:p1",
                    stdin_text=self._rework_json())
                self._assert_error(rc, out, err, 11, "policy_blocked")
            self.assertEqual(self._prompt_count(w), prompts)
            self.assertEqual(self._rework_reservations(sid), [])
            rc_h, out_h, err_h = self._review(w, sid, "show", "w1:p1")
            self.assertEqual(rc_h, 0, (out_h, err_h))
            self.assertEqual(self._json_one(out_h, err_h).get("review_state"),
                             "pending_review")
        with self.subTest(case="changed-alias"):
            w = self.fresh()
            info = self._claim_payment(w)
            sid = info["sid"]
            w.pane("w1:p2")["label"] = "hao-alder-developer"
            prompts = self._prompt_count(w)
            rc, out, err = self._review(
                w, sid, "rework", "w1:p1",
                stdin_text=self._rework_json())
            self._assert_error(rc, out, err, 11, "policy_blocked")
            self.assertEqual(self._prompt_count(w), prompts)
            self.assertEqual(self._rework_reservations(sid), [])
        with self.subTest(case="revoked-target-grant"):
            w = self.fresh()
            info = self._claim_payment(w, target="w1:p3",
                                       summary="peer delivery")
            sid = info["sid"]
            rec = self._review_record(sid)
            gid = rec.get("target_grant_id")
            self.assertRegex(gid or "", r"^[0-9a-f]{32}$")
            with mock.patch.dict(os.environ, {
                    "HAO_TRUST_DIR": self.case.trust_root,
                    "HAO_TRUST_DOMAIN": "local"}, clear=False):
                led_mod.record_revoked_grant(gid)
            prompts = self._prompt_count(w)
            rc, out, err = self._review(
                w, sid, "rework", "w1:p1",
                stdin_text=self._rework_json())
            self._assert_error(rc, out, err, 11, "policy_blocked")
            self.assertEqual(self._prompt_count(w), prompts)
            self.assertEqual(self._rework_reservations(sid), [])

    def test_rework_human_gate_preserves_reviewer_and_verified_evidence(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        hold_input = {
            "checks": [
                {"id": "A1", "state": "failed",
                 "note": "缺差异行编号及带符号差额"},
                {"id": "A2", "state": "verified",
                 "evidence_ref": "recalc-net-v1"},
            ],
            "reviewer": "human-reviewer",
            "reason": "需人类审核人确认",
        }
        rc_h, out_h, err_h = self._review(
            w, sid, "hold", "w1:p1",
            stdin_text=json.dumps(hold_input, ensure_ascii=False))
        self.assertEqual(rc_h, 0, (out_h, err_h))
        rc_r, out_r, err_r = self._review(
            w, sid, "rework", "w1:p1", stdin_text=self._rework_json())
        self.assertEqual(rc_r, 0, (out_r, err_r))
        child = self._json_one(out_r, err_r).get("new_shortid")
        self._done(w, child, "w1:p2", "synthetic evidence")
        self._wait(w, child, "w1:p2")
        child_rec = self._review_record(child, root_sid=sid)
        self.assertEqual(child_rec.get("designated_reviewer"),
                         "human-reviewer")
        hist_raw = json.dumps(child_rec.get("history"),
                              ensure_ascii=False)
        self.assertIn("recalc-net-v1", hist_raw)
        rc1, out1, err1 = self._review(
            w, child, "accept", "w1:p1",
            stdin_text=self._accept_json())
        self._assert_error(rc1, out1, err1, 6, "review_incomplete")
        rc2, out2, err2 = self._review(
            w, child, "accept", "w1:p1",
            stdin_text=self._accept_json(reviewer="intruder",
                                         opinion_ref="op-1"))
        self._assert_error(rc2, out2, err2, 6, "review_incomplete")
        rc3, out3, err3 = self._review(
            w, child, "accept", "w1:p1",
            stdin_text=self._accept_json(reviewer="human-reviewer",
                                         opinion_ref="human-ok-1"))
        self.assertEqual(rc3, 0, (out3, err3))
        accepted = self._json_one(out3, err3)
        self.assertEqual(accepted.get("review_state"), "accepted")
        child_rec = self._review_record(child, root_sid=sid)
        hist_raw2 = json.dumps(child_rec.get("history"),
                               ensure_ascii=False)
        self.assertIn("recalc-net-v1", hist_raw2)
        parent_rec = self._review_record(sid)
        self.assertEqual(parent_rec.get("designated_reviewer"),
                         "human-reviewer")
        self.assertIn("recalc-net-v1",
                      json.dumps(parent_rec.get("history"),
                                 ensure_ascii=False))

    def test_feedback_rejected_for_claimed_assignment_legacy_preserved(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        prompts = self._prompt_count(w)
        files = self._task_files()
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", "accepted via feedback",
                "--feedback", "res-" + sid, "--json"], "w1:p1")
        self.assertEqual(rc, 11, (out, err))
        data = self._json_one(out, err)
        self.assertEqual(data.get("error_code"), "E_ROUTE_DENIED", data)
        self.assertEqual(self._prompt_count(w), prompts)
        self.assertEqual(self._task_files(), files)
        w2 = self.fresh()
        rc0, out0, err0 = self.run_env(
            w2, ["ask", "w1:p2", "plain legacy subject", "--json"], "w1:p1")
        self.assertEqual(rc0, 0, (out0, err0))
        plain = self._json_one(out0, err0)
        psid = plain.get("shortid")
        self._done(w2, psid, "w1:p2", "plain legacy body")
        self._wait(w2, psid, "w1:p2")
        before = self._prompt_count(w2)
        rc1, out1, err1 = self.run_env(
            w2, ["ask", "w1:p2", "legacy feedback still works",
                 "--feedback", "res-" + psid, "--json"], "w1:p1")
        self.assertEqual(rc1, 0, (out1, err1))
        self.assertEqual(self._prompt_count(w2), before + 1)
        card, _body = _parse_card_block(self._last_prompt(w2, "w1:p2"))
        self.assertEqual(card.get("type"), "feedback")
        self.assertEqual(card.get("reply_to"), "res-" + psid)


class TestReviewUnitAndGuards(_IssueBase):
    def test_review_pure_module_schema_digest_and_public_dict_no_secrets(self):
        try:
            rv = hao._load_module("hao_review", "review.py")
        except Exception as exc:
            self.fail(f"review module missing: {exc!r}")
        source = inspect.getsource(rv)
        tree = ast.parse(source)
        imports = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                imports.add((node.module or "").split(".")[0])
        self.assertTrue(imports.issubset({"json", "re", "time", "hashlib"}),
                        imports)
        self.assertNotIn("hao", imports)
        self.assertNotIn("ledger", imports)
        self.assertEqual(rv.MAX_INPUT_BYTES, 16384)
        self.assertEqual(rv.CHECK_STATES,
                         ("verified", "failed", "unverified"))
        self.assertEqual(rv.ALLOWED_TOP_KEYS,
                         ("checks", "reviewer", "opinion_ref", "reason"))
        self.assertEqual(rv.ALLOWED_CHECK_KEYS,
                         ("id", "state", "evidence_ref", "note"))
        self.assertEqual(rv.SAFE_REF_RE, r"[A-Za-z0-9_.:-]{1,80}")
        self.assertEqual(rv.MAX_NOTE_CHARS, 500)
        self.assertEqual(rv.MAX_REASON_CHARS, 1000)
        self.assertEqual(rv.acceptance_ids(PAYMENT_SPEC), ["A1", "A2"])
        self.assertEqual(rv.acceptance_ids({"objective": "x"}), ["A1"])
        labels = rv.acceptance_labels(PAYMENT_SPEC)
        self.assertEqual(labels.get("A1"), PAYMENT_SPEC["acceptance"][0])
        fallback = rv.acceptance_labels({"objective": "fallback"})
        self.assertEqual(fallback.get("A1"), "fallback")
        norm_in = {
            "checks": [
                {"id": "A1", "state": "failed",
                 "note": "缺差异行编号及带符号差额"},
                {"id": "A2", "state": "verified",
                 "evidence_ref": "recalc-net-v1"},
            ],
            "reason": "补齐",
        }
        # parse_review_input expects (obj, task_spec_dict, action)
        try:
            parsed = rv.parse_review_input(norm_in, PAYMENT_SPEC, "rework")
        except Exception as exc:
            self.fail(f"parse_review_input failed: {exc!r}")
        self.assertEqual(parsed.get("checks"), norm_in["checks"])
        self.assertEqual(parsed.get("reason"), "补齐")
        self.assertNotIn("reviewer", parsed)
        self.assertNotIn("opinion_ref", parsed)
        digest = rv.decision_digest(parsed)
        self.assertEqual(
            digest,
            hashlib.sha256(json.dumps(
                parsed, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False).encode("utf-8")).hexdigest())
        self.assertEqual(digest, _digest_input(norm_in["checks"],
                                               reason=norm_in["reason"]))
        with self.assertRaises(rv.ReviewInputError) as cm:
            rv.parse_review_input({"objective": "x"}, PAYMENT_SPEC, "hold")
        self.assertEqual(cm.exception.field, "objective")
        self.assertEqual(cm.exception.expected, TOP_EXPECTED)
        self.assertEqual(str(cm.exception), "invalid review input")
        self.assertEqual(rv.strict_review_loads(b'{"checks":[]}'),
                         {"checks": []})
        for raw in ('{"a":1,"a":2}', '{"x":NaN}', '["x"]',
                    json.dumps({"x": "y" * 17000})):
            with self.subTest(raw=raw[:16]):
                with self.assertRaises(rv.ReviewInputError) as cm2:
                    rv.strict_review_loads(raw)
                self.assertEqual(cm2.exception.field, "<json>")
                self.assertEqual(cm2.exception.expected,
                                 "valid JSON object")
        rec = {
            "sid": "a1b2c3d4e5f6", "card_id": "card-111111111111",
            "root_card_id": "card-111111111111", "round": 1,
            "review_state": "pending_review",
            "task_spec": _copy_spec(),
            "checks": [
                {"id": "A1", "state": "failed", "note": "missing rows"},
                {"id": "A2", "state": "verified", "evidence_ref": "ev2"},
            ],
            "reviewer": "ops-approver", "opinion_ref": "ops-ok-001",
            "last_decision_digest": "a" * 64,
            "summary": "LEAK_BODY", "token": "hao-" + "1" * 16,
            "receipt_ref": "2" * 32,
            "result_path": "/private/path/result.md",
        }
        pub = rv.public_review_dict(rec)
        self.assertIs(pub.get("ok"), True)
        self.assertEqual(pub.get("shortid"), rec["sid"])
        self.assertEqual(pub.get("objective"), rec["task_spec"]["objective"])
        self.assertEqual(pub.get("constraints"), rec["task_spec"]["constraints"])
        self.assertEqual(pub.get("scope"), rec["task_spec"]["scope"])
        self.assertIs(pub.get("scope_present"), True)
        self.assertIs(pub.get("requires_reply"), False)
        self.assertEqual(pub.get("unverified_or_failed"),
                         [{"id": "A1", "state": "failed",
                           "note": "missing rows"}])
        self.assertEqual(pub.get("decision_digest"), "a" * 64)
        raw_pub = json.dumps(pub, ensure_ascii=False)
        for forbidden in ("LEAK_BODY", "hao-" + "1" * 16, "2" * 32,
                          "/private/path"):
            self.assertNotIn(forbidden, raw_pub)
        rec2 = dict(rec, rework_shortid="f" * 12, accepted_at=123.0)
        pub2 = rv.public_review_dict(rec2)
        self.assertEqual(pub2.get("rework_shortid"), "f" * 12)
        self.assertEqual(pub2.get("child_shortid"), "f" * 12)
        self.assertEqual(pub2.get("accepted_at"), 123.0)

    def test_review_help_budget_readme_and_registration(self):
        parser = hao.build_parser()
        subs = next(a for a in parser._actions
                    if isinstance(a, argparse._SubParsersAction))
        self.assertIn("review", subs.choices)
        review_sp = subs.choices["review"]
        ask_sp = subs.choices["ask"]
        for cols in (80, 78, 76, None):
            env = {} if cols is None else {"COLUMNS": str(cols)}
            with mock.patch.dict(os.environ, env, clear=False):
                top_lines = len(parser.format_help().splitlines())
                ask_lines = len(ask_sp.format_help().splitlines())
                review_lines = len(review_sp.format_help().splitlines())
            self.assertLessEqual(top_lines, 40, (cols, top_lines))
            self.assertLessEqual(ask_lines, 40, (cols, ask_lines))
            self.assertLessEqual(review_lines, 20, (cols, review_lines))
        self.assertTrue(review_sp.description)
        for action in review_sp._actions:
            if action.dest in ("func", "help"):
                continue
            self.assertIsNotNone(action.help, action.dest)
        self.assertIn("--json", review_sp.format_help())
        self.assertIn("shortid", review_sp.format_help())
        self.assertIn("action", review_sp.format_help())
        self.assertIn("review", hao._JSON_COMMANDS)
        self.assertNotIn("review", hao._STATE_CHANGE_COMMANDS)
        for action, expected in (("show", False), ("hold", True),
                                 ("accept", True), ("rework", True)):
            self.assertIs(
                hao._trust_entry_command_applies(
                    "review", argparse.Namespace(action=action)),
                expected, action)
        with open(
            os.path.join(os.path.dirname(hao.__file__), "..", "README.md"),
            encoding="utf-8") as fh:
            readme = fh.read()
        for token in ("hao review", "shortid", "action", "show", "hold",
                      "accept", "rework", "--json"):
            self.assertIn(token, readme)
        self.assertIn("hao review", "".join(
            line for line in readme.splitlines() if "`hao " in line
            and "hao review" in line))


class TestReviewCrossMachine(unittest.TestCase):
    def setUp(self):
        from test_pull_lifecycle import PullCase
        self.h = PullCase("runTest")
        self.h.setUp()

    def tearDown(self):
        try:
            self.h.tearDown()
        finally:
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False
            hao._LEDGER_WARNED = False
            hao._WAIT_DIAG = None
            hao._WAIT_MISSING_DONE = False

    def _json_one(self, out, err=""):
        text = (out or "").strip()
        if not text:
            self.fail(f"expected JSON on stdout; err={err!r}")
        try:
            data = json.loads(text.splitlines()[-1])
        except Exception as exc:
            self.fail(f"bad JSON out={out!r} err={err!r}: {exc}")
        if not isinstance(data, dict):
            self.fail(f"not JSON object: {data!r}")
        return data

    def _o_review(self, sid, action, stdin_text=None):
        with mock.patch.object(sys, "stdin",
                               io.StringIO(stdin_text or "")):
            return self.h.run_side(
                "o", ["review", sid, action, "--json"])

    def _log_count(self, path):
        if not os.path.exists(path):
            return 0
        with open(path, encoding="utf-8") as fh:
            return sum(1 for ln in fh if ln.strip())

    def _read_json(self, path, label="json"):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            self.fail(f"{label} unreadable at {path}: {exc!r}")
        if not isinstance(data, dict):
            self.fail(f"{label} is not an object: {data!r}")
        return data

    def test_cross_machine_review_origin_only_no_rpc_r_side_no_reviews(self):
        spec = _copy_spec()
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self.h.run_side(
            "o", ["ask", RP.R_PANE, raw, "--task", "--machine", RP.M,
                  "--json"])
        self.assertEqual(rc, 0, (out, err))
        asked = self._json_one(out, err)
        sid = asked.get("shortid")
        self.assertTrue(isinstance(sid, str) and len(sid) == 12, asked)
        card_id = asked.get("card_id")
        rc_d, out_d, err_d = self.h.r_done(
            sid, "净差额 +1 分（remote summary marker）")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        rc_w, out_w, err_w = self.h.o_wait(sid, timeout=5)
        self.assertEqual(rc_w, 0, (out_w, err_w))
        waited = self._json_one(out_w, err_w)
        self.assertEqual(waited.get("review_state"), "pending_review", waited)
        self.assertEqual(waited.get("round"), 1, waited)
        self.assertEqual(waited.get("root_card_id"), card_id, waited)
        self.assertIs(waited.get("requires_review"), True, waited)
        o_reviews = os.path.join(self.h.o_state, ".reviews")
        r_reviews = os.path.join(self.h.r_state, ".reviews")
        self.assertTrue(os.path.isdir(o_reviews), o_reviews)
        self.assertFalse(os.path.exists(r_reviews),
                         "review must live only on origin O")
        rc_show, out_show, err_show = self._o_review(sid, "show")
        self.assertEqual(rc_show, 0, (out_show, err_show))
        self.assertEqual(self._json_one(out_show, err_show).get("review_state"),
                         "pending_review")
        hold_raw = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "e1"},
                {"id": "A2", "state": "unverified",
                 "note": "waiting approver"},
            ],
            "reviewer": "ops-approver",
            "reason": "hold",
        }, ensure_ascii=False)
        rc_h, out_h, err_h = self._o_review(sid, "hold", hold_raw)
        self.assertEqual(rc_h, 0, (out_h, err_h))
        self.assertEqual(self._json_one(out_h, err_h).get("review_state"),
                         "pending_review")
        accept_raw = json.dumps({
            "checks": [
                {"id": "A1", "state": "verified", "evidence_ref": "e1"},
                {"id": "A2", "state": "verified", "evidence_ref": "e2"},
            ],
            "reviewer": "ops-approver",
            "opinion_ref": "ops-ok-001",
        }, ensure_ascii=False)
        o_log_before = self._log_count(self.h.o_log)
        r_log_before = self._log_count(self.h.r_log)
        o_files_before = self.h.o_task_files()
        rcpt = self.h.receipt_mod()
        with mock.patch.object(hao.subprocess, "Popen",
                               side_effect=AssertionError("no spawn")), \
                mock.patch.object(hao.subprocess, "run",
                                  side_effect=AssertionError("no run")), \
                mock.patch.object(rcpt, "rpc_call",
                                  side_effect=AssertionError("no rpc")):
            rc_a, out_a, err_a = self._o_review(sid, "accept", accept_raw)
        self.assertEqual(rc_a, 0, (out_a, err_a))
        a_data = self._json_one(out_a, err_a)
        self.assertIs(a_data.get("accepted"), True, a_data)
        self.assertEqual(a_data.get("review_state"), "accepted", a_data)
        self.assertIs(a_data.get("requires_reply"), False, a_data)
        self.assertEqual(self._log_count(self.h.o_log), o_log_before)
        self.assertEqual(self._log_count(self.h.r_log), r_log_before)
        self.assertEqual(self.h.o_task_files(), o_files_before)
        self.assertFalse(os.path.exists(r_reviews))
        with mock.patch.object(sys, "stdin", io.StringIO("")):
            rc_rs, out_rs, err_rs = self.h.run_side(
                "r", ["review", sid, "show", "--json"])
        self.assertEqual(rc_rs, 11, (out_rs, err_rs))
        r_data = self._json_one(out_rs, err_rs)
        self.assertIs(r_data.get("ok"), False, r_data)
        self.assertEqual(r_data.get("error"), "policy_blocked", r_data)
        accept_r_raw = json.dumps({"checks": [
            {"id": "A1", "state": "verified", "evidence_ref": "e1"},
            {"id": "A2", "state": "verified", "evidence_ref": "e2"}]})
        with mock.patch.object(sys, "stdin", io.StringIO(accept_r_raw)):
            rc_ra, out_ra, err_ra = self.h.run_side(
                "r", ["review", sid, "accept", "--json"])
        self.assertEqual(rc_ra, 11, (out_ra, err_ra))
        self.assertEqual(self._json_one(out_ra, err_ra).get("error"),
                         "policy_blocked")
        self.assertFalse(os.path.exists(r_reviews))

    def test_cross_machine_claimed_write_failure_keeps_result_and_review(self):
        spec = _copy_spec()
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self.h.run_side(
            "o", ["ask", RP.R_PANE, raw, "--task", "--machine", RP.M,
                  "--json"])
        self.assertEqual(rc, 0, (out, err))
        asked = self._json_one(out, err)
        sid = asked.get("shortid")
        summary = "cross claim answer marker-5522"
        rc_d, out_d, err_d = self.h.r_done(sid, summary)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        orig = led_mod.review_write_atomic

        def inject(path, obj):
            if (os.path.basename(path) == f"round-{sid}.json"
                    and obj.get("claim_state") == "claimed"):
                raise OSError("interrupted claimed write")
            return orig(path, obj)

        with mock.patch.object(led_mod, "review_write_atomic",
                               side_effect=inject):
            rc_w, out_w, err_w = self.h.o_wait(sid, timeout=5)
        self.assertEqual(rc_w, 0, (out_w, err_w))
        self.assertIn(summary, out_w)
        o_rec = self.h.o_record(sid)
        self.assertEqual(o_rec.get("status"), "consumed")
        ev = o_rec.get("review_claim")
        self.assertIsInstance(ev, dict, o_rec)
        raw_ev = json.dumps(ev, ensure_ascii=False)
        self.assertNotIn(summary, raw_ev)
        self.assertNotIn("token", ev)
        self.assertNotIn("receipt_ref", ev)
        self.assertNotIn("summary", ev)
        o_reviews = os.path.join(self.h.o_state, ".reviews")
        r_reviews = os.path.join(self.h.r_state, ".reviews")
        self.assertTrue(os.path.isdir(o_reviews))
        self.assertFalse(os.path.exists(r_reviews))
        rc_w2, out_w2, err_w2 = self.h.o_wait(sid, timeout=1)
        self.assertEqual(rc_w2, 3, (out_w2, err_w2))
        self.assertNotIn(summary, out_w2)
        round_rec = self._read_json(
            os.path.join(o_reviews, sid, f"round-{sid}.json"),
            "remote review record")
        self.assertEqual(round_rec.get("claim_state"), "pending")
        rc_s, out_s, err_s = self._o_review(sid, "show")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertEqual(self._json_one(out_s, err_s).get("review_state"),
                         "pending_review")
        o_log_before = self._log_count(self.h.o_log)
        r_log_before = self._log_count(self.h.r_log)
        accept_raw = json.dumps({"checks": [
            {"id": "A1", "state": "verified", "evidence_ref": "e1"},
            {"id": "A2", "state": "verified", "evidence_ref": "e2"},
        ]})
        rc_a, out_a, err_a = self._o_review(sid, "accept", accept_raw)
        self.assertEqual(rc_a, 0, (out_a, err_a))
        a_data = self._json_one(out_a, err_a)
        self.assertEqual(a_data.get("review_state"), "accepted", a_data)
        self.assertEqual(self._log_count(self.h.o_log), o_log_before)
        self.assertEqual(self._log_count(self.h.r_log), r_log_before)
        self.assertFalse(os.path.exists(r_reviews))


if __name__ == "__main__":
    unittest.main()
