"""G3 round-5 closure regressions for issue #48 (fork-safe flock release and
zero domain access on name --dry-run entry capture)."""
import contextlib
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from unittest import mock

import test_g3_round4_fixes as R4

hao = R4.hao
PANE_A = R4.PANE_A
PANE_B = R4.PANE_B
PANE_C = R4.PANE_C
PANE_D = R4.R3.PANE_D

_NONBLOCK_FLOCK_SCRIPT = (
    "import errno, fcntl, os, sys\n"
    "fd = os.open(os.path.realpath(sys.argv[1]),"
    " os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))\n"
    "try:\n"
    "    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
    "except OSError as exc:\n"
    "    os.close(fd)\n"
    "    sys.exit(1 if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK,"
    " errno.EACCES) else 2)\n"
    "else:\n"
    "    fcntl.flock(fd, fcntl.LOCK_UN)\n"
    "    os.close(fd)\n"
    "    sys.exit(0)\n"
)


class Round5Case(R4.Round4Case):
    def flock_probe(self, root):
        try:
            proc = subprocess.run(
                [sys.executable, "-B", "-I", "-c",
                 _NONBLOCK_FLOCK_SCRIPT, root],
                capture_output=True, text=True, timeout=10)
        except Exception as exc:
            self.fail(f"flock probe failed to run: {exc!r}")
        return proc.returncode

    def read_byte(self, fd, timeout=10.0):
        try:
            ready, _, _ = select.select([fd], [], [], timeout)
        except (OSError, ValueError):
            return b""
        if not ready:
            return b""
        try:
            return os.read(fd, 1)
        except OSError:
            return b""

    def reap_child(self, pid, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                done, _status = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                return True
            if done:
                return True
            time.sleep(0.01)
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        return False

    def apply_journal_state(self, world, state):
        led = self.ledger()
        if state == "no_journal":
            return
        if state == "mixed":
            self.run_crash(world, self.revoke_argv(PANE_A),
                           [self.manifest_crash_patch(led)])
        elif state == "full_old":
            self.run_crash(world, self.revoke_argv(PANE_A),
                           [self.table_write_crash_patch(led)])
        elif state == "full_new":
            self.run_crash(world, self.revoke_argv(PANE_A),
                           [self.journal_unlink_crash_patch()])
        else:
            self.fail(f"unknown journal state {state!r}")
        self.assert_journal_present()

    def make_journal_state(self, state):
        world = self.fresh_members()
        self.apply_journal_state(world, state)
        return world

    @contextlib.contextmanager
    def instrumented_run(self, world, argv, env=None):
        led = self.ledger()
        counts = {
            "load": 0, "lstat_table": 0, "lstat_domain": 0, "gate": 0,
            "recover": 0, "recover_locked": 0, "lock": 0, "flock": 0,
        }
        real_load = led.load_trust_bindings
        real_lstat = os.lstat
        base = self.trust_dir()
        real_gate = hao._trust_gate
        real_recover = hao._recover_trust_journal_if_present
        real_rec_locked = led._recover_binding_txn_locked
        real_lock = hao._trust_mutation_lock
        real_flock = hao._trust_flock_lock

        def counting_load(*args, **kwargs):
            counts["load"] += 1
            return real_load(*args, **kwargs)

        def counting_lstat(path, *args, **kwargs):
            try:
                p = os.fspath(path)
            except TypeError:
                p = ""
            if isinstance(p, str) and p.endswith(".trust-bindings"):
                counts["lstat_table"] += 1
            elif isinstance(p, str) and (
                    p == base or p.startswith(base + os.sep)):
                counts["lstat_domain"] += 1
            return real_lstat(path, *args, **kwargs)

        def counting_gate(*args, **kwargs):
            counts["gate"] += 1
            return None

        def counting_recover(*args, **kwargs):
            counts["recover"] += 1
            return real_recover(*args, **kwargs)

        def counting_rec_locked(*args, **kwargs):
            counts["recover_locked"] += 1
            return real_rec_locked(*args, **kwargs)

        @contextlib.contextmanager
        def counting_lock(*args, **kwargs):
            counts["lock"] += 1
            with real_lock(*args, **kwargs):
                yield

        @contextlib.contextmanager
        def counting_flock(*args, **kwargs):
            counts["flock"] += 1
            with real_flock(*args, **kwargs):
                yield

        result = None
        raised = None
        try:
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    hao, "_trust_lock_root",
                    return_value=self.lock_root()))
                stack.enter_context(mock.patch.object(
                    led, "load_trust_bindings", side_effect=counting_load))
                stack.enter_context(mock.patch.object(
                    os, "lstat", side_effect=counting_lstat))
                stack.enter_context(mock.patch.object(
                    hao, "_trust_gate", counting_gate))
                stack.enter_context(mock.patch.object(
                    hao, "_recover_trust_journal_if_present",
                    counting_recover))
                stack.enter_context(mock.patch.object(
                    led, "_recover_binding_txn_locked",
                    counting_rec_locked))
                stack.enter_context(mock.patch.object(
                    hao, "_trust_mutation_lock", counting_lock))
                stack.enter_context(mock.patch.object(
                    hao, "_trust_flock_lock", counting_flock))
                try:
                    result = self.run_world(world, argv, env=env)
                except BaseException as exc:
                    raised = exc
        except BaseException as exc:
            raised = raised or exc
        if raised is not None:
            self.fail(f"instrumented dry-run raised unexpectedly: {raised!r}")
        yield result, counts

    def managed_env(self, caller=None):
        return {"HERDR_PANE_ID": caller or PANE_A,
                "HAO_EGRESS_CONFIG": None}

    def human_env(self):
        return {"HERDR_PANE_ID": None, "HAO_EGRESS_CONFIG": None}

    def assert_dry_run_clean(self, world, argv, env, state, seat):
        before = self.domain_snapshot()
        with self.instrumented_run(world, argv, env=env) as (result, counts):
            pass
        rc, out, err = result
        msg = (state, seat, argv)
        self.assertEqual(rc, 0, (msg, out, err))
        payload = self.json_payload(out, err)
        self.assertIs(payload.get("ok"), True, (msg, out, err))
        self.assertIs(payload.get("dry_run"), True, (msg, out, err))
        self.assertEqual(counts["load"], 0,
                         ("load_trust_bindings called", msg, counts))
        self.assertEqual(counts["lstat_table"], 0,
                         ("table lstat performed", msg, counts))
        self.assertEqual(counts["gate"], 0, (msg, counts))
        self.assertEqual(counts["recover"], 0, (msg, counts))
        self.assertEqual(counts["recover_locked"], 0, (msg, counts))
        self.assertEqual(counts["lock"], 0, (msg, counts))
        self.assertEqual(counts["flock"], 0, (msg, counts))
        self.assert_domain_unchanged(before, (msg, counts))


class TestForkSafeFlockRelease(Round5Case):
    """Item 1: a forked child exiting an inherited L2 must not LOCK_UN."""

    def test_fork_child_exiting_inherited_l2_keeps_parent_flock_held(self):
        root = self.lock_root()
        r_ready, w_ready = os.pipe()
        r_go, w_go = os.pipe()
        pid = None
        child_status = b"?"
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=root):
            try:
                try:
                    with hao._trust_mutation_lock():
                        self.assertEqual(
                            hao._TRUST_LOCK_OWNER.get("depth"), 1)
                        self.assertEqual(self.flock_probe(root), 1)
                        pid = os.fork()
                        if pid == 0:
                            try:
                                with hao._trust_flock_lock(timeout_s=0.15):
                                    child_status = b"L"
                            except hao._TrustLockBusy:
                                child_status = b"B"
                            except BaseException:
                                child_status = b"E"
                            sys.exit(0)
                        os.close(w_ready)
                        os.close(r_go)
                        status_byte = self.read_byte(r_ready)
                        self.assertEqual(
                            status_byte, b"B",
                            "fork child fresh acquire should timeout busy")
                        self.assertEqual(
                            self.flock_probe(root), 1,
                            "child exiting inherited with released parent "
                            "flock")
                        self.assertEqual(
                            hao._TRUST_LOCK_OWNER.get("depth"), 1)
                        try:
                            os.write(w_go, b"X")
                        except OSError:
                            pass
                        self.assertTrue(self.reap_child(pid, 5.0),
                                        "fork child did not exit")
                        pid = None
                        self.assertEqual(
                            self.flock_probe(root), 1,
                            "parent flock must stay held after child reap")
                except SystemExit:
                    if pid == 0:
                        try:
                            os.close(r_ready)
                            os.write(w_ready, child_status)
                            os.read(r_go, 1)
                        except BaseException:
                            pass
                        os._exit(0)
                    raise
                self.assertEqual(
                    self.flock_probe(root), 0,
                    "parent exit must release the flock")
            finally:
                if pid:
                    try:
                        os.write(w_go, b"X")
                    except OSError:
                        pass
                    self.reap_child(pid, 5.0)
                for fd in (r_ready, w_ready, r_go, w_go):
                    try:
                        os.close(fd)
                    except OSError:
                        pass

    def test_fork_child_exits_two_inherited_levels_keeps_parent_flock(self):
        root = self.lock_root()
        r_ready, w_ready = os.pipe()
        r_go, w_go = os.pipe()
        pid = None
        child_status = b"?"
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=root):
            try:
                try:
                    with hao._trust_flock_lock(timeout=1.0):
                        with hao._trust_flock_lock(timeout=1.0):
                            self.assertEqual(
                                hao._TRUST_LOCK_OWNER.get("depth"), 2)
                            self.assertEqual(self.flock_probe(root), 1)
                            pid = os.fork()
                            if pid == 0:
                                try:
                                    with hao._trust_flock_lock(timeout_s=0.1):
                                        child_status = b"L"
                                except hao._TrustLockBusy:
                                    child_status = b"B"
                                except BaseException:
                                    child_status = b"E"
                                sys.exit(0)
                        os.close(w_ready)
                        os.close(r_go)
                        status_byte = self.read_byte(r_ready)
                        self.assertEqual(status_byte, b"B")
                        self.assertEqual(
                            self.flock_probe(root), 1,
                            "child exiting two inherited levels unlocked")
                        self.assertEqual(
                            hao._TRUST_LOCK_OWNER.get("depth"), 1,
                            "outer level owner depth must remain active")
                        try:
                            os.write(w_go, b"X")
                        except OSError:
                            pass
                        self.assertTrue(self.reap_child(pid, 5.0))
                        pid = None
                        self.assertEqual(self.flock_probe(root), 1)
                        self.assertEqual(
                            self.flock_probe(root), 1,
                            "outer level must still hold after inner exit")
                except SystemExit:
                    if pid == 0:
                        try:
                            os.close(r_ready)
                            os.write(w_ready, child_status)
                            os.read(r_go, 1)
                        except BaseException:
                            pass
                        os._exit(0)
                    raise
                self.assertEqual(self.flock_probe(root), 0)
            finally:
                if pid:
                    try:
                        os.write(w_go, b"X")
                    except OSError:
                        pass
                    self.reap_child(pid, 5.0)
                for fd in (r_ready, w_ready, r_go, w_go):
                    try:
                        os.close(fd)
                    except OSError:
                        pass

    def test_flock_normal_acquire_reuse_and_release_timing(self):
        root = self.lock_root()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=root):
            with hao._trust_flock_lock(timeout=1.0):
                self.assertEqual(self.flock_probe(root), 1)
                with hao._trust_flock_lock(timeout=1.0):
                    self.assertEqual(self.flock_probe(root), 1)
                self.assertEqual(self.flock_probe(root), 1)
            self.assertEqual(self.flock_probe(root), 0)
            try:
                with hao._trust_flock_lock(timeout=1.0):
                    raise ValueError("inside lock")
            except ValueError:
                pass
            self.assertEqual(self.flock_probe(root), 0)
            with hao._trust_flock_lock(timeout=1.0):
                pass
            ready = threading.Event()
            release = threading.Event()

            def holder():
                with hao._trust_flock_lock(timeout=2.0):
                    ready.set()
                    release.wait(5)

            thread = threading.Thread(target=holder, daemon=True)
            fd_before = (len(os.listdir("/dev/fd"))
                         if os.path.isdir("/dev/fd") else None)
            with hao._trust_flock_lock(timeout=1.0):
                pass
            thread.start()
            self.assertTrue(ready.wait(5))
            try:
                for _ in range(3):
                    start = time.monotonic()
                    with self.assertRaises(hao._TrustLockBusy):
                        with hao._trust_flock_lock(timeout_s=0.2):
                            self.fail("busy lock must not be acquired")
                    elapsed = time.monotonic() - start
                    self.assertLess(elapsed, 1.5)
            finally:
                release.set()
                thread.join(5)
            if fd_before is not None:
                fd_after = len(os.listdir("/dev/fd"))
                self.assertLessEqual(abs(fd_after - fd_before), 1)


class TestDryRunEntryCaptureSkip(Round5Case):
    """Item 2: name dry-runs skip domain access in entry capture."""

    STATE_NAMES = ("no_journal", "mixed", "full_old", "full_new")

    def test_managed_trusted_dry_run_zero_domain_access_all_states(self):
        argv = ["name", PANE_D, "alder", "--role", "developer", "--trusted",
                "--dry-run", "--json"]
        for state in self.STATE_NAMES:
            with self.subTest(state=state):
                world = self.make_journal_state(state)
                self.assert_dry_run_clean(world, argv,
                                          self.managed_env(), state,
                                          "managed-trusted")

    def test_human_trusted_dry_run_zero_domain_access_all_states(self):
        argv = ["name", PANE_D, "alder", "--role", "developer", "--trusted",
                "--dry-run", "--json"]
        for state in self.STATE_NAMES:
            with self.subTest(state=state):
                world = self.make_journal_state(state)
                self.assert_dry_run_clean(world, argv,
                                          self.human_env(), state,
                                          "human-trusted")

    def test_managed_untrusted_dry_run_zero_domain_access_all_states(self):
        argv = ["name", PANE_B, "raven", "--role", "analyst", "--untrusted",
                "--dry-run", "--json"]
        for state in self.STATE_NAMES:
            with self.subTest(state=state):
                world = self.make_journal_state(state)
                self.assert_dry_run_clean(world, argv,
                                          self.managed_env(), state,
                                          "managed-untrusted")

    def test_human_untrusted_dry_run_zero_domain_access_all_states(self):
        argv = ["name", PANE_B, "raven", "--role", "analyst", "--untrusted",
                "--dry-run", "--json"]
        for state in self.STATE_NAMES:
            with self.subTest(state=state):
                world = self.make_journal_state(state)
                self.assert_dry_run_clean(world, argv,
                                          self.human_env(), state,
                                          "human-untrusted")

    def test_entry_command_applies_matrix(self):
        parser = hao.build_parser()

        def applies(argv):
            args = parser.parse_args(argv)
            cmd = hao._CMD_ALIASES.get(args.cmd, args.cmd)
            return hao._trust_entry_command_applies(cmd, args)

        self.assertFalse(applies(
            ["name", PANE_D, "alder", "--role", "developer", "--trusted",
             "--dry-run", "--json"]))
        self.assertTrue(applies(
            ["name", PANE_D, "alder", "--role", "developer", "--trusted",
             "--json"]))
        self.assertFalse(applies(
            ["name", PANE_B, "raven", "--role", "analyst", "--untrusted",
             "--dry-run", "--json"]))
        self.assertFalse(applies(
            ["name", PANE_B, "raven", "--role", "analyst", "--untrusted",
             "--json"]))
        dry_args = parser.parse_args(
            ["name", PANE_D, "alder", "--role", "developer", "--trusted",
             "--dry-run", "--json"])
        lstat_count = {"n": 0}
        real_lstat = os.lstat

        def counting_lstat(path, *a, **k):
            lstat_count["n"] += 1
            return real_lstat(path, *a, **k)

        with mock.patch.object(os, "lstat", side_effect=counting_lstat):
            self.assertFalse(
                hao._trust_entry_command_applies("name", dry_args))
        self.assertEqual(lstat_count["n"], 0)
        for cmd in ("release", "stop", "cancel", "abort", "clean", "wait",
                    "done", "ask", "say", "status"):
            self.assertTrue(
                hao._trust_entry_command_applies(cmd, mock.Mock()),
                cmd)
        for cmd in ("doctor", "list", "restore", "suggest"):
            self.assertFalse(
                hao._trust_entry_command_applies(cmd, mock.Mock()), cmd)

    def test_managed_non_dry_run_captures_caller_entry_before_backend(self):
        world = self.fresh_members()
        led = self.ledger()
        events = []
        real_load = led.load_trust_bindings
        orig_fake = world.fake

        def recording_load(*args, **kwargs):
            events.append(("load",))
            return real_load(*args, **kwargs)

        def recording_fake(args, machine=None):
            events.append(("herdr", tuple(list(args)[:2])))
            return orig_fake(args, machine)

        world.fake = recording_fake
        gate = mock.Mock(return_value=None)
        argv = ["name", PANE_D, "alder", "--role", "developer", "--trusted",
                "--json"]
        orig_caller_proc = hao._caller_process_binding
        orig_target_proc = hao._target_process_binding

        def caller_proc(hint_pane, expected_agent_kind):
            sample = orig_caller_proc(hint_pane, expected_agent_kind)
            if isinstance(sample, dict):
                sample = dict(sample)
                sample.setdefault("herdr_pid", 424242)
            return sample

        def target_proc(pane, expected_agent_kind=None):
            sample = orig_target_proc(pane, expected_agent_kind)
            if isinstance(sample, dict):
                sample = dict(sample)
                sample.setdefault("herdr_pid", 424242)
            return sample

        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()), \
                mock.patch.object(hao, "_trust_gate", gate), \
                mock.patch.object(led, "load_trust_bindings",
                                  side_effect=recording_load), \
                mock.patch.object(hao, "_caller_process_binding",
                                  side_effect=caller_proc), \
                mock.patch.object(hao, "_target_process_binding",
                                  side_effect=target_proc):
            rc, out, err = self.run_world(
                world, argv, env=self.managed_env())
        self.assertEqual(rc, 0, (out, err))
        loads = [i for i, ev in enumerate(events) if ev[0] == "load"]
        herdr = [i for i, ev in enumerate(events) if ev[0] == "herdr"]
        self.assertTrue(loads, "entry capture must read the binding table")
        self.assertTrue(herdr, "command must call the backend")
        self.assertLess(loads[0], herdr[0],
                        f"entry capture ran after backend: {events[:8]}")
        payload = self.json_payload(out, err)
        self.assertIs(payload.get("ok"), True, (out, err))
        self.assertEqual(payload.get("granted_by"), "agent:cedar",
                         (out, err))
        self.assertIn("local|" + PANE_D, self.binding_bindings())

    def test_dry_run_on_mixed_journal_then_real_command_recovers(self):
        for state in ("mixed", "full_old", "full_new"):
            with self.subTest(state=state):
                world = self.fresh_members()
                gid_a = self.binding_gid(PANE_A)
                gid_b = self.binding_gid(PANE_B)
                gid_c = self.binding_gid(PANE_C)
                self.apply_journal_state(world, state)
                argv = ["name", PANE_D, "alder", "--role", "developer",
                        "--trusted", "--dry-run", "--json"]
                self.assert_dry_run_clean(world, argv,
                                          self.managed_env(), state,
                                          "recover-followup")
                self.assert_journal_present()
                rc, out, err = self.run_human(
                    world, self.revoke_argv(PANE_B))
                self.assertEqual(rc, 0, (out, err))
                self.assert_journal_absent()
                bindings = self.binding_bindings()
                self.assertNotIn("local|" + PANE_A, bindings)
                self.assertNotIn("local|" + PANE_B, bindings)
                self.assertIn("local|" + PANE_C, bindings)
                self.assertEqual(self.binding_gid(PANE_C), gid_c)
                revoked = self.revoked_ids()
                self.assertIn(gid_a, revoked)
                self.assertIn(gid_b, revoked)
                self.assertNotIn(gid_c, revoked)
                self.assert_active(world, PANE_C, PANE_C)


if __name__ == "__main__":
    import unittest
    unittest.main()
