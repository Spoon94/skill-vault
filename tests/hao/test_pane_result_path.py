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
import ledger as led  # noqa: E402
from ledger import Ledger  # noqa: E402

SID = "aabbccddeeff"
TOKEN = "hao-" + SID + "0000"


class PanePathCase(unittest.TestCase):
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

    def ask_stub(self, calls=None):
        calls = calls if calls is not None else []
        def fake(args, machine=None):
            calls.append(list(args))
            if args[:2] == ["agent", "prompt"] and calls is not None:
                calls.append(["old_exists", os.path.exists(self.path)])
            if args[:2] == ["agent", "get"]:
                return 0, '{"result":{"agent":{"agent_status":"idle"}}}', ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{"pane_id":"w2:p9"}}}', ""
            if args[:2] == ["agent", "prompt"]:
                return 0, "{}", ""
            return 0, "{}", ""
        return fake, calls


class TestPaneResultPath(PanePathCase):
    def test_prompt_uses_pane_path_without_task_id(self):
        self.path = led.pane_result_path("w2:p9")
        fake, _ = self.ask_stub()
        with mock.patch.object(hao, "run_herdr", side_effect=fake):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                result = hao.cmd_ask("w2:p9", "task", False, mode="file")
        self.assertIn("results/w2_p9.md", result["result_path"])
        self.assertFalse(result["result_path"].endswith("/result.md"))
        self.assertIn("results/w2_p9.md", hao.build_prompt(
            "task", TOKEN, result_path=result["result_path"]))

    def test_old_result_file_removed_before_prompt(self):
        self.path = led.pane_result_path("w2:p9")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w") as f:
            f.write("old")
        fake, calls = self.ask_stub()
        with mock.patch.object(hao, "run_herdr", side_effect=fake):
            hao.cmd_ask("w2:p9", "task", False, mode="file")
        old_flags = [c for c in calls if c and c[0] == "old_exists"]
        self.assertTrue(old_flags)
        self.assertFalse(old_flags[0][1])

    def test_clean_removes_orphan_but_keeps_running_result(self):
        kept = led.pane_result_path("w2:p9")
        orphan = led.pane_result_path("w9:p1")
        for path in (kept, orphan):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("x")
        Ledger().write_running(SID, target="w2:p9", mode="file",
                               result_path=kept)
        with mock.patch.object(hao, "_record_peer_active", return_value=True):
            rc = hao.cmd_clean(all_=True)
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(kept))
        self.assertFalse(os.path.exists(orphan))

    def test_result_reads_pane_path(self):
        path = led.pane_result_path("w2:p9")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("body")
        Ledger().write_done(SID, result_path=path)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hao.main(["result", SID, "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue())["content"], "body")


if __name__ == "__main__":
    unittest.main()


class TestPaneResultCleanup(PanePathCase):
    def _write(self, path, body="body"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(body)

    def test_file_mode_removes_pane_result_after_wait(self):
        path = led.pane_result_path("w2:p9")
        self._write(path)
        Ledger().write_running(SID, target="w2:p9", mode="file",
                               result_path=path)

        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, '{"result":{"agent":{"agent_status":"done"}}}', ""
            return 0, "{}", ""
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                mock.patch.object(hao.time, "sleep", return_value=None):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = hao.main(["wait", "w2:p9", TOKEN, "--mode", "file",
                               "--timeout", "5", "--json"])
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(path))

    def test_reply_payload_removes_pane_result_after_wait(self):
        path = led.pane_result_path("w2:p9")
        self._write(path, "answer")
        Ledger().write_done(SID, target="w2:p9", result_path=path)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hao.main(["wait", "w2:p9", TOKEN, "--timeout", "5", "--json"])
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(path))

    def test_result_command_removes_pane_result(self):
        path = led.pane_result_path("w2:p9")
        self._write(path, "body")
        Ledger().write_done(SID, result_path=path)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hao.main(["result", SID, "--json"])
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(path))


class TestCleanResultsTree(PanePathCase):
    def test_clean_removes_empty_results_and_state_parent(self):
        path = led.pane_result_path("w2:p9")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("x")
        rc = hao.cmd_clean(all_=True)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(os.path.dirname(path)))
        self.assertFalse(os.path.exists(os.path.dirname(self.state)))
