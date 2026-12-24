import contextlib
import io
import json
import os
import sys
import tempfile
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

PAIRS = ["coordinator=w2:p1", "architect=w2:p2",
         "techlead=w2:p3", "worker=w2:p4"]
NAMES = ["heron", "falcon", "osprey", "wren"]
COMPACT_PAIRS = ["coordinator=w2:p1", "architect=w2:p2", "worker=w2:p3"]
COMPACT_NAMES = ["heron", "falcon", "osprey"]


class FormationCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()
        hao._JSON_OUTPUT = False

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        self.tmp.cleanup()

    def stub(self, agents=None, calls=None):
        calls = calls if calls is not None else []
        agents = agents or []
        def fake(args, machine=None):
            calls.append(list(args))
            if args[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": agents}}), ""
            if args[:2] == ["pane", "list"]:
                panes = [{"pane_id": f"w2:p{i}"} for i in (1, 2, 3, 4)]
                return 0, json.dumps({"result": {"panes": panes}}), ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{"pane_id":"%s"}}}' % args[2], ""
            if args[:2] == ["agent", "get"]:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            return 0, "{}", ""
        return fake, calls

    def call(self, name, pairs, names, dry_run=False, json_mode=True,
             agents=None, force=False):
        out = io.StringIO()
        calls = []
        fake, calls = self.stub(agents, calls)
        hao._JSON_OUTPUT = json_mode
        try:
            with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                    contextlib.redirect_stdout(out):
                rc = hao.cmd_formation(name, pairs, names, force, dry_run,
                                       None)
        finally:
            hao._JSON_OUTPUT = False
        data = json.loads(out.getvalue()) if json_mode and out.getvalue() else None
        return rc, data, out.getvalue(), calls


class TestFormationCmd(FormationCase):
    def test_lists_formations_without_name(self):
        rc, data, _, _ = self.call(None, [], [])
        self.assertEqual(rc, 0)
        self.assertEqual(data["formations"]["standard"]["coordinator"],
                         "orchestrator")
        rc, _, text, _ = self.call(None, [], [], json_mode=False)
        self.assertEqual(rc, 0)
        self.assertIn("standard", text)

    def test_dry_run_assigns_all_positions(self):
        rc, data, _, calls = self.call("standard", PAIRS, NAMES,
                                       dry_run=True)
        self.assertEqual(rc, 0, data)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["assigned"]), 4)
        self.assertEqual([a["position"] for a in data["assigned"]],
                         ["coordinator", "architect", "techlead", "worker"])
        self.assertFalse([c for c in calls if c[:2] in
                          (["pane", "rename"], ["agent", "rename"])])

    def test_missing_position_is_exit_2_and_names_it(self):
        rc, data, _, _ = self.call("standard", PAIRS[:3], NAMES[:3])
        self.assertEqual(rc, 2)
        self.assertIn("worker", str(data))

    def test_duplicate_position_or_pane_is_exit_2(self):
        rc, data, _, _ = self.call(
            "standard", PAIRS[:3] + ["worker=w2:p1"], NAMES)
        self.assertEqual(rc, 2)
        rc, data, _, _ = self.call(
            "standard", ["coordinator=w2:p1", "coordinator=w2:p2"] +
            PAIRS[2:], NAMES)
        self.assertEqual(rc, 2)

    def test_partial_failure_reports_applied(self):
        agents = [{"name": "osprey", "pane_id": "w2:pX"}]
        rc, data, _, _ = self.call("standard", PAIRS, NAMES, agents=agents)
        self.assertEqual(rc, 6, data)
        self.assertEqual(len(data["applied"]), 2)
        self.assertEqual(data["failed"]["position"], "techlead")
        self.assertEqual(data["failed"]["pane_id"], "w2:p3")

    def test_names_count_mismatch_is_exit_2(self):
        rc, data, _, _ = self.call("standard", PAIRS, NAMES[:3])
        self.assertEqual(rc, 2)
        self.assertIn("names", str(data))

    def test_formation_json_includes_role_catalog(self):
        rc, data, _, _ = self.call(None, [], [])
        self.assertEqual(rc, 0)
        self.assertIn("roles", data)
        self.assertEqual(len(data["roles"]), 76)
        self.assertEqual(data["formations"]["standard"]["worker"], "developer")
        self.assertEqual(data["roles"]["fullstackdeveloper"]["tier"], "low")
        self.assertTrue(data["roles"]["accountant"]["deliverable"])
        self.assertTrue(data["roles"]["developer"]["forbid"])

    def test_formation_names_denylist_precheck_zero_partial_rename(self):
        bad_cases = (
            ["heron", "cor" + "set", "wren", "falcon"],
            ["heron", "muse", "wren", "falcon"],
            ["heron", "wait", "wren", "falcon"],
        )
        for bad_names in bad_cases:
            with self.subTest(bad=bad_names[1]):
                for dry in (False, True):
                    rc, data, text, calls = self.call(
                        "standard", PAIRS, bad_names, dry_run=dry)
                    self.assertEqual(rc, 2)
                    self.assertEqual(
                        data.get("error"),
                        "--names contains a reserved or disallowed name")
                    self.assertNotIn(bad_names[1], text)
                    writes = [c for c in calls
                              if c[:2] in (["agent", "rename"], ["pane", "rename"])]
                    self.assertEqual(writes, [])


class TestCompactFormation(FormationCase):
    def test_compact_three_pane_dry_run(self):
        rc, data, _, calls = self.call("compact", COMPACT_PAIRS,
                                       COMPACT_NAMES, dry_run=True)
        self.assertEqual(rc, 0, data)
        self.assertEqual(data["formation"], "compact")
        self.assertEqual([a["position"] for a in data["assigned"]],
                         ["coordinator", "architect", "worker"])
        self.assertEqual([a["role"] for a in data["assigned"]],
                         ["techlead", "architect", "developer"])
        self.assertEqual([a["pane_id"] for a in data["assigned"]],
                         ["w2:p1", "w2:p2", "w2:p3"])
        self.assertFalse([c for c in calls if c[:2] in
                          (["pane", "rename"], ["agent", "rename"])])

    def test_compact_lists_as_a_formation(self):
        rc, data, _, _ = self.call(None, [], [])
        self.assertEqual(rc, 0)
        self.assertEqual(data["formations"]["compact"],
                         {"coordinator": "techlead",
                          "architect": "architect",
                          "worker": "developer"})

    def test_standard_same_pane_for_two_slots_still_exit_2(self):
        rc, data, _, _ = self.call(
            "standard",
            ["coordinator=w2:p1", "architect=w2:p1",
             "techlead=w2:p3", "worker=w2:p4"],
            NAMES)
        self.assertEqual(rc, 2)
        self.assertIn("duplicate pane", str(data))


if __name__ == "__main__":
    unittest.main()
