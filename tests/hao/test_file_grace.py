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


class TestFileGrace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.env = mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state})
        self.env.start()
        self.path = os.path.join(os.path.dirname(self.state), "results",
                                 "w2_p9.md")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _run(self, create_after_read):
        reads = {"n": 0}

        def fake(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, '{"result":{"agent":{"agent_status":"done"}}}', ""
            if args[:2] == ["pane", "read"]:
                reads["n"] += 1
                if create_after_read and reads["n"] == 1:
                    with open(self.path, "w") as f:
                        f.write("file answer")
                return 0, '{"result":{"read":{"text":' \
                          '"answer\\nHAO_DONE ' + TOKEN + '"}}}', ""
            return 0, "{}", ""
        Ledger().write_running(SID, target="w2:p9", mode="file",
                               result_path=self.path)
        with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                mock.patch.object(hao.time, "sleep", return_value=None):
            return hao._wait_file("w2:p9", SID, TOKEN, 5, None)

    def test_sentinel_then_file_uses_file(self):
        result = self._run(create_after_read=True)
        self.assertEqual(result["via"], "file")
        self.assertEqual(result["tail"], "file answer")
        self.assertFalse(os.path.exists(self.path))

    def test_sentinel_without_file_stays_sentinel(self):
        with mock.patch.object(hao, "FILE_GRACE_SECONDS", 0.01):
            result = self._run(create_after_read=False)
        self.assertEqual(result["via"], "sentinel")


if __name__ == "__main__":
    unittest.main()
