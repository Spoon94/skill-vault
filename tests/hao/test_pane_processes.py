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

SEEDS = (
    "101 1 101 00:10 /bin/zsh -c 'echo HERDR_PANE_ID=w2:p9' HERDR_PANE_ID=w2:p9 SECRET=env-value\n"
    "102 101 101 00:09 claude --pane w2:p9 HERDR_PANE_ID=w2:p9 SECRET=env-value\n"
    "200 1 200 00:20 python3 /x/scripts/hao wait w2:p9 --token abc\n"
)
TABLE = (
    "101 1 101 00:10 /bin/zsh -c 'echo HERDR_PANE_ID=w2:p9'\n"
    "102 101 101 00:09 claude --pane w2:p9\n"
    "103 102 101 00:08 sh -c sleep 60\n"
    "104 103 101 00:07 sleep 60\n"
    "200 1 200 00:20 python3 /x/scripts/hao wait w2:p9 --token abc\n"
    "300 1 300 00:30 python3 /x/scripts/hao ask w2:p9 --wait\n"
    "400 1 400 00:40 unrelated\n"
)


def ps_stub(args, *a, **kw):
    return mock.Mock(returncode=0, stdout=SEEDS if "-axwwE" in args else TABLE,
                     stderr="")


class TestPaneProcesses(unittest.TestCase):
    def test_two_step_ps_ownership_command_and_exclusions(self):
        with mock.patch.object(hao.subprocess, "run", side_effect=ps_stub):
            procs = hao.pane_processes("w2:p9")
        self.assertEqual([p["pid"] for p in procs], [101, 102, 103, 104])
        self.assertEqual(procs[0]["command"], "/bin/zsh -c 'echo")
        self.assertTrue(all("SECRET" not in p["command"] for p in procs))
        self.assertTrue(all("HERDR_PANE_ID" not in p["command"]
                            for p in procs))

    def test_classify_root_agent_shell_other(self):
        procs = [
            {"pid": 101, "ppid": 1, "pgid": 101, "elapsed_s": 10,
             "command": "/bin/zsh -c start"},
            {"pid": 102, "ppid": 101, "pgid": 101, "elapsed_s": 9,
             "command": "claude --pane w2:p9"},
            {"pid": 103, "ppid": 102, "pgid": 101, "elapsed_s": 8,
             "command": "sh -c sleep 60"},
            {"pid": 104, "ppid": 103, "pgid": 101, "elapsed_s": 7,
             "command": "sleep 60"},
            {"pid": 105, "ppid": 102, "pgid": 101, "elapsed_s": 6,
             "command": "other"},
        ]
        c = hao.classify_processes(procs, "w2:p9", "claude")
        self.assertEqual(c["root"][0]["pid"], 101)
        self.assertEqual(c["agent"]["pid"], 102)
        self.assertEqual([p["pid"] for p in c["shell"]], [103])
        self.assertEqual([p["pid"] for p in c["other"]], [105])

    def test_ps_unavailable_returns_empty(self):
        with mock.patch.object(hao.subprocess, "run",
                               side_effect=OSError("no ps")):
            self.assertEqual(hao.pane_processes("w2:p9"), [])

    def test_ps_uses_two_step_ww_commands(self):
        calls = []
        def fake(args, *a, **kw):
            calls.append(args)
            return ps_stub(args)
        with mock.patch.object(hao.subprocess, "run", side_effect=fake):
            hao.pane_processes("w2:p9")
        self.assertTrue(any("-axwwE" in c for c in calls))
        self.assertTrue(any("-axww" in c and "-axwwE" not in c for c in calls))

    def test_proc_sample_ownership(self):
        with tempfile.TemporaryDirectory() as d:
            for pid, ppid, cmd in ((4242, 1, b"sh\0-c\0sleep 60\0"),):
                base = os.path.join(d, str(pid)); os.makedirs(base)
                with open(os.path.join(base, "environ"), "wb") as f:
                    f.write(b"HERDR_PANE_ID=w2:p9\0X=1\0")
                with open(os.path.join(base, "cmdline"), "wb") as f:
                    f.write(cmd)
                with open(os.path.join(base, "stat"), "w") as f:
                    f.write(f"{pid} (sh) S {ppid} {pid} {pid} 0 -1 0 0 0 0 0 0 0 0 0 0 0 0 0 100 0 0")
            with open(os.path.join(d, "uptime"), "w") as f:
                f.write("1000.0 0")
            old = (hao.sys.platform, hao.PROC_ROOT)
            hao.sys.platform = "linux"; hao.PROC_ROOT = d
            try:
                procs = hao.pane_processes("w2:p9")
            finally:
                hao.sys.platform, hao.PROC_ROOT = old
        self.assertEqual([p["pid"] for p in procs], [4242])
        self.assertEqual(procs[0]["command"], "sh -c sleep 60")

    def test_waiters_excludes_the_target_pane_owner(self):
        with mock.patch.object(hao.subprocess, "run", side_effect=ps_stub):
            waiters = hao.pane_waiters("w2:p9")
        self.assertEqual([w["pid"] for w in waiters], [200, 300])


if __name__ == "__main__":
    unittest.main()


class TestStatusProcesses(unittest.TestCase):
    def test_status_reports_processes_and_waiters(self):
        procs = [
            {"pid": 101, "ppid": 1, "pgid": 101, "elapsed_s": 10,
             "command": "claude --pane w2:p9"},
            {"pid": 102, "ppid": 101, "pgid": 101, "elapsed_s": 9,
             "command": "sh -c sleep 60"},
        ]
        def herdr(args, machine=None):
            if args[:2] == ["agent", "get"]:
                return 0, '{"result":{"agent":{"agent":"claude","agent_status":"idle"}}}', ""
            if args[:2] == ["pane", "get"]:
                return 0, '{"result":{"pane":{"pane_id":"w2:p9"}}}', ""
            return 0, "{}", ""
        import contextlib, io, json
        out = io.StringIO()
        hao._JSON_OUTPUT = True
        try:
            with mock.patch.object(hao, "run_herdr", side_effect=herdr), \
                    mock.patch.object(hao, "pane_processes", return_value=procs), \
                    mock.patch.object(hao, "pane_waiters", return_value=[
                        {"pid": 200, "elapsed_s": 20, "command": "hao wait"}]), \
                    contextlib.redirect_stdout(out):
                rc = hao.cmd_status("w2:p9")
        finally:
            hao._JSON_OUTPUT = False
        data = json.loads(out.getvalue())
        self.assertEqual(rc, 0)
        self.assertEqual(data["processes"]["count"], 1)
        self.assertEqual(data["processes"]["items"][0]["kind"], "shell")
        self.assertEqual(data["waiters"][0]["pid"], 200)

class TestLongCommandRecognition(unittest.TestCase):
    LONG = ("/usr/local/Cellar/python@3.15/3.15.2/Frameworks/Python.framework/"
            "/Versions/3.15/Resources/Python.app/Contents/MacOS/Python ")

    def test_waiter_beyond_160_chars_is_still_recognized(self):
        cmd = self.LONG + "/Users/x/Code/skill-vault/hao/scripts/hao wait w2:pCF --token abcdef012345 --timeout 900 --json"
        with mock.patch.object(hao, "_all_rows",
                               return_value=[{"pid": 7, "ppid": 1, "pgid": 7,
                                              "elapsed_s": 3, "command": cmd,
                                              "panes": set()}]):
            waiters = hao.pane_waiters("w2:pCF")
        self.assertEqual([w["pid"] for w in waiters], [7])
        self.assertLessEqual(len(waiters[0]["command"]), 160)

    def test_hao_wait_on_a_pane_is_recognized_with_long_path(self):
        cmd = self.LONG + "/Users/x/Code/skill-vault/hao/scripts/hao ask w2:pCF t --wait --json"
        procs = [{"pid": 1, "ppid": 0, "pgid": 1, "elapsed_s": 99, "command": "zsh", "panes": {"w2:p9"}},
                 {"pid": 2, "ppid": 1, "pgid": 2, "elapsed_s": 99, "command": "claude", "panes": {"w2:p9"}},
                 {"pid": 3, "ppid": 2, "pgid": 3, "elapsed_s": 3, "command": cmd, "panes": set()}]
        classes = hao.classify_processes(procs, "w2:p9", "claude")
        self.assertEqual([p["pid"] for p in classes["hao_wait"]], [3])
