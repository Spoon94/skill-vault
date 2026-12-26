"""PR #49 SSH loopback regressions: unknown remote delivery stays pending.

A definite pre-delivery refusal still rolls the remote task back. Timeouts,
connection drops, and other ambiguous transport failures keep the original
task running with ``delivery_state: pending_verification`` and retain the
origin locator, receiver registry, and occupancy until claim, explicit
cancel, or expiry.
"""
import contextlib
import json
import os
import shutil
import time
import unittest

import test_pr49_review_r4 as R4
import test_remote_peer as RP

hao = R4.hao
M = R4.M
M_LABEL = R4.M_LABEL
R_PANE = R4.R_PANE

PENDING_KEYS = {"ok", "error", "exit", "shortid", "status",
                "delivery_state", "task_status", "next"}


class PR49SSHUnknownDeliveryCase(unittest.TestCase):
    def setUp(self):
        self.r4 = R4.PR49ReviewR4Case("runTest")
        self.r4.setUp()
        self.r3 = self.r4.r3
        self.h = self.r4.h
        self.rf = self.r4.rf
        self._isolated = self.r3.isolated_default_tempdir()
        self._isolated_base = self._isolated.__enter__()

    def tearDown(self):
        try:
            try:
                self._isolated.__exit__(None, None, None)
            except Exception:
                pass
        finally:
            self.r4.tearDown()
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False

    # ---- safe harness helpers ----------------------------------------
    def ledger_mod(self):
        return self.r4.ledger_mod()

    def reset_round(self):
        base = self._isolated_base
        if os.path.isdir(base):
            try:
                for name in os.listdir(base):
                    path = os.path.join(base, name)
                    if os.path.isdir(path) and not os.path.islink(path):
                        shutil.rmtree(path, ignore_errors=True)
                    else:
                        try:
                            os.remove(path)
                        except FileNotFoundError:
                            pass
                        except OSError as exc:
                            self.fail(f"cannot reset default temp: {exc!r}")
                os.chmod(base, 0o700)
            except OSError as exc:
                self.fail(f"cannot reset default temp: {exc!r}")
        for log_path in (self.h.o_log, self.h.r_log):
            try:
                os.remove(log_path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                self.fail(f"cannot reset prompt log: {exc!r}")
        for base_dir in (self.h.o_state, self.h.r_state,
                         os.path.join(self.h.o_domain, "receipt-occupancy"),
                         self.h.r_receipts, self.h.o_receipts):
            if not os.path.isdir(base_dir):
                continue
            try:
                names = os.listdir(base_dir)
            except OSError as exc:
                self.fail(f"cannot list {base_dir}: {exc!r}")
            for name in names:
                if base_dir.endswith("receipt-occupancy") and \
                        not name.endswith(".json"):
                    continue
                path = os.path.join(base_dir, name)
                try:
                    if os.path.isdir(path) and not os.path.islink(path):
                        shutil.rmtree(path, ignore_errors=True)
                    else:
                        os.remove(path)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    self.fail(f"cannot reset {path}: {exc!r}")

    @contextlib.contextmanager
    def prompt_failure(self, *, rc, err="", out="", call_inner=False,
                       match_machine=M):
        orig = self.h._fake

        def wrapper(which, args, machine=None):
            a = list(args)
            if (which == "o" and a[:2] == ["agent", "prompt"]
                    and machine == match_machine):
                if call_inner:
                    orig(which, args, machine)
                return rc, out, err
            return orig(which, args, machine)

        self.h._fake = wrapper
        try:
            yield
        finally:
            self.h._fake = orig

    def read_record(self, path):
        self.assertTrue(os.path.isfile(path), f"missing record {path}")
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            self.fail(f"record unreadable ({path}): {exc!r}")
        self.assertIsInstance(data, dict, f"record not object: {data!r}")
        return data

    def req(self, data, key, ctx=""):
        self.assertIsInstance(data, dict, f"not a dict: {data!r} {ctx}")
        self.assertIn(key, data, f"missing {key!r} in {data!r} {ctx}")
        return data.get(key)

    def o_files(self, state_dir):
        return self.rf.state_task_files(state_dir)

    def origin_locator(self, sid):
        return os.path.join(self.h.o_domain, "receipt-origins",
                            sid + ".json")

    def cleanup_state(self, state_dir):
        led = self.ledger_mod()
        with self.rf.env_patch(state_dir=state_dir):
            return led.Ledger().cleanup(
                ttl_s=0, dry_run=False, all_=True,
                is_running=lambda _rec: False)

    def assert_pending_error_payload(self, rc, out, err):
        self.assertNotEqual(rc, 0, (out, err))
        data = self.r3.payload_of(out, err)
        self.assertIsInstance(data, dict, (out, err))
        self.assertIs(data.get("ok"), False, data)
        self.assertEqual(data.get("exit"), rc, data)
        msg = self.req(data, "error", "pending verification error")
        self.assertIsInstance(msg, str, data)
        self.assertTrue(msg.strip(), data)
        sid = self.req(data, "shortid", "pending verification error")
        self.assertIsInstance(sid, str, data)
        self.assertRegex(sid, r"^[0-9a-f]{12}$")
        self.assertEqual(data.get("status"), "pending_verification", data)
        self.assertEqual(data.get("delivery_state"),
                         "pending_verification", data)
        self.assertEqual(data.get("task_status"), "running", data)
        nxt = self.req(data, "next", "pending verification error")
        self.assertIsInstance(nxt, str, data)
        self.assertIn(sid, nxt)
        self.assertNotIn("token", data)
        self.assertNotIn("receipt_ref", data)
        return sid, data, out + "\n" + err

    def assert_pending_record(self, state_dir, sid):
        rec_path = os.path.join(state_dir, sid + ".json")
        rec = self.read_record(rec_path)
        self.assertEqual(rec.get("status"), "running", rec)
        self.assertEqual(rec.get("delivery"), "sent", rec)
        self.assertEqual(rec.get("delivery_state"),
                         "pending_verification", rec)
        self.assertNotIn("uncertain", rec)
        locator = self.origin_locator(sid)
        self.assertTrue(os.path.isfile(self.h.r_registry_path(sid)),
                        "receiver registry must be retained")
        self.assertTrue(os.path.lexists(self.rf.occ_path()),
                        "occupancy must be retained")
        self.assertTrue(os.path.isfile(locator),
                        "origin locator must be retained")
        return rec, rec_path, locator

    def ask_pending(self, state_dir, body, *, machine=M, rc=255, out="",
                    err="ssh: Connection closed by remote host",
                    call_inner=True):
        with self.prompt_failure(rc=rc, out=out, err=err,
                                 call_inner=call_inner, match_machine=M):
            got_rc, got_out, got_err = self.r3.ask_o(
                machine=machine, text=body,
                extra_env={"HAO_STATE_DIR": state_dir})
        sid, data, blob = self.assert_pending_error_payload(
            got_rc, got_out, got_err)
        return sid, data, blob, got_rc, got_out, got_err

    def start_drop_before_delivery(self, state_dir, body):
        sid, data, blob, _rc, _out, _err = self.ask_pending(
            state_dir, body, machine=M, rc=255, out="",
            err="ssh: Connection reset by peer", call_inner=False)
        self.assertEqual(self.r3.prompt_count("o"), 0,
                         "drop before delivery must record zero prompts")
        rec, rec_path, locator = self.assert_pending_record(state_dir, sid)
        self.assertEqual(self.o_files(state_dir), [sid + ".json"])
        return sid, data, rec, rec_path, locator

    def claim_once(self, sid, state_dir, summary, machine=M):
        rc, out, err = self.r3.wait_o(
            sid, machine=machine, target=R_PANE, timeout=6,
            extra_env={"HAO_STATE_DIR": state_dir})
        self.assertEqual(rc, 0, (out, err))
        data = self.r3.payload_of(out, err)
        self.assertEqual(data.get("shortid"), sid, data)
        self.assertEqual(data.get("status"), "done", data)
        self.assertEqual(data.get("summary"), summary, data)
        return data

    # ================= Group 2: delivered then confirmation lost ======
    def test_group2_delivered_before_disconnect_done_succeeds_and_claim_once(self):
        variants = (
            (M_LABEL, 255, "ssh: Connection closed by remote host", M_LABEL),
            (M, 255, "ssh: Connection reset by peer", M_LABEL),
            (M_LABEL, 8,
             "herdr command timed out after 30s: agent prompt", M),
        )
        for idx, (ask_machine, f_rc, f_err, wait_machine) in enumerate(variants):
            with self.subTest(round=idx, drop=f_err):
                self.reset_round()
                t = self.rf.state_dir(f"ssh-g2-main-{idx}")
                t2 = self.rf.state_dir(f"ssh-g2-other-{idx}")
                body = f"group2 task {idx}"
                summary = f"group2 result {idx}"
                sid, data, blob, _, _, _ = self.ask_pending(
                    t, body, machine=ask_machine, rc=f_rc, out="",
                    err=f_err, call_inner=True)
                self.assertEqual(self.r3.prompt_count("o"), 1,
                                 "inner delivery must run before simulated drop")
                files = self.o_files(t)
                self.assertEqual(files, [sid + ".json"], files)
                rec, rec_path, locator = self.assert_pending_record(t, sid)
                token = self.req(rec, "token")
                ref = self.req(rec, "receipt_ref")
                self.assertIsInstance(token, str)
                self.assertIsInstance(ref, str)
                next_cmd = data.get("next")
                self.assertNotIn(token, blob)
                self.assertNotIn(token, next_cmd)
                self.assertNotIn(ref, blob)
                self.assertNotIn(ref, next_cmd)
                self.assertNotIn("HAO_STATE_DIR", next_cmd)
                self.assertIn(M, next_cmd)
                # duplicate manual retry during pending verification
                rc2, out2, err2 = self.r3.ask_o(
                    machine=M, text=body,
                    extra_env={"HAO_STATE_DIR": t2})
                self.assertEqual(rc2, 6, (out2, err2))
                self.assertIn("active task", out2 + err2)
                self.assertEqual(self.r3.prompt_count("o"), 1,
                                 "pending verification blocks redispatch prompts")
                self.assertEqual(self.o_files(t2), [],
                                 "no second task card may be created")
                self.assertEqual(self.o_files(t), [sid + ".json"])
                self.assertTrue(
                    os.path.isfile(self.h.r_registry_path(sid)),
                    "blocked retry must not close the original registry")
                self.assertEqual(self.read_record(rec_path).get("status"),
                                 "running")
                # original receiver can still complete after the failed retry
                rc_d, out_d, err_d = self.r3.done_r(sid, summary)
                self.assertEqual(rc_d, 0, (out_d, err_d))
                self.claim_once(sid, t, summary, machine=wait_machine)
                rc_w2, out_w2, err_w2 = self.r3.wait_o(
                    sid, machine=wait_machine, target=R_PANE, timeout=2,
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_w2, 3, (out_w2, err_w2))
                self.assertNotIn(summary, out_w2 + err_w2)
                self.assertFalse(os.path.lexists(self.rf.occ_path()),
                                 "claim releases occupancy")
                self.assertFalse(os.path.lexists(locator),
                                 "claim removes origin locator")
                self.assertEqual(self.read_record(rec_path).get("status"),
                                 "consumed")
                # claim leaves the slot clean for a fresh ask
                rc_f, out_f, err_f = self.r3.ask_o(
                    machine=M, text=f"fresh after claim {idx}",
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_f, 0, (out_f, err_f))
                fdata = self.r3.payload_of(out_f, err_f)
                sid_f = self.req(fdata, "shortid")
                self.assertNotEqual(sid_f, sid)
                self.assertEqual(self.r3.prompt_count("o"), 2)
                rc_fd, out_fd, err_fd = self.r3.done_r(
                    sid_f, f"fresh summary {idx}")
                self.assertEqual(rc_fd, 0, (out_fd, err_fd))
                self.r3.claim_ok(sid_f, extra_env={"HAO_STATE_DIR": t},
                                 summary=f"fresh summary {idx}")
                self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_group2_pending_verification_blocks_redispatch_until_claim_3rounds(self):
        for idx in range(3):
            with self.subTest(round=idx):
                self.reset_round()
                t = self.rf.state_dir(f"ssh-g2b-main-{idx}")
                t2 = self.rf.state_dir(f"ssh-g2b-other-{idx}")
                body = f"group2b task {idx}"
                summary = f"group2b result {idx}"
                sid, data, blob, _, _, _ = self.ask_pending(
                    t, body, machine=M if idx % 2 else M_LABEL,
                    rc=255, out="",
                    err="ssh: Connection closed by remote host",
                    call_inner=True)
                self.assertEqual(self.r3.prompt_count("o"), 1)
                rec, rec_path, locator = self.assert_pending_record(t, sid)
                for attempt in range(3):
                    other = t2 if attempt != 1 else t
                    rc2, out2, err2 = self.r3.ask_o(
                        machine=M, text=body,
                        extra_env={"HAO_STATE_DIR": other})
                    self.assertEqual(rc2, 6, (attempt, out2, err2))
                    self.assertIn("active task", out2 + err2)
                    self.assertEqual(
                        self.r3.prompt_count("o"), 1,
                        f"attempt {attempt} must not deliver a prompt")
                    self.assertEqual(self.o_files(t), [sid + ".json"], attempt)
                    self.assertEqual(self.o_files(t2), [], attempt)
                    self.assertEqual(
                        self.read_record(rec_path).get("status"), "running")
                    self.assertTrue(os.path.isfile(
                        self.h.r_registry_path(sid)), attempt)
                rc_d, out_d, err_d = self.r3.done_r(sid, summary)
                self.assertEqual(rc_d, 0, (out_d, err_d))
                self.claim_once(
                    sid, t, summary,
                    machine=M if idx % 2 else M_LABEL)
                rc_w2, out_w2, err_w2 = self.r3.wait_o(
                    sid, machine=M, target=R_PANE, timeout=2,
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_w2, 3, (out_w2, err_w2))
                self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_group2_duplicate_retry_does_not_close_original_registry(self):
        self.reset_round()
        t = self.rf.state_dir("ssh-g2c-main")
        t2 = self.rf.state_dir("ssh-g2c-other")
        body = "group2c task"
        sid, data, blob, _, _, _ = self.ask_pending(
            t, body, machine=M, rc=255, out="",
            err="ssh: Connection closed by remote host", call_inner=True)
        rec, rec_path, locator = self.assert_pending_record(t, sid)
        reg_path = self.h.r_registry_path(sid)
        self.assertTrue(os.path.isfile(reg_path))
        try:
            with open(reg_path, "rb") as fh:
                before = fh.read()
        except OSError as exc:
            self.fail(f"cannot read original registry: {exc!r}")
        rc2, out2, err2 = self.r3.ask_o(
            machine=M_LABEL, text=body,
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 6, (out2, err2))
        self.assertTrue(os.path.isfile(reg_path),
                        "retry close must not remove the original registry")
        try:
            with open(reg_path, "rb") as fh:
                after = fh.read()
        except OSError as exc:
            self.fail(f"cannot re-read original registry: {exc!r}")
        self.assertEqual(after, before,
                         "blocked retry must leave the original registry intact")
        self.assertEqual(self.r3.prompt_count("o"), 1)
        self.assertEqual(self.o_files(t), [sid + ".json"])
        self.assertEqual(self.o_files(t2), [])
        rc_d, out_d, err_d = self.r3.done_r(sid, "after blocked retry")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.r3.claim_ok(sid, extra_env={"HAO_STATE_DIR": t},
                         summary="after blocked retry")
        self.assertFalse(os.path.lexists(self.rf.occ_path()))

    # ==== Legacy empty-result envelope must be exact dict equality ====
    def test_exact_empty_result_envelope_carve_out_rejects_result_payloads(self):
        cases = (
            ("result_ok_false", json.dumps({"result": {"ok": False}}),
             "cancel"),
            ("result_pane_id",
             json.dumps({"result": {"pane_id": "w1:p1"}}), "cancel"),
            ("extra_top_level_key",
             json.dumps({"result": {}, "extra": True}), "complete"),
        )
        for idx, (name, out_json, cleanup) in enumerate(cases):
            with self.subTest(variant=name):
                self.reset_round()
                t = self.rf.state_dir(f"ssh-carve-{name}-{idx}")
                body = f"carve out body {name}"
                summary = f"carve out result {name}"
                sid, data, blob, _, _, _ = self.ask_pending(
                    t, body, machine=M, rc=1, out=out_json, err="",
                    call_inner=True)
                self.assertEqual(self.r3.prompt_count("o"), 1,
                                 "Group 2 harness must deliver first")
                self.assertNotEqual(data.get("status"), "cancelled", data)
                rec, rec_path, locator = self.assert_pending_record(t, sid)
                self.assertEqual(rec.get("status"), "running", rec)
                self.assertEqual(rec.get("delivery_state"),
                                 "pending_verification", rec)
                self.assertNotEqual(rec.get("status"), "cancelled", rec)
                self.assertEqual(self.o_files(t), [sid + ".json"])
                self.assertTrue(
                    os.path.isfile(self.h.r_registry_path(sid)),
                    "original receiver registry must be retained")
                if cleanup == "cancel":
                    rc_c, out_c, err_c = self.r3.run_side_safe(
                        "o", ["cancel", sid, "--json"],
                        extra_env={"HAO_STATE_DIR": t})
                    self.assertEqual(rc_c, 0, (out_c, err_c))
                    self.assertEqual(self.r3.prompt_count("o"), 1,
                                     "cancel must not deliver a prompt")
                    self.assertEqual(
                        self.read_record(rec_path).get("status"),
                        "cancelled")
                    self.assertFalse(os.path.lexists(self.rf.occ_path()),
                                     "cancel releases occupancy")
                    self.assertFalse(os.path.lexists(locator),
                                     "cancel removes origin locator")
                else:
                    rc_d, out_d, err_d = self.r3.done_r(sid, summary)
                    self.assertEqual(rc_d, 0, (out_d, err_d))
                    self.claim_once(sid, t, summary, machine=M)
                    self.assertFalse(os.path.lexists(self.rf.occ_path()),
                                     "claim releases occupancy")
                    self.assertFalse(os.path.lexists(locator),
                                     "claim removes origin locator")
                    self.assertEqual(
                        self.read_record(rec_path).get("status"),
                        "consumed")

    # ================= Group 1: explicit non-delivery rollback ========
    def test_group1_explicit_nondelivery_rolls_back_and_manual_retry_once(self):
        cases = (
            ("pane_not_found", 1, "",
             json.dumps({"error": {"code": "pane_not_found",
                                   "message": "pane missing"}})),
            ("herdr_unavailable", 8, "",
             "herdr unavailable: No such file or directory"),
        )
        for round_idx in range(3):
            for name, f_rc, f_out, f_err in cases:
                with self.subTest(round=round_idx, case=name):
                    self.reset_round()
                    t = self.rf.state_dir(f"ssh-g1-exp-{name}-{round_idx}")
                    body = f"explicit body {name} {round_idx}"
                    summary = f"explicit result {name} {round_idx}"
                    with self.prompt_failure(rc=f_rc, out=f_out, err=f_err,
                                             call_inner=False, match_machine=M):
                        rc, out, err = self.r3.ask_o(
                            machine=M, text=body,
                            extra_env={"HAO_STATE_DIR": t})
                    self.assertNotEqual(rc, 0, (out, err))
                    data = self.r3.payload_of(out, err)
                    self.assertIsInstance(data, dict, (out, err))
                    self.assertNotEqual(data.get("status"),
                                        "pending_verification", data)
                    self.assertNotIn("shortid", data)
                    self.assertEqual(self.r3.prompt_count("o"), 0)
                    files = self.o_files(t)
                    self.assertEqual(len(files), 1, files)
                    sid = files[0][:-5]
                    rec = self.read_record(os.path.join(t, files[0]))
                    self.assertEqual(rec.get("status"), "cancelled", rec)
                    self.assertNotEqual(rec.get("delivery_state"),
                                        "pending_verification")
                    self.assertFalse(os.path.lexists(self.rf.occ_path()),
                                     "explicit non-delivery releases occupancy")
                    self.assertFalse(os.path.lexists(self.origin_locator(sid)))
                    self.assertFalse(
                        os.path.lexists(self.h.r_registry_path(sid)),
                        "explicit non-delivery closes receiver registry")
                    # immediate manual retry with the normal inner handler
                    rc_r, out_r, err_r = self.r3.ask_o(
                        machine=M_LABEL if round_idx % 2 else M,
                        text=body, extra_env={"HAO_STATE_DIR": t})
                    self.assertEqual(rc_r, 0, (out_r, err_r))
                    rdata = self.r3.payload_of(out_r, err_r)
                    sid2 = self.req(rdata, "shortid")
                    self.assertNotEqual(sid2, sid)
                    self.assertEqual(self.r3.prompt_count("o"), 1,
                                     "manual retry delivers exactly one prompt")
                    rc_d, out_d, err_d = self.r3.done_r(sid2, summary)
                    self.assertEqual(rc_d, 0, (out_d, err_d))
                    self.r3.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t},
                                     summary=summary)
                    self.assertFalse(os.path.lexists(self.rf.occ_path()))

    # ================= Group 1: drop before delivery ==================
    def test_group1_drop_before_delivery_holds_verification_then_cancel_or_expiry_releases(self):
        for idx in range(3):
            with self.subTest(case="cancel", round=idx):
                self.reset_round()
                t = self.rf.state_dir(f"ssh-g1-cancel-{idx}")
                t2 = self.rf.state_dir(f"ssh-g1-cancel-t2-{idx}")
                body = f"drop cancel body {idx}"
                sid, data, rec, rec_path, locator = \
                    self.start_drop_before_delivery(t, body)
                rc2, out2, err2 = self.r3.ask_o(
                    machine=M, text=body,
                    extra_env={"HAO_STATE_DIR": t2})
                self.assertEqual(rc2, 6, (out2, err2))
                self.assertEqual(self.r3.prompt_count("o"), 0,
                                 "no prompt delivered while pending verification")
                self.assertEqual(self.o_files(t), [sid + ".json"])
                self.assertEqual(self.o_files(t2), [])
                rc_c, out_c, err_c = self.r3.run_side_safe(
                    "o", ["cancel", sid, "--json"],
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_c, 0, (out_c, err_c))
                self.assertEqual(self.r3.prompt_count("o"), 0,
                                 "cancel must not deliver a prompt")
                self.assertFalse(os.path.lexists(self.rf.occ_path()),
                                 "explicit cancel releases occupancy")
                self.assertFalse(os.path.lexists(locator),
                                 "explicit cancel removes origin locator")
                self.assertEqual(self.read_record(rec_path).get("status"),
                                 "cancelled")
                rc_l, out_l, err_l = self.r3.done_r(
                    sid, f"late after cancel {idx}")
                self.assertNotEqual(rc_l, 0, (out_l, err_l))
                self.assertNotIn(f"late after cancel {idx}", out_l + err_l)
                self.assertEqual(self.read_record(rec_path).get("status"),
                                 "cancelled")
                rc_n, out_n, err_n = self.r3.ask_o(
                    machine=M, text=f"after cancel {idx}",
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_n, 0, (out_n, err_n))
                ndata = self.r3.payload_of(out_n, err_n)
                sid_n = self.req(ndata, "shortid")
                self.assertNotEqual(sid_n, sid)
                self.assertEqual(self.r3.prompt_count("o"), 1)
                rc_d, out_d, err_d = self.r3.done_r(
                    sid_n, f"after cancel result {idx}")
                self.assertEqual(rc_d, 0, (out_d, err_d))
                self.r3.claim_ok(
                    sid_n, extra_env={"HAO_STATE_DIR": t},
                    summary=f"after cancel result {idx}")
                self.assertFalse(os.path.lexists(self.rf.occ_path()))
        for idx in range(3):
            with self.subTest(case="expiry", round=idx):
                self.reset_round()
                t = self.rf.state_dir(f"ssh-g1-expiry-{idx}")
                body = f"drop expiry body {idx}"
                sid, data, rec, rec_path, locator = \
                    self.start_drop_before_delivery(t, body)
                occ_path = self.rf.occ_path()
                expired = time.time() - 10.0
                rec["expires_at"] = expired
                self.r4.write_json_600(rec_path, rec)
                occ = self.read_record(occ_path)
                self.assertEqual(occ.get("sid"), sid)
                occ["expires_at"] = expired
                self.r4.write_json_600(occ_path, occ)
                rc_l, out_l, err_l = self.r3.done_r(
                    sid, f"expired body {idx}")
                self.assertNotEqual(rc_l, 0, (out_l, err_l))
                self.assertNotIn(f"expired body {idx}", out_l + err_l)
                self.assertEqual(self.read_record(rec_path).get("status"),
                                 "running")
                rc_n, out_n, err_n = self.r3.ask_o(
                    machine=M, text=f"after expiry {idx}",
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_n, 0, (out_n, err_n))
                ndata = self.r3.payload_of(out_n, err_n)
                sid_n = self.req(ndata, "shortid")
                self.assertNotEqual(sid_n, sid)
                self.assertEqual(self.r3.prompt_count("o"), 1)
                occ2 = self.read_record(occ_path)
                self.assertEqual(occ2.get("sid"), sid_n,
                                 "expired occupancy is reclaimed by new task")
                rc_d, out_d, err_d = self.r3.done_r(
                    sid_n, f"after expiry result {idx}")
                self.assertEqual(rc_d, 0, (out_d, err_d))
                self.r3.claim_ok(
                    sid_n, extra_env={"HAO_STATE_DIR": t},
                    summary=f"after expiry result {idx}")
                self.assertFalse(os.path.lexists(occ_path))
                stats = self.cleanup_state(t)
                self.assertGreaterEqual(stats.get("removed", 0), 1, stats)
                self.assertFalse(os.path.lexists(rec_path),
                                 "cleanup removes expired pending task")
                self.assertFalse(os.path.lexists(locator))

    def test_expired_pending_verification_cleanup_releases_occupancy(self):
        self.reset_round()
        t = self.rf.state_dir("ssh-cleanup-expired")
        sid, data, rec, rec_path, locator = \
            self.start_drop_before_delivery(t, "cleanup expired body")
        occ_path = self.rf.occ_path()
        expired = time.time() - 10.0
        rec["expires_at"] = expired
        self.r4.write_json_600(rec_path, rec)
        occ = self.read_record(occ_path)
        occ["expires_at"] = expired
        self.r4.write_json_600(occ_path, occ)
        stats = self.cleanup_state(t)
        self.assertGreaterEqual(stats.get("removed", 0), 1, stats)
        self.assertFalse(os.path.lexists(rec_path))
        self.assertFalse(os.path.lexists(occ_path),
                         "cleanup releases expired pending occupancy")
        self.assertFalse(os.path.lexists(locator))
        rc, out, err = self.r3.ask_o(
            machine=M, text="after expired cleanup",
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        data2 = self.r3.payload_of(out, err)
        sid2 = self.req(data2, "shortid")
        self.assertEqual(self.r3.prompt_count("o"), 1)
        rc_d, out_d, err_d = self.r3.done_r(sid2, "cleanup new result")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.r3.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t},
                         summary="cleanup new result")

    # ================= Timeout / stalled are not definite =============
    def test_ask_timeout_message_also_treated_as_unknown_not_failed(self):
        variants = (
            ("timeout_message", 8, "",
             "herdr command timed out after 30s: agent prompt"),
            ("timeout_code", 8, "",
             json.dumps({"error": {"code": "timeout",
                                   "message": "timed out"}})),
            ("agent_prompt_stalled", 8, "",
             json.dumps({"error": {"code": "agent_prompt_stalled",
                                   "message": "stalled"}})),
        )
        for idx in range(3):
            for name, f_rc, f_out, f_err in variants:
                with self.subTest(round=idx, variant=name):
                    self.reset_round()
                    t = self.rf.state_dir(f"ssh-timeout-{name}-{idx}")
                    body = f"timeout variant {name} {idx}"
                    with self.prompt_failure(rc=f_rc, out=f_out, err=f_err,
                                             call_inner=False, match_machine=M):
                        rc, out, err = self.r3.ask_o(
                            machine=M, text=body,
                            extra_env={"HAO_STATE_DIR": t})
                    sid, data, blob = self.assert_pending_error_payload(
                        rc, out, err)
                    rec, rec_path, locator = self.assert_pending_record(
                        t, sid)
                    self.assertNotEqual(rec.get("status"), "cancelled")
                    self.assertEqual(self.r3.prompt_count("o"), 0,
                                     "variant must not call inner handler")
                    rc_c, out_c, err_c = self.r3.run_side_safe(
                        "o", ["cancel", sid, "--json"],
                        extra_env={"HAO_STATE_DIR": t})
                    self.assertEqual(rc_c, 0, (out_c, err_c))
                    self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_pending_verification_payload_fields_and_next_command(self):
        self.reset_round()
        t = self.rf.state_dir("ssh-payload")
        sid, data, blob, _, _, _ = self.ask_pending(
            t, "payload body", machine=M_LABEL, rc=255, out="",
            err="ssh: Connection reset by peer", call_inner=False)
        rec, rec_path, locator = self.assert_pending_record(t, sid)
        self.assertEqual(set(data.keys()), PENDING_KEYS, data)
        next_cmd = data.get("next")
        self.assertIsInstance(next_cmd, str)
        self.assertIn(sid, next_cmd)
        self.assertIn("--machine " + M, next_cmd)
        self.assertIn(" wait ", next_cmd)
        self.assertNotIn("--token", next_cmd)
        self.assertNotIn(rec.get("token"), next_cmd)
        self.assertNotIn(rec.get("receipt_ref"), next_cmd)
        self.assertNotIn("HAO_STATE_DIR", next_cmd)
        self.assertNotIn(rec.get("token"), blob)
        self.assertNotIn(rec.get("receipt_ref"), blob)
        rc_c, out_c, err_c = self.r3.run_side_safe(
            "o", ["cancel", sid, "--json"],
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertFalse(os.path.lexists(self.rf.occ_path()))

    # ================= Unit helpers ===================================
    def test_remote_prompt_definitely_not_delivered_classification(self):
        fn = getattr(hao, "_remote_prompt_definitely_not_delivered", None)
        self.assertTrue(
            callable(fn),
            "_remote_prompt_definitely_not_delivered must exist")
        if not callable(fn):
            return
        definite = [
            "herdr unavailable: No such file or directory",
            json.dumps({"error": {"code": "pane_not_found"}}),
            json.dumps({"error": {"code": "agent_not_found"}}),
            json.dumps({"error": {"code": "agent_pane_not_found"}}),
            json.dumps({"error": {"code": "unknown_machine"}}),
            json.dumps({"error": {"code": "invalid_agent_name"}}),
            json.dumps({"error": {"code": "invalid_agent_timeout"}}),
        ]
        for value in definite:
            with self.subTest(definite=value):
                self.assertIs(fn(value), True, value)
        unknown = [
            "",
            "unknown machine",
            "unknown_machine",
            "herdr command timed out after 30s: agent prompt",
            "ssh: Connection closed by remote host",
            "ssh: Connection reset by peer",
            json.dumps({"error": {"code": "timeout",
                                  "message": "timed out"}}),
            json.dumps({"error": {"code": "agent_prompt_stalled"}}),
            json.dumps({"error": {"code": "agent_blocked"}}),
            json.dumps({"error": {"code": "agent_not_ready"}}),
            "herdr exit 1",
        ]
        for value in unknown:
            with self.subTest(unknown=value):
                self.assertIs(fn(value), False, value)
        self.assertIs(fn("", "", 255), False,
                      "empty stderr transport failure stays unknown")

    def test_mark_controlled_delivery_unverified_updates_only_delivery_state(self):
        self.reset_round()
        led = self.ledger_mod()
        method = getattr(
            led.Ledger, "mark_controlled_delivery_unverified", None)
        self.assertTrue(
            callable(method),
            "Ledger.mark_controlled_delivery_unverified must exist")
        if not callable(method):
            return
        t = self.rf.state_dir("ssh-ledger-unit")
        sid = "c1d2e3f4a5b6"
        token = "hao-" + "0123456789abcdef"
        now = time.time()
        rec = {
            "record_kind": "trusted_peer", "shortid": sid,
            "token": token, "status": "running", "delivery": "sent",
            "created": now - 50, "updated": now - 40,
            "expires_at": now + 300.0, "reply_version": None,
            "receipt_version": 1, "receipt_ref": "a" * 32,
        }
        path = os.path.join(t, sid + ".json")
        self.r4.write_json_600(path, rec)
        with self.rf.env_patch(state_dir=t):
            led.write_origin_locator(
                sid, os.path.realpath(t), rec["expires_at"])
            l = led.Ledger()
            out = method(l, sid, token)
            self.assertIsInstance(out, dict, out)
            self.assertIs(out.get("changed"), True, out)
            self.assertEqual(out.get("delivery_state"),
                             "pending_verification", out)
            saved = self.read_record(path)
            self.assertEqual(saved.get("status"), "running", saved)
            self.assertEqual(saved.get("delivery"), "sent", saved)
            self.assertEqual(saved.get("delivery_state"),
                             "pending_verification", saved)
            self.assertNotIn("uncertain", saved)
            self.assertEqual(saved.get("updated"), rec["updated"])
            self.assertEqual(saved.get("expires_at"), rec["expires_at"])
            self.assertTrue(
                os.path.isfile(self.origin_locator(sid)),
                "method must not remove origin locator")
            with self.assertRaises(led.ControlledTransitionError) as cm:
                method(l, sid, "wrong-token")
            self.assertEqual(cm.exception.exit_code, 11)
            saved["status"] = "cancelled"
            self.r4.write_json_600(path, saved)
            out2 = method(l, sid, token)
            self.assertIsInstance(out2, dict, out2)
            self.assertIs(out2.get("changed"), False, out2)

    # ================= Guards (pass at baseline RED) ==================
    def test_normal_remote_happy_path_has_no_delivery_state(self):
        self.reset_round()
        t = self.rf.state_dir("ssh-happy")
        body = "normal happy body"
        summary = "normal happy summary"
        rc, out, err = self.r3.ask_o(
            machine=M_LABEL, text=body,
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        data = self.r3.payload_of(out, err)
        sid = self.req(data, "shortid")
        rec = self.read_record(os.path.join(t, sid + ".json"))
        self.assertEqual(rec.get("status"), "running")
        self.assertEqual(rec.get("delivery"), "sent")
        self.assertNotIn("delivery_state", rec)
        self.assertEqual(self.r3.prompt_count("o"), 1)
        rc_d, out_d, err_d = self.r3.done_r(sid, summary)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.claim_once(sid, t, summary, machine=M)
        rc_w2, out_w2, err_w2 = self.r3.wait_o(
            sid, machine=M, target=R_PANE, timeout=2,
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc_w2, 3, (out_w2, err_w2))
        self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_local_controlled_ask_prompt_failure_still_rolls_back(self):
        self.reset_round()
        self.h.o_world.setdefault("processes", {})[RP.O_LOW] = RP._proc(
            RP.O_LOW, 4300, "start-low")
        self.h.save_worlds()
        t = self.rf.state_dir("ssh-local-rollback")
        env = {"HAO_STATE_DIR": t}
        with self.prompt_failure(rc=8, out="",
                                 err="injected local prompt failure",
                                 call_inner=False, match_machine=None):
            rc, out, err = self.r3.run_side_safe(
                "o", ["ask", RP.O_LOW, "local controlled body", "--json"],
                extra_env=env)
        self.assertNotEqual(rc, 0, (out, err))
        files = self.o_files(t)
        self.assertEqual(len(files), 1, files)
        rec = self.read_record(os.path.join(t, files[0]))
        self.assertEqual(rec.get("record_kind"), "cross_tier_downlink")
        self.assertEqual(rec.get("status"), "cancelled")
        self.assertNotEqual(rec.get("delivery_state"),
                            "pending_verification")
        self.assertEqual(self.r3.prompt_count("o"), 0)
        rc2, out2, err2 = self.r3.run_side_safe(
            "o", ["ask", RP.O_LOW, "local controlled retry", "--json"],
            extra_env=env)
        self.assertEqual(rc2, 0, (out2, err2))
        data2 = self.r3.payload_of(out2, err2)
        sid2 = self.req(data2, "shortid")
        self.assertEqual(self.r3.prompt_count("o"), 1)
        rc_c, out_c, err_c = self.r3.run_side_safe(
            "o", ["cancel", sid2, "--json"], extra_env=env)
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertEqual(
            self.read_record(os.path.join(t, sid2 + ".json")).get("status"),
            "cancelled")


if __name__ == "__main__":
    unittest.main()
