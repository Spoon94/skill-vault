import os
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


class TestProcessProbePlatforms(unittest.TestCase):
    def test_linux_proc_probe_uses_simulated_proc_root(self):
        def write_proc(root, pid, ppid, comm, ticks, environ):
            base = os.path.join(root, str(pid))
            os.makedirs(base, exist_ok=True)
            with open(os.path.join(base, "stat"), "w",
                      encoding="utf-8") as fh:
                fh.write(
                    f"{pid} ({comm}) S {ppid} " + " ".join(["0"] * 17)
                    + f" {ticks} 0 0\n")
            with open(os.path.join(base, "comm"), "w",
                      encoding="utf-8") as fh:
                fh.write(comm + "\n")
            with open(os.path.join(base, "environ"), "wb") as fh:
                fh.write(environ)

        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(hao, "PROC_ROOT", root), \
                mock.patch.object(hao.sys, "platform", "linux"), \
                mock.patch.object(
                    hao.subprocess, "run",
                    side_effect=AssertionError("subprocess.run not allowed")):
            with open(os.path.join(root, "uptime"), "w",
                      encoding="utf-8") as fh:
                fh.write("1000.0 0\n")
            write_proc(root, 321, 1, "claude", 100, b"HERDR_PANE_ID=w1:p1\0X=1\0")
            node = hao._os_process_info(321)
            self.assertIsNotNone(node)
            self.assertEqual(node["pid"], 321)
            self.assertEqual(node["ppid"], 1)
            self.assertEqual(
                hao._os_process_pane_env_values(321), {"w1:p1"})

        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(hao, "PROC_ROOT", root), \
                mock.patch.object(hao.sys, "platform", "linux"), \
                mock.patch.object(
                    hao.subprocess, "run",
                    side_effect=AssertionError("subprocess.run not allowed")):
            self.assertIsNone(hao._os_process_info(321))
            self.assertIsNone(hao._os_process_pane_env_values(321))


if __name__ == "__main__":
    unittest.main()
