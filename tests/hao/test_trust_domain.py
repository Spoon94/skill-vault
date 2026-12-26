"""Issue #48 Wave 1: domain-scoped trust bindings decoupled from task dirs."""
import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import test_trust_marker as TM

hao = TM.hao
ENV_KEYS = ("HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
            "HERDR_PANE_ID", "HERDR_ENV", "HERDR_WORKSPACE_ID",
            "HAO_EGRESS_CONFIG", "HAO_ABORT_ALLOW")


class TrustDomainCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.trust_root = os.path.join(self.tmp.name, "trust-root")
        self.state1 = os.path.join(self.tmp.name, "t1", "hao", "tasks")
        self.state2 = os.path.join(self.tmp.name, "t2", "hao", "tasks")
        self.lock_root = os.path.join(self.tmp.name, "lock-root")
        os.makedirs(self.lock_root, mode=0o700)
        os.chmod(self.lock_root, 0o700)
        for state in (self.state1, self.state2):
            os.makedirs(state, mode=0o700, exist_ok=True)
            os.chmod(state, 0o700)
        self.saved_env = {k: os.environ.get(k) for k in ENV_KEYS}
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self._samples = {}
        self.led = hao._load_module("hao_ledger", "ledger.py")

    def tearDown(self):
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._LEDGER_WARNED = False
        hao._WAIT_DIAG = None
        hao._WAIT_MISSING_DONE = False

    def trust_dir(self, domain="local"):
        return os.path.join(self.trust_root, domain)

    def binding_path(self, domain="local"):
        return os.path.join(self.trust_dir(domain), ".trust-bindings")

    def pending_path(self, grant_id, domain="local"):
        return os.path.join(self.trust_dir(domain),
                            ".trust-pending." + grant_id)

    def revoked_path(self, domain="local"):
        return os.path.join(self.trust_dir(domain), ".trust-revoked")

    def manifest_path(self, domain="local"):
        return os.path.join(self.trust_dir(domain), ".domain")

    def env_for(self, T=None, domain="local", extra=None):
        env = {
            "HAO_STATE_DIR": T or self.state1,
            "HAO_TRUST_DIR": self.trust_root,
            "HERDR_PANE_ID": None,
            "HERDR_ENV": None,
            "HERDR_WORKSPACE_ID": None,
            "HAO_EGRESS_CONFIG": None,
            "HAO_ABORT_ALLOW": None,
        }
        if domain is not None:
            env["HAO_TRUST_DOMAIN"] = domain
        if extra:
            env.update(extra)
        return env

    @contextlib.contextmanager
    def env_scope(self, T=None, domain="local", extra=None):
        env = self.env_for(T, domain, extra)
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        try:
            for key in ENV_KEYS:
                os.environ.pop(key, None)
            for key, value in env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            yield env
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def run_cli(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        try:
            for key in ENV_KEYS:
                os.environ.pop(key, None)
            for key, value in env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    rc = hao.main(argv)
                except SystemExit as exc:
                    rc = exc.code
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False
            hao._LEDGER_WARNED = False
            hao._WAIT_DIAG = None
            hao._WAIT_MISSING_DONE = False
        return rc, out.getvalue(), err.getvalue()

    def sample_for(self, pane):
        base = self._samples.get(pane)
        if base is None:
            idx = len(self._samples) * 100
            base = {"s": 30000 + idx, "a": 30001 + idx,
                    "t0": time.monotonic(),
                    "start_s": "start-s-" + pane,
                    "start_a": "start-a-" + pane}
            self._samples[pane] = base
        wall = time.monotonic() - base["t0"]
        return {
            "agent_pid": base["a"], "agent_start": base["start_a"],
            "shell_pid": base["s"], "shell_start": base["start_s"],
            "agent_ppid": base["s"], "shell_ppid": 900,
            "agent_elapsed": 50 + wall, "shell_elapsed": 60 + wall,
            "observed_at": time.monotonic(),
        }

    def caller_binding(self, pane, kind):
        d = self.sample_for(pane)
        d["pane_id"] = pane
        return d

    def run_cmd(self, world, argv, T=None, domain="local", extra_env=None,
                gate=None, proc=True):
        env = self.env_for(T, domain, extra_env)
        if gate is None:
            gate = mock.Mock(
                side_effect=AssertionError("human gate must not run"))
        patches = [
            mock.patch.object(hao, "run_herdr", side_effect=world.fake),
            mock.patch.object(hao, "_trust_gate", gate),
            mock.patch.object(hao, "_trust_lock_root",
                              return_value=self.lock_root),
            mock.patch.object(hao, "_os_process_info",
                              side_effect=world.os_info),
            mock.patch.object(hao, "_os_direct_children",
                              side_effect=world.os_children),
            mock.patch.object(hao, "_os_process_pane_env_values",
                              side_effect=world.os_env_values),
        ]
        if proc:
            patches += [
                mock.patch.object(hao, "_caller_process_binding",
                                  side_effect=self.caller_binding),
                mock.patch.object(hao, "_target_process_binding",
                                  side_effect=lambda pane, kind=None:
                                  self.sample_for(pane)),
            ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            return self.run_cli(argv, env)

    def grant_human(self, world, pane, name, role, T=None, domain="local",
                    extra_env=None):
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_cmd(
            world, ["name", pane, name, "--role", role, "--trusted",
                    "--json"], T=T, domain=domain, extra_env=extra_env,
            gate=gate)
        return rc, out, err, gate

    def revoke_human(self, world, pane, name, role, T=None, domain="local",
                     extra_env=None, gate=None):
        if gate is None:
            gate = mock.Mock(return_value=None)
        rc, out, err = self.run_cmd(
            world, ["name", pane, name, "--role", role, "--untrusted",
                    "--json"], T=T, domain=domain, extra_env=extra_env,
            gate=gate)
        return rc, out, err, gate

    def new_world(self, extra_panes=()):
        w = TM.FullWorld()
        w.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        w.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        for pane, name in extra_panes:
            w.add_pane(pane, workspace="w2", kind="claude", name=name)
        return w

    def json_tail(self, out, err=""):
        for text in (out, err):
            lines = [ln for ln in text.splitlines() if ln.strip()]
            for line in reversed(lines):
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                if isinstance(data, dict):
                    return data
        self.fail(f"no JSON object in output: out={out!r} err={err!r}")

    def error_code(self, out, err=""):
        data = self.json_tail(out, err)
        code = data.get("error_code") or data.get("error")
        self.assertTrue(isinstance(code, str) and code,
                        f"missing error code: {data!r}")
        return code

    def read_table(self, domain="local"):
        path = self.binding_path(domain)
        self.assertTrue(os.path.isfile(path),
                        f"missing trust binding table {path}")
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception as exc:
            self.fail(f"cannot read binding table {path}: {exc}")

    def binding_record(self, domain, key):
        table = self.read_table(domain)
        bindings = table.get("bindings")
        self.assertTrue(isinstance(bindings, dict),
                        f"missing bindings mapping: {table!r}")
        self.assertIn(key, bindings, f"missing binding key {key}")
        return bindings[key]

    def read_json_file(self, path):
        self.assertTrue(os.path.isfile(path), f"missing file {path}")
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception as exc:
            self.fail(f"cannot read JSON {path}: {exc}")

    def manifest_id(self, domain="local"):
        data = self.read_json_file(self.manifest_path(domain))
        val = data.get("domain_id")
        self.assertRegex(val or "", r"^[0-9a-f]{32}$")
        self.assertEqual(data.get("version"), 1)
        self.assertEqual(data.get("name"), domain)
        return val

    def call_ledger_attr(self, name):
        fn = getattr(self.led, name, None)
        if not callable(fn):
            self.fail(f"ledger helper {name} is missing")
        return fn

    def test_cross_task_reuse_status_and_high_peer_say(self):
        world = self.new_world()
        rc, out, err, gate = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(gate.called)
        rc, out, err, gate_c = self.grant_human(
            world, "w2:p9", "raven", "analyst")
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(gate_c.called)
        table = self.read_table()
        self.assertIn("local|w1:p1", table.get("bindings", {}))
        self.assertIn("local|w2:p9", table.get("bindings", {}))
        self.assertEqual(table.get("schema_version"), 1)
        self.manifest_id("local")
        self.assertFalse(os.path.exists(
            os.path.join(self.state1, ".trust-bindings")))
        # Status and a high<->high say both work from a different task dir.
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p9", "--show-trust", "--json"],
            T=self.state2, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        status = self.json_tail(out, err)
        self.assertEqual(status.get("binding"), "active", status)
        world.calls = []
        rc, out, err = self.run_cmd(
            world, ["say", "w2:p9", "peer hi", "--json"],
            T=self.state2, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(any(
            list(a[:3]) == ["agent", "prompt", "w2:p9"]
            for _m, a in world.calls), world.calls)

    def test_tasks_stay_in_own_task_dir_across_reuse(self):
        world = self.new_world()
        for pane, name, role in (("w1:p3", "cedar", "techlead"),
                                 ("w1:p4", "alder", "developer"),
                                 ("w1:p5", "rowan", "developer")):
            if world._pane(pane) is None:
                world.add_pane(pane, label="hao-" + name + "-" + role,
                               workspace="w1", kind="claude", name=name)
        rc, out, err, _g = self.grant_human(
            world, "w1:p3", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err = self.run_cmd(
            world, ["ask", "w1:p4", "task in t1", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w1:p3"})
        self.assertEqual(rc, 0, (out, err))
        d1 = self.json_tail(out, err)
        sid1 = d1.get("shortid")
        self.assertRegex(sid1 or "", r"^[0-9a-f]{12}$")
        self.assertTrue(os.path.isfile(
            os.path.join(self.state1, sid1 + ".json")))
        self.assertFalse(os.path.exists(
            os.path.join(self.state2, sid1 + ".json")))
        rc, out, err = self.run_cmd(
            world, ["ask", "w1:p5", "task in t2", "--json"],
            T=self.state2, extra_env={"HERDR_PANE_ID": "w1:p3"})
        self.assertEqual(rc, 0, (out, err))
        d2 = self.json_tail(out, err)
        sid2 = d2.get("shortid")
        self.assertRegex(sid2 or "", r"^[0-9a-f]{12}$")
        self.assertNotEqual(sid1, sid2)
        self.assertTrue(os.path.isfile(
            os.path.join(self.state2, sid2 + ".json")))
        self.assertFalse(os.path.exists(
            os.path.join(self.state1, sid2 + ".json")))
        # Wrong task dir cannot wait/claim the other task.
        rc, out, err = self.run_cmd(
            world, ["wait", "w1:p4", sid1, "--timeout", "1", "--json"],
            T=self.state2, extra_env={"HERDR_PANE_ID": "w1:p3"})
        self.assertNotEqual(rc, 0, (out, err))
        self.assertTrue(os.path.isfile(
            os.path.join(self.state1, sid1 + ".json")))

    def test_only_b_missing_binding_status_and_refusal(self):
        world = TM.FullWorld()
        world.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        world.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        world.add_pane("w2:p10", label="hao-birch-developer-#trusted",
                       workspace="w2", kind="claude", name="birch")
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _g = self.grant_human(
            world, "w2:p9", "raven", "analyst")
        self.assertEqual(rc, 0, (out, err))
        table = self.read_table()
        self.assertIn("local|w1:p1", table.get("bindings", {}))
        self.assertIn("local|w2:p9", table.get("bindings", {}))
        self.assertNotIn("local|w2:p10", table.get("bindings", {}))
        # A sees C active and B unbound; B sees its own binding unbound.
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p9", "--show-trust", "--json"],
            extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.json_tail(out, err).get("binding"), "active")
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p10", "--show-trust", "--json"],
            extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        bstat = self.json_tail(out, err)
        self.assertEqual(bstat.get("binding"), "unbound", bstat)
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p10", "--show-trust", "--json"],
            extra_env={"HERDR_PANE_ID": "w2:p10"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.json_tail(out, err).get("binding"), "unbound")
        world.calls = []
        rc, out, err = self.run_cmd(
            world, ["ask", "w1:p1", "unbound escalate", "--json"],
            extra_env={"HERDR_PANE_ID": "w2:p10"})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.error_code(out, err), "E_TRUST_AUTHORITY")
        self.assertFalse(any(
            list(a[:2]) == ["agent", "prompt"] for _m, a in world.calls))
        # A -> C high<->high still works.
        rc, out, err = self.run_cmd(
            world, ["say", "w2:p9", "peer ok", "--json"],
            extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))

    def test_human_repair_b_and_preserves_other_bindings(self):
        world = TM.FullWorld()
        world.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        world.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        world.add_pane("w2:p10", label="hao-birch-developer-#trusted",
                       workspace="w2", kind="claude", name="birch")
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _g = self.grant_human(
            world, "w2:p9", "raven", "analyst")
        self.assertEqual(rc, 0, (out, err))
        before = self.read_table()
        c_before = dict(before["bindings"]["local|w2:p9"])
        a_before = dict(before["bindings"]["local|w1:p1"])
        label_before = world._pane("w2:p10")["label"]
        renames_before = len(world.renames())
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_cmd(
            world, ["name", "w2:p10", "birch", "--role", "developer",
                    "--trusted", "--json"], gate=gate)
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(gate.called)
        after = self.read_table()
        b_rec = after["bindings"].get("local|w2:p10")
        self.assertTrue(isinstance(b_rec, dict), after.get("bindings"))
        self.assertRegex(b_rec.get("grant_id") or "", r"^[0-9a-f]{32}$")
        self.assertEqual(after["bindings"]["local|w2:p9"], c_before)
        self.assertEqual(after["bindings"]["local|w1:p1"], a_before)
        self.assertEqual(world._pane("w2:p10")["label"], label_before)
        self.assertEqual(world._agent("w2:p10")["name"], "birch")
        self.assertEqual(len(world.renames()), renames_before)
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p10", "--show-trust", "--json"],
            extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.json_tail(out, err).get("binding"), "active")

    def test_repair_gate_refusal_mismatch_repeat_and_dry_run(self):
        def setup():
            import shutil
            shutil.rmtree(self.trust_root, ignore_errors=True)
            w = TM.FullWorld()
            w.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
            w.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
            w.add_pane("w2:p10", label="hao-birch-developer-#trusted",
                       workspace="w2", kind="claude", name="birch")
            rc, out, err, _g = self.grant_human(
                w, "w1:p1", "cedar", "techlead")
            self.assertEqual(rc, 0, (out, err))
            rc, out, err, _g = self.grant_human(
                w, "w2:p9", "raven", "analyst")
            self.assertEqual(rc, 0, (out, err))
            return w

        # Gate refusal blocks repair with zero binding change.
        w = setup()
        before = self.read_table()
        gate = mock.Mock(return_value="E_TRUST_AUTHORITY")
        rc, out, err = self.run_cmd(
            w, ["name", "w2:p10", "birch", "--role", "developer",
                "--trusted", "--json"], gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.error_code(out, err), "E_TRUST_AUTHORITY")
        self.assertTrue(gate.called)
        self.assertEqual(self.read_table(), before)
        # Name/role mismatch refused without calling the gate.
        for name, role in (("rowan", "developer"),
                           ("birch", "analyst")):
            w2 = setup()
            before = self.read_table()
            gate = mock.Mock(
                side_effect=AssertionError("gate must not run"))
            rc, out, err = self.run_cmd(
                w2, ["name", "w2:p10", name, "--role", role,
                     "--trusted", "--json"], gate=gate)
            self.assertEqual(rc, 11, (name, role, out, err))
            self.assertEqual(self.error_code(out, err),
                             "E_TRUST_BINDING")
            self.assertFalse(gate.called)
            self.assertEqual(self.read_table(), before)
        # --dry-run repair is read-only.
        w3 = setup()
        before = self.read_table()
        gate = mock.Mock(
            side_effect=AssertionError("gate must not run"))
        rc, out, err = self.run_cmd(
            w3, ["name", "w2:p10", "birch", "--role", "developer",
                 "--trusted", "--dry-run", "--json"], gate=gate)
        self.assertEqual(rc, 0, (out, err))
        data = self.json_tail(out, err)
        self.assertEqual(data.get("dry_run"), True)
        self.assertEqual(self.read_table(), before)
        self.assertFalse(gate.called)
        # Active binding repeat is refused and preserves the record.
        w4 = setup()
        gate_ok = mock.Mock(return_value=None)
        rc, out, err = self.run_cmd(
            w4, ["name", "w2:p10", "birch", "--role", "developer",
                 "--trusted", "--json"], gate=gate_ok)
        self.assertEqual(rc, 0, (out, err))
        active_before = self.read_table()
        gate_rep = mock.Mock(return_value=None)
        rc, out, err = self.run_cmd(
            w4, ["name", "w2:p10", "birch", "--role", "developer",
                 "--trusted", "--json"], gate=gate_rep)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.error_code(out, err), "E_TRUST_BINDING")
        self.assertEqual(self.read_table(), active_before)

    def test_repair_omitted_role_uses_label_role(self):
        world = TM.FullWorld()
        world.add_pane("w2:p10", label="hao-birch-developer-#trusted",
                       workspace="w2", kind="claude", name="birch")
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_cmd(
            world, ["name", "w2:p10", "birch", "--trusted", "--json"],
            gate=gate)
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(gate.called)
        rec = self.binding_record("local", "local|w2:p10")
        self.assertEqual(rec.get("role"), "developer")
        self.assertEqual(rec.get("name"), "birch")

    def test_revoke_removes_binding_and_records_tombstone(self):
        world = TM.FullWorld()
        world.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        world.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _g = self.grant_human(
            world, "w2:p9", "raven", "analyst")
        self.assertEqual(rc, 0, (out, err))
        old_rec = self.binding_record("local", "local|w2:p9")
        old_grant = old_rec.get("grant_id")
        self.assertRegex(old_grant or "", r"^[0-9a-f]{32}$")
        rc, out, err, gate = self.revoke_human(
            world, "w2:p9", "raven", "analyst", T=self.state2)
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(gate.called)
        table = self.read_table()
        self.assertNotIn("local|w2:p9", table.get("bindings", {}))
        self.assertIn("local|w1:p1", table.get("bindings", {}))
        revoked = self.read_json_file(self.revoked_path())
        self.assertEqual(revoked.get("version"), 1)
        self.assertIn(old_grant, revoked.get("revoked", []))
        self.assertNotEqual(world._pane("w2:p9")["label"],
                            "hao-raven-analyst-#trusted")
        # From T1 the stripped trusted seat cannot be used as a trusted peer.
        world.calls = []
        rc, out, err = self.run_cmd(
            world, ["say", "w1:p1", "after revoke", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w2:p9"})
        self.assertEqual(rc, 11, (out, err))
        self.assertFalse(any(
            list(a[:2]) == ["agent", "prompt"] for _m, a in world.calls))

    def test_stale_legacy_file_and_injected_revoked_grant_refused(self):
        world = TM.FullWorld()
        world.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        world.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _g = self.grant_human(
            world, "w2:p9", "raven", "analyst")
        self.assertEqual(rc, 0, (out, err))
        stale_table = dict(self.read_table())
        rec = stale_table["bindings"]["local|w2:p9"]
        old_grant = rec.get("grant_id")
        rc, out, err, _g = self.revoke_human(
            world, "w2:p9", "raven", "analyst", T=self.state2)
        self.assertEqual(rc, 0, (out, err))
        # Legacy T1 file containing the revoked table must not resurrect C.
        os.makedirs(self.state1, mode=0o700, exist_ok=True)
        os.chmod(self.state1, 0o700)
        legacy = os.path.join(self.state1, ".trust-bindings")
        with open(legacy, "w", encoding="utf-8") as fh:
            json.dump(stale_table, fh)
        os.chmod(legacy, 0o600)
        world._pane("w2:p9")["label"] = "hao-raven-analyst-#trusted"
        world._agent("w2:p9")["name"] = "raven"
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p9", "--show-trust", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = self.json_tail(out, err)
        self.assertNotEqual(data.get("binding"), "active", data)
        # Directly hand-inject the revoked record back into D.
        injected = json.loads(json.dumps(stale_table))
        with open(self.binding_path(), "w", encoding="utf-8") as fh:
            json.dump(injected, fh)
        os.chmod(self.binding_path(), 0o600)
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p9", "--show-trust", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = self.json_tail(out, err)
        self.assertNotEqual(data.get("binding"), "active", data)
        world.calls = []
        rc, out, err = self.run_cmd(
            world, ["say", "w2:p9", "injected", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11, (out, err))
        self.assertFalse(any(
            list(a[:2]) == ["agent", "prompt"] for _m, a in world.calls))

    def test_regrant_after_revoke_new_grant_id_and_old_task_refused(self):
        world = TM.FullWorld()
        world.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        world.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _g = self.grant_human(
            world, "w2:p9", "raven", "analyst")
        self.assertEqual(rc, 0, (out, err))
        old_rec = self.binding_record("local", "local|w2:p9")
        old_grant = old_rec.get("grant_id")
        rc, out, err = self.run_cmd(
            world, ["ask", "w2:p9", "old-grant task", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        task_data = self.json_tail(out, err)
        old_token = task_data.get("token")
        old_sid = task_data.get("shortid")
        self.assertTrue(old_token)
        rc, out, err = self.run_cmd(
            world, ["done", old_token, "--summary", "old reply", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w2:p9"})
        self.assertEqual(rc, 0, (out, err))
        rc, out, err = self.run_cmd(
            world, ["ask", "w2:p9", "old-running task", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        running_data = self.json_tail(out, err)
        running_token = running_data.get("token")
        self.assertTrue(running_token)
        rc, out, err, _g = self.revoke_human(
            world, "w2:p9", "raven", "analyst", T=self.state2)
        self.assertEqual(rc, 0, (out, err))
        # Regrant C (normal human grant on the now-untrusted label).
        rc, out, err, gate = self.grant_human(
            world, "w2:p9", "raven", "analyst", T=self.state2)
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(gate.called)
        new_rec = self.binding_record("local", "local|w2:p9")
        new_grant = new_rec.get("grant_id")
        self.assertRegex(new_grant or "", r"^[0-9a-f]{32}$")
        self.assertNotEqual(new_grant, old_grant)
        revoked = self.read_json_file(self.revoked_path())
        self.assertIn(old_grant, revoked.get("revoked", []))
        # Old tasks created under the revoked generation cannot be waited
        # or completed under the new grant generation.
        rc, out, err = self.run_cmd(
            world, ["wait", "w2:p9", old_sid, "--timeout", "1", "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11, (out, err))
        self.assertTrue(os.path.isfile(
            os.path.join(self.state1, old_sid + ".json")))
        rc, out, err = self.run_cmd(
            world, ["done", running_token, "--summary", "late reply",
                    "--json"],
            T=self.state1, extra_env={"HERDR_PANE_ID": "w2:p9"})
        self.assertEqual(rc, 11, (out, err))
        self.assertIsNotNone(self.read_json_file(
            os.path.join(self.state1, running_data["shortid"] + ".json")))

    def test_domain_isolation_two_domains_and_manifest_ids(self):
        world = TM.FullWorld()
        world.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        world.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        world.add_pane("w2:p11", workspace="w2", kind="claude", name="rowan")
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead", domain="local")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _g = self.grant_human(
            world, "w2:p9", "raven", "analyst", domain="local")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _g = self.grant_human(
            world, "w2:p11", "rowan", "developer", domain="team2")
        self.assertEqual(rc, 0, (out, err))
        local_table = self.read_table("local")
        team_table = self.read_table("team2")
        self.assertIn("local|w2:p9", local_table.get("bindings", {}))
        self.assertNotIn("local|w2:p11", local_table.get("bindings", {}))
        self.assertIn("local|w2:p11", team_table.get("bindings", {}))
        self.assertNotIn("local|w2:p9", team_table.get("bindings", {}))
        local_id = self.manifest_id("local")
        team_id = self.manifest_id("team2")
        self.assertNotEqual(local_id, team_id)
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p11", "--show-trust", "--json"],
            domain="local", extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        self.assertNotEqual(self.json_tail(out, err).get("binding"),
                            "active")
        rc, out, err = self.run_cmd(
            world, ["status", "w2:p9", "--show-trust", "--json"],
            domain="team2", extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        self.assertNotEqual(self.json_tail(out, err).get("binding"),
                            "active")

    def test_invalid_trust_domain_fails_closed(self):
        world = self.new_world()
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        for bad in ("", "../x", "Bad-Name", "a" * 40):
            with self.subTest(domain=bad):
                with self.env_scope(domain=bad):
                    fn = self.call_ledger_attr("trust_dir")
                    try:
                        fn()
                    except self.led.TrustBindingError:
                        pass
                    else:
                        self.fail(f"trust_dir accepted invalid domain {bad!r}")
                    try:
                        self.led.load_trust_bindings()
                    except getattr(self.led, "TrustBindingError",
                                   Exception):
                        pass
                    else:
                        self.fail(
                            f"load accepted invalid domain {bad!r}")
                rc, out, err = self.run_cmd(
                    world, ["status", "w2:p9", "--show-trust", "--json"],
                    domain=bad, extra_env={"HERDR_PANE_ID": "w1:p1"})
                data = None
                try:
                    data = self.json_tail(out, err)
                except AssertionError:
                    data = None
                self.assertNotEqual(
                    (data or {}).get("binding"), "active",
                    (bad, rc, out, err))

    def test_permissions_symlink_and_read_only_no_mkdir(self):
        # Read-only probes must not create the domain directory.
        self.assertFalse(os.path.exists(self.trust_dir()))
        with self.env_scope():
            self.assertIsNone(self.led.load_trust_bindings())
            self.assertFalse(self.led.trust_pending_marker_exists("a" * 32))
            revoked_fn = self.call_ledger_attr("revoked_grant_ids")
            self.assertEqual(revoked_fn(), set())
            dom_fn = self.call_ledger_attr("trust_domain_id")
            self.assertIsNone(dom_fn())
        self.assertFalse(os.path.exists(self.trust_dir()))
        # Wrong directory mode fails closed.
        bad = os.path.join(self.trust_root, "badmode")
        os.makedirs(bad, mode=0o700)
        os.chmod(bad, 0o755)
        with self.env_scope(domain="badmode"):
            try:
                self.led.load_trust_bindings()
            except self.led.TrustBindingError:
                pass
            else:
                self.fail("0755 trust dir accepted by load_trust_bindings")
        # Symlink trust dir fails closed.
        link = os.path.join(self.trust_root, "linked")
        os.makedirs(os.path.join(self.trust_root, "real"), mode=0o700)
        os.symlink(os.path.join(self.trust_root, "real"), link)
        with self.env_scope(domain="linked"):
            try:
                self.led.load_trust_bindings()
            except self.led.TrustBindingError:
                pass
            else:
                self.fail("symlink trust dir accepted by load_trust_bindings")
        # Wrong binding file mode fails closed.
        mode_dir = os.path.join(self.trust_root, "filemode")
        os.makedirs(mode_dir, mode=0o700)
        os.chmod(mode_dir, 0o700)
        bpath = os.path.join(mode_dir, ".trust-bindings")
        with open(bpath, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "salt": "a" * 64,
                       "bindings": {}}, fh)
        os.chmod(bpath, 0o644)
        with self.env_scope(domain="filemode"):
            try:
                self.led.load_trust_bindings()
            except self.led.TrustBindingError:
                pass
            else:
                self.fail("0644 binding table accepted")

    def test_manifest_tombstone_modes_and_direct_api(self):
        with self.env_scope():
            revoke_fn = self.call_ledger_attr("record_revoked_grant")
            revoked_fn = self.call_ledger_attr("revoked_grant_ids")
            is_fn = self.call_ledger_attr("is_grant_revoked")
            dom_fn = self.call_ledger_attr("trust_domain_id")
            gid1 = "1" * 32
            gid2 = "2" * 32
            revoke_fn(gid1)
            revoke_fn(gid2)
            revoke_fn(gid1)
            self.assertEqual(revoked_fn(), {gid1, gid2})
            self.assertTrue(is_fn(gid1))
            self.assertFalse(is_fn("3" * 32))
            disk = self.read_json_file(self.revoked_path())
            self.assertEqual(disk.get("version"), 1)
            self.assertEqual(disk.get("revoked"), sorted([gid1, gid2]))
            self.assertRegex(dom_fn() or "", r"^[0-9a-f]{32}$")
            self.assertTrue(os.path.isdir(self.trust_dir()))
            st = os.lstat(self.trust_dir())
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o700)
            for path in (self.manifest_path(), self.revoked_path()):
                fst = os.lstat(path)
                self.assertTrue(stat.S_ISREG(fst.st_mode))
                self.assertEqual(fst.st_uid, os.geteuid())
                self.assertEqual(stat.S_IMODE(fst.st_mode), 0o600)
        # Corrupt or over-permissive tombstone fails closed.
        os.chmod(self.revoked_path(), 0o644)
        with self.env_scope():
            try:
                self.call_ledger_attr("revoked_grant_ids")()
            except self.led.TrustBindingError:
                pass
            else:
                self.fail("0644 revoked tombstone accepted")
        os.chmod(self.revoked_path(), 0o600)
        with self.env_scope():
            marker_fn = self.call_ledger_attr("write_trust_pending_marker")
            self.assertTrue(marker_fn("4" * 32))
            self.assertFalse(os.path.exists(
                os.path.join(self.state1, ".trust-pending." + "4" * 32)))
            self.assertTrue(os.path.isfile(
                self.pending_path("4" * 32)))
            self.assertTrue(self.led.trust_pending_marker_exists("4" * 32))
            self.assertTrue(self.led.remove_trust_pending_marker("4" * 32))

    def test_controlled_task_stores_domain_id_and_refuses_domain_switch(self):
        world = TM.FullWorld()
        world.add_pane("w1:p1", workspace="w1", kind="claude", name="alder")
        world.add_pane("w2:p9", workspace="w2", kind="claude", name="birch")
        world.add_pane("w1:p2", label="hao-birch-developer",
                       workspace="w1", kind="claude", name="birch")
        rc, out, err, _g = self.grant_human(
            world, "w1:p1", "cedar", "techlead")
        self.assertEqual(rc, 0, (out, err))
        local_id = self.manifest_id("local")
        rc, out, err = self.run_cmd(
            world, ["ask", "w1:p2", "domain task", "--json"],
            T=self.state1, domain="local",
            extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = self.json_tail(out, err)
        sid = data.get("shortid")
        self.assertRegex(sid or "", r"^[0-9a-f]{12}$")
        rec_path = os.path.join(self.state1, sid + ".json")
        rec = self.read_json_file(rec_path)
        self.assertEqual(rec.get("record_kind"), "cross_tier_downlink")
        self.assertEqual(rec.get("domain_id"), local_id)
        token = rec.get("token")
        self.assertTrue(token)
        rc, out, err = self.run_cmd(
            world, ["wait", "w1:p2", sid, "--timeout", "1", "--json"],
            T=self.state1, domain="team2",
            extra_env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.error_code(out, err), "E_ROUTE_DENIED")
        self.assertTrue(os.path.isfile(rec_path))
        rc, out, err = self.run_cmd(
            world, ["done", token, "--summary", "x", "--json"],
            T=self.state1, domain="team2",
            extra_env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.error_code(out, err), "E_ROUTE_DENIED")
        cur = self.read_json_file(rec_path)
        self.assertEqual(cur.get("status"), "running")

    def test_cross_T_mutation_lock_root_shared(self):
        import pwd
        expected = os.path.realpath(pwd.getpwuid(os.geteuid()).pw_dir)
        with mock.patch.dict(os.environ, {
                "HAO_STATE_DIR": self.state1,
                "HAO_TRUST_DIR": self.trust_root}):
            self.assertEqual(hao._trust_lock_root(), expected)
            # Source-level check: the lock root never consults task state.
            import inspect
            src = inspect.getsource(hao._trust_lock_root)
            self.assertNotIn("HAO_STATE_DIR", src)
            self.assertNotIn("HAO_TRUST_DIR", src)
        script = (
            "import sys, types\n"
            "from importlib.machinery import SourceFileLoader\n"
            "loader = SourceFileLoader('hao_probe', sys.argv[1])\n"
            "mod = types.ModuleType(loader.name)\n"
            "loader.exec_module(mod)\n"
            "mod._trust_lock_root = lambda: sys.argv[2]\n"
            "with mod._trust_mutation_lock(timeout=5):\n"
            "    print('ready', flush=True)\n"
            "    sys.stdin.readline()\n"
        )
        hao_path = os.path.join(os.path.dirname(TM.__file__), "..",
                                "..", "hao", "scripts", "hao")
        hao_path = os.path.abspath(hao_path)
        child_env = dict(os.environ, HAO_STATE_DIR=self.state1,
                         HAO_TRUST_DIR=self.trust_root)
        proc = subprocess.Popen(
            [sys.executable, "-c", script, hao_path, self.lock_root],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=child_env)
        try:
            ready = proc.stdout.readline().strip()
            if ready != "ready":
                proc.kill()
                proc.wait()
                self.fail("lock child did not start: "
                          + proc.stderr.read()[:300])
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=self.lock_root):
                with self.env_scope(T=self.state2):
                    try:
                        with hao._trust_mutation_lock(timeout=0.2):
                            self.fail("cross-T lock was not shared")
                    except hao._TrustLockBusy:
                        pass
            proc.stdin.write("\n")
            proc.stdin.flush()
            rc = proc.wait(timeout=5)
            if rc != 0:
                self.fail("lock child failed: " + proc.stderr.read()[:300])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    unittest.main()
