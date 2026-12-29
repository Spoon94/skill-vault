import contextlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from types import SimpleNamespace
from unittest import mock

_loader = SourceFileLoader(
    "hao", os.path.join(os.path.dirname(__file__), "..", "..", "hao",
                        "scripts", "hao"))
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

_ENV_KEYS = ("HAO_STATE_DIR", "HERDR_PANE_ID", "HERDR_ENV",
             "HERDR_WORKSPACE_ID", "HAO_EGRESS_CONFIG", "HAO_ABORT_ALLOW")


def _scrub_env():
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    for key in _ENV_KEYS:
        os.environ.pop(key, None)
    return saved


def _restore_env(saved):
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def run_cli(argv, env=None, stdin_obj=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    if env:
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    patches = []
    if stdin_obj is not None:
        patches.append(mock.patch.object(hao.sys, "stdin", stdin_obj))
    for p in patches:
        p.start()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = hao.main(argv)
    except SystemExit as exc:
        rc = exc.code
    finally:
        for p in reversed(patches):
            p.stop()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
    return rc, out.getvalue(), err.getvalue()


def base_config():
    return {
        "schema_version": 1,
        "revision": 1,
        "contract_id": "c-20261221-v1",
        "expires_at": "2099-12-22T00:00:00Z",
        "allowed_recipients": ["birch", "alder"],
        "deny_terms": ["ProjectHelios"],
        "high_side_inputs": {
            "allowed_intents": ["inspect_failure"],
            "allowed_ref_domains": ["ref://local-readonly/"],
        },
        "release_tickets": [{
            "id": "formatcheck",
            "recipient": "birch",
            "group": "demoimport",
            "slot": 1,
            "body": "The demo import format is ready.",
        }],
        "slot_contract": {
            "allow_templates": ["task"],
            "allowed_scopes": ["checkout"],
            "recipient_scopes": {"birch": ["checkout"]},
            "allowed_paths": ["src/checkout/"],
            "allowed_root_causes": ["null_deref"],
            "no_raw_numbers": True,
            "allow_number_whitelist": ["403", "404"],
            "max_slot_chars": 160,
            "max_card_chars": 600,
            "max_releases_per_thread": 3,
            "max_followups": 2,
        },
    }


class World:
    def __init__(self, panes=None, agents=None, widths=None,
                 machine_status=(0, "{}", ""), pane_list_rc=0,
                 agent_list_rc=0, read_help_rc=0,
                 read_help_text="Options: --source recent-unwrapped --lines N"):
        self.panes = {None: [dict(p) for p in (panes or [])]}
        self.agents = {None: [dict(a) for a in (agents or [])]}
        self.widths = dict(widths or {})
        self.machine_status = machine_status
        self.pane_list_rc = pane_list_rc
        self.agent_list_rc = agent_list_rc
        self.read_help_rc = read_help_rc
        self.read_help_text = read_help_text
        self.calls = []
        self.prompts = []
        self.body_reads = []

    def fake(self, args, machine=None):
        a = list(args)
        self.calls.append((machine, tuple(a)))
        if a[:2] == ["machine", "status"]:
            return self.machine_status
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps({"result": {"machines": []}}), ""
        if a[:2] == ["pane", "list"]:
            if self.pane_list_rc:
                return 8, "", "offline"
            return 0, json.dumps({"result": {"panes": self.panes.get(
                machine, [])}}), ""
        if a[:2] == ["agent", "list"]:
            if self.agent_list_rc:
                return 8, "", "offline"
            return 0, json.dumps({"result": {"agents": self.agents.get(
                machine, [])}}), ""
        if a[:3] == ["pane", "read", "--help"]:
            if self.read_help_rc:
                return 8, "", "offline"
            return 0, self.read_help_text, ""
        if a[:2] == ["pane", "read"]:
            self.body_reads.append((machine, tuple(a)))
            return 0, "SENSITIVE-PANE-BODY", ""
        if a[:2] == ["pane", "layout"]:
            pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
            width = self.widths.get((machine, pane_id),
                                    self.widths.get(pane_id, 100))
            if width is None:
                return 1, "", "no layout"
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane_id, "rect": {"width": width}}]}}}), ""
        if a[:2] == ["agent", "prompt"]:
            self.prompts.append((machine, tuple(a)))
            return 0, "{}", ""
        return 0, "{}", ""

    def mutating_calls(self):
        bad = []
        for _m, a in self.calls:
            if a[:3] == ("pane", "rename", a[2] if len(a) > 2 else ""):
                bad.append(a)
            if a[:2] in (("agent", "rename"), ("agent", "prompt"),
                         ("pane", "close")):
                bad.append(a)
        return bad


def trusted_world(label="hao-cedar-techlead-#trusted", pane="w1:p1",
                  name="cedar", status="idle", width=100, **kwargs):
    panes = [{"pane_id": pane, "label": label, "agent": "agent",
              "cwd": "repo"}]
    agents = [{"pane_id": pane, "name": name, "agent_status": status}]
    widths = {pane: width}
    return World(panes=panes, agents=agents, widths=widths, **kwargs)


class DoctorBoundaryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.conf_dir = os.path.join(self.tmp.name, "cfg")
        os.makedirs(self.conf_dir, mode=0o700)
        os.chmod(self.conf_dir, 0o700)
        self.conf_path = os.path.join(self.conf_dir, "egress.json")
        self.write_config(base_config())
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.trust_root = os.path.join(self.tmp.name, "trust-root")
        os.makedirs(self.state, mode=0o700)
        os.chmod(self.state, 0o700)
        self._saved_trust_env = {
            key: os.environ.get(key)
            for key in ("HAO_TRUST_DIR", "HAO_TRUST_DOMAIN")}
        for key in self._saved_trust_env:
            os.environ.pop(key, None)
        self._saved_env = _scrub_env()
        self.base_env = {
            "HAO_STATE_DIR": self.state,
            "HAO_TRUST_DIR": self.trust_root,
            "HAO_TRUST_DOMAIN": "local",
            "HERDR_PANE_ID": None,
            "HERDR_ENV": "1",
            "HERDR_WORKSPACE_ID": None,
            "HAO_EGRESS_CONFIG": self.conf_path,
            "HAO_ABORT_ALLOW": None,
        }
        self.ok_run = SimpleNamespace(returncode=0, stdout="ok", stderr="")

    def tearDown(self):
        _restore_env(self._saved_env)
        for key, value in self._saved_trust_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        try:
            if os.path.isdir(self.state):
                os.chmod(self.state, 0o700)
            for root, dirs, files in os.walk(self.tmp.name):
                for name in dirs:
                    os.chmod(os.path.join(root, name), 0o700)
                for name in files:
                    os.chmod(os.path.join(root, name), 0o600)
        except OSError:
            pass
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False

    def control_dir(self):
        return os.path.join(self.trust_root, "local")

    def write_config(self, cfg, mode=0o600):
        with open(self.conf_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        os.chmod(self.conf_path, mode)

    def run_doctor(self, world, argv, env=None):
        e = dict(self.base_env)
        if env:
            e.update(env)
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake), \
                mock.patch.object(hao.subprocess, "run",
                                  return_value=self.ok_run):
            return run_cli(argv, e)

    def json_doctor(self, world, argv=("doctor", "--boundary", "--json"),
                    env=None):
        rc, out, err = self.run_doctor(world, list(argv), env=env)
        data = json.loads(out.strip().splitlines()[-1])
        return rc, data, err

    def status_by_name(self, boundary):
        return {c["name"]: c["status"] for c in boundary["checks"]}


class TestDoctorBoundary(DoctorBoundaryCase):
    def test_boundary_flag_is_parsed_and_help_documents_it(self):
        parser = hao.build_parser()
        args = parser.parse_args(["doctor", "--boundary", "--json"])
        self.assertTrue(args.boundary)
        self.assertFalse(parser.parse_args(["doctor"]).boundary)
        doctor = next(a for a in parser._actions
                      if getattr(a, "choices", None)
                      and "doctor" in a.choices)
        self.assertIn("--boundary",
                      doctor.choices["doctor"].format_help())

    def test_local_valid_boundary_shape_and_read_only(self):
        world = trusted_world()
        rc, data, err = self.json_doctor(world)
        self.assertEqual(rc, 0, err)
        self.assertTrue(data["ok"])
        b = data["boundary"]
        self.assertEqual(b["state"], "valid")
        self.assertEqual(b["scope"],
                         "hao_only_remote_disk_isolated_not_pane_acl")
        self.assertEqual(b["trusted_pane_count"], 1)
        statuses = self.status_by_name(b)
        self.assertEqual(set(statuses), {
            "profile_reachable", "trusted_labels_and_presence",
            "trusted_pane_width_ge_80", "read_source_recent_unwrapped",
            "egress_config_valid", "session_audit_writable",
            "os_profile_isolation",
        })
        self.assertEqual(statuses["profile_reachable"], "pass")
        self.assertEqual(statuses["trusted_labels_and_presence"], "pass")
        self.assertEqual(statuses["trusted_pane_width_ge_80"], "pass")
        self.assertEqual(statuses["read_source_recent_unwrapped"], "pass")
        self.assertEqual(statuses["egress_config_valid"], "pass")
        self.assertEqual(statuses["session_audit_writable"], "pass")
        self.assertEqual(statuses["os_profile_isolation"], "unverified")
        self.assertEqual(world.prompts, [])
        self.assertEqual(world.body_reads, [])
        self.assertEqual(world.mutating_calls(), [])
        for _m, call in world.calls:
            if call[:2] == ("pane", "read"):
                self.assertEqual(call[2], "--help")
        text = json.dumps(data)
        self.assertNotIn("hao-cedar-techlead-#trusted", text)
        self.assertNotIn("SENSITIVE-PANE-BODY", text)
        audit = os.path.join(self.state, "boundary-audit.jsonl")
        self.assertFalse(os.path.exists(audit))

    def test_without_boundary_flag_keeps_legacy_output_and_calls(self):
        world = trusted_world()
        rc, data, err = self.json_doctor(world, ("doctor", "--json"))
        self.assertEqual(rc, 0, err)
        self.assertNotIn("boundary", data)
        names = [c["name"] for c in data["checks"]]
        self.assertEqual(names, ["python3", "herdr", "HERDR_ENV",
                                 "state dir", "ledger"])
        self.assertEqual(world.prompts, [])
        self.assertEqual(world.body_reads, [])
        self.assertFalse(any(a[:2] == ("pane", "read")
                             for _m, a in world.calls))

    def test_inactive_when_no_trusted_pane_and_no_config(self):
        world = World(panes=[
            {"pane_id": "w1:p1", "label": "hao-birch-developer",
             "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"}])
        rc, data, err = self.json_doctor(
            world, env={"HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc, 0, err)
        b = data["boundary"]
        self.assertEqual(b["state"], "inactive")
        self.assertEqual(b["trusted_pane_count"], 0)
        statuses = self.status_by_name(b)
        self.assertEqual(statuses["trusted_labels_and_presence"], "pass")
        self.assertEqual(statuses["trusted_pane_width_ge_80"], "pass")
        self.assertEqual(statuses["egress_config_valid"], "pass")
        self.assertFalse(os.path.exists(os.path.join(
            self.state, "boundary-audit.jsonl")))

    def test_missing_and_invalid_config_blocks_when_trusted(self):
        # Default mode: missing approval config alone does not block
        shutil.rmtree(self.state, ignore_errors=True)
        world = trusted_world()
        rc, data, _err = self.json_doctor(world, env={"HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc, 0, _err)
        b = data["boundary"]
        self.assertEqual(b["state"], "valid", b)
        self.assertEqual(b.get("mode"), "default")
        self.assertEqual(self.status_by_name(b)["egress_config_valid"], "pass")
        self.assertEqual(world.prompts, [])
        self.assertFalse(os.path.exists(os.path.join(self.state, ".boundary-egress")))

        # Enhanced mode: expired or malformed live config blocks (env present)
        for name, patch in (
                ("expired", {"expires_at": "2020-01-01T00:00:00Z"}),
                ("bad_key", {"unexpected": True})):
            with self.subTest(name=name):
                world = trusted_world()
                cfg = base_config()
                cfg.update(patch)
                self.write_config(cfg)
                rc, data, _err = self.json_doctor(world, env={})
                self.assertEqual(rc, 0, _err)
                b = data["boundary"]
                self.assertEqual(b["state"], "blocked")
                self.assertEqual(
                    self.status_by_name(b)["egress_config_valid"], "fail")
                self.assertEqual(world.prompts, [])
        # Empty-string HAO_EGRESS_CONFIG key also activates enhanced fail-closed
        self.write_config(base_config())
        world = trusted_world()
        rc, data, _err = self.json_doctor(world, env={"HAO_EGRESS_CONFIG": ""})
        self.assertEqual(rc, 0)
        self.assertEqual(data["boundary"]["state"], "blocked")
        self.write_config(base_config())

    def test_config_permissions_are_checked(self):
        world = trusted_world()
        os.chmod(self.conf_path, 0o644)
        rc, data, _err = self.json_doctor(world)
        self.assertEqual(rc, 0)
        self.assertEqual(data["boundary"]["state"], "blocked")
        self.assertEqual(self.status_by_name(
            data["boundary"])["egress_config_valid"], "fail")
        os.chmod(self.conf_path, 0o600)
        os.chmod(self.conf_dir, 0o755)
        rc, data, _err = self.json_doctor(world)
        self.assertEqual(data["boundary"]["state"], "blocked")
        self.assertEqual(self.status_by_name(
            data["boundary"])["egress_config_valid"], "fail")
        os.chmod(self.conf_dir, 0o700)

    def test_invalid_and_inactive_trusted_labels_block(self):
        cases = [
            ("no_role", "hao-raven-#trusted", "raven", "idle", 0),
            ("bad_role", "hao-raven-unknownrole-#trusted", "raven", "idle", 0),
            ("uppercase", "hao-raven-analyst-#TRUSTED", "raven", "idle", 0),
            ("duplicate", "hao-raven-analyst-#trusted-#trusted",
             "raven", "idle", 0),
            ("unadopted", "hao-raven-analyst-#trusted", "cedar", "idle", 1),
            ("offline", "hao-raven-analyst-#trusted", "raven", "exited", 1),
        ]
        for name, label, agent_name, status, count in cases:
            with self.subTest(name=name):
                world = trusted_world(label=label, pane="w1:p3",
                                      name=agent_name, status=status)
                rc, data, _err = self.json_doctor(world)
                self.assertEqual(rc, 0)
                b = data["boundary"]
                self.assertEqual(b["state"], "blocked")
                self.assertEqual(
                    self.status_by_name(b)["trusted_labels_and_presence"],
                    "fail")
                self.assertEqual(b["trusted_pane_count"], count)
                self.assertEqual(world.prompts, [])

    def test_trusted_width_gate_80_passes_79_and_unknown_fail(self):
        for width, want_status, want_state in (
                (80, "pass", "valid"),
                (79, "fail", "blocked"),
                (None, "fail", "blocked")):
            with self.subTest(width=width):
                world = trusted_world(width=width)
                rc, data, _err = self.json_doctor(world)
                self.assertEqual(rc, 0)
                b = data["boundary"]
                self.assertEqual(
                    self.status_by_name(b)["trusted_pane_width_ge_80"],
                    want_status)
                self.assertEqual(b["state"], want_state)
                self.assertEqual(world.body_reads, [])

    def test_read_source_capability_pass_fail_unverified(self):
        for rc_h, text, expected, state in (
                (0, "--source recent-unwrapped", "pass", "valid"),
                (0, "--source visible", "fail", "blocked"),
                (8, "", "unverified", "valid")):
            with self.subTest(expected=expected):
                world = trusted_world(read_help_rc=rc_h,
                                      read_help_text=text)
                rc, data, _err = self.json_doctor(world)
                self.assertEqual(rc, 0)
                b = data["boundary"]
                self.assertEqual(
                    self.status_by_name(b)["read_source_recent_unwrapped"],
                    expected)
                self.assertEqual(b["state"], state)
                self.assertEqual(world.body_reads, [])
                self.assertEqual(world.prompts, [])

    def test_audit_writability_modes_and_existing_file(self):
        os.makedirs(self.control_dir(), mode=0o700, exist_ok=True)
        os.chmod(self.control_dir(), 0o700)
        audit = os.path.join(self.control_dir(), "boundary-audit.jsonl")
        with open(audit, "w", encoding="utf-8") as fh:
            fh.write("")
        os.chmod(audit, 0o600)
        rc, data, _err = self.json_doctor(trusted_world())
        self.assertEqual(rc, 0)
        self.assertEqual(
            self.status_by_name(data["boundary"])["session_audit_writable"],
            "pass")
        os.chmod(audit, 0o644)
        rc, data, _err = self.json_doctor(trusted_world())
        self.assertEqual(rc, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["boundary"]["state"], "blocked")
        self.assertEqual(
            self.status_by_name(data["boundary"])["session_audit_writable"],
            "fail")
        os.chmod(audit, 0o600)
        os.chmod(self.control_dir(), 0o755)
        rc, data, _err = self.json_doctor(trusted_world())
        self.assertEqual(rc, 0)
        self.assertEqual(
            self.status_by_name(data["boundary"])["session_audit_writable"],
            "fail")
        os.chmod(self.control_dir(), 0o700)

    def test_audit_target_missing_state_dir_checks_parent(self):
        shutil.rmtree(self.state)
        rc, data, _err = self.json_doctor(trusted_world())
        self.assertEqual(rc, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(
            self.status_by_name(data["boundary"])["session_audit_writable"],
            "pass")
        self.assertFalse(os.path.exists(self.state))

    def test_boundary_mode_does_not_cleanup_ledger(self):
        old = {
            "shortid": "aaaaaaaaaaaa", "status": "done", "updated": 0,
            "created": 0, "target": "w1:p1", "machine": None,
        }
        rec_path = os.path.join(self.state, "aaaaaaaaaaaa.json")
        with open(rec_path, "w", encoding="utf-8") as fh:
            json.dump(old, fh)
        with open(rec_path, "rb") as fh:
            before_bytes = fh.read()
        rc, data, _err = self.json_doctor(trusted_world())
        self.assertEqual(rc, 0)
        self.assertEqual(data["boundary"]["state"], "valid")
        self.assertTrue(os.path.exists(rec_path))
        self.assertFalse(os.path.exists(os.path.join(
            self.state, ".boundary.lock")))
        rc, data2, _err = self.json_doctor(
            trusted_world(), ("doctor", "--json"))
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(rec_path))
        with open(rec_path, "rb") as fh:
            self.assertEqual(fh.read(), before_bytes)
        rc, _out, _err = self.run_doctor(
            trusted_world(), ["clean", "--ttl", "0", "--json"])
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(rec_path))

    def test_remote_boundary_counts_only_remote_panes(self):
        world = World(panes=[
            {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
             "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w1:p1", "name": "cedar",
                     "agent_status": "idle"}],
            widths={"w1:p1": 100})
        world.panes["lab"] = [
            {"pane_id": "w2:p3", "label": "hao-raven-analyst-#trusted",
             "agent": "agent", "cwd": "repo"}]
        world.agents["lab"] = [
            {"pane_id": "w2:p3", "name": "raven", "agent_status": "idle"}]
        world.widths[("lab", "w2:p3")] = 112
        rc, data, err = self.json_doctor(
            world, ("doctor", "--machine", "lab", "--boundary", "--json"))
        self.assertEqual(rc, 0, err)
        self.assertTrue(data["ok"])
        self.assertEqual(data["checks"][0]["name"], "machine")
        self.assertTrue(data["checks"][0]["ok"])
        b = data["boundary"]
        self.assertEqual(b["state"], "valid")
        self.assertEqual(b["trusted_pane_count"], 1)
        self.assertEqual(self.status_by_name(b)["trusted_pane_width_ge_80"],
                         "pass")
        self.assertIn(("lab", ("pane", "layout", "--pane", "w2:p3")),
                      world.calls)
        self.assertNotIn(("lab", ("pane", "layout", "--pane", "w1:p1")),
                         world.calls)
        self.assertEqual(world.prompts, [])
        self.assertEqual(world.body_reads, [])

    def test_remote_unreachable_still_returns_7_and_blocked_boundary(self):
        world = World(machine_status=(1, "", '{"error":{"code":"unknown_machine"}}'))
        rc, data, err = self.json_doctor(
            world, ("doctor", "--machine", "lab", "--boundary", "--json"))
        self.assertEqual(rc, 7)
        self.assertFalse(data["ok"])
        b = data["boundary"]
        self.assertEqual(b["state"], "blocked")
        self.assertEqual(self.status_by_name(b)["profile_reachable"], "fail")
        self.assertEqual(world.prompts, [])
        self.assertFalse(any(a[:2] in (("pane", "list"), ("pane", "read"))
                             for _m, a in world.calls))
        self.assertIn("hao doctor:", err)

    def test_same_result_isolated_and_labeled_pane_environments(self):
        results = []
        for env in ({"HERDR_PANE_ID": None, "HERDR_ENV": "1"},
                    {"HERDR_PANE_ID": "w2:p1", "HERDR_ENV": "1"}):
            world = trusted_world()
            world.widths["w2:p1"] = 120
            rc, data, err = self.json_doctor(world, env=env)
            self.assertEqual(rc, 0, err)
            self.assertTrue(data["ok"])
            results.append(data["boundary"])
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]["state"], "valid")
        self.assertEqual(results[0]["trusted_pane_count"], 1)
        for key in _ENV_KEYS:
            self.assertIsNone(os.environ.get(key))

    def test_text_output_prints_boundary_without_sensitive_details(self):
        world = trusted_world()
        rc, out, err = self.run_doctor(
            world, ["doctor", "--boundary"])
        self.assertEqual(rc, 0, err)
        self.assertIn("boundary: valid", out)
        self.assertIn("trusted_pane_count=1", out)
        self.assertIn("os_profile_isolation: unverified", out)
        self.assertNotIn("hao-cedar-techlead-#trusted", out)
        self.assertNotIn("SENSITIVE-PANE-BODY", out)
        self.assertNotIn(self.tmp.name, out)
        self.assertEqual(world.prompts, [])
        self.assertEqual(world.body_reads, [])

    def test_missing_pane_list_blocks_and_never_prompts(self):
        world = trusted_world(pane_list_rc=8)
        rc, data, _err = self.json_doctor(world)
        self.assertEqual(rc, 0)
        b = data["boundary"]
        self.assertEqual(b["state"], "blocked")
        statuses = self.status_by_name(b)
        self.assertEqual(statuses["profile_reachable"], "fail")
        self.assertEqual(statuses["trusted_labels_and_presence"], "fail")
        self.assertEqual(statuses["trusted_pane_width_ge_80"], "fail")
        self.assertEqual(world.prompts, [])
        self.assertEqual(world.body_reads, [])


if __name__ == "__main__":
    unittest.main()
