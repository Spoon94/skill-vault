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

PANE = "w2:p9"
LABEL = "hao-moth-arbiter"
AGENT = "moth"


def run_cli(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in
             ("HAO_STATE_DIR", "HERDR_PANE_ID", "HERDR_ENV")}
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


def make_stub(calls, panes=None, agents=None, agent_status="idle",
              machine_status=(0, "", "")):
    def fake(args, machine=None):
        calls.append((list(args), machine))
        head = args[:2]
        if head == ["machine", "status"]:
            return machine_status
        if head == ["pane", "list"]:
            return 0, json.dumps({"result": {"panes": panes or []}}), ""
        if head == ["agent", "list"]:
            return 0, json.dumps({"result": {"agents": agents or []}}), ""
        if head == ["agent", "get"]:
            return 0, json.dumps({"result": {"agent": {
                "agent_status": agent_status}}}), ""
        if head == ["agent", "prompt"]:
            return 0, json.dumps({"result": {}}), ""
        return 0, json.dumps({"result": {}}), ""
    return fake


class TestSayMachine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"HAO_STATE_DIR": os.path.join(self.tmp.name, "tasks"),
                    "HERDR_PANE_ID": None}

    def tearDown(self):
        self.tmp.cleanup()

    def say(self, argv, env=None, **stub_kw):
        calls = []
        with mock.patch.object(hao, "run_herdr",
                               side_effect=make_stub(calls, **stub_kw)):
            rc, out, err = run_cli(argv, env or self.env)
        return rc, out, err, calls

    def test_full_pane_id_takes_two_round_trips(self):
        for argv in (["say", PANE, "hi", "--machine", "m1", "--json"],
                     ["sy", "--machine", "m1", PANE, "hi", "--json"]):
            with self.subTest(argv=argv):
                rc, out, err, calls = self.say(argv)
                self.assertEqual(rc, 0, err)
                self.assertEqual([c[0] for c in calls],
                                 [["machine", "status", "m1"],
                                  ["agent", "prompt", PANE, "hi"]])
                self.assertEqual([c[1] for c in calls], [None, "m1"])
                self.assertEqual(json.loads(out),
                                 {"ok": True, "pane_id": PANE})

    def test_label_target_takes_three_round_trips(self):
        rc, _out, err, calls = self.say(
            ["say", LABEL, "hi", "--machine", "m1", "--json"],
            panes=[{"pane_id": PANE, "label": LABEL}])
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[0] for c in calls],
                         [["machine", "status", "m1"],
                          ["pane", "list"],
                          ["agent", "prompt", PANE, "hi"]])
        self.assertEqual([c[1] for c in calls], [None, "m1", "m1"])

    def test_agent_name_target_takes_four_round_trips(self):
        rc, _out, err, calls = self.say(
            ["say", AGENT, "hi", "--machine", "m1", "--json"],
            agents=[{"name": AGENT, "pane_id": PANE}])
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[0] for c in calls],
                         [["machine", "status", "m1"],
                          ["pane", "list"],
                          ["agent", "list"],
                          ["agent", "prompt", PANE, "hi"]])
        self.assertEqual([c[1] for c in calls], [None, "m1", "m1", "m1"])

    def _strict_cases(self):
        return [
            (["say", PANE, "hi", "--machine", "m1", "--strict", "--json"],
             {}, 3),
            (["say", LABEL, "hi", "--machine", "m1", "--strict", "--json"],
             {"panes": [{"pane_id": PANE, "label": LABEL}]}, 4),
            (["say", AGENT, "hi", "--machine", "m1", "--strict", "--json"],
             {"agents": [{"name": AGENT, "pane_id": PANE}]}, 5),
        ]

    def test_strict_idle_adds_one_agent_get(self):
        for argv, kw, expected in self._strict_cases():
            with self.subTest(argv=argv):
                rc, _out, err, calls = self.say(argv, **kw)
                self.assertEqual(rc, 0, err)
                self.assertEqual(len(calls), expected)
                self.assertEqual(calls[-2][0], ["agent", "get", PANE])
                self.assertEqual(calls[-1][0],
                                 ["agent", "prompt", PANE, "hi"])
                self.assertTrue(all(c[1] == "m1" for c in calls[1:]))

    def test_strict_working_refuses_without_prompt(self):
        for argv, kw, expected in self._strict_cases():
            with self.subTest(argv=argv):
                rc, _out, _err, calls = self.say(
                    argv, agent_status="working", **kw)
                self.assertEqual(rc, 6)
                self.assertEqual(len(calls), expected - 1)
                self.assertFalse(any(c[0][:2] == ["agent", "prompt"]
                                     for c in calls))

    def test_unknown_machine_exits_7_without_prompt(self):
        rc, _out, err, calls = self.say(
            ["say", PANE, "hi", "--machine", "m1", "--json"],
            machine_status=(1, "",
                            '{"error":{"code":"unknown_machine"}}'))
        self.assertEqual(rc, 7)
        self.assertEqual([c[0] for c in calls],
                         [["machine", "status", "m1"]])
        self.assertIn("unavailable", err)

    def test_herdr_unavailable_at_preflight_exits_8(self):
        rc, _out, _err, calls = self.say(
            ["say", PANE, "hi", "--machine", "m1", "--json"],
            machine_status=(8, "", "herdr unavailable: boom"))
        self.assertEqual(rc, 8)
        self.assertEqual([c[0] for c in calls],
                         [["machine", "status", "m1"]])

    def test_machine_without_target_exits_2(self):
        env = {**self.env, "HERDR_PANE_ID": "w2:p1"}
        rc, out, err, calls = self.say(
            ["say", "hi", "--machine", "m1", "--json"], env=env)
        self.assertEqual(rc, 2)
        self.assertEqual([c[0] for c in calls],
                         [["machine", "status", "m1"]])
        self.assertIn("target required when --machine is set", err)
        self.assertEqual(json.loads(out)["exit"], 2)

    def test_without_machine_keeps_plain_sequence(self):
        rc, _out, err, calls = self.say(["say", PANE, "hi", "--json"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls, [(["agent", "prompt", PANE, "hi"], None)])
        self.assertFalse(any(c[0][:2] == ["machine", "status"]
                             for c in calls))

    def test_without_machine_label_keeps_two_round_trips(self):
        rc, _out, err, calls = self.say(
            ["say", LABEL, "hi", "--json"],
            panes=[{"pane_id": PANE, "label": LABEL}])
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[0] for c in calls],
                         [["pane", "list"],
                          ["agent", "prompt", PANE, "hi"]])
        self.assertEqual([c[1] for c in calls], [None, None])


if __name__ == "__main__":
    unittest.main()
