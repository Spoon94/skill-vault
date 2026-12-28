"""Focused regressions for task-pull status and read-only doctor preflight."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.join(HERE, "..", "..", "hao")
SCRIPTS_DIR = os.path.join(SKILL_DIR, "scripts")
_loader = SourceFileLoader("hao_diag_extra", os.path.join(SCRIPTS_DIR, "hao"))
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

M = "lab"
O_PANE = "w1:p1"
R_PANE = "w9:p2"
ADAPTER = "w9:p8"
O_LABEL = "hao-cedar-techlead-#trusted"
R_LABEL = "hao-raven-analyst-#trusted"
KEY = "1" * 64
DOMAIN_ID = "0" * 31 + "1"
SALT = "2" * 64
SCRIPT = "/opt/hao/scripts/pull.py"
REASON_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
STATUS_REASON_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


def _digest(salt, key, value):
    raw = (salt + "\0" + "hao-trust-binding\0" + "v1" + "\0" + key
           + "\0session.value.id\0" + value)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _pane(pane, label, name, session):
    return {"pane_id": pane, "label": label, "agent": "claude",
            "workspace_id": "w1", "terminal_id": "term-" + pane,
            "agent_session": {"source": "herdr:claude", "agent": "claude",
                              "kind": "id", "value": session}}


def _agent(pane, name, session):
    return {"pane_id": pane, "name": name, "agent": "claude",
            "agent_status": "idle", "workspace_id": "w1",
            "terminal_id": "term-" + pane,
            "agent_session": {"source": "herdr:claude", "agent": "claude",
                              "kind": "id", "value": session}}


class PullDiagnosticsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.chmod(root, 0o700)
        self.root = root
        self.trust_root = os.path.join(root, "trust")
        self.domain = os.path.join(self.trust_root, "local")
        self.state = os.path.join(root, "state")
        self.home = os.path.join(root, "home")
        for path in (self.trust_root, self.domain, self.home):
            os.makedirs(path, mode=0o700, exist_ok=True)
            os.chmod(path, 0o700)
        self.write_json(os.path.join(self.domain, ".domain"), {
            "version": 1, "domain_id": DOMAIN_ID, "name": "local"})
        self.env = mock.patch.dict(os.environ, {
            "HOME": self.home, "TMPDIR": os.path.join(root, "tmp"),
            "XDG_STATE_HOME": os.path.join(root, "xdg"),
            "HAO_STATE_DIR": self.state, "HAO_TRUST_DIR": self.trust_root,
            "HAO_TRUST_DOMAIN": "local", "HERDR_PANE_ID": "",
            "HERDR_ENV": "", "HERDR_WORKSPACE_ID": "",
            "HAO_EGRESS_CONFIG": "", "HAO_ABORT_ALLOW": "",
        })
        self.env.start()
        os.environ.pop("HERDR_PANE_ID", None)
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        self.subprocess_calls = []
        self.python_version_text = "Python 3.11.0\n"
        self.herdr_version_text = "herdr 0.9.5\n"
        self.panes = {
            O_PANE: _pane(O_PANE, O_LABEL, "cedar", "sess-o"),
            R_PANE: _pane(R_PANE, R_LABEL, "raven", "sess-r"),
            ADAPTER: {"pane_id": ADAPTER, "label": "",
                      "terminal_id": "term-helper"},
        }
        self.agents = {
            O_PANE: _agent(O_PANE, "cedar", "sess-o"),
            R_PANE: _agent(R_PANE, "raven", "sess-r"),
        }

    def write_json(self, path, obj):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh)
        os.chmod(path, 0o600)

    def origin_config(self, remotes=None):
        if remotes is None:
            remotes = {M: {"peer": "target-r", "script": SCRIPT,
                           "adapter_pane": ADAPTER,
                           "adapter_terminal_id": "term-helper",
                           "key": KEY}}
        self.write_json(os.path.join(self.domain, "herdr-pull.json"), {
            "version": 2, "self_peer": "origin-a", "executor_only": False,
            "remotes": remotes})

    def executor_config(self):
        self.write_json(os.path.join(self.domain, "herdr-pull.json"), {
            "version": 2, "self_peer": "target-r", "executor_only": True,
            "origins": {"origin-a": {
                "machine": M, "targets": [R_PANE],
                "adapter_pane": ADAPTER,
                "adapter_terminal_id": "term-helper", "key": KEY}}})

    def question_config(self):
        self.write_json(os.path.join(self.domain, "receipt-pairings.json"), {
            "version": 1, "self_peer": "origin-a",
            "remotes": {M: {"peer": "target-r",
                            "command": ["python3", "receipt.py"],
                            "timeout_s": 5}},
            "origins": {}})

    def write_bindings(self):
        table = {
            "schema_version": 1, "salt": SALT,
            "bindings": {
                "local|" + O_PANE: {
                    "grant_id": "a" * 32, "machine": "local",
                    "pane_id": O_PANE, "name": "cedar", "role": "techlead",
                    "agent_kind": "claude", "anchor_kind": "session",
                    "session": {"agent": "claude", "kind": "id",
                                "source": "herdr:claude",
                                "value": _digest(SALT, "local|" + O_PANE,
                                                 "sess-o")},
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z"},
                "machine:" + M + "|" + R_PANE: {
                    "grant_id": "b" * 32, "machine": "machine:" + M,
                    "pane_id": R_PANE, "name": "raven", "role": "analyst",
                    "agent_kind": "claude", "anchor_kind": "session",
                    "session": {"agent": "claude", "kind": "id",
                                "source": "herdr:claude",
                                "value": _digest(
                                    SALT, "machine:" + M + "|" + R_PANE,
                                    "sess-r")},
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z"},
            },
        }
        ledger = hao._load_module("hao_ledger", "ledger.py")
        ledger.write_trust_bindings(table)

    def fake_subprocess(self, cmd, *args, **kwargs):
        self.subprocess_calls.append((list(cmd), dict(kwargs)))
        if list(cmd) == ["python3", "--version"]:
            return mock.Mock(returncode=0,
                             stdout=self.python_version_text, stderr="")
        if list(cmd) == ["herdr", "--version"]:
            return mock.Mock(returncode=0,
                             stdout=self.herdr_version_text, stderr="")
        raise AssertionError("unexpected subprocess: %r" % (cmd,))

    def fake_herdr(self, args, machine=None):
        a = list(args)
        self.calls.append((machine, tuple(a)))
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps({"result": {"machines": [
                {"id": M, "label": M, "enabled": True}]}}), ""
        if a[:2] == ["machine", "status"]:
            return 0, "{}", ""
        if a[:2] == ["pane", "list"]:
            return 0, json.dumps(
                {"result": {"panes": list(self.panes.values())}}), ""
        if a[:2] == ["agent", "list"]:
            return 0, json.dumps(
                {"result": {"agents": list(self.agents.values())}}), ""
        if a[:2] == ["pane", "get"]:
            pane = self.panes.get(a[2])
            if pane is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            return 0, json.dumps({"result": {"pane": pane}}), ""
        if a[:2] == ["agent", "get"]:
            agent = self.agents.get(a[2])
            if agent is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            return 0, json.dumps({"result": {"agent": agent}}), ""
        if a[:2] == ["pane", "read"] and a[2:] == ["--help"]:
            return 0, "Usage: pane read --source recent-unwrapped\n", ""
        return 1, "", '{"error":{"code":"not_found"}}'

    def run_cli(self, argv, env=None):
        saved = {k: os.environ.get(k) for k in os.environ}
        if env:
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        out, err = io.StringIO(), io.StringIO()
        try:
            with mock.patch.object(hao, "run_herdr",
                                   side_effect=self.fake_herdr), \
                    mock.patch.object(hao.subprocess, "run",
                                      side_effect=self.fake_subprocess):
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    try:
                        rc = hao.main(argv)
                    except SystemExit as exc:
                        rc = exc.code
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            hao._JSON_HANDLED = False
            hao._POLICY_ERROR = None
            hao._ERROR_DETAIL = None
            hao._JSON_OUTPUT = False
        return rc, out.getvalue(), err.getvalue()

    def snapshot(self):
        result = {}
        for base, dirs, files in os.walk(self.root):
            for name in sorted(dirs) + sorted(files):
                path = os.path.join(base, name)
                st = os.lstat(path)
                result[path] = (stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode),
                                st.st_size, st.st_mtime_ns)
        return result

    def json_lines(self, out, err=""):
        lines = [x for x in (out or "").splitlines() if x.strip()]
        self.assertEqual(len(lines), 1, (out, err))
        return json.loads(lines[0])

    def task_pull_keys(self):
        return {"state", "configured", "end_to_end", "reason"}


class TestStatusTaskPull(PullDiagnosticsCase):
    def status(self, *extra):
        return self.run_cli(["status", O_PANE, "--show-trust", "--json", *extra])

    def test_status_task_pull_states_and_visibility(self):
        rc, out, err = self.status()
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(set(data["task_pull"]), self.task_pull_keys())
        self.assertEqual(data["task_pull"]["state"], "not_configured")
        self.assertIs(data["task_pull"]["configured"], False)
        self.assertEqual(data["task_pull"]["end_to_end"], "unverified")
        self.assertEqual(data["task_pull"]["reason"], "no_pull_config")

        normal = self.run_cli(["status", O_PANE, "--json"])
        self.assertEqual(normal[0], 0, normal)
        self.assertNotIn("task_pull", self.json_lines(normal[1], normal[2]))

        self.origin_config()
        rc, out, err = self.status("--machine", M)
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"], {
            "state": "configured_unverified", "configured": True,
            "end_to_end": "unverified", "reason": "local_config_unprobed"})

        self.origin_config(remotes={"other": {
            "peer": "target-r", "script": SCRIPT,
            "adapter_pane": ADAPTER, "adapter_terminal_id": "term-helper",
            "key": KEY}})
        rc, out, err = self.status("--machine", M)
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"], {
            "state": "not_configured", "configured": False,
            "end_to_end": "unverified", "reason": "target_not_paired"})

        self.executor_config()
        rc, out, err = self.status()
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"], {
            "state": "configured_unverified", "configured": True,
            "end_to_end": "unverified", "reason": "executor_config_unprobed"})

        bad = os.path.join(self.domain, "herdr-pull.json")
        self.write_json(bad, {"version": 2, "self_peer": "origin-a",
                              "executor_only": False,
                              "remotes": {}, "command": ["bad"]})
        rc, out, err = self.status()
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"], {
            "state": "invalid", "configured": False,
            "end_to_end": "unverified", "reason": "invalid_pull_config"})

        rc, out, err = self.run_cli(["status", O_PANE, "--show-trust",
                                     "--text"])
        self.assertEqual(rc, 0, (out, err))
        self.assertIn("task_pull:", out)

        self.write_json(bad, {"version": 2, "self_peer": "origin-a",
                              "executor_only": False,
                              "remotes": {}, "extra": True})
        rc, out, err = self.status("--machine", M)
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"]["state"], "invalid")
        self.assertEqual(data["task_pull"]["reason"], "invalid_pull_config")


class TestDoctorTaskPull(PullDiagnosticsCase):
    def doctor(self, *extra, env=None):
        return self.run_cli(["doctor", "--task-pull", "--json", *extra],
                            env=env)

    def assert_items(self, items):
        expected = {
            ("origin", "component_version"),
            ("origin", "trust_binding"),
            ("origin", "pairing_config"),
            ("origin", "question_pairing_config"),
            ("executor", "component_version"),
            ("executor", "trust_binding"),
            ("executor", "pairing_config"),
            ("adapter", "adapter_pane"),
            ("adapter", "readback_source"),
            ("adapter", "readback_capacity"),
        }
        self.assertEqual(len(items), len(expected))
        seen = set()
        for item in items:
            self.assertEqual(set(item), {"side", "check", "status",
                                         "reason", "next"})
            self.assertIn(item["side"], {"origin", "executor", "adapter"})
            self.assertIn(item["status"], {"pass", "fail", "unverified"})
            self.assertRegex(item["reason"], REASON_RE)
            self.assertTrue(item["next"])
            self.assertLessEqual(len(item["next"]), 120)
            key = (item["side"], item["check"])
            self.assertNotIn(key, seen)
            seen.add(key)
        self.assertEqual(seen, expected)

    def item(self, data, side, check):
        return next(x for x in data["items"]
                    if x["side"] == side and x["check"] == check)

    def test_missing_config_shape_and_read_only(self):
        before = self.snapshot()
        rc, out, err = self.doctor()
        after = self.snapshot()
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(set(data), {"ok", "task_pull", "items"})
        self.assertIs(data["ok"], True)
        self.assertEqual(set(data["task_pull"]), {
            "state", "configured", "end_to_end", "reason",
            "ready_for_dispatch"})
        self.assertEqual(data["task_pull"], {
            "state": "not_configured", "configured": False,
            "end_to_end": "unverified", "reason": "no_pull_config",
            "ready_for_dispatch": False})
        self.assert_items(data["items"])
        self.assertEqual(
            self.item(data, "origin", "pairing_config")["status"], "fail")
        self.assertEqual(
            self.item(data, "origin", "pairing_config")["reason"],
            "not_configured")
        self.assertEqual(
            self.item(data, "adapter", "adapter_pane")["status"],
            "unverified")
        self.assertEqual(
            self.item(data, "adapter", "readback_capacity")["status"],
            "unverified")
        self.assertEqual(before, after)
        for _machine, args in self.calls:
            self.assertIn(args[:2], {
                ("machine", "list"), ("pane", "get"), ("agent", "get"),
                ("pane", "read"), ("pane", "layout")})

    def test_valid_origin_remote_preflight_and_privacy(self):
        self.origin_config()
        self.question_config()
        self.write_bindings()
        self.panes[ADAPTER]["terminal_id"] = "term-helper"
        before = self.snapshot()
        rc, out, err = self.doctor("--machine", M, "--target", R_PANE)
        after = self.snapshot()
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"]["state"], "configured_unverified")
        self.assertEqual(data["task_pull"]["reason"],
                         "local_config_unprobed")
        self.assert_items(data["items"])
        for side, check in (
                ("origin", "component_version"),
                ("origin", "pairing_config"),
                ("origin", "question_pairing_config"),
                ("executor", "trust_binding"),
                ("adapter", "adapter_pane"),
                ("adapter", "readback_source")):
            self.assertEqual(self.item(data, side, check)["status"], "pass",
                             (side, check, data["items"]))
        self.assertEqual(
            self.item(data, "origin", "pairing_config")["reason"],
            "local_config_valid")
        self.assertEqual(
            self.item(data, "executor", "component_version")["reason"],
            "remote_version_requires_local_check")
        self.assertEqual(
            self.item(data, "executor", "pairing_config")["reason"],
            "executor_local_config_unverified")
        text = out + err
        for secret in (KEY, SCRIPT, "origin-a", "target-r", "term-helper",
                       R_LABEL):
            self.assertNotIn(secret, text)
        self.assertIn((M, ("pane", "layout", "--pane", ADAPTER)),
                      self.calls)
        self.assertEqual(before, after)
        for _machine, args in self.calls:
            self.assertNotEqual(args[:2], ("machine", "status"))
            self.assertNotIn(args[:2], {("pane", "run"),
                                        ("agent", "prompt")})

    def test_invalid_config_reports_invalid(self):
        self.write_json(os.path.join(self.domain, "herdr-pull.json"), {
            "version": 2, "self_peer": "origin-a", "executor_only": False,
            "remotes": {}, "extra": True})
        before = self.snapshot()
        rc, out, err = self.doctor()
        after = self.snapshot()
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"]["state"], "invalid")
        self.assertEqual(data["task_pull"]["reason"], "invalid_pull_config")
        self.assertEqual(
            self.item(data, "origin", "pairing_config")["reason"],
            "config_invalid")
        self.assertEqual(
            self.item(data, "adapter", "adapter_pane")["reason"],
            "config_invalid")
        self.assertEqual(before, after)

    def test_remote_checklist_without_target(self):
        self.origin_config()
        rc, out, err = self.doctor("--machine", M)
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assert_items(data["items"])
        self.assertEqual(
            self.item(data, "executor", "trust_binding")["status"],
            "unverified")
        self.assertEqual(
            self.item(data, "executor", "trust_binding")["reason"],
            "target_pane_required")
        self.assertEqual(
            self.item(data, "executor", "pairing_config")["reason"],
            "executor_local_config_unverified")


class TestExecutorBoundary(PullDiagnosticsCase):
    def doctor(self, *extra, env=None):
        return self.run_cli(["doctor", "--task-pull", "--json", *extra],
                            env=env)

    def test_executor_rejects_remote_diagnostics_and_allows_local(self):
        self.executor_config()
        self.calls.clear()
        rc, out, err = self.run_cli(
            ["status", O_PANE, "--show-trust", "--json", "--machine", M])
        self.assertEqual(rc, 11, (out, err))
        self.assertIn("E_ROUTE_DENIED", out)
        self.assertEqual(self.calls, [])

        rc, out, err = self.run_cli(
            ["doctor", "--task-pull", "--json", "--machine", M])
        self.assertEqual(rc, 11, (out, err))
        self.assertIn("E_ROUTE_DENIED", out)
        self.assertEqual(self.calls, [])

        rc, out, err = self.run_cli(
            ["status", O_PANE, "--show-trust", "--json"])
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        self.assertEqual(data["task_pull"]["state"], "configured_unverified")
        self.assertEqual(data["task_pull"]["reason"],
                         "executor_config_unprobed")
        self.assertTrue(self.calls)
        self.assertTrue(all(machine is None for machine, _ in self.calls))

        rc, out, err = self.run_cli(
            ["doctor", "--task-pull", "--json"],
            env={"HERDR_PANE_ID": R_PANE})
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out, err)
        items = {(x["side"], x["check"]): x for x in data["items"]}
        self.assertEqual(items["origin", "trust_binding"]["status"],
                         "unverified")
        self.assertEqual(items["origin", "trust_binding"]["reason"],
                         "origin_side_check_required")
        self.assertEqual(items["origin", "pairing_config"]["status"],
                         "unverified")
        self.assertEqual(items["origin", "pairing_config"]["reason"],
                         "origin_pairing_on_origin_host")
        self.assertEqual(items["executor", "trust_binding"]["status"], "pass")
        self.assertEqual(items["executor", "trust_binding"]["reason"],
                         "local_target_allowed")
        self.assertEqual(items["executor", "pairing_config"]["status"],
                         "pass")
        self.assertEqual(items["executor", "pairing_config"]["reason"],
                         "executor_config_valid")
        self.assertTrue(all(machine is None for machine, _ in self.calls))

    def test_executor_local_preflight_role_report(self):
        self.executor_config()
        self.calls.clear()
        rc, out, err = self.doctor(env={"HERDR_PANE_ID": R_PANE})
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(all(machine is None for machine, _ in self.calls))
        items = {(x["side"], x["check"]): x for x in self.json_lines(out)["items"]}
        expected = {
            ("origin", "trust_binding"): (
                "unverified", "origin_side_check_required",
                "Run hao doctor --task-pull on the origin host to verify origin trust."),
            ("origin", "pairing_config"): (
                "unverified", "origin_pairing_on_origin_host",
                "Run hao doctor --task-pull on the origin host to verify origin pairing."),
            ("executor", "trust_binding"): (
                "pass", "local_target_allowed", "No action needed."),
            ("executor", "pairing_config"): (
                "pass", "executor_config_valid", "No action needed."),
            ("origin", "component_version"): (
                "pass", "versions_meet_minimum", "No action needed."),
            ("executor", "component_version"): (
                "pass", "versions_meet_minimum", "No action needed."),
            ("adapter", "adapter_pane"): (
                "unverified", "adapter_unconfigured",
                "Configure a paired origin-side adapter pane before dispatching tasks."),
            ("adapter", "readback_capacity"): (
                "unverified", "scrollback_retention_unproven",
                "Verify full-length synthetic frames in the real adapter pane before relying on readback."),
        }
        for key, (status, reason, next_text) in expected.items():
            item = items[key]
            self.assertEqual((item["status"], item["reason"], item["next"]),
                             (status, reason, next_text), key)
        rev_low = (out + err).lower()
        self.assertNotRegex(rev_low, r"grant|authoriz|authoris")
        self.assertNotIn("caller_not_coordinator", out + err)
        self.assertNotIn("target_binding_missing", out + err)
        gets = [a for _, a in self.calls
                if a[:2] in (("pane", "get"), ("agent", "get"))]
        self.assertEqual(gets, [("pane", "get", R_PANE)])
        self.assertIn((None, ("pane", "read", "--help")), self.calls)

        self.calls.clear()
        rc, out, err = self.doctor(env={"HERDR_PANE_ID": O_PANE})
        self.assertEqual(rc, 0, (out, err))
        items = {(x["side"], x["check"]): x for x in self.json_lines(out)["items"]}
        item = items["executor", "trust_binding"]
        self.assertEqual((item["status"], item["reason"], item["next"]), (
            "fail", "target_not_allowed",
            "Check allowed target panes in local pull origins config, then rerun."))
        gets = [a for _, a in self.calls
                if a[:2] in (("pane", "get"), ("agent", "get"))]
        self.assertEqual(gets, [])
        self.assertTrue(all(machine is None for machine, _ in self.calls))

        self.calls.clear()
        rc, out, err = self.doctor(env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        items = {(x["side"], x["check"]): x for x in self.json_lines(out)["items"]}
        item = items["executor", "trust_binding"]
        self.assertEqual((item["status"], item["reason"], item["next"]), (
            "unverified", "target_pane_required",
            "Provide --target with an allowed local executor pane or set HERDR_PANE_ID."))
        gets = [a for _, a in self.calls
                if a[:2] in (("pane", "get"), ("agent", "get"))]
        self.assertEqual(gets, [])

    def test_version_checks_fail_and_unrecognized(self):
        self.origin_config()
        self.subprocess_calls.clear()
        self.herdr_version_text = "herdr 0.9 (also 0.9.10)\n"
        rc, out, err = self.doctor()
        self.assertEqual(rc, 0, (out, err))
        items = {(x["side"], x["check"]): x for x in self.json_lines(out)["items"]}
        for side in ("origin", "executor"):
            item = items[side, "component_version"]
            self.assertEqual(item["status"], "fail")
            self.assertEqual(item["reason"], "version_below_minimum")
            self.assertEqual(item["next"],
                             "Upgrade to python3>=3.9 and herdr>=0.9.5, then rerun.")
        self.assertEqual(len(self.subprocess_calls), 2)
        for cmd, kwargs in self.subprocess_calls:
            self.assertEqual(kwargs, {"capture_output": True, "text": True,
                                      "timeout": 5})
        self.assertCountEqual([cmd for cmd, _ in self.subprocess_calls],
                              [["python3", "--version"],
                               ["herdr", "--version"]])

        self.herdr_version_text = "ok\n"
        rc, out, err = self.doctor()
        self.assertEqual(rc, 0, (out, err))
        items = {(x["side"], x["check"]): x for x in self.json_lines(out)["items"]}
        for side in ("origin", "executor"):
            item = items[side, "component_version"]
            self.assertEqual(item["status"], "unverified")
            self.assertEqual(item["reason"], "version_format_unrecognized")
            self.assertEqual(
                item["next"],
                "Check python3>=3.9 and herdr>=0.9.5 versions manually, then rerun.")


class TestTargetSelector(PullDiagnosticsCase):
    def doctor(self, *extra, env=None):
        return self.run_cli(["doctor", "--task-pull", "--json", *extra],
                            env=env)

    def test_origin_name_target_matches_pane_id(self):
        self.origin_config()
        self.write_bindings()
        direct_rc, direct_out, direct_err = self.doctor(
            "--machine", M, "--target", R_PANE)
        self.assertEqual(direct_rc, 0, (direct_out, direct_err))
        direct = {(x["side"], x["check"]): x
                  for x in self.json_lines(direct_out)["items"]}
        self.calls.clear()
        rc, out, err = self.doctor("--machine", M, "--target", "raven")
        self.assertEqual(rc, 0, (out, err))
        named = {(x["side"], x["check"]): x
                 for x in self.json_lines(out)["items"]}
        self.assertEqual(named["executor", "trust_binding"],
                         direct["executor", "trust_binding"])
        self.assertEqual(named["executor", "trust_binding"]["status"], "pass")
        self.assertEqual(named["executor", "trust_binding"]["reason"],
                         "target_binding_active")
        lists = [(machine, args[:2]) for machine, args in self.calls
                 if args[:2] in (("pane", "list"), ("agent", "list"))]
        self.assertEqual(lists, [(M, ("pane", "list")),
                                 (M, ("agent", "list"))])

    def test_target_selector_errors_do_not_echo_input(self):
        self.origin_config()
        self.write_bindings()
        for selector in ("missing-selector", "ambiguous-selector",
                         "claude"):
            with self.subTest(selector=selector):
                saved = None
                if selector == "ambiguous-selector":
                    saved = {pane: dict(agent)
                             for pane, agent in self.agents.items()}
                    self.agents[R_PANE]["name"] = selector
                    self.agents[O_PANE]["name"] = selector
                try:
                    self.calls.clear()
                    rc, out, err = self.doctor(
                        "--machine", M, "--target", selector)
                finally:
                    if saved is not None:
                        for pane, original in saved.items():
                            self.agents[pane].clear()
                            self.agents[pane].update(original)
                self.assertEqual(rc, 0, (out, err))
                items = {(x["side"], x["check"]): x
                         for x in self.json_lines(out)["items"]}
                item = items["executor", "trust_binding"]
                self.assertEqual((item["status"], item["reason"], item["next"]), (
                    "unverified", "target_selector_not_resolved",
                    "Pass the explicit target pane ID to --target for this target check."))
                self.assertNotIn(selector, out + err)
                self.assertNotIn(R_PANE, out + err)
                self.assertFalse(any(
                    args[:3] in (("pane", "get", selector),
                                 ("agent", "get", selector))
                    for _, args in self.calls))

    def test_local_executor_resolves_name_target_without_remote(self):
        self.executor_config()
        self.calls.clear()
        rc, out, err = self.doctor(
            "--target", "raven", env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        items = {(x["side"], x["check"]): x
                 for x in self.json_lines(out)["items"]}
        item = items["executor", "trust_binding"]
        self.assertEqual((item["status"], item["reason"], item["next"]),
                         ("pass", "local_target_allowed",
                          "No action needed."))
        self.assertTrue(all(machine is None for machine, _ in self.calls))
        gets = [a for _, a in self.calls
                if a[:2] in (("pane", "get"), ("agent", "get"))]
        self.assertEqual(gets, [("pane", "get", R_PANE)])
        lists = [a for _, a in self.calls
                 if a[:2] in (("pane", "list"), ("agent", "list"))]
        self.assertEqual(lists, [("pane", "list"), ("agent", "list")])


if __name__ == "__main__":
    unittest.main()
class TestRoleOption(PullDiagnosticsCase):
    def doctor(self, *extra, env=None):
        return self.run_cli(["doctor", "--task-pull", "--json", *extra],
                            env=env)

    def items(self, out):
        return {(x["side"], x["check"]): x
                for x in self.json_lines(out)["items"]}

    def test_role_executor_missing_config_reports_executor_gaps(self):
        before = self.snapshot()
        self.calls.clear()
        rc, out, err = self.doctor("--role", "executor",
                                   env={"HERDR_PANE_ID": R_PANE})
        after = self.snapshot()
        self.assertEqual(rc, 0, (out, err))
        data = self.json_lines(out)
        self.assertEqual(data["task_pull"]["state"], "not_configured")
        self.assertEqual(data["task_pull"]["reason"], "no_pull_config")
        items = self.items(out)
        expected = {
            ("origin", "trust_binding"): (
                "unverified", "origin_side_check_required",
                "Run hao doctor --task-pull on the origin host to verify origin trust."),
            ("origin", "pairing_config"): (
                "unverified", "origin_pairing_on_origin_host",
                "Run hao doctor --task-pull on the origin host to verify origin pairing."),
            ("executor", "pairing_config"): (
                "fail", "not_configured",
                "Configure local executor herdr-pull.json with executor_only true, then rerun."),
            ("executor", "trust_binding"): (
                "unverified", "executor_pairing_required",
                "Configure local executor herdr-pull.json before checking target allowlists."),
        }
        for key, (status, reason, next_text) in expected.items():
            item = items.get(key, {})
            self.assertEqual((item.get("status"), item.get("reason"),
                              item.get("next")), (status, reason, next_text),
                             key)
        self.assertTrue(all(machine is None for machine, _ in self.calls))
        self.assertFalse(any(args[:2] in (("pane", "get"),
                                          ("agent", "get"))
                             for _, args in self.calls))
        self.assertEqual(before, after)

    def test_role_option_does_not_open_executor_remote(self):
        self.executor_config()
        self.calls.clear()
        before = self.snapshot()
        for role in ("origin", "executor"):
            with self.subTest(role=role):
                rc, out, err = self.run_cli(
                    ["doctor", "--task-pull", "--json", "--machine", M,
                     "--role", role])
                self.assertEqual(rc, 11, (out, err))
                self.assertIn("E_ROUTE_DENIED", out)
        rc, out, err = self.doctor("--role", "bogus")
        self.assertEqual(rc, 2, (out, err))
        self.assertEqual(self.calls, [])
        self.assertEqual(before, self.snapshot())

    def test_role_parser_and_default_without_role_stays_legacy(self):
        parser = self._hao_parser()
        doctor = next(a.choices["doctor"] for a in parser._actions
                      if isinstance(a, getattr(self._argparse(), "_SubParsersAction"))
                      and "doctor" in a.choices)
        action = doctor._option_string_actions.get("--role")
        self.assertIsNotNone(action)
        self.assertEqual(set(action.choices), {"origin", "executor"})
        self.assertIsNone(action.default)
        self.assertTrue(action.help)
        self.assertEqual(action.dest, "role")
        self.assertLessEqual(len(doctor.format_help().splitlines()), 40)
        self.assertTrue(all(a.dest == "help" or bool(a.help)
                            for a in doctor._actions))
        self.assertIsNone(parser.parse_args(["doctor"]).role)
        self.assertEqual(parser.parse_args(
            ["doctor", "--role", "executor"]).role, "executor")

        rc, out, err = self.doctor(env={"HERDR_PANE_ID": R_PANE})
        self.assertEqual(rc, 0, (out, err))
        items = self.items(out)
        legacy = {
            ("origin", "trust_binding"): (
                "fail", "caller_not_coordinator",
                "Run this preflight as an active trusted coordinator on the origin host."),
            ("origin", "pairing_config"): (
                "fail", "not_configured",
                "Configure the v2 task pull pairing file on the origin host."),
            ("executor", "pairing_config"): (
                "unverified", "executor_local_config_unverified",
                "Run hao doctor --task-pull on the executor host to check its local pull config."),
            ("executor", "trust_binding"): (
                "unverified", "target_pane_required",
                "Provide --target with the executor pane or run this preflight on the executor host."),
        }
        for key, (status, reason, next_text) in legacy.items():
            item = items.get(key, {})
            self.assertEqual((item.get("status"), item.get("reason"),
                              item.get("next")), (status, reason, next_text),
                             key)

    def test_role_executor_with_valid_or_invalid_local_config(self):
        for kind in ("origin", "invalid"):
            with self.subTest(kind=kind):
                if kind == "origin":
                    self.origin_config()
                else:
                    self.write_json(
                        os.path.join(self.domain, "herdr-pull.json"), {
                            "version": 2, "self_peer": "origin-a",
                            "executor_only": False, "remotes": {},
                            "extra": True})
                before = self.snapshot()
                self.calls.clear()
                rc, out, err = self.doctor(
                    "--role", "executor", env={"HERDR_PANE_ID": R_PANE})
                self.assertEqual(rc, 0, (out, err))
                items = self.items(out)
                listing = items.get(("executor", "pairing_config"), {})
                self.assertEqual(
                    (listing.get("status"), listing.get("reason"),
                     listing.get("next")),
                    ("fail", "config_invalid",
                     "Repair local herdr-pull.json to a valid executor_only configuration, then rerun."))
                trust = items.get(("executor", "trust_binding"), {})
                self.assertEqual(
                    (trust.get("status"), trust.get("reason")),
                    ("unverified", "executor_pairing_required"))
                for key in (("origin", "trust_binding"),
                            ("origin", "pairing_config")):
                    self.assertEqual(items.get(key, {}).get("status"),
                                     "unverified", key)
                self.assertFalse(any(
                    args[:2] in (("pane", "get"), ("agent", "get"))
                    and args[-1:] == (R_PANE,)
                    for _, args in self.calls))
                self.assertEqual(before, self.snapshot())

    @staticmethod
    def _argparse():
        import argparse
        return argparse

    @staticmethod
    def _hao_parser():
        return hao.build_parser()
class TestRoleConfigConflict(PullDiagnosticsCase):
    def doctor(self, *extra, env=None):
        return self.run_cli(["doctor", "--task-pull", "--json", *extra],
                            env=env)

    def items(self, out):
        return {(x["side"], x["check"]): x
                for x in self.json_lines(out)["items"]}

    def test_role_executor_conflict_skips_remote_adapter_probes(self):
        entry = {"peer": "target-r", "script": SCRIPT,
                 "adapter_pane": ADAPTER,
                 "adapter_terminal_id": "term-helper", "key": KEY}
        second = {"peer": "target-r2", "script": SCRIPT,
                  "adapter_pane": "w9:p18",
                  "adapter_terminal_id": "term-helper-2",
                  "key": "2" * 64}
        configurations = ("single", "multi", "invalid")
        for kind in configurations:
            with self.subTest(kind=kind):
                if kind == "single":
                    self.origin_config(remotes={M: entry})
                elif kind == "multi":
                    self.origin_config(remotes={M: entry,
                                                "lab2": second})
                else:
                    self.write_json(
                        os.path.join(self.domain, "herdr-pull.json"), {
                            "version": 2, "self_peer": "origin-a",
                            "executor_only": False, "remotes": {},
                            "extra": True})
                before = self.snapshot()
                self.calls.clear()
                rc, out, err = self.doctor(
                    "--role", "executor", env={"HERDR_PANE_ID": R_PANE})
                self.assertEqual(rc, 0, (out, err))
                items = self.items(out)
                listing = items.get(("executor", "pairing_config"), {})
                self.assertEqual((listing.get("status"),
                                  listing.get("reason")),
                                 ("fail", "config_invalid"))
                pane_item = items.get(("adapter", "adapter_pane"), {})
                self.assertEqual(
                    (pane_item.get("status"), pane_item.get("reason"),
                     pane_item.get("next")),
                    ("unverified", "role_config_mismatch",
                     "Repair local herdr-pull.json to an executor_only configuration, then rerun."))
                capacity = items.get(("adapter", "readback_capacity"), {})
                self.assertEqual(
                    (capacity.get("status"), capacity.get("reason"),
                     capacity.get("next")),
                    ("unverified", "role_config_mismatch",
                     "Repair local herdr-pull.json first; scrollback retention is still unverified."))
                self.assertEqual(
                    [c for c in self.calls if c[0] is not None], [])
                self.assertEqual(
                    [c for c in self.calls
                     if c[1][:2] in (("pane", "get"), ("pane", "layout"))],
                    [])
                self.assertEqual(before, self.snapshot())

    def test_role_executor_non_conflict_and_origin_remote_preserved(self):
        self.origin_config()
        self.write_bindings()
        self.calls.clear()
        rc, out, err = self.doctor("--machine", M, "--target", R_PANE)
        self.assertEqual(rc, 0, (out, err))
        items = self.items(out)
        self.assertEqual(items["adapter", "adapter_pane"]["status"], "pass")
        self.assertEqual(items["adapter", "readback_capacity"]["status"],
                         "unverified")
        self.assertTrue(any(
            machine == M and args[:3] == ("pane", "get", ADAPTER)
            for machine, args in self.calls))
        self.assertTrue(any(
            machine == M and args[:3] == ("pane", "layout", "--pane")
            and args[-1] == ADAPTER for machine, args in self.calls))

        self.executor_config()
        self.calls.clear()
        rc, out, err = self.doctor(
            "--role", "executor", env={"HERDR_PANE_ID": R_PANE})
        self.assertEqual(rc, 0, (out, err))
        items = self.items(out)
        self.assertEqual(
            items.get(("adapter", "adapter_pane"), {}).get("reason"),
            "adapter_unconfigured")
        self.assertEqual(
            items.get(("adapter", "readback_capacity"), {}).get("reason"),
            "scrollback_retention_unproven")

        os.unlink(os.path.join(self.domain, "herdr-pull.json"))
        self.calls.clear()
        rc, out, err = self.doctor(
            "--role", "executor", env={"HERDR_PANE_ID": R_PANE})
        self.assertEqual(rc, 0, (out, err))
        items = self.items(out)
        self.assertEqual(
            items.get(("adapter", "adapter_pane"), {}).get("reason"),
            "adapter_unconfigured")
        self.assertEqual(
            items.get(("adapter", "readback_capacity"), {}).get("reason"),
            "scrollback_retention_unproven")
        self.assertEqual(
            [c for c in self.calls
             if c[1][:2] in (("pane", "get"), ("pane", "layout"))],
            [])
