"""G3 round-2 regressions for remote prompt rollback exit and error text.

A definite pre-delivery rollback must return the structured code's exit code
and a fixed safe reason for both nested ``error.code`` and top-level ``code``
JSON, never echoing raw stderr or temporary paths.  Spawn failures and the
synthetic empty-result envelope use the fixed fallback reason, while unknown
delivery and the normal happy path remain unchanged.
"""
import contextlib
import json
import os
import unittest

import test_pr49_ssh_unknown_delivery as U

hao = U.hao
M = U.M
M_LABEL = U.M_LABEL
R_PANE = U.R_PANE

STRUCTURES = ("nested", "top_level")
EXPECTED_EXIT = {
    "pane_not_found": 3,
    "agent_not_found": 3,
    "agent_pane_not_found": 8,
    "unknown_machine": 7,
    "invalid_agent_name": 2,
    "invalid_agent_timeout": 8,
}
FIXED_FAILED_MSG = "remote prompt was not delivered"
FIXED_PENDING_ERROR = (
    "delivery unverified (pending verification): check "
    "the original task first before retrying")


class PR49SSHUnknownR3Case(unittest.TestCase):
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

    def _ask(self, u, state_dir, body, use_json):
        argv = ["ask", R_PANE, body, "--machine", M]
        if use_json:
            argv.append("--json")
        try:
            return u.h.run_side(
                "o", argv, extra_env={"HAO_STATE_DIR": state_dir})
        except Exception as exc:
            self.fail(f"ask raised {type(exc).__name__}: {exc!r}")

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

    def _structured_error(self, structure, code, marker_path):
        message = "diagnostic failure at " + marker_path
        if structure == "nested":
            return json.dumps({
                "error": {"code": code, "message": message}})
        return json.dumps({"code": code, "message": message})

    def _assert_rollback_state(self, u, state_dir, sid):
        self.assertEqual(u.o_files(state_dir), [sid + ".json"])
        rec = u.read_record(os.path.join(state_dir, sid + ".json"))
        self.assertEqual(rec.get("status"), "cancelled", rec)
        self.assertNotEqual(
            rec.get("delivery_state"), "pending_verification", rec)
        self.assertFalse(
            os.path.lexists(u.origin_locator(sid)),
            "origin locator must be removed after rollback")
        self.assertFalse(
            os.path.lexists(u.h.r_registry_path(sid)),
            "receiver registry must be closed after rollback")
        self.assertEqual(
            u.h.r_files(), [],
            "receiver registry files must be removed after rollback")
        self.assertFalse(
            os.path.lexists(u.rf.occ_path()),
            "occupancy must be released after rollback")

    def _run_structured_case(self, structure, code, use_json, *, retry):
        expected_rc = EXPECTED_EXIT[code]
        with self.fresh_fixture() as u:
            marker_path = os.path.join(
                u.h.tmp.name, "private-sock-dir",
                "unique-marker-pane.sock")
            err_json = self._structured_error(
                structure, code, marker_path)
            t = u.rf.state_dir(
                "r3-%s-%s-%s" % (
                    structure, code, "json" if use_json else "plain"))
            body = f"r3 structured body {structure} {code}"
            with u.prompt_failure(
                    rc=1, out="", err=err_json, call_inner=False,
                    match_machine=M):
                rc, out, err = self._ask(u, t, body, use_json)
            self.assertEqual(rc, expected_rc, (out, err))
            self.assertNotIn(marker_path, out)
            self.assertNotIn(marker_path, err)
            self.assertNotIn(u.h.tmp.name, out)
            self.assertNotIn(u.h.tmp.name, err)
            data = self._payload(out, err)
            self.assertIs(data.get("ok"), False, data)
            self.assertEqual(data.get("exit"), expected_rc, data)
            reason = data.get("error")
            self.assertIsInstance(reason, str, data)
            self.assertTrue(reason.strip(), data)
            files = u.o_files(t)
            self.assertEqual(len(files), 1, files)
            self.assertTrue(files[0].endswith(".json"), files)
            sid = files[0][:-5]
            self._assert_rollback_state(u, t, sid)
            self.assertEqual(
                u.r3.prompt_count("o"), 0,
                "failed attempt must record zero prompts")
            if retry:
                rc_r, out_r, err_r = u.r3.ask_o(
                    machine=M, text=body,
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_r, 0, (out_r, err_r))
                rdata = self._payload(out_r, err_r)
                sid2 = rdata.get("shortid")
                self.assertIsInstance(sid2, str, rdata)
                self.assertNotEqual(sid2, sid, rdata)
                self.assertEqual(
                    u.r3.prompt_count("o"), 1,
                    "manual retry must deliver exactly one prompt")
                rc_c, out_c, err_c = u.r3.run_side_safe(
                    "o", ["cancel", sid2, "--json"],
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_c, 0, (out_c, err_c))
                self.assertFalse(
                    os.path.lexists(u.rf.occ_path()),
                    "cancelling retry must release occupancy")

    # ---- Matrix: 2 structures x 2 codes x 2 entry modes --------------
    def test_top_level_and_nested_codes_exit_codes_and_no_path_leak_matrix(self):
        for structure in STRUCTURES:
            for code in ("unknown_machine", "pane_not_found"):
                for use_json in (False, True):
                    with self.subTest(
                            structure=structure, code=code,
                            use_json=use_json):
                        self._run_structured_case(
                            structure, code, use_json, retry=True)

    # ---- Remaining definite structured codes -------------------------
    def test_agent_not_found_top_level_and_nested_exit_3_no_path_leak(self):
        for structure in STRUCTURES:
            with self.subTest(structure=structure):
                self._run_structured_case(
                    structure, "agent_not_found", True, retry=False)

    def test_agent_pane_not_found_top_level_and_nested_exit_8_no_path_leak(self):
        for structure in STRUCTURES:
            with self.subTest(structure=structure):
                self._run_structured_case(
                    structure, "agent_pane_not_found", True, retry=False)

    def test_invalid_agent_name_top_level_and_nested_exit_2_no_path_leak(self):
        for structure in STRUCTURES:
            with self.subTest(structure=structure):
                self._run_structured_case(
                    structure, "invalid_agent_name", True, retry=False)

    def test_invalid_agent_timeout_top_level_and_nested_exit_8_no_path_leak(self):
        for structure in STRUCTURES:
            with self.subTest(structure=structure):
                self._run_structured_case(
                    structure, "invalid_agent_timeout", True, retry=False)

    # ---- Spawn failure and synthetic envelope fixed fallback ---------
    def test_spawn_failure_and_synthetic_envelope_fixed_message_no_raw_paths(self):
        cases = (
            (
                "spawn_failure", 8, "",
                "herdr unavailable: /private/tmp/should-not-leak-xyz/herdr",
                ("/private/tmp/should-not-leak-xyz", "should-not-leak-xyz"),
            ),
            ("synthetic_envelope", 1, '{"result": {}}', "", ()),
        )
        for name, f_rc, f_out, f_err, forbidden in cases:
            for use_json in (False, True):
                with self.subTest(case=name, use_json=use_json):
                    with self.fresh_fixture() as u:
                        t = u.rf.state_dir(
                            "r3-%s-%s" % (
                                name, "json" if use_json else "plain"))
                        body = f"r3 {name} body"
                        with u.prompt_failure(
                                rc=f_rc, out=f_out, err=f_err,
                                call_inner=False, match_machine=M):
                            rc, out, err = self._ask(u, t, body, use_json)
                        self.assertEqual(rc, 8, (out, err))
                        for token in forbidden:
                            self.assertNotIn(token, out)
                            self.assertNotIn(token, err)
                        self.assertNotIn(u.h.tmp.name, out)
                        self.assertNotIn(u.h.tmp.name, err)
                        data = self._payload(out, err)
                        self.assertIs(data.get("ok"), False, data)
                        self.assertEqual(data.get("exit"), 8, data)
                        self.assertEqual(
                            data.get("error"), FIXED_FAILED_MSG, data)
                        self.assertIn(FIXED_FAILED_MSG, err)
                        files = u.o_files(t)
                        self.assertEqual(len(files), 1, files)
                        self.assertTrue(files[0].endswith(".json"), files)
                        sid = files[0][:-5]
                        self._assert_rollback_state(u, t, sid)
                        self.assertEqual(
                            u.r3.prompt_count("o"), 0,
                            "failed attempt must record zero prompts")

    # ---- Guards: pass unchanged at baseline RED ----------------------
    def test_guard_unknown_disconnect_keeps_pending_verification_and_occupancy(self):
        with self.fresh_fixture() as u:
            marker_path = os.path.join(
                u.h.tmp.name, "private-disconnect-dir",
                "unique-marker.sock")
            t = u.rf.state_dir("r3-guard-unknown")
            body = "r3 unknown disconnect body"
            err_text = (
                "ssh: Connection closed by remote host at " + marker_path)
            with u.prompt_failure(
                    rc=255, out="", err=err_text, call_inner=True,
                    match_machine=M):
                rc, out, err = u.r3.ask_o(
                    machine=M, text=body,
                    extra_env={"HAO_STATE_DIR": t})
            self.assertNotEqual(rc, 0, (out, err))
            self.assertNotIn(marker_path, out)
            self.assertNotIn(marker_path, err)
            self.assertNotIn(u.h.tmp.name, out)
            self.assertNotIn(u.h.tmp.name, err)
            data = self._payload(out, err)
            self.assertIs(data.get("ok"), False, data)
            self.assertEqual(data.get("exit"), rc, data)
            self.assertEqual(
                data.get("error"), FIXED_PENDING_ERROR, data)
            sid = data.get("shortid")
            self.assertIsInstance(sid, str, data)
            self.assertEqual(
                data.get("status"), "pending_verification", data)
            self.assertEqual(
                data.get("delivery_state"), "pending_verification", data)
            self.assertEqual(data.get("task_status"), "running", data)
            nxt = data.get("next")
            self.assertIsInstance(nxt, str, data)
            self.assertIn(sid, nxt, data)
            self.assertEqual(
                u.r3.prompt_count("o"), 1,
                "inner delivery must record the prompt")
            files = u.o_files(t)
            self.assertEqual(files, [sid + ".json"], files)
            rec = u.read_record(os.path.join(t, sid + ".json"))
            self.assertEqual(rec.get("status"), "running", rec)
            self.assertEqual(
                rec.get("delivery_state"), "pending_verification", rec)
            self.assertTrue(os.path.lexists(u.origin_locator(sid)))
            self.assertTrue(os.path.lexists(u.h.r_registry_path(sid)))
            self.assertTrue(os.path.lexists(u.rf.occ_path()))
            rc_c, out_c, err_c = u.r3.run_side_safe(
                "o", ["cancel", sid, "--json"],
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc_c, 0, (out_c, err_c))
            self.assertFalse(os.path.lexists(u.rf.occ_path()))

    def test_guard_normal_remote_happy_path_ask_done_wait_unchanged(self):
        with self.fresh_fixture() as u:
            t = u.rf.state_dir("r3-guard-happy")
            body = "r3 happy path body"
            summary = "r3 happy path summary"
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
