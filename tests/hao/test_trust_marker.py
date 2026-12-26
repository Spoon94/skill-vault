import contextlib
import io
import json
import os
import shlex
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


_ENV_KEYS = ("HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
             "HERDR_PANE_ID", "HERDR_ENV",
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


DEFAULT_PROFILES = [
    {"id": "lab", "label": "lab", "target": "labhost", "session": "lab",
     "enabled": True},
    {"id": "lab2", "label": "lab2", "target": "lab2host", "session": "lab2",
     "enabled": True},
    {"id": "Build machine", "label": "Build machine", "target": "buildhost",
     "session": "build", "enabled": True},
]


class World:
    """Offline herdr stub with mutable pane labels and agent names."""

    provide_default_identity = True

    def __init__(self, panes=None, agents=None, profiles=None, widths=None,
                 fail_pane_rename=False, ws="w2"):
        self.panes = [dict(p) for p in (panes or [])]
        self.agents = [dict(a) for a in (agents or [])]
        self.profiles = ([dict(p) for p in DEFAULT_PROFILES]
                         if profiles is None else profiles)
        self.widths = widths or {}
        self.fail_pane_rename = fail_pane_rename
        self.ws = ws
        self.calls = []
        if self.provide_default_identity:
            kinds = {}
            for obj in self.panes:
                pane_id = obj.get("pane_id")
                kind = obj.get("agent")
                if (isinstance(pane_id, str) and pane_id
                        and isinstance(kind, str) and kind):
                    kinds[pane_id] = kind
            for obj in self.panes + self.agents:
                pane_id = obj.get("pane_id")
                if not isinstance(pane_id, str) or not pane_id:
                    continue
                kind = kinds.get(pane_id) or obj.get("agent")
                if not isinstance(kind, str) or not kind:
                    kind = "claude"
                if "terminal_id" not in obj:
                    obj["terminal_id"] = "term-" + pane_id.replace(":", "_")
                if "agent_session" not in obj:
                    obj["agent_session"] = {
                        "source": "herdr:" + kind, "agent": kind,
                        "kind": "id",
                        "value": "sess-" + pane_id.replace(":", "_")}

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
            obj = dict(ag)
            obj.setdefault("agent_status", "idle")
            return 0, json.dumps({"result": {"agent": obj}}), ""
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
        self.trust_root = os.path.join(self.tmp.name, "trust-root")
        self.base_env = {
            "HAO_STATE_DIR": self.state,
            "HAO_TRUST_DIR": self.trust_root,
            "HAO_TRUST_DOMAIN": "local",
            "HERDR_PANE_ID": None,
            "HERDR_ENV": None,
            "HERDR_WORKSPACE_ID": None,
            "HAO_EGRESS_CONFIG": None,
            "HAO_ABORT_ALLOW": None,
        }
        self._saved_env = _scrub_env()
        os.environ["HAO_STATE_DIR"] = self.state
        os.environ["HAO_TRUST_DIR"] = self.trust_root
        os.environ["HAO_TRUST_DOMAIN"] = "local"

    def tearDown(self):
        _restore_env(self._saved_env)
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False

    def reset_state(self):
        shutil.rmtree(self.state, ignore_errors=True)
        parent = os.path.dirname(self.state)
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)
        shutil.rmtree(self.trust_root, ignore_errors=True)

    def seed_human_grant(self, world, pane, name, role, fresh=True):
        """Seed one binding through the normal human grant write flow."""
        if fresh:
            self.reset_state()
        pane_obj = world._pane(pane)
        old_label = pane_obj.get("label") if isinstance(pane_obj, dict) else None
        if isinstance(old_label, str) and "#trusted" in old_label:
            pane_obj["label"] = ""
        saved_calls = world.calls
        world.calls = []
        argv = ["name", pane, name, "--role", role, "--trusted", "--json"]
        e = dict(self.base_env)
        patches = [
            mock.patch.object(hao, "run_herdr", side_effect=world.fake),
            mock.patch.object(hao, "_trust_gate",
                              mock.Mock(return_value=None)),
        ]
        for hao_name, world_name in (
                ("_os_process_info", "os_info"),
                ("_os_direct_children", "os_children"),
                ("_os_process_pane_env_values", "os_env_values")):
            if hasattr(world, world_name):
                patches.append(mock.patch.object(
                    hao, hao_name, side_effect=getattr(world, world_name)))
        with tempfile.TemporaryDirectory() as lock_root:
            os.chmod(lock_root, 0o700)
            patches.append(mock.patch.object(
                hao, "_trust_lock_root", return_value=lock_root))
            with contextlib.ExitStack() as stack:
                for patch in patches:
                    stack.enter_context(patch)
                rc, out, err = run_cli(argv, e)
        if rc != 0:
            raise AssertionError(
                f"seed human grant failed: rc={rc} out={out!r} err={err!r}")
        if isinstance(old_label, str) and "#trusted" in old_label:
            pane_obj["label"] = old_label
        world.calls = saved_calls
        if hasattr(world, "os_probe_calls"):
            world.os_probe_calls = []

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


class FullWorld:
    """Offline herdr + OS process-table stub with real field shapes."""

    def __init__(self):
        self.panes = []
        self.agents = []
        self.process_info = {}
        self.processes = {}
        self.os_env = {}
        self.calls = []
        self.profiles = [dict(p) for p in DEFAULT_PROFILES]
        self.widths = {}
        self.hooks = []
        self.after_hooks = []
        self.agent_rename_mode = None
        self.pane_rename_mode = None
        self.machine_status_error = None
        self.pane_overrides = {}
        self.agent_overrides = {}
        self.fail_info_pids = set()
        self.fail_children = False
        self.os_probe_calls = []
        self.ws = "w1"
        self._next_pid = 5000
        self.tool_pid = None
        self.app_pid = None
        self.me = None

    def alloc_pid(self):
        self._next_pid += 1
        return self._next_pid

    def add_process(self, pid, ppid, start, elapsed=100, comm="proc"):
        node = {"pid": pid, "ppid": ppid, "start": start,
                "elapsed": elapsed, "comm": comm, "name": comm}
        self.processes[pid] = node
        return node

    def add_pane(self, pane_id, label="", workspace="w1", kind="claude",
                 name="alder", status="idle", shell_pid=None,
                 agent_pid=None, herdr_pid=None, agent_fields=None,
                 foreground=None, with_herdr=True, shell_start=None,
                 agent_start=None, shell_elapsed=100, agent_elapsed=90):
        if shell_pid is None:
            shell_pid = self.alloc_pid()
        if agent_pid is None:
            agent_pid = self.alloc_pid()
        if herdr_pid is None:
            herdr_pid = self.alloc_pid()
        pane = {"pane_id": pane_id, "workspace_id": workspace,
                "label": label, "agent": kind, "cwd": "repo"}
        agent = {
            "pane_id": pane_id,
            "workspace_id": workspace,
            "name": name,
            "agent": kind,
            "agent_status": status,
            "terminal_id": "term-" + pane_id.replace(":", "_"),
            "agent_session": {
                "source": "herdr:" + kind,
                "agent": kind,
                "kind": "id",
                "value": "sess-" + pane_id.replace(":", "_"),
            },
        }
        if agent_fields:
            agent.update(agent_fields)
        self.panes.append(pane)
        self.agents.append(agent)
        if foreground is None:
            foreground = [{"pid": agent_pid, "name": kind,
                           "argv0": kind}]
        self.process_info[pane_id] = {
            "pane_id": pane_id,
            "shell_pid": shell_pid,
            "foreground_process_group_id": agent_pid,
            "tty": None,
            "foreground_processes": [dict(x) for x in foreground],
        }
        self.add_process(
            agent_pid, shell_pid,
            agent_start or "2026-12-22 10:00:01", agent_elapsed, kind)
        self.add_process(
            shell_pid, herdr_pid if with_herdr else 1,
            shell_start or "2026-12-22 10:00:00", shell_elapsed, "-zsh")
        if with_herdr:
            self.add_process(herdr_pid, 1, "2026-12-22 09:00:00", 2000,
                             "herdr")
        return {
            "pane": pane, "agent": agent, "pane_id": pane_id,
            "shell_pid": shell_pid, "agent_pid": agent_pid,
            "herdr_pid": herdr_pid,
        }

    def connect_caller(self, agent_pid, tool_pid=None, app_pid=None,
                       tool_comm="sh", app_comm="app-server"):
        me = os.getpid()
        if tool_pid is None:
            tool_pid = self.alloc_pid()
        self.me = me
        self.tool_pid = tool_pid
        self.app_pid = app_pid
        self.add_process(me, tool_pid, "2026-12-22 10:05:00", 10,
                         "python3")
        if app_pid is None:
            self.add_process(tool_pid, agent_pid, "2026-12-22 10:05:01",
                             11, tool_comm)
        else:
            self.add_process(tool_pid, app_pid, "2026-12-22 10:05:01",
                             11, tool_comm)
            self.add_process(app_pid, agent_pid, "2026-12-22 10:05:02",
                             12, app_comm)

    def _pane(self, pane_id):
        for pane in self.panes:
            if pane["pane_id"] == pane_id:
                return pane
        return None

    def _agent(self, pane_id):
        for agent in self.agents:
            if agent.get("pane_id") == pane_id:
                return agent
        return None

    def os_info(self, pid):
        self.os_probe_calls.append(("info", pid))
        if pid in self.fail_info_pids:
            return None
        node = self.processes.get(pid)
        return dict(node) if node is not None else None

    def os_children(self, parent_pid):
        self.os_probe_calls.append(("children", parent_pid))
        if self.fail_children:
            return None
        return [dict(node) for node in self.processes.values()
                if node.get("ppid") == parent_pid]

    def os_env_values(self, pid):
        self.os_probe_calls.append(("env", pid))
        if pid not in self.os_env:
            return None
        value = self.os_env[pid]
        if value is None:
            return None
        return set(value)

    def _respond(self, a, machine):
        if a[:2] == ["machine", "status"]:
            if self.machine_status_error:
                return 1, "", self.machine_status_error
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
            obj = dict(pane)
            if a[2] in self.pane_overrides:
                obj.update(self.pane_overrides[a[2]])
            return 0, json.dumps({"result": {"pane": obj}}), ""
        if a[:2] == ["agent", "get"]:
            agent = self._agent(a[2])
            if agent is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            obj = dict(agent)
            if a[2] in self.agent_overrides:
                obj.update(self.agent_overrides[a[2]])
            return 0, json.dumps({"result": {"agent": obj}}), ""
        if a[:2] == ["pane", "process-info"]:
            pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
            info = self.process_info.get(pane_id)
            if info is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            return 0, json.dumps({"result": {"process_info": info}}), ""
        if a[:2] == ["agent", "rename"]:
            if self.agent_rename_mode == "fail":
                return 1, "", '{"error":{"code":"server_error"}}'
            if self.agent_rename_mode == "timeout":
                return 8, "", ""
            agent = self._agent(a[2])
            if agent is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            agent["name"] = a[3]
            return 0, "", ""
        if a[:2] == ["pane", "rename"]:
            if self.pane_rename_mode == "fail":
                return 1, "", '{"error":{"code":"server_error"}}'
            if self.pane_rename_mode == "timeout_not_written":
                return 8, "", ""
            pane = self._pane(a[2])
            if pane is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            pane["label"] = a[3]
            if self.pane_rename_mode == "timeout_written":
                return 8, "", ""
            return 0, "", ""
        if a[:2] == ["pane", "layout"]:
            pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
            width = self.widths.get((machine, pane_id),
                                    self.widths.get(pane_id))
            if width is None:
                return 0, "{}", ""
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane_id,
                 "rect": {"width": width}}]}}}), ""
        return 0, "{}", ""

    def fake(self, args, machine=None):
        a = list(args)
        self.calls.append((machine, tuple(a)))
        for hook in list(self.hooks):
            hook(self, a, machine)
        result = self._respond(a, machine)
        for hook in list(self.after_hooks):
            hook(self, a, machine)
        return result

    def renames(self, kind=None):
        out = []
        for _machine, call in self.calls:
            if call[:2] in (("pane", "rename"), ("agent", "rename")):
                if kind is None or call[:2] == kind:
                    out.append(call)
        return out

    def call_args(self):
        return [call for _machine, call in self.calls]


class TestDelegatedTrustGrant(TrustCase):
    MANAGED_ENV = {"HERDR_PANE_ID": "w1:p1"}

    def run_full(self, world, argv, env=None, patch_gate=None):
        e = dict(self.base_env)
        if env:
            e.update(env)
        if patch_gate is None:
            gate = mock.Mock(
                side_effect=AssertionError("human gate must not run"))
        else:
            gate = patch_gate
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake), \
                mock.patch.object(hao, "_os_process_info",
                                  side_effect=world.os_info), \
                mock.patch.object(hao, "_os_direct_children",
                                  side_effect=world.os_children), \
                mock.patch.object(hao, "_os_process_pane_env_values",
                                  side_effect=world.os_env_values), \
                mock.patch.object(hao, "_trust_gate", gate):
            return run_cli(argv, e)

    def standard(self, caller_role="analyst", caller_status="idle",
                 caller_kind="claude", caller_name="raven",
                 target_name="alder", target_label="",
                 target_status="idle", target_kind="claude",
                 caller_fields=None, target_fields=None,
                 caller_foreground=None, target_foreground=None):
        world = FullWorld()
        seed_status = (caller_status if caller_status in
                       ("idle", "working", "done", "blocked") else "idle")
        caller = world.add_pane(
            "w1:p1", label=f"hao-{caller_name}-{caller_role}-#trusted",
            workspace="w1", kind=caller_kind, name=caller_name,
            status=seed_status, agent_fields=caller_fields,
            foreground=caller_foreground)
        target = world.add_pane(
            "w2:p9", label=target_label, workspace="w2",
            kind=target_kind, name=target_name, status=target_status,
            agent_fields=target_fields, foreground=target_foreground)
        world.connect_caller(caller["agent_pid"], tool_comm="sh")
        self.seed_human_grant(world, "w1:p1", caller_name, caller_role)
        if caller_status != seed_status:
            caller["agent"]["agent_status"] = caller_status
        return world, caller, target

    def grant_args(self, name="birch", role="analyst", extra=()):
        return ["name", "w2:p9", name, "--role", role, "--trusted",
                *extra, "--json"]

    def assert_policy(self, rc, out, code):
        self.assertEqual(rc, 11, out)
        self.assertEqual(self.policy_payload(out)["error_code"], code)

    def test_managed_success_returns_granted_by_and_ordered_writes(self):
        world, caller, target = self.standard()
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV,
            patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertTrue(data["ok"])
        self.assertEqual(data["label"], "hao-birch-analyst-#trusted")
        self.assertEqual(data["trust_state"], "active")
        self.assertEqual(data["granted_by"], "agent:raven")
        self.assertEqual(world._pane("w2:p9")["label"],
                         "hao-birch-analyst-#trusted")
        self.assertEqual(world._agent("w2:p9")["name"], "birch")
        gate.assert_not_called()
        writes = world.renames()
        self.assertEqual(
            writes,
            [("agent", "rename", "w2:p9", "birch"),
             ("pane", "rename", "w2:p9", "hao-birch-analyst-#trusted")])
        self.assertFalse(os.path.exists(
            os.path.join(self.state, "boundary-audit.jsonl")))

    def test_managed_reads_exact_real_shaped_metadata(self):
        world, caller, target = self.standard()
        for pane in (caller, target):
            self.assertIn("workspace_id", pane["pane"])
            self.assertIn("agent", pane["agent"])
            self.assertIn("terminal_id", pane["agent"])
            self.assertIn("agent_session", pane["agent"])
        self.assertNotIn("id", target["agent"])
        self.assertNotIn("pid", target["agent"])
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV)
        self.assertEqual(rc, 0, (out, err))

    def test_mac_env_omitted_still_passes_ppid_chain(self):
        world, caller, target = self.standard()
        self.assertEqual(world.os_env, {})
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:raven")

    def test_ancestor_env_conflict_rejected(self):
        world, caller, target = self.standard()
        world.os_env[world.tool_pid] = {"w1:p2"}
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV)
        self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
        self.assertEqual(world.renames(), [])

    def test_caller_process_tree_outside_or_wrong_seat_rejected(self):
        with self.subTest(case="other_seat_shell"):
            world, caller, target = self.standard()
            other = world.add_pane(
                "w1:p2", label="hao-cedar-developer", workspace="w1",
                kind="claude", name="cedar")
            world.connect_caller(other["agent_pid"])
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])
        with self.subTest(case="detached_herdr_pid_one"):
            world, caller, target = self.standard()
            world.processes[caller["shell_pid"]]["ppid"] = 1
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])
        with self.subTest(case="os_probe_failure"):
            world, caller, target = self.standard()
            world.fail_info_pids.add(world.tool_pid)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])

    def test_process_info_and_candidate_anomalies(self):
        caller_cases = (
            ("missing_shell", lambda w, c: w.process_info["w1:p1"].update(
                shell_pid=None)),
            ("zero_shell", lambda w, c: w.process_info["w1:p1"].update(
                shell_pid=0)),
            ("negative_shell", lambda w, c: w.process_info["w1:p1"].update(
                shell_pid=-5)),
            ("pane_mismatch", lambda w, c: w.process_info["w1:p1"].update(
                pane_id="w1:pX")),
            ("command_failure", lambda w, c: w.process_info.update(
                {"w1:p1": None})),
            ("zero_candidates", lambda w, c: w.processes[c["agent_pid"]].update(
                comm="other", name="other")),
            ("multiple_candidates", lambda w, c: w.add_process(
                w.alloc_pid(), c["shell_pid"], "2026-12-22 10:00:02", 50,
                "claude")),
        )
        for label, mutate in caller_cases:
            with self.subTest(caller=label):
                world, caller, target = self.standard()
                mutate(world, caller)
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])
        for label, mutate in (
            ("target_missing_shell", lambda w, t: w.process_info[
                "w2:p9"].update(shell_pid=None)),
            ("target_command_failure", lambda w, t: w.process_info.update(
                {"w2:p9": None})),
            ("target_shell_missing", lambda w, t: w.processes.pop(
                t["shell_pid"])),
            ("target_zero_candidates", lambda w, t: w.processes[
                t["agent_pid"]].update(comm="other", name="other")),
            ("target_multiple_candidates", lambda w, t: w.add_process(
                w.alloc_pid(), t["shell_pid"], "2026-12-22 10:00:02", 50,
                "claude")),
            ("target_agent_not_child", lambda w, t: w.processes[
                t["agent_pid"]].update(ppid=12345)),
        ):
            with self.subTest(target=label):
                world, caller, target = self.standard()
                mutate(world, target)
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])

    def test_foreground_processes_order_not_used_for_candidate(self):
        world = FullWorld()
        caller = world.add_pane(
            "w1:p1", label="hao-raven-analyst-#trusted", workspace="w1",
            kind="claude", name="raven", foreground=[])
        self.seed_human_grant(world, "w1:p1", "raven", "analyst")
        caf = world.alloc_pid()
        world.processes[caf] = {
            "pid": caf, "ppid": caller["agent_pid"],
            "start": "2026-12-22 10:00:02", "elapsed": 50,
            "comm": "caffeinate", "name": "caffeinate"}
        world.process_info["w1:p1"]["foreground_processes"] = [
            {"pid": caf, "name": "caffeinate", "argv0": "caffeinate"},
            {"pid": caller["agent_pid"], "name": "claude",
             "argv0": "claude"},
        ]
        target = world.add_pane(
            "w2:p9", label="", workspace="w2", kind="claude",
            name="alder", foreground=[])
        world.process_info["w2:p9"]["foreground_processes"] = [
            {"pid": caf, "name": "caffeinate", "argv0": "caffeinate"},
            {"pid": target["agent_pid"], "name": "claude",
             "argv0": "claude"},
        ]
        world.process_info["w2:p9"]["foreground_process_group_id"] = (
            target["agent_pid"])
        world.connect_caller(caller["agent_pid"])
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:raven")

    def test_caller_status_and_strict_metadata(self):
        for status in ("", None, 123, "unknown", "exited", "closed",
                       "future_state"):
            with self.subTest(status=status):
                world, caller, target = self.standard(
                    caller_status=status)
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])
        mutations = (
            ("missing_workspace",
             lambda w, c: c["pane"].pop("workspace_id")),
            ("pane_mismatch",
             lambda w, c: w.pane_overrides.update(
                 {"w1:p1": {"pane_id": "w1:pX"}})),
            ("malformed_label",
             lambda w, c: c["pane"].update(
                 label="hao-raven--#trusted")),
            ("unadopted",
             lambda w, c: c["agent"].update(name="cedar")),
            ("missing_agent_kind",
             lambda w, c: (c["pane"].update(agent=None),
                           c["agent"].pop("agent", None))),
            ("bad_workspace_type",
             lambda w, c: c["pane"].update(workspace_id=123)),
        )
        for label, mutate in mutations:
            with self.subTest(caller=label):
                world, caller, target = self.standard()
                mutate(world, caller)
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])

    def test_target_strict_metadata_and_active_agent_required(self):
        cases = (
            ("missing_target_workspace",
             lambda w, t: t["pane"].pop("workspace_id"),
             "E_TRUST_AUTHORITY"),
            ("target_pane_mismatch",
             lambda w, t: w.pane_overrides.update(
                 {"w2:p9": {"pane_id": "w2:pX"}}),
             "E_TRUST_AUTHORITY"),
            ("target_status_exited",
             lambda w, t: t["agent"].update(agent_status="exited"),
             "E_TRUST_BINDING"),
            ("target_status_unknown",
             lambda w, t: t["agent"].update(agent_status="unknown"),
             "E_TRUST_BINDING"),
            ("target_missing_agent",
             lambda w, t: w.agents.remove(t["agent"]),
             "E_TRUST_BINDING"),
        )
        for label, mutate, code in cases:
            with self.subTest(case=label):
                world, caller, target = self.standard()
                mutate(world, target)
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, code)
                self.assertEqual(world.renames(), [])

    def test_self_grant_priority_and_human_repeat(self):
        with self.subTest(case="managed_self_grant_trusted_target"):
            world, caller, target = self.standard()
            rc, out, err = self.run_full(
                world, ["name", "w1:p1", "birch", "--role", "analyst",
                        "--trusted", "--json"],
                env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.calls, [])
            self.assertEqual(world.renames(), [])
        with self.subTest(case="managed_self_grant_plain_caller"):
            world = FullWorld()
            caller = world.add_pane(
                "w1:p1", label="hao-raven-analyst", workspace="w1",
                kind="claude", name="raven")
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            world.connect_caller(caller["agent_pid"])
            rc, out, err = self.run_full(
                world, ["name", "w1:p1", "birch", "--role", "analyst",
                        "--trusted", "--json"],
                env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.calls, [])
        with self.subTest(case="human_repeat_trusted_target"):
            world, caller, target = self.standard(
                target_label="hao-alder-analyst-#trusted")
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--json"],
                patch_gate=gate)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            gate.assert_not_called()
            self.assertEqual(world.renames(), [])

    def test_remote_delegated_targets_fail_closed_to_manual(self):
        for selector, profiles in (
            ("local", [{"id": "local", "label": "local",
                        "target": "localhost", "session": "default",
                        "enabled": True}]),
            ("lab", [{"id": "m1", "label": "lab",
                      "target": "labhost", "session": "lab",
                      "enabled": True}]),
        ):
            with self.subTest(selector=selector):
                world, caller, target = self.standard()
                world.profiles = profiles
                rc, out, err = self.run_full(
                    world, self.grant_args(extra=("--machine", selector)),
                    env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])
                self.assertEqual(world.call_args(), [
                    ("machine", "status", selector)])
                self.assertFalse(any(
                    list(a[:3]) == ["machine", "list", "--json"]
                    for a in world.call_args()))


    def test_human_then_delegated_grants_and_granted_by_contract(self):
        world = FullWorld()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="claude", name="alder")
        b = world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", "w1:p1", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "human")
        gate.assert_called_once()
        self.assertEqual(a["pane"]["label"], "hao-raven-analyst-#trusted")
        world.connect_caller(a["agent_pid"])
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "birch", "--role", "analyst",
                    "--trusted", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:raven")
        self.assertEqual(b["pane"]["label"], "hao-birch-analyst-#trusted")
        self.assertEqual(b["agent"]["name"], "birch")

    def test_active_trusted_roles_can_delegate(self):
        for role in ("techlead", "analyst"):
            with self.subTest(role=role):
                world = FullWorld()
                caller = world.add_pane(
                    "w2:p9", label=f"hao-birch-{role}-#trusted",
                    workspace="w2", kind="claude", name="birch")
                target = world.add_pane(
                    "w3:p9", label="", workspace="w3", kind="claude",
                    name="alder")
                self.seed_human_grant(world, "w2:p9", "birch", role)
                world.connect_caller(caller["agent_pid"])
                rc, out, err = self.run_full(
                    world, ["name", "w3:p9", "cedar", "--role", "analyst",
                            "--trusted", "--json"],
                    env={"HERDR_PANE_ID": "w2:p9"})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip().splitlines()[-1])
                self.assertEqual(data["granted_by"], "agent:birch")
                self.assertEqual(target["pane"]["label"],
                                 "hao-cedar-analyst-#trusted")

    def test_ordinary_agent_cannot_delegate_and_bad_status_rejects(self):
        world = FullWorld()
        caller = world.add_pane(
            "w1:p1", label="hao-raven-analyst", workspace="w1",
            kind="claude", name="raven")
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        world.connect_caller(caller["agent_pid"])
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV)
        self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
        self.assertEqual(world.renames(), [])
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", "w1:p1", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "human")

    def test_revocation_does_not_cascade_and_untrusted_requires_human(self):
        world = FullWorld()
        a = world.add_pane(
            "w1:p1", label="hao-raven-analyst-#trusted", workspace="w1",
            kind="claude", name="raven")
        b = world.add_pane(
            "w1:p2", label="hao-birch-techlead-#trusted", workspace="w1",
            kind="claude", name="birch")
        c = world.add_pane(
            "w3:p9", label="", workspace="w3", kind="claude",
            name="alder")
        self.reset_state()
        self.seed_human_grant(world, "w1:p1", "raven", "analyst",
                              fresh=False)
        self.seed_human_grant(world, "w1:p2", "birch", "techlead",
                              fresh=False)
        world.connect_caller(a["agent_pid"])
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", "w1:p1", "raven", "--role", "analyst",
                    "--untrusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertNotIn("granted_by", data)
        self.assertEqual(a["pane"]["label"], "hao-raven-analyst")
        rc, out, err = self.run_full(
            world, ["name", "w3:p9", "cedar", "--role", "analyst",
                    "--trusted", "--json"], env=self.MANAGED_ENV)
        self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
        self.assertEqual(world.renames(("pane", "rename"))[0],
                         ("pane", "rename", "w1:p1", "hao-raven-analyst"))
        self.assertEqual(c["pane"]["label"], "")
        world.connect_caller(b["agent_pid"])
        rc, out, err = self.run_full(
            world, ["name", "w3:p9", "cedar", "--role", "analyst",
                    "--trusted", "--json"],
            env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:birch")
        self.assertEqual(c["pane"]["label"],
                         "hao-cedar-analyst-#trusted")
        before = len(world.renames())
        rc, out, err = self.run_world(
            world, ["name", "w3:p9", "hawk", "--role", "analyst",
                    "--untrusted", "--json"],
            env={"HERDR_PANE_ID": "w1:p2"})
        self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
        self.assertEqual(len(world.renames()), before)
        self.assertEqual(c["pane"]["label"],
                         "hao-cedar-analyst-#trusted")

    def test_granted_by_absent_on_failure_dry_run_plain_and_untrusted(self):
        with self.subTest(case="failure"):
            world, caller, target = self.standard()
            caller["pane"]["label"] = "hao-raven-analyst"
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            payload = self.policy_payload(out)
            self.assertNotIn("granted_by", payload)
        with self.subTest(case="dry_run"):
            world = FullWorld()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--dry-run", "--json"])
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip().splitlines()[-1])
            self.assertTrue(data["dry_run"])
            self.assertNotIn("granted_by", data)
        with self.subTest(case="plain_name"):
            world = FullWorld()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--json"])
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip().splitlines()[-1])
            self.assertNotIn("granted_by", data)
        with self.subTest(case="untrusted"):
            world = FullWorld()
            world.add_pane("w2:p9", label="hao-raven-analyst-#trusted",
                           workspace="w2", kind="claude", name="raven")
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "raven", "--role", "analyst",
                        "--untrusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip().splitlines()[-1])
            self.assertNotIn("granted_by", data)

    def test_caller_revocation_restart_and_parent_rehang_before_marker(self):
        def after_agent_rename(mutator):
            def hook(w, call, machine):
                if call[:2] == ["agent", "rename"]:
                    mutator(w)
            return hook

        mutators = {
            "revoked": lambda w, c, t: c["pane"].update(
                label="hao-raven-analyst"),
            "agent_start_changed": lambda w, c, t: w.processes[
                c["agent_pid"]].update(start="2026-12-22 11:00:00"),
            "shell_start_changed": lambda w, c, t: w.processes[
                c["shell_pid"]].update(start="2026-12-22 11:00:00"),
            "parent_rehang": lambda w, c, t: w.processes[
                c["shell_pid"]].update(ppid=w.alloc_pid()),
        }
        for label, mutator in mutators.items():
            with self.subTest(case=label):
                world, caller, target = self.standard()
                world.after_hooks.append(
                    after_agent_rename(lambda w, m=mutator, c=caller, t=target:
                                       m(w, c, t)))
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(("pane", "rename")), [])
                self.assertEqual(target["pane"]["label"], "")

    def test_target_same_name_restart_generation_changes_zero_marker(self):
        with self.subTest(case="restart_before_first_write"):
            world, caller, target = self.standard()
            seen = {"n": 0}

            def hook(w, call, machine):
                if list(call[:3]) == ["pane", "get", "w2:p9"]:
                    seen["n"] += 1
                    if seen["n"] == 2:
                        w.processes.pop(target["agent_pid"])
                        new_pid = w.alloc_pid()
                        w.add_process(new_pid, target["shell_pid"],
                                      "2026-12-22 11:11:11", 1, "claude")
                        w.process_info["w2:p9"][
                            "foreground_process_group_id"] = new_pid
                        w.process_info["w2:p9"]["foreground_processes"] = [
                            {"pid": new_pid, "name": "claude",
                             "argv0": "claude"}]
            world.hooks.append(hook)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            self.assertEqual(world.renames(), [])
            self.assertEqual(target["pane"]["label"], "")
            self.assertEqual(target["agent"]["name"], "alder")

        with self.subTest(case="restart_after_agent_rename"):
            world, caller, target = self.standard()

            def after_hook(w, call, machine):
                if call[:2] == ["agent", "rename"]:
                    w.processes.pop(target["agent_pid"])
                    new_pid = w.alloc_pid()
                    w.add_process(new_pid, target["shell_pid"],
                                  "2026-12-22 11:11:11", 1, "claude")
                    w.process_info["w2:p9"][
                        "foreground_process_group_id"] = new_pid
                    w.process_info["w2:p9"]["foreground_processes"] = [
                        {"pid": new_pid, "name": "claude",
                         "argv0": "claude"}]
            world.after_hooks.append(after_hook)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            self.assertEqual(world.renames(("pane", "rename")), [])
            self.assertEqual(target["pane"]["label"], "")

        with self.subTest(case="target_parent_rehang_after_agent_rename"):
            world, caller, target = self.standard()

            def after_rehang(w, call, machine):
                if call[:2] == ["agent", "rename"]:
                    w.processes[target["shell_pid"]]["ppid"] = (
                        w.alloc_pid())
            world.after_hooks.append(after_rehang)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            self.assertEqual(world.renames(("pane", "rename")), [])
            self.assertEqual(target["pane"]["label"], "")

    def test_human_target_instance_fields_changed_during_gate_prompt(self):
        world = FullWorld()
        target = world.add_pane(
            "w2:p9", label="", workspace="w2", kind="claude", name="alder",
            agent_fields={"id": "old-id", "agent_id": "old-aid",
                          "pid": 1111})
        gate = mock.Mock(return_value=None)
        gate.side_effect = lambda *a, **k: target["agent"].update(
            id="new-id", agent_id="new-aid", pid=2222)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "birch", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assert_policy(rc, out, "E_TRUST_BINDING")
        gate.assert_called_once()
        self.assertEqual(world.renames(), [])
        self.assertEqual(target["agent"]["name"], "alder")
        self.assertEqual(target["pane"]["label"], "")

    def test_remote_width_rechecked_on_final_binding(self):
        world = FullWorld()
        target = world.add_pane(
            "w2:p9", label="", workspace="w2", kind="claude", name="alder")
        world.widths[("lab", "w2:p9")] = 112
        gate = mock.Mock(return_value=None)

        def after_hook(w, call, machine):
            if call[:2] == ["agent", "rename"]:
                w.widths[("lab", "w2:p9")] = 79
        world.after_hooks.append(after_hook)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "birch", "--role", "analyst",
                    "--trusted", "--machine", "lab", "--json"],
            patch_gate=gate)
        self.assert_policy(rc, out, "E_CHANNEL_DENIED")
        self.assertEqual(world.renames(("pane", "rename")), [])
        self.assertEqual(target["pane"]["label"], "")

    def test_target_already_same_name_agent_rename_failure_no_marker(self):
        for mode in ("fail", "timeout"):
            with self.subTest(mode=mode):
                world, caller, target = self.standard(target_name="birch")
                world.agent_rename_mode = mode
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assertEqual(rc, 8, (out, err))
                self.assertIn("partial_state", err)
                self.assertIn("no trust marker", err)
                self.assertEqual(len(world.renames(("agent", "rename"))), 1)
                self.assertEqual(world.renames(("pane", "rename")), [])
                self.assertEqual(target["pane"]["label"], "")
        with self.subTest(mode="premarker_recheck_failure"):
            world, caller, target = self.standard(target_name="birch")

            def after_hook(w, call, machine):
                if call[:2] == ["agent", "rename"]:
                    target["agent"]["agent_status"] = "exited"
            world.after_hooks.append(after_hook)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            self.assertEqual(world.renames(("pane", "rename")), [])
            self.assertEqual(target["pane"]["label"], "")

    def test_target_exit_between_writes_and_after_marker(self):
        with self.subTest(case="exit_before_marker"):
            world, caller, target = self.standard()

            def after_hook(w, call, machine):
                if call[:2] == ["agent", "rename"]:
                    target["agent"]["agent_status"] = "exited"
            world.after_hooks.append(after_hook)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            self.assertEqual(world.renames(("pane", "rename")), [])
            self.assertEqual(target["pane"]["label"], "")
        with self.subTest(case="exit_after_marker_before_readback"):
            world, caller, target = self.standard()

            def after_marker(w, call, machine):
                if call[:2] == ["pane", "rename"]:
                    w.agents.remove(target["agent"])
            world.after_hooks.append(after_marker)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            self.assertIn("actual permissions unknown", err)
            self.assertIn("may already be active", err)
            self.assertNotIn('"ok": true', out)
            self.assertEqual(target["pane"]["label"],
                             "hao-birch-analyst-#trusted")

    def test_pane_rename_response_lost_no_retry_and_unknown_state(self):
        for mode, expected_label in (
            ("timeout_not_written", ""),
            ("timeout_written", "hao-birch-analyst-#trusted"),
        ):
            with self.subTest(mode=mode):
                world, caller, target = self.standard()
                world.pane_rename_mode = mode
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assertEqual(rc, 8, (out, err))
                payload = json.loads(out.strip().splitlines()[-1])
                self.assertFalse(payload["ok"])
                self.assertIn("actual permissions unknown",
                              payload["error"])
                self.assertIn("show-trust", payload["error"])
                self.assertEqual(len(world.renames(("agent", "rename"))), 1)
                self.assertEqual(len(world.renames(("pane", "rename"))), 1)
                self.assertEqual(target["pane"]["label"], expected_label)
                calls = world.call_args()
                idx = [i for i, call in enumerate(calls)
                       if list(call[:2]) == ["pane", "rename"]][0]
                self.assertFalse(any(
                    list(call[:2]) == ["pane", "get"]
                    for call in calls[idx + 1:]))

    def test_etime_consistency_and_cross_second_same_instance(self):
        self.assertTrue(hao._elapsed_consistent(10, 12, 2))
        self.assertTrue(hao._elapsed_consistent(10, 11, 0))
        self.assertFalse(hao._elapsed_consistent(10, 5, 0))
        self.assertFalse(hao._elapsed_consistent(10, 100, 0))
        self.assertFalse(hao._elapsed_consistent(None, 10, 0))
        self.assertFalse(hao._elapsed_consistent(10, 10, -1))
        self.assertFalse(hao._elapsed_consistent(100, 98, 0.1))
        self.assertFalse(hao._elapsed_consistent(100, 99, 2.0))
        self.assertTrue(hao._elapsed_consistent(100, 100, 0.1))
        self.assertTrue(hao._elapsed_consistent(100, 101, 0.1))
        self.assertTrue(hao._elapsed_consistent(100, 102, 2.0))
        base = {"agent_pid": 11, "agent_start": "t1",
                "shell_pid": 10, "shell_start": "t0",
                "herdr_pid": 5, "agent_elapsed": 10,
                "shell_elapsed": 20, "observed_at": 100.0}
        later = dict(base, agent_elapsed=12, shell_elapsed=22,
                     observed_at=102.0)
        self.assertEqual(hao._compare_process_bindings(base, later), "ok")
        changed = dict(later, agent_start="t2")
        self.assertEqual(
            hao._compare_process_bindings(base, changed), "changed")
        ambiguous = dict(later, agent_elapsed=200)
        self.assertEqual(
            hao._compare_process_bindings(base, ambiguous), "ambiguous")

        world, caller, target = self.standard()
        seen = {"n": 0}

        def hook(w, call, machine):
            if list(call[:3]) == ["pane", "get", "w2:p9"]:
                seen["n"] += 1
                if seen["n"] == 2:
                    w.processes[target["agent_pid"]]["elapsed"] += 2
                    w.processes[target["shell_pid"]]["elapsed"] += 2
        world.hooks.append(hook)
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:raven")

    def test_observation_ambiguity_and_start_change_fallback(self):
        with self.subTest(case="target_elapsed_ambiguity"):
            world, caller, target = self.standard()
            seen = {"n": 0}

            def hook(w, call, machine):
                if list(call[:3]) == ["pane", "get", "w2:p9"]:
                    seen["n"] += 1
                    if seen["n"] == 2:
                        w.processes[target["agent_pid"]]["elapsed"] += 100
            world.hooks.append(hook)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])
        with self.subTest(case="target_start_changed"):
            world, caller, target = self.standard()
            seen = {"n": 0}

            def hook2(w, call, machine):
                if list(call[:3]) == ["pane", "get", "w2:p9"]:
                    seen["n"] += 1
                    if seen["n"] == 2:
                        w.processes[target["agent_pid"]]["start"] = \
                            "2026-12-22 11:00:00"
            world.hooks.append(hook2)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_BINDING")
            self.assertEqual(world.renames(), [])

    def test_codex_app_server_intermediate_and_other_pane_codex(self):
        with self.subTest(case="app_server_intermediate_passes"):
            world = FullWorld()
            caller = world.add_pane(
                "w1:p1", label="hao-raven-analyst-#trusted",
                workspace="w1", kind="codex", name="raven")
            target = world.add_pane(
                "w2:p9", label="", workspace="w2", kind="claude",
                name="alder")
            app_pid = world.alloc_pid()
            self.seed_human_grant(world, "w1:p1", "raven", "analyst")
            world.connect_caller(caller["agent_pid"], app_pid=app_pid,
                                 tool_comm="sh", app_comm="app-server")
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip().splitlines()[-1])
            self.assertEqual(data["granted_by"], "agent:raven")
        with self.subTest(case="other_pane_codex_rejected"):
            world = FullWorld()
            caller = world.add_pane(
                "w1:p1", label="hao-raven-analyst-#trusted",
                workspace="w1", kind="codex", name="raven")
            other = world.add_pane(
                "w1:p2", label="hao-cedar-developer", workspace="w1",
                kind="codex", name="cedar")
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            self.seed_human_grant(world, "w1:p1", "raven", "analyst")
            world.connect_caller(other["agent_pid"])
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])

    def test_ordered_backend_calls_human_delegated_dry_run_and_unreachable(self):
        with self.subTest(case="human_success"):
            world = FullWorld()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(world.call_args(), [
                ("pane", "get", "w2:p9"),
                ("agent", "list"),
                ("pane", "list"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
                ("pane", "get", "w2:p9"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
                ("agent", "rename", "w2:p9", "birch"),
                ("pane", "get", "w2:p9"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
                ("pane", "rename", "w2:p9",
                 "hao-birch-analyst-#trusted"),
                ("pane", "get", "w2:p9"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
            ])
        with self.subTest(case="delegated_success"):
            world, caller, target = self.standard()
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(world.call_args(), [
                ("pane", "get", "w2:p9"),
                ("agent", "list"),
                ("pane", "list"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
                ("pane", "get", "w1:p1"),
                ("agent", "get", "w1:p1"),
                ("pane", "process-info", "--pane", "w1:p1"),
                ("pane", "get", "w2:p9"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
                ("pane", "process-info", "--pane", "w1:p1"),
                ("pane", "get", "w1:p1"),
                ("agent", "get", "w1:p1"),
                ("agent", "rename", "w2:p9", "birch"),
                ("pane", "get", "w2:p9"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
                ("pane", "process-info", "--pane", "w1:p1"),
                ("pane", "get", "w1:p1"),
                ("agent", "get", "w1:p1"),
                ("pane", "rename", "w2:p9",
                 "hao-birch-analyst-#trusted"),
                ("pane", "get", "w2:p9"),
                ("agent", "get", "w2:p9"),
                ("pane", "process-info", "--pane", "w2:p9"),
            ])
        with self.subTest(case="dry_run"):
            world = FullWorld()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--dry-run", "--json"])
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(world.call_args(), [
                ("pane", "get", "w2:p9"),
                ("agent", "list"),
                ("pane", "list"),
            ])
        with self.subTest(case="remote_unreachable"):
            world = FullWorld()
            world.machine_status_error = (
                '{"error":{"code":"unknown_machine"}}')
            gate = mock.Mock(side_effect=AssertionError("no gate"))
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--machine", "lab", "--json"],
                patch_gate=gate)
            self.assertEqual(rc, 7, (out, err))
            self.assertEqual(world.call_args(), [
                ("machine", "status", "lab")])
            self.assertEqual(world.renames(), [])

    def test_plain_name_and_ask_do_not_call_trust_probes(self):
        world = World(
            panes=[{"pane_id": "w2:p9", "label": "hao-alder-developer",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "alder",
                     "agent_status": "idle"}],
            widths={"w2:p9": 120})
        patches = [
            mock.patch.object(hao, name, mock.Mock(side_effect=effect))
            for name, effect in (
                ("_pane_process_info", AssertionError("no process-info")),
                ("_caller_process_binding", AssertionError("no caller")),
                ("_target_process_binding", AssertionError("no target")),
                ("_authorize_delegated_trust_grant",
                 AssertionError("no delegated probe")),
            )
        ]
        patches.append(mock.patch.object(
            hao, "_trust_gate", mock.Mock(
                side_effect=AssertionError("no trust gate"))))
        for patch in patches:
            patch.start()
        try:
            gate = hao._trust_gate
            rc, out, err = self.run_world(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--json"], patch_gate=gate)
            self.assertEqual(rc, 0, (out, err))
            world.reset()
            rc, out, err = self.run_world(
                world, ["ask", "w2:p9", "hello", "--mode", "sentinel",
                        "--json"], patch_gate=gate)
            self.assertEqual(rc, 0, (out, err))
        finally:
            for patch in reversed(patches):
                patch.stop()

    def test_pane_process_info_parser_shape_and_malformed(self):
        world = FullWorld()
        pane = world.add_pane("w2:p9", label="", workspace="w2",
                              kind="claude", name="alder")
        with mock.patch.object(hao, "run_herdr",
                               side_effect=world.fake):
            info = hao._pane_process_info("w2:p9")
            self.assertEqual(info["shell_pid"], pane["shell_pid"])
            self.assertEqual(info["pane_id"], "w2:p9")
            for bad in (None, {}, {"pane_id": "w2:p9"},
                        {"pane_id": "w2:p9", "shell_pid": None},
                        {"pane_id": "w2:p9", "shell_pid": 0},
                        {"pane_id": "w2:pX", "shell_pid": 12},
                        {"pane_id": "w2:p9", "shell_pid": 12,
                         "foreground_processes": "bad"},
                        {"pane_id": "w2:p9", "shell_pid": 12,
                         "foreground_processes": [{"pid": "x"}]}):
                world.process_info["w2:p9"] = bad
                self.assertIsNone(hao._pane_process_info("w2:p9"))

    def test_post_marker_target_generation_recheck(self):
        with self.subTest(case="restart_after_marker"):
            world, caller, target = self.standard()

            def after_marker(w, call, machine):
                if call[:2] == ["pane", "rename"]:
                    w.processes.pop(target["agent_pid"])
                    new_pid = w.alloc_pid()
                    w.add_process(new_pid, target["shell_pid"],
                                  "2026-12-22 12:00:00", 1, "claude")
                    w.process_info["w2:p9"][
                        "foreground_process_group_id"] = new_pid
                    w.process_info["w2:p9"]["foreground_processes"] = [
                        {"pid": new_pid, "name": "claude",
                         "argv0": "claude"}]
            world.after_hooks.append(after_marker)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn("granted_by", out)
            self.assertNotIn('"ok": true', out)
            self.assertIn("actual permissions unknown", err)
            self.assertIn("may already be active", err)
            self.assertIn("show-trust", err)
            self.assertEqual(len(world.renames(("agent", "rename"))), 1)
            self.assertEqual(len(world.renames(("pane", "rename"))), 1)
            self.assertEqual(target["pane"]["label"],
                             "hao-birch-analyst-#trusted")

        with self.subTest(case="missing_generation_after_marker"):
            world, caller, target = self.standard()

            def after_marker_missing(w, call, machine):
                if call[:2] == ["pane", "rename"]:
                    w.process_info["w2:p9"] = None
            world.after_hooks.append(after_marker_missing)
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn("granted_by", out)
            self.assertIn("actual permissions unknown", err)
            self.assertIn("may already be active", err)
            self.assertEqual(len(world.renames(("pane", "rename"))), 1)

    def test_foreground_reconciliation_and_herdr_root(self):
        with self.subTest(case="caller_foreground_other_process"):
            world, caller, target = self.standard()
            other = world.alloc_pid()
            world.add_process(other, caller["shell_pid"],
                              "2026-12-22 10:00:03", 5, "codex")
            world.process_info["w1:p1"][
                "foreground_process_group_id"] = other
            world.process_info["w1:p1"]["foreground_processes"] = [
                {"pid": other, "name": "codex", "argv0": "codex"}]
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])

        with self.subTest(case="target_foreground_other_cli"):
            world, caller, target = self.standard()
            other = world.alloc_pid()
            world.add_process(other, target["shell_pid"],
                              "2026-12-22 10:00:03", 5, "codex")
            world.process_info["w2:p9"][
                "foreground_process_group_id"] = other
            world.process_info["w2:p9"]["foreground_processes"] = [
                {"pid": other, "name": "codex", "argv0": "codex"}]
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])

        with self.subTest(case="foreground_mixes_two_recognized_clis"):
            world, caller, target = self.standard()
            other = world.alloc_pid()
            world.add_process(other, target["agent_pid"],
                              "2026-12-22 10:00:03", 5, "codex")
            world.process_info["w2:p9"]["foreground_processes"] = [
                {"pid": target["agent_pid"], "name": "claude",
                 "argv0": "claude"},
                {"pid": other, "name": "codex", "argv0": "codex"},
            ]
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])

        with self.subTest(case="missing_foreground_metadata"):
            world, caller, target = self.standard()
            world.process_info["w2:p9"][
                "foreground_process_group_id"] = None
            world.process_info["w2:p9"]["foreground_processes"] = []
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])

        with self.subTest(case="root_is_not_herdr"):
            world, caller, target = self.standard()
            world.processes[caller["herdr_pid"]].update(
                comm="not-herdr", name="not-herdr")
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])

    def test_conflicting_known_agent_identity_rejected(self):
        self.assertFalse(hao._process_matches_agent_kind(
            {"name": "codex", "argv0": "claude"}, "claude"))
        self.assertEqual(
            hao._known_agent_kinds({"name": "codex", "argv0": "claude"}),
            {"codex", "claude"})
        self.assertTrue(hao._process_matches_agent_kind(
            {"name": "node", "argv0": "claude"}, "claude"))
        for side in ("caller", "target"):
            with self.subTest(case="conflicting_" + side):
                world, caller, target = self.standard()
                if side == "caller":
                    pane_id = "w1:p1"
                    pid = caller["agent_pid"]
                else:
                    pane_id = "w2:p9"
                    pid = target["agent_pid"]
                world.process_info[pane_id]["foreground_processes"] = [
                    {"pid": pid, "name": "codex", "argv0": "claude"}]
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])
        with self.subTest(case="interpreter_name_still_matches"):
            world, caller, target = self.standard()
            world.process_info["w1:p1"]["foreground_processes"] = [
                {"pid": caller["agent_pid"], "name": "node",
                 "argv0": "claude"}]
            rc, out, err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip().splitlines()[-1])
            self.assertEqual(data["granted_by"], "agent:raven")

    def test_herdr_root_env_conflict_does_not_veto_caller_chain(self):
        world, caller, target = self.standard()
        world.os_env[caller["herdr_pid"]] = {"w1:p2"}
        rc, out, err = self.run_full(
            world, self.grant_args(), env=self.MANAGED_ENV)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:raven")

    def test_automatic_requires_explicit_label_metadata(self):
        cases = (
            ("caller_missing_label",
             lambda w, c, t: c["pane"].pop("label")),
            ("caller_null_label",
             lambda w, c, t: c["pane"].update(label=None)),
            ("caller_nonstring_label",
             lambda w, c, t: c["pane"].update(label=123)),
            ("target_missing_label",
             lambda w, c, t: t["pane"].pop("label")),
            ("target_null_label",
             lambda w, c, t: t["pane"].update(label=None)),
            ("target_nonstring_label",
             lambda w, c, t: t["pane"].update(label=["x"])),
        )
        for label, mutate in cases:
            with self.subTest(case=label):
                world, caller, target = self.standard()
                mutate(world, caller, target)
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                self.assertEqual(world.renames(), [])

    def test_human_missing_label_still_grants_explicitly(self):
        world = FullWorld()
        target = world.add_pane(
            "w2:p9", label="", workspace="w2", kind="claude", name="alder")
        target["pane"].pop("label")
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "birch", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "human")
        self.assertEqual(target["pane"]["label"],
                         "hao-birch-analyst-#trusted")

    def test_remote_manual_grant_failure_names_profile_and_pane(self):
        with self.subTest(case="lost_marker_response"):
            world = FullWorld()
            target = world.add_pane(
                "w2:p9", label="", workspace="w2", kind="claude",
                name="alder")
            world.widths[("lab", "w2:p9")] = 112
            world.pane_rename_mode = "timeout_written"
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--machine", "lab", "--json"],
                patch_gate=gate)
            self.assertEqual(rc, 8, (out, err))
            payload = json.loads(out.strip().splitlines()[-1])
            self.assertFalse(payload["ok"])
            self.assertNotIn('"ok": true', out)
            self.assertEqual(len(world.renames(("pane", "rename"))), 1)
            self.assertIn(
                "hao status w2:p9 --show-trust --machine lab --json",
                payload["error"])
            self.assertIn(
                "hao name w2:p9 birch --role analyst "
                "--untrusted --machine lab", payload["error"])
            self.assertEqual(target["pane"]["label"],
                             "hao-birch-analyst-#trusted")

        with self.subTest(case="remote_readback_failure"):
            world = FullWorld()
            target = world.add_pane(
                "w2:p9", label="", workspace="w2", kind="claude",
                name="alder")
            world.widths[("lab2", "w2:p9")] = 112

            def after_hook(w, call, machine):
                if call[:2] == ["pane", "rename"]:
                    w.agents.remove(target["agent"])
            world.after_hooks.append(after_hook)
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--machine", "lab2", "--json"],
                patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn('"ok": true', out)
            self.assertNotIn("granted_by", out)
            self.assertEqual(len(world.renames(("pane", "rename"))), 1)
            self.assertIn(
                "hao status w2:p9 --show-trust --machine lab2 --json", err)
            self.assertIn(
                "hao name w2:p9 birch --role analyst --untrusted "
                "--machine lab2", err)
            self.assertIn("actual permissions unknown", err)
            self.assertIn("may already be active", err)

    def test_remote_manual_grant_hints_shell_quote_profile(self):
        profile = "Build machine"

        def assert_machine_hints(text, pane):
            self.assertIn("verify with ", text)
            status_part, rest = text.split(
                "verify with ", 1)[1].split(" and revoke with ", 1)
            revoke_part = rest.split(" if needed", 1)[0]
            tokens = shlex.split(status_part)
            self.assertEqual(tokens[:3], ["hao", "status", pane])
            self.assertIn("--show-trust", tokens)
            self.assertIn("--json", tokens)
            self.assertEqual(
                tokens[tokens.index("--machine") + 1], profile)
            tokens = shlex.split(revoke_part)
            self.assertEqual(tokens[:3], ["hao", "name", pane])
            self.assertIn("--untrusted", tokens)
            self.assertEqual(
                tokens[tokens.index("--machine") + 1], profile)

        with self.subTest(case="lost_marker_response"):
            world = FullWorld()
            target = world.add_pane(
                "w2:p9", label="", workspace="w2", kind="claude",
                name="alder")
            world.widths[(profile, "w2:p9")] = 112
            world.pane_rename_mode = "timeout_written"
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--machine", profile, "--json"],
                patch_gate=gate)
            self.assertEqual(rc, 8, (out, err))
            payload = json.loads(out.strip().splitlines()[-1])
            self.assertFalse(payload["ok"])
            self.assertNotIn('"ok": true', out)
            self.assertEqual(len(world.renames(("pane", "rename"))), 1)
            assert_machine_hints(payload["error"], "w2:p9")
            self.assertEqual(target["pane"]["label"],
                             "hao-birch-analyst-#trusted")

        with self.subTest(case="remote_readback_failure"):
            world = FullWorld()
            target = world.add_pane(
                "w2:p9", label="", workspace="w2", kind="claude",
                name="alder")
            world.widths[(profile, "w2:p9")] = 112

            def after_hook(w, call, machine):
                if call[:2] == ["pane", "rename"]:
                    w.agents.remove(target["agent"])
            world.after_hooks.append(after_hook)
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--machine", profile, "--json"],
                patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn('"ok": true', out)
            self.assertNotIn("granted_by", out)
            self.assertEqual(len(world.renames(("pane", "rename"))), 1)
            self.assertIn("actual permissions unknown", err)
            self.assertIn("may already be active", err)
            assert_machine_hints(err, "w2:p9")

    def test_ps_calls_force_c_locale_and_use_minimal_child_probe(self):
        calls = []
        ppids = {321: 1, 101: 100, 102: 100}

        def fake(args, **kw):
            calls.append((list(args), dict(kw)))
            env = kw.get("env") or {}
            if args[:2] == ["ps", "-o"] and "-p" in args:
                pid = int(args[args.index("-p") + 1])
                if env.get("LC_ALL") == "C":
                    row = (f"  {pid} {ppids[pid]} Tue Dec 22 19:48:10 2026 "
                           f"00:05 /usr/bin/fixture\n")
                else:
                    row = (f"  {pid} {ppids[pid]} 二 12/22 19:48:10 2026 "
                           f"00:05 /usr/bin/fixture\n")
                return mock.Mock(returncode=0, stdout=row, stderr="")
            if args[:2] == ["ps", "-E"]:
                return mock.Mock(
                    returncode=0,
                    stdout="claude HERDR_PANE_ID=w1:p1\n", stderr="")
            if args[:3] == ["ps", "-ax", "-o"]:
                return mock.Mock(
                    returncode=0,
                    stdout=" 100 1\n 101 100\n 102 100\n", stderr="")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.dict(os.environ, {"LC_ALL": "zh_CN.UTF-8"}), \
                mock.patch.object(hao.sys, "platform", "darwin"), \
                mock.patch.object(hao.subprocess, "run", side_effect=fake):
            node = hao._os_process_info(321)
            self.assertEqual(node["pid"], 321)
            self.assertEqual(node["ppid"], 1)
            self.assertEqual(
                hao._os_process_pane_env_values(321), {"w1:p1"})
            children = hao._os_direct_children(100)
            self.assertEqual([c["pid"] for c in children], [101, 102])
            hao._ps_run(["-axww", "-o", "pid=,ppid=,pgid=,etime=,command="])
        for args, kw in calls:
            self.assertEqual((kw.get("env") or {}).get("LC_ALL"), "C", args)
        self.assertFalse(any(
            any("lstart" in str(part) for part in args)
            and "-ax" in args for args, _kw in calls))

    def test_direct_children_fail_closed_on_incomplete_visibility(self):
        calls = []
        ppids = {101: 100, 102: 100}

        def fake(args, **kw):
            calls.append((list(args), dict(kw)))
            if args[:3] == ["ps", "-ax", "-o"]:
                return mock.Mock(
                    returncode=0,
                    stdout=" 100 1\n 101 100\n 102 100\n", stderr="")
            if args[:2] == ["ps", "-o"] and "-p" in args:
                pid = int(args[args.index("-p") + 1])
                if pid == 102:
                    return mock.Mock(returncode=1, stdout="", stderr="")
                return mock.Mock(
                    returncode=0,
                    stdout=(f"  {pid} {ppids[pid]} Tue Dec 22 19:48:10 "
                            f"2026 00:05 /usr/bin/claude\n"), stderr="")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(hao.sys, "platform", "darwin"), \
                mock.patch.object(hao.subprocess, "run", side_effect=fake):
            self.assertIsNone(hao._os_direct_children(100))
        self.assertEqual(calls[0][0], ["ps", "-ax", "-o", "pid=,ppid="])

        def malformed(args, **kw):
            if args[:3] == ["ps", "-ax", "-o"]:
                return mock.Mock(
                    returncode=0, stdout=" 101 100 extra\n", stderr="")
            raise AssertionError("targeted probe must not run")

        with mock.patch.object(hao.sys, "platform", "darwin"), \
                mock.patch.object(hao.subprocess, "run",
                                  side_effect=malformed):
            self.assertIsNone(hao._os_direct_children(100))

    def test_linux_child_enumeration_is_targeted(self):
        def write_proc(root, pid, ppid, comm="claude", ticks=100):
            base = os.path.join(root, str(pid))
            os.makedirs(base, exist_ok=True)
            with open(os.path.join(base, "stat"), "w",
                      encoding="utf-8") as fh:
                fh.write(
                    f"{pid} ({comm}) S {ppid} {pid} {pid} 0 -1 "
                    "0 0 0 0 0 0 0 0 0 0 0 0 0 "
                    f"{ticks} 0 0\n")
            with open(os.path.join(base, "comm"), "w",
                      encoding="utf-8") as fh:
                fh.write(comm + "\n")

        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "uptime"), "w",
                      encoding="utf-8") as fh:
                fh.write("1000.0 0\n")
            task_dir = os.path.join(root, "100", "task", "100")
            os.makedirs(task_dir)
            with open(os.path.join(task_dir, "children"), "w",
                      encoding="utf-8") as fh:
                fh.write("11 12\n")
            write_proc(root, 11, 100, "zsh", 900)
            write_proc(root, 12, 100, "claude", 950)
            with mock.patch.object(hao, "PROC_ROOT", root), \
                    mock.patch.object(hao.sys, "platform", "linux"), \
                    mock.patch.object(
                        hao.subprocess, "run",
                        side_effect=AssertionError("no whole scan")):
                children = hao._os_direct_children(100)
            self.assertEqual([c["pid"] for c in children], [11, 12])
            self.assertTrue(all(c["ppid"] == 100 for c in children))

            os.remove(os.path.join(root, "12", "stat"))
            with mock.patch.object(hao, "PROC_ROOT", root), \
                    mock.patch.object(hao.sys, "platform", "linux"), \
                    mock.patch.object(
                        hao.subprocess, "run",
                        side_effect=AssertionError("no whole scan")):
                self.assertIsNone(hao._os_direct_children(100))


class TestStrictTrustTargets(TrustCase):
    def argv(self, trusted, target, name="birch"):
        flag = "--trusted" if trusted else "--untrusted"
        return ["name", target, name, "--role", "analyst", flag, "--json"]

    def run_resolution(self, world, trusted, target, name="birch"):
        self.reset_state()
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_world(
            world, self.argv(trusted, target, name), patch_gate=gate)
        return rc, out, err, gate

    def assert_rejected(self, rc, out, world, expected_rc, gate=None):
        self.assertEqual(rc, expected_rc, out)
        self.assertNotIn('"ok": true', out)
        self.assertEqual(world.renames(), [])
        if gate is not None:
            gate.assert_not_called()

    def broken_world(self, world, subcommand, payload):
        original = world.fake

        def fake(args, machine=None):
            if list(args[:2]) == subcommand:
                world.calls.append((machine, tuple(args)))
                return 0, payload, ""
            return original(args, machine)

        world.fake = fake
        return world

    def test_unique_agent_name_ignores_cli_kind_and_pane_order(self):
        for trusted in (True, False):
            for order in ("cli_first", "seat_first"):
                with self.subTest(trusted=trusted, order=order):
                    cli = {"pane_id": "w2:p1", "label": "",
                           "agent": "codex", "cwd": "repo"}
                    seat = {"pane_id": "w2:p2",
                            "label": "" if trusted
                            else "hao-codex-analyst-#trusted",
                            "agent": "claude", "cwd": "repo"}
                    panes = [cli, seat] if order == "cli_first" else [seat, cli]
                    world = World(
                        panes=panes,
                        agents=[{"pane_id": "w2:p2", "name": "codex",
                                 "agent_status": "idle"}])
                    rc, out, err, gate = self.run_resolution(
                        world, trusted, "codex")
                    self.assertEqual(rc, 0, (out, err))
                    gate.assert_called_once()
                    expected = ("hao-birch-analyst-#trusted" if trusted
                                else "hao-birch-analyst")
                    self.assertEqual(world._pane("w2:p2")["label"], expected)
                    self.assertEqual(world._agent("w2:p2")["name"], "birch")
                    self.assertEqual(world._pane("w2:p1")["label"], "")
                    self.assertCountEqual(
                        [r[2:] for r in world.renames()],
                        [("w2:p2", "birch"), ("w2:p2", expected)])

    def test_exact_label_hit_for_both_flags(self):
        for trusted in (True, False):
            with self.subTest(trusted=trusted):
                target = ("hao-codex-analyst" if trusted
                          else "hao-codex-analyst-#trusted")
                world = World(
                    panes=[
                        {"pane_id": "w2:p1", "label": "hao-other-developer",
                         "agent": "claude", "cwd": "repo"},
                        {"pane_id": "w2:p2", "label": target,
                         "agent": "claude", "cwd": "repo"},
                    ],
                    agents=[{"pane_id": "w2:p2", "name": "codex",
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, target)
                self.assertEqual(rc, 0, (out, err))
                gate.assert_called_once()
                expected = ("hao-birch-analyst-#trusted" if trusted
                            else "hao-birch-analyst")
                self.assertEqual(world._pane("w2:p2")["label"], expected)
                self.assertEqual(world._agent("w2:p2")["name"], "birch")
                self.assertEqual(world._pane("w2:p1")["label"],
                                 "hao-other-developer")

    def test_pane_id_and_tab_qualified_id_make_zero_resolution_calls(self):
        for target, expected in (
                ("w2:p9", ("w2:p9", None)),
                ("w2:t1:p9", ("w2:p9", "w2:t1"))):
            with self.subTest(target=target):
                with mock.patch.object(
                        hao, "run_herdr",
                        side_effect=AssertionError("resolution must not call herdr")):
                    self.assertEqual(
                        hao._resolve_trust_target(target),
                        (expected[0], expected[1], None))
        with mock.patch.object(
                hao, "run_herdr",
                side_effect=AssertionError("empty target must not call herdr")):
            rc = hao._resolve_trust_target("")[2]
        self.assertEqual(rc, 2)
        hao._ERROR_DETAIL = None

    def test_pane_id_direct_and_tab_qualified_positive(self):
        for trusted in (True, False):
            initial_label = ("" if trusted
                             else "hao-alder-analyst-#trusted")
            with self.subTest(trusted=trusted, target="pane_id"):
                world = World(
                    panes=[{"pane_id": "w2:p9", "label": initial_label,
                            "agent": "claude", "cwd": "repo"}],
                    agents=[{"pane_id": "w2:p9", "name": "alder",
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "w2:p9")
                self.assertEqual(rc, 0, (out, err))
                gate.assert_called_once()
                self.assertEqual(
                    world._pane("w2:p9")["label"],
                    "hao-birch-analyst-#trusted" if trusted
                    else "hao-birch-analyst")
            with self.subTest(trusted=trusted, target="tab_qualified"):
                world = World(
                    panes=[{"pane_id": "w2:p9", "label": initial_label,
                            "agent": "claude", "cwd": "repo",
                            "tab_id": "w2:t1"}],
                    agents=[{"pane_id": "w2:p9", "name": "alder",
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "w2:t1:p9")
                self.assertEqual(rc, 0, (out, err))
                gate.assert_called_once()
                self.assertEqual(
                    world._pane("w2:p9")["label"],
                    "hao-birch-analyst-#trusted" if trusted
                    else "hao-birch-analyst")

    def test_tab_qualified_pane_id_grants_and_revokes(self):
        world = World(
            panes=[{"pane_id": "w2:p9", "label": "",
                    "agent": "claude", "cwd": "repo",
                    "tab_id": "w2:t1"}],
            agents=[{"pane_id": "w2:p9", "name": "alder",
                     "agent_status": "idle"}])
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_world(
            world, self.argv(True, "w2:t1:p9"), patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(world._pane("w2:p9")["label"],
                         "hao-birch-analyst-#trusted")
        self.assertEqual(world._agent("w2:p9")["name"], "birch")
        rc, out, err = self.run_world(
            world, self.argv(False, "w2:t1:p9"), patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(world._pane("w2:p9")["label"],
                         "hao-birch-analyst")
        self.assertEqual(world._agent("w2:p9")["name"], "birch")
        self.assertEqual(gate.call_count, 2)

    def test_resolution_rejections_for_both_flags(self):
        for trusted in (True, False):
            full_label = ("hao-codex-analyst" if trusted
                          else "hao-codex-analyst-#trusted")
            with self.subTest(flag=trusted, case="cli_type_only"):
                world = World(
                    panes=[{"pane_id": "w1:p1", "label": "",
                            "agent": "codex", "cwd": "repo"}],
                    agents=[])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "codex")
                self.assert_rejected(rc, out, world, 6, gate)
            with self.subTest(flag=trusted, case="two_same_label"):
                world = World(
                    panes=[
                        {"pane_id": "w2:p1", "label": full_label,
                         "agent": "claude", "cwd": "repo"},
                        {"pane_id": "w2:p2", "label": full_label,
                         "agent": "claude", "cwd": "repo"},
                    ],
                    agents=[])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, full_label)
                self.assert_rejected(rc, out, world, 6, gate)
            with self.subTest(flag=trusted, case="two_same_agent_name"):
                world = World(
                    panes=[
                        {"pane_id": "w2:p1", "label": "",
                         "agent": "claude", "cwd": "repo"},
                        {"pane_id": "w2:p2", "label": "",
                         "agent": "claude", "cwd": "repo"},
                    ],
                    agents=[
                        {"pane_id": "w2:p1", "name": "codex",
                         "agent_status": "idle"},
                        {"pane_id": "w2:p2", "name": "codex",
                         "agent_status": "idle"},
                    ])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "codex")
                self.assert_rejected(rc, out, world, 6, gate)
            with self.subTest(flag=trusted, case="label_hit_and_name_hit"):
                world = World(
                    panes=[
                        {"pane_id": "w2:p1", "label": full_label,
                         "agent": "claude", "cwd": "repo"},
                        {"pane_id": "w2:p2", "label": "",
                         "agent": "claude", "cwd": "repo"},
                    ],
                    agents=[{"pane_id": "w2:p2", "name": full_label,
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, full_label)
                self.assert_rejected(rc, out, world, 6, gate)
            with self.subTest(flag=trusted, case="zero_hits"):
                world = World(
                    panes=[{"pane_id": "w2:p1", "label": "hao-other-developer",
                            "agent": "claude", "cwd": "repo"}],
                    agents=[{"pane_id": "w2:p1", "name": "alder",
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "absent")
                self.assert_rejected(rc, out, world, 3, gate)
            for target in ("Codex", "cod"):
                with self.subTest(flag=trusted, case="no_fold_or_prefix_" + target):
                    world = World(
                        panes=[{"pane_id": "w2:p1", "label": "hao-codex-analyst",
                                "agent": "codex", "cwd": "repo"}],
                        agents=[{"pane_id": "w2:p1", "name": "codex",
                                 "agent_status": "idle"}])
                    rc, out, err, gate = self.run_resolution(
                        world, trusted, target)
                    self.assert_rejected(rc, out, world, 3, gate)

    def test_tab_qualifier_rejections_for_both_flags(self):
        for trusted in (True, False):
            with self.subTest(flag=trusted, case="wrong_tab"):
                world = World(
                    panes=[{"pane_id": "w2:p9", "label": "",
                            "agent": "claude", "cwd": "repo",
                            "tab_id": "w2:t2"}],
                    agents=[{"pane_id": "w2:p9", "name": "alder",
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "w2:t1:p9")
                self.assert_rejected(rc, out, world, 3, gate)
            with self.subTest(flag=trusted, case="missing_tab_id"):
                world = World(
                    panes=[{"pane_id": "w2:p9", "label": "",
                            "agent": "claude", "cwd": "repo"}],
                    agents=[{"pane_id": "w2:p9", "name": "alder",
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "w2:t1:p9")
                self.assert_rejected(rc, out, world, 8, gate)
                self.assertIn(
                    "herdr returned invalid pane metadata", err)
            with self.subTest(flag=trusted, case="non_string_tab_id"):
                world = World(
                    panes=[{"pane_id": "w2:p9", "label": "",
                            "agent": "claude", "cwd": "repo",
                            "tab_id": 12}],
                    agents=[{"pane_id": "w2:p9", "name": "alder",
                             "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "w2:t1:p9")
                self.assert_rejected(rc, out, world, 8, gate)
                self.assertIn(
                    "herdr returned invalid pane metadata", err)

    def test_malformed_list_and_missing_pane_id_for_both_flags(self):
        for trusted in (True, False):
            full_label = ("hao-codex-analyst" if trusted
                          else "hao-codex-analyst-#trusted")
            with self.subTest(flag=trusted, case="label_hit_missing_pane_id"):
                world = World(
                    panes=[{"label": full_label, "agent": "claude",
                            "cwd": "repo"}],
                    agents=[])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, full_label)
                self.assert_rejected(rc, out, world, 8, gate)
                self.assertIn(
                    "herdr returned invalid JSON for pane list", err)
            with self.subTest(flag=trusted, case="name_hit_missing_pane_id"):
                world = World(
                    panes=[{"pane_id": "w2:p1", "label": "",
                            "agent": "claude", "cwd": "repo"}],
                    agents=[{"name": "codex", "agent_status": "idle"}])
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "codex")
                self.assert_rejected(rc, out, world, 8, gate)
                self.assertIn(
                    "herdr returned invalid JSON for agent list", err)
            with self.subTest(flag=trusted, case="agent_list_bad_json"):
                world = self.broken_world(
                    World(
                        panes=[{"pane_id": "w2:p1", "label": full_label,
                                "agent": "claude", "cwd": "repo"}],
                        agents=[]),
                    ["agent", "list"], "{broken")
                rc, out, err, gate = self.run_resolution(
                    world, trusted, full_label)
                self.assert_rejected(rc, out, world, 8, gate)
                self.assertIn(
                    "herdr returned invalid JSON for agent list", err)
            with self.subTest(flag=trusted, case="pane_list_not_a_list"):
                world = self.broken_world(
                    World(panes=[], agents=[]),
                    ["pane", "list"],
                    json.dumps({"result": {"panes": {"pane_id": "w2:p1"}}}))
                rc, out, err, gate = self.run_resolution(
                    world, trusted, "missing")
                self.assert_rejected(rc, out, world, 8, gate)
                self.assertIn(
                    "herdr returned invalid JSON for pane list", err)
            with self.subTest(flag=trusted, case="agent_list_not_a_list"):
                world = self.broken_world(
                    World(
                        panes=[{"pane_id": "w2:p1", "label": full_label,
                                "agent": "claude", "cwd": "repo"}],
                        agents=[]),
                    ["agent", "list"],
                    json.dumps({"result": {"agents": "bad"}}))
                rc, out, err, gate = self.run_resolution(
                    world, trusted, full_label)
                self.assert_rejected(rc, out, world, 8, gate)
                self.assertIn(
                    "herdr returned invalid JSON for agent list", err)

    def test_plain_name_keeps_original_resolution(self):
        world = World(
            panes=[
                {"pane_id": "w2:p1", "label": "",
                 "agent": "codex", "cwd": "repo"},
                {"pane_id": "w2:p2", "label": "",
                 "agent": "claude", "cwd": "repo"},
            ],
            agents=[
                {"pane_id": "w2:p1", "name": "alder",
                 "agent_status": "idle"},
                {"pane_id": "w2:p2", "name": "codex",
                 "agent_status": "idle"},
            ])
        with mock.patch.object(
                hao, "_resolve_trust_target",
                side_effect=AssertionError("plain name must not use strict target")):
            rc, out, err = self.run_world(
                world, ["name", "codex", "cedar", "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(world._pane("w2:p1")["label"], "hao-cedar")
        self.assertEqual(world._agent("w2:p1")["name"], "cedar")
        self.assertEqual(world._pane("w2:p2")["label"], "")
        self.assertEqual(world._agent("w2:p2")["name"], "codex")


if __name__ == "__main__":
    unittest.main()
