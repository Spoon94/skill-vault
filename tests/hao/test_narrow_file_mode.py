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
from ledger import Ledger  # noqa: E402

SID = "aabbccddeeff"
TOKEN = "hao-" + SID + "0000"


class NarrowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        hao._ERROR_DETAIL = None
        hao._JSON_OUTPUT = False
        self.tmp.cleanup()

    def ask(self, width, mode=None):
        calls = []

        def fake(args, machine=None):
            calls.append(list(args))
            if args[:2] == ["pane", "layout"]:
                return 0, json.dumps({"result": {"layout": {"panes": [
                    {"pane_id": "w2:p9", "rect": {"width": width}}]}}}), ""
            if args[:2] == ["agent", "get"]:
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": "idle", "state_change_seq": 1}}}), ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{"pane_id":"w2:p9"}}}', ""
            if args[:2] == ["agent", "prompt"]:
                return 0, '{"result":{}}', ""
            return 0, "{}", ""
        out, err = io.StringIO(), io.StringIO()
        kwargs = {"mode": mode} if mode is not None else {}
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = hao.cmd_ask("w2:p9", "task", False, wake=None, timeout=1800, **kwargs)
        if isinstance(rc, dict):
            data = rc
            rc = 0
        else:
            data = json.loads(out.getvalue()) if rc != 4 else None
        return rc, data, err.getvalue(), calls

    def record(self):
        files = [f for f in os.listdir(self.state) if f.endswith(".json")]
        with open(os.path.join(self.state, files[0])) as f:
            return json.load(f)


class TestNarrowDefault(NarrowCase):
    def test_ask_narrow_defaults_to_file_mode(self):
        rc, data, err, _ = self.ask(25)
        self.assertEqual(rc, 0)
        self.assertEqual(data["mode"], "file")
        self.assertIn("using file mode", err)
        self.assertNotIn("text sentinel may be unrecognized", err)
        self.assertEqual(self.record()["mode"], "file")
        self.assertTrue(self.record()["result_path"].endswith("result.md"))

    def test_ask_wide_defaults_to_sentinel(self):
        rc, data, err, _ = self.ask(80)
        self.assertEqual(rc, 0)
        self.assertEqual(data["mode"], "sentinel")
        self.assertNotIn("using file mode", err)

    def test_explicit_sentinel_on_narrow_keeps_old_warning(self):
        rc, data, err, _ = self.ask(25, mode="sentinel")
        self.assertEqual(rc, 0)
        self.assertEqual(data["mode"], "sentinel")
        self.assertIn("text sentinel may be unrecognized", err)


class TestWaitRecordMode(NarrowCase):
    def test_wait_defaults_to_record_mode(self):
        rp = os.path.join(self.state, SID, "result.md")
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        with open(rp, "w") as f:
            f.write("body")
        Ledger().write_running(SID, target="w2:p9", mode="file",
                               result_path=rp)

        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, '{"result":{"agent":{"agent_status":"done"}}}', ""
            return 0, "{}", ""
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                mock.patch.object(hao.time, "sleep", return_value=None):
            result = hao.cmd_wait("w2:p9", TOKEN, 5)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["tail"], "body")

    def test_wait_without_record_defaults_to_sentinel(self):
        def fake(args, machine=None):
            return 8, "", "offline"
        with mock.patch.object(hao, "run_herdr", side_effect=fake):
            rc = hao.cmd_wait("w2:p9", TOKEN, 0.01)
        self.assertEqual(rc, 8)


if __name__ == "__main__":
    unittest.main()
