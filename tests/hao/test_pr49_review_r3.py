"""PR #49 G3 round-2 regressions: malformed versus unavailable machine list
on remote wait, and default-ledger tombstone occupancy cleanup/recovery."""
import contextlib
import json
import os
import select
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_pr49_review_fixes as RF

hao = RF.hao
M = RF.M
M_LABEL = RF.M_LABEL
R_PANE = RF.R_PANE
TARGET_LABEL = RF.TARGET_LABEL

M2 = "lab-id-2"
M2_LABEL = "lab-two"

_LOCK_HOLDER_SCRIPT = (
    "import fcntl, os, sys\n"
    "fd = os.open(sys.argv[1], os.O_RDWR)\n"
    "fcntl.flock(fd, fcntl.LOCK_EX)\n"
    "sys.stdout.write('L')\n"
    "sys.stdout.flush()\n"
    "sys.stdin.read()\n"
)


class PR49ReviewR3Case(unittest.TestCase):
    def setUp(self):
        self.rf = RF.PR49ReviewCase("runTest")
        self.rf.setUp()
        self.h = self.rf.h
        lock_root = os.path.join(self.h.tmp.name, "trust-lock")
        os.makedirs(lock_root, mode=0o700, exist_ok=True)
        os.chmod(lock_root, 0o700)
        self._lock_root_patch = mock.patch.object(
            hao, "_trust_lock_root", return_value=lock_root)
        self._lock_root_patch.start()

    def tearDown(self):
        try:
            self.rf.tearDown()
        finally:
            self._lock_root_patch.stop()
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False

    # ---- safe wrappers -------------------------------------------------
    def run_side_safe(self, which, argv, extra_env=None):
        try:
            return self.h.run_side(which, argv, extra_env)
        except Exception as exc:
            self.fail(f"{which} side raised {exc!r} for {argv!r}")

    def payload_of(self, out, err=""):
        return self.rf.payload_of(out, err)

    def error_code_of(self, out, err):
        return self.rf.error_code_of(out, err)

    def ask_o(self, machine=M, text="remote task body", target=R_PANE,
              extra=(), extra_env=None):
        argv = ["ask", target, text, "--machine", machine, *extra, "--json"]
        return self.run_side_safe("o", argv, extra_env)

    def dispatch_ok(self, machine=M, text="remote task body",
                    extra_env=None):
        rc, out, err = self.ask_o(machine=machine, text=text,
                                  extra_env=extra_env)
        self.assertEqual(rc, 0, (out, err))
        data = self.payload_of(out, err)
        self.assertIn("shortid", data)
        return data

    def done_r(self, sid, summary):
        return self.run_side_safe(
            "r", ["done", sid, "--summary", summary, "--json"])

    def wait_o(self, sid, machine=M, target=R_PANE, timeout=5,
               extra_env=None):
        argv = ["wait", target, "--token", sid, "--machine", machine,
                "--timeout", str(timeout), "--json"]
        return self.run_side_safe("o", argv, extra_env)

    def claim_ok(self, sid, machine=M, target=R_PANE, timeout=5,
                 extra_env=None, summary=None):
        rc, out, err = self.wait_o(sid, machine=machine, target=target,
                                   timeout=timeout, extra_env=extra_env)
        self.assertEqual(rc, 0, (out, err))
        data = self.payload_of(out, err)
        self.assertEqual(data.get("status"), "done", (out, err))
        if summary is not None:
            self.assertEqual(data.get("summary"), summary, (out, err))
        return data

    def prompt_count(self, which="o"):
        return self.rf.prompt_count(which)

    def ledger_mod(self):
        return hao._load_module("hao_ledger", "ledger.py")

    def read_json(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def write_json_600(self, path, data):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.chmod(path, 0o600)

    def ensure_occ_lock_file(self):
        path = self.rf.occ_lock_path()
        if not os.path.exists(path):
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            os.chmod(path, 0o600)
        return path

    @contextlib.contextmanager
    def isolated_default_tempdir(self):
        base = os.path.join(self.h.tmp.name, "default-tmp")
        os.makedirs(base, mode=0o700, exist_ok=True)
        os.chmod(base, 0o700)
        saved_xdg = os.environ.pop("XDG_RUNTIME_DIR", None)
        try:
            with mock.patch("tempfile.gettempdir", return_value=base):
                yield base
        finally:
            if saved_xdg is not None:
                os.environ["XDG_RUNTIME_DIR"] = saved_xdg

    def assert_default_state_binding(self, led, base_tmp):
        saved = os.environ.pop("HAO_STATE_DIR", None)
        try:
            default_t = led.default_state_dir_without_env()
            self.assertEqual(
                os.path.realpath(led.state_dir()),
                os.path.realpath(default_t))
            self.assertTrue(
                os.path.realpath(default_t).startswith(
                    os.path.realpath(base_tmp) + os.sep),
                default_t)
            return default_t
        finally:
            if saved is not None:
                os.environ["HAO_STATE_DIR"] = saved

    @contextlib.contextmanager
    def held_occupancy_lock_subprocess(self):
        lock_path = self.rf.occ_lock_path()
        proc = subprocess.Popen(
            [sys.executable, "-B", "-I", "-c",
             _LOCK_HOLDER_SCRIPT, lock_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        try:
            got = ""
            try:
                if select.select([proc.stdout], [], [], 10)[0]:
                    got = proc.stdout.read(1)
            except Exception:
                got = ""
            if got != "L":
                self.fail("occupancy lock holder subprocess did not start")
            yield proc
        finally:
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    # ================= Item 1: malformed vs unavailable list ===========
    def test_p1_disabled_target_with_malformed_unrelated_profile_refuses_id_and_display(self):
        variants = {
            "missing_enabled": lambda p: p.pop("enabled", None),
            "non_bool_enabled": lambda p: p.__setitem__("enabled", "yes"),
            "missing_id": lambda p: p.pop("id", None),
        }
        valid_profiles = [
            {"id": M, "label": M_LABEL, "enabled": True},
            {"id": M2, "label": M2_LABEL, "enabled": True},
        ]
        for name, mutate in variants.items():
            with self.subTest(variant=name):
                self.h.o_world["profiles"] = json.loads(
                    json.dumps(valid_profiles))
                data = self.dispatch_ok(
                    machine=M_LABEL, text=f"malformed {name}")
                sid = data["shortid"]
                body = f"body-{name}"
                rc, out, err = self.done_r(sid, body)
                self.assertEqual(rc, 0, (name, out, err))
                for prof in self.h.o_world["profiles"]:
                    if prof.get("id") == M:
                        prof["enabled"] = False
                    elif prof.get("id") == M2:
                        mutate(prof)
                rc_d, out_d, err_d = self.wait_o(
                    sid, machine=M_LABEL, timeout=1)
                self.assertEqual(rc_d, 11, (name, out_d, err_d))
                self.assertEqual(self.error_code_of(out_d, err_d),
                                 "E_ROUTE_DENIED", (name, out_d, err_d))
                self.assertNotIn(body, out_d + err_d)
                rc_i, out_i, err_i = self.wait_o(
                    sid, machine=M, timeout=1)
                self.assertEqual(
                    rc_i, 11,
                    (name, "id wait must fail closed on malformed list",
                     out_i, err_i))
                self.assertEqual(self.error_code_of(out_i, err_i),
                                 "E_ROUTE_DENIED", (name, out_i, err_i))
                self.assertNotIn(body, out_i + err_i)
                rec = self.h.o_record(sid)
                self.assertEqual(rec.get("status"), "done", name)
                self.assertEqual(rec.get("summary"), body, name)
                self.h.o_world["profiles"] = json.loads(
                    json.dumps(valid_profiles))
                self.claim_ok(sid, machine=M, summary=body)
                rc2, out2, err2 = self.wait_o(
                    sid, machine=M, timeout=1)
                self.assertNotEqual(rc2, 0, (name, out2, err2))

    def test_p1_removed_target_with_malformed_unrelated_profile_refuses_id(self):
        self.h.o_world["profiles"] = [
            {"id": M, "label": M_LABEL, "enabled": True},
            {"id": M2, "label": M2_LABEL, "enabled": True},
        ]
        data = self.dispatch_ok(
            machine=M_LABEL, text="removed malformed task")
        sid = data["shortid"]
        body = "removed malformed body"
        rc, out, err = self.done_r(sid, body)
        self.assertEqual(rc, 0, (out, err))
        self.h.o_world["profiles"] = [{"id": M2, "label": M2_LABEL}]
        for selector in (M_LABEL, M):
            rc, out, err = self.wait_o(sid, machine=selector, timeout=1)
            self.assertEqual(rc, 11, (selector, out, err))
            self.assertEqual(self.error_code_of(out, err),
                             "E_ROUTE_DENIED", (selector, out, err))
            self.assertNotIn(body, out + err)
            rec = self.h.o_record(sid)
            self.assertEqual(rec.get("status"), "done", selector)
            self.assertEqual(rec.get("summary"), body, selector)
        self.h.o_world["profiles"] = [
            {"id": M, "label": M_LABEL, "enabled": True},
            {"id": M2, "label": M2_LABEL, "enabled": True},
        ]
        self.claim_ok(sid, machine=M_LABEL, summary=body)

    def test_p1_backend_machine_list_nonzero_rc_keeps_legacy_id_fallback(self):
        data = self.dispatch_ok(machine=M, text="backend offline task")
        sid = data["shortid"]
        body = "legacy offline body"
        rc, out, err = self.done_r(sid, body)
        self.assertEqual(rc, 0, (out, err))
        orig_fake = self.h._fake

        def failing_list(which, args, machine=None):
            if list(args)[:2] == ["machine", "list"]:
                return 1, "", '{"error":{"code":"offline"}}'
            return orig_fake(which, args, machine)

        self.h._fake = failing_list
        try:
            rc, out, err = self.wait_o(sid, machine=M, timeout=5)
        finally:
            self.h._fake = orig_fake
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.payload_of(out, err).get("summary"), body)

    def test_p1_strict_profiles_valid_outputs_unchanged(self):
        calls = []
        payload = json.dumps({"result": {"machines": [
            {"id": M, "label": M_LABEL, "enabled": True},
            {"id": M2, "label": M2_LABEL, "enabled": False},
            {"id": "third", "label": 123, "enabled": True},
        ]}})

        def fake(args, machine=None):
            calls.append((list(args), machine))
            return 0, payload, ""

        with mock.patch.object(hao, "run_herdr", side_effect=fake):
            det, rc_det = hao._enabled_machine_profiles_strict(
                details=True)
            flat, rc_flat = hao._enabled_machine_profiles_strict(
                details=False)
        self.assertIsNone(rc_det)
        self.assertIsNone(rc_flat)
        self.assertEqual(det, [(M, M_LABEL), ("third", "")])
        self.assertEqual(flat, [M, "third"])
        self.assertEqual(len(calls), 2)
        for args, machine in calls:
            self.assertEqual(args, ["machine", "list", "--json"])
            self.assertIsNone(machine)

    def test_p1_strict_profiles_error_payloads_unchanged(self):
        cases = [
            (0, "", "", "herdr returned incomplete machine list"),
            (0, "not json", "",
             "herdr returned invalid JSON for machine list"),
            (0, json.dumps({"result": {}}), "",
             "herdr returned incomplete machine list"),
            (0, json.dumps({"machines": "bad"}), "",
             "herdr returned invalid JSON for machine list"),
            (0, json.dumps({"machines": ["x"]}), "",
             "herdr returned invalid machine list"),
            (0, json.dumps({"machines": [
                {"id": M, "enabled": "yes"}]}), "",
             "herdr returned incomplete machine list"),
            (0, json.dumps({"machines": [
                {"id": "", "enabled": True}]}), "",
             "herdr returned incomplete machine list"),
            (0, json.dumps({"machines": [
                {"id": M, "enabled": True},
                {"id": M, "enabled": True}]}), "",
             "herdr returned invalid machine list"),
        ]
        for rc_in, out, err_in, expected_msg in cases:
            with self.subTest(out=out):
                hao._ERROR_DETAIL = None
                with mock.patch.object(
                        hao, "run_herdr",
                        return_value=(rc_in, out, err_in)):
                    profiles, prc = hao._enabled_machine_profiles_strict(
                        details=True)
                self.assertIsNone(profiles)
                self.assertIsInstance(prc, int)
                self.assertNotEqual(prc, 0)
                self.assertEqual(hao._ERROR_DETAIL, expected_msg)
        hao._ERROR_DETAIL = None
        with mock.patch.object(
                hao, "run_herdr",
                return_value=(1, "", '{"error":{"code":"offline"}}')):
            profiles, prc = hao._enabled_machine_profiles_strict(
                details=True)
        self.assertIsNone(profiles)
        self.assertIsInstance(prc, int)
        self.assertNotEqual(prc, 0)

    def test_p1_parse_helper_matches_strict_profiles_outputs(self):
        helper = getattr(hao, "_parse_enabled_machine_profiles_out", None)
        self.assertTrue(
            callable(helper),
            "pure machine-list parser helper _parse_enabled_machine_profiles_out must exist")
        variants = [
            json.dumps({"result": {"machines": [
                {"id": M, "label": M_LABEL, "enabled": True},
                {"id": M2, "label": M2_LABEL, "enabled": False}]}}),
            json.dumps({"machines": [
                {"id": "a", "label": "A", "enabled": True}]}),
            json.dumps([]),
            "   ",
            "not json",
            json.dumps({"result": {}}),
            json.dumps({"machines": "not-list"}),
            json.dumps({"machines": ["x"]}),
            json.dumps({"machines": [{"id": "a", "enabled": "yes"}]}),
            json.dumps({"machines": [{"id": "", "enabled": True}]}),
            json.dumps({"machines": [
                {"id": "a", "enabled": True},
                {"id": "a", "enabled": True}]}),
        ]
        for out in variants:
            for details in (False, True):
                with self.subTest(out=out, details=details):
                    got = helper(out, details=details)
                    with mock.patch.object(
                            hao, "run_herdr",
                            return_value=(0, out, "")):
                        ref = hao._enabled_machine_profiles_strict(
                            details=details)
                    self.assertEqual(got, ref)

    # ================= Item 2: default-ledger tombstone occupancy ======
    def test_p2_default_t_claim_release_timeout_then_clean_all_recovers_redispatch(self):
        led = self.ledger_mod()
        with self.isolated_default_tempdir() as base_tmp:
            default_t = self.assert_default_state_binding(led, base_tmp)
            data = self.dispatch_ok(
                machine=M_LABEL, text="default ledger task",
                extra_env={"HAO_STATE_DIR": None})
            sid = data["shortid"]
            body = "default ledger result body"
            rec_path = os.path.join(default_t, sid + ".json")
            self.assertTrue(os.path.isfile(rec_path),
                            "task record must land in default task dir")
            occ = self.rf.occ_path()
            self.assertTrue(os.path.isfile(occ), "occupancy missing")
            entry = self.read_json(occ)
            self.assertEqual(entry.get("sid"), sid)
            self.assertEqual(entry.get("machine_id"), M)
            self.assertEqual(entry.get("target_pane"), R_PANE)
            self.assertEqual(
                os.path.realpath(entry.get("ledger_dir")),
                os.path.realpath(default_t))
            rc, out, err = self.done_r(sid, body)
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(self.prompt_count("o"), 1)
            with self.held_occupancy_lock_subprocess():
                rc, out, err = self.wait_o(
                    sid, machine=M, target=R_PANE, timeout=6,
                    extra_env={"HAO_STATE_DIR": None})
                self.assertEqual(rc, 0, (out, err))
                self.assertEqual(
                    self.payload_of(out, err).get("summary"), body)
                self.assertTrue(
                    os.path.lexists(occ),
                    "occupancy must remain after timed-out release")
                self.assertEqual(
                    self.read_json(rec_path).get("status"), "consumed")
            self.assertTrue(os.path.lexists(occ))
            rc, out, err = self.run_side_safe(
                "o", ["clean", "--all", "--json"],
                extra_env={"HAO_STATE_DIR": None})
            self.assertEqual(rc, 0, (out, err))
            self.assertFalse(os.path.lexists(rec_path),
                             "clean --all must remove consumed tombstone")
            self.assertFalse(
                os.path.lexists(occ),
                "clean --all must release task occupancy when lock is free")
            t2 = self.rf.state_dir("r3-o-t2-a")
            rc, out, err = self.ask_o(
                machine=M_LABEL, text="second task from another T",
                extra_env={"HAO_STATE_DIR": t2})
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(self.prompt_count("o"), 2)
            data2 = self.payload_of(out, err)
            sid2 = data2.get("shortid")
            self.assertTrue(isinstance(sid2, str) and sid2 != sid)
            rc, out, err = self.done_r(sid2, "second task body")
            self.assertEqual(rc, 0, (out, err))
            self.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t2},
                          summary="second task body")
            self.assertFalse(os.path.lexists(self.rf.occ_path()))

    def test_p2_default_t_clean_all_while_occ_lock_busy_keeps_evidence_then_self_heals(self):
        led = self.ledger_mod()
        with self.isolated_default_tempdir() as base_tmp:
            default_t = self.assert_default_state_binding(led, base_tmp)
            data = self.dispatch_ok(
                machine=M_LABEL, text="default busy-clean task",
                extra_env={"HAO_STATE_DIR": None})
            sid = data["shortid"]
            body = "busy clean result"
            rec_path = os.path.join(default_t, sid + ".json")
            occ = self.rf.occ_path()
            self.assertTrue(os.path.isfile(rec_path))
            rc, out, err = self.done_r(sid, body)
            self.assertEqual(rc, 0, (out, err))
            with self.held_occupancy_lock_subprocess():
                rc, out, err = self.wait_o(
                    sid, machine=M, target=R_PANE, timeout=6,
                    extra_env={"HAO_STATE_DIR": None})
                self.assertEqual(rc, 0, (out, err))
                self.assertTrue(os.path.lexists(occ))
            self.assertEqual(self.read_json(rec_path).get("status"),
                             "consumed")
            self.assertTrue(os.path.lexists(occ))
            with self.held_occupancy_lock_subprocess():
                rc, out, err = self.run_side_safe(
                    "o", ["clean", "--all", "--json"],
                    extra_env={"HAO_STATE_DIR": None})
                self.assertEqual(rc, 0, (out, err))
                self.assertTrue(
                    os.path.lexists(rec_path),
                    "cleanup must keep terminal evidence while occupancy release is busy")
                self.assertTrue(
                    os.path.lexists(occ),
                    "occupancy must stay while release is busy")
            t2 = self.rf.state_dir("r3-o-t2-b")
            rc, out, err = self.ask_o(
                machine=M_LABEL, text="self-heal task",
                extra_env={"HAO_STATE_DIR": t2})
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(self.prompt_count("o"), 2)
            data2 = self.payload_of(out, err)
            sid2 = data2.get("shortid")
            self.assertTrue(isinstance(sid2, str) and sid2 != sid)
            rc, out, err = self.done_r(sid2, "self-heal body")
            self.assertEqual(rc, 0, (out, err))
            self.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t2},
                          summary="self-heal body")
            rc, out, err = self.wait_o(
                sid, machine=M, target=R_PANE, timeout=1,
                extra_env={"HAO_STATE_DIR": None})
            self.assertNotEqual(rc, 0, (out, err))
            rc, out, err = self.run_side_safe(
                "o", ["clean", "--all", "--json"],
                extra_env={"HAO_STATE_DIR": None})
            self.assertEqual(rc, 0, (out, err))
            self.assertFalse(os.path.lexists(rec_path))
            self.assertFalse(os.path.lexists(occ))

    def test_p2_clean_all_releases_occupancy_even_for_tombstone_without_receipt_version(self):
        t = self.rf.state_dir("r3-o-tasks-c")
        sid = "a1b2c3d4e5f6"
        other_sid = "b2c3d4e5f6a1"
        occ_dir = self.rf.ensure_occ_dir()
        key = self.rf.occ_key(M, R_PANE)
        occ = os.path.join(occ_dir, "occ-" + key + ".json")
        other_pane = "w7:p1"
        other_key = self.rf.occ_key("other-machine-id", other_pane)
        other_occ = os.path.join(occ_dir, "occ-" + other_key + ".json")
        exp = time.time() + 300
        self.write_json_600(occ, {
            "version": 1, "key": key, "sid": sid,
            "machine_id": M, "target_pane": R_PANE,
            "expires_at": exp, "ledger_dir": t})
        self.write_json_600(other_occ, {
            "version": 1, "key": other_key, "sid": other_sid,
            "machine_id": "other-machine-id", "target_pane": other_pane,
            "expires_at": exp, "ledger_dir": t})
        other_raw = self.read_json(other_occ)
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "consumed",
            "record_kind": "trusted_peer",
            "machine": "stale-machine", "target": "w0:p0",
            "target_pane": "w0:p0",
            "updated": time.time() - 100})
        rc, out, err = self.run_side_safe(
            "o", ["clean", "--all", "--json"],
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.lexists(rec_path))
        self.assertFalse(
            os.path.lexists(occ),
            "occupancy must be released from occupancy-entry metadata")
        self.assertTrue(
            os.path.lexists(other_occ),
            "unrelated occupancy record must remain untouched")
        self.assertEqual(self.read_json(other_occ), other_raw)

    def test_p2_clean_all_busy_occupancy_keeps_only_occupied_tombstone(self):
        t = self.rf.state_dir("r3-o-tasks-busy")
        sid_a = "c3d4e5f6a1b2"
        sid_b = "d4e5f6a1b2c3"
        occ_dir = self.rf.ensure_occ_dir()
        key = self.rf.occ_key(M, R_PANE)
        occ = os.path.join(occ_dir, "occ-" + key + ".json")
        self.write_json_600(occ, {
            "version": 1, "key": key, "sid": sid_a,
            "machine_id": M, "target_pane": R_PANE,
            "expires_at": time.time() + 300, "ledger_dir": t})
        rec_a = os.path.join(t, sid_a + ".json")
        rec_b = os.path.join(t, sid_b + ".json")
        for rec_path, sid in ((rec_a, sid_a), (rec_b, sid_b)):
            self.write_json_600(rec_path, {
                "shortid": sid, "status": "consumed",
                "record_kind": "trusted_peer",
                "updated": time.time() - 100})
        lock_a = rec_a + ".lock"
        fd = os.open(lock_a, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        os.chmod(lock_a, 0o600)
        res_dir = os.path.join(t, sid_a)
        os.makedirs(res_dir, mode=0o700, exist_ok=True)
        os.chmod(res_dir, 0o700)
        self.ensure_occ_lock_file()
        with self.held_occupancy_lock_subprocess():
            rc, out, err = self.run_side_safe(
                "o", ["clean", "--all", "--json"],
                extra_env={"HAO_STATE_DIR": t})
            self.assertEqual(rc, 0, (out, err))
            self.assertTrue(
                os.path.lexists(rec_a),
                "occupied tombstone must be kept while release is busy")
            self.assertTrue(os.path.lexists(occ))
            self.assertTrue(os.path.lexists(lock_a),
                            "lock file kept with skipped tombstone")
            self.assertTrue(os.path.isdir(res_dir),
                            "result directory kept with skipped tombstone")
            self.assertFalse(
                os.path.lexists(rec_b),
                "unoccupied tombstone removed normally")
        rc, out, err = self.run_side_safe(
            "o", ["clean", "--all", "--json"],
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.lexists(rec_a))
        self.assertFalse(os.path.lexists(occ))
        self.assertFalse(os.path.lexists(lock_a))
        self.assertFalse(os.path.lexists(res_dir))

    def test_p2_clean_all_dry_run_leaves_occupancy_and_counts_unchanged(self):
        t = self.rf.state_dir("r3-o-tasks-dry")
        sid = "e5f6a1b2c3d4"
        occ_dir = self.rf.ensure_occ_dir()
        key = self.rf.occ_key(M, R_PANE)
        occ = os.path.join(occ_dir, "occ-" + key + ".json")
        self.write_json_600(occ, {
            "version": 1, "key": key, "sid": sid,
            "machine_id": M, "target_pane": R_PANE,
            "expires_at": time.time() + 300, "ledger_dir": t})
        with open(occ, "rb") as fh:
            before_occ = fh.read()
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "consumed",
            "record_kind": "trusted_peer",
            "updated": time.time() - 100})
        rc, out, err = self.run_side_safe(
            "o", ["clean", "--all", "--dry-run", "--json"],
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        data = self.payload_of(out, err)
        self.assertGreaterEqual(data.get("removed", 0), 1)
        self.assertTrue(os.path.lexists(rec_path))
        self.assertTrue(os.path.lexists(occ))
        with open(occ, "rb") as fh:
            self.assertEqual(fh.read(), before_occ)

    def test_p2_direct_acquire_default_t_without_task_record_still_busy_compatible(self):
        led = self.ledger_mod()
        with self.isolated_default_tempdir():
            saved_state = os.environ.pop("HAO_STATE_DIR", None)
            saved_trust = os.environ.get("HAO_TRUST_DIR")
            saved_domain = os.environ.get("HAO_TRUST_DOMAIN")
            try:
                os.environ["HAO_TRUST_DIR"] = self.h.o_root
                os.environ["HAO_TRUST_DOMAIN"] = "local"
                base = led.state_dir()
                os.makedirs(base, mode=0o700, exist_ok=True)
                os.chmod(base, 0o700)
                self.assertEqual(
                    os.path.realpath(base),
                    os.path.realpath(
                        led.default_state_dir_without_env()))
                sid_direct = "aa11bb22cc33"
                ok1, why1 = led.acquire_receipt_occupancy(
                    M, R_PANE, sid_direct, time.time() + 120)
                self.assertTrue(ok1, why1)
                self.assertFalse(os.path.exists(
                    os.path.join(base, sid_direct + ".json")))
                ok2, why2 = led.acquire_receipt_occupancy(
                    M, R_PANE, "dd44ee55ff66", time.time() + 120)
                self.assertFalse(ok2)
                self.assertEqual(why2, "busy")
            except Exception as exc:
                self.fail(f"direct acquire raised {exc!r}")
            finally:
                if saved_state is None:
                    os.environ.pop("HAO_STATE_DIR", None)
                else:
                    os.environ["HAO_STATE_DIR"] = saved_state
                if saved_trust is None:
                    os.environ.pop("HAO_TRUST_DIR", None)
                else:
                    os.environ["HAO_TRUST_DIR"] = saved_trust
                if saved_domain is None:
                    os.environ.pop("HAO_TRUST_DOMAIN", None)
                else:
                    os.environ["HAO_TRUST_DOMAIN"] = saved_domain

    def test_p2_late_release_old_sid_never_removes_new_occupancy(self):
        led = self.ledger_mod()
        t = self.rf.state_dir("r3-o-tasks-late")
        saved_state = os.environ.get("HAO_STATE_DIR")
        saved_trust = os.environ.get("HAO_TRUST_DIR")
        saved_domain = os.environ.get("HAO_TRUST_DOMAIN")
        try:
            os.environ["HAO_STATE_DIR"] = t
            os.environ["HAO_TRUST_DIR"] = self.h.o_root
            os.environ["HAO_TRUST_DOMAIN"] = "local"
            old_sid = "aa11bb22cc33"
            new_sid = "dd44ee55ff66"
            ok1, why1 = led.acquire_receipt_occupancy(
                M, R_PANE, old_sid, time.time() - 1.0)
            self.assertTrue(ok1, why1)
            ok2, why2 = led.acquire_receipt_occupancy(
                M, R_PANE, new_sid, time.time() + 120)
            self.assertTrue(ok2, why2)
            rel = led.release_receipt_occupancy(M, R_PANE, old_sid)
            self.assertFalse(rel)
            entry = self.read_json(self.rf.occ_path())
            self.assertEqual(entry.get("sid"), new_sid)
            rel2 = led.release_receipt_occupancy(M, R_PANE, new_sid)
            self.assertTrue(rel2)
            self.assertFalse(os.path.lexists(self.rf.occ_path()))
        except Exception as exc:
            self.fail(f"late release raised {exc!r}")
        finally:
            for key, value in (("HAO_STATE_DIR", saved_state),
                               ("HAO_TRUST_DIR", saved_trust),
                               ("HAO_TRUST_DOMAIN", saved_domain)):
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
