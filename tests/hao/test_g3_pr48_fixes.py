"""G3 closure regressions for issue #48 (domain seal, legacy freeze,
remote identity parity, bounded receipts, origin locators, task dirs,
and status diagnostics redaction)."""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import test_boundary_routing as R
import test_issue43_default_and_cross_tier as T43
import test_remote_peer as RP

hao = T43.hao
ledger_module = lambda: hao._load_module("hao_ledger", "ledger.py")  # noqa: E731

M = RP.M
O_PANE = RP.O_PANE
R_PANE = RP.R_PANE
TARGET_LABEL = RP.TARGET_LABEL
REASON_CODES = {
    "ready", "caller_required", "caller_unbound", "target_unbound",
    "session_changed", "revoked", "route_denied",
    "enhanced_contract_required", "mode_invalid",
    "remote_profile_unavailable", "receipt_not_paired",
    "domain_mismatch", "unverified", "width_too_narrow",
}


def _digest(salt, key, value):
    raw = (salt + "\0" + "hao-trust-binding" + "\0" + "v1" + "\0" + key
           + "\0session.value.id\0" + value)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _task_files(base):
    if not isinstance(base, str) or not os.path.isdir(base):
        return []
    return sorted(fn for fn in os.listdir(base)
                  if fn.endswith(".json"))


def _mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def _pid_gone(pid):
    deadline = time.time() + 2.0
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except OSError:
            return True
        time.sleep(0.02)
    return False


def _write_json_600(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.chmod(path, 0o600)


class G3LocalCase(T43.Issue43Case):
    def fresh_world(self, world=None):
        self.reset_state()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        w = world if world is not None else T43._world_three()
        w.seed_fixture = True
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            os.environ.pop("HERDR_PANE_ID", None)
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            R._seed_fixture_bindings(w)
        w.seed_fixture = False
        return w

    def manifest_path(self):
        return os.path.join(self.trust_dir(), ".domain")

    def binding_path(self):
        return os.path.join(self.trust_dir(), ".trust-bindings")

    def binding_table(self):
        return ledger_module().load_trust_bindings()

    def remove_binding(self, key):
        table = self.binding_table()
        del table["bindings"][key]
        ledger_module().write_trust_bindings(table)

    def json_payload(self, out, err=""):
        lines = [ln for ln in (out or "").strip().splitlines() if ln.strip()]
        if not lines:
            lines = [ln for ln in (err or "").strip().splitlines()
                     if ln.strip()]
        self.assertTrue(lines, (out, err))
        try:
            return json.loads(lines[-1])
        except Exception as exc:
            self.fail(f"no JSON payload: {exc!r}: out={out!r} err={err!r}")

    def status(self, world, target, caller="w1:p1", extra_env=None,
               extra_args=None, text=False):
        argv = ["status", target, "--show-trust"]
        if extra_args:
            argv.extend(extra_args)
        argv.append("--text" if text else "--json")
        env = {"HERDR_PANE_ID": caller, "HAO_EGRESS_CONFIG": None}
        if extra_env:
            env.update(extra_env)
        return self.run_world(world, argv, env=env)

    def rotate_domain_id(self, new_id):
        path = self.manifest_path()
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["domain_id"] = new_id
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    def _legacy_freeze(self, base):
        os.makedirs(base, mode=0o700, exist_ok=True)
        os.chmod(base, 0o700)
        path = os.path.join(base, ".boundary-egress")
        _write_json_600(path, {
            "config": {"schema_version": 1, "contract_id": "legacy",
                       "revision": 1,
                       "expires_at": "2099-12-22T00:00:00Z",
                       "allowed_recipients": ["birch"],
                       "release_tickets": [], "deny_terms": []},
            "tickets": {}, "slots": {}, "groups": {}, "threads": {},
            "scope_usage": {},
        })
        return path

    def _egress_state(self):
        return {
            "mode": "enhanced",
            "config": {
                "schema_version": 1, "revision": 1,
                "contract_id": "c-test-v1",
                "expires_at": "2099-12-22T00:00:00Z",
                "allowed_recipients": ["birch"], "deny_terms": [],
                "release_tickets": [],
            },
            "tickets": {}, "slots": {}, "groups": {}, "threads": {},
            "scope_usage": {},
        }


class TestDomainSeal(G3LocalCase):
    """Item 1: bind the binding table to the immutable domain manifest."""

    def test_domain_seal_rotation_refuses_status_say_ask_and_old_tasks(self):
        world = self.fresh_world()
        rc_a, out_a, err_a = self.run_env(
            world, ["ask", "w1:p3", "pre-rotation task", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0, (out_a, err_a))
        tasks_before = _task_files(self.state)
        self.assertEqual(len(tasks_before), 1)
        prompts_before = len(world.prompt_calls())
        self.rotate_domain_id("f" * 32)
        led = ledger_module()
        with self.assertRaises(led.TrustBindingError):
            led.load_trust_bindings()
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("caller_binding"), "invalid")
        comm = data.get("communication") or {}
        self.assertIs(comm.get("can_ask"), False)
        self.assertIs(comm.get("can_say"), False)
        self.assertEqual(comm.get("ask_reason"), "mode_invalid")
        self.assertEqual(comm.get("repair_side"), "domain")
        self.assertIn(comm.get("ask_reason"), REASON_CODES)
        rc_say, out_say, err_say = self.run_env(
            world, ["say", "w1:p3", "rotated note", "--json"], "w1:p1")
        self.assertEqual(rc_say, 11, (out_say, err_say))
        rc_ask, out_ask, err_ask = self.run_env(
            world, ["ask", "w1:p3", "rotated task", "--json"], "w1:p1")
        self.assertEqual(rc_ask, 11, (out_ask, err_ask))
        self.assertEqual(_task_files(self.state), tasks_before)
        self.assertEqual(len(world.prompt_calls()), prompts_before)
        with open(os.path.join(self.state, tasks_before[0]),
                  encoding="utf-8") as fh:
            old_rec = json.load(fh)
        token = old_rec.get("token")
        sid = old_rec.get("shortid")
        rc_done, out_done, err_done = self.run_env(
            world, ["done", token, "--summary", "late reply", "--json"],
            "w1:p3")
        self.assertEqual(rc_done, 11, (out_done, err_done))
        rc_wait, out_wait, err_wait = self.run_env(
            world, ["wait", "w1:p3", sid, "--timeout", "1", "--json"],
            "w1:p1")
        self.assertEqual(rc_wait, 11, (out_wait, err_wait))
        self.assertEqual(_task_files(self.state), tasks_before)

    def test_domain_manifest_mode_0644_fails_closed_then_recovers(self):
        world = self.fresh_world()
        led = ledger_module()
        os.chmod(self.manifest_path(), 0o644)
        try:
            with self.assertRaises(led.TrustBindingError):
                led.load_trust_bindings()
            with self.assertRaises(led.TrustBindingError):
                led.trust_domain_id()
            rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
            self.assertEqual(rc, 0, (out, err))
            data = self.json_payload(out, err)
            comm = data.get("communication") or {}
            self.assertIs(comm.get("can_ask"), False)
            self.assertEqual(comm.get("ask_reason"), "mode_invalid")
            self.assertEqual(comm.get("repair_side"), "domain")
            rc_say, out_say, err_say = self.run_env(
                world, ["say", "w1:p3", "bad mode note", "--json"], "w1:p1")
            self.assertEqual(rc_say, 11, (out_say, err_say))
            rc_ask, out_ask, err_ask = self.run_env(
                world, ["ask", "w1:p3", "bad mode task", "--json"], "w1:p1")
            self.assertEqual(rc_ask, 11, (out_ask, err_ask))
            self.assertEqual(_task_files(self.state), [])
            self.assertEqual(world.prompt_calls(), [])
        finally:
            os.chmod(self.manifest_path(), 0o600)
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("binding"), "active")
        self.assertEqual((data.get("communication") or {}).get("ask_reason"),
                         "ready")
        rc_say, out_say, err_say = self.run_env(
            world, ["say", "w1:p3", "recovered note", "--json"], "w1:p1")
        self.assertEqual(rc_say, 0, (out_say, err_say))
        rc_ask, out_ask, err_ask = self.run_env(
            world, ["ask", "w1:p3", "recovered task", "--json"], "w1:p1")
        self.assertEqual(rc_ask, 0, (out_ask, err_ask))
        self.assertEqual(len(_task_files(self.state)), 1)

    def test_swapped_bindings_and_symlink_manifest_rejected(self):
        world = self.fresh_world()
        led = ledger_module()
        with open(self.binding_path(), "rb") as fh:
            original_bytes = fh.read()
        original = json.loads(original_bytes.decode("utf-8"))
        new_salt = "b" * 64
        swapped = json.loads(json.dumps(original))
        swapped["salt"] = new_salt
        for key, rec in swapped["bindings"].items():
            pane = rec.get("pane_id")
            if not isinstance(pane, str):
                continue
            value = "sess-" + pane.replace(":", "_")
            rec["session"]["value"] = _digest(new_salt, key, value)
        other_root = os.path.join(self.tmp.name, "other-trust-root")
        other_domain = os.path.join(other_root, "local")
        os.makedirs(other_domain, mode=0o700, exist_ok=True)
        os.chmod(other_domain, 0o700)
        saved = {k: os.environ.get(k) for k in (
            "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN")}
        try:
            os.environ["HAO_TRUST_DIR"] = other_root
            os.environ["HAO_TRUST_DOMAIN"] = "local"
            led.write_trust_bindings(swapped)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        with open(os.path.join(other_domain, ".trust-bindings"), "rb") as fh:
            swapped_bytes = fh.read()
        with open(self.binding_path(), "wb") as fh:
            fh.write(swapped_bytes)
        os.chmod(self.binding_path(), 0o600)
        with self.assertRaises(led.TrustBindingError):
            led.load_trust_bindings()
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        comm = self.json_payload(out, err).get("communication") or {}
        self.assertIs(comm.get("can_ask"), False)
        rc_say, out_say, err_say = self.run_env(
            world, ["say", "w1:p3", "swapped note", "--json"], "w1:p1")
        self.assertEqual(rc_say, 11, (out_say, err_say))
        self.assertEqual(world.prompt_calls(), [])
        with open(self.binding_path(), "wb") as fh:
            fh.write(original_bytes)
        os.chmod(self.binding_path(), 0o600)
        target = os.path.join(self.trust_dir(), ".domain.real")
        os.replace(self.manifest_path(), target)
        os.symlink(target, self.manifest_path())
        try:
            with self.assertRaises(led.TrustBindingError):
                led.load_trust_bindings()
            rc_ask, out_ask, err_ask = self.run_env(
                world, ["ask", "w1:p3", "symlink manifest task", "--json"],
                "w1:p1")
            self.assertEqual(rc_ask, 11, (out_ask, err_ask))
            self.assertEqual(_task_files(self.state), [])
            self.assertEqual(world.prompt_calls(), [])
        finally:
            if os.path.islink(self.manifest_path()):
                os.unlink(self.manifest_path())
            if os.path.exists(target):
                os.replace(target, self.manifest_path())

    def test_new_controlled_tasks_require_hex_domain_id(self):
        world = self.fresh_world()
        rc, out, err = self.run_env(
            world, ["ask", "w1:p3", "sealed task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        files = _task_files(self.state)
        self.assertEqual(len(files), 1)
        with open(os.path.join(self.state, files[0]), encoding="utf-8") as fh:
            rec = json.load(fh)
        dom_id = rec.get("domain_id")
        self.assertRegex(dom_id or "", r"^[0-9a-f]{32}$")
        with open(self.manifest_path(), encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(dom_id, manifest.get("domain_id"))
        os.unlink(self.manifest_path())
        prompts_before = len(world.prompt_calls())
        rc2, out2, err2 = self.run_env(
            world, ["ask", "w1:p4", "missing manifest task", "--json"],
            "w1:p1")
        self.assertEqual(rc2, 11, (out2, err2))
        self.assertEqual(len(_task_files(self.state)), 1)
        self.assertEqual(len(world.prompt_calls()), prompts_before)


class TestLegacyFreeze(G3LocalCase):
    """Item 2: persistent domain latch across task directories."""

    def test_legacy_freeze_latch_blocks_default_across_task_dirs(self):
        world = self.fresh_world()
        t1 = os.path.join(self.tmp.name, "t1", "hao", "tasks")
        t2 = os.path.join(self.tmp.name, "t2", "hao", "tasks")
        os.makedirs(t2, mode=0o700, exist_ok=True)
        os.chmod(t2, 0o700)
        legacy_path = self._legacy_freeze(t1)
        latch = os.path.join(self.trust_dir(), ".legacy-freeze-review")
        self.assertFalse(os.path.lexists(
            os.path.join(self.trust_dir(), ".boundary-egress")))
        self.assertFalse(os.path.lexists(latch))
        rc, out, err = self.run_env(
            world, ["say", "w1:p3", "legacy note", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t1})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(world.prompt_calls(), [])
        self.assertTrue(os.path.isfile(latch),
                        "write entry point must persist the domain latch")
        self.assertEqual(_mode(latch), 0o600)
        with mock.patch.dict(os.environ, {
                "HAO_STATE_DIR": t2, "HAO_TRUST_DIR": self.trust_root,
                "HAO_TRUST_DOMAIN": "local"}):
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            os.environ.pop("HERDR_PANE_ID", None)
            self.assertEqual(hao._boundary_mode_state()[0], "invalid")
        rc2, out2, err2 = self.run_env(
            world, ["say", "w1:p3", "t2 note", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 11, (out2, err2))
        rc3, out3, err3 = self.run_env(
            world, ["ask", "w1:p3", "t2 task", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc3, 11, (out3, err3))
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(_task_files(t2), [])
        os.unlink(legacy_path)
        with mock.patch.dict(os.environ, {
                "HAO_STATE_DIR": t1, "HAO_TRUST_DIR": self.trust_root,
                "HAO_TRUST_DOMAIN": "local"}):
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            os.environ.pop("HERDR_PANE_ID", None)
            self.assertEqual(hao._boundary_mode_state()[0], "invalid")
        rc4, out4, err4 = self.run_env(
            world, ["say", "w1:p3", "t1 note after removal", "--json"],
            "w1:p1", extra_env={"HAO_STATE_DIR": t1})
        self.assertEqual(rc4, 11, (out4, err4))
        rc5, out5, err5 = self.run_env(
            world, ["ask", "w1:p3", "t1 task after removal", "--json"],
            "w1:p1", extra_env={"HAO_STATE_DIR": t1})
        self.assertEqual(rc5, 11, (out5, err5))
        self.assertEqual(_task_files(t1), [])
        self.assertEqual(world.prompt_calls(), [])

    def test_legacy_freeze_in_default_state_dir_invalid_and_latch_on_write(self):
        world = self.fresh_world()
        fake_tmp = os.path.join(self.tmp.name, "fake-temp-root")
        os.makedirs(fake_tmp, mode=0o700, exist_ok=True)
        os.chmod(fake_tmp, 0o700)
        default_t = os.path.join(fake_tmp, f"hao-{os.getuid()}", "tasks")
        self._legacy_freeze(default_t)
        cur = os.path.join(self.tmp.name, "cur-tasks")
        os.makedirs(cur, mode=0o700, exist_ok=True)
        os.chmod(cur, 0o700)
        latch = os.path.join(self.trust_dir(), ".legacy-freeze-review")
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            with mock.patch.dict(os.environ, {
                    "HAO_STATE_DIR": cur, "HAO_TRUST_DIR": self.trust_root,
                    "HAO_TRUST_DOMAIN": "local"}):
                os.environ.pop("HAO_EGRESS_CONFIG", None)
                os.environ.pop("HERDR_PANE_ID", None)
                mode, _data = hao._boundary_mode_state()
        self.assertEqual(mode, "invalid")
        self.assertFalse(os.path.lexists(latch),
                         "read-only probe must not latch")
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            rc, out, err = self.run_env(
                world, ["ask", "w1:p3", "default legacy task", "--json"],
                "w1:p1", extra_env={"HAO_STATE_DIR": cur})
        self.assertEqual(rc, 11, (out, err))
        self.assertTrue(os.path.isfile(latch))
        self.assertEqual(_task_files(cur), [])
        self.assertEqual(world.prompt_calls(), [])
        egress = os.path.join(self.trust_dir(), ".boundary-egress")
        _write_json_600(egress, self._egress_state())
        try:
            with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
                with mock.patch.dict(os.environ, {
                        "HAO_STATE_DIR": cur,
                        "HAO_TRUST_DIR": self.trust_root,
                        "HAO_TRUST_DOMAIN": "local"}):
                    os.environ.pop("HAO_EGRESS_CONFIG", None)
                    os.environ.pop("HERDR_PANE_ID", None)
                    mode2, _data2 = hao._boundary_mode_state()
            self.assertEqual(mode2, "enhanced")
        finally:
            os.unlink(egress)

    def test_read_only_mode_probe_never_latches_or_locks(self):
        world = self.fresh_world()
        t1 = os.path.join(self.tmp.name, "ro-t1")
        self._legacy_freeze(t1)
        before = sorted(os.listdir(self.trust_dir()))
        with mock.patch.dict(os.environ, {
                "HAO_STATE_DIR": t1, "HAO_TRUST_DIR": self.trust_root,
                "HAO_TRUST_DOMAIN": "local"}):
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            os.environ.pop("HERDR_PANE_ID", None)
            mode, _data = hao._boundary_mode_state()
        self.assertEqual(mode, "invalid")
        self.assertEqual(sorted(os.listdir(self.trust_dir())), before)
        self.assertNotIn(".legacy-freeze-review",
                         os.listdir(self.trust_dir()))
        self.assertNotIn(".boundary.lock", os.listdir(self.trust_dir()))


@contextlib.contextmanager
def _trust_scope(root, domain="local"):
    keys = ("HAO_TRUST_DIR", "HAO_TRUST_DOMAIN", "HAO_STATE_DIR",
            "HAO_EGRESS_CONFIG", "HERDR_PANE_ID")
    saved = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["HAO_TRUST_DIR"] = root
        os.environ["HAO_TRUST_DOMAIN"] = domain
        for k in ("HAO_STATE_DIR", "HAO_EGRESS_CONFIG", "HERDR_PANE_ID"):
            os.environ.pop(k, None)
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


RESP_SERVER = r'''
import json, sys
mode = sys.argv[1]
line = sys.stdin.readline()
try:
    req = json.loads(line)
except Exception:
    req = {}
rid = req.get("req_id") or ""
base = {"version": 1, "type": "receipt_response", "req_id": rid}
def emit(extra):
    obj = dict(base)
    obj.update(extra)
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()
if mode == "submit_committed_str_false":
    emit({"ok": True, "committed": "false"})
elif mode == "submit_committed_int1":
    emit({"ok": True, "committed": 1})
elif mode == "submit_both":
    emit({"ok": True, "committed": True, "already": True})
elif mode == "submit_extra":
    emit({"ok": True, "committed": True, "extra": 1})
elif mode == "submit_missing":
    emit({"ok": True})
elif mode == "submit_committed_false":
    emit({"ok": True, "committed": False})
elif mode == "submit_already_false":
    emit({"ok": True, "already": False})
elif mode == "ok_string":
    emit({"ok": "yes", "committed": True})
elif mode == "ok_int":
    emit({"ok": 1, "committed": True})
elif mode == "error_bad_code":
    emit({"ok": False, "error_code": "E_NOT_REAL", "exit": 11})
elif mode == "error_bad_exit":
    emit({"ok": False, "error_code": "E_ROUTE_DENIED", "exit": 2})
elif mode == "error_extra":
    emit({"ok": False, "error_code": "E_ROUTE_DENIED", "exit": 11,
          "extra": 1})
elif mode == "error_valid":
    emit({"ok": False, "error_code": "E_ROUTE_DENIED", "exit": 11})
elif mode == "submit_valid_committed":
    emit({"ok": True, "committed": True})
elif mode == "submit_valid_already":
    emit({"ok": True, "already": True})
elif mode == "verify_valid_false":
    emit({"ok": True, "still_same": False})
elif mode == "verify_valid_true":
    emit({"ok": True, "still_same": True})
elif mode == "verify_int":
    emit({"ok": True, "still_same": 1})
elif mode == "close_valid":
    emit({"ok": True})
elif mode == "close_extra":
    emit({"ok": True, "extra": 1})
elif mode == "prepare_valid":
    emit({"ok": True,
          "target_process": {"agent_pid": 1, "agent_start": "s"},
          "target_session_digest": "a" * 64, "target_terminal_id": None,
          "target_label": "hao-raven-analyst-#trusted",
          "target_name": "raven", "target_agent_name": "raven"})
elif mode == "prepare_missing_agent_name":
    emit({"ok": True,
          "target_process": {"agent_pid": 1, "agent_start": "s"},
          "target_session_digest": "a" * 64, "target_terminal_id": None,
          "target_label": "hao-raven-analyst-#trusted",
          "target_name": "raven"})
else:
    emit({"ok": True, "committed": True})
'''

FLOOD_STDOUT = r'''
import os, sys, time
with open(sys.argv[1], "w") as fh:
    fh.write(str(os.getpid()))
try:
    sys.stdout.buffer.write(b"A" * (8 * 1024 * 1024))
    sys.stdout.buffer.flush()
except Exception:
    pass
time.sleep(30)
'''

FLOOD_STDERR = r'''
import os, sys, time
with open(sys.argv[1], "w") as fh:
    fh.write(str(os.getpid()))
try:
    sys.stderr.buffer.write(b"B" * (5 * 1024 * 1024))
    sys.stderr.buffer.flush()
except Exception:
    pass
time.sleep(30)
'''


class TestReceiptHardening(unittest.TestCase):
    """Items 1/6/7 helper-level strictness and bounded streaming."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.rcpt = hao._load_module("hao_receipt", "receipt.py")
        self.server = os.path.join(self.tmp.name, "resp_server.py")
        with open(self.server, "w", encoding="utf-8") as fh:
            fh.write(RESP_SERVER)

    def tearDown(self):
        self.tmp.cleanup()

    def payload_for(self, op):
        if op == "submit":
            return {"peer": RP.CHANNEL, "origin_peer": RP.O_PEER,
                    "op": "submit", "sid": "c" * 12, "ref": "a" * 32,
                    "summary": "ok"}
        if op == "prepare":
            return {"peer": RP.CHANNEL, "origin_peer": RP.O_PEER,
                    "op": "prepare", "sid": "c" * 12, "ref": "a" * 32,
                    "expires_in": 60, "card_id": "card-1234567890ab",
                    "target_pane": R_PANE, "target_label": TARGET_LABEL,
                    "target_name": "raven",
                    "expected_session_digest": "a" * 64,
                    "expected_terminal_id": None}
        return {"peer": RP.CHANNEL, "op": op, "sid": "c" * 12,
                "ref": "a" * 32}

    def call_mode(self, op, mode, timeout_s=2.0):
        cmd = [sys.executable, self.server, mode]
        return self.rcpt.rpc_call(cmd, self.payload_for(op),
                                  timeout_s=timeout_s)

    def test_rpc_call_strict_response_schema_rejects_bad_shapes(self):
        bad = [
            ("submit", "submit_committed_str_false"),
            ("submit", "submit_committed_int1"),
            ("submit", "submit_both"),
            ("submit", "submit_extra"),
            ("submit", "submit_missing"),
            ("submit", "submit_committed_false"),
            ("submit", "submit_already_false"),
            ("submit", "ok_string"),
            ("submit", "ok_int"),
            ("submit", "error_bad_code"),
            ("submit", "error_bad_exit"),
            ("submit", "error_extra"),
            ("verify_target", "verify_int"),
            ("close", "close_extra"),
            ("prepare", "prepare_missing_agent_name"),
        ]
        for op, mode in bad:
            with self.subTest(op=op, mode=mode):
                with self.assertRaises(self.rcpt.ReceiptError):
                    self.call_mode(op, mode)

    def test_rpc_call_accepts_exact_valid_shapes(self):
        cases = [
            ("submit", "submit_valid_committed", "committed"),
            ("submit", "submit_valid_already", "already"),
            ("verify_target", "verify_valid_false", "still_same"),
            ("verify_target", "verify_valid_true", "still_same"),
            ("close", "close_valid", None),
            ("prepare", "prepare_valid", "target_agent_name"),
            ("submit", "error_valid", "error_code"),
        ]
        for op, mode, key in cases:
            with self.subTest(op=op, mode=mode):
                resp = self.call_mode(op, mode)
                self.assertIsInstance(resp, dict)
                self.assertEqual(resp.get("version"), 1)
                self.assertEqual(resp.get("type"), "receipt_response")
                self.assertIn("ok", resp)
                if key is not None:
                    self.assertIn(key, resp)
        resp = self.call_mode("verify_target", "verify_valid_false")
        self.assertIs(resp.get("still_same"), False)
        resp = self.call_mode("submit", "error_valid")
        self.assertIs(resp.get("ok"), False)
        self.assertEqual(resp.get("error_code"), "E_ROUTE_DENIED")
        self.assertEqual(resp.get("exit"), 11)

    def test_rpc_call_bounded_stdout_and_stderr_kills_child_quickly(self):
        for name, script_text in (("stdout", FLOOD_STDOUT),
                                  ("stderr", FLOOD_STDERR)):
            with self.subTest(stream=name):
                script = os.path.join(self.tmp.name, name + ".py")
                with open(script, "w", encoding="utf-8") as fh:
                    fh.write(script_text)
                pidfile = os.path.join(self.tmp.name, name + ".pid")
                cmd = [sys.executable, script, pidfile]
                start = time.time()
                with self.assertRaises(self.rcpt.ReceiptError):
                    self.rcpt.rpc_call(cmd, self.payload_for("close"),
                                       timeout_s=8.0)
                elapsed = time.time() - start
                self.assertLess(elapsed, 4.0,
                                f"{name} flood took {elapsed:.2f}s")
                self.assertTrue(os.path.isfile(pidfile))
                with open(pidfile, encoding="utf-8") as fh:
                    pid = int(fh.read().strip())
                self.assertTrue(_pid_gone(pid),
                                f"{name} child survived kill/reap")

    def test_origin_locator_helper_roundtrip_modes_and_expiry(self):
        led = ledger_module()
        fn_w = getattr(led, "write_origin_locator", None)
        fn_r = getattr(led, "read_origin_locator", None)
        fn_d = getattr(led, "remove_origin_locator", None)
        self.assertTrue(all(callable(f) for f in (fn_w, fn_r, fn_d)),
                        "origin locator helpers missing")
        if not all(callable(f) for f in (fn_w, fn_r, fn_d)):
            return
        root = os.path.join(self.tmp.name, "loc-trust")
        task_dir = os.path.join(self.tmp.name, "loc-tasks")
        os.makedirs(task_dir, mode=0o700)
        os.chmod(task_dir, 0o700)
        sid = "c" * 12
        with _trust_scope(root):
            with self.assertRaises(led.TrustBindingError):
                fn_w(sid, "relative/path", time.time() + 60)
            fn_w(sid, task_dir, time.time() + 60)
            origin_dir = os.path.join(root, "local", "receipt-origins")
            path = os.path.join(origin_dir, sid + ".json")
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(_mode(origin_dir), 0o700)
            self.assertEqual(_mode(path), 0o600)
            entry = fn_r(sid)
            self.assertIsInstance(entry, dict)
            self.assertEqual(set(entry),
                             {"version", "sid", "ledger_dir", "expires_at"})
            self.assertEqual(entry.get("ledger_dir"),
                             os.path.realpath(task_dir))
            self.assertEqual(entry.get("sid"), sid)
            fn_w(sid, task_dir, time.time() + 60)
            self.assertEqual(fn_r(sid).get("ledger_dir"),
                             os.path.realpath(task_dir))
            os.chmod(path, 0o644)
            self.assertIsNone(fn_r(sid))
            os.chmod(path, 0o600)
            fn_w(sid, task_dir, time.time() - 1)
            self.assertIsNone(fn_r(sid))
            self.assertFalse(os.path.exists(path),
                             "expired locator must be cleaned")
            fn_w(sid, task_dir, time.time() + 60)
            fn_d(sid)
            self.assertIsNone(fn_r(sid))
            fn_d(sid)


class G3RemoteCase(unittest.TestCase):
    """Remote receipt harness with a sealed domain manifest."""

    setUp = RP.RemotePeerCase.setUp
    tearDown = RP.RemotePeerCase.tearDown

    def _seed_trust(self):
        def write_domain(domain_dir, domain_id):
            with open(os.path.join(domain_dir, ".domain"), "w",
                      encoding="utf-8") as fh:
                json.dump({"version": 1, "domain_id": domain_id,
                           "name": "local"}, fh)
            os.chmod(os.path.join(domain_dir, ".domain"), 0o600)

        write_domain(self.o_domain, RP.O_DOMAIN_ID)
        write_domain(self.r_domain, RP.R_DOMAIN_ID)
        salt = RP.SALT
        okey = "local|" + O_PANE
        tkey = "machine:" + M + "|" + R_PANE
        table = {
            "schema_version": 1, "salt": salt,
            "bindings": {
                okey: {
                    "grant_id": RP.O_CALLER_GRANT, "machine": "local",
                    "pane_id": O_PANE, "name": "cedar",
                    "role": "techlead", "agent_kind": "claude",
                    "anchor_kind": "session",
                    "session": {
                        "agent": "claude", "kind": "id",
                        "source": "herdr:agent",
                        "value": _digest(salt, okey, "sess-o-caller"),
                    },
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z",
                },
                tkey: {
                    "grant_id": RP.O_TARGET_GRANT,
                    "machine": "machine:" + M,
                    "pane_id": R_PANE, "name": "raven",
                    "role": "analyst", "agent_kind": "claude",
                    "anchor_kind": "session",
                    "session": {
                        "agent": "claude", "kind": "id",
                        "source": "herdr:agent",
                        "value": _digest(salt, tkey, "sess-r-target"),
                    },
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z",
                },
            },
        }
        led = RP.hao._load_module("hao_ledger", "ledger.py")
        saved = {k: os.environ.get(k) for k in RP.ENV_KEYS}
        try:
            os.environ["HAO_TRUST_DIR"] = self.o_root
            os.environ["HAO_TRUST_DOMAIN"] = "local"
            led.write_trust_bindings(table)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def o_ledger(self):
        return RP.hao._load_module("hao_ledger", "ledger.py")

    def _egress_state(self):
        return {
            "mode": "enhanced",
            "config": {
                "schema_version": 1, "revision": 1,
                "contract_id": "c-test-v1",
                "expires_at": "2099-12-22T00:00:00Z",
                "allowed_recipients": ["birch"], "deny_terms": [],
                "release_tickets": [],
            },
            "tickets": {}, "slots": {}, "groups": {}, "threads": {},
            "scope_usage": {},
        }

    def origin_locator_path(self, sid):
        return os.path.join(self.o_domain, "receipt-origins", sid + ".json")

    def run_o(self, argv, fake=None, extra_env=None):
        env = dict(self.o_env)
        if extra_env:
            env.update(extra_env)
        saved = {k: os.environ.get(k) for k in RP.ENV_KEYS}
        for k in RP.ENV_KEYS:
            v = env.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        out, err = io.StringIO(), io.StringIO()
        fn = fake or (lambda args, machine=None: self._fake(
            "o", args, machine))
        try:
            with mock.patch.object(RP.hao, "run_herdr", side_effect=fn), \
                    mock.patch.object(
                        RP.hao, "_caller_process_binding",
                        side_effect=lambda pane, kind=None: self._proc_for(
                            "o", pane, kind)), \
                    mock.patch.object(
                        RP.hao, "_target_process_binding",
                        side_effect=lambda pane, kind=None: self._proc_for(
                            "o", pane, kind)):
                try:
                    with contextlib.redirect_stdout(out), \
                            contextlib.redirect_stderr(err):
                        rc = RP.hao.main(argv)
                except SystemExit as exc:
                    rc = exc.code
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            RP.hao._ERROR_DETAIL = None
            RP.hao._POLICY_ERROR = None
            RP.hao._JSON_OUTPUT = False
            RP.hao._JSON_HANDLED = False
            RP.hao._LEDGER_WARNED = False
            RP.hao._WAIT_DIAG = None
            RP.hao._WAIT_MISSING_DONE = False
        return rc, out.getvalue(), err.getvalue()

    def remote_status(self, extra_env=None):
        rc, out, err = self.run_o(
            ["status", R_PANE, "--machine", M, "--show-trust", "--json"],
            extra_env=extra_env)
        self.assertEqual(rc, 0, (out, err))
        return self.last_json(out, err)

    def set_target_terminal(self, value):
        for world, key in ((self.o_world, M), (self.r_world, "local")):
            pane = world["panes"][key][R_PANE]
            agent = world["agents"][key][R_PANE]
            if value is None:
                pane.pop("terminal_id", None)
                agent.pop("terminal_id", None)
            else:
                pane["terminal_id"] = value
                agent["terminal_id"] = value
        self.save_worlds()

    def set_target_session(self, value, which="both"):
        if which in ("o", "both"):
            for tbl in (self.o_world["panes"][M][R_PANE],
                        self.o_world["agents"][M][R_PANE]):
                tbl["agent_session"] = dict(tbl["agent_session"],
                                            value=value)
        if which in ("r", "both"):
            for tbl in (self.r_world["panes"]["local"][R_PANE],
                        self.r_world["agents"]["local"][R_PANE]):
                tbl["agent_session"] = dict(tbl["agent_session"],
                                            value=value)
        self.save_worlds()

    def set_target_agent_name(self, value, which="r"):
        if which in ("o", "both"):
            self.o_world["agents"][M][R_PANE]["name"] = value
        if which in ("r", "both"):
            self.r_world["agents"]["local"][R_PANE]["name"] = value
        self.save_worlds()

    def set_target_status(self, value, which="r"):
        if which in ("o", "both"):
            self.o_world["agents"][M][R_PANE]["agent_status"] = value
        if which in ("r", "both"):
            self.r_world["agents"]["local"][R_PANE]["agent_status"] = value
        self.save_worlds()


for _n in (
        "save_worlds", "write_pairings", "_fake", "_proc_for",
        "side_env", "receipt_mod", "last_json", "o_record_path",
        "o_record", "r_registry_path", "r_files", "o_task_files",
        "r_task_files", "dispatch", "r_done", "o_wait", "run_side",
        "write_json_600", "marker_script", "_o_world", "_r_world",
        "_lookup", "build_valid_done"):
    setattr(G3RemoteCase, _n, getattr(RP.RemotePeerCase, _n))
del _n


class TestRemoteIdentityAndReceipts(G3RemoteCase):
    """Items 3, 4, 5, 6, 7 remote cross-machine behavior."""

    def test_post_prepare_session_drift_refuses_zero_side_effects(self):
        rcpt = self.receipt_mod()
        real_call = rcpt.rpc_call
        state = {"drift": True, "prepares": 0}

        def hooked(command, payload, timeout_s=None):
            if timeout_s is None:
                resp = real_call(command, payload)
            else:
                resp = real_call(command, payload, timeout_s=timeout_s)
            if isinstance(payload, dict) and payload.get("op") == "prepare":
                state["prepares"] += 1
                if state["drift"]:
                    self.set_target_session("sess-drifted-after-prepare",
                                            which="o")
            return resp

        with mock.patch.object(rcpt, "rpc_call", side_effect=hooked):
            rc, out, err = self.run_o(
                ["ask", R_PANE, "drift task", "--machine", M, "--json"])
        self.assertEqual(state["prepares"], 1)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_TRUST_BINDING")
        self.assertEqual(self.o_task_files(), [])
        self.assertEqual(self.r_files(), [])
        self.assertFalse(os.path.exists(self.o_log))
        self.o_world = self._o_world()
        self.save_worlds()
        state["drift"] = False
        with mock.patch.object(rcpt, "rpc_call", side_effect=hooked):
            rc2, out2, err2 = self.run_o(
                ["ask", R_PANE, "no drift task", "--machine", M, "--json"])
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(len(self.o_task_files()), 1)
        self.assertEqual(len(self.r_files()), 1)

    def test_post_prepare_status_and_name_drift_refuses(self):
        rcpt = self.receipt_mod()
        real_call = rcpt.rpc_call
        state = {"prepares": 0}

        def hooked(command, payload, timeout_s=None):
            if timeout_s is None:
                resp = real_call(command, payload)
            else:
                resp = real_call(command, payload, timeout_s=timeout_s)
            if isinstance(payload, dict) and payload.get("op") == "prepare":
                state["prepares"] += 1
                self.o_world["agents"][M][R_PANE]["agent_status"] = "unknown"
            return resp

        with mock.patch.object(rcpt, "rpc_call", side_effect=hooked):
            rc, out, err = self.run_o(
                ["ask", R_PANE, "status drift task", "--machine", M,
                 "--json"])
        self.assertEqual(state["prepares"], 1)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_TRUST_BINDING")
        self.assertEqual(self.o_task_files(), [])
        self.assertEqual(self.r_files(), [])
        self.assertFalse(os.path.exists(self.o_log))

    def test_shared_strict_live_identity_helper_rejects_none_and_drift(self):
        fn = getattr(hao, "_receipt_target_live_check", None)
        fetch = getattr(hao, "_receipt_fetch_target_live", None)
        self.assertTrue(callable(fn) and callable(fetch),
                        "shared receipt live check helper missing")
        if not (callable(fn) and callable(fetch)):
            return
        pobj = RP._pane(R_PANE, TARGET_LABEL, "w9", "term-r-target",
                        "sess-r-target")
        ag = RP._agent(R_PANE, "raven", "w9", "term-r-target",
                       "sess-r-target")
        digest = RP._session_digest("sess-r-target")
        kw = dict(expected_label=TARGET_LABEL, expected_agent_name="raven",
                  expected_session_digest=digest,
                  expected_terminal_id="term-r-target")
        self.assertIs(fn(pobj, ag, **kw), True)
        ag2 = dict(ag, name="changed")
        self.assertIs(fn(pobj, ag2, **kw), False)
        ag3 = dict(ag, agent_status="unknown")
        self.assertIs(fn(pobj, ag3, **kw), False)
        ag4 = dict(ag, agent_status="exited")
        self.assertIs(fn(pobj, ag4, **kw), False)
        self.assertIs(fn(pobj, ag, **dict(
            kw, expected_session_digest="0" * 64)), False)
        p_no_term = dict(pobj)
        a_no_term = dict(ag)
        p_no_term.pop("terminal_id", None)
        a_no_term.pop("terminal_id", None)
        self.assertIs(fn(p_no_term, a_no_term, **dict(
            kw, expected_terminal_id=None)), True)
        self.assertIs(fn(p_no_term, a_no_term, **kw), False)
        p_new = dict(p_no_term, terminal_id="term-new")
        a_new = dict(a_no_term, terminal_id="term-new")
        self.assertIs(fn(p_new, a_new, **dict(
            kw, expected_terminal_id=None)), False)
        self.assertIs(fn(pobj, ag, **dict(
            kw, expected_label="hao-raven-analyst")), False)
        self.assertIs(fn(pobj, ag, **dict(
            kw, expected_agent_name="other")), False)

    def test_r_done_rejects_unknown_target_status_then_recovers(self):
        data = self.dispatch()
        sid = data["shortid"]
        self.set_target_status("unknown", which="r")
        try:
            rc, out, err = self.r_done(sid, "Unknown status conclusion.")
            self.assertEqual(rc, 11, (out, err))
            rec = self.o_record(sid)
            self.assertEqual(rec.get("status"), "running")
            self.assertIsNone(rec.get("summary"))
        finally:
            self.set_target_status("idle", which="r")
        rc, out, err = self.r_done(sid, "Recovered status conclusion.")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "done")
        self.assertEqual(self.o_record(sid).get("summary"),
                         "Recovered status conclusion.")

    def test_wait_rejects_real_agent_name_change_then_recovers(self):
        data = self.dispatch()
        sid = data["shortid"]
        summary = "Name drift conclusion."
        rc, out, err = self.r_done(sid, summary)
        self.assertEqual(rc, 0, (out, err))
        self.set_target_agent_name("changed-name", which="r")
        try:
            rc, out, err = self.o_wait(sid, timeout=5)
            self.assertEqual(rc, 11, (out, err))
            self.assertNotIn(summary, out + err)
            rec = self.o_record(sid)
            self.assertEqual(rec.get("status"), "done")
            self.assertEqual(rec.get("summary"), summary)
        finally:
            self.set_target_agent_name("raven", which="r")
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"), summary)
        self.assertEqual(self.o_record(sid).get("status"), "consumed")

    def test_wait_terminal_none_to_value_and_reverse_then_recovers(self):
        self.set_target_terminal(None)
        data = self.dispatch()
        sid = data["shortid"]
        rec0 = self.o_record(sid)
        self.assertIsNone(rec0.get("target_terminal_id"))
        rc, out, err = self.r_done(sid, "No terminal conclusion.")
        self.assertEqual(rc, 0, (out, err))
        self.set_target_terminal("term-new")
        try:
            rc, out, err = self.o_wait(sid, timeout=5)
            self.assertEqual(rc, 11, (out, err))
            self.assertNotIn("No terminal conclusion.", out + err)
            self.assertEqual(self.o_record(sid).get("status"), "done")
        finally:
            self.set_target_terminal(None)
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"),
                         "No terminal conclusion.")
        self.assertEqual(self.o_record(sid).get("status"), "consumed")
        self.set_target_terminal("term-r-target")
        data2 = self.dispatch(text="terminal reverse task")
        sid2 = data2["shortid"]
        rc, out, err = self.r_done(sid2, "Terminal reverse conclusion.")
        self.assertEqual(rc, 0, (out, err))
        self.set_target_terminal(None)
        try:
            rc, out, err = self.o_wait(sid2, timeout=5)
            self.assertEqual(rc, 11, (out, err))
            self.assertNotIn("Terminal reverse conclusion.", out + err)
            self.assertEqual(self.o_record(sid2).get("status"), "done")
        finally:
            self.set_target_terminal("term-r-target")
        rc, out, err = self.o_wait(sid2, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"),
                         "Terminal reverse conclusion.")
        self.assertEqual(self.o_record(sid2).get("status"), "consumed")

    def test_submit_rejects_unknown_target_status_on_origin_view(self):
        data = self.dispatch()
        sid = data["shortid"]
        self.set_target_status("unknown", which="o")
        try:
            rc, out, err = self.r_done(sid, "Origin metadata drift.")
            self.assertEqual(rc, 11, (out, err))
            rec = self.o_record(sid)
            self.assertEqual(rec.get("status"), "running")
            self.assertIsNone(rec.get("summary"))
        finally:
            self.set_target_status("idle", which="o")
        rc, out, err = self.r_done(sid, "Origin recovered.")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "done")

    def test_remote_async_ask_response_has_no_token_and_next_shortid(self):
        rc, out, err = self.run_o(
            ["ask", R_PANE, "token free task", "--machine", M, "--json"])
        self.assertEqual(rc, 0, (out, err))
        data = self.last_json(out, err)
        sid = data["shortid"]
        rec = self.o_record(sid)
        ctoken = rec.get("token")
        ref = rec.get("receipt_ref")
        self.assertTrue(isinstance(ctoken, str)
                        and ctoken.startswith("hao-" + sid))
        self.assertNotIn("token", data)
        self.assertNotIn(ctoken, out)
        self.assertNotIn(ctoken, err)
        self.assertNotIn(ctoken, json.dumps(data))
        self.assertNotIn("receipt_ref", data)
        nxt = data.get("next") or ""
        self.assertIn(sid, nxt)
        self.assertNotIn(ctoken, nxt)
        self.assertNotIn("HAO_STATE_DIR", nxt)
        with open(self.o_log, encoding="utf-8") as fh:
            prompts = [json.loads(ln) for ln in fh if ln.strip()]
        self.assertEqual(len(prompts), 1)
        prompt = prompts[0].get("prompt", "")
        self.assertNotIn(ctoken, prompt)
        self.assertNotIn(ref, prompt)

    def test_remote_inline_wait_result_and_consumed_tombstone_no_token(self):
        rcpt = self.receipt_mod()
        errors = []
        tokens = []

        def submit_worker():
            try:
                sid = ref = ctoken = None
                for _ in range(100):
                    for fn in self.o_task_files():
                        with open(os.path.join(self.o_state, fn),
                                  encoding="utf-8") as fh:
                            rec = json.load(fh)
                        sid = rec.get("shortid")
                        ref = rec.get("receipt_ref")
                        ctoken = rec.get("token")
                        if sid and ref:
                            break
                    if sid and ref:
                        break
                    time.sleep(0.05)
                if not sid or not ref:
                    errors.append("no O record appeared")
                    return
                if ctoken:
                    tokens.append(ctoken)
                route = self.r_pairings_cfg["origins"][RP.O_PEER]
                resp = rcpt.rpc_call(
                    route["command"],
                    {"peer": route["peer"], "origin_peer": RP.R_PEER,
                     "op": "submit", "sid": sid, "ref": ref,
                     "summary": "Inline clean conclusion."},
                    timeout_s=5.0)
                if not resp.get("ok") or not (
                        resp.get("committed") or resp.get("already")):
                    errors.append(f"bad submit response: {resp!r}")
            except Exception as exc:
                errors.append(repr(exc))

        thread = __import__("threading").Thread(
            target=submit_worker, daemon=True)
        thread.start()
        rc, out, err = self.run_o(
            ["ask", R_PANE, "inline clean task", "--machine", M,
             "--wait", "--timeout", "8", "--json"])
        thread.join(15)
        self.assertEqual(errors, [])
        self.assertEqual(rc, 0, (out, err))
        data = self.last_json(out, err)
        self.assertEqual(data.get("status"), "done")
        self.assertEqual(data.get("summary"), "Inline clean conclusion.")
        sid = self.o_task_files()[0][:-5]
        self.assertTrue(tokens and tokens[0].startswith("hao-" + sid))
        ctoken = tokens[0]
        self.assertNotIn("token", data)
        self.assertNotIn("token", json.dumps(data))
        self.assertNotIn(ctoken, json.dumps(data))
        self.assertNotIn(ctoken, out)
        self.assertNotIn(ctoken, err)
        self.assertNotIn("receipt_ref", data)
        tomb = self.o_record(sid)
        self.assertEqual(tomb.get("status"), "consumed")
        self.assertNotIn("receipt_ref", tomb)
        self.assertNotIn("token", tomb)
        self.assertNotIn("summary", tomb)
        rc_res, out_res, err_res = self.run_o(["result", sid, "--json"])
        self.assertNotEqual(rc_res, 0, (out_res, err_res))

    def test_committed_string_false_refuses_r_done_keeps_registry(self):
        bad_server = os.path.join(self.tmp.name, "bad_commit.py")
        with open(bad_server, "w", encoding="utf-8") as fh:
            fh.write(
                "import json, sys\n"
                "req = json.loads(sys.stdin.readline())\n"
                "sys.stdout.write(json.dumps({"
                "'version':1,'type':'receipt_response',"
                "'req_id':req.get('req_id'),'ok':True,"
                "'committed':'false'}) + '\\n')\n"
                "sys.stdout.flush()\n")
        data = self.dispatch()
        sid = data["shortid"]
        saved_cmd = list(self.r_pairings_cfg["origins"][RP.O_PEER]["command"])
        self.r_pairings_cfg["origins"][RP.O_PEER]["command"] = [
            sys.executable, bad_server]
        self.write_pairings("r", self.r_pairings_cfg)
        try:
            rc, out, err = self.r_done(sid, "String false conclusion.")
            self.assertNotEqual(rc, 0, (out, err))
            with open(self.r_registry_path(sid), encoding="utf-8") as fh:
                reg = json.load(fh)
            self.assertEqual(reg.get("status"), "registered")
            o_rec = self.o_record(sid)
            self.assertEqual(o_rec.get("status"), "running")
            self.assertIsNone(o_rec.get("summary"))
        finally:
            self.r_pairings_cfg["origins"][RP.O_PEER]["command"] = saved_cmd
            self.write_pairings("r", self.r_pairings_cfg)

    def test_chinese_summary_lost_ack_idempotent_recovery(self):
        data = self.dispatch()
        sid = data["shortid"]
        summary = '中文结论：包含 # 井号与 "引号"\n第二行结束'
        route = self.r_pairings_cfg["origins"][RP.O_PEER]
        real_cmd = list(route["command"])
        self.r_pairings_cfg["origins"][RP.O_PEER]["command"] = [
            sys.executable, self.proxy_path, "exit"] + real_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        rc, out, err = self.r_done(sid, summary)
        self.assertNotEqual(rc, 0, (out, err))
        o_done = self.o_record(sid)
        self.assertEqual(o_done.get("status"), "done")
        self.assertEqual(o_done.get("summary"), summary)
        self.r_pairings_cfg["origins"][RP.O_PEER]["command"] = real_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        rc, out, err = self.r_done(sid, summary)
        self.assertEqual(rc, 0, (out, err))
        o_after = self.o_record(sid)
        self.assertEqual(o_after.get("summary"), summary)
        self.assertEqual(o_after.get("done_at"), o_done.get("done_at"))
        self.assertEqual(o_after.get("status"), "done")
        with open(self.r_registry_path(sid), encoding="utf-8") as fh:
            reg = json.load(fh)
        self.assertEqual(reg.get("status"), "submitted")
        reg["status"] = "registered"
        self.write_json_600(self.r_registry_path(sid), reg)
        rc, out, err = self.r_done(sid, "另一个不同结论")
        self.assertNotEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("summary"), summary)
        self.assertEqual(self.o_record(sid).get("done_at"),
                         o_done.get("done_at"))
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"), summary)
        self.assertEqual(self.o_record(sid).get("status"), "consumed")

    def test_non_default_task_dir_origin_locator_lost_ack_and_cleanup(self):
        led = self.o_ledger()
        t2 = os.path.join(self.tmp.name, "o-t2-tasks")
        os.makedirs(t2, mode=0o700, exist_ok=True)
        os.chmod(t2, 0o700)
        rc, out, err = self.run_o(
            ["ask", R_PANE, "custom dir task", "--machine", M, "--json"],
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc, 0, (out, err))
        data = self.last_json(out, err)
        sid = data["shortid"]
        locator = self.origin_locator_path(sid)
        self.assertTrue(os.path.isfile(locator),
                        "durable D origin locator missing after ask")
        entry = None
        if callable(getattr(led, "read_origin_locator", None)):
            with _trust_scope(self.o_root):
                entry = led.read_origin_locator(sid)
        self.assertIsInstance(entry, dict)
        self.assertEqual(entry.get("ledger_dir"), os.path.realpath(t2))
        self.assertFalse(os.path.exists(os.path.join(
            self.o_state, sid + ".json")))
        self.assertTrue(os.path.isfile(os.path.join(t2, sid + ".json")))
        route = self.r_pairings_cfg["origins"][RP.O_PEER]
        real_cmd = list(route["command"])
        self.r_pairings_cfg["origins"][RP.O_PEER]["command"] = [
            sys.executable, self.proxy_path, "exit"] + real_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        summary = "目录任务结论。"
        rc, out, err = self.r_done(sid, summary)
        self.assertNotEqual(rc, 0, (out, err))
        with open(os.path.join(t2, sid + ".json"), encoding="utf-8") as fh:
            rec_t2 = json.load(fh)
        done_at = rec_t2.get("done_at")
        self.assertEqual(rec_t2.get("status"), "done")
        self.assertEqual(rec_t2.get("summary"), summary)
        self.assertFalse(os.path.exists(os.path.join(
            self.o_state, sid + ".json")))
        loc_ptr = getattr(led, "_loc_pointer_path", lambda _s: None)(sid)
        if isinstance(loc_ptr, str):
            self.assertFalse(os.path.exists(loc_ptr),
                             "default .loc pointer must be cleaned on done")
        self.assertTrue(os.path.isfile(locator),
                        "origin locator must stay until claim/cancel/expiry")
        self.r_pairings_cfg["origins"][RP.O_PEER]["command"] = real_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        rc, out, err = self.r_done(sid, summary)
        self.assertEqual(rc, 0, (out, err))
        with open(os.path.join(t2, sid + ".json"), encoding="utf-8") as fh:
            rec_after = json.load(fh)
        self.assertEqual(rec_after.get("done_at"), done_at)
        self.assertEqual(rec_after.get("summary"), summary)
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"), summary)
        self.assertEqual(self.o_record_from(t2, sid).get("status"),
                         "consumed")
        self.assertFalse(os.path.exists(locator),
                         "origin locator must be removed after wait claim")
        self.assertEqual(self.r_files(), [])
        rc2, out2, err2 = self.o_wait(sid, timeout=2)
        self.assertEqual(rc2, 3, (out2, err2))

    def o_record_from(self, base, sid):
        with open(os.path.join(base, sid + ".json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_origin_locator_removed_on_prompt_failure_and_cancel(self):
        self.o_world["prompt_rc"] = 1
        self.save_worlds()
        rc, out, err = self.run_o(
            ["ask", R_PANE, "failing prompt task", "--machine", M,
             "--json"])
        self.assertEqual(rc, 8, (out, err))
        files = self.o_task_files()
        self.assertEqual(len(files), 1)
        sid_fail = files[0][:-5]
        self.assertEqual(self.o_record(sid_fail).get("status"), "cancelled")
        self.assertFalse(os.path.exists(self.origin_locator_path(sid_fail)))
        self.assertEqual(self.r_files(), [])
        self.o_world["prompt_rc"] = 0
        self.save_worlds()
        data = self.dispatch(text="cancel locator task")
        sid = data["shortid"]
        locator = self.origin_locator_path(sid)
        self.assertTrue(os.path.isfile(locator))
        rc_c, out_c, err_c = self.run_o(["cancel", sid, "--json"])
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertEqual(self.o_record(sid).get("status"), "cancelled")
        self.assertFalse(os.path.exists(locator))


class TestRemoteDiagnosticsAndTaskDirs(G3RemoteCase):
    """Items 8 and 9 remote task dirs and width diagnostics."""

    def test_missing_task_dir_created_0700_for_paired_remote_ask_and_say(self):
        parent = os.path.join(self.tmp.name, "fresh-parent")
        os.makedirs(parent, mode=0o700, exist_ok=True)
        os.chmod(parent, 0o700)
        saved = json.loads(json.dumps(self.o_pairings_cfg))
        self.o_pairings_cfg["remotes"] = {}
        self.write_pairings("o", self.o_pairings_cfg)
        try:
            t_unpaired = os.path.join(parent, "brand-new-unpaired")
            rc_u, out_u, err_u = self.run_o(
                ["ask", R_PANE, "unpaired new dir", "--machine", M,
                 "--json"], extra_env={"HAO_STATE_DIR": t_unpaired})
            self.assertEqual(rc_u, 11, (out_u, err_u))
            self.assertEqual(self.last_json(out_u, err_u).get("error_code"),
                             "E_CHANNEL_DENIED")
            self.assertFalse(os.path.exists(t_unpaired))
            self.assertEqual(self.r_files(), [])
            self.assertFalse(os.path.exists(self.o_log))
        finally:
            self.o_pairings_cfg = saved
            self.write_pairings("o", self.o_pairings_cfg)
        t_ask = os.path.join(parent, "brand-new-ask")
        self.assertFalse(os.path.exists(t_ask))
        rc, out, err = self.run_o(
            ["ask", R_PANE, "new dir remote task", "--machine", M, "--json"],
            extra_env={"HAO_STATE_DIR": t_ask})
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(os.path.isdir(t_ask))
        self.assertEqual(_mode(t_ask), 0o700)
        self.assertEqual(len(_task_files(t_ask)), 1)
        data = self.last_json(out, err)
        sid = data["shortid"]
        with open(os.path.join(t_ask, sid + ".json"),
                  encoding="utf-8") as fh:
            rec = json.load(fh)
        self.assertRegex(rec.get("domain_id") or "", r"^[0-9a-f]{32}$")
        self.assertFalse(os.path.exists(os.path.join(
            self.o_state, sid + ".json")))
        t_say = os.path.join(parent, "brand-new-say")
        self.assertFalse(os.path.exists(t_say))
        rc_s, out_s, err_s = self.run_o(
            ["say", R_PANE, "new dir remote note", "--machine", M, "--json"],
            extra_env={"HAO_STATE_DIR": t_say})
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertTrue(os.path.isdir(t_say))
        self.assertEqual(_mode(t_say), 0o700)

    def test_remote_status_width_parity_and_layout_failure(self):
        self.o_world["widths"][M][R_PANE] = 60
        data = self.remote_status()
        comm = data.get("communication") or {}
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "width_too_narrow")
        self.assertEqual(comm.get("repair_side"), "channel")
        self.assertEqual(comm.get("evidence"), "checked")
        self.assertIn(comm.get("ask_reason"), REASON_CODES)
        self.assertIs(comm.get("can_say"), True)
        rc, out, err = self.run_o(
            ["ask", R_PANE, "narrow remote task", "--machine", M, "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_CHANNEL_DENIED")
        self.assertEqual(self.o_task_files(), [])
        self.o_world["widths"][M][R_PANE] = 120
        data2 = self.remote_status()
        comm2 = data2.get("communication") or {}
        self.assertIs(comm2.get("can_ask"), True)
        self.assertEqual(comm2.get("ask_reason"), "ready")
        self.assertEqual(comm2.get("repair_side"), "none")
        rc2, out2, err2 = self.run_o(
            ["ask", R_PANE, "wide remote task", "--machine", M, "--json"])
        self.assertEqual(rc2, 0, (out2, err2))

        def broken_layout(args, machine=None):
            if list(args)[:2] == ["pane", "layout"]:
                return 1, "", '{"error":{"code":"backend_error"}}'
            return self._fake("o", args, machine)

        rc3, out3, err3 = self.run_o(
            ["status", R_PANE, "--machine", M, "--show-trust", "--json"],
            fake=broken_layout)
        self.assertEqual(rc3, 0, (out3, err3))
        comm3 = self.last_json(out3, err3).get("communication") or {}
        self.assertIs(comm3.get("can_ask"), False)
        self.assertEqual(comm3.get("evidence"), "unverified")
        self.assertNotEqual(comm3.get("ask_reason"), "ready")
        self.assertEqual(comm3.get("repair_side"), "channel")

    def test_remote_status_can_ask_matches_real_ask_conditions(self):
        saved_pairings = json.loads(json.dumps(self.o_pairings_cfg))
        self.o_pairings_cfg["remotes"] = {}
        self.write_pairings("o", self.o_pairings_cfg)
        try:
            comm = self.remote_status().get("communication") or {}
            self.assertIs(comm.get("can_ask"), False)
            self.assertEqual(comm.get("ask_reason"), "receipt_not_paired")
            rc, out, err = self.run_o(
                ["ask", R_PANE, "unpaired task", "--machine", M, "--json"])
            self.assertNotEqual(rc, 0, (out, err))
            self.assertEqual(self.o_task_files(), [])
        finally:
            self.o_pairings_cfg = saved_pairings
            self.write_pairings("o", self.o_pairings_cfg)
        egress = os.path.join(self.o_domain, ".boundary-egress")
        _write_json_600(egress, self._egress_state())
        try:
            comm = self.remote_status().get("communication") or {}
            self.assertEqual(comm.get("mode"), "enhanced")
            self.assertIs(comm.get("can_ask"), False)
            self.assertEqual(comm.get("ask_reason"),
                             "enhanced_contract_required")
            rc, out, err = self.run_o(
                ["ask", R_PANE, "enhanced task", "--machine", M, "--json"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_task_files(), [])
        finally:
            os.unlink(egress)
        led = self.o_ledger()
        saved_env = {k: os.environ.get(k) for k in RP.ENV_KEYS}
        try:
            os.environ["HAO_TRUST_DIR"] = self.o_root
            os.environ["HAO_TRUST_DOMAIN"] = "local"
            table = led.load_trust_bindings()
            saved_table = json.loads(json.dumps(table))
            target_key = "machine:" + M + "|" + R_PANE
            part = json.loads(json.dumps(table))
            part["bindings"].pop(target_key)
            led.write_trust_bindings(part)
        finally:
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        try:
            comm = self.remote_status().get("communication") or {}
            self.assertIs(comm.get("can_ask"), False)
            self.assertEqual(comm.get("ask_reason"), "target_unbound")
            self.assertEqual(comm.get("repair_side"), "target")
            rc, out, err = self.run_o(
                ["ask", R_PANE, "unbound task", "--machine", M, "--json"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_task_files(), [])
        finally:
            try:
                os.environ["HAO_TRUST_DIR"] = self.o_root
                os.environ["HAO_TRUST_DOMAIN"] = "local"
                led.write_trust_bindings(saved_table)
            finally:
                for k, v in saved_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
        self.set_target_session("sess-changed", which="o")
        try:
            comm = self.remote_status().get("communication") or {}
            self.assertIs(comm.get("can_ask"), False)
            self.assertEqual(comm.get("ask_reason"), "session_changed")
            self.assertEqual(comm.get("repair_side"), "target")
            rc, out, err = self.run_o(
                ["ask", R_PANE, "changed session task", "--machine", M,
                 "--json"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_task_files(), [])
        finally:
            self.set_target_session("sess-r-target", which="both")


class TestLocalTaskDirsAndDiagnostics(G3LocalCase):
    """Items 8 and 9 local task dirs and status redaction."""

    def test_missing_task_dir_created_0700_for_local_ask_and_say(self):
        world = self.fresh_world()
        parent = os.path.join(self.tmp.name, "fresh-parent-local")
        os.makedirs(parent, mode=0o700, exist_ok=True)
        os.chmod(parent, 0o700)
        t_ask = os.path.join(parent, "brand-new-ask")
        self.assertFalse(os.path.exists(t_ask))
        rc, out, err = self.run_env(
            world, ["ask", "w1:p3", "new dir local task", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t_ask})
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(os.path.isdir(t_ask))
        self.assertEqual(_mode(t_ask), 0o700)
        self.assertEqual(len(_task_files(t_ask)), 1)
        self.assertEqual(_task_files(self.state), [])
        t_second = os.path.join(parent, "brand-new-second")
        rc2, out2, err2 = self.run_env(
            world, ["ask", "w1:p4", "second new dir task", "--json"],
            "w1:p1", extra_env={"HAO_STATE_DIR": t_second})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(_mode(t_second), 0o700)
        self.assertEqual(len(_task_files(t_second)), 1)
        self.assertNotEqual(_task_files(t_ask), _task_files(t_second))
        self.assertEqual(_task_files(self.state), [])
        t_existing = os.path.join(parent, "existing-empty")
        os.makedirs(t_existing, mode=0o700)
        os.chmod(t_existing, 0o700)
        t_say = os.path.join(parent, "brand-new-say")
        rc_s, out_s, err_s = self.run_env(
            world, ["say", "w1:p3", "new dir note", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t_say})
        self.assertEqual(rc_s, 0, (out_s, err_s))
        self.assertTrue(os.path.isdir(t_say))
        self.assertEqual(_mode(t_say), 0o700)

    def test_insecure_or_symlink_task_dir_refused_without_chmod(self):
        world = self.fresh_world()
        parent = os.path.join(self.tmp.name, "unsafe-parent")
        os.makedirs(parent, mode=0o700, exist_ok=True)
        os.chmod(parent, 0o700)
        t_bad = os.path.join(parent, "world-writable")
        os.mkdir(t_bad)
        os.chmod(t_bad, 0o777)
        rc, out, err = self.run_env(
            world, ["ask", "w1:p3", "insecure task dir", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t_bad})
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(_mode(t_bad), 0o777)
        self.assertEqual(_task_files(t_bad), [])
        self.assertFalse(os.path.exists(os.path.join(
            t_bad, ".boundary.lock")))
        real = os.path.join(parent, "real-tasks")
        os.mkdir(real)
        os.chmod(real, 0o700)
        link = os.path.join(parent, "link-tasks")
        os.symlink(real, link)
        rc2, out2, err2 = self.run_env(
            world, ["ask", "w1:p4", "symlink task dir", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": link})
        self.assertEqual(rc2, 8, (out2, err2))
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.listdir(real), [])

    def test_machine_preflight_failure_and_unsafe_name_hide_detail(self):
        world = self.fresh_world()
        marker1 = "/tmp/leak-path-marker-991: permission denied"
        world.machine_status["lab"] = (1, "", marker1)
        rc, out, err = self.status(
            world, "w1:p3", caller="w1:p1", extra_args=["--machine", "lab"])
        self.assertNotEqual(rc, 0, (out, err))
        self.assertNotIn("/tmp/leak-path-marker-991", out + err)
        marker2 = "/tmp/leak-path-marker-992: bad profile"
        world.machine_status["lab"] = (
            1, "", '{"error":{"code":"unknown_machine","message":"%s"}}'
            % marker2)
        rc2, out2, err2 = self.status(
            world, "w1:p3", caller="w1:p1", extra_args=["--machine", "lab"])
        self.assertNotEqual(rc2, 0, (out2, err2))
        self.assertNotIn("/tmp/leak-path-marker-992", out2 + err2)
        marker3 = "/tmp/leak-path-marker-993"
        fake_err = ('{"error":{"code":"unknown_machine","message":"%s: '
                    'backend detail"}}' % marker3)
        with mock.patch.object(hao, "run_herdr",
                               return_value=(1, "", fake_err)):
            rc3 = hao._machine_preflight("/tmp/leak-path-marker-994")
        self.assertEqual(rc3, 7)
        detail = hao._ERROR_DETAIL or ""
        self.assertNotIn("/tmp/leak-path-marker-993", detail)
        self.assertNotIn("/tmp/leak-path-marker-994", detail)
        hao._ERROR_DETAIL = None

    def test_status_show_trust_drops_process_command_and_next_paths(self):
        world = self.fresh_world()
        proc_marker = "/tmp/proc-path-marker-773"
        next_marker = "/tmp/next-path-marker-774"
        procs = [{"pid": 5001, "ppid": 1, "pgid": 5001, "elapsed_s": 3,
                  "command": proc_marker + "/bin/tool --flag"}]
        classes = {"root": [], "agent": None, "hao_wait": [], "shell": [],
                   "other": procs}
        rec_path = os.path.join(self.state, "aaaaaaaaaaaa.json")
        _write_json_600(rec_path, {
            "shortid": "aaaaaaaaaaaa", "target": "w1:p3",
            "status": "running", "updated": time.time(),
            "created": time.time(),
            "next": "HAO_STATE_DIR=" + next_marker + " hao wait w1:p3",
            "summary": "summary " + proc_marker,
            "result_path": "/tmp/result-path-marker-775",
        })
        with mock.patch.object(hao, "pane_processes", return_value=procs), \
                mock.patch.object(hao, "classify_processes",
                                  return_value=classes):
            rc_plain, out_plain, err_plain = self.run_world(
                world, ["status", "w1:p3", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_plain, 0, (out_plain, err_plain))
            self.assertIn(proc_marker, out_plain)
            rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
            self.assertEqual(rc, 0, (out, err))
            data = self.json_payload(out, err)
            for marker in (proc_marker, next_marker,
                           "/tmp/result-path-marker-775"):
                self.assertNotIn(marker, out + err)
            self.assertEqual(data.get("processes", {}).get("count"), 1)
            items = data.get("processes", {}).get("items") or []
            self.assertEqual(len(items), 1)
            self.assertNotIn("command", items[0])
            self.assertNotIn("next", data)
            rc_t, out_t, err_t = self.status(
                world, "w1:p3", caller="w1:p1", text=True)
            self.assertEqual(rc_t, 0, (out_t, err_t))
            for marker in (proc_marker, next_marker,
                           "/tmp/result-path-marker-775"):
                self.assertNotIn(marker, out_t + err_t)
            self.assertIn("pane still has 1 process(es)", out_t)


if __name__ == "__main__":
    unittest.main()
