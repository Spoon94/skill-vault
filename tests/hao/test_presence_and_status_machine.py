import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(__file__)
SKILL = os.path.join(HERE, "..", "..", "hao")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

LOCAL_WS = "w2"


def run_cli(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in
             ("HAO_STATE_DIR", "HERDR_PANE_ID", "HERDR_WORKSPACE_ID",
              "HERDR_ENV")}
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
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._LEDGER_WARNED = False
    return rc, out.getvalue(), err.getvalue()


class World:
    """Stub world keyed by the run_herdr machine selector (None = local)."""

    def __init__(self, workspaces=None, panes=None, agents=None,
                 profiles=None, errors=None):
        self.workspaces = workspaces or {}
        self.panes = panes or {}
        self.agents = agents or {}
        self.profiles = profiles if profiles is not None else []
        self.errors = errors or {}
        self.calls = []
        self.lock = threading.Lock()

    def fake(self, args, machine=None):
        with self.lock:
            self.calls.append((machine, tuple(args)))
        a = list(args)
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps(self.profiles), ""
        if a[:2] == ["machine", "status"]:
            return 0, "{}", ""
        if a[:2] == ["workspace", "list"]:
            err = self.errors.get((machine, "workspace"))
            if err:
                return err[0], "", err[1]
            return 0, json.dumps({"result": {
                "workspaces": self.workspaces.get(machine, [])}}), ""
        if a[:2] == ["pane", "list"]:
            err = self.errors.get((machine, "pane"))
            if err:
                return err[0], "", err[1]
            ws = a[a.index("--workspace") + 1] if "--workspace" in a else None
            return 0, json.dumps({"result": {
                "panes": self.panes.get((machine, ws), [])}}), ""
        if a[:2] == ["agent", "list"]:
            err = self.errors.get((machine, "agent"))
            if err:
                return err[0], "", err[1]
            return 0, json.dumps({"result": {
                "agents": self.agents.get(machine, [])}}), ""
        return 0, "{}", ""

    def cmds(self, machine):
        skip = (("machine", "list"), ("machine", "status"))
        with self.lock:
            calls = list(self.calls)
        return [a for m, a in calls if m == machine and a[:2] not in skip]

    def reset(self):
        with self.lock:
            self.calls = []


def aggregate_world():
    profiles = [
        {"id": "id-m1", "label": "m1", "enabled": True},
        {"id": "id-m2", "label": "m2", "enabled": True},
        {"id": "id-m3", "label": "m3", "enabled": False},
    ]
    workspaces = {
        None: [{"workspace_id": "w2", "label": "skill-vault"}],
        "m1": [{"workspace_id": "w1", "label": "skill-vault"},
               {"workspace_id": "w9", "label": "other"}],
        "m2": [{"workspace_id": "w1", "label": "skill-vault"}],
    }
    panes = {
        (None, "w2"): [
            {"pane_id": "w2:p1", "label": "hao-moth-developer",
             "agent": "claude", "cwd": "/local"},
            {"pane_id": "w2:p2", "label": "plain",
             "agent": None, "cwd": "/local"},
        ],
        ("m1", "w1"): [
            {"pane_id": "w1:p1", "label": "hao-hawk-reviewer",
             "agent": "claude", "cwd": "/r1"},
        ],
        ("m1", "w2"): [
            {"pane_id": "w2:p9", "label": "hao-hawk-reviewer",
             "agent": "claude", "cwd": "/r1"},
        ],
        ("m2", "w1"): [
            {"pane_id": "w1:p1", "label": "hao-osprey-planner",
             "agent": "claude", "cwd": "/r2"},
            {"pane_id": "w1:p2", "label": "hao-heron-planner",
             "agent": "claude", "cwd": "/r2"},
        ],
    }
    agents = {
        None: [{"pane_id": "w2:p1", "name": "moth",
                "agent_status": "working"}],
        "m1": [{"pane_id": "w1:p1", "name": "hawk",
                "agent_status": "idle"},
               {"pane_id": "w2:p9", "name": "hawk",
                "agent_status": "idle"}],
        "m2": [{"pane_id": "w1:p1", "name": "other",
                "agent_status": "idle"}],
    }
    return World(workspaces=workspaces, panes=panes, agents=agents,
                 profiles=profiles)


def env_for(state):
    return {"HAO_STATE_DIR": state, "HERDR_WORKSPACE_ID": LOCAL_WS,
            "HERDR_PANE_ID": None}


class TestMemberPresence(unittest.TestCase):
    def test_three_states(self):
        self.assertEqual(
            hao._member_presence("hao-moth-developer", None), "offline")
        self.assertEqual(
            hao._member_presence("hao-moth-developer",
                                 {"agent_status": "exited", "name": "moth"}),
            "offline")
        self.assertEqual(
            hao._member_presence("hao-moth-developer",
                                 {"agent_status": "idle", "name": "moth"}),
            "online")
        self.assertEqual(
            hao._member_presence("plain",
                                 {"agent_status": "idle"}), "online")
        self.assertEqual(
            hao._member_presence("hao-moth-developer",
                                 {"agent_status": "working", "name": "other"}),
            "unadopted")


class ListCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.world = aggregate_world()

    def tearDown(self):
        self.tmp.cleanup()

    def list(self, argv, world=None):
        world = world or self.world
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake):
            return run_cli(argv, env_for(self.state))


class TestListSingleMachine(ListCase):
    def test_without_new_flags_is_byte_identical(self):
        rc, out, err = self.list(["list", "w2", "--json"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out), {"panes": [
            {"pane_id": "w2:p1", "label": "hao-moth-developer",
             "role": "developer", "tier": "low", "agent": "claude",
             "cwd": "/local"}]})
        self.assertEqual(self.world.cmds(None),
                         [("pane", "list", "--workspace", "w2")])
        self.assertFalse([c for c in self.world.calls
                          if c[1][:2] in (("agent", "list"),
                                          ("machine", "status"))])

    def test_status_joins_agent_list_with_two_jumps(self):
        rc, out, err = self.list(["list", "w2", "--status", "--json"])
        self.assertEqual(rc, 0, err)
        panes = json.loads(out)["panes"]
        self.assertEqual(len(panes), 1)
        p = panes[0]
        self.assertEqual(p["presence"], "online")
        self.assertEqual(p["agent_status"], "working")
        self.assertEqual(p["agent_name"], "moth")
        self.assertEqual(self.world.cmds(None), [
            ("pane", "list", "--workspace", "w2"),
            ("agent", "list")])

    def test_status_with_machine_adds_preflight_only(self):
        rc, out, err = self.list(
            ["list", "--machine", "m1", "--status", "--json"])
        self.assertEqual(rc, 0, err)
        p = json.loads(out)["panes"][0]
        self.assertEqual(p["presence"], "online")
        m1 = [c for c in self.world.calls if c[0] == "m1"]
        self.assertEqual(len(m1), 2)
        pre = [c for c in self.world.calls
               if c[0] is None and c[1][:2] == ("machine", "status")]
        self.assertEqual(len(pre), 1)
        self.assertNotIn(("agent", "list"), [c[1] for c in self.world.calls
                                            if c[0] is None])

    def test_status_agent_list_failure_is_exit_8(self):
        self.world.errors[("m1", "agent")] = (8, "agent list failed")
        rc, _out, err = self.list(
            ["list", "--machine", "m1", "--status", "--json"])
        self.assertEqual(rc, 8)
        self.assertIn("exit 8", err)

    def test_status_text_appends_presence_and_agent_status(self):
        rc, out, err = self.list(["list", "w2", "--status"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip().split(),
                         ["w2:p1", "hao-moth-developer", "developer", "low",
                          "claude", "/local", "online", "working"])


class TestListAllMachines(ListCase):
    def test_aggregates_by_workspace_name(self):
        rc, out, err = self.list(
            ["list", "--all-machines", "--status", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["project"], "skill-vault")
        self.assertEqual(data["unreachable"], [])
        self.assertEqual([p["machine"] for p in data["panes"]],
                         ["local", "m1", "m2", "m2"])
        self.assertEqual([p["pane_id"] for p in data["panes"]],
                         ["w2:p1", "w1:p1", "w1:p1", "w1:p2"])
        self.assertEqual([p["presence"] for p in data["panes"]],
                         ["online", "online", "unadopted", "offline"])
        self.assertEqual([p["workspace_id"] for p in data["panes"]],
                         ["w2", "w1", "w1", "w1"])
        self.assertTrue(all(p["project"] == "skill-vault"
                            for p in data["panes"]))
        self.assertFalse([c for c in self.world.calls if c[0] == "m3"])

    def test_without_status_has_no_presence_keys(self):
        rc, out, err = self.list(["list", "--all-machines", "--json"])
        self.assertEqual(rc, 0, err)
        for p in json.loads(out)["panes"]:
            self.assertNotIn("presence", p)
            self.assertNotIn("agent_status", p)
            self.assertNotIn("agent_name", p)

    def test_short_circuits_skip_redundant_jumps(self):
        profiles = [{"id": "i1", "label": "m1", "enabled": True},
                    {"id": "i2", "label": "m2", "enabled": True},
                    {"id": "i3", "label": "m3", "enabled": True},
                    {"id": "i4", "label": "m4", "enabled": False}]
        workspaces = {
            None: [{"workspace_id": "w2", "label": "other"}],
            "m1": [{"workspace_id": "w1", "label": "skill-vault"}],
            "m2": [{"workspace_id": "w1", "label": "other"}],
            "m3": [{"workspace_id": "w1", "label": "skill-vault"}],
        }
        panes = {
            ("m1", "w1"): [{"pane_id": "w1:p1", "label": "plain",
                            "agent": None, "cwd": "/m1"}],
            ("m3", "w1"): [{"pane_id": "w1:p1",
                            "label": "hao-hawk-reviewer",
                            "agent": "claude", "cwd": "/m3"}],
        }
        agents = {"m3": [{"pane_id": "w1:p1", "name": "hawk",
                          "agent_status": "idle"}]}
        world = World(workspaces=workspaces, panes=panes, agents=agents,
                      profiles=profiles)
        rc, out, err = self.list(
            ["list", "--all-machines", "--status", "--project",
             "skill-vault", "--json"], world=world)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(world.cmds(None)), 1)
        self.assertEqual(len(world.cmds("m1")), 2)
        self.assertEqual(len(world.cmds("m2")), 1)
        self.assertEqual(len(world.cmds("m3")), 3)
        self.assertEqual(world.cmds("m4"), [])
        data = json.loads(out)
        self.assertEqual([p["machine"] for p in data["panes"]], ["m3"])

    def test_one_unreachable_machine_degrades(self):
        self.world.errors[("m1", "workspace")] = (8, "connection refused")
        rc, out, err = self.list(
            ["list", "--all-machines", "--status", "--json"])
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["unreachable"], [
            {"machine": "m1", "error": "connection refused", "exit": 8}])
        self.assertIn("m1", err)
        self.assertEqual(len(data["panes"]), 3)

    def test_all_machines_text_columns(self):
        rc, out, err = self.list(["list", "--all-machines", "--status"])
        self.assertEqual(rc, 0, err)
        lines = out.strip().splitlines()
        self.assertEqual(lines[0].split(),
                         ["skill-vault", "local", "w2:p1",
                          "hao-moth-developer", "developer", "low",
                          "online", "working"])
        self.assertEqual(lines[1].split(),
                         ["skill-vault", "m1", "w1:p1",
                          "hao-hawk-reviewer", "reviewer", "mid",
                          "online", "idle"])

    def test_all_machines_failing_is_exit_8(self):
        world = aggregate_world()
        world.errors[(None, "workspace")] = (8, "local down")
        world.errors[("m1", "workspace")] = (8, "remote down")
        world.errors[("m2", "workspace")] = (8, "remote down")
        rc, _out, err = self.list(
            ["list", "--all-machines", "--status", "--project",
             "skill-vault", "--json"], world=world)
        self.assertEqual(rc, 8)
        self.assertIn("no machine", err)

    def test_machine_and_all_machines_are_mutually_exclusive(self):
        for argv in (["list", "--machine", "m1", "--all-machines", "--json"],
                     ["list", "--all-machines", "--machine", "m1", "--json"]):
            with self.subTest(argv=argv):
                self.world.reset()
                rc, _out, _err = self.list(argv)
                self.assertEqual(rc, 2)
                self.assertEqual(self.world.calls, [])


class TestNoSnapshotFiles(ListCase):
    def test_list_commands_write_no_files(self):
        def tree(root):
            found = []
            for base, _dirs, files in os.walk(root):
                for name in files:
                    found.append(os.path.relpath(os.path.join(base, name),
                                                 root))
            return sorted(found)

        saved = os.getcwd()
        with tempfile.TemporaryDirectory() as cwd:
            try:
                os.chdir(cwd)
                before_cwd, before_state = tree(cwd), tree(self.tmp.name)
                rc1, _o1, _e1 = self.list(
                    ["list", "w2", "--status", "--json"])
                rc2, _o2, _e2 = self.list(
                    ["list", "--all-machines", "--status", "--json"])
                self.assertEqual((rc1, rc2), (0, 0))
                self.assertEqual(tree(cwd), before_cwd)
                self.assertEqual(tree(self.tmp.name), before_state)
            finally:
                os.chdir(saved)


class TestStatusPresence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = env_for(os.path.join(self.tmp.name, "hao", "tasks"))

    def tearDown(self):
        self.tmp.cleanup()

    def status(self, agent, pane):
        calls = []

        def fake(args, machine=None):
            calls.append(tuple(args))
            if args[:2] == ["agent", "get"]:
                return agent
            if args[:2] == ["pane", "get"]:
                return pane
            return 0, "{}", ""

        with mock.patch.object(hao, "run_herdr", side_effect=fake):
            rc, out, err = run_cli(["status", "w2:p9", "--json"], self.env)
        return rc, out, err, calls

    def test_status_adds_presence_and_local_machine(self):
        rc, out, err, calls = self.status(
            (0, json.dumps({"result": {"agent": {
                "agent_status": "idle", "name": "moth"}}}), ""),
            (0, json.dumps({"result": {"pane": {
                "pane_id": "w2:p9", "label": "hao-moth-arbiter"}}}), ""))
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["presence"], "online")
        self.assertEqual(data["machine"], "local")
        self.assertEqual(calls, [("agent", "get", "w2:p9"),
                                 ("pane", "get", "w2:p9")])

    def test_status_offline_and_unadopted(self):
        pane = (0, json.dumps({"result": {"pane": {
            "pane_id": "w2:p9", "label": "hao-moth-arbiter"}}}), "")
        rc, out, _err, _calls = self.status(
            (1, "", '{"error":{"code":"agent_not_found"}}'), pane)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["presence"], "offline")
        rc, out, _err, _calls = self.status(
            (0, json.dumps({"result": {"agent": {
                "agent_status": "idle", "name": "other"}}}), ""), pane)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["presence"], "unadopted")


if __name__ == "__main__":
    unittest.main()
