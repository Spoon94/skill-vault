import contextlib
import io
import json
import os
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

_loader = SourceFileLoader("hao", os.path.join(os.path.dirname(__file__), "..", "..", "hao", "scripts", "hao"))
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

map_herdr_error = hao.map_herdr_error
cmd_doctor = hao.cmd_doctor


class TestDoctor(unittest.TestCase):
    def test_map(self):
        self.assertEqual(map_herdr_error({"code": "agent_name_taken"}), 6)
        self.assertEqual(map_herdr_error({"code": "pane_not_found"}), 3)
        self.assertEqual(map_herdr_error({"code": "unknown_machine"}), 7)
        self.assertEqual(map_herdr_error({"code": "invalid_agent_name"}), 2)

    def test_no_profile(self):
        self.assertEqual(cmd_doctor("no-such-machine"), 7)


class TestDoctorRemoteMachines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "HAO_STATE_DIR": os.path.join(self.tmp.name, "hao", "tasks"),
            "HERDR_ENV": "1",
        })
        self.env.start()
        self.old_json = hao._JSON_OUTPUT
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._ERROR_DETAIL = None

    def tearDown(self):
        self.env.stop()
        hao._JSON_OUTPUT = self.old_json
        hao._JSON_HANDLED = False
        hao._ERROR_DETAIL = None
        self.tmp.cleanup()

    def run_doctor(self, machine_reply):
        class P:
            returncode = 0
            stdout = "ok"
            stderr = ""

        def fake(args, machine=None):
            if args[:2] == ["machine", "list"]:
                return machine_reply
            return 0, "", ""

        out = io.StringIO()
        hao._JSON_HANDLED = False
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                mock.patch.object(hao.subprocess, "run", return_value=P()), \
                contextlib.redirect_stdout(out):
            rc = hao.cmd_doctor()
        return rc, out.getvalue()

    def test_enabled_remote_adds_field_and_one_line_reminder(self):
        reply = (0, json.dumps({"result": {"machines": [
            {"label": "m1", "enabled": True},
            {"label": "m2", "enabled": False},
        ]}}), "")
        rc, text = self.run_doctor(reply)
        self.assertEqual(rc, 0)
        self.assertIn("remote machines enabled: m1;", text)
        self.assertIn(
            "hao list --all-machines --project <name> --status --json", text)

        hao._JSON_OUTPUT = True
        rc, text = self.run_doctor(reply)
        self.assertEqual(rc, 0)
        payload = json.loads(text.strip().splitlines()[-1])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["remote_machines"], ["m1"])

    def test_no_enabled_remote_keeps_old_output_byte_for_byte(self):
        disabled = (0, json.dumps({"result": {"machines": [
            {"label": "m2", "enabled": False}]}}), "")
        baseline = None
        for reply in (disabled, (8, "", "offline"), (0, "not json", "")):
            rc, text = self.run_doctor(reply)
            self.assertEqual(rc, 0)
            self.assertNotIn("remote_machines", text)
            self.assertNotIn("remote machines enabled", text)
            if baseline is None:
                baseline = text
            self.assertEqual(text, baseline)

        hao._JSON_OUTPUT = True
        rc, text = self.run_doctor(disabled)
        self.assertEqual(rc, 0)
        payload = json.loads(text.strip().splitlines()[-1])
        self.assertNotIn("remote_machines", payload)
        self.assertTrue(payload["ok"])


if __name__ == "__main__":
    unittest.main()
