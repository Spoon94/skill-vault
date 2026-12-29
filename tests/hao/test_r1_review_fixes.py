"""K1: failing tests for R1-1 doctor/clock review fixes (then flipped green)."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "..", "hao")
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)


def _snapshot(root):
    entries = []
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(dirs):
            path = os.path.join(base, name)
            st = os.lstat(path)
            entries.append(("d", os.path.relpath(path, root),
                            stat.S_IMODE(st.st_mode), st.st_mtime_ns))
        for name in sorted(files):
            path = os.path.join(base, name)
            st = os.lstat(path)
            with open(path, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
            entries.append(("f", os.path.relpath(path, root),
                            stat.S_IMODE(st.st_mode), st.st_mtime_ns,
                            digest))
    return entries


class ReviewFixCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.home = os.path.join(self.root, "home")
        self.tmpdir = os.path.join(self.root, "tmp")
        self.xdg = os.path.join(self.root, "xdg")
        self.state = os.path.join(self.root, "state")
        self.trust = os.path.join(self.root, "trust")
        for p in (self.home, self.tmpdir, self.xdg, self.trust):
            os.makedirs(p, mode=0o700, exist_ok=True)
        self.env = {
            "HOME": self.home,
            "TMPDIR": self.tmpdir,
            "XDG_STATE_HOME": self.xdg,
            "HAO_STATE_DIR": self.state,
            "HAO_TRUST_DIR": self.trust,
            "HERDR_ENV": "1",
            "HERDR_PANE_ID": None,
            "HAO_EGRESS_CONFIG": None,
            "PATH": "/usr/bin:/bin",
        }
        self._saved_env = {k: os.environ.get(k) for k in self.env}
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._reset_globals()

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._reset_globals()

    def _reset_globals(self):
        for name, value in (("_ERROR_DETAIL", None), ("_POLICY_ERROR", None),
                            ("_JSON_OUTPUT", False), ("_JSON_HANDLED", False),
                            ("_LEDGER_WARNED", False)):
            try:
                setattr(hao, name, value)
            except Exception:
                pass

    def _run_main(self, argv, fake_herdr=None, sub_run=None, env_extra=None):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        saved = {k: os.environ.get(k) for k in env}
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        calls = []

        def default_herdr(args, machine=None):
            calls.append((list(args), machine))
            return 0, "{}", ""

        herdr = fake_herdr if fake_herdr is not None else default_herdr
        out, err = io.StringIO(), io.StringIO()
        try:
            patches = [mock.patch.object(hao, "run_herdr", side_effect=herdr)]
            if sub_run is None:
                class _Ok:
                    returncode = 0
                    stdout = "ok"
                    stderr = ""
                sub_run = lambda *a, **k: _Ok()
            patches.append(mock.patch.object(hao.subprocess, "run",
                                             side_effect=sub_run))
            with contextlib.ExitStack() as stack:
                for p in patches:
                    stack.enter_context(p)
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    try:
                        rc = hao.main(argv)
                    except SystemExit as exc:
                        rc = exc.code
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            self._reset_globals()
        return rc, out.getvalue(), err.getvalue(), calls

    def _write_rec(self, name, rec):
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        path = os.path.join(self.state, name + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
        return path


class TestDoctorReviewFixes(ReviewFixCase):
    def _fake_doctor_herdr(self, calls, remote_reply=(0, "", "")):
        def fake(args, machine=None):
            a = list(args)
            calls.append((a, machine))
            if a[:2] == ["machine", "list"]:
                return 0, json.dumps({"result": {"machines": []}}), ""
            if a[:2] == ["machine", "status"]:
                return 0, "{}", ""
            if a[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {"panes": []}}), ""
            if a[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": []}}), ""
            if a[:3] == ["pane", "read", "--help"]:
                return 0, "recent-unwrapped", ""
            if a[:2] == ["agent", "get"]:
                return remote_reply
            return 0, "{}", ""
        return fake

    def test_doctor_no_remote_outbound_and_machine_legacy_bytes(self):
        self._write_rec("c11111111111", {
            "shortid": "c11111111111", "status": "running",
            "target": "w9:p1", "machine": "remote-m",
            "updated": time.time() - 90000, "token": "hao-" + "1" * 16,
        })
        calls = []
        fake = self._fake_doctor_herdr(
            calls, remote_reply=(0, json.dumps({"result": {"agent": None}}), ""))
        rc, out, err, _ = self._run_main(
            ["doctor", "--boundary", "--json"], fake_herdr=fake)
        self.assertEqual(rc, 0, (out, err))
        payload = json.loads(out.strip().splitlines()[-1])
        ledger = [c for c in payload["checks"] if c["name"] == "ledger"][0]
        self.assertEqual((ledger["removed"], ledger["kept"]), (0, 0))
        self.assertFalse([(a, m) for a, m in calls if m == "remote-m"], calls)
        self.assertFalse([a for a, _m in calls if a[:2] == ["agent", "get"]],
                         calls)

        calls2 = []
        fake2 = self._fake_doctor_herdr(
            calls2, remote_reply=(0, json.dumps({"result": {"agent": None}}), ""))
        rc2, out2, err2, _ = self._run_main(
            ["doctor", "--json"], fake_herdr=fake2)
        self.assertEqual(rc2, 0, (out2, err2))
        payload2 = json.loads(out2.strip().splitlines()[-1])
        ledger2 = [c for c in payload2["checks"] if c["name"] == "ledger"][0]
        self.assertEqual((ledger2["removed"], ledger2["kept"]), (0, 1))
        self.assertFalse([(a, m) for a, m in calls2 if m == "remote-m"], calls2)

        calls3 = []
        fake3 = self._fake_doctor_herdr(
            calls3, remote_reply=(0, json.dumps({"result": {"agent": None}}), ""))
        rc3, out3, err3, _ = self._run_main(
            ["doctor", "--machine", "lab", "--json"], fake_herdr=fake3)
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertEqual(
            out3,
            '{"ok": true, "checks": [{"name": "machine", "ok": true}, '
            '{"name": "ledger", "ok": true, "removed": 0, "kept": 0}]}\n')
        self.assertFalse([(a, m) for a, m in calls3 if m == "remote-m"], calls3)
        self.assertFalse([a for a, _m in calls3 if a[:2] == ["agent", "get"]],
                         calls3)

    def test_executor_only_doctor_machine_still_rejects_before_resolution(self):
        with mock.patch.object(hao, "_pull_policy_state",
                               return_value="executor") as policy, \
                mock.patch.object(hao, "_resolve_canonical_machine_context",
                                  side_effect=AssertionError("resolved")):
            rc, out, err, calls = self._run_main(
                ["doctor", "--machine", "lab", "--json"],
                fake_herdr=lambda *a, **k: self.fail("no herdr"))
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(calls, [])
        self.assertIn("E_ROUTE_DENIED", out)


class TestClockValidationFixes(unittest.TestCase):
    def _base(self, **kw):
        d = {
            "agent_pid": 11, "agent_start": "a-start",
            "shell_pid": 22, "shell_start": "s-start",
            "agent_elapsed": 10.0, "shell_elapsed": 20.0,
            "observed_at": 100.0,
        }
        d.update(kw)
        return d

    def _cmp(self, initial, current):
        try:
            return hao._compare_process_bindings(initial, current)
        except Exception as exc:
            self.fail(f"unexpected exception {type(exc).__name__}: {exc}")

    def test_invalid_clock_tags_are_ambiguous_not_legacy(self):
        a = self._base(observed_clock=None)
        b = self._base(observed_at=102.0, observed_clock=None)
        self.assertEqual(self._cmp(a, b), "ambiguous")
        for tag in ("", "unknown", True, 0, "posix_monotonic_v2"):
            with self.subTest(tag=tag):
                self.assertEqual(
                    self._cmp(self._base(observed_clock=tag),
                              self._base(observed_at=102.0,
                                         observed_clock=tag)),
                    "ambiguous")
        self.assertEqual(
            self._cmp(self._base(observed_clock="posix_monotonic_v1"),
                      self._base(observed_at=102.0)),
            "ambiguous")
        self.assertEqual(
            self._cmp(self._base(observed_at=102.0),
                      self._base(observed_clock="posix_monotonic_v1")),
            "ambiguous")
        self.assertEqual(
            self._cmp(self._base(),
                      self._base(observed_at=102.0)),
            "ok")

    def test_bad_numbers_do_not_raise_and_are_ambiguous(self):
        valid_tag = "posix_monotonic_v1"
        for kw in (
                {"observed_at": True},
                {"observed_at": -1.0},
                {"observed_at": float("nan")},
                {"observed_at": float("inf")},
                {"agent_elapsed": 10 ** 400},
                {"agent_elapsed": -1.0},
                {"agent_elapsed": True},
                {"agent_elapsed": float("nan")},
                {"agent_elapsed": float("inf")},
                {"shell_elapsed": 10 ** 400},
        ):
            with self.subTest(kw=kw):
                cur = self._base(observed_at=102.0,
                                 observed_clock=valid_tag)
                cur.update(kw)
                self.assertEqual(
                    self._cmp(self._base(observed_clock=valid_tag), cur),
                    "ambiguous")
        self.assertEqual(
            self._cmp(self._base(observed_at=True),
                      self._base(observed_at=102.0)),
            "ambiguous")
        changed = self._base(agent_pid=99, observed_clock=None)
        self.assertEqual(
            self._cmp(self._base(), changed), "changed")


class TestStrictZeroWrite(ReviewFixCase):
    def _setup_cold_copy(self):
        copy_root = os.path.join(self.root, "cold")
        scripts = os.path.join(copy_root, "scripts")
        shutil.copytree(os.path.join(SKILL, "scripts"), scripts,
                        ignore=shutil.ignore_patterns("__pycache__",
                                                      "*.pyc"))
        bindir = os.path.join(self.root, "bin")
        os.makedirs(bindir, mode=0o700, exist_ok=True)
        exe = os.path.abspath(sys.executable)
        os.symlink(exe, os.path.join(bindir, "python3"))
        fake_herdr = os.path.join(bindir, "herdr")
        with open(fake_herdr, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then "
                     "echo fake; else echo '{}'; fi\n")
        os.chmod(fake_herdr, 0o755)
        return copy_root, scripts, bindir, exe

    def _cold_env(self, bindir, **extra):
        env = {
            "HOME": self.home,
            "TMPDIR": self.tmpdir,
            "XDG_STATE_HOME": self.xdg,
            "HERDR_ENV": "1",
            "PATH": bindir + ":/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        env.update(extra)
        return env

    def _assert_no_bytecode_or_residue(self, scripts):
        for base, dirs, files in os.walk(scripts):
            self.assertNotIn("__pycache__", dirs)
            for name in files:
                self.assertFalse(name.endswith(".pyc"), name)
                self.assertFalse(name.endswith(".lock"), name)
                self.assertFalse(name.startswith(".loc-"), name)
                self.assertFalse(".tmp." in name, name)

    def _run_cold_checks(self, copy_root, scripts, env, exe, snap_roots,
                         extra_env_prefix=("-B",)):
        before_empty = tuple(_snapshot(r) for r in snap_roots)
        proc = subprocess.run(
            [exe, "-B", "-c", "pass"], cwd=copy_root, capture_output=True,
            text=True, timeout=30, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        before = tuple(_snapshot(r) for r in snap_roots)
        self.assertEqual(_snapshot(scripts), before_empty[0])
        for argv, key in (
                (["doctor", "--json"], "checks"),
                (["doctor", "--clock", "--json"], "clock")):
            cmd = [exe, *extra_env_prefix, os.path.join(scripts, "hao"),
                   *argv]
            proc = subprocess.run(
                cmd, cwd=copy_root, capture_output=True, text=True,
                timeout=30, env=env)
            self.assertIn(proc.returncode, (0, 8),
                          (argv, proc.stdout, proc.stderr))
            data = json.loads(proc.stdout)
            self.assertIsInstance(data, dict)
            self.assertIn(key, data)
            if key == "checks":
                self.assertIsInstance(data[key], list)
                self.assertTrue(data[key])
            else:
                self.assertIsInstance(data[key], dict)
                self.assertIn("source", data[key])
                self.assertIn("comparison", data[key])
            after = tuple(_snapshot(r) for r in snap_roots)
            self.assertEqual(after, before, argv)
            self._assert_no_bytecode_or_residue(scripts)

    def test_cold_doctor_and_clock_subprocesses_write_nothing(self):
        copy_root, scripts, bindir, exe = self._setup_cold_copy()
        env = self._cold_env(bindir)
        roots = [scripts, self.home, self.tmpdir, self.xdg]
        self._run_cold_checks(copy_root, scripts, env, exe, roots)
        env_explicit = self._cold_env(
            bindir, HAO_STATE_DIR=self.state, HAO_TRUST_DIR=self.trust)
        roots_explicit = [scripts, self.state, self.trust, self.home,
                          self.tmpdir, self.xdg]
        self._run_cold_checks(copy_root, scripts, env_explicit, exe,
                              roots_explicit)

    def test_cold_doctor_suppresses_bytecode_without_env_flags(self):
        copy_root, scripts, bindir, exe = self._setup_cold_copy()
        env = {
            "HOME": self.home, "TMPDIR": self.tmpdir,
            "XDG_STATE_HOME": self.xdg, "HERDR_ENV": "1",
            "HAO_STATE_DIR": self.state, "HAO_TRUST_DIR": self.trust,
            "PATH": bindir + ":/usr/bin:/bin",
        }
        roots = [scripts, self.state, self.trust, self.home, self.tmpdir,
                 self.xdg]
        proc = subprocess.run(
            [exe, "-c", "pass"], cwd=copy_root, capture_output=True,
            text=True, timeout=30, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        before = tuple(_snapshot(r) for r in roots)
        for argv in (["doctor", "--json"], ["doctor", "--clock", "--json"]):
            proc = subprocess.run(
                [exe, os.path.join(scripts, "hao"), *argv],
                cwd=copy_root, capture_output=True, text=True,
                timeout=30, env=env)
            self.assertIn(proc.returncode, (0, 8),
                          (argv, proc.stdout, proc.stderr))
            data = json.loads(proc.stdout)
            self.assertIsInstance(data, dict)
            self.assertTrue("checks" in data or "clock" in data)
            self.assertEqual(tuple(_snapshot(r) for r in roots), before,
                             argv)
            self._assert_no_bytecode_or_residue(scripts)


class TestKeptRules(ReviewFixCase):
    def _diag(self):
        return hao._load_module("diagnostics", "diagnostics.py")

    def _ledger(self):
        return hao._load_module("hao_ledger", "ledger.py")

    def _run(self, recs, is_running=lambda rec: False, all_=False,
             now=None):
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        for fn in os.listdir(self.state):
            if fn.endswith(".json"):
                os.remove(os.path.join(self.state, fn))
        for name, rec in recs.items():
            self._write_rec(name, rec)
        calls = []

        def check(rec):
            calls.append(rec)
            return is_running(rec)
        try:
            out = self._diag().inspect_ledger_readonly(
                self._ledger(), self.state, check, all_=all_, now=now)
        except Exception as exc:
            self.fail(f"inspect_ledger_readonly raised {type(exc).__name__}: {exc}")
        return out, calls

    def test_protected_and_controlled_keep_rules_match_cleanup(self):
        now = 100000.0
        recs = {
            "c00000000001": {"status": "done", "record_kind": "trusted_peer",
                             "updated": now - 10},
            "c00000000002": {"status": "consumed", "record_kind": "trusted_peer",
                             "review_claim": {"x": 1}, "updated": now - 99999},
            "c00000000003": {"status": "running", "record_kind": "trusted_peer",
                             "expires_at": now - 10, "updated": now - 10},
            "c00000000004": {"status": "cancelled", "record_kind": "trusted_peer",
                             "updated": now - 4000,
                             "cancelled_at": now - 4000},
            "c00000000005": {"status": "done", "egress_kind": "card",
                             "updated": now - 99999, "expires_at": now - 10},
            "c00000000006": {"status": "consumed", "egress_kind": "card",
                             "updated": now - 99999},
        }
        # 1 kept (done not expired); 2 kept (consumed review_claim);
        # 3 kept (expired but not aged); 4 removed (cancelled >3600);
        # 5 kept (controlled non-consumed); 6 removed (consumed aged).
        out, _ = self._run(recs, now=now)
        self.assertEqual(out, {"ok": True, "removed": 0, "kept": 4})

    def test_ordinary_running_activity_and_remote_conservative(self):
        now = 100000.0
        recs = {
            "c00000000011": {"status": "running", "target": "w1:p1",
                             "updated": now - 99999},
            "c00000000012": {"status": "running", "target": "w1:p2",
                             "updated": now - 99999},
            "c00000000013": {"status": "running", "target": "w9:p1",
                             "machine": "remote-m", "updated": now - 99999},
            "c00000000014": {"status": "running", "target": "w1:p4",
                             "updated": now - 99999},
            "c00000000015": {"status": "done", "updated": now - 99999},
        }

        def active(rec):
            if rec["target"] == "w1:p1":
                return False
            if rec["target"] == "w1:p2":
                return True
            raise RuntimeError("unknown")
        out, calls = self._run(recs, is_running=active, now=now)
        # inactive local w1:p1 excluded; active w1:p2 kept; unknown w1:p4
        # kept; remote w9:p1 kept without calling is_running; done not kept.
        self.assertEqual(out, {"ok": True, "removed": 0, "kept": 3})
        self.assertFalse([r for r in calls if r.get("machine") == "remote-m"],
                         calls)
        out_all, _ = self._run(
            {"c00000000021": {"status": "running", "target": "w1:p1",
                              "updated": now - 10}},
            is_running=lambda rec: False, all_=True, now=now)
        self.assertEqual(out_all, {"ok": True, "removed": 0, "kept": 0})
        empty = self._diag().inspect_ledger_readonly(
            self._ledger(), os.path.join(self.root, "clean-missing"),
            lambda rec: True, now=now)
        self.assertEqual(empty["kept"], 0)

    def test_bad_timestamps_do_not_crash_and_keep_conservative(self):
        now = 100000.0
        recs = {
            "c00000000031": {"status": "running", "record_kind": "trusted_peer",
                             "updated": "bad", "expires_at": "bad"},
            "c00000000032": {"status": "running", "target": "w1:p1",
                             "updated": None, "expires_at": float("nan")},
        }
        out, _ = self._run(recs, is_running=lambda rec: True, now=now)
        self.assertTrue(out["ok"])
        self.assertEqual(out["kept"], 2)


class _PayloadProc:
    def __init__(self, payload=None, *, fail=()):
        self.payload = payload
        self.returncode = 0
        self.pid = 424242
        self.stdout = mock.Mock()
        self.stderr = mock.Mock()
        self.calls = 0
        self.fail = fail
        self.wait_calls = []

    def communicate(self, timeout=None):
        self.calls += 1
        if "io" in self.fail and self.calls == 1:
            raise OSError("pipe failed secret-stderr-text")
        if "timeout" in self.fail:
            if "twice" in self.fail or self.calls == 1:
                raise subprocess.TimeoutExpired("cmd", timeout)
        if "ki" in self.fail and self.calls == 1:
            raise KeyboardInterrupt()
        return json.dumps(self.payload), "secret-stderr-text"

    def kill(self):
        pass

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        self.returncode = -9
        return -9

    def poll(self):
        return self.returncode


class TestClockWindowAndReclaim(unittest.TestCase):
    def _clock(self):
        return hao._load_module("clock_compat", "clock_compat.py")

    def _seq(self, values):
        it = iter(values)

        def fn():
            try:
                return next(it)
            except StopIteration:
                return values[-1]
        return fn

    def _run_clock(self, clock_values, mono_values, payloads, **kw):
        clock = self._clock()
        created = []
        payloads = list(payloads)

        def popen(argv, **kwargs):
            proc = _PayloadProc(payloads[len(created)])
            created.append(proc)
            return proc
        out = clock.check_clock_compat(
            popen=popen, sleep=lambda _s: None,
            clock_fn=self._seq(clock_values),
            mono_fn=self._seq(mono_values), **kw)
        return out, created

    def test_slow_startup_windows_pass_while_shifted_children_fail(self):
        # Parent windows each contain their child sample; old global-window
        # calculation sees 102.4 - 100.0 = 2.4 vs 1.8 and reports fail.
        out, _ = self._run_clock(
            [100.0, 100.6, 101.8, 102.4],
            [10.0, 10.6, 11.8, 12.4],
            [{"mono": 10.5, "posix": 100.5},
             {"mono": 12.3, "posix": 102.3}])
        self.assertEqual(out["clock"]["comparison"], "pass", out)
        self.assertIs(out["ok"], True)

        out2, _ = self._run_clock(
            [100.0, 101.0, 100.0, 101.0],
            [10.0, 11.0, 10.0, 11.0],
            [{"mono": 10.5, "posix": 500.0},
             {"mono": 10.6, "posix": 501.0}])
        self.assertEqual(out2["clock"]["comparison"], "fail", out2)
        self.assertIs(out2["ok"], False)

        out3, _ = self._run_clock(
            [100.0, 105.0, 106.0, 111.0],
            [10.0, 15.0, 16.0, 21.0],
            [{"mono": 12.0, "posix": 102.0},
             {"mono": 18.0, "posix": 108.0}])
        self.assertIs(out3["ok"], False)
        self.assertEqual(out3["clock"]["comparison"], "unavailable", out3)
        self.assertEqual(out3["clock"]["reason"], "clock_unavailable")

        out4, _ = self._run_clock(
            [100.0, 100.9, 101.8, 102.7],
            [10.0, 10.9, 11.8, 12.7],
            [{"mono": 10.5, "posix": 100.5},
             {"mono": 12.3, "posix": 102.3}])
        self.assertEqual(out4["clock"]["comparison"], "pass", out4)

    def test_legacy_comparison_uses_each_child_window(self):
        out, _ = self._run_clock(
            [100.0, 100.5, 101.3, 101.8],
            [10.0, 10.5, 11.3, 11.8],
            [{"mono": 10.4, "posix": 100.4},
             {"mono": 11.7, "posix": 101.7}])
        self.assertEqual(out["clock"]["legacy_monotonic"], "comparable", out)
        self.assertEqual(out["clock"]["reason"], "ok")
        out2, _ = self._run_clock(
            [100.0, 100.5, 101.3, 101.8],
            [10.0, 10.5, 11.3, 11.8],
            [{"mono": 500.4, "posix": 100.4},
             {"mono": 500.7, "posix": 101.7}])
        self.assertEqual(out2["clock"]["legacy_monotonic"], "incompatible",
                         out2)
        self.assertEqual(out2["clock"]["reason"], "legacy_origin_differs")

    def test_reclaim_on_io_error_second_timeout_and_keyboard_interrupt(self):
        clock = self._clock()
        for fail, expected, exc_type in (
                ("io", "io", None),
                ("timeout-twice", "timeout", None),
                ("ki", None, KeyboardInterrupt)):
            with self.subTest(fail=fail):
                proc = _PayloadProc(fail=tuple(fail.split("-")))
                with mock.patch.object(clock.os, "killpg") as killpg:
                    try:
                        res, err = clock._run_child(
                            lambda *a, **k: proc, sys.executable, 0.1)
                    except KeyboardInterrupt:
                        if exc_type is not KeyboardInterrupt:
                            self.fail("unexpected KeyboardInterrupt")
                        res, err = None, None
                    else:
                        if exc_type is KeyboardInterrupt:
                            self.fail("KeyboardInterrupt not propagated")
                killpg.assert_called_with(proc.pid, clock.signal.SIGKILL)
                self.assertEqual(proc.stdout.close.call_count, 1)
                self.assertEqual(proc.stderr.close.call_count, 1)
                self.assertTrue(proc.wait_calls)
                if exc_type is None:
                    self.assertEqual(err, expected)
                    self.assertIsNone(res)
                    self.assertNotIn("secret-stderr-text", str((res, err)))

    def test_reclaim_real_timed_out_child_is_gone_and_pipes_closed(self):
        clock = self._clock()
        created = []

        def popen(*a, **k):
            p = subprocess.Popen(*a, **k)
            created.append(p)
            return p
        with mock.patch.object(clock, "FIXED_SNIPPET",
                               "import time; time.sleep(10)"):
            res, err = clock._run_child(popen, sys.executable, 0.1)
        self.assertEqual((res, err), (None, "timeout"))
        p = created[0]
        self.assertIsNotNone(p.returncode)
        self.assertTrue(p.stdout.closed)
        self.assertTrue(p.stderr.closed)
        with self.assertRaises(OSError):
            os.kill(p.pid, 0)


class TestDoctorConflict(ReviewFixCase):
    def test_clock_conflicts_predicate_direct_and_empty_values(self):
        with mock.patch.object(hao, "run_herdr",
                               side_effect=AssertionError("no herdr")), \
                mock.patch.object(hao, "_cmd_doctor_clock",
                                  return_value=0) as clock_cmd:
            for kwargs in (
                    {"clock": True, "machine": "m"},
                    {"clock": True, "machine": ""},
                    {"clock": True, "target": ""},
                    {"clock": True, "role": ""},
                    {"clock": True, "boundary": True},
                    {"clock": True, "task_pull": True},
            ):
                with self.subTest(kwargs=kwargs):
                    hao._ERROR_DETAIL = None
                    clock_cmd.reset_mock()
                    rc = hao.cmd_doctor(**kwargs)
                    self.assertEqual(rc, 2)
                    self.assertEqual(hao._ERROR_DETAIL,
                                     "--clock cannot be combined with other "
                                     "doctor options")
                    clock_cmd.assert_not_called()

    def test_main_conflict_exit_2_before_domain_policy_no_calls(self):
        before = _snapshot(self.root)
        with mock.patch.object(hao, "_pull_policy_state",
                               return_value="executor") as policy, \
                mock.patch.object(hao, "_cmd_doctor_clock",
                                  side_effect=AssertionError("clock")) as clk:
            rc, out, err, calls = self._run_main(
                ["doctor", "--clock", "--machine", "some-remote", "--json"],
                fake_herdr=lambda *a, **k: self.fail("no herdr"))
            self.assertEqual(rc, 2, (out, err))
            policy.assert_not_called()
            clk.assert_not_called()
            self.assertEqual(calls, [])
            payload = json.loads(out.strip().splitlines()[-1])
            self.assertEqual(set(payload), {"ok", "error", "exit"})
            self.assertEqual(payload["exit"], 2)
            self.assertEqual(payload["ok"], False)
            self.assertEqual(payload["error"],
                             "--clock cannot be combined with other doctor options")
            self.assertEqual(_snapshot(self.root), before)
            rc2, out2, err2, calls2 = self._run_main(
                ["doctor", "--clock", "--target", "", "--json"],
                fake_herdr=lambda *a, **k: self.fail("no herdr"))
            self.assertEqual(rc2, 2, (out2, err2))
            self.assertEqual(_snapshot(self.root), before)


if __name__ == "__main__":
    unittest.main()
