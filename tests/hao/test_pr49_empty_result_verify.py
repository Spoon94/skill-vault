"""PR #49 review P2: empty prompt results stay pending verification.

A prompt failure with rc=1, empty stderr, and any empty stdout shape
(empty string, non-ok result object, or empty result object) is ambiguous
delivery.  The original task stays running with
``delivery_state: pending_verification``, blocks duplicate dispatch with
exit 6 without a second card, and releases occupancy through claim, explicit
cancel, or expiry cleanup.
"""
import contextlib
import inspect
import json
import os
import time
import unittest

import test_pr49_ssh_unknown_delivery as U

hao = U.hao
M = U.M
M_LABEL = U.M_LABEL
R_PANE = U.R_PANE

THREE_OUTPUTS = ("", '{"result":{"ok":false}}', '{"result":{}}')
FIXED_PENDING_ERROR = (
    "delivery unverified (pending verification): check "
    "the original task first before retrying")
FIXED_TARGET_NOT_FOUND = (
    "remote target not found before prompt delivery")


class PR49EmptyResultVerifyCase(unittest.TestCase):
    def tearDown(self):
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False

    @contextlib.contextmanager
    def fresh_fixture(self):
        u = U.PR49SSHUnknownDeliveryCase("runTest")
        try:
            u.setUp()
        except Exception as exc:
            try:
                u.tearDown()
            except Exception:
                pass
            self.fail(f"fixture setup failed: {exc!r}")
        try:
            yield u
        finally:
            try:
                u.tearDown()
            finally:
                hao._ERROR_DETAIL = None
                hao._POLICY_ERROR = None
                hao._JSON_OUTPUT = False
                hao._JSON_HANDLED = False

    # ---- safe helpers -------------------------------------------------
    def _payload(self, out, err=""):
        text = (out or "").strip()
        self.assertTrue(
            text, f"expected JSON on stdout; out={out!r} err={err!r}")
        try:
            data = json.loads(text)
        except Exception as exc:
            self.fail(
                f"stdout must be one JSON object: {exc!r}; "
                f"out={out!r} err={err!r}")
        self.assertIsInstance(data, dict, (out, err))
        return data

    def _read_bytes(self, path):
        self.assertTrue(os.path.isfile(path), f"missing file {path}")
        try:
            with open(path, "rb") as fh:
                return fh.read()
        except OSError as exc:
            self.fail(f"cannot read {path}: {exc!r}")

    def _ask_inner(self, u, state_dir, body, *, out, call_inner):
        with u.prompt_failure(
                rc=1, err="", out=out, call_inner=call_inner,
                match_machine=M):
            return u.r3.ask_o(
                machine=M, text=body,
                extra_env={"HAO_STATE_DIR": state_dir})

    def _assert_pending(self, u, state_dir, rc, out, err,
                        expected_prompts):
        self.assertNotEqual(rc, 0, (out, err))
        data = self._payload(out, err)
        self.assertIs(data.get("ok"), False, data)
        self.assertEqual(data.get("exit"), rc, data)
        self.assertIn("shortid", data)
        sid = data.get("shortid")
        self.assertIsInstance(sid, str, data)
        self.assertRegex(sid, r"^[0-9a-f]{12}$")
        self.assertEqual(
            data.get("status"), "pending_verification", data)
        self.assertEqual(
            data.get("delivery_state"), "pending_verification", data)
        self.assertEqual(data.get("task_status"), "running", data)
        self.assertEqual(data.get("error"), FIXED_PENDING_ERROR, data)
        rec, rec_path, locator = u.assert_pending_record(state_dir, sid)
        self.assertEqual(rec.get("status"), "running", rec)
        self.assertEqual(
            rec.get("delivery_state"), "pending_verification", rec)
        self.assertEqual(
            u.o_files(state_dir), [sid + ".json"],
            "pending task must be the only task card")
        self.assertTrue(
            os.path.lexists(locator), "origin locator must be retained")
        self.assertTrue(
            os.path.lexists(u.h.r_registry_path(sid)),
            "receiver registry must be retained")
        self.assertTrue(
            os.path.lexists(u.rf.occ_path()),
            "occupancy must be retained")
        self.assertEqual(
            u.r3.prompt_count("o"), expected_prompts,
            "unexpected prompt delivery count")
        return sid, data, rec, rec_path, locator

    def _assert_blocked_retry(self, u, t, t2, sid, body,
                              expected_prompts):
        reg_path = u.h.r_registry_path(sid)
        before = self._read_bytes(reg_path)
        rc2, out2, err2 = u.r3.ask_o(
            machine=M, text=body,
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 6, (out2, err2))
        self.assertIn("active task", out2 + err2)
        self.assertEqual(
            u.r3.prompt_count("o"), expected_prompts,
            "pending verification blocks redispatch prompts")
        self.assertEqual(
            u.o_files(t2), [], "no second task card may be created")
        self.assertEqual(u.o_files(t), [sid + ".json"])
        self.assertEqual(
            self._read_bytes(reg_path), before,
            "blocked retry must leave original registry intact")
        self.assertTrue(os.path.lexists(u.rf.occ_path()))
        self.assertTrue(os.path.lexists(u.origin_locator(sid)))

    def _run_delivered_round(self, u, out_value, tag):
        t = u.rf.state_dir(f"empty-true-{tag}")
        t2 = u.rf.state_dir(f"empty-true-t2-{tag}")
        body = f"empty result delivered body {tag}"
        summary = f"empty result delivered summary {tag}"
        rc, out, err = self._ask_inner(
            u, t, body, out=out_value, call_inner=True)
        sid, data, rec, rec_path, locator = self._assert_pending(
            u, t, rc, out, err, expected_prompts=1)
        self._assert_blocked_retry(
            u, t, t2, sid, body, expected_prompts=1)
        rc_d, out_d, err_d = u.r3.done_r(sid, summary)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        wait_data = u.claim_once(sid, t, summary, machine=M)
        self.assertEqual(wait_data.get("shortid"), sid, wait_data)
        rc_w2, out_w2, err_w2 = u.r3.wait_o(
            sid, machine=M, target=R_PANE, timeout=2,
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc_w2, 3, (out_w2, err_w2))
        self.assertNotIn(summary, out_w2 + err_w2)
        self.assertFalse(
            os.path.lexists(u.rf.occ_path()),
            "claim releases occupancy")
        self.assertFalse(
            os.path.lexists(locator),
            "claim removes origin locator")
        self.assertEqual(
            u.read_record(rec_path).get("status"), "consumed")
        self.assertEqual(
            u.r3.prompt_count("o"), 1,
            "retry, done, and claim must not deliver prompts")

    def _expire_pending(self, u, sid, rec, rec_path):
        occ_path = u.rf.occ_path()
        self.assertTrue(
            os.path.lexists(occ_path),
            "occupancy must exist before expiry")
        expired = time.time() - 10.0
        rec["expires_at"] = expired
        u.r4.write_json_600(rec_path, rec)
        occ = u.read_record(occ_path)
        self.assertEqual(occ.get("sid"), sid, occ)
        occ["expires_at"] = expired
        u.r4.write_json_600(occ_path, occ)
        return occ_path

    # ---- call_inner=True: delivered before the ambiguous reply --------
    def test_call_inner_true_all_three_empty_outputs_pending_retry6_done0(self):
        for idx, out_value in enumerate(THREE_OUTPUTS):
            with self.subTest(index=idx, output=out_value):
                with self.fresh_fixture() as u:
                    self._run_delivered_round(
                        u, out_value, f"matrix-{idx}")

    def test_call_inner_true_synthetic_envelope_three_rounds(self):
        for round_idx in range(3):
            with self.subTest(round=round_idx):
                with self.fresh_fixture() as u:
                    self._run_delivered_round(
                        u, '{"result":{}}', f"round-{round_idx}")

    # ---- call_inner=False: never delivered, verified, then released ---
    def test_call_inner_false_empty_outputs_pending_then_explicit_cancel_releases(self):
        for idx, out_value in enumerate(THREE_OUTPUTS):
            with self.subTest(index=idx, output=out_value):
                with self.fresh_fixture() as u:
                    t = u.rf.state_dir(f"empty-false-{idx}")
                    t2 = u.rf.state_dir(f"empty-false-t2-{idx}")
                    body = f"empty result undelivered body {idx}"
                    new_body = f"empty result after cancel {idx}"
                    summary = f"empty result after cancel summary {idx}"
                    late_summary = f"late result after cancel {idx}"
                    rc, out, err = self._ask_inner(
                        u, t, body, out=out_value, call_inner=False)
                    sid, data, rec, rec_path, locator = \
                        self._assert_pending(
                            u, t, rc, out, err, expected_prompts=0)
                    self._assert_blocked_retry(
                        u, t, t2, sid, body, expected_prompts=0)
                    rc_c, out_c, err_c = u.r3.run_side_safe(
                        "o", ["cancel", sid, "--json"],
                        extra_env={"HAO_STATE_DIR": t})
                    self.assertEqual(rc_c, 0, (out_c, err_c))
                    self.assertFalse(
                        os.path.lexists(u.rf.occ_path()),
                        "explicit cancel releases occupancy")
                    self.assertFalse(
                        os.path.lexists(locator),
                        "explicit cancel removes origin locator")
                    self.assertEqual(
                        u.r3.prompt_count("o"), 0,
                        "cancel must not deliver a prompt")
                    self.assertEqual(
                        u.read_record(rec_path).get("status"),
                        "cancelled", "explicit cancel marks task cancelled")
                    rc_n, out_n, err_n = u.r3.ask_o(
                        machine=M, text=new_body,
                        extra_env={"HAO_STATE_DIR": t})
                    self.assertEqual(rc_n, 0, (out_n, err_n))
                    ndata = u.r3.payload_of(out_n, err_n)
                    sid_n = ndata.get("shortid")
                    self.assertIsInstance(sid_n, str, ndata)
                    self.assertNotEqual(sid_n, sid, ndata)
                    self.assertEqual(
                        u.r3.prompt_count("o"), 1,
                        "new ask after cancel delivers one prompt")
                    rc_l, out_l, err_l = u.r3.done_r(sid, late_summary)
                    self.assertNotEqual(rc_l, 0, (out_l, err_l))
                    self.assertNotIn(late_summary, out_l + err_l)
                    self.assertEqual(
                        u.r3.prompt_count("o"), 1,
                        "late done must not deliver a prompt")
                    self.assertEqual(
                        u.read_record(rec_path).get("status"),
                        "cancelled",
                        "late done must preserve cancelled original state")
                    new_rec_path = os.path.join(t, sid_n + ".json")
                    self.assertEqual(
                        u.read_record(new_rec_path).get("status"),
                        "running",
                        "late done for cancelled task must not touch new task")
                    rc_d, out_d, err_d = u.r3.done_r(sid_n, summary)
                    self.assertEqual(rc_d, 0, (out_d, err_d))
                    u.claim_once(sid_n, t, summary, machine=M)
                    rc_w2, out_w2, err_w2 = u.r3.wait_o(
                        sid_n, machine=M, target=R_PANE, timeout=2,
                        extra_env={"HAO_STATE_DIR": t})
                    self.assertEqual(rc_w2, 3, (out_w2, err_w2))
                    self.assertFalse(os.path.lexists(u.rf.occ_path()))
                    self.assertEqual(u.r3.prompt_count("o"), 1)

    def test_call_inner_false_empty_envelope_expiry_releases_occupancy(self):
        with self.fresh_fixture() as u:
            t = u.rf.state_dir("empty-expiry-lazy")
            body = "empty result expiry lazy body"
            rc, out, err = self._ask_inner(
                u, t, body, out='{"result":{}}', call_inner=False)
            sid, data, rec, rec_path, locator = self._assert_pending(
                u, t, rc, out, err, expected_prompts=0)
            occ_path = self._expire_pending(u, sid, rec, rec_path)
            expired_summary = "late expired empty result"
            rc_l, out_l, err_l = u.r3.done_r(sid, expired_summary)
            self.assertNotEqual(rc_l, 0, (out_l, err_l))
            self.assertNotIn(expired_summary, out_l + err_l)
            self.assertEqual(u.r3.prompt_count("o"), 0)
            self.assertEqual(
                u.read_record(rec_path).get("status"), "running")
            new_body = "empty result after expiry body"
            summary = "empty result after expiry summary"
            rc_n, out_n, err_n = u.r3.ask_o(
                machine=M, text=new_body,
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc_n, 0, (out_n, err_n))
            ndata = u.r3.payload_of(out_n, err_n)
            sid_n = ndata.get("shortid")
            self.assertIsInstance(sid_n, str, ndata)
            self.assertNotEqual(sid_n, sid, ndata)
            self.assertEqual(u.r3.prompt_count("o"), 1)
            occ2 = u.read_record(occ_path)
            self.assertEqual(
                occ2.get("sid"), sid_n,
                "expired occupancy is reclaimed by new task")
            rc_d, out_d, err_d = u.r3.done_r(sid_n, summary)
            self.assertEqual(rc_d, 0, (out_d, err_d))
            u.claim_once(sid_n, t, summary, machine=M)
            rc_w2, out_w2, err_w2 = u.r3.wait_o(
                sid_n, machine=M, target=R_PANE, timeout=2,
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc_w2, 3, (out_w2, err_w2))
            self.assertFalse(os.path.lexists(occ_path))
            stats = u.cleanup_state(t)
            self.assertGreaterEqual(stats.get("removed", 0), 1, stats)
            self.assertFalse(
                os.path.lexists(rec_path),
                "cleanup removes expired pending task")
            self.assertFalse(os.path.lexists(locator))

    def test_call_inner_false_expired_empty_envelope_cleanup_releases_occupancy(self):
        with self.fresh_fixture() as u:
            t = u.rf.state_dir("empty-expiry-cleanup")
            body = "empty result expiry cleanup body"
            rc, out, err = self._ask_inner(
                u, t, body, out='{"result":{}}', call_inner=False)
            sid, data, rec, rec_path, locator = self._assert_pending(
                u, t, rc, out, err, expected_prompts=0)
            occ_path = self._expire_pending(u, sid, rec, rec_path)
            stats = u.cleanup_state(t)
            self.assertGreaterEqual(stats.get("removed", 0), 1, stats)
            self.assertFalse(os.path.lexists(rec_path))
            self.assertFalse(
                os.path.lexists(occ_path),
                "cleanup releases expired pending occupancy")
            self.assertFalse(os.path.lexists(locator))
            late_summary = "cleanup expired empty result"
            rc_l, out_l, err_l = u.r3.done_r(sid, late_summary)
            self.assertNotEqual(rc_l, 0, (out_l, err_l))
            self.assertNotIn(late_summary, out_l + err_l)
            self.assertEqual(u.r3.prompt_count("o"), 0)
            new_body = "empty result after cleanup body"
            summary = "empty result after cleanup summary"
            rc_n, out_n, err_n = u.r3.ask_o(
                machine=M, text=new_body,
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc_n, 0, (out_n, err_n))
            ndata = u.r3.payload_of(out_n, err_n)
            sid_n = ndata.get("shortid")
            self.assertIsInstance(sid_n, str, ndata)
            self.assertNotEqual(sid_n, sid, ndata)
            self.assertEqual(u.r3.prompt_count("o"), 1)
            rc_d, out_d, err_d = u.r3.done_r(sid_n, summary)
            self.assertEqual(rc_d, 0, (out_d, err_d))
            u.claim_once(sid_n, t, summary, machine=M)
            rc_w2, out_w2, err_w2 = u.r3.wait_o(
                sid_n, machine=M, target=R_PANE, timeout=2,
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc_w2, 3, (out_w2, err_w2))
            self.assertFalse(os.path.lexists(occ_path))

    # ---- classifier and source proofs ---------------------------------
    def _call_det(self, *args):
        fn = getattr(
            hao, "_remote_prompt_definitely_not_delivered", None)
        self.assertTrue(
            callable(fn),
            "_remote_prompt_definitely_not_delivered must exist")
        try:
            return fn(*args)
        except Exception as exc:
            self.fail(
                f"delivery classifier raised "
                f"{type(exc).__name__}: {exc!r}")

    def test_classifier_empty_outputs_unknown_and_definite_refusals_true(self):
        self.assertIs(
            self._call_det("", '{"result":{}}', 1), False,
            "empty result envelope with rc=1 is unknown delivery")
        self.assertIs(self._call_det("", "", 1), False)
        self.assertIs(self._call_det("", '{"result":{}}', 0), False)
        self.assertIs(
            self._call_det("", '{"result":{"ok":false}}', 1), False)
        self.assertIs(self._call_det("", '{"result": {}}', 1), False)
        self.assertIs(
            self._call_det("herdr unavailable: not found", "", 1), True)
        self.assertIs(
            self._call_det(
                json.dumps({"error": {"code": "pane_not_found"}}),
                "", 1), True)
        self.assertIs(
            self._call_det(
                json.dumps({"error": {"code": "agent_pane_not_found"}}),
                "", 1), True)
        self.assertIs(
            self._call_det(
                json.dumps({"code": "pane_not_found"}), "", 1), True)
        self.assertIs(self._call_det(None), False)
        self.assertIs(self._call_det({}), False)

    def test_classifier_source_has_no_result_envelope_special_case(self):
        fn = getattr(
            hao, "_remote_prompt_definitely_not_delivered", None)
        self.assertTrue(
            callable(fn),
            "_remote_prompt_definitely_not_delivered must exist")
        try:
            source = inspect.getsource(fn)
        except Exception as exc:
            self.fail(f"cannot inspect classifier source: {exc!r}")
        self.assertNotIn(
            "result", source,
            "classifier must not special-case result envelopes")
        self.assertNotIn(
            "json.loads", source,
            "classifier must not parse synthetic output envelopes")

    # ---- guards: pass at baseline RED ---------------------------------
    def _assert_structured_rollback(self, structure, code,
                                   expected_exit):
        with self.fresh_fixture() as u:
            marker_path = os.path.join(
                u.h.tmp.name, "private-guard-dir",
                "unique-marker.sock")
            message = "diagnostic failure at " + marker_path
            if structure == "nested":
                err_json = json.dumps({
                    "error": {"code": code, "message": message}})
            else:
                err_json = json.dumps({
                    "code": code, "message": message})
            t = u.rf.state_dir(f"empty-guard-{structure}-{code}")
            body = f"empty result guard {structure} {code}"
            with u.prompt_failure(
                    rc=1, err=err_json, out="", call_inner=False,
                    match_machine=M):
                rc, out, err = u.r3.ask_o(
                    machine=M, text=body,
                    extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc, expected_exit, (out, err))
            self.assertNotIn(marker_path, out)
            self.assertNotIn(marker_path, err)
            self.assertNotIn(u.h.tmp.name, out)
            self.assertNotIn(u.h.tmp.name, err)
            data = self._payload(out, err)
            self.assertIs(data.get("ok"), False, data)
            self.assertEqual(data.get("exit"), expected_exit, data)
            self.assertEqual(
                data.get("error"), FIXED_TARGET_NOT_FOUND, data)
            files = u.o_files(t)
            self.assertEqual(len(files), 1, files)
            self.assertTrue(files[0].endswith(".json"), files)
            sid = files[0][:-5]
            rec = u.read_record(os.path.join(t, files[0]))
            self.assertEqual(rec.get("status"), "cancelled", rec)
            self.assertNotEqual(
                rec.get("delivery_state"),
                "pending_verification", rec)
            self.assertFalse(os.path.lexists(u.origin_locator(sid)))
            self.assertFalse(
                os.path.lexists(u.h.r_registry_path(sid)))
            self.assertEqual(u.h.r_files(), [])
            self.assertFalse(os.path.lexists(u.rf.occ_path()))
            self.assertEqual(u.r3.prompt_count("o"), 0)

    def test_guard_nested_pane_not_found_still_rolls_back_without_path_leak(self):
        self._assert_structured_rollback(
            "nested", "pane_not_found", 3)

    def test_guard_top_level_agent_pane_not_found_still_rolls_back_without_path_leak(self):
        self._assert_structured_rollback(
            "top_level", "agent_pane_not_found", 8)

    def test_guard_normal_remote_happy_path_ask_done_wait_unchanged(self):
        with self.fresh_fixture() as u:
            t = u.rf.state_dir("empty-guard-happy")
            body = "empty result happy body"
            summary = "empty result happy summary"
            rc, out, err = u.r3.ask_o(
                machine=M_LABEL, text=body,
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc, 0, (out, err))
            data = self._payload(out, err)
            sid = data.get("shortid")
            self.assertIsInstance(sid, str, data)
            rec = u.read_record(os.path.join(t, sid + ".json"))
            self.assertEqual(rec.get("status"), "running", rec)
            self.assertEqual(rec.get("delivery"), "sent", rec)
            self.assertNotIn("delivery_state", rec)
            self.assertEqual(u.r3.prompt_count("o"), 1)
            rc_d, out_d, err_d = u.r3.done_r(sid, summary)
            self.assertEqual(rc_d, 0, (out_d, err_d))
            u.claim_once(sid, t, summary, machine=M)
            rc_l, out_l, err_l = u.r3.wait_o(
                sid, machine=M, target=R_PANE, timeout=2,
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc_l, 3, (out_l, err_l))
            self.assertFalse(os.path.lexists(u.rf.occ_path()))


if __name__ == "__main__":
    unittest.main()
