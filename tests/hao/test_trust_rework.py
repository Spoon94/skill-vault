import contextlib
import errno
import fcntl
import io
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import test_trust_marker as base

hao = base.hao


class TestProcessProbePlatforms(unittest.TestCase):
    def test_linux_proc_probe_uses_simulated_proc_root(self):
        def write_proc(root, pid, ppid, comm, ticks, environ):
            base_dir = os.path.join(root, str(pid))
            os.makedirs(base_dir, exist_ok=True)
            with open(os.path.join(base_dir, "stat"), "w",
                      encoding="utf-8") as fh:
                fh.write(
                    f"{pid} ({comm}) S {ppid} " + " ".join(["0"] * 17)
                    + f" {ticks} 0 0\n")
            with open(os.path.join(base_dir, "comm"), "w",
                      encoding="utf-8") as fh:
                fh.write(comm + "\n")
            with open(os.path.join(base_dir, "environ"), "wb") as fh:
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


def _read_exact(fd, count, timeout):
    chunks = b""
    deadline = time.monotonic() + timeout
    while len(chunks) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError(
                f"timeout reading {count} bytes, got {chunks!r}")
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            raise AssertionError(
                f"timeout reading {count} bytes, got {chunks!r}")
        try:
            chunk = os.read(fd, count - len(chunks))
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                chunk = b""
            else:
                raise
        if not chunk:
            raise AssertionError(
                f"EOF reading {count} bytes, got {chunks!r}")
        chunks += chunk
    return chunks


def _read_all(fd, timeout):
    chunks = b""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError(
                f"timeout reading child output, got {chunks!r}")
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            raise AssertionError(
                f"timeout reading child output, got {chunks!r}")
        try:
            chunk = os.read(fd, 4096)
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                return chunks
            raise
        if not chunk:
            return chunks
        chunks += chunk


def _wait_pid(pid, timeout):
    deadline = time.monotonic() + timeout
    while True:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return status
        if time.monotonic() >= deadline:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
            raise AssertionError("child did not exit before timeout")
        time.sleep(0.01)


def _pipe_has_data(fd):
    ready, _, _ = select.select([fd], [], [], 0)
    return bool(ready)


def _spawn_cli_child(argv, env, world, timeout=5.0):
    start_r, start_w = os.pipe()
    lock_r, lock_w = os.pipe()
    done_r, done_w = os.pipe()
    write_r, write_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(start_r)
        os.close(lock_r)
        os.close(done_r)
        os.close(write_r)
        wrote = {"done": False}
        try:
            world.hooks = []
            world.after_hooks = []
            world.calls = []

            def write_hook(w, call, machine):
                if (not wrote["done"]
                        and call[:2] in (["pane", "rename"],
                                         ["agent", "rename"])):
                    wrote["done"] = True
                    try:
                        os.write(write_w, b"W")
                    finally:
                        try:
                            os.close(write_w)
                        except OSError:
                            pass

            world.hooks.append(write_hook)
            hao._trust_gate = lambda *a, **k: None
            real_lock = hao._trust_mutation_lock

            @contextlib.contextmanager
            def signaled_lock(lock_timeout=None):
                os.write(lock_w, b"L")
                os.close(lock_w)
                with real_lock(timeout=lock_timeout):
                    yield

            hao._trust_mutation_lock = signaled_lock
            os.write(start_w, b"S")
            os.close(start_w)
            rc, out, err = base.run_cli(argv, env)
            payload = json.dumps({
                "rc": rc,
                "out": out,
                "err": err,
                "renames": [list(call) for call in world.renames()],
                "labels": {p.get("pane_id"): p.get("label")
                           for p in world.panes},
                "names": {a.get("pane_id"): a.get("name")
                          for a in world.agents},
            })
            os.write(done_w, payload.encode("utf-8"))
        except BaseException as exc:
            try:
                os.write(done_w, ("CHILD_ERROR:" + repr(exc)).encode("utf-8"))
            except Exception:
                pass
        finally:
            if not wrote["done"]:
                try:
                    os.close(write_w)
                except OSError:
                    pass
            try:
                os.close(done_w)
            except OSError:
                pass
            os._exit(0)

    os.close(start_w)
    os.close(lock_w)
    os.close(done_w)
    os.close(write_w)
    try:
        started = _read_exact(start_r, 1, timeout)
        if started != b"S":
            raise AssertionError(f"unexpected child start marker {started!r}")
        locked = _read_exact(lock_r, 1, timeout)
        if locked != b"L":
            raise AssertionError(f"child did not reach lock: {locked!r}")
    except BaseException:
        for fd in (start_r, lock_r, done_r, write_r):
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        raise
    os.close(start_r)
    os.close(lock_r)
    return {"pid": pid, "done_r": done_r, "write_r": write_r, "done": False}


def _finish_child(child, timeout=5.0):
    try:
        raw = _read_all(child["done_r"], timeout)
    finally:
        try:
            os.close(child["done_r"])
        except OSError:
            pass
    try:
        write_raw = _read_all(child["write_r"], timeout)
    finally:
        try:
            os.close(child["write_r"])
        except OSError:
            pass
    child["done"] = True
    _wait_pid(child["pid"], timeout)
    text = raw.decode("utf-8", "replace")
    if text.startswith("CHILD_ERROR:"):
        raise AssertionError(text)
    data = json.loads(text)
    data["write_event"] = write_raw
    return data


def _cleanup_child(child):
    if child is None or child.get("done"):
        return
    for key in ("done_r", "write_r"):
        if key in child:
            try:
                os.close(child[key])
            except OSError:
                pass
    try:
        os.kill(child["pid"], signal.SIGKILL)
    except OSError:
        pass
    try:
        os.waitpid(child["pid"], 0)
    except OSError:
        pass
    child["done"] = True


class TestTrustMutationLock(base.TrustCase):
    MANAGED_ENV = {"HERDR_PANE_ID": "w1:p1"}

    def setUp(self):
        super().setUp()
        seed_world = base.FullWorld()
        seed_world.add_pane("w1:p1", label="hao-raven-analyst-#trusted",
                            workspace="w1", kind="claude", name="raven")
        self.seed_human_grant(seed_world, "w1:p1", "raven", "analyst")

    def managed_world(self):
        world = base.FullWorld()
        caller = world.add_pane(
            "w1:p1", label="hao-raven-analyst-#trusted", workspace="w1",
            kind="claude", name="raven")
        target = world.add_pane(
            "w2:p9", label="", workspace="w2", kind="claude", name="alder")
        world.connect_caller(caller["agent_pid"], tool_comm="sh")
        return world, caller, target

    def run_full(self, world, argv, env=None, patch_gate=None):
        e = dict(self.base_env)
        if env:
            e.update(env)
        if patch_gate is None:
            gate = mock.Mock(
                side_effect=AssertionError("human gate must not run"))
        else:
            gate = patch_gate
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake), \
                mock.patch.object(hao, "_os_process_info",
                                  side_effect=world.os_info), \
                mock.patch.object(hao, "_os_direct_children",
                                  side_effect=world.os_children), \
                mock.patch.object(hao, "_os_process_pane_env_values",
                                  side_effect=world.os_env_values), \
                mock.patch.object(hao, "_trust_gate", gate):
            return base.run_cli(argv, e)

    def grant_args(self):
        return ["name", "w2:p9", "birch", "--role", "analyst",
                "--trusted", "--json"]

    @contextlib.contextmanager
    def patched_lock_root(self):
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root, 0o700)
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=root):
                yield root

    @contextlib.contextmanager
    def hold_lock(self):
        ready = threading.Event()
        release = threading.Event()
        errors = []

        def worker():
            try:
                with hao._trust_mutation_lock():
                    ready.set()
                    release.wait(10)
            except BaseException as exc:
                errors.append(exc)
                ready.set()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        try:
            if not ready.wait(5):
                raise AssertionError("lock holder did not start")
            if errors:
                raise errors[0]
            yield
        finally:
            release.set()
            thread.join(5)
            if thread.is_alive():
                raise AssertionError("lock holder did not stop")
        if errors:
            raise errors[0]

    def assert_lock_busy(self, rc, out, world, err=""):
        self.assertEqual(rc, 11, out)
        payload = self.policy_payload(out)
        self.assertEqual(payload["error_code"], "E_TRUST_AUTHORITY")
        self.assertEqual(payload["field"], "trust_write_lock")
        self.assertNotIn("granted_by", out)
        self.assertNotIn('"ok": true', out)
        self.assertEqual(world.renames(), [])
        detail = ("another trust change is in progress; no name or trust "
                  "marker was written; check with hao list --show-trust and "
                  "retry")
        self.assertIn(detail, err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(
            len([line for line in out.splitlines() if line.strip()]), 1)
        self.assertEqual(
            len([line for line in err.splitlines() if line.strip()]), 1)

    def assert_lock_unavailable(self, rc, out, world):
        self.assertEqual(rc, 8, out)
        self.assertNotIn('"ok": true', out)
        self.assertEqual(world.renames(), [])

    def test_lock_busy_timeout_for_grant_revoke_and_restore(self):
        with self.patched_lock_root():
            with self.hold_lock(), \
                    mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.05):
                world, _caller, _target = self.managed_world()
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assert_lock_busy(rc, out, world, err)
            with self.hold_lock(), \
                    mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.05):
                world = base.World(
                    panes=[{"pane_id": "w2:p9",
                            "label": "hao-raven-analyst-#trusted",
                            "agent": "agent", "cwd": "repo"}],
                    agents=[{"pane_id": "w2:p9", "name": "raven",
                             "agent_status": "idle"}])
                gate = mock.Mock(return_value=None)
                rc, out, err = self.run_world(
                    world, ["name", "w2:p9", "birch", "--role", "analyst",
                            "--untrusted", "--json"], patch_gate=gate)
                self.assert_lock_busy(rc, out, world, err)
                gate.assert_called_once()
            with self.hold_lock(), \
                    mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.05):
                world = base.World(
                    panes=[{"pane_id": "w2:p1",
                            "label": "hao-raven-analyst-#trusted",
                            "agent": "agent", "cwd": "repo"}],
                    agents=[{"pane_id": "w2:p1", "name": "old",
                             "agent_status": "idle"}])
                rc, out, err = self.run_world(
                    world, ["restore", "w2", "--json"])
                self.assert_lock_busy(rc, out, world, err)
                self.assertEqual(world.calls, [])

    def test_lock_unavailable_for_grant_revoke_and_restore(self):
        for root_kind in ("missing", "regular_file"):
            with self.subTest(root=root_kind):
                missing = os.path.join(self.tmp.name, "missing-lock-root")
                regular = os.path.join(self.tmp.name, "lock-root-file")
                with open(regular, "w", encoding="utf-8") as fh:
                    fh.write("not a directory")
                path = missing if root_kind == "missing" else regular
                with mock.patch.object(hao, "_trust_lock_root",
                                       return_value=path):
                    world, _caller, _target = self.managed_world()
                    rc, out, err = self.run_full(
                        world, self.grant_args(), env=self.MANAGED_ENV)
                    self.assert_lock_unavailable(rc, out, world)
                    self.assertIn("trust write lock is unavailable", err)
                    world = base.World(
                        panes=[{"pane_id": "w2:p9",
                                "label": "hao-raven-analyst-#trusted",
                                "agent": "agent", "cwd": "repo"}],
                        agents=[{"pane_id": "w2:p9", "name": "raven",
                                 "agent_status": "idle"}])
                    gate = mock.Mock(return_value=None)
                    rc, out, err = self.run_world(
                        world, ["name", "w2:p9", "birch", "--role", "analyst",
                                "--untrusted", "--json"], patch_gate=gate)
                    self.assert_lock_unavailable(rc, out, world)
                    self.assertIn("trust write lock is unavailable", err)
                    world = base.World(
                        panes=[{"pane_id": "w2:p1",
                                "label": "hao-raven-analyst-#trusted",
                                "agent": "agent", "cwd": "repo"}],
                        agents=[{"pane_id": "w2:p1", "name": "old",
                                 "agent_status": "idle"}])
                    rc, out, err = self.run_world(
                        world, ["restore", "w2", "--json"])
                    self.assert_lock_unavailable(rc, out, world)
                    self.assertIn("trust write lock is unavailable", err)
                    self.assertEqual(world.calls, [])

    def test_lock_release_after_success_failure_exception_and_child_exit(self):
        with self.patched_lock_root() as root:
            with hao._trust_mutation_lock(timeout=0.1):
                pass
            with hao._trust_mutation_lock(timeout=0.1):
                pass
            with self.assertRaises(RuntimeError):
                with hao._trust_mutation_lock(timeout=0.1):
                    raise RuntimeError("boom")
            with hao._trust_mutation_lock(timeout=0.1):
                pass
            ready_r, ready_w = os.pipe()
            pid = os.fork()
            if pid == 0:
                os.close(ready_r)
                try:
                    with hao._trust_mutation_lock(timeout=1.0):
                        os.write(ready_w, b"1")
                        os.close(ready_w)
                        os._exit(0)
                finally:
                    os._exit(0)
            os.close(ready_w)
            try:
                self.assertEqual(_read_exact(ready_r, 1, 5), b"1")
            finally:
                os.close(ready_r)
            _wait_pid(pid, 5)
            with hao._trust_mutation_lock(timeout=0.1):
                pass
            self.assertEqual(os.listdir(root), [])

            world, _caller, target = self.managed_world()

            def after_rename(w, call, machine):
                if call[:2] == ["agent", "rename"]:
                    w.processes[target["agent_pid"]]["start"] = (
                        "2026-12-22 11:11:11")
            world.after_hooks.append(after_rename)
            rc, out, _err = self.run_full(
                world, self.grant_args(), env=self.MANAGED_ENV)
            self.assertEqual(rc, 11, out)
            self.assertEqual(target["pane"]["label"], "")
            with hao._trust_mutation_lock(timeout=0.1):
                pass
            self.assertEqual(os.listdir(root), [])

    def test_lock_root_ignores_env_and_two_processes_contend(self):
        import pwd
        expected = os.path.realpath(pwd.getpwuid(os.geteuid()).pw_dir)
        with mock.patch.dict(os.environ, {
                "HOME": os.path.join(self.tmp.name, "home-x"),
                "TMPDIR": self.tmp.name,
                "HAO_STATE_DIR": os.path.join(self.tmp.name, "state-x")}):
            self.assertEqual(hao._trust_lock_root(), expected)

        probe = (
            "import json, os, sys, types\n"
            "from importlib.machinery import SourceFileLoader\n"
            "loader = SourceFileLoader('hao_probe', sys.argv[1])\n"
            "mod = types.ModuleType(loader.name)\n"
            "loader.exec_module(mod)\n"
            "root = mod._trust_lock_root()\n"
            "st = os.stat(root)\n"
            "meta = {'root': root, 'ino': st.st_ino, 'dev': st.st_dev}\n"
        )
        script_a = probe + (
            "with mod._trust_mutation_lock(timeout=5):\n"
            "    print(json.dumps(meta), flush=True)\n"
            "    sys.stdin.readline()\n"
        )
        script_b = probe + (
            "try:\n"
            "    with mod._trust_mutation_lock(timeout=0.1):\n"
            "        meta['result'] = 'granted'\n"
            "except mod._TrustLockBusy:\n"
            "    meta['result'] = 'busy'\n"
            "except Exception as exc:\n"
            "    meta['result'] = 'error:' + type(exc).__name__\n"
            "print(json.dumps(meta), flush=True)\n"
        )
        env_a = dict(os.environ)
        for key, suffix in (("HOME", "home-a"), ("TMPDIR", "tmp-a"),
                            ("HAO_STATE_DIR", "state-a")):
            path = os.path.join(self.tmp.name, suffix)
            os.makedirs(path, exist_ok=True)
            env_a[key] = path
        env_b = dict(os.environ)
        for key, suffix in (("HOME", "home-b"), ("TMPDIR", "tmp-b"),
                            ("HAO_STATE_DIR", "state-b")):
            path = os.path.join(self.tmp.name, suffix)
            os.makedirs(path, exist_ok=True)
            env_b[key] = path
        hao_path = os.path.realpath(hao._hao_script())
        proc_a = subprocess.Popen(
            [sys.executable, "-c", script_a, hao_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env_a)
        proc_b = None
        try:
            ready, _, _ = select.select([proc_a.stdout], [], [], 5)
            self.assertTrue(ready, "holder did not print lock ownership")
            meta_a = json.loads(proc_a.stdout.readline())
            self.assertEqual(meta_a["root"], expected)
            proc_b = subprocess.run(
                [sys.executable, "-c", script_b, hao_path],
                capture_output=True, text=True, env=env_b, timeout=5)
            self.assertEqual(proc_b.returncode, 0, proc_b.stderr)
            meta_b = json.loads(proc_b.stdout.strip().splitlines()[-1])
            self.assertEqual(meta_b["root"], meta_a["root"])
            self.assertEqual(meta_b["ino"], meta_a["ino"])
            self.assertEqual(meta_b["dev"], meta_a["dev"])
            self.assertEqual(meta_b["result"], "busy")
            proc_a.stdin.write("\n")
            proc_a.stdin.flush()
            proc_a.wait(timeout=5)
        finally:
            if proc_a.poll() is None:
                proc_a.kill()
                proc_a.wait(timeout=5)
            for stream in (proc_a.stdin, proc_a.stdout, proc_a.stderr):
                if stream is not None:
                    stream.close()
            if proc_b is not None:
                pass

    def test_grant_takes_lock_once_and_releases_after_success(self):
        opened = []
        with self.patched_lock_root() as root:
            real_open = hao.os.open

            def counting_open(path, flags, *args, **kwargs):
                try:
                    if os.path.realpath(str(path)) == os.path.realpath(root):
                        opened.append(str(path))
                except Exception:
                    pass
                return real_open(path, flags, *args, **kwargs)

            state_before = (sorted(os.listdir(self.state))
                            if os.path.isdir(self.state) else None)
            with mock.patch.object(hao.os, "open", side_effect=counting_open):
                world, _caller, target = self.managed_world()
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip().splitlines()[-1])
            self.assertEqual(data["granted_by"], "agent:raven")
            self.assertEqual(target["pane"]["label"],
                             "hao-birch-analyst-#trusted")
            self.assertEqual(len(opened), 1)
            self.assertEqual(os.listdir(root), [])
            state_after = (sorted(os.listdir(self.state))
                           if os.path.isdir(self.state) else None)
            self.assertEqual(state_after, state_before)
            with hao._trust_mutation_lock(timeout=0.1):
                pass

    def test_grant_rechecks_revoked_caller_inside_lock(self):
        with self.patched_lock_root():
            world, caller, target = self.managed_world()
            ready = threading.Event()
            attempted = threading.Event()
            stripped = threading.Event()
            holder_errors = []

            def holder():
                try:
                    with hao._trust_mutation_lock():
                        ready.set()
                        if not attempted.wait(5):
                            holder_errors.append("auth probe not reached")
                            return
                        caller["pane"]["label"] = "hao-raven-analyst"
                        stripped.set()
                except BaseException as exc:
                    holder_errors.append(exc)

            thread = threading.Thread(target=holder, daemon=True)
            thread.start()
            try:
                self.assertTrue(ready.wait(5))
                probed = {"done": False}

                def auth_probe(w, call, machine):
                    if (not probed["done"]
                            and call[:2] == ["pane", "process-info"]
                            and "w1:p1" in call):
                        probed["done"] = True
                        attempted.set()
                        self.assertTrue(stripped.wait(5))

                world.after_hooks.append(auth_probe)
                rc, out, _err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
            finally:
                attempted.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(holder_errors, [])
            self.assertEqual(rc, 11, out)
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertNotIn("granted_by", out)
            self.assertEqual(world.renames(), [])
            self.assertEqual(target["pane"]["label"], "")
            self.assertEqual(target["agent"]["name"], "alder")
            self.assertEqual(caller["pane"]["label"], "hao-raven-analyst")

    def test_lock_external_marker_change_before_caller_read_rejected(self):
        with self.subTest(case="before_lock"):
            with self.patched_lock_root():
                world, caller, target = self.managed_world()
                mutated = {"done": False}

                def before_caller_read(w, call, machine):
                    if (not mutated["done"]
                            and call[:2] == ["pane", "process-info"]
                            and "w1:p1" in call):
                        mutated["done"] = True
                        caller["pane"]["label"] = "hao-raven-analyst"

                world.after_hooks.append(before_caller_read)
                rc, out, _err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assertEqual(rc, 11, out)
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assertNotIn("granted_by", out)
                self.assertEqual(world.renames(), [])
                self.assertEqual(target["pane"]["label"], "")
                self.assertEqual(target["agent"]["name"], "alder")

        with self.subTest(case="during_final_caller_chain"):
            with self.patched_lock_root():
                world, caller, target = self.managed_world()
                mutated = {"done": False}

                def during_final_chain(w, call, machine):
                    if (not mutated["done"]
                            and target["agent"]["name"] == "birch"
                            and call[:2] == ["pane", "process-info"]
                            and "w1:p1" in call):
                        mutated["done"] = True
                        caller["pane"]["label"] = "hao-raven-analyst"

                world.after_hooks.append(during_final_chain)
                rc, out, _err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assertEqual(rc, 11, out)
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assertNotIn("granted_by", out)
                self.assertEqual(world.renames(("pane", "rename")), [])
                self.assertEqual(len(world.renames(("agent", "rename"))), 1)
                self.assertEqual(target["pane"]["label"], "")
                self.assertEqual(target["agent"]["name"], "birch")
                self.assertEqual(caller["pane"]["label"],
                                 "hao-raven-analyst")

    def test_revoke_revalidates_after_gate_for_label_and_instance(self):
        cases = (
            ("marker_removed", lambda t: t["pane"].update(
                label="hao-raven-analyst")),
            ("label_changed", lambda t: t["pane"].update(
                label="hao-birch-techlead-#trusted")),
            ("instance_changed", lambda t: t["agent"].update(id="new-id")),
        )
        for label, mutate in cases:
            with self.subTest(case=label):
                with self.patched_lock_root():
                    world = base.FullWorld()
                    target = world.add_pane(
                        "w2:p9", label="hao-raven-analyst-#trusted",
                        workspace="w2", kind="claude", name="raven",
                        agent_fields={"id": "old-id"})
                    gate = mock.Mock(return_value=None)
                    gate.side_effect = lambda *a, **k: mutate(target)
                    rc, out, _err = self.run_full(
                        world, ["name", "w2:p9", "birch", "--role", "analyst",
                                "--untrusted", "--json"], patch_gate=gate)
                    self.assertEqual(rc, 11, out)
                    self.assertEqual(
                        self.policy_payload(out)["error_code"],
                        "E_TRUST_BINDING")
                    gate.assert_called_once()
                    self.assertEqual(world.renames(), [])

    def test_revoke_revalidates_agent_identity_and_coordinates(self):
        for machine in (None, "lab"):
            for case in ("renamed", "disappeared", "appeared",
                         "pane_id_changed", "workspace_changed"):
                with self.subTest(machine=machine, case=case):
                    with self.patched_lock_root():
                        world = base.FullWorld()
                        target = world.add_pane(
                            "w2:p9", label="hao-raven-analyst-#trusted",
                            workspace="w2", kind="claude", name="raven")
                        removed = dict(target["agent"])
                        if case == "appeared":
                            world.agents.remove(target["agent"])

                        def mutate(*_args, case=case, target=target,
                                   removed=removed, world=world, **_kwargs):
                            if case == "renamed":
                                target["agent"]["name"] = "other"
                            elif case == "disappeared":
                                world.agents.remove(target["agent"])
                            elif case == "appeared":
                                world.agents.append(removed)
                            elif case == "pane_id_changed":
                                world.pane_overrides["w2:p9"] = {
                                    "pane_id": "w2:p8"}
                            elif case == "workspace_changed":
                                world.pane_overrides["w2:p9"] = {
                                    "workspace_id": "w9"}
                            return None

                        gate = mock.Mock(return_value=None)
                        gate.side_effect = mutate
                        argv = ["name", "w2:p9", "birch", "--role", "analyst",
                                "--untrusted", "--json"]
                        if machine is not None:
                            argv += ["--machine", machine]
                        rc, out, err = self.run_full(
                            world, argv, patch_gate=gate)
                        self.assertEqual(rc, 11, (out, err))
                        self.assertEqual(
                            self.policy_payload(out)["error_code"],
                            "E_TRUST_BINDING")
                        self.assertNotIn("granted_by", out)
                        gate.assert_called_once()
                        self.assertEqual(
                            world.renames(("pane", "rename")), [])
                        self.assertEqual(
                            world.renames(("agent", "rename")), [])

    def test_revoke_rejects_initial_and_locked_agent_coordinate_conflicts(self):
        cases = ("initial_pane_pane_id", "initial_agent_pane_id",
                 "initial_agent_workspace", "lock_agent_pane_id",
                 "lock_agent_workspace")
        for machine in (None, "lab"):
            for case in cases:
                with self.subTest(machine=machine, case=case):
                    with self.patched_lock_root():
                        world = base.FullWorld()
                        target = world.add_pane(
                            "w2:p9", label="hao-raven-analyst-#trusted",
                            workspace="w2", kind="claude", name="raven")
                        gate = mock.Mock(return_value=None)
                        initial_conflict = case.startswith("initial_")
                        if case == "initial_pane_pane_id":
                            world.pane_overrides["w2:p9"] = {
                                "pane_id": "w2:p8"}

                            def restore(*_a, **_k):
                                world.pane_overrides.pop("w2:p9", None)
                                return None

                            gate.side_effect = restore
                        elif case == "initial_agent_pane_id":
                            world.agent_overrides["w2:p9"] = {
                                "pane_id": "w2:p8"}
                        elif case == "initial_agent_workspace":
                            world.agent_overrides["w2:p9"] = {
                                "workspace_id": "w9"}
                        else:
                            def mutate(*_a, case=case, world=world, **_k):
                                if case == "lock_agent_pane_id":
                                    world.agent_overrides["w2:p9"] = {
                                        "pane_id": "w2:p8"}
                                else:
                                    world.agent_overrides["w2:p9"] = {
                                        "workspace_id": "w9"}
                                return None

                            gate.side_effect = mutate
                        argv = ["name", "w2:p9", "birch", "--role",
                                "analyst", "--untrusted", "--json"]
                        if machine is not None:
                            argv += ["--machine", machine]
                        rc, out, err = self.run_full(
                            world, argv, patch_gate=gate)
                        self.assertEqual(rc, 11, (out, err))
                        self.assertEqual(
                            self.policy_payload(out)["error_code"],
                            "E_TRUST_BINDING")
                        self.assertNotIn("granted_by", out)
                        self.assertEqual(
                            world.renames(("pane", "rename")), [])
                        self.assertEqual(
                            world.renames(("agent", "rename")), [])
                        if initial_conflict:
                            gate.assert_not_called()
                        else:
                            gate.assert_called_once()

    def test_tab_qualifier_rechecked_inside_lock_for_both_flags(self):
        for trusted in (True, False):
            for case, new_tab in (("changed", "w2:t2"),
                                  ("missing", None)):
                with self.subTest(flag=trusted, case=case):
                    with self.patched_lock_root():
                        initial_label = (
                            "" if trusted
                            else "hao-alder-analyst-#trusted")
                        world = base.World(
                            panes=[{"pane_id": "w2:p9",
                                    "label": initial_label,
                                    "agent": "claude", "cwd": "repo",
                                    "tab_id": "w2:t1"}],
                            agents=[{"pane_id": "w2:p9", "name": "alder",
                                     "agent_status": "idle"}])
                        gate = mock.Mock(return_value=None)

                        def mutate(*_a, new_tab=new_tab, world=world, **_k):
                            pane = world._pane("w2:p9")
                            if new_tab is None:
                                pane.pop("tab_id", None)
                            else:
                                pane["tab_id"] = new_tab
                            return None

                        gate.side_effect = mutate
                        flag = "--trusted" if trusted else "--untrusted"
                        rc, out, err = self.run_world(
                            world,
                            ["name", "w2:t1:p9", "birch", "--role",
                             "analyst", flag, "--json"],
                            patch_gate=gate)
                        expected_rc = 3 if new_tab is not None else 8
                        self.assertEqual(rc, expected_rc, (out, err))
                        if new_tab is not None:
                            self.assertIn(
                                "pane w2:t1:p9 not found", err)
                        else:
                            self.assertIn(
                                "herdr returned invalid pane metadata", err)
                        self.assertNotIn('"ok": true', out)
                        gate.assert_called_once()
                        self.assertEqual(
                            world.renames(("pane", "rename")), [])
                        self.assertEqual(
                            world.renames(("agent", "rename")), [])

    def test_lock_fd_closed_when_acquire_interrupted(self):
        with self.patched_lock_root() as root:
            opened = []
            real_open = hao.os.open

            def capture_open(path, flags, *args, **kwargs):
                fd = real_open(path, flags, *args, **kwargs)
                opened.append(fd)
                return fd

            with mock.patch.object(
                    hao.os, "open", side_effect=capture_open), \
                    mock.patch.object(
                        hao.os, "fstat",
                        side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    with hao._trust_mutation_lock(timeout=0.1):
                        self.fail("lock body must not run")
            self.assertEqual(len(opened), 1)
            with self.assertRaises(OSError):
                os.fstat(opened[0])
            fd2 = os.open(root, os.O_RDONLY
                          | getattr(os, "O_DIRECTORY", 0))
            try:
                fcntl.flock(fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd2, fcntl.LOCK_UN)
            finally:
                os.close(fd2)
            with hao._trust_mutation_lock(timeout=0.1):
                pass

    def test_revoke_allows_stable_shell_only_target(self):
        for machine in (None, "lab"):
            with self.subTest(machine=machine):
                with self.patched_lock_root():
                    world = base.FullWorld()
                    target = world.add_pane(
                        "w2:p9", label="hao-raven-analyst-#trusted",
                        workspace="w2", kind="claude", name="raven")
                    world.agents.remove(target["agent"])
                    target["pane"]["agent"] = None
                    gate = mock.Mock(return_value=None)
                    argv = ["name", "w2:p9", "birch", "--role", "analyst",
                            "--untrusted", "--json"]
                    if machine is not None:
                        argv += ["--machine", machine]
                    rc, out, err = self.run_full(
                        world, argv, patch_gate=gate)
                    self.assertEqual(rc, 0, (out, err))
                    data = json.loads(out.strip().splitlines()[-1])
                    self.assertTrue(data["ok"])
                    self.assertEqual(data["label"], "hao-birch-analyst")
                    self.assertNotIn("granted_by", out)
                    gate.assert_called_once()
                    self.assertEqual(target["pane"]["label"],
                                     "hao-birch-analyst")
                    self.assertEqual(
                        world.renames(("agent", "rename")), [])
                    self.assertEqual(
                        len(world.renames(("pane", "rename"))), 1)

    def test_revoke_agent_rename_failure_hints_marker_removed(self):
        with self.patched_lock_root():
            world = base.FullWorld()
            target = world.add_pane(
                "w2:p9", label="hao-raven-analyst-#trusted",
                workspace="w2", kind="claude", name="raven")
            world.agent_rename_mode = "fail"
            gate = mock.Mock(return_value=None)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--untrusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 8, (out, err))
            self.assertIn("trust marker was removed", err)
            self.assertIn("name needs verification", err)
            self.assertNotIn("granted_by", out)
            gate.assert_called_once()
            self.assertEqual(target["pane"]["label"], "hao-birch-analyst")
            self.assertEqual(target["agent"]["name"], "raven")
            self.assertEqual(
                len(world.renames(("pane", "rename"))), 1)
            self.assertEqual(
                len(world.renames(("agent", "rename"))), 1)

    def test_lock_root_resolution_errors_are_unavailable_without_traceback(self):
        def pwd_patch(value=None, exc=None):
            if exc is not None:
                return mock.patch("pwd.getpwuid", side_effect=exc)
            return mock.patch("pwd.getpwuid",
                              return_value=types.SimpleNamespace(
                                  pw_dir=value))

        modes = (
            ("pwd_keyerror", lambda: pwd_patch(exc=KeyError("uid"))),
            ("empty_home", lambda: pwd_patch(value="")),
            ("relative_home", lambda: pwd_patch(value="relative/path")),
            ("root_raises", lambda: mock.patch.object(
                hao, "_trust_lock_root", side_effect=RuntimeError("boom"))),
        )
        for mode, patch_factory in modes:
            with self.subTest(mode=mode, op="grant"):
                with patch_factory():
                    world, _caller, _target = self.managed_world()
                    rc, out, err = self.run_full(
                        world, self.grant_args(), env=self.MANAGED_ENV)
                    self.assert_lock_unavailable(rc, out, world)
                    self.assertIn("trust write lock is unavailable", err)
                    self.assertNotIn("Traceback", err + out)
            with self.subTest(mode=mode, op="revoke"):
                with patch_factory():
                    world = base.World(
                        panes=[{"pane_id": "w2:p9",
                                "label": "hao-raven-analyst-#trusted",
                                "agent": "agent", "cwd": "repo"}],
                        agents=[{"pane_id": "w2:p9", "name": "raven",
                                 "agent_status": "idle"}])
                    gate = mock.Mock(return_value=None)
                    rc, out, err = self.run_world(
                        world, ["name", "w2:p9", "birch", "--role",
                                "analyst", "--untrusted", "--json"],
                        patch_gate=gate)
                    self.assert_lock_unavailable(rc, out, world)
                    self.assertIn("trust write lock is unavailable", err)
                    self.assertNotIn("Traceback", err + out)
                    gate.assert_called_once()
            with self.subTest(mode=mode, op="restore"):
                with patch_factory():
                    world = base.World(
                        panes=[{"pane_id": "w2:p1",
                                "label": "hao-raven-analyst-#trusted",
                                "agent": "agent", "cwd": "repo"}],
                        agents=[{"pane_id": "w2:p1", "name": "old",
                                 "agent_status": "idle"}])
                    rc, out, err = self.run_world(
                        world, ["restore", "w2", "--json"])
                    self.assert_lock_unavailable(rc, out, world)
                    self.assertIn("trust write lock is unavailable", err)
                    self.assertNotIn("Traceback", err + out)
                    self.assertEqual(world.calls, [])

    def test_ordinary_and_dry_run_never_touch_lock_root(self):
        with mock.patch.object(
                hao, "_trust_lock_root",
                side_effect=AssertionError("lock root must not be read")):
            world = base.World(
                panes=[{"pane_id": "w2:p9", "label": "",
                        "agent": "agent", "cwd": "repo"}],
                agents=[{"pane_id": "w2:p9", "name": "alder",
                         "agent_status": "idle"}],
                widths={"w2:p9": 120})
            rc, out, err = self.run_world(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--json"])
            self.assertEqual(rc, 0, (out, err))
            world.reset()
            rc, out, err = self.run_world(
                world, ["ask", "w2:p9", "hello", "--mode", "sentinel",
                        "--json"])
            self.assertEqual(rc, 0, (out, err))
            world.reset()
            rc, out, err = self.run_world(
                world, ["say", "w2:p9", "hello", "--json"])
            self.assertEqual(rc, 0, (out, err))

            gate = mock.Mock(side_effect=AssertionError("gate must not run"))
            world = base.World(
                panes=[{"pane_id": "w2:p9", "label": "",
                        "agent": "agent", "cwd": "repo"}],
                agents=[{"pane_id": "w2:p9", "name": "alder",
                         "agent_status": "idle"}])
            rc, out, err = self.run_world(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--trusted", "--dry-run", "--json"], patch_gate=gate)
            self.assertEqual(rc, 0, (out, err))
            world = base.World(
                panes=[{"pane_id": "w2:p9",
                        "label": "hao-raven-analyst-#trusted",
                        "agent": "agent", "cwd": "repo"}],
                agents=[{"pane_id": "w2:p9", "name": "raven",
                         "agent_status": "idle"}])
            rc, out, err = self.run_world(
                world, ["name", "w2:p9", "birch", "--role", "analyst",
                        "--untrusted", "--dry-run", "--json"],
                patch_gate=gate)
            self.assertEqual(rc, 0, (out, err))
            world = base.World(
                panes=[{"pane_id": "w2:p1",
                        "label": "hao-raven-analyst-#trusted",
                        "agent": "agent", "cwd": "repo"}],
                agents=[{"pane_id": "w2:p1", "name": "old",
                         "agent_status": "idle"}])
            rc, out, err = self.run_world(
                world, ["restore", "w2", "--dry-run", "--json"])
            self.assertEqual(rc, 0, (out, err))
            gate.assert_not_called()

    def _spawn_on_last_caller_read(self, world, target, argv, env):
        state = {"child": None, "spawned": False, "checked": False,
                 "early_done": None, "early_write": None,
                 "final_checked": False, "final_early_done": None,
                 "final_early_write": None}

        def spawn_hook(w, call, machine):
            if state["spawned"]:
                return
            if (call[:2] == ["agent", "get"] and len(call) > 2
                    and call[2] == "w1:p1"
                    and target["agent"]["name"] == "birch"):
                state["child"] = _spawn_cli_child(argv, env, w)
                state["spawned"] = True

        def check_hook(w, call, machine):
            if (state["spawned"]
                    and w._pane("w2:p9")["label"].startswith("hao-birch")):
                if not state["checked"]:
                    state["early_done"] = _pipe_has_data(
                        state["child"]["done_r"])
                    state["early_write"] = _pipe_has_data(
                        state["child"]["write_r"])
                    state["checked"] = True
                if (not state["final_checked"]
                        and call[:2] == ["pane", "process-info"]
                        and "w2:p9" in call):
                    state["final_early_done"] = _pipe_has_data(
                        state["child"]["done_r"])
                    state["final_early_write"] = _pipe_has_data(
                        state["child"]["write_r"])
                    state["final_checked"] = True

        world.after_hooks.extend([spawn_hook, check_hook])
        return state

    def test_grant_holds_lock_before_later_revoke_child_and_no_cascade(self):
        with self.patched_lock_root():
            world, _caller, target = self.managed_world()
            env = dict(self.base_env)
            env.update({"HERDR_PANE_ID": None})
            state = self._spawn_on_last_caller_read(
                world, target,
                ["name", "w1:p1", "raven", "--role", "analyst",
                 "--untrusted", "--json"], env)
            try:
                rc, out, err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                self.assertEqual(rc, 0, (out, err))
                self.assertTrue(state["spawned"])
                self.assertTrue(state["checked"])
                self.assertIs(state["early_done"], False)
                self.assertIs(state["early_write"], False)
                self.assertTrue(state["final_checked"])
                self.assertIs(state["final_early_done"], False)
                self.assertIs(state["final_early_write"], False)
                data = json.loads(out.strip().splitlines()[-1])
                self.assertEqual(data["granted_by"], "agent:raven")
                self.assertEqual(target["pane"]["label"],
                                 "hao-birch-analyst-#trusted")
                child_data = _finish_child(state["child"])
                self.assertEqual(child_data["rc"], 0,
                                 (child_data["out"], child_data["err"]))
                self.assertEqual(child_data["write_event"], b"W")
                self.assertEqual(child_data["labels"].get("w1:p1"),
                                 "hao-raven-analyst")
                self.assertFalse(any(
                    call[2] == "w2:p9" for call in child_data["renames"]))
                self.assertEqual(target["pane"]["label"],
                                 "hao-birch-analyst-#trusted")
            finally:
                _cleanup_child(state["child"])

    def test_restore_and_grant_lock_order_both_ways(self):
        with self.subTest(order="restore_first"):
            with self.patched_lock_root():
                world, caller, target = self.managed_world()
                ready = threading.Event()
                auth_done = threading.Event()
                stripped = threading.Event()
                restore_result = {}

                def restore_worker():
                    try:
                        with hao._trust_mutation_lock():
                            ready.set()
                            if not auth_done.wait(5):
                                restore_result["error"] = "auth timeout"
                                return
                            saved = (hao._JSON_OUTPUT, hao._JSON_HANDLED,
                                     hao._ERROR_DETAIL, hao._POLICY_ERROR)
                            try:
                                hao._JSON_OUTPUT = True
                                hao._JSON_HANDLED = False
                                with contextlib.redirect_stdout(io.StringIO()), \
                                        contextlib.redirect_stderr(io.StringIO()):
                                    restore_result["rc"] = (
                                        hao._cmd_restore_locked(
                                            "w1", False, True, False,
                                            None, None))
                            finally:
                                (hao._JSON_OUTPUT, hao._JSON_HANDLED,
                                 hao._ERROR_DETAIL, hao._POLICY_ERROR) = saved
                            stripped.set()
                    except BaseException as exc:
                        restore_result["error"] = repr(exc)
                        stripped.set()

                worker = threading.Thread(target=restore_worker, daemon=True)
                worker.start()
                self.assertTrue(ready.wait(5))
                probed = {"done": False}

                def auth_probe(w, call, machine):
                    if (not probed["done"]
                            and call[:2] == ["pane", "process-info"]
                            and "w1:p1" in call):
                        probed["done"] = True
                        auth_done.set()
                        self.assertTrue(stripped.wait(5))

                world.after_hooks.append(auth_probe)
                rc, out, _err = self.run_full(
                    world, self.grant_args(), env=self.MANAGED_ENV)
                worker.join(5)
                self.assertFalse(worker.is_alive())
                self.assertNotIn("error", restore_result, restore_result)
                self.assertEqual(restore_result.get("rc"), 0)
                self.assertEqual(rc, 11, out)
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assertNotIn("granted_by", out)
                self.assertEqual(target["pane"]["label"], "")
                self.assertEqual(target["agent"]["name"], "alder")
                self.assertEqual(caller["pane"]["label"],
                                 "hao-raven-analyst")
                self.assertFalse(any(
                    call[2] == "w2:p9" for call in world.renames()))

        with self.subTest(order="grant_first"):
            with self.patched_lock_root():
                world, _caller, target = self.managed_world()
                self.seed_human_grant(world, "w1:p1", "raven", "analyst")
                env = dict(self.base_env)
                env.update({"HERDR_PANE_ID": None})
                state = self._spawn_on_last_caller_read(
                    world, target, ["restore", "w1", "--json"], env)
                try:
                    rc, out, err = self.run_full(
                        world, self.grant_args(), env=self.MANAGED_ENV)
                    self.assertEqual(rc, 0, (out, err))
                    self.assertTrue(state["spawned"])
                    self.assertTrue(state["checked"])
                    self.assertIs(state["early_done"], False)
                    self.assertIs(state["early_write"], False)
                    self.assertTrue(state["final_checked"])
                    self.assertIs(state["final_early_done"], False)
                    self.assertIs(state["final_early_write"], False)
                    self.assertEqual(target["pane"]["label"],
                                     "hao-birch-analyst-#trusted")
                    child_data = _finish_child(state["child"])
                    self.assertEqual(child_data["rc"], 0,
                                     (child_data["out"], child_data["err"]))
                    self.assertEqual(child_data["write_event"], b"W")
                    self.assertEqual(child_data["labels"].get("w1:p1"),
                                     "hao-raven-analyst")
                    self.assertFalse(any(
                        call[2] == "w2:p9"
                        for call in child_data["renames"]))
                    self.assertEqual(target["pane"]["label"],
                                     "hao-birch-analyst-#trusted")
                finally:
                    _cleanup_child(state["child"])


class TargetWorld(base.World):
    def __init__(self, panes=None, agents=None, pane_list_raw=None,
                 agent_list_raw=None):
        super().__init__(panes=panes, agents=agents)
        self.pane_list_raw = pane_list_raw
        self.agent_list_raw = agent_list_raw

    def fake(self, args, machine=None):
        a = list(args)
        if a[:2] == ["pane", "list"]:
            self.calls.append((machine, tuple(a)))
            if self.pane_list_raw is not None:
                return 0, self.pane_list_raw, ""
            return 0, json.dumps({"result": {"panes": self.panes}}), ""
        if a[:2] == ["agent", "list"]:
            self.calls.append((machine, tuple(a)))
            if self.agent_list_raw is not None:
                return 0, self.agent_list_raw, ""
            return 0, json.dumps({"result": {"agents": self.agents}}), ""
        return super().fake(args, machine)


class TestTrustTargetRevalidation(base.TrustCase):
    def argv(self, trusted, target, name="birch"):
        flag = "--trusted" if trusted else "--untrusted"
        return ["name", target, name, "--role", "analyst", flag, "--json"]

    def run_full(self, world, argv, gate):
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake), \
                mock.patch.object(hao, "_os_process_info",
                                  side_effect=world.os_info), \
                mock.patch.object(hao, "_os_direct_children",
                                  side_effect=world.os_children), \
                mock.patch.object(hao, "_os_process_pane_env_values",
                                  side_effect=world.os_env_values), \
                mock.patch.object(hao, "_trust_gate", gate):
            return base.run_cli(argv, dict(self.base_env))

    @contextlib.contextmanager
    def patched_lock_root(self):
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root, 0o700)
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=root):
                yield root

    def test_malformed_lists_and_hits_fail_closed_without_gate(self):
        pane = {"pane_id": "w2:p1", "label": "",
                "agent": "claude", "cwd": "repo"}
        cases = (
            ("pane_empty", {"pane_list_raw": ""}, "codex", "pane list"),
            ("pane_whitespace", {"pane_list_raw": " \n\t"}, "codex",
             "pane list"),
            ("agent_empty", {"panes": [pane], "agent_list_raw": ""},
             "codex", "agent list"),
            ("agent_whitespace", {"panes": [pane],
                                  "agent_list_raw": " \t\n"},
             "codex", "agent list"),
            ("pane_non_dict", {
                "pane_list_raw": json.dumps(
                    {"result": {"panes": ["bad"]}}),
            }, "codex", "pane list"),
            ("pane_non_dict_tail", {
                "pane_list_raw": json.dumps(
                    {"result": {"panes": [dict(pane), 5]}}),
            }, "codex", "pane list"),
            ("agent_non_dict", {
                "panes": [pane],
                "agent_list_raw": json.dumps({"result": {"agents": [
                    {"pane_id": "w2:p1", "name": "alder"}, 5]}}),
            }, "codex", "agent list"),
            ("pane_bad_pane_id", {
                "panes": [{"pane_id": "bad id",
                           "label": "hao-codex-analyst",
                           "agent": "claude", "cwd": "repo"}],
            }, "hao-codex-analyst", "pane list"),
            ("pane_newline_pane_id", {
                "panes": [{"pane_id": "w2:p9\n",
                           "label": "hao-codex-analyst",
                           "agent": "claude", "cwd": "repo"}],
            }, "hao-codex-analyst", "pane list"),
            ("agent_bad_pane_id", {
                "panes": [],
                "agents": [{"pane_id": "bad id", "name": "codex",
                            "agent_status": "idle"}],
            }, "codex", "agent list"),
            ("agent_newline_pane_id", {
                "panes": [],
                "agents": [{"pane_id": "w2:p9\n", "name": "codex",
                            "agent_status": "idle"}],
            }, "codex", "agent list"),
        )
        for trusted in (True, False):
            for name, kwargs, target, table in cases:
                with self.subTest(flag=trusted, case=name):
                    world = TargetWorld(**kwargs)
                    gate = mock.Mock(return_value=None)
                    rc, out, err = self.run_world(
                        world, self.argv(trusted, target), patch_gate=gate)
                    self.assertEqual(rc, 8, (out, err))
                    self.assertIn(
                        f"herdr returned invalid JSON for {table}", err)
                    self.assertNotIn('"ok": true', out)
                    gate.assert_not_called()
                    self.assertEqual(world.renames(), [])

    def test_list_failures_redact_backend_text_initial_and_in_lock(self):
        secret_term = "term-RESOLVE-LEAK"
        secret_sess = "sess-RESOLVE-LEAK"
        raw = (f"backend dump terminal_id={secret_term} "
               f"agent_session={secret_sess}")
        structured = json.dumps({
            "error": {"code": "timeout"},
            "detail": raw,
        })
        variants = (("raw", raw, 8), ("structured", structured, 4))
        for action in ("grant", "revoke"):
            for stage in ("initial", "lock"):
                for list_kind in ("pane", "agent"):
                    for err_name, payload, expected_rc in variants:
                        with self.subTest(action=action, stage=stage,
                                          list=list_kind, error=err_name):
                            label = (
                                "" if action == "grant"
                                else "hao-codex-analyst-#trusted")
                            flag = ("--trusted" if action == "grant"
                                    else "--untrusted")
                            world = TargetWorld(
                                panes=[{"pane_id": "w2:p2",
                                        "label": label,
                                        "agent": "claude", "cwd": "repo"}],
                                agents=[{"pane_id": "w2:p2",
                                         "name": "codex",
                                         "agent_status": "idle"}])
                            state = {"fail": stage == "initial"}
                            original = world.fake

                            def fake(args, machine=None, original=original,
                                     state=state, list_kind=list_kind,
                                     payload=payload, world=world):
                                a = list(args)
                                if (state["fail"]
                                        and a[:2] == [list_kind, "list"]):
                                    world.calls.append((machine, tuple(a)))
                                    return 1, "", payload
                                return original(a, machine)

                            world.fake = fake
                            gate = mock.Mock(return_value=None)
                            if stage == "lock":
                                def enable(*_a, **_k):
                                    state["fail"] = True
                                    return None

                                gate.side_effect = enable
                            argv = ["name", "codex", "birch", "--role",
                                    "analyst", flag, "--json"]
                            with self.patched_lock_root():
                                rc, out, err = self.run_world(
                                    world, argv, patch_gate=gate)
                            self.assertEqual(rc, expected_rc, (out, err))
                            self.assertIn("herdr trust read failed", err)
                            self.assertNotIn(secret_term, out + err)
                            self.assertNotIn(secret_sess, out + err)
                            self.assertNotIn("granted_by", out)
                            self.assertNotIn('"ok": true', out)
                            self.assertEqual(world.renames(), [])
                            if stage == "initial":
                                gate.assert_not_called()
                                self.assertNotIn("nothing was written", err)
                            else:
                                gate.assert_called_once()
                                self.assertIn(
                                    "herdr trust read failed; nothing was "
                                    "written", err)

    def test_explicit_empty_lists_zero_hits_and_anchored_ids(self):
        for target in ("w2:p9\n", "w2:t1:p9\n"):
            with self.subTest(unit_target=target):
                with mock.patch.object(hao, "run_herdr", side_effect=[
                        (0, '{"result":{"panes":[]}}', ""),
                        (0, '{"result":{"agents":[]}}', "")]) as runner:
                    _pane, _tab, rc = hao._resolve_trust_target(target)
                self.assertEqual(rc, 3)
                self.assertEqual(runner.call_count, 2)
        self.assertFalse(hao._is_trust_pane_selector("w2:p9\n"))
        self.assertFalse(hao._is_trust_pane_selector("w2:t1:p9\n"))
        self.assertTrue(hao._is_trust_pane_selector("w2:p9"))
        self.assertTrue(hao._is_trust_pane_selector("w2:t1:p9"))
        self.assertIsNotNone(hao.PANE_ID_RE.match("w2:p9"))

        for trusted in (True, False):
            for target in ("absent", "w2:p9\n", "w2:t1:p9\n"):
                with self.subTest(flag=trusted, target=target):
                    world = TargetWorld(
                        panes=[{"pane_id": "w2:p1",
                                "label": "hao-other-developer",
                                "agent": "claude", "cwd": "repo"}],
                        agents=[{"pane_id": "w2:p1", "name": "alder",
                                 "agent_status": "idle"}])
                    gate = mock.Mock(return_value=None)
                    rc, out, err = self.run_world(
                        world, self.argv(trusted, target), patch_gate=gate)
                    self.assertEqual(rc, 3, (out, err))
                    self.assertIn(f"pane {target} not found", err)
                    self.assertNotIn('"ok": true', out)
                    gate.assert_not_called()
                    self.assertFalse(any(
                        list(call[1][:2]) == ["pane", "get"]
                        for call in world.calls))
                    self.assertEqual(world.renames(), [])
            with self.subTest(flag=trusted, target="explicit_empty"):
                world = TargetWorld(panes=[], agents=[])
                gate = mock.Mock(return_value=None)
                rc, out, err = self.run_world(
                    world, self.argv(trusted, "absent"), patch_gate=gate)
                self.assertEqual(rc, 3, (out, err))
                self.assertIn("pane absent not found", err)
                gate.assert_not_called()
                self.assertEqual(world.renames(), [])

    def test_same_coordinate_in_both_tables_counts_once(self):
        for trusted in (True, False):
            with self.subTest(flag=trusted):
                with self.patched_lock_root():
                    target = ("hao-codex-analyst" if trusted
                              else "hao-codex-analyst-#trusted")
                    world = TargetWorld(
                        panes=[{"pane_id": "w2:p2", "label": target,
                                "agent": "claude", "cwd": "repo"}],
                        agents=[{"pane_id": "w2:p2", "name": target,
                                 "agent_status": "idle"}])
                    gate = mock.Mock(return_value=None)
                    rc, out, err = self.run_world(
                        world, self.argv(trusted, target), patch_gate=gate)
                    self.assertEqual(rc, 0, (out, err))
                    gate.assert_called_once()
                    self.assertEqual(
                        world._pane("w2:p2")["label"],
                        "hao-birch-analyst-#trusted" if trusted
                        else "hao-birch-analyst")

    def test_selector_revalidation_after_gate_for_grant_and_revoke(self):
        reject_codes = {
            "label_changed_pane": 6,
            "label_zero_hits": 3,
            "label_ambiguous": 6,
            "label_malformed": 8,
            "name_changed_pane": 6,
            "name_ambiguous": 6,
        }
        for trusted in (True, False):
            for case, expected_rc in reject_codes.items():
                with self.subTest(flag=trusted, case=case):
                    with self.patched_lock_root():
                        world = base.FullWorld()
                        is_name = case.startswith("name_")
                        if is_name:
                            target_arg = "codex"
                            target_label = (
                                "" if trusted
                                else "hao-codex-analyst-#trusted")
                        else:
                            target_label = (
                                "hao-codex-analyst" if trusted
                                else "hao-codex-analyst-#trusted")
                            target_arg = target_label
                        target = world.add_pane(
                            "w2:p2", label=target_label, workspace="w2",
                            kind="claude", name="codex")
                        extra = world.add_pane(
                            "w2:p1", label="", workspace="w2",
                            kind="claude", name="alder")
                        self.assertIsInstance(
                            target["agent"]["terminal_id"], str)
                        self.assertIsInstance(
                            target["agent"]["agent_session"], dict)

                        def mutate(*_args, case=case, target=target,
                                   extra=extra, target_label=target_label,
                                   is_name=is_name, **_kwargs):
                            if case == "label_changed_pane":
                                target["pane"]["label"] = ""
                                extra["pane"]["label"] = target_label
                            elif case == "label_zero_hits":
                                target["pane"]["label"] = "hao-other-developer"
                            elif case == "label_ambiguous":
                                extra["pane"]["label"] = target_label
                            elif case == "label_malformed":
                                target["pane"]["label"] = ""
                                world.panes.append("not-a-dict")
                            elif case == "name_changed_pane":
                                target["agent"]["name"] = "alder"
                                extra["agent"]["name"] = "codex"
                            elif case == "name_ambiguous":
                                extra["agent"]["name"] = "codex"
                            return None

                        gate = mock.Mock(return_value=None)
                        gate.side_effect = mutate
                        rc, out, err = self.run_full(
                            world, self.argv(trusted, target_arg), gate)
                        self.assertEqual(rc, expected_rc, (out, err))
                        self.assertIn("nothing was written", err)
                        self.assertNotIn('"ok": true', out)
                        gate.assert_called_once()
                        self.assertEqual(world.renames(("pane", "rename")),
                                         [])
                        self.assertEqual(world.renames(("agent", "rename")),
                                         [])


if __name__ == "__main__":
    unittest.main()
