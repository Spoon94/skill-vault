import contextlib
import io
import json
import os
import shutil
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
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


def run_cli(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    if env:
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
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
    return rc, out.getvalue(), err.getvalue()


class World:
    """Offline herdr stub with mutable pane labels and agent names."""

    def __init__(self, panes=None, agents=None, profiles=None, widths=None,
                 fail_pane_rename=False, ws="w2"):
        self.panes = [dict(p) for p in (panes or [])]
        self.agents = [dict(a) for a in (agents or [])]
        self.profiles = profiles or []
        self.widths = widths or {}
        self.fail_pane_rename = fail_pane_rename
        self.ws = ws
        self.calls = []

    def _pane(self, pane_id):
        for p in self.panes:
            if p["pane_id"] == pane_id:
                return p
        return None

    def _agent(self, pane_id):
        for a in self.agents:
            if a.get("pane_id") == pane_id:
                return a
        return None

    def fake(self, args, machine=None):
        a = list(args)
        self.calls.append((machine, tuple(a)))
        if a[:2] == ["machine", "status"]:
            return 0, "{}", ""
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps(self.profiles), ""
        if a[:2] == ["workspace", "list"]:
            return 0, json.dumps({"result": {"workspaces": [
                {"workspace_id": self.ws, "label": "project"}]}}), ""
        if a[:2] == ["pane", "list"]:
            return 0, json.dumps({"result": {"panes": self.panes}}), ""
        if a[:2] == ["agent", "list"]:
            return 0, json.dumps({"result": {"agents": self.agents}}), ""
        if a[:2] == ["pane", "get"]:
            pane = self._pane(a[2])
            if pane is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            return 0, json.dumps({"result": {"pane": pane}}), ""
        if a[:2] == ["agent", "get"]:
            ag = self._agent(a[2])
            if ag is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            return 0, json.dumps({"result": {"agent": {
                "name": ag.get("name"),
                "agent_status": ag.get("agent_status", "idle")}}}), ""
        if a[:2] == ["pane", "rename"]:
            if self.fail_pane_rename:
                return 1, "", '{"error":{"code":"server_error"}}'
            pane = self._pane(a[2])
            if pane is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            pane["label"] = a[3]
            return 0, "", ""
        if a[:2] == ["agent", "rename"]:
            ag = self._agent(a[2])
            if ag is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            ag["name"] = a[3]
            return 0, "", ""
        if a[:2] == ["pane", "layout"]:
            pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
            width = self.widths.get((machine, pane_id),
                                    self.widths.get(pane_id))
            if width is None:
                return 0, "{}", ""
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane_id, "rect": {"width": width}}]}}}), ""
        return 0, "{}", ""

    def renames(self, kind=None):
        out = []
        for _m, a in self.calls:
            if a[:2] in (("pane", "rename"), ("agent", "rename")):
                if kind is None or a[:2] == kind:
                    out.append(a)
        return out

    def reset(self):
        self.calls = []


class TrustCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.base_env = {
            "HAO_STATE_DIR": self.state,
            "HERDR_PANE_ID": None,
            "HERDR_ENV": None,
            "HERDR_WORKSPACE_ID": None,
            "HAO_EGRESS_CONFIG": None,
            "HAO_ABORT_ALLOW": None,
        }
        self._saved_env = _scrub_env()
        os.environ["HAO_STATE_DIR"] = self.state

    def tearDown(self):
        _restore_env(self._saved_env)
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False

    def run_world(self, world, argv, env=None, patch_gate=None):
        e = dict(self.base_env)
        if env:
            e.update(env)
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake):
            if patch_gate is None:
                return run_cli(argv, e)
            with mock.patch.object(hao, "_trust_gate", patch_gate):
                return run_cli(argv, e)

    def policy_payload(self, out):
        return json.loads(out.strip().splitlines()[-1])


class TestLabelIntegration(TrustCase):
    def test_label_role_and_member_presence(self):
        self.assertEqual(hao.label_role("hao-raven-analyst-#trusted"),
                         "analyst")
        self.assertEqual(hao.label_role("hao-birch-developer"), "developer")
        self.assertIsNone(hao.label_role("hao-raven-#trusted"))
        self.assertEqual(
            hao._member_presence("hao-raven-analyst-#trusted",
                                 {"name": "raven", "agent_status": "idle"}),
            "online")
        self.assertEqual(
            hao._member_presence("hao-raven-analyst-#trusted",
                                 {"name": "birch", "agent_status": "idle"}),
            "unadopted")
        self.assertEqual(
            hao._member_presence("hao-raven-analyst-#trusted", None),
            "offline")


class TestTrustAuthorization(TrustCase):
    def test_both_flags_exit_2_without_writes(self):
        world = World(panes=[{"pane_id": "w2:p9", "label": "",
                              "agent": "agent", "cwd": "repo"}])
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--untrusted", "--json"])
        self.assertEqual(rc, 2)
        self.assertEqual(world.renames(), [])
        data = json.loads(out.strip())
        self.assertFalse(data["ok"])
        self.assertEqual(data["exit"], 2)

    def test_managed_pane_and_non_tty_reject_trust_authority(self):
        world = World(
            panes=[{"pane_id": "w2:p9", "label": "",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "alder",
                     "agent_status": "idle"}])
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertEqual(world.renames(), [])
        world.reset()
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"])
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertEqual(world.renames(), [])

    def test_wrong_confirmation_rejected_through_gate(self):
        world = World(
            panes=[{"pane_id": "w2:p9", "label": "",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "alder",
                     "agent_status": "idle"}])
        gate = mock.Mock(return_value="E_TRUST_AUTHORITY")
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertEqual(world.renames(), [])
        gate.assert_called_once()
        self.assertEqual(gate.call_args[0][1:4],
                         ("w2:p9", "raven", "analyst"))

    def test_local_grant_positive_and_json_fields(self):
        world = World(
            panes=[{"pane_id": "w2:p9", "label": "",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "alder",
                     "agent_status": "idle"}])
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["label"], "hao-raven-analyst-#trusted")
        self.assertEqual(data["trust_marker"], "trusted")
        self.assertEqual(data["effective_trust"], "trusted")
        self.assertEqual(data["trust_state"], "active")
        self.assertEqual(world._pane("w2:p9")["label"],
                         "hao-raven-analyst-#trusted")
        self.assertEqual(world._agent("w2:p9")["name"], "raven")
        self.assertEqual(len(world.renames(("pane", "rename"))), 1)
        self.assertEqual(len(world.renames(("agent", "rename"))), 1)
        gate.assert_called_once()

    def test_remote_grant_width_gate(self):
        def make_world(width):
            return World(
                panes=[{"pane_id": "w2:p3", "label": "",
                        "agent": "agent", "cwd": "repo"}],
                agents=[{"pane_id": "w2:p3", "name": "alder",
                         "agent_status": "idle"}],
                widths={("lab", "w2:p3"): width})

        world = make_world(112)
        rc, out, err = self.run_world(
            world, ["name", "w2:p3", "raven", "--role", "analyst",
                    "--trusted", "--machine", "lab", "--json"],
            patch_gate=mock.Mock(return_value=None))
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["trust_state"], "active")
        self.assertEqual(world._pane("w2:p3")["label"],
                         "hao-raven-analyst-#trusted")
        self.assertEqual(len(world.renames(("pane", "rename"))), 1)
        for width in (38, 79, None):
            with self.subTest(width=width):
                world = make_world(width)
                rc, out, err = self.run_world(
                    world, ["name", "w2:p3", "raven", "--role", "analyst",
                            "--trusted", "--machine", "lab", "--json"],
                    patch_gate=mock.Mock(return_value=None))
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_CHANNEL_DENIED")
                self.assertEqual(world.renames(), [])

    def test_dry_run_trusted_previews_without_gate_or_write(self):
        world = World(
            panes=[{"pane_id": "w2:p9", "label": "",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "alder",
                     "agent_status": "idle"}])
        gate = mock.Mock(side_effect=AssertionError("gate must not run"))
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--dry-run", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["label"], "hao-raven-analyst-#trusted")
        self.assertEqual(data["trust_state"], "active")
        self.assertEqual(world.renames(), [])
        gate.assert_not_called()

    def test_untrusted_revoke_restores_plain_label(self):
        world = World(
            panes=[{"pane_id": "w2:p9",
                    "label": "hao-raven-analyst-#trusted",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "raven",
                     "agent_status": "idle"}])
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "raven", "--untrusted", "--json"],
            patch_gate=gate)
        self.assertEqual(rc, 0, err)
        gate.assert_called_once()
        data = json.loads(out.strip())
        self.assertEqual(data["label"], "hao-raven-analyst")
        self.assertEqual(data["role"], "analyst")
        self.assertEqual(data["trust_marker"], None)
        self.assertEqual(data["effective_trust"], "untrusted")
        self.assertEqual(data["trust_state"], "absent")
        self.assertEqual(world._pane("w2:p9")["label"], "hao-raven-analyst")

    def test_untrusted_can_rename_and_change_role(self):
        world = World(
            panes=[{"pane_id": "w2:p9",
                    "label": "hao-raven-analyst-#trusted",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "raven",
                     "agent_status": "idle"}])
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "birch", "--role", "developer",
                    "--untrusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, err)
        gate.assert_called_once()
        self.assertEqual(world._pane("w2:p9")["label"],
                         "hao-birch-developer")
        self.assertEqual(world._agent("w2:p9")["name"], "birch")


class TestTrustLifecycleGuards(TrustCase):
    def trusted_world(self, label="hao-raven-analyst-#trusted",
                      agent_name="raven"):
        return World(
            panes=[{"pane_id": "w2:p9", "label": label,
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": agent_name,
                     "agent_status": "idle"}])

    def test_name_on_trusted_pane_requires_untrusted(self):
        commands = [
            ["name", "w2:p9", "birch", "--role", "developer"],
            ["name", "w2:p9", "birch", "--role", "developer", "--force"],
            ["name", "w2:p9", "raven", "--role", "reviewer"],
            ["name", "w2:p9", "raven", "--role", "analyst", "--trusted"],
            ["name", "w2:p9", "birch", "--dry-run"],
        ]
        for argv in commands:
            with self.subTest(argv=argv):
                world = self.trusted_world()
                rc, out, err = self.run_world(world, argv + ["--json"])
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(world.renames(), [])

    def test_name_on_unadopted_trusted_also_guarded(self):
        world = self.trusted_world(agent_name="birch")
        rc, out, err = self.run_world(
            world, ["name", "w2:p9", "birch", "--json"])
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assertEqual(world.renames(), [])

    def test_clear_on_trusted_pane_rejected_even_force(self):
        for argv in (["clear", "w2:p9"], ["clear", "w2:p9", "--force"],
                     ["clear", "w2:p9", "--dry-run"]):
            with self.subTest(argv=argv):
                world = self.trusted_world()
                rc, out, err = self.run_world(world, argv + ["--json"])
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(world.renames(), [])

    def test_formation_precheck_rejects_whole_batch(self):
        world = World(
            panes=[
                {"pane_id": "w2:p1", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p2", "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p3", "label": "hao-hawk-reviewer",
                 "agent": "agent", "cwd": "repo"},
            ],
            agents=[
                {"pane_id": "w2:p1", "name": "alder",
                 "agent_status": "idle"},
                {"pane_id": "w2:p2", "name": "raven",
                 "agent_status": "idle"},
                {"pane_id": "w2:p3", "name": "hawk",
                 "agent_status": "idle"},
            ])
        argv = ["formation", "compact",
                "coordinator=w2:p1", "architect=w2:p2", "worker=w2:p3",
                "--names", "cedar,alder,birch", "--json"]
        rc, out, err = self.run_world(world, argv)
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assertEqual(world.renames(), [])
        world.reset()
        rc, out, err = self.run_world(world, argv + ["--force"])
        self.assertEqual(rc, 11)
        self.assertEqual(world.renames(), [])

    def test_restore_strips_online_and_unadopted_trusted(self):
        world = World(
            panes=[
                {"pane_id": "w2:p1", "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p2",
                 "label": "hao-birch-developer-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            agents=[
                {"pane_id": "w2:p1", "name": "raven",
                 "agent_status": "idle"},
                {"pane_id": "w2:p2", "name": "oldname",
                 "agent_status": "idle"},
            ])
        rc, out, err = self.run_world(
            world, ["restore", "w2", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertTrue(data["ok"])
        self.assertEqual(data["restored"], 2)
        self.assertEqual(data["failed"], 0)
        self.assertEqual(world._pane("w2:p1")["label"], "hao-raven-analyst")
        self.assertEqual(world._pane("w2:p2")["label"], "hao-birch-developer")
        self.assertEqual(world._agent("w2:p1")["name"], "raven")
        self.assertEqual(world._agent("w2:p2")["name"], "birch")
        pane_labels = [a[3] for a in world.renames(("pane", "rename"))]
        self.assertFalse(any("#" in label for label in pane_labels))

    def test_restore_dry_run_is_preview_only(self):
        world = World(
            panes=[{"pane_id": "w2:p1",
                    "label": "hao-raven-analyst-#trusted",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p1", "name": "old",
                     "agent_status": "idle"}])
        rc, out, err = self.run_world(
            world, ["restore", "w2", "--dry-run", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertTrue(data["ok"])
        self.assertEqual(data["restored"], 1)
        self.assertEqual(world.renames(), [])
        self.assertEqual(world._pane("w2:p1")["label"],
                         "hao-raven-analyst-#trusted")

    def test_restore_strip_failure_never_reports_success(self):
        world = World(
            panes=[{"pane_id": "w2:p1",
                    "label": "hao-raven-analyst-#trusted",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p1", "name": "raven",
                     "agent_status": "idle"}],
            fail_pane_rename=True)
        rc, out, err = self.run_world(
            world, ["restore", "w2", "--json"])
        self.assertEqual(rc, 6)
        data = json.loads(out.strip())
        self.assertFalse(data["ok"])
        self.assertEqual(data["restored"], 0)
        self.assertEqual(data["failed"], 1)
        self.assertEqual(len(world.renames(("agent", "rename"))), 0)
        self.assertEqual(world._pane("w2:p1")["label"],
                         "hao-raven-analyst-#trusted")

    def test_restore_no_adopt_and_shell_only_strip_marker(self):
        world = World(
            panes=[
                {"pane_id": "w2:p1", "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p2",
                 "label": "hao-birch-developer-#trusted",
                 "agent": None, "cwd": "repo"},
            ],
            agents=[{"pane_id": "w2:p1", "name": "raven",
                     "agent_status": "idle"}])
        rc, out, err = self.run_world(
            world, ["restore", "w2", "--no-adopt", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertTrue(data["ok"])
        self.assertEqual(data["restored"], 0)
        self.assertEqual(data["shell_only"], 1)
        self.assertEqual(data["named"], 1)
        self.assertEqual(world._pane("w2:p1")["label"], "hao-raven-analyst")
        self.assertEqual(world._pane("w2:p2")["label"], "hao-birch-developer")
        self.assertEqual(world.renames(("agent", "rename")), [])


class TestShowTrust(TrustCase):
    def make_world(self):
        return World(
            panes=[
                {"pane_id": "w2:p1", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p2", "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p3", "label": "hao-birch-developer-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p4", "label": "hao-hawk-reviewer-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p5", "label": "hao-alder-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p6", "label": "hao-cedar-TechLead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p7", "label": "plain",
                 "agent": "agent", "cwd": "repo"},
            ],
            agents=[
                {"pane_id": "w2:p1", "name": "alder",
                 "agent_status": "idle"},
                {"pane_id": "w2:p2", "name": "raven",
                 "agent_status": "idle"},
                {"pane_id": "w2:p3", "name": "oldname",
                 "agent_status": "idle"},
                {"pane_id": "w2:p5", "name": "alder",
                 "agent_status": "idle"},
                {"pane_id": "w2:p6", "name": "cedar",
                 "agent_status": "idle"},
            ])

    def test_list_show_trust_states_and_invalid_labels(self):
        world = self.make_world()
        rc, out, err = self.run_world(
            world, ["list", "w2", "--show-trust", "--json"])
        self.assertEqual(rc, 0, err)
        rows = {p["pane_id"]: p for p in json.loads(out)["panes"]}
        self.assertEqual(set(rows), {"w2:p1", "w2:p2", "w2:p3", "w2:p4",
                                     "w2:p5", "w2:p6"})
        self.assertEqual(rows["w2:p1"]["trust_state"], "absent")
        self.assertEqual(rows["w2:p1"]["effective_trust"], "untrusted")
        self.assertIsNone(rows["w2:p1"]["trust_marker"])
        self.assertEqual(rows["w2:p2"]["trust_state"], "active")
        self.assertEqual(rows["w2:p2"]["effective_trust"], "trusted")
        self.assertEqual(rows["w2:p2"]["trust_marker"], "trusted")
        self.assertEqual(rows["w2:p3"]["trust_state"], "unadopted")
        self.assertEqual(rows["w2:p3"]["effective_trust"], "untrusted")
        self.assertEqual(rows["w2:p4"]["trust_state"], "stale")
        self.assertEqual(rows["w2:p5"]["trust_state"], "invalid")
        self.assertIsNone(rows["w2:p5"]["role"])
        self.assertEqual(rows["w2:p6"]["trust_state"], "invalid")
        self.assertIn((None, ("agent", "list")), world.calls)

    def test_list_show_trust_with_status_adds_presence(self):
        world = self.make_world()
        rc, out, err = self.run_world(
            world, ["list", "w2", "--status", "--show-trust", "--json"])
        self.assertEqual(rc, 0, err)
        rows = {p["pane_id"]: p for p in json.loads(out)["panes"]}
        self.assertEqual(rows["w2:p2"]["presence"], "online")
        self.assertEqual(rows["w2:p3"]["presence"], "unadopted")
        self.assertEqual(rows["w2:p4"]["presence"], "offline")

    def test_list_without_show_trust_is_unchanged(self):
        world = World(
            panes=[
                {"pane_id": "w2:p1", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p2", "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            agents=[{"pane_id": "w2:p2", "name": "raven",
                     "agent_status": "idle"}])
        rc, out, err = self.run_world(world, ["list", "w2", "--json"])
        self.assertEqual(rc, 0, err)
        panes = json.loads(out)["panes"]
        self.assertEqual(len(panes), 2)
        for row in panes:
            self.assertNotIn("trust_marker", row)
            self.assertNotIn("effective_trust", row)
            self.assertNotIn("trust_state", row)
        self.assertEqual(
            [a for _m, a in world.calls],
            [("pane", "list", "--workspace", "w2")])

    def test_list_all_machines_show_trust(self):
        world = World(
            panes=[], profiles=[{"id": "m1", "label": "lab",
                                 "enabled": True}], ws="w2")
        local_panes = [
            {"pane_id": "w2:p1", "label": "hao-raven-analyst-#trusted",
             "agent": "agent", "cwd": "repo"},
        ]
        lab_panes = [
            {"pane_id": "w2:p1", "label": "hao-birch-developer-#trusted",
             "agent": "agent", "cwd": "repo"},
        ]
        def fake(args, machine=None):
            a = list(args)
            world.calls.append((machine, tuple(a)))
            if a[:3] == ["machine", "list", "--json"]:
                return 0, json.dumps(world.profiles), ""
            if a[:2] == ["workspace", "list"]:
                return 0, json.dumps({"result": {"workspaces": [
                    {"workspace_id": "w2", "label": "project"}]}}), ""
            if a[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {
                    "panes": local_panes if machine is None else lab_panes}}), ""
            if a[:2] == ["agent", "list"]:
                if machine is None:
                    agents = [{"pane_id": "w2:p1", "name": "raven",
                               "agent_status": "idle"}]
                else:
                    agents = [{"pane_id": "w2:p1", "name": "other",
                               "agent_status": "idle"}]
                return 0, json.dumps({"result": {"agents": agents}}), ""
            return 0, "{}", ""
        with mock.patch.object(hao, "run_herdr", side_effect=fake):
            rc, out, err = run_cli(
                ["list", "--all-machines", "--show-trust", "--project",
                 "project", "--json"], self.base_env)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        rows = {(p["machine"], p["pane_id"]): p for p in data["panes"]}
        self.assertEqual(rows[("local", "w2:p1")]["trust_state"], "active")
        self.assertEqual(rows[("lab", "w2:p1")]["trust_state"], "unadopted")

    def test_status_show_trust_states(self):
        world = self.make_world()
        expected = {
            "w2:p1": "absent",
            "w2:p2": "active",
            "w2:p3": "unadopted",
            "w2:p4": "stale",
            "w2:p5": "invalid",
            "w2:p6": "invalid",
        }
        for pane_id, state in expected.items():
            with self.subTest(pane_id=pane_id):
                rc, out, err = self.run_world(
                    world, ["status", pane_id, "--show-trust", "--json"])
                self.assertEqual(rc, 0, err)
                data = json.loads(out.strip())
                self.assertEqual(data["trust_state"], state)
                self.assertEqual(
                    data["effective_trust"],
                    "trusted" if state == "active" else "untrusted")

    def test_status_without_show_trust_keeps_old_keys(self):
        world = World(
            panes=[{"pane_id": "w2:p1", "label": "hao-alder-developer",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p1", "name": "alder",
                     "agent_status": "idle"}])
        rc, out, err = self.run_world(
            world, ["status", "w2:p1", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertNotIn("trust_marker", data)
        self.assertNotIn("effective_trust", data)
        self.assertNotIn("trust_state", data)

    def test_label_drift_is_recomputed_every_call(self):
        world = World(
            panes=[{"pane_id": "w2:p1",
                    "label": "hao-raven-analyst-#trusted",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p1", "name": "raven",
                     "agent_status": "idle"}])
        rc, out, err = self.run_world(
            world, ["status", "w2:p1", "--show-trust", "--json"])
        self.assertEqual(json.loads(out)["trust_state"], "active")
        world._pane("w2:p1")["label"] = "hao-raven-analyst"
        rc, out, err = self.run_world(
            world, ["status", "w2:p1", "--show-trust", "--json"])
        self.assertEqual(json.loads(out)["trust_state"], "absent")
        self.assertEqual(json.loads(out)["effective_trust"], "untrusted")
        world._pane("w2:p1")["label"] = "hao-raven-analyst-#trusted"
        world._agent("w2:p1")["name"] = "birch"
        rc, out, err = self.run_world(
            world, ["status", "w2:p1", "--show-trust", "--json"])
        data = json.loads(out)
        self.assertEqual(data["trust_state"], "unadopted")
        self.assertEqual(data["effective_trust"], "untrusted")

    def test_egress_config_and_audit_files_do_not_affect_trust(self):
        world = World(
            panes=[{"pane_id": "w2:p1",
                    "label": "hao-raven-analyst-#trusted",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p1", "name": "raven",
                     "agent_status": "idle"}])
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        audit_path = os.path.join(self.state, "boundary-audit.jsonl")
        with open(audit_path, "w", encoding="utf-8") as fh:
            fh.write("")
        os.chmod(audit_path, 0o600)
        for env in ({"HAO_EGRESS_CONFIG": os.path.join(
                        self.tmp.name, "missing.json")},
                    {"HAO_EGRESS_CONFIG": None}):
            with self.subTest(env=env):
                rc, out, err = self.run_world(
                    world, ["status", "w2:p1", "--show-trust", "--json"],
                    env=env)
                self.assertEqual(rc, 0, err)
                self.assertEqual(json.loads(out)["trust_state"], "active")


class TestTrustRevokeAuthorization(TrustCase):
    def revoke_world(self):
        return World(
            panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p9",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p9", "name": "raven",
                 "agent_status": "idle"},
            ])

    def test_revoke_trust_requires_human_unlabeled_terminal(self):
        cases = [("managed_agent", {"HERDR_PANE_ID": "w1:p1"}),
                 ("non_tty", {"HERDR_PANE_ID": None})]
        for name, env in cases:
            with self.subTest(case=name):
                world = self.revoke_world()
                stdin = types.SimpleNamespace(
                    isatty=lambda: False, readline=lambda *a, **k: "")
                with mock.patch.object(hao.sys, "stdin", stdin):
                    rc, out, err = self.run_world(
                        world,
                        ["name", "w2:p9", "hawk", "--role", "analyst",
                         "--untrusted", "--json"], env=env)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(
                    self.policy_payload(out)["error_code"],
                    "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])
                self.assertEqual(world._pane("w2:p9")["label"],
                                 "hao-raven-analyst-#trusted")
                self.assertEqual(world._agent("w2:p9")["name"], "raven")


if __name__ == "__main__":
    unittest.main()
