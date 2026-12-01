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


class DoneByPaneCase(unittest.TestCase):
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

    def done(self, argv, env=None):
        out = io.StringIO()
        saved = {k: os.environ.get(k) for k in ("HERDR_PANE_ID",)}
        if env:
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        try:
            with mock.patch.object(hao, "run_herdr", return_value=(0, "{}", "")), \
                    contextlib.redirect_stdout(out):
                rc = hao.main(argv)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        return rc, out.getvalue()


class TestDoneByPane(DoneByPaneCase):
    def test_no_token_uses_callers_running_task(self):
        Ledger().write_running(SID, token=TOKEN, target="w2:p9")
        rc, out = self.done(["done", "--summary", "answer"],
                            {"HERDR_PANE_ID": "w2:p9"})
        self.assertEqual(rc, 0)
        rec = Ledger().get(SID)
        self.assertEqual(rec["status"], "done")
        self.assertEqual(rec["summary"], "answer")
        self.assertIn("HAO_DONE " + TOKEN, out)

    def test_newest_running_wins(self):
        Ledger().write_running("111111111111", token="hao-" + "11111111" + "11111111",
                               target="w2:p9", created=100)
        Ledger().write_running("222222222222", token="hao-" + "22222222" + "22222222",
                               target="w2:p9", created=200)
        rc, _ = self.done(["done"], {"HERDR_PANE_ID": "w2:p9"})
        self.assertEqual(rc, 0)
        self.assertEqual(Ledger().get("222222222222")["status"], "done")
        self.assertEqual(Ledger().get("111111111111")["status"], "running")

    def test_no_running_task_on_pane_is_3(self):
        rc, _ = self.done(["done"], {"HERDR_PANE_ID": "w2:p9"})
        self.assertEqual(rc, 3)

    def test_no_token_and_no_pane_is_2(self):
        rc, _ = self.done(["done"], {"HERDR_PANE_ID": None})
        self.assertEqual(rc, 2)

    def test_explicit_token_still_works(self):
        Ledger().write_running(SID, token=TOKEN, target="w2:p9")
        rc, out = self.done(["done", TOKEN])
        self.assertEqual(rc, 0)
        self.assertIn("HAO_DONE " + TOKEN, out)

    def test_briefs_do_not_include_done_token(self):
        for tier in ("top", "low", None):
            prompt = hao.build_prompt("task", TOKEN, tier=tier)
            self.assertNotIn("done --token", prompt, tier)


if __name__ == "__main__":
    unittest.main()
