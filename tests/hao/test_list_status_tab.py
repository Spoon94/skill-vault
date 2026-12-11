import json
import os
import tempfile
import unittest
from unittest import mock

from test_presence_and_status_machine import (
    World, aggregate_world, env_for, hao, run_cli,
)

LOCAL_WS = "w2"


def hao_pane(pane_id, label, tab_id=None, agent="agent", cwd="repo"):
    pane = {"pane_id": pane_id, "label": label, "agent": agent,
            "cwd": cwd}
    if tab_id is not None:
        pane["tab_id"] = tab_id
    return pane


class TabWorld(World):
    def __init__(self, tabs=None, tab_errors=None, **kwargs):
        super().__init__(**kwargs)
        self.tabs = tabs or {}
        self.tab_errors = tab_errors or {}
        self.tab_by_id = {}
        for (_machine, _ws), rows in self.tabs.items():
            for row in rows:
                self.tab_by_id[(_machine, row["tab_id"])] = row

    def fake(self, args, machine=None):
        a = list(args)
        if a[:2] == ["tab", "list"]:
            with self.lock:
                self.calls.append((machine, tuple(args)))
            err = self.tab_errors.get((machine, "list"))
            if err:
                return err
            ws = a[a.index("--workspace") + 1] if "--workspace" in a else None
            return 0, json.dumps({"result": {
                "tabs": self.tabs.get((machine, ws), [])}}), ""
        if a[:2] == ["tab", "get"]:
            with self.lock:
                self.calls.append((machine, tuple(args)))
            err = self.tab_errors.get((machine, "get"))
            if err:
                return err
            tab_id = a[2] if len(a) > 2 else None
            return 0, json.dumps({"result": {
                "tab": self.tab_by_id.get((machine, tab_id), {})}}), ""
        return super().fake(args, machine)

    def tab_list_machines(self):
        with self.lock:
            calls = list(self.calls)
        return [m for m, a in calls if a[:2] == ("tab", "list")]


def list_world(include_tab_id=True, tabs=None, **kwargs):
    panes = {(None, LOCAL_WS): [
        hao_pane("w2:p1", "hao-alpha-developer", "tab-a" if include_tab_id else None),
        hao_pane("w2:p2", "hao-beta-reviewer", "tab-b" if include_tab_id else None),
        hao_pane("w2:p3", "plain", "tab-a" if include_tab_id else None),
    ]}
    if tabs is None:
        tabs = {(None, LOCAL_WS): [
            {"tab_id": "tab-a", "label": "main"},
            {"tab_id": "tab-b", "label": "side"},
        ]}
    return TabWorld(panes=panes, tabs=tabs, **kwargs)


class TestListTab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")

    def tearDown(self):
        self.tmp.cleanup()

    def run_list(self, argv, world):
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake):
            return run_cli(argv, env_for(self.state))

    def test_tab_id_passthrough_and_old_stub_bytes(self):
        world = list_world()
        rc, out, err = self.run_list(["list", "w2", "--json"], world)
        self.assertEqual(rc, 0, err)
        panes = json.loads(out)["panes"]
        self.assertEqual([p["tab_id"] for p in panes], ["tab-a", "tab-b"])
        self.assertEqual(world.cmds(None),
                         [("pane", "list", "--workspace", "w2")])

        old = list_world(include_tab_id=False)
        rc, out, err = self.run_list(["list", "w2", "--json"], old)
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            out,
            '{"panes": [{"pane_id": "w2:p1", "label": '
            '"hao-alpha-developer", "role": "developer", "tier": "low", '
            '"agent": "agent", "cwd": "repo"}, {"pane_id": "w2:p2", '
            '"label": "hao-beta-reviewer", "role": "reviewer", "tier": '
            '"mid", "agent": "agent", "cwd": "repo"}]}\n',
        )
        self.assertEqual(old.cmds(None),
                         [("pane", "list", "--workspace", "w2")])

    def test_tab_filter_and_tabs_join(self):
        world = list_world()
        rc, out, err = self.run_list(
            ["list", "w2", "--tab", "tab-b", "--json"], world)
        self.assertEqual(rc, 0, err)
        panes = json.loads(out)["panes"]
        self.assertEqual([p["pane_id"] for p in panes], ["w2:p2"])
        self.assertEqual(panes[0]["tab_id"], "tab-b")
        self.assertEqual(panes[0]["tab_label"], "side")
        self.assertEqual(world.cmds(None), [
            ("pane", "list", "--workspace", "w2"),
            ("tab", "list", "--workspace", "w2"),
        ])

        world.reset()
        rc, out, err = self.run_list(["list", "w2", "--tabs", "--json"], world)
        self.assertEqual(rc, 0, err)
        panes = json.loads(out)["panes"]
        self.assertEqual([p["pane_id"] for p in panes], ["w2:p1", "w2:p2"])
        self.assertEqual([p["tab_label"] for p in panes], ["main", "side"])
        self.assertEqual(world.cmds(None).count(
            ("tab", "list", "--workspace", "w2")), 1)

    def test_tab_and_all_machines_are_mutually_exclusive(self):
        world = list_world()
        rc, _out, err = self.run_list(
            ["list", "--tab", "tab-a", "--all-machines", "--json"], world)
        self.assertEqual(rc, 2)
        self.assertIn("mutually exclusive", err)
        self.assertEqual(world.calls, [])

    def test_tab_list_failure_degrades_to_null(self):
        for error in ((8, "boom", ""), (0, "not json", "")):
            with self.subTest(error=error):
                world = list_world(
                    tab_errors={(None, "list"): error})
                rc, out, err = self.run_list(
                    ["list", "w2", "--tabs", "--json"], world)
                self.assertEqual(rc, 0, err)
                panes = json.loads(out)["panes"]
                self.assertEqual(panes[0]["tab_id"], "tab-a")
                self.assertIsNone(panes[0]["tab_label"])


class TestStatusTab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = env_for(self.state)

    def tearDown(self):
        self.tmp.cleanup()

    def status(self, argv, tab_reply, pane_tab_id="tab-a", machine=None):
        calls = []

        def fake(args, machine=None):
            calls.append((machine, tuple(args)))
            if args[:2] == ["machine", "status"]:
                return 0, "{}", ""
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": "idle", "name": "worker"}}}), ""
            if args[:2] == ["pane", "get"]:
                pane = {"pane_id": "w2:p9", "label": "hao-alpha-arbiter"}
                if pane_tab_id:
                    pane["tab_id"] = pane_tab_id
                return 0, json.dumps({"result": {"pane": pane}}), ""
            if args[:2] == ["tab", "get"]:
                return tab_reply
            return 0, "{}", ""

        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                mock.patch.object(hao, "pane_processes", return_value=[]), \
                mock.patch.object(hao, "pane_waiters", return_value=[]):
            return run_cli(argv, self.env), calls

    def test_status_tab_label_failure_machine_and_old_pane(self):
        reply = (0, json.dumps({"result": {"tab": {
            "tab_id": "tab-a", "label": "main"}}}), "")
        (rc, out, err), calls = self.status(
            ["status", "w2:p9", "--json"], reply)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["tab_id"], "tab-a")
        self.assertEqual(data["tab_label"], "main")
        self.assertEqual([a for _m, a in calls], [
            ("agent", "get", "w2:p9"),
            ("pane", "get", "w2:p9"),
            ("tab", "get", "tab-a"),
        ])

        (rc, out, err), _calls = self.status(
            ["status", "w2:p9", "--json"], (8, "boom", ""))
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["tab_id"], "tab-a")
        self.assertIsNone(data["tab_label"])

        (rc, out, err), calls = self.status(
            ["status", "w2:p9", "--machine", "m1", "--json"], reply)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["tab_label"], "main")
        self.assertIn(("m1", ("tab", "get", "tab-a")), calls)

        (rc, out, err), calls = self.status(
            ["status", "w2:p9", "--json"], (0, "{}", ""),
            pane_tab_id=None)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertNotIn("tab_id", data)
        self.assertNotIn("tab_label", data)
        self.assertEqual([a for _m, a in calls], [
            ("agent", "get", "w2:p9"),
            ("pane", "get", "w2:p9"),
        ])


class TestTextUnchanged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")

    def tearDown(self):
        self.tmp.cleanup()

    def run_list(self, argv, world):
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake):
            return run_cli(argv, env_for(self.state))

    def test_text_columns_unchanged(self):
        world = list_world()
        rc, out, err = self.run_list(["list", "w2", "--status"], world)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(out.strip().splitlines()[0].split()), 8)

        world.reset()
        rc, out, err = self.run_list(["list", "w2", "--tab", "tab-a"], world)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(out.strip().split()), 6)

        rc, out, err = self.run_list(
            ["list", "--all-machines", "--status"], aggregate_world())
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(out.strip().splitlines()[0].split()), 8)


class TestAllMachinesTabs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")

    def tearDown(self):
        self.tmp.cleanup()

    def test_tabs_join_and_short_circuit(self):
        profiles = [
            {"id": "i1", "label": "m1", "enabled": True},
            {"id": "i2", "label": "m2", "enabled": True},
        ]
        workspaces = {
            None: [{"workspace_id": "w2", "label": "skill-vault"}],
            "m1": [{"workspace_id": "w1", "label": "skill-vault"}],
            "m2": [{"workspace_id": "w1", "label": "skill-vault"}],
        }
        panes = {
            (None, "w2"): [hao_pane("w2:p1", "hao-alpha-developer", "tab-a")],
            ("m1", "w1"): [hao_pane("w1:p1", "hao-beta-reviewer", "tab-b")],
            ("m2", "w1"): [hao_pane("w1:p1", "plain", "tab-c")],
        }
        tabs = {
            (None, "w2"): [{"tab_id": "tab-a", "label": "main"}],
            ("m1", "w1"): [{"tab_id": "tab-b", "label": "remote"}],
            ("m2", "w1"): [{"tab_id": "tab-c", "label": "ignored"}],
        }
        world = TabWorld(workspaces=workspaces, panes=panes, tabs=tabs,
                         profiles=profiles)
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake):
            rc, out, err = run_cli(
                ["list", "--all-machines", "--tabs", "--json"],
                env_for(self.state))
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        by_pane = {p["pane_id"]: p for p in data["panes"]}
        self.assertEqual(by_pane["w2:p1"]["tab_id"], "tab-a")
        self.assertEqual(by_pane["w2:p1"]["tab_label"], "main")
        self.assertEqual(by_pane["w1:p1"]["tab_id"], "tab-b")
        self.assertEqual(by_pane["w1:p1"]["tab_label"], "remote")
        self.assertEqual(sorted(world.tab_list_machines(), key=str),
                         sorted([None, "m1"], key=str))
        self.assertNotIn("m2", world.tab_list_machines())


if __name__ == "__main__":
    unittest.main()
