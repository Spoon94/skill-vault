"""G3 round-1 regressions for unknown remote delivery handling.

Covers strict structured-only pre-delivery error codes, exception-safe
unknown-delivery handling that retains occupancy, and the portable quoted
``next`` wait command convention.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest

import test_pr49_ssh_unknown_delivery as U
import test_remote_peer as RP

hao = U.hao
M = U.M
M_LABEL = U.M_LABEL
R_PANE = U.R_PANE

NEXT_PREFIX = 'python3 "${CLAUDE_SKILL_DIR:-<skill-dir>}/scripts/hao" wait '
FIXED_PENDING_ERROR = (
    "delivery unverified (pending verification): check "
    "the original task first before retrying")


class PR49SSHUnknownR2Case(unittest.TestCase):
    def setUp(self):
        self.u = U.PR49SSHUnknownDeliveryCase("runTest")
        self.u.setUp()
        self.r3 = self.u.r3
        self.h = self.u.h
        self.rf = self.u.rf

    def tearDown(self):
        try:
            self.u.tearDown()
        finally:
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False

    # ---- safe helpers -------------------------------------------------
    def run_ask_raw(self, state_dir, body, extra=(), machine=M):
        argv = ["ask", R_PANE, body, "--machine", machine, *extra]
        try:
            return self.h.run_side(
                "o", argv, extra_env={"HAO_STATE_DIR": state_dir})
        except Exception as exc:
            self.fail("ask raised " + type(exc).__name__ + f": {exc!r}")

    def single_json_payload(self, out, err=""):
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

    def assert_pending_fields(self, data, sid=None):
        self.assertIsInstance(data, dict, data)
        self.assertIs(data.get("ok"), False, data)
        self.assertEqual(data.get("status"), "pending_verification", data)
        self.assertEqual(data.get("delivery_state"),
                         "pending_verification", data)
        self.assertEqual(data.get("task_status"), "running", data)
        self.assertIn("shortid", data)
        got_sid = data.get("shortid")
        self.assertIsInstance(got_sid, str, data)
        if sid is not None:
            self.assertEqual(got_sid, sid, data)
        self.assertIn("next", data)
        self.assertIsInstance(data.get("next"), str, data)
        return got_sid

    def finish_claim(self, state_dir, sid, summary, machine=M):
        rc_d, out_d, err_d = self.r3.done_r(sid, summary)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.u.claim_once(sid, state_dir, summary, machine=machine)
        rc_w2, out_w2, err_w2 = self.r3.wait_o(
            sid, machine=machine, target=R_PANE, timeout=2,
            extra_env={"HAO_STATE_DIR": state_dir})
        self.assertNotEqual(rc_w2, 0, (out_w2, err_w2))
        self.assertNotIn(summary, out_w2 + err_w2)
        self.assertFalse(os.path.lexists(self.rf.occ_path()),
                         "claim releases occupancy")
        self.assertFalse(os.path.lexists(self.u.origin_locator(sid)),
                         "claim removes origin locator")
        rec = self.u.read_record(
            os.path.join(state_dir, sid + ".json"))
        self.assertEqual(rec.get("status"), "consumed", rec)

    # ---- Item 1: structured-only pre-delivery error codes -------------
    def test_plain_text_unknown_machine_phrase_is_unknown_delivery_not_rollback(self):
        variants = (
            ("timeout_text",
             "connection timeout: unknown machine state, status unavailable"),
            ("fingerprint_warning",
             "ssh warning: unknown machine key fingerprint timeout"),
            ("short_diagnostic", "some diagnostic unknown machine"),
        )
        for idx in range(3):
            for name, err_text in variants:
                with self.subTest(round=idx, variant=name):
                    self.u.reset_round()
                    t = self.rf.state_dir(f"r2-plain-{name}-{idx}")
                    t2 = self.rf.state_dir(f"r2-plain-t2-{name}-{idx}")
                    body = f"plain text unknown machine body {name} {idx}"
                    summary = f"plain text result {name} {idx}"
                    sid, data, blob, got_rc, got_out, got_err = \
                        self.u.ask_pending(
                            t, body, machine=M, rc=255, out="",
                            err=err_text, call_inner=True)
                    self.assertNotEqual(got_rc, 0, (got_out, got_err))
                    self.assertEqual(
                        self.r3.prompt_count("o"), 1,
                        "inner delivery must record the prompt")
                    rec, rec_path, locator = \
                        self.u.assert_pending_record(t, sid)
                    self.assertNotEqual(rec.get("status"), "cancelled", rec)
                    self.assertEqual(self.u.o_files(t), [sid + ".json"])
                    rc2, out2, err2 = self.r3.ask_o(
                        machine=M, text=body,
                        extra_env={"HAO_STATE_DIR": t2})
                    self.assertEqual(rc2, 6, (out2, err2))
                    self.assertEqual(
                        self.r3.prompt_count("o"), 1,
                        "pending verification blocks redispatch prompts")
                    self.assertEqual(self.u.o_files(t2), [])
                    self.assertTrue(
                        os.path.isfile(self.h.r_registry_path(sid)),
                        "original receiver registry must be retained")
                    self.finish_claim(t, sid, summary, machine=M)
                    self.assertFalse(os.path.lexists(locator))

    def test_structured_error_code_strict_json_only_and_type_safe(self):
        fn = getattr(hao, "_structured_herdr_error_code", None)
        self.assertTrue(
            callable(fn), "_structured_herdr_error_code must exist")

        def call_fn(value):
            try:
                return fn(value)
            except Exception as exc:
                self.fail(
                    f"structured code helper raised "
                    f"{type(exc).__name__}: {exc!r}")

        self.assertEqual(
            call_fn(json.dumps({"error": {"code": "pane_not_found"}})),
            "pane_not_found")
        self.assertEqual(
            call_fn(json.dumps({"error": {"code": "unknown_machine"}})),
            "unknown_machine")
        self.assertEqual(
            call_fn(json.dumps({"code": "unknown_machine"})),
            "unknown_machine")
        self.assertIsNone(call_fn("unknown machine is down"))
        self.assertIsNone(
            call_fn("connection timeout unknown machine state"))
        self.assertIsNone(
            call_fn(json.dumps({"error": {"code": {"nested": 1}}})))
        self.assertIsNone(call_fn(json.dumps({"error": {"code": 123}})))
        self.assertIsNone(call_fn(json.dumps({"error": {"code": ["x"]}})))
        self.assertIsNone(
            call_fn(json.dumps({"error": "unknown_machine"})))
        self.assertIsNone(
            call_fn(json.dumps({"error": {"message": "x"},
                                "code": "unknown_machine"})))
        self.assertIsNone(call_fn(""))
        self.assertIsNone(call_fn("   "))
        self.assertIsNone(call_fn(123))
        self.assertIsNone(call_fn(None))
        self.assertIsNone(
            call_fn({"error": {"code": "pane_not_found"}}))

        det = getattr(
            hao, "_remote_prompt_definitely_not_delivered", None)
        self.assertTrue(
            callable(det),
            "_remote_prompt_definitely_not_delivered must exist")

        def call_det(value, *args):
            try:
                return det(value, *args)
            except Exception as exc:
                self.fail(
                    f"delivery classifier raised "
                    f"{type(exc).__name__}: {exc!r}")

        self.assertIs(call_det("unknown machine"), False)
        self.assertIs(call_det("unknown machine plain text"), False)
        self.assertIs(
            call_det(json.dumps({"error": {"code": "unknown_machine"}})),
            True)
        self.assertIs(
            call_det(json.dumps({"error": {"code": {"nested": 1}}})),
            False)
        self.assertIs(call_det("herdr unavailable: not found"), True)
        self.assertIs(call_det(None), False)
        self.assertIs(
            call_det({"error": {"code": "pane_not_found"}}), False)
        self.assertIs(call_det("unknown_machine"), False)
        self.assertIs(call_det("", '{"result": {}}', 1), False)
        self.assertIs(call_det("", '{"result": {}}', 0), False)
        self.assertIs(
            call_det("", '{"result": {"ok": false}}', 1), False)
        self.assertIs(
            call_det("", '{"result": {}, "extra": true}', 1), False)

    def test_unknown_delivery_error_message_is_fixed_without_raw_stderr_paths(self):
        self.u.reset_round()
        t = self.rf.state_dir("r2-fixed-msg")
        marker = "raw-backend-diagnostic-marker-7f3a"
        raw_path = "/var/tmp/private-backend-path"
        err_text = f"ssh: broken pipe at {raw_path} {marker}"
        sid, data, blob, rc, out, got_err = self.u.ask_pending(
            t, "fixed error body", machine=M, rc=255, out="",
            err=err_text, call_inner=True)
        self.assertEqual(self.r3.prompt_count("o"), 1)
        self.assertNotIn(marker, out)
        self.assertNotIn(raw_path, out)
        self.assertNotIn(marker, got_err)
        self.assertNotIn(raw_path, got_err)
        self.assertEqual(data.get("error"), FIXED_PENDING_ERROR, data)
        self.u.assert_pending_record(t, sid)
        rc_c, out_c, err_c = self.r3.run_side_safe(
            "o", ["cancel", sid, "--json"],
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_structured_definite_non_delivery_codes_still_roll_back(self):
        codes = (
            "pane_not_found", "agent_not_found", "agent_pane_not_found",
            "unknown_machine", "invalid_agent_name", "invalid_agent_timeout")
        cases = [(code, 1, "",
                  json.dumps({"error": {"code": code, "message": "x"}}))
                 for code in codes]
        cases.append((
            "herdr_unavailable", 8, "",
            "herdr unavailable: No such file or directory"))
        for idx, (name, f_rc, f_out, f_err) in enumerate(cases):
            with self.subTest(case=name):
                self.u.reset_round()
                t = self.rf.state_dir(f"r2-def-{name}-{idx}")
                body = f"definite body {name}"
                with self.u.prompt_failure(
                        rc=f_rc, out=f_out, err=f_err,
                        call_inner=False, match_machine=M):
                    rc, out, err = self.r3.ask_o(
                        machine=M, text=body,
                        extra_env={"HAO_STATE_DIR": t})
                self.assertNotEqual(rc, 0, (out, err))
                data = self.r3.payload_of(out, err)
                self.assertIsInstance(data, dict, (out, err))
                self.assertNotEqual(
                    data.get("status"), "pending_verification", data)
                self.assertNotIn("shortid", data)
                self.assertEqual(self.r3.prompt_count("o"), 0)
                files = self.u.o_files(t)
                self.assertEqual(len(files), 1, files)
                sid_probe = files[0][:-5]
                rec = self.u.read_record(os.path.join(t, files[0]))
                self.assertEqual(rec.get("status"), "cancelled", rec)
                self.assertNotEqual(
                    rec.get("delivery_state"), "pending_verification")
                self.assertFalse(os.path.lexists(self.rf.occ_path()))
                self.assertFalse(
                    os.path.lexists(self.u.origin_locator(sid_probe)))
                self.assertFalse(
                    os.path.lexists(self.h.r_registry_path(sid_probe)))

    # ---- Item 2: exception-safe unknown delivery and occupancy --------
    def test_truncated_utf8_stderr_real_run_herdr_pipe_is_unknown_keeps_occupancy(self):
        self.u.reset_round()
        fakebin = os.path.join(self.h.tmp.name, "r2-fakebin-utf8")
        os.makedirs(fakebin, mode=0o700, exist_ok=True)
        os.chmod(fakebin, 0o700)
        script = os.path.join(fakebin, "herdr")
        py_code = (
            "import sys\n"
            "if 'prompt' in sys.argv[1:]:\n"
            "    sys.stderr.buffer.write(b'prefix \\xe4\\xb8')\n"
            "    sys.stderr.buffer.flush()\n"
            "    sys.exit(255)\n"
            "sys.stdout.write('{\"result\": {}}\\n')\n"
            "sys.exit(0)\n")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nexec " + shlex.quote(sys.executable)
                     + " -B -c " + shlex.quote(py_code) + ' "$@"\n')
        os.chmod(script, 0o755)
        real_run_herdr = getattr(hao, "_TEST_REAL_RUN_HERDR", None)
        self.assertTrue(
            callable(real_run_herdr), "real run_herdr must be available")
        orig_fake = self.h._fake

        def wrapper(which, args, machine=None):
            a = list(args)
            if (which == "o" and a[:2] == ["agent", "prompt"]
                    and machine == M):
                orig_fake(which, args, machine)
                old_path = os.environ.get("PATH")
                try:
                    os.environ["PATH"] = fakebin + os.pathsep + (
                        old_path or "")
                    return real_run_herdr(
                        ["agent", "prompt", a[2], a[3]], machine)
                finally:
                    if old_path is None:
                        os.environ.pop("PATH", None)
                    else:
                        os.environ["PATH"] = old_path
            return orig_fake(which, args, machine)

        self.h._fake = wrapper
        try:
            t = self.rf.state_dir("r2-utf8")
            t2 = self.rf.state_dir("r2-utf8-t2")
            body = "truncated utf8 stderr body"
            summary = "truncated utf8 stderr result"
            rc, out, err = self.run_ask_raw(
                t, body, extra=("--json",), machine=M)
            data = self.single_json_payload(out, err)
            self.assertNotEqual(rc, 0, (out, err))
            sid = self.assert_pending_fields(data)
            self.assertEqual(
                self.r3.prompt_count("o"), 1,
                "inner delivery must record the prompt first")
            self.u.assert_pending_record(t, sid)
            self.assertEqual(self.u.o_files(t), [sid + ".json"])
            self.assertTrue(
                os.path.lexists(self.rf.occ_path()),
                "occupancy must remain while pending verification")
            rc2, out2, err2 = self.r3.ask_o(
                machine=M, text=body,
                extra_env={"HAO_STATE_DIR": t2})
            self.assertEqual(rc2, 6, (out2, err2))
            self.assertEqual(self.r3.prompt_count("o"), 1)
            self.assertEqual(self.u.o_files(t2), [])
            self.finish_claim(t, sid, summary, machine=M)
        finally:
            self.h._fake = orig_fake

    def test_error_object_code_dict_is_unknown_no_typeerror_keeps_occupancy(self):
        self.u.reset_round()
        t = self.rf.state_dir("r2-dictcode")
        t2 = self.rf.state_dir("r2-dictcode-t2")
        body = "dict error code body"
        summary = "dict error code result"
        err_json = json.dumps({"error": {"code": {"nested": "dict"}}})
        with self.u.prompt_failure(
                rc=1, out="", err=err_json,
                call_inner=True, match_machine=M):
            rc, out, got_err = self.run_ask_raw(
                t, body, extra=("--json",), machine=M)
        data = self.single_json_payload(out, got_err)
        self.assertNotEqual(rc, 0, (out, got_err))
        sid = self.assert_pending_fields(data)
        self.assertEqual(self.r3.prompt_count("o"), 1)
        self.u.assert_pending_record(t, sid)
        self.assertTrue(
            os.path.lexists(self.rf.occ_path()),
            "occupancy must remain while pending verification")
        rc2, out2, err2 = self.r3.ask_o(
            machine=M, text=body,
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 6, (out2, err2))
        self.assertEqual(self.r3.prompt_count("o"), 1)
        self.assertEqual(self.u.o_files(t2), [])
        self.finish_claim(t, sid, summary, machine=M)

    def test_non_int_prompt_rc_becomes_unknown_pending(self):
        cases = (
            ("none_rc", None,
             "herdr unavailable: No such file or directory"),
            ("str_rc", "0", "ssh: Connection closed by remote host"),
            ("float_rc", 0.0, ""),
            ("bool_rc", False, ""),
            ("list_rc", [0], ""),
        )
        for idx, (name, bad_rc, err_text) in enumerate(cases):
            with self.subTest(variant=name):
                self.u.reset_round()
                t = self.rf.state_dir(f"r2-nonint-{name}-{idx}")
                body = f"non-int rc body {name}"
                with self.u.prompt_failure(
                        rc=bad_rc, out="", err=err_text,
                        call_inner=False, match_machine=M):
                    rc, out, got_err = self.run_ask_raw(
                        t, body, extra=("--json",), machine=M)
                data = self.single_json_payload(out, got_err)
                self.assertNotEqual(rc, 0, (out, got_err))
                sid = self.assert_pending_fields(data)
                self.u.assert_pending_record(t, sid)
                self.assertEqual(self.r3.prompt_count("o"), 0)
                rc_c, out_c, err_c = self.r3.run_side_safe(
                    "o", ["cancel", sid, "--json"],
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_c, 0, (out_c, err_c))
                self.assertFalse(os.path.lexists(self.rf.occ_path()))

    # ---- Item 3: portable quoted next command -------------------------
    def test_next_uses_python3_skill_dir_reference_and_no_local_abs_paths(self):
        modes = (
            ("plain", ()),
            ("json", ("--json",)),
            ("wait", ("--wait", "--timeout", "5")),
        )
        script_dir = os.path.realpath(
            os.path.dirname(os.path.abspath(hao.__file__)))
        for idx, (name, extra) in enumerate(modes):
            with self.subTest(mode=name):
                self.u.reset_round()
                t = self.rf.state_dir(f"r2-next-{name}-{idx}")
                body = f"next format body {name}"
                with self.u.prompt_failure(
                        rc=255, out="",
                        err="ssh: Connection closed by remote host",
                        call_inner=True, match_machine=M):
                    rc, out, err = self.run_ask_raw(
                        t, body, extra=extra, machine=M)
                data = self.single_json_payload(out, err)
                self.assertNotEqual(rc, 0, (out, err))
                sid = self.assert_pending_fields(data)
                next_cmd = data.get("next")
                self.assertIsInstance(next_cmd, str, data)
                self.assertNotIn(sys.executable, next_cmd)
                self.assertNotIn(sys.executable, out)
                self.assertNotIn(script_dir, next_cmd)
                self.assertNotIn(self.h.tmp.name, next_cmd)
                self.assertTrue(
                    next_cmd.startswith(NEXT_PREFIX), next_cmd)
                tokens = shlex.split(next_cmd)
                self.assertEqual(tokens[0], "python3", tokens)
                self.assertTrue(
                    tokens[1].endswith("/scripts/hao"), tokens)
                self.assertIn(
                    "${CLAUDE_SKILL_DIR:-<skill-dir>}", tokens[1], tokens)
                self.assertIn(sid, tokens, tokens)
                self.assertIn("--machine", tokens, tokens)
                mi = tokens.index("--machine")
                self.assertEqual(tokens[mi + 1], M, tokens)
                self.assertIn("--timeout", tokens, tokens)
                ti = tokens.index("--timeout")
                self.assertEqual(
                    tokens[ti + 1], "5" if name == "wait" else "1800",
                    tokens)
                rc_c, out_c, err_c = self.r3.run_side_safe(
                    "o", ["cancel", sid, "--json"],
                    extra_env={"HAO_STATE_DIR": t})
                self.assertEqual(rc_c, 0, (out_c, err_c))
                self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def _write_fake_tools(self, fakebin, agent_kind, lstart_agent,
                          lstart_shell):
        herdr_impl = os.path.join(fakebin, "herdr_impl.py")
        ps_impl = os.path.join(fakebin, "ps_impl.py")
        herdr_lines = [
            "import json, sys",
            "WORLD = " + repr(self.h.o_world_path),
            "AGENT_KIND = " + repr(agent_kind),
            "with open(WORLD, encoding='utf-8') as fh:",
            "    w = json.load(fh)",
            "args = sys.argv[1:]",
            "machine = None",
            "if len(args) >= 2 and args[0] == '--machine':",
            "    machine = args[1]",
            "    args = args[2:]",
            "a = args",
            "def emit(obj):",
            "    sys.stdout.write(json.dumps(obj))",
            "    sys.stdout.flush()",
            "    sys.exit(0)",
            "if a[:3] == ['machine', 'list', '--json']:",
            "    emit({'result': {'machines': w.get('profiles', [])}})",
            "if a[:2] == ['machine', 'status']:",
            "    emit({})",
            "if a[:2] == ['pane', 'get']:",
            "    table = w.get('panes') or {}",
            "    ent = table.get(machine or 'local') or "
            "table.get('local') or {}",
            "    pane = ent.get(a[2]) if len(a) > 2 else None",
            "    if pane is None:",
            "        sys.stderr.write('{\"error\":{\"code\":"
            "\"pane_not_found\"}}')",
            "        sys.exit(1)",
            "    emit({'result': {'pane': pane}})",
            "if a[:2] == ['agent', 'get']:",
            "    table = w.get('agents') or {}",
            "    ent = table.get(machine or 'local') or "
            "table.get('local') or {}",
            "    agent = ent.get(a[2]) if len(a) > 2 else None",
            "    if agent is None:",
            "        sys.stderr.write('{\"error\":{\"code\":"
            "\"agent_not_found\"}}')",
            "        sys.exit(1)",
            "    emit({'result': {'agent': agent}})",
            "if a[:2] == ['pane', 'process-info']:",
            "    pane = a[a.index('--pane') + 1] if '--pane' in a else None",
            "    proc = (w.get('processes') or {}).get(pane) or {}",
            "    info = {'pane_id': pane, "
            "'shell_pid': proc.get('shell_pid'),",
            "            'foreground_process_group_id': "
            "proc.get('agent_pid'),",
            "            'tty': '/dev/ttys999',",
            "            'foreground_processes': "
            "[{'pid': proc.get('agent_pid'),",
            "                                      'name': AGENT_KIND,",
            "                                      'comm': AGENT_KIND,",
            "                                      'argv': [AGENT_KIND]}]}",
            "    emit({'result': {'process_info': info}})",
            "emit({'result': {}})",
        ]
        with open(herdr_impl, "w", encoding="utf-8") as fh:
            fh.write("\n".join(herdr_lines) + "\n")
        ps_lines = [
            "import sys",
            "AGENT_KIND = " + repr(agent_kind),
            "AGENT_START = " + repr(lstart_agent),
            "SHELL_START = " + repr(lstart_shell),
            "args = sys.argv[1:]",
            "pid = None",
            "if '-p' in args:",
            "    try:",
            "        pid = int(args[args.index('-p') + 1])",
            "    except Exception:",
            "        pid = None",
            "if '-E' in args:",
            "    sys.stdout.write('python3\\n')",
            "    sys.exit(0)",
            "if '-ax' in args:",
            "    sys.stdout.write('4100 4101\\n')",
            "    sys.exit(0)",
            "if pid == 900:",
            "    ppid, comm, start = 1, 'herdr', "
            "'Mon Dec 25 00:00:01 2026'",
            "elif pid == 4100:",
            "    ppid, comm, start = 4101, AGENT_KIND, AGENT_START",
            "elif pid == 4101:",
            "    ppid, comm, start = 900, 'bash', SHELL_START",
            "else:",
            "    ppid, comm, start = 4100, 'python3', "
            "'Mon Dec 25 00:00:04 2026'",
            "sys.stdout.write('%d %d %s 00:10 %s\\n' % "
            "(pid, ppid, start, comm))",
            "sys.exit(0)",
        ]
        with open(ps_impl, "w", encoding="utf-8") as fh:
            fh.write("\n".join(ps_lines) + "\n")
        for name, impl in (("herdr", herdr_impl), ("ps", ps_impl)):
            path = os.path.join(fakebin, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexec " + shlex.quote(sys.executable)
                         + " -B " + shlex.quote(impl) + ' "$@"\n')
            os.chmod(path, 0o755)

    def test_next_command_runs_under_posix_shell_with_spaces_in_skill_and_tmp_paths(self):
        self.u.reset_round()
        sp_base = os.path.join(self.h.tmp.name, "tmp root with spaces")
        skill_dir = os.path.join(sp_base, "skill install with spaces")
        os.makedirs(skill_dir, mode=0o700, exist_ok=True)
        os.chmod(sp_base, 0o700)
        os.chmod(skill_dir, 0o700)
        real_scripts_dir = os.path.dirname(os.path.abspath(RP.HAO_PATH))
        real_skill_dir = os.path.dirname(real_scripts_dir)
        shutil.copytree(real_scripts_dir, os.path.join(skill_dir, "scripts"))
        shutil.copytree(
            os.path.join(real_skill_dir, "references"),
            os.path.join(skill_dir, "references"))
        agent_kind = self.h.o_world["agents"]["local"][RP.O_PANE]["agent"]
        lstart_agent = "Mon Dec 25 00:00:02 2026"
        lstart_shell = "Mon Dec 25 00:00:03 2026"
        proc_anchor = RP._proc(RP.O_PANE, 4100, lstart_agent)
        proc_anchor["shell_start"] = lstart_shell
        self.h.o_world.setdefault("processes", {})[RP.O_PANE] = proc_anchor
        self.h.save_worlds()
        fakebin = os.path.join(self.h.tmp.name, "r2-shell-fakebin")
        os.makedirs(fakebin, mode=0o700, exist_ok=True)
        os.chmod(fakebin, 0o700)
        self._write_fake_tools(
            fakebin, agent_kind, lstart_agent, lstart_shell)
        t = self.rf.state_dir("r2-shell")
        body = "shell spaces body"
        summary = "shell-spaces-summary-4e91"
        with self.u.prompt_failure(
                rc=255, out="",
                err="ssh: Connection closed by remote host",
                call_inner=True, match_machine=M):
            rc, out, err = self.run_ask_raw(
                t, body, extra=("--json",), machine=M)
        data = self.single_json_payload(out, err)
        self.assertNotEqual(rc, 0, (out, err))
        sid = self.assert_pending_fields(data)
        next_cmd = data.get("next")
        self.assertIsInstance(next_cmd, str, data)
        self.assertIn("${CLAUDE_SKILL_DIR", next_cmd)
        self.assertTrue(next_cmd.startswith(NEXT_PREFIX), next_cmd)
        rc_d, out_d, err_d = self.r3.done_r(sid, summary)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        env = dict(os.environ)
        for key, value in self.h.o_env.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        iso_home = os.path.join(self.h.tmp.name, "r2-sub-home")
        iso_tmp = os.path.join(self.h.tmp.name, "r2-sub-tmp")
        for path in (iso_home, iso_tmp):
            os.makedirs(path, mode=0o700, exist_ok=True)
            os.chmod(path, 0o700)
        env["HOME"] = iso_home
        env["TMPDIR"] = iso_tmp
        env["XDG_STATE_HOME"] = os.path.join(iso_home, "state")
        env["HAO_STATE_DIR"] = t
        env["CLAUDE_SKILL_DIR"] = skill_dir
        env["PATH"] = fakebin + os.pathsep + env.get("PATH", "")
        proc = subprocess.run(
            next_cmd, shell=True, executable="/bin/sh", env=env,
            capture_output=True, text=True, timeout=60)
        self.assertEqual(
            proc.returncode, 0,
            (proc.returncode, proc.stdout, proc.stderr))
        self.assertIn(summary, proc.stdout, (proc.stdout, proc.stderr))
        proc2 = subprocess.run(
            next_cmd, shell=True, executable="/bin/sh", env=env,
            capture_output=True, text=True, timeout=60)
        self.assertNotEqual(
            proc2.returncode, 0, (proc2.stdout, proc2.stderr))
        self.assertNotIn(summary, proc2.stdout)

    def test_success_next_also_uses_python3_skill_dir_reference(self):
        self.u.reset_round()
        t = self.rf.state_dir("r2-next-success")
        rc, out, err = self.r3.ask_o(
            machine=M, text="success next body",
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        data = self.r3.payload_of(out, err)
        sid = data.get("shortid")
        self.assertIsInstance(sid, str, data)
        next_cmd = data.get("next")
        self.assertIsInstance(next_cmd, str, data)
        self.assertNotIn(sys.executable, next_cmd)
        self.assertNotIn(sys.executable, out)
        self.assertTrue(next_cmd.startswith(NEXT_PREFIX), next_cmd)
        tokens = shlex.split(next_cmd)
        self.assertEqual(tokens[0], "python3", tokens)
        self.assertIn(sid, tokens, tokens)
        mi = tokens.index("--machine")
        self.assertEqual(tokens[mi + 1], M, tokens)
        rc_c, out_c, err_c = self.r3.run_side_safe(
            "o", ["cancel", sid, "--json"],
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertFalse(os.path.lexists(self.rf.occ_path()))

    # ---- Guards (pass at baseline RED) --------------------------------
    def test_guard_explicit_pane_not_found_still_rolls_back_and_retry_delivers_once(self):
        self.u.reset_round()
        t = self.rf.state_dir("r2-guard-explicit")
        body = "explicit guard body"
        summary = "explicit guard result"
        err_json = json.dumps({"error": {"code": "pane_not_found"}})
        with self.u.prompt_failure(
                rc=1, out="", err=err_json,
                call_inner=False, match_machine=M):
            rc, out, err = self.r3.ask_o(
                machine=M, text=body,
                extra_env={"HAO_STATE_DIR": t})
        self.assertNotEqual(rc, 0, (out, err))
        data = self.r3.payload_of(out, err)
        self.assertIsInstance(data, dict, (out, err))
        self.assertNotEqual(data.get("status"), "pending_verification", data)
        self.assertNotIn("shortid", data)
        files = self.u.o_files(t)
        self.assertEqual(len(files), 1, files)
        sid = files[0][:-5]
        rec = self.u.read_record(os.path.join(t, files[0]))
        self.assertEqual(rec.get("status"), "cancelled", rec)
        self.assertEqual(self.r3.prompt_count("o"), 0)
        self.assertFalse(os.path.lexists(self.rf.occ_path()))
        self.assertFalse(os.path.lexists(self.u.origin_locator(sid)))
        self.assertFalse(os.path.lexists(self.h.r_registry_path(sid)))
        rc_r, out_r, err_r = self.r3.ask_o(
            machine=M_LABEL, text=body,
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc_r, 0, (out_r, err_r))
        rdata = self.r3.payload_of(out_r, err_r)
        sid2 = rdata.get("shortid")
        self.assertIsInstance(sid2, str, rdata)
        self.assertNotEqual(sid2, sid)
        self.assertEqual(self.r3.prompt_count("o"), 1)
        rc_d, out_d, err_d = self.r3.done_r(sid2, summary)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.r3.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t},
                         summary=summary)
        self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_guard_normal_remote_happy_path_has_no_delivery_state(self):
        self.u.reset_round()
        t = self.rf.state_dir("r2-guard-happy")
        body = "guard happy body"
        summary = "guard happy summary"
        rc, out, err = self.r3.ask_o(
            machine=M_LABEL, text=body,
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        data = self.r3.payload_of(out, err)
        sid = data.get("shortid")
        self.assertIsInstance(sid, str, data)
        rec = self.u.read_record(os.path.join(t, sid + ".json"))
        self.assertEqual(rec.get("status"), "running")
        self.assertEqual(rec.get("delivery"), "sent")
        self.assertNotIn("delivery_state", rec)
        self.assertEqual(self.r3.prompt_count("o"), 1)
        rc_d, out_d, err_d = self.r3.done_r(sid, summary)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.u.claim_once(sid, t, summary, machine=M)
        rc_w2, out_w2, err_w2 = self.r3.wait_o(
            sid, machine=M, target=R_PANE, timeout=2,
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc_w2, 3, (out_w2, err_w2))
        self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_guard_shlex_quoted_dynamic_args_keep_metacharacters_single_tokens(self):
        tricky_pane = "w1:p1; touch /tmp/r2-injected-pane"
        tricky_sid = "c0ffee123456"
        tricky_timeout = "5; rm -rf /tmp/r2-injected-timeout"
        tricky_machine = "$(touch /tmp/r2-injected-machine)"
        cmd = (NEXT_PREFIX + shlex.quote(tricky_pane) + " "
               + shlex.quote(tricky_sid) + " --timeout "
               + shlex.quote(tricky_timeout) + " --machine "
               + shlex.quote(tricky_machine) + " --json")
        tokens = shlex.split(cmd)
        self.assertEqual(tokens[0], "python3", tokens)
        self.assertTrue(tokens[1].endswith("/scripts/hao"), tokens)
        self.assertIn(tricky_pane, tokens)
        self.assertIn(tricky_sid, tokens)
        self.assertIn(tricky_timeout, tokens)
        self.assertIn(tricky_machine, tokens)
        self.assertNotIn(";", tokens)
        self.assertFalse(any(t.startswith("touch ") for t in tokens), tokens)
        self.assertFalse(any(t.startswith("rm -rf") for t in tokens), tokens)


if __name__ == "__main__":
    unittest.main()
