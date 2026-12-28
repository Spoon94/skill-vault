"""K2: adapter CLI lifecycle, permissions, process-info generations, and docs."""
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SKILL = os.path.join(ROOT, "hao")
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

import test_remote_peer as RP  # noqa: E402
import test_task_pull as TP  # noqa: E402

CFG = {
    "version": 2, "self_peer": "o-peer", "executor_only": False,
    "remotes": {"lab": {
        "adapter_pane": "w9:p8", "adapter_terminal_id": "term-helper",
        "peer": "r-peer", "script": "/opt/hao/scripts/pull.py",
    }},
}
PING = {
    "ok": True, "op": "ping", "receiver": "r-peer",
    "domain_id": "e" * 32, "adapter": "w9:p8", "terminal": "term-helper",
    "target_allowed": True, "executor_only": True,
    "loop_pid": 7000, "pending_count": 0,
}
PAYLOAD_KEYS = {"ok", "action", "state", "ownership", "probe",
                "end_to_end", "reason", "next"}


class _PullError(Exception):
    def __init__(self, exit_code=11, code="E_CHANNEL_DENIED", unsent=False,
                 definite=False):
        super().__init__(code)
        self.exit_code = exit_code
        self.code = code
        self.unknown = exit_code == 8
        self.unsent = unsent
        self.definite = definite


class _FakePull:
    PullError = _PullError

    def __init__(self, mode="origin", cfg=None, probe_effect=None):
        self.mode = mode
        self.cfg = CFG if cfg is None else cfg
        self.probe_effect = probe_effect
        self.probe_calls = []

    def config_mode(self, h):
        return self.mode

    def diagnostic_config(self, h):
        if self.mode in ("origin", "executor"):
            return self.mode, self.cfg
        return self.mode, None

    def _config(self, h):
        if self.mode == "origin":
            return self.cfg
        if self.mode == "absent":
            return None
        raise _PullError(11, "E_ROUTE_DENIED")

    def probe(self, h, machine, target_pane, timeout_s=5):
        self.probe_calls.append((machine, target_pane, timeout_s))
        if callable(self.probe_effect):
            return self.probe_effect(machine, target_pane, timeout_s)
        if isinstance(self.probe_effect, list):
            if self.probe_effect:
                item = self.probe_effect.pop(0)
            else:
                item = PING
        else:
            item = self.probe_effect if self.probe_effect is not None else PING
        if isinstance(item, Exception):
            raise item
        return dict(item)


class _FakeLedger:
    def __init__(self, trust, state, domain="d" * 32, bindings=None):
        self.trust = trust
        self.state = state
        self.domain = domain
        self.bindings_table = bindings
        self.default_state = None
        self.locator_targets = {}
        self.origin_locators = {}
        self.occupancy = {}

    def trust_dir(self):
        return self.trust

    def state_dir(self):
        return self.state

    def trust_domain_id(self):
        return self.domain

    def default_state_dir_without_env(self):
        return self.default_state or self.state

    def load_trust_bindings(self):
        return self.bindings_table

    def revoked_grant_ids(self):
        return set()

    def trust_pending_marker_exists(self, grant_id):
        return False

    def read_locator_target(self, shortid):
        return self.locator_targets.get(shortid)

    def read_origin_locator(self, sid):
        return self.origin_locators.get(sid)

    def read_receipt_occupancy(self, machine, target_pane):
        return self.occupancy.get((machine, target_pane))


class _Remote:
    TARGET_PANE = "w9:p2"
    TARGET_LABEL = "hao-raven-analyst-#trusted"
    TARGET_TERM = "term-target"
    TARGET_SESSION = "sess-target"

    def __init__(self, pane="w9:p8", terminal="term-helper"):
        self.pane = {"pane_id": pane, "terminal_id": terminal, "label": "",
                     "agent": None, "agent_session": None}
        self.target_pane = {
            "pane_id": self.TARGET_PANE, "label": self.TARGET_LABEL,
            "agent": "claude", "workspace_id": "w9",
            "terminal_id": self.TARGET_TERM,
            "agent_session": {"agent": "claude", "kind": "id",
                              "source": "herdr:agent",
                              "value": self.TARGET_SESSION},
        }
        self.target_agent = {
            "pane_id": self.TARGET_PANE, "name": "raven", "agent": "claude",
            "agent_status": "idle", "workspace_id": "w9",
            "terminal_id": self.TARGET_TERM,
            "agent_session": {"agent": "claude", "kind": "id",
                              "source": "herdr:agent",
                              "value": self.TARGET_SESSION},
        }
        self.state = "shell"
        self.calls = []
        self.launched = []
        self.keys = []
        self.process_info_known = True
        self.pgid_override = None
        self.pending = 0

    def process_info(self, known=None, state=None):
        if known is not None:
            self.process_info_known = known
            return self
        st = self.state if state is None else state
        if not self.process_info_known:
            return {"result": {}}
        if st == "running":
            pgid = self.pgid_override or 7000
            shell = pgid - 100
            return {"result": {"process_info": {
                "foreground_process_group_id": pgid, "shell_pid": shell,
                "foreground_processes": [{
                    "pid": pgid, "name": "python3",
                    "argv": ["python3",
                             "/opt/hao-admin/restricted_pull_loop.py",
                             "/opt/hao/scripts/pull.py", "w9:p8"]}]}}}
        return {"result": {"process_info": {
            "foreground_process_group_id": 6900, "shell_pid": 6900,
            "foreground_processes": [{"pid": 6900, "name": "bash"}]}}}

    def __call__(self, args, machine=None):
        a = list(args)
        self.calls.append((a, machine))
        if a[:2] == ["pane", "get"]:
            if a[2] == self.pane["pane_id"]:
                return 0, json.dumps({"result": {"pane": dict(self.pane)}}), ""
            if a[2] == self.TARGET_PANE:
                return 0, json.dumps({"result": {
                    "pane": dict(self.target_pane)}}), ""
            return 1, "", '{"error":{"code":"pane_not_found"}}'
        if a[:2] == ["agent", "get"]:
            if a[2] == self.TARGET_PANE:
                return 0, json.dumps({"result": {
                    "agent": dict(self.target_agent)}}), ""
            return 1, "", '{"error":{"code":"agent_not_found"}}'
        if a[:2] == ["pane", "process-info"]:
            return 0, json.dumps(self.process_info()), ""
        if a[:2] == ["pane", "run"]:
            self.launched.append((a, machine))
            self.state = "running"
            return 0, "{}", ""
        if a[:2] == ["pane", "send-keys"]:
            self.keys.append((a, machine))
            self.state = "shell"
            return 0, "{}", ""
        return 0, "{}", ""


class _TTY:
    def __init__(self, line):
        self.line = line

    def isatty(self):
        return True

    def readline(self):
        return self.line

    def read(self, *a):
        return self.line


class AdapterUnitCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.trust = os.path.join(self.root, "trust", "local")
        self.state = os.path.join(self.root, "state")
        os.makedirs(self.trust, mode=0o700, exist_ok=True)
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        self.remote = _Remote()
        salt = "1" * 64
        key = "machine:lab|w9:p2"
        sess_digest = hao._trust_digest(
            salt, key, "session.value.id", _Remote.TARGET_SESSION)
        table = {
            "schema_version": 1, "salt": salt,
            "bindings": {key: {
                "grant_id": "b" * 32, "machine": "machine:lab",
                "pane_id": _Remote.TARGET_PANE, "name": "raven",
                "role": "analyst", "agent_kind": "claude",
                "anchor_kind": "session",
                "session": {"agent": "claude", "kind": "id",
                            "source": "herdr:agent",
                            "value": sess_digest},
                "terminal": None, "granted_by": "human",
                "granted_at": "2026-12-25T00:00:00Z",
            }},
        }
        self.ledger = _FakeLedger(os.path.join(self.root, "trust"),
                                  self.state, bindings=table)

    def _run(self, argv, fake_pull, stdin=None, actor=None, herdr=None):
        if actor is None:
            actor = {"kind": "trusted_coordinator", "binding": "active",
                     "grant_id": "grant-1", "pane": "w1:p1",
                     "label": "hao-cedar-techlead-#trusted"}
        orig_load = hao._load_module
        herdr = herdr or self.remote

        def fake_load(name, filename):
            if name == "hao_pull":
                return fake_pull
            if name == "hao_ledger":
                return self.ledger
            return orig_load(name, filename)
        env = {"HAO_TRUST_DIR": os.path.join(self.root, "trust"),
               "HAO_TRUST_DOMAIN": "local", "HAO_STATE_DIR": self.state,
               "HERDR_PANE_ID": "w1:p1", "HERDR_ENV": "1",
               "HAO_EGRESS_CONFIG": None}
        saved = {k: os.environ.get(k) for k in env}
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        out, err = io.StringIO(), io.StringIO()
        try:
            patches = [
                mock.patch.object(hao, "_load_module", side_effect=fake_load),
                mock.patch.object(hao, "_caller_actor", return_value=actor),
                mock.patch.object(hao, "run_herdr", side_effect=herdr),
            ]
            if stdin is not None:
                patches.append(mock.patch.object(sys, "stdin", stdin))
            with contextlib.ExitStack() as stack:
                for p in patches:
                    stack.enter_context(p)
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    try:
                        rc = hao.main([*argv, "--json"])
                    except SystemExit as exc:
                        rc = exc.code
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False
            hao._LEDGER_WARNED = False
        payload = {}
        lines = [ln for ln in out.getvalue().splitlines() if ln.strip()]
        if lines:
            try:
                payload = json.loads(lines[-1])
            except Exception:
                payload = {}
        return rc, payload, out.getvalue(), err.getvalue()

    def _lease_files(self):
        d = os.path.join(self.ledger.trust_dir(), ".managed-adapters")
        if not os.path.isdir(d):
            return []
        return sorted(os.path.join(d, n) for n in os.listdir(d)
                      if n.endswith(".json"))

    def _plan_files(self):
        d = os.path.join(self.ledger.trust_dir(), ".adapter-plans")
        if not os.path.isdir(d):
            return []
        return sorted(os.path.join(d, n) for n in os.listdir(d)
                      if n.endswith(".json"))


class AdapterConfigTests(AdapterUnitCase):
    def test_missing_config_start_reports_config_missing_zero_files(self):
        pull = _FakePull(mode="absent")
        before = sorted(os.listdir(self.ledger.trust_dir()))
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(set(payload), PAYLOAD_KEYS)
        self.assertEqual(payload["state"], "missing")
        self.assertEqual(payload["reason"], "config_missing")
        self.assertEqual(payload["next"], "prepare_locally")
        self.assertFalse(payload["ok"])
        self.assertEqual(self.remote.calls, [])
        self.assertEqual(self._lease_files(), [])
        self.assertEqual(self._plan_files(), [])
        self.assertEqual(sorted(os.listdir(self.ledger.trust_dir())), before)

    def test_executor_only_adapter_rejected_before_remote(self):
        pull = _FakePull(mode="executor")
        rc, payload, out, err = self._run(
            ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
            pull)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(set(payload), PAYLOAD_KEYS)
        self.assertEqual(payload["ok"], False)
        self.assertEqual(self.remote.calls, [])
        self.assertEqual(self._lease_files(), [])
        self.assertEqual(self._plan_files(), [])

    def test_usage_validation_exit_2(self):
        pull = _FakePull()
        for argv in (
                ["adapter", "probe", "--machine", "lab"],
                ["adapter", "probe", "--machine", "lab", "--target", "w9:p2",
                 "--lease", "0123456789abcdef"],
                ["adapter", "release", "--machine", "lab", "--target", "w9:p2"],
                ["adapter", "start", "--target", "w9:p2"],
        ):
            with self.subTest(argv=argv):
                rc, _payload, out, err = self._run(argv, pull)
                self.assertEqual(rc, 2, (out, err))
                self.assertEqual(self.remote.calls, [])


class AdapterAuthorizationTests(AdapterUnitCase):
    def _inactive_probe(self, remote):
        def eff(machine, target, timeout_s=5):
            if remote.state == "running":
                return dict(PING, loop_pid=7000, pending_count=remote.pending)

            raise _PullError(11, unsent=True)
        return eff

    def test_noninteractive_start_without_plan_rejected(self):
        pull = _FakePull(probe_effect=self._inactive_probe(self.remote))
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(payload.get("reason"), "authorization_required")
        self.assertEqual(payload.get("next"), "ask_admin")
        self.assertEqual(self.remote.launched, [])
        self.assertEqual(self._lease_files(), [])
        self.assertEqual(self._plan_files(), [])

    def test_interactive_n_rejects_and_y_creates_plan(self):
        pull = _FakePull(probe_effect=self._inactive_probe(self.remote))
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=_TTY("n\n"))
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(payload.get("reason"), "authorization_required")
        self.assertEqual(self.remote.launched, [])
        self.assertEqual(self._plan_files(), [])

        pull2 = _FakePull(probe_effect=self._inactive_probe(self.remote))
        rc2, payload2, out2, err2 = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull2, stdin=_TTY("y\n"))
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(payload2.get("state"), "active")
        self.assertEqual(payload2.get("ownership"), "created")
        self.assertEqual(payload2.get("reason"), "ready")
        self.assertTrue(self._plan_files())
        self.assertTrue(self._lease_files())
        self.assertEqual(len(self.remote.launched), 1)

    def test_created_lifecycle_release_guards_and_cleanup(self):
        pull = _FakePull(probe_effect=self._inactive_probe(self.remote))
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=_TTY("y\n"))
        self.assertEqual(rc, 0, (out, err))
        lease_id = payload.get("lease")
        self.assertRegex(lease_id or "", r"^[0-9a-f]{16}$")
        self.assertEqual(set(payload), PAYLOAD_KEYS | {"lease"})
        self.assertEqual(len(self.remote.launched), 1)
        launch_cmd = self.remote.launched[0][0][-1]
        self.assertTrue(launch_cmd.startswith("python3 /"))
        self.assertIn("/opt/hao/scripts/pull.py", launch_cmd)
        lease_paths = self._lease_files()
        self.assertEqual(len(lease_paths), 1)
        self.assertEqual(stat.S_IMODE(os.stat(lease_paths[0]).st_mode), 0o600)
        lease_obj = json.loads(open(lease_paths[0], encoding="utf-8").read())
        self.assertEqual(lease_obj["lease"], lease_id)
        self.assertEqual(lease_obj["state"], "active")
        self.assertEqual(lease_obj["resource_type"], "loop_only")

        # Reconcile retry with same lease never launches a second time.
        rc_r, payload_r, out_r, err_r = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull)
        self.assertEqual(len(self.remote.launched), 1)
        self.assertIn(rc_r, (0, 8), (out_r, err_r))

        # Pending local task blocks release and keeps the lease.
        task_path = os.path.join(self.state, "c123456789ab.json")
        with open(task_path, "w", encoding="utf-8") as fh:
            json.dump({"status": "running", "machine": "lab",
                       "shortid": "c123456789ab"}, fh)
        os.chmod(task_path, 0o600)
        rc1, p1, o1, e1 = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull, stdin=_TTY("y\n"))
        self.assertEqual(rc1, 6, (o1, e1))
        self.assertEqual(p1.get("reason"), "busy")
        self.assertEqual(p1.get("next"), "reconcile_original")
        self.assertTrue(os.path.isfile(lease_paths[0]))
        self.assertEqual(self.remote.keys, [])

        # ACK success clears pull_ack; the consumed tombstone no longer blocks.
        with open(task_path, "w", encoding="utf-8") as fh:
            json.dump({"status": "consumed", "machine": "lab",
                       "shortid": "c123456789ab", "receipt_version": 2,
                       "receipt_ref": "1" * 32}, fh)
        os.chmod(task_path, 0o600)
        # Active review reservation also blocks release.
        rev_dir = os.path.join(self.state, ".reviews", "root")
        os.makedirs(rev_dir, mode=0o700)
        rev_path = os.path.join(rev_dir, "rev.json")
        with open(rev_path, "w", encoding="utf-8") as fh:
            json.dump({"machine": "lab", "status": "reserved",
                       "target_pane": "w9:p2"}, fh)
        os.chmod(rev_path, 0o600)
        rc2, p2, o2, e2 = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull)
        self.assertEqual(rc2, 6, (o2, e2))
        self.assertEqual(p2.get("reason"), "busy")
        self.assertTrue(os.path.isfile(lease_paths[0]))
        os.remove(rev_path)

        # All clear -> stop only this loop, delete marker/dir, no other pane.
        rc3, p3, o3, e3 = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull)
        self.assertEqual(rc3, 0, (o3, e3))
        self.assertEqual(p3.get("state"), "released")
        self.assertEqual(p3.get("reason"), "released")
        self.assertEqual(p3.get("next"), "none")
        self.assertEqual(len(self.remote.keys), 1)
        key_args = self.remote.keys[0][0]
        self.assertEqual(key_args[:3], ["pane", "send-keys", "w9:p8"])
        self.assertIn("ctrl+c", key_args)
        self.assertFalse(os.path.exists(lease_paths[0]))
        self.assertFalse(os.path.isdir(os.path.join(
            self.ledger.trust_dir(), ".managed-adapters")))
        self.assertFalse(any("w1:" in str(c) or "w9:p2" in str(c)
                             for c in self.remote.calls
                             if c[0][:2] == ["pane", "send-keys"]))

    def test_process_info_generation_change_and_loop_mismatch_not_active(self):
        pull = _FakePull(probe_effect=PING)
        # pre/post pgid differ -> observation discarded, not active
        calls = []

        def changed_herdr(args, machine=None):
            a = list(args)
            calls.append(a)
            if a[:2] == ["pane", "get"]:
                return 0, json.dumps({"result": {"pane": dict(self.remote.pane)}}), ""
            if a[:2] == ["pane", "process-info"]:
                n = len([c for c in calls
                         if c[:2] == ["pane", "process-info"]])
                pgid = 7000 if n == 1 else 7001
                return 0, json.dumps({"result": {"process_info": {
                    "foreground_process_group_id": pgid,
                    "shell_pid": 6900,
                    "foreground_processes": [{"pid": pgid,
                                              "name": "python3"}]}}}), ""
            return 0, "{}", ""

        rc, payload, out, err = self._run(
            ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
            pull, herdr=changed_herdr)
        self.assertNotEqual(rc, 0)
        self.assertNotEqual(payload.get("state"), "active")
        self.assertIn(payload.get("state"), ("unknown", "blocked", "inactive"))
        self.assertEqual(self._lease_files(), [])

        pull2 = _FakePull(probe_effect=PING)
        rc2, p2, o2, e2 = self._run(
            ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
            pull2)  # remote shell process-info but ping claims loop 7000
        self.assertNotEqual(rc2, 0)
        self.assertNotEqual(p2.get("state"), "active")
        self.assertEqual(p2.get("probe"), "failed")


class AdapterParserDocTests(unittest.TestCase):
    def test_parser_help_budget_and_readme(self):
        import argparse
        parser = hao.build_parser()
        subs = next(a for a in parser._actions
                    if isinstance(a, argparse._SubParsersAction))
        self.assertIn("adapter", subs.choices)
        sp = subs.choices["adapter"]
        for cols in (80, 78, 76, None):
            env = {} if cols is None else {"COLUMNS": str(cols)}
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertLessEqual(len(parser.format_help().splitlines()), 40, cols)
                self.assertLessEqual(len(sp.format_help().splitlines()), 40, cols)
        self.assertEqual(sp.description, "Manage one approved adapter.")
        for action in sp._actions:
            if action.dest in ("func", "help"):
                continue
            self.assertIsNotNone(action.help, action.dest)
        self.assertIn("adapter", hao._JSON_COMMANDS)
        readme = open(os.path.join(SKILL, "README.md"), encoding="utf-8").read()
        line = next((ln for ln in readme.splitlines()
                     if "`hao adapter" in ln), "")
        self.assertTrue(line)
        for token in ("--machine", "--target", "--lease", "--json"):
            self.assertIn(token, readme)
            self.assertIn(token, line)


class AdapterBorrowedSubprocessTests(unittest.TestCase):
    def setUp(self):
        f = self.f = RP.RemotePeerCase("runTest")
        f.setUp()
        self.addCleanup(f.tearDown)
        TP.configure(f)

    def _call(self, side, args, data=b""):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        proc = TP.invoke(self.f, side, [*args, "--json"], data)
        lines = [ln for ln in proc.stdout.decode("utf-8", "replace").splitlines()
                 if ln.strip()]
        out = json.loads(lines[-1]) if lines else {}
        return proc.returncode, out

    def test_probe_start_reuse_borrowed_and_bogus_release(self):
        rc, pr = self._call("o", ["adapter", "probe", "--machine", RP.M,
                                  "--target", RP.R_PANE])
        self.assertEqual(rc, 0, pr)
        self.assertEqual(pr.get("action"), "probe")
        self.assertEqual(pr.get("state"), "active")
        self.assertEqual(pr.get("probe"), "passed")
        self.assertEqual(pr.get("end_to_end"), "observed")
        config_path = os.path.join(self.f.o_domain, "herdr-pull.json")
        with open(config_path, "rb") as fh:
            before = fh.read()
        for _ in range(2):
            rc, res = self._call("o", ["adapter", "start", "--machine", RP.M,
                                       "--target", RP.R_PANE])
            self.assertEqual(rc, 0, res)
            self.assertEqual(res.get("state"), "active")
            self.assertEqual(res.get("ownership"), "borrowed")
            self.assertEqual(res.get("reason"), "reused")
            self.assertEqual(res.get("next"), "none")
            self.assertNotIn("lease", res)
        with open(config_path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertFalse(os.path.exists(os.path.join(
            self.f.o_domain, ".managed-adapters")))
        rc_r, rel = self._call("o", [
            "adapter", "release", "--machine", RP.M,
            "--target", RP.R_PANE, "--lease", "0" * 16])
        self.assertEqual(rc_r, 6, rel)
        self.assertEqual(rel.get("reason"), "borrowed")
        self.assertEqual(rel.get("next"), "leave_untouched")
        self.assertFalse(os.path.exists(os.path.join(
            self.f.o_domain, ".managed-adapters")))


if __name__ == "__main__":
    unittest.main()
