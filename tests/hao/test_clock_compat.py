"""Issue #52 item 2: cross-process clock sampling, doctor --clock, and regressions."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_HAO_PATH = os.path.abspath(os.path.join(
    _HERE, "..", "..", "hao", "scripts", "hao"))
_loader = SourceFileLoader("hao", _HAO_PATH)
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

PY39 = "/usr/bin/python3"
PYNEW = sys.executable

SAMPLE_SCRIPT = r'''
import json, os, sys, time, types
from importlib.machinery import SourceFileLoader
hao_path = sys.argv[1]
base_wall = float(sys.argv[2])
loader = SourceFileLoader("hao", hao_path)
h = types.ModuleType(loader.name)
loader.exec_module(h)
pane = "w2:p9"
agent_pid = 5100
shell_pid = 5000
herdr_pid = 4000
me = os.getpid()

def elapsed():
    return 100.0 + max(0.0, time.time() - base_wall)

def node(pid, ppid, start, value, comm):
    return {"pid": pid, "ppid": ppid, "start": start,
            "elapsed": value, "comm": comm, "name": comm}

def os_info(pid):
    if pid == me:
        return node(me, agent_pid, "start-cur", elapsed(), "python3")
    if pid == agent_pid:
        return node(agent_pid, shell_pid, "start-a", elapsed(), "claude")
    if pid == shell_pid:
        return node(shell_pid, herdr_pid, "start-s", 200.0 + elapsed(), "bash")
    if pid == herdr_pid:
        return node(herdr_pid, 1, "start-h", 300.0 + elapsed(), "herdr")
    return None

h._pane_process_info = lambda p: {
    "pane_id": pane, "shell_pid": shell_pid,
    "foreground_process_group_id": agent_pid,
    "foreground_processes": [{"pid": agent_pid, "name": "claude"}],
}
h._os_process_info = os_info
h._os_direct_children = lambda p: [os_info(agent_pid)] if p == shell_pid else None
h._os_process_pane_env_values = lambda pid: set()
target = h._target_process_binding(pane, "claude")
caller = h._caller_process_binding(pane, "claude")
print(json.dumps({"target": target, "caller": caller}, sort_keys=True))
'''


def _snapshot_state(root):
    if not os.path.exists(root):
        return None
    entries = []
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            with open(path, "rb") as fh:
                data = fh.read()
            entries.append((os.path.relpath(path, root), data))
    return entries


def _sample(interpreter, env, base_wall):
    proc = subprocess.run(
        [interpreter, "-I", "-B", "-c", SAMPLE_SCRIPT,
         _HAO_PATH, str(base_wall)],
        capture_output=True, text=True, timeout=15, env=env)
    assert proc.returncode == 0, (interpreter, proc.stdout, proc.stderr)
    return json.loads(proc.stdout.strip())


class TestClockCompat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.env = {
            "HOME": os.path.join(self.root, "home"),
            "TMPDIR": os.path.join(self.root, "tmp"),
            "XDG_STATE_HOME": os.path.join(self.root, "xdg"),
            "HAO_STATE_DIR": os.path.join(self.root, "state"),
            "HAO_TRUST_DIR": os.path.join(self.root, "trust"),
            "PATH": "/usr/bin:/bin",
        }
        for key in ("HOME", "TMPDIR", "XDG_STATE_HOME"):
            os.makedirs(self.env[key], mode=0o700, exist_ok=True)

    def _clock(self):
        return hao._load_module("clock_compat", "clock_compat.py")

    def _run_main(self, argv, env=None, patch_herdr=None):
        e = dict(self.env)
        if env:
            e.update(env)
        saved = {k: os.environ.get(k) for k in e}
        for key, value in e.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        out, err = io.StringIO(), io.StringIO()
        calls = []

        def fake_herdr(args, machine=None):
            calls.append((list(args), machine))
            if patch_herdr is not None:
                return patch_herdr(args, machine)
            raise AssertionError("herdr must not be called")

        try:
            with mock.patch.object(hao, "run_herdr", side_effect=fake_herdr), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = hao.main(argv)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False
        return rc, out.getvalue(), err.getvalue(), calls

    def test_process_observed_at_finite_nonnegative(self):
        value = self._clock().process_observed_at()
        self.assertIsInstance(value, float)
        self.assertTrue(value >= 0)
        self.assertTrue(value == value)

    def test_check_clock_compat_injected_legacy_origin_differs(self):
        clock = self._clock()

        class FakeProc:
            def __init__(self, payload):
                self.payload = payload
                self.returncode = 0
                self.communicate_calls = 0

            def communicate(self, timeout=None):
                self.communicate_calls += 1
                return json.dumps(self.payload), ""

            def kill(self):
                pass

        payloads = [
            {"mono": 0.01, "posix": 100.05},
            {"mono": 0.02, "posix": 100.9},
        ]
        created = []

        def fake_popen(argv, **kwargs):
            self.assertEqual(argv[:4],
                             [sys.executable, "-I", "-B", "-c"])
            self.assertIs(argv[4], clock.FIXED_SNIPPET)
            self.assertTrue(kwargs.get("start_new_session"))
            self.assertTrue(kwargs.get("text"))
            proc = FakeProc(payloads[len(created)])
            created.append(proc)
            return proc

        clock_values = iter((100.0, 100.1, 100.8, 100.95))
        mono_values = iter((10.0, 10.1, 10.8, 10.9))
        out = clock.check_clock_compat(
            popen=fake_popen, sleep=lambda _s: None,
            clock_fn=lambda: next(clock_values),
            mono_fn=lambda: next(mono_values))
        self.assertIs(out["ok"], True)
        self.assertEqual(out["clock"]["source"], "posix_monotonic")
        self.assertEqual(out["clock"]["comparison"], "pass")
        self.assertEqual(out["clock"]["legacy_monotonic"], "incompatible")
        self.assertEqual(out["clock"]["reason"], "legacy_origin_differs")
        self.assertEqual(out["clock"]["hint"],
                         clock.HINTS["legacy_origin_differs"])
        self.assertEqual(len(created), 2)

        shifted_values = iter((1000.0, 1000.1, 1000.8, 1000.9))
        payloads[:] = [
            {"mono": 0.01, "posix": 100.05},
            {"mono": 0.81, "posix": 100.85},
        ]
        created.clear()
        clock_values = iter((100.0, 100.1, 100.8, 100.9))
        out2 = clock.check_clock_compat(
            popen=fake_popen, sleep=lambda _s: None,
            clock_fn=lambda: next(clock_values),
            mono_fn=lambda: next(shifted_values))
        self.assertEqual(out2["clock"]["comparison"], "pass")
        self.assertEqual(out2["clock"]["legacy_monotonic"], "incompatible")
        self.assertEqual(out2["clock"]["reason"], "legacy_origin_differs")
        self.assertIs(out2["ok"], True)

    def test_check_clock_compat_missing_clock_gettime_unavailable(self):
        clock = self._clock()
        with mock.patch.object(clock.time, "clock_gettime", None):
            out = clock.check_clock_compat(
                popen=lambda *a, **k: self.fail("popen must not run"),
                sleep=lambda _s: None)
        self.assertEqual(out["ok"], False)
        self.assertEqual(out["clock"]["source"], "unavailable")
        self.assertEqual(out["clock"]["comparison"], "unavailable")
        self.assertEqual(out["clock"]["reason"], "clock_unavailable")
        self.assertEqual(out["clock"]["hint"],
                         clock.HINTS["clock_unavailable"])

    def test_doctor_clock_json_success_read_only(self):
        before = _snapshot_state(self.root)
        rc, out, err, calls = self._run_main(
            ["doctor", "--clock", "--json"])
        self.assertEqual(rc, 0, (out, err))
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(set(payload), {"ok", "clock"})
        clock = payload["clock"]
        self.assertEqual(set(clock), {"source", "comparison",
                                      "legacy_monotonic", "reason", "hint"})
        self.assertIs(payload["ok"], True)
        self.assertEqual(clock["source"], "posix_monotonic")
        self.assertEqual(clock["comparison"], "pass")
        self.assertIn(clock["legacy_monotonic"],
                      ("comparable", "incompatible", "unverified"))
        self.assertEqual(clock["reason"], "ok"
                         if clock["legacy_monotonic"] == "comparable"
                         else "legacy_origin_differs")
        self.assertNotIn(self.root, out + err)
        self.assertNotIn("/tmp", out + err)
        self.assertEqual(calls, [])
        self.assertEqual(_snapshot_state(self.root), before)

    def test_doctor_clock_subprocess_json_read_only(self):
        before = _snapshot_state(self.root)
        env = {"HOME": self.env["HOME"], "TMPDIR": self.env["TMPDIR"],
               "XDG_STATE_HOME": self.env["XDG_STATE_HOME"],
               "HAO_STATE_DIR": self.env["HAO_STATE_DIR"],
               "HAO_TRUST_DIR": self.env["HAO_TRUST_DIR"],
               "PATH": "/usr/bin:/bin",
               "PYTHONUTF8": "1"}
        proc = subprocess.run(
            [sys.executable, "-B", _HAO_PATH, "doctor", "--clock", "--json"],
            capture_output=True, text=True, timeout=20, env=env)
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["clock"]["comparison"], "pass")
        self.assertNotIn(self.root, proc.stdout + proc.stderr)
        self.assertEqual(_snapshot_state(self.root), before)

    def test_doctor_clock_conflicts_exit_2_without_side_effects(self):
        before = _snapshot_state(self.root)
        combos = [
            ["--machine", "m1"],
            ["--task-pull"],
            ["--boundary"],
            ["--role", "origin"],
            ["--target", "w1:p1"],
        ]
        for extra in combos:
            with self.subTest(extra=extra):
                rc, out, err, calls = self._run_main(
                    ["doctor", "--clock", "--json", *extra])
                self.assertEqual(rc, 2, (extra, out, err))
                self.assertEqual(calls, [])
                self.assertEqual(_snapshot_state(self.root), before)
                self.assertNotIn(self.root, out + err)

    def test_doctor_clock_failure_nonzero_no_leak(self):
        clock = self._clock()
        failure = {
            "ok": False,
            "clock": {
                "source": "posix_monotonic",
                "comparison": "fail",
                "legacy_monotonic": "incompatible",
                "reason": "sample_mismatch",
                "hint": clock.HINTS["sample_mismatch"],
            },
        }
        before = _snapshot_state(self.root)
        with mock.patch.object(clock, "check_clock_compat",
                               return_value=failure):
            rc, out, err, calls = self._run_main(
                ["doctor", "--clock", "--json"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(calls, [])
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["clock"]["reason"], "sample_mismatch")
        blob = out + err
        self.assertNotIn(self.root, blob)
        self.assertNotIn("/tmp", blob)
        self.assertNotIn("SENSITIVE", blob)
        self.assertEqual(_snapshot_state(self.root), before)
        with mock.patch.object(clock, "check_clock_compat",
                               return_value=failure):
            rc, out, err, calls = self._run_main(["doctor", "--clock"])
        self.assertEqual(rc, 8, (out, err))
        self.assertNotIn(self.root, out + err)
        self.assertNotIn("/tmp", out + err)


class TestCrossInterpreterClock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {
            "HOME": os.path.join(self.tmp.name, "home"),
            "TMPDIR": os.path.join(self.tmp.name, "tmp"),
            "XDG_STATE_HOME": os.path.join(self.tmp.name, "xdg"),
            "HAO_STATE_DIR": os.path.join(self.tmp.name, "state"),
            "HAO_TRUST_DIR": os.path.join(self.tmp.name, "trust"),
            "PATH": "/usr/bin:/bin",
        }
        for key in ("HOME", "TMPDIR", "XDG_STATE_HOME"):
            os.makedirs(self.env[key], mode=0o700, exist_ok=True)
        self.have39 = os.path.isfile(PY39) and os.access(PY39, os.X_OK)
        self.have_new = os.path.isfile(PYNEW) and os.access(PYNEW, os.X_OK)

    def test_cross_interpreter_bindings_all_directions(self):
        if not self.have_new:
            self.skipTest("current interpreter unavailable")
        if not self.have39:
            if PY39 != PYNEW:
                self.skipTest("Python 3.9 interpreter unavailable")
        base_wall = time.time()
        first = {
            "3.9": _sample(PY39, self.env, base_wall) if self.have39 else None,
            "3.15": _sample(PYNEW, self.env, base_wall),
        }
        remaining = 4.0 - (time.time() - base_wall)
        if remaining > 0:
            time.sleep(remaining)
        second = {
            "3.9": _sample(PY39, self.env, base_wall) if self.have39 else None,
            "3.15": _sample(PYNEW, self.env, base_wall),
        }
        for kind in ("target", "caller"):
            for old_name, new_name in (("3.9", "3.9"), ("3.9", "3.15"),
                                       ("3.15", "3.9"), ("3.15", "3.15")):
                if (first[old_name] is None or second[new_name] is None):
                    continue
                with self.subTest(kind=kind, old=old_name, new=new_name):
                    old = first[old_name][kind]
                    new = second[new_name][kind]
                    self.assertIsNotNone(old)
                    self.assertIsNotNone(new)
                    self.assertEqual(old.get("observed_clock"),
                                     "posix_monotonic_v1")
                    self.assertEqual(new.get("observed_clock"),
                                     "posix_monotonic_v1")
                    self.assertEqual(
                        hao._compare_process_bindings(old, new), "ok")
                    changed_pid = dict(new, agent_pid=new["agent_pid"] + 1)
                    self.assertEqual(
                        hao._compare_process_bindings(old, changed_pid),
                        "changed")
                    changed_start = dict(new, agent_start="other-start")
                    self.assertEqual(
                        hao._compare_process_bindings(old, changed_start),
                        "changed")
                    mixed = dict(new)
                    mixed.pop("observed_clock", None)
                    self.assertEqual(
                        hao._compare_process_bindings(old, mixed),
                        "ambiguous")


if __name__ == "__main__":
    unittest.main()
