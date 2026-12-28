"""Staged pull error codes, probing resistance, and origin code discrimination."""
import json
import os
from pathlib import Path
import time
import unittest

import test_remote_peer as RP
import test_task_pull as pull

STAGE_HINTS = {
    "E_PULL_BOUNDARY_MODE":
        "Cross-machine staging requires default boundary mode.",
    "E_PULL_DOMAIN_CONFIG":
        "Executor local pull configuration or trust domain is invalid.",
    "E_PULL_TARGET_BINDING":
        "Target pane is not allowed or domain binding mismatch.",
    "E_PULL_TASK_UNREGISTERED":
        "Task is not registered for this executor in this trust domain.",
    "E_PULL_TASK_STATE":
        "Task is not open for staging or has expired.",
    "E_PULL_CALLER_DRIFT":
        "Executor pane, session, or process generation changed.",
    "E_PULL_STDIN_TTY":
        "Summary stdin must be redirected from a private file, not a TTY.",
    "E_PULL_SUMMARY_REJECTED":
        "Summary failed shareable staging checks.",
}
REGISTER_UNSENT_HINT = (
    "Remote registration failed before dispatch; local seat released.")
CONFIRM_UNKNOWN_HINT = (
    "Remote task confirmation unavailable; check original task before retrying.")


class StagedCodesCase(unittest.TestCase):
    def setUp(self):
        self.spec = {
            "objective": "Reconcile synthetic rows",
            "constraints": ["Read only"],
            "scope": "A(1,1) B(2,1)",
            "deliverables": ["Differences"],
            "acceptance": ["All rows checked", "Net verified"],
        }
        self._reset_world()

    def _reset_world(self):
        self.f = RP.RemotePeerCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        pull.configure(self.f)

    def call(self, side, args, data=b"", expected=0):
        if isinstance(data, (dict, list)):
            data = json.dumps(data).encode()
        elif isinstance(data, str):
            data = data.encode()
        proc = pull.invoke(self.f, side, [*args, "--json"], data)
        self.assertEqual(proc.returncode, expected,
                         (args, proc.stdout, proc.stderr))
        lines = [ln for ln in proc.stdout.decode("utf-8").splitlines()
                 if ln.strip()]
        return json.loads(lines[-1]) if lines else {}

    def ask(self, expected=0):
        return self.call(
            "o", ["ask", RP.R_PANE, "--task", "--machine", RP.M],
            self.spec, expected=expected)

    def register(self):
        result = self.ask()
        self.assertIn("shortid", result)
        return result["shortid"]

    def run_done(self, sid, data=b"sample ok", *, json_mode=True, expected=None):
        argv = ["done", sid, "--summary-stdin", "--share-result"]
        if json_mode:
            argv.append("--json")
        if isinstance(data, str):
            data = data.encode()
        proc = pull.invoke(self.f, "r", argv, data)
        if expected is not None:
            self.assertEqual(proc.returncode, expected,
                             (proc.stdout, proc.stderr))
        return proc

    def stage_ok(self, sid, data=b"sample ok"):
        proc = self.run_done(sid, data, json_mode=True, expected=0)
        return json.loads(proc.stdout.decode("utf-8").strip().splitlines()[-1])

    def assert_done_code(self, proc, code, forbidden=()):
        self.assertEqual(proc.returncode, 11, proc.stderr)
        lines = proc.stderr.decode("utf-8").splitlines()
        self.assertEqual(len(lines), 2, lines)
        payload = json.loads(lines[0])
        hint = STAGE_HINTS.get(code) or STAGE_HINTS["E_PULL_SUMMARY_REJECTED"]
        self.assertEqual(payload, {
            "ok": False, "error": "policy_blocked", "exit": 11,
            "error_code": code, "hint": hint})
        self.assertEqual(lines[1], "hao done: policy_blocked (exit 11)")
        blob = proc.stdout.decode("utf-8") + proc.stderr.decode("utf-8")
        for value in forbidden:
            self.assertNotIn(value, blob)
        return payload

    def test_code_boundary_mode(self):
        sid = self.register()
        self.f.r_world["env"]["HAO_EGRESS_CONFIG"] = str(
            Path(self.f.tmp.name) / "missing-egress.json")
        self.f.save_worlds()
        proc = self.run_done(sid, b"body-boundary")
        self.assert_done_code(proc, "E_PULL_BOUNDARY_MODE",
                              (sid, RP.R_PANE, "body-boundary"))

    def test_code_domain_config(self):
        sid = self.register()
        cfg_path = Path(self.f.r_domain) / "herdr-pull.json"
        cfg_path.write_bytes(b"{broken")
        os.chmod(cfg_path, 0o600)
        proc = self.run_done(sid, b"body-config")
        self.assert_done_code(proc, "E_PULL_DOMAIN_CONFIG",
                              (sid, RP.R_PANE, "body-config"))

    def test_code_target_binding(self):
        sid = self.register()
        self.f.r_world["pane_override"] = RP.R_LOW
        self.f.save_worlds()
        proc = self.run_done(sid, b"body-target")
        self.assert_done_code(proc, "E_PULL_TARGET_BINDING",
                              (sid, RP.R_PANE, RP.R_LOW, "body-target"))
        self._reset_world()
        sid = self.register()
        path = Path(self.f.r_registry_path(sid))
        record = json.loads(path.read_text(encoding="utf-8"))
        record["domain_id"] = "f" * 32
        self.f.write_json_600(path, record)
        proc = self.run_done(sid, b"body-binding")
        self.assert_done_code(proc, "E_PULL_TARGET_BINDING",
                              (sid, RP.R_PANE, "body-binding"))

    def test_code_task_unregistered(self):
        self.register()
        proc = self.run_done("c00000000000", b"body-missing")
        self.assert_done_code(proc, "E_PULL_TASK_UNREGISTERED",
                              ("c00000000000", RP.R_PANE, "body-missing"))

    def test_missing_registry_dir_is_unregistered_after_whitelist(self):
        sid = "c00000000000"
        self.assertFalse(Path(self.f.r_receipts).exists())
        proc = self.run_done(sid, b"body-fresh")
        self.assert_done_code(proc, "E_PULL_TASK_UNREGISTERED",
                              (sid, RP.R_PANE, "body-fresh"))

    def test_missing_registry_dir_non_whitelisted_pane_is_target_binding(self):
        sid = "c00000000000"
        self.assertFalse(Path(self.f.r_receipts).exists())
        self.f.r_world["pane_override"] = RP.R_LOW
        self.f.save_worlds()
        proc = self.run_done(sid, b"body-fresh-pane")
        self.assert_done_code(proc, "E_PULL_TARGET_BINDING",
                              (sid, RP.R_PANE, RP.R_LOW, "body-fresh-pane"))

    def test_invalid_registry_dir_permissions_is_domain_config(self):
        path = Path(self.f.r_receipts)
        self.assertFalse(path.exists())
        path.mkdir(mode=0o755)
        os.chmod(path, 0o755)
        proc = self.run_done("c00000000000", b"body-perm")
        self.assert_done_code(proc, "E_PULL_DOMAIN_CONFIG",
                              ("c00000000000", RP.R_PANE, "body-perm"))

    def test_code_task_state(self):
        sid = self.register()
        self.assertEqual(self.stage_ok(sid)["status"], "ready")
        proc = self.run_done(sid, b"body-ready")
        self.assert_done_code(proc, "E_PULL_TASK_STATE",
                              (sid, RP.R_PANE, "body-ready"))
        self._reset_world()
        sid = self.register()
        path = Path(self.f.r_registry_path(sid))
        record = json.loads(path.read_text(encoding="utf-8"))
        record["expires_at"] = time.time() - 1
        self.f.write_json_600(path, record)
        proc = self.run_done(sid, b"body-expired")
        self.assert_done_code(proc, "E_PULL_TASK_STATE",
                              (sid, RP.R_PANE, "body-expired"))

    def test_code_caller_drift(self):
        sid = self.register()
        self.f.r_world["processes"][RP.R_PANE]["agent_start"] = "changed"
        self.f.save_worlds()
        proc = self.run_done(sid, b"body-drift")
        self.assert_done_code(proc, "E_PULL_CALLER_DRIFT",
                              (sid, RP.R_PANE, "body-drift"))

    def test_code_stdin_tty(self):
        sid = self.register()
        proc = pull.invoke(
            self.f, "r", ["@tty-done", sid, "--summary-stdin",
                          "--share-result"], b"body-tty")
        self.assert_done_code(proc, "E_PULL_STDIN_TTY",
                              (sid, RP.R_PANE, "body-tty"))

    def test_code_summary_rejected(self):
        sid = self.register()
        before = Path(self.f.r_registry_path(sid)).read_bytes()
        proc = self.run_done(sid, b"HAO_DONE body-summary")
        self.assert_done_code(proc, "E_PULL_SUMMARY_REJECTED",
                              (sid, RP.R_PANE, "body-summary"))
        self.assertEqual(Path(self.f.r_registry_path(sid)).read_bytes(), before)

    def test_output_shape_with_and_without_json_and_secret_preserved(self):
        sid = self.register()
        for json_mode in (False, True):
            with self.subTest(json_mode=json_mode):
                proc = self.run_done(
                    sid, b"HAO_DONE hidden-summary", json_mode=json_mode)
                self.assert_done_code(
                    proc, "E_PULL_SUMMARY_REJECTED",
                    (sid, RP.R_PANE, "hidden-summary"))
                self.assertEqual(proc.stdout, b"")
        secret = "sk-" + "a" * 24
        proc = self.run_done(sid, secret.encode())
        self.assert_done_code(proc, "E_SECRET_REF_ONLY",
                              (sid, RP.R_PANE, secret))

    def test_probe_resistance_non_whitelisted_and_other_whitelisted_pane(self):
        sid = self.register()
        missing = "c00000000000"
        self.f.r_world["pane_override"] = RP.R_LOW
        self.f.save_worlds()
        first = self.run_done(missing, b"probe-a")
        second = self.run_done(sid, b"probe-b")
        self.assert_done_code(first, "E_PULL_TARGET_BINDING",
                              (missing, sid, RP.R_PANE, "probe-a"))
        self.assertEqual((first.stdout, first.stderr),
                         (second.stdout, second.stderr))

        cfg_path = Path(self.f.r_domain) / "herdr-pull.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["origins"][RP.O_PEER]["targets"].append(RP.R_LOW)
        self.f.write_json_600(cfg_path, cfg)
        outputs = []
        outputs.append(self.run_done(sid, b"probe-registered"))
        self.f.r_world.pop("pane_override", None)
        self.f.save_worlds()
        self.assertEqual(self.stage_ok(sid)["status"], "ready")
        self.f.r_world["pane_override"] = RP.R_LOW
        self.f.save_worlds()
        outputs.append(self.run_done(sid, b"probe-ready"))
        path = Path(self.f.r_registry_path(sid))
        record = json.loads(path.read_text(encoding="utf-8"))
        record["expires_at"] = time.time() - 1
        self.f.write_json_600(path, record)
        outputs.append(self.run_done(sid, b"probe-expired"))
        for proc in outputs:
            self.assert_done_code(proc, "E_PULL_TASK_UNREGISTERED",
                                  (sid, RP.R_PANE, RP.R_LOW))
        self.assertEqual(len({(p.stdout, p.stderr) for p in outputs}), 1)

    def test_stage_codes_guard_and_secret_ref_only_not_overwritten(self):
        module = RP.hao._load_module("hao_pull", "pull.py")
        codes = getattr(module, "_STAGE_CODES", None)
        hints = getattr(module, "_STAGE_HINTS", None)
        self.assertIsInstance(codes, frozenset)
        self.assertIsInstance(hints, dict)
        if not isinstance(codes, frozenset) or not isinstance(hints, dict):
            return
        self.assertEqual(len(codes), 8)
        self.assertEqual(set(hints), set(codes))
        self.assertTrue(all(code.startswith("E_PULL_") for code in codes))
        boundary = RP.hao._boundary()
        self.assertTrue(codes.isdisjoint(boundary.ERROR_CODES))
        self.assertNotIn("E_CONTRACT_INVALID", codes)
        saved = RP.hao._POLICY_ERROR
        try:
            RP.hao._POLICY_ERROR = None
            rc = RP.hao._pull_error(
                module.PullError(11, "E_SECRET_REF_ONLY"))
            self.assertEqual(rc, 11)
            self.assertEqual((RP.hao._POLICY_ERROR or {}).get("error_code"),
                             "E_SECRET_REF_ONLY")
        finally:
            RP.hao._POLICY_ERROR = saved

    def test_origin_register_unsent_releases_seat(self):
        self.f.o_world["slow"] = {"op": "metadata", "delay": 5.5}
        self.f.save_worlds()
        proc = pull.invoke(
            self.f, "o", ["ask", RP.R_PANE, "--task", "--machine", RP.M,
                          "--json"], json.dumps(self.spec).encode())
        self.assertEqual(proc.returncode, 8, (proc.stdout, proc.stderr))
        payload = json.loads(
            proc.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(payload.get("error_code"), "E_PULL_REGISTER_UNSENT")
        self.assertEqual(payload.get("hint"), REGISTER_UNSENT_HINT)
        self.assertEqual(payload.get("error"), REGISTER_UNSENT_HINT)
        self.assertEqual(payload.get("exit"), 8)
        self.assertNotIn("summary", json.dumps(payload))
        occ = Path(self.f.o_domain) / "receipt-occupancy"
        self.assertEqual(list(occ.glob("*.json")) if occ.is_dir() else [], [])
        self.assertEqual(self.f.r_files(), [])
        records = [json.loads(Path(self.f.o_state, name).read_text(
            encoding="utf-8")) for name in self.f.o_task_files()]
        self.assertTrue(all(rec.get("status") != "running" for rec in records))
        log = Path(self.f.o_log)
        self.assertFalse(log.exists() and log.read_text(encoding="utf-8").strip())

    def test_origin_register_confirm_unknown_keeps_pending(self):
        self.f.o_world["fault"] = "lost"
        self.f.save_worlds()
        proc = pull.invoke(
            self.f, "o", ["ask", RP.R_PANE, "--task", "--machine", RP.M,
                          "--json"], json.dumps(self.spec).encode())
        self.assertEqual(proc.returncode, 8, (proc.stdout, proc.stderr))
        payload = json.loads(
            proc.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(payload.get("error_code"), "E_PULL_CONFIRM_UNKNOWN")
        self.assertEqual(payload.get("hint"), CONFIRM_UNKNOWN_HINT)
        self.assertEqual(payload.get("error"), CONFIRM_UNKNOWN_HINT)
        self.assertEqual(payload.get("exit"), 8)
        sid = payload.get("shortid")
        self.assertRegex(sid or "", r"^[0-9a-f]{12}$")
        self.assertEqual(payload.get("status"), "registration_unverified")
        rec = self.f.o_record(sid)
        self.assertEqual(rec.get("status"), "running")
        self.assertEqual(len(self.f.o_task_files()), 1)
        self.assertEqual(len([n for n in self.f.r_files()
                              if n.endswith(".json")]), 1)
        log = Path(self.f.o_log)
        self.assertFalse(log.exists() and log.read_text(
            encoding="utf-8").strip())
        self.f.o_world.pop("fault", None)
        self.f.save_worlds()
        retry = pull.invoke(
            self.f, "o", ["ask", RP.R_PANE, "--task", "--machine", RP.M,
                          "--json"], json.dumps(self.spec).encode())
        self.assertEqual(retry.returncode, 6, (retry.stdout, retry.stderr))
        self.assertEqual(len(self.f.o_task_files()), 1)
        self.assertFalse(log.exists() and log.read_text(
            encoding="utf-8").strip())

    def test_origin_cancel_and_wait_confirm_unknown_fields(self):
        sid = self.register()
        self.assertEqual(self.stage_ok(sid)["status"], "ready")
        self.f.o_world["fault"] = "lost"
        self.f.save_worlds()
        wait = pull.invoke(
            self.f, "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                          "--timeout", "5", "--json"], b"")
        self.assertEqual(wait.returncode, 8, (wait.stdout, wait.stderr))
        payload = json.loads(
            wait.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(payload.get("error_code"), "E_PULL_CONFIRM_UNKNOWN")
        self.assertEqual(payload.get("hint"), CONFIRM_UNKNOWN_HINT)
        self.assertEqual(payload.get("exit"), 8)
        self.f.o_world.pop("fault", None)
        self.f.save_worlds()
        recovered = self.call(
            "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                  "--timeout", "5"], b"", expected=0)
        self.assertEqual(recovered.get("summary"), "sample ok")
        sid = self.register()
        self.f.o_world["fault"] = "lost"
        self.f.save_worlds()
        cancel = pull.invoke(
            self.f, "o", ["cancel", sid, "--json"], b"")
        self.assertEqual(cancel.returncode, 8, (cancel.stdout, cancel.stderr))
        payload = json.loads(
            cancel.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(payload.get("error_code"), "E_PULL_CONFIRM_UNKNOWN")
        self.assertEqual(payload.get("hint"), CONFIRM_UNKNOWN_HINT)
        self.assertEqual(payload.get("exit"), 8)


if __name__ == "__main__":
    unittest.main()
