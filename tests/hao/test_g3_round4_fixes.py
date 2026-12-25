"""G3 round-4 closure regressions for issue #48 (explicit L2 ownership, tombstone
merge failure retention, and read-only --dry-run purity)."""
import contextlib
import contextvars
import json
import os
import subprocess
import sys
import threading
import time
from unittest import mock

import test_boundary_routing as R
import test_g3_round3_fixes as R3

hao = R3.hao
PANE_A = R3.PANE_A
PANE_B = R3.PANE_B
PANE_C = R3.PANE_C

_LOCK_HOLDER_SCRIPT = (
    "import fcntl, os, sys\n"
    "fd = os.open(sys.argv[1], os.O_RDONLY"
    " | getattr(os, 'O_DIRECTORY', 0))\n"
    "fcntl.flock(fd, fcntl.LOCK_EX)\n"
    "sys.stdout.write('LOCKED\\n')\n"
    "sys.stdout.flush()\n"
    "sys.stdin.read()\n"
)


class Round4Case(R3.Round3Case):
    @contextlib.contextmanager
    def hold_flock_subprocess(self, root):
        proc = subprocess.Popen(
            [sys.executable, "-B", "-I", "-c", _LOCK_HOLDER_SCRIPT, root],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        try:
            line = proc.stdout.readline()
            if line.strip() != "LOCKED":
                err = proc.stderr.read() if proc.stderr is not None else ""
                raise AssertionError(
                    f"lock holder did not start: {line!r} {err!r}")
            yield proc
        finally:
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    def custom_world(self, trusted_panes, untrusted_panes=()):
        local_panes = []
        local_agents = []
        for pane in trusted_panes:
            name, role, label = R3.MEMBER_SPECS[pane]
            local_panes.append({"pane_id": pane, "label": label,
                                "agent": "claude", "cwd": "repo"})
            local_agents.append({"pane_id": pane, "name": name,
                                 "agent_status": "idle"})
        for pane in untrusted_panes:
            name, role, _label = R3.MEMBER_SPECS[pane]
            local_panes.append({"pane_id": pane,
                                "label": f"hao-{name}-{role}",
                                "agent": "claude", "cwd": "repo"})
            local_agents.append({"pane_id": pane, "name": name,
                                 "agent_status": "idle"})
        all_panes = list(trusted_panes) + list(untrusted_panes)
        world = R.World(seed_fixture=False, local_panes=local_panes,
                        local_agents=local_agents,
                        widths={pane: 120 for pane in all_panes})
        return self.fresh_world(world)

    def revoke_dry_argv(self, pane):
        name, role, _label = R3.MEMBER_SPECS[pane]
        return ["name", pane, name, "--role", role, "--untrusted",
                "--dry-run", "--json"]

    def grant_dry_argv(self, pane):
        name, role, _label = R3.MEMBER_SPECS[pane]
        return ["name", pane, name, "--role", role, "--trusted",
                "--dry-run", "--json"]

    def run_dry(self, world, argv):
        gate = mock.Mock(
            side_effect=AssertionError("dry-run must not run the gate"))
        try:
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=self.lock_root()), \
                    mock.patch.object(hao, "_trust_gate", gate):
                rc, out, err = self.run_world(world, argv)
        except BaseException as exc:
            self.fail(f"dry-run raised unexpectedly: {exc!r}")
        return rc, out, err, gate

    def domain_snapshot(self):
        base = self.trust_dir()
        paths = {
            "table": self.binding_path(),
            "manifest": self.manifest_path(),
            "revoked": os.path.join(base, ".trust-revoked"),
            "journal": self.journal_path(),
        }
        files = {}
        for key, path in paths.items():
            files[key] = (self.read_bytes(path)
                          if os.path.lexists(path) else None)
        return files, sorted(os.listdir(base))

    def assert_domain_unchanged(self, before, msg=""):
        self.assertEqual(self.domain_snapshot(), before, msg)

    def policy_code(self, out, err):
        for text in (err, out):
            for line in reversed((text or "").strip().splitlines()):
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                if isinstance(data, dict):
                    val = data.get("error_code")
                    if isinstance(val, str) and val.startswith("E_"):
                        return val
        return None

    @contextlib.contextmanager
    def one_shot_merge_failure(self, led):
        real_merge = getattr(led, "_merge_revoked_grants_raw", None)
        self.assertTrue(callable(real_merge),
                        "tombstone merge helper missing")
        if not callable(real_merge):
            yield None
            return
        state = {"n": 0}

        def flaky(base, grant_ids):
            if state["n"] == 0:
                state["n"] += 1
                raise OSError("one-shot tombstone I/O error")
            return real_merge(base, grant_ids)

        with mock.patch.object(led, "_merge_revoked_grants_raw",
                               side_effect=flaky):
            yield state

    @contextlib.contextmanager
    def counting_flock(self):
        flock_fn = getattr(hao, "_trust_flock_lock", None)
        self.assertTrue(callable(flock_fn), "_trust_flock_lock missing")
        if not callable(flock_fn):
            yield None
            return
        state = {"n": 0}

        @contextlib.contextmanager
        def wrapper(*args, **kwargs):
            state["n"] += 1
            with flock_fn(*args, **kwargs):
                yield

        with mock.patch.object(hao, "_trust_flock_lock", wrapper):
            yield state

    def copied_context(self, raise_inside=False):
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            if raise_inside:
                try:
                    with hao._trust_mutation_lock():
                        ctx = contextvars.copy_context()
                        raise RuntimeError("simulated failure inside L2")
                except RuntimeError:
                    pass
                return ctx
            with hao._trust_mutation_lock():
                return contextvars.copy_context()


class TestExplicitLockOwnership(Round4Case):
    """Item 1: copied contexts never look like flock ownership."""

    def test_copy_context_normal_exit_contends_with_external_flock(self):
        self.fresh_members()
        gid_a = self.binding_gid(PANE_A)
        ctx = self.copied_context()
        with self.hold_flock_subprocess(self.lock_root()):
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=self.lock_root()), \
                    mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                removed = ctx.run(
                    lambda: hao._trust_binding_remove("local", PANE_A))
        self.assertIs(removed, False,
                      "copied context bypassed the real flock")
        self.assertIn("local|" + PANE_A, self.binding_bindings())
        self.assertEqual(self.binding_gid(PANE_A), gid_a)
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            ok = hao._trust_binding_remove("local", PANE_A)
        self.assertTrue(ok)
        self.assertNotIn("local|" + PANE_A, self.binding_bindings())

    def test_copy_context_exception_exit_contends_with_external_flock(self):
        self.fresh_members()
        gid_a = self.binding_gid(PANE_A)
        ctx = self.copied_context(raise_inside=True)
        with self.hold_flock_subprocess(self.lock_root()):
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=self.lock_root()), \
                    mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                removed = ctx.run(
                    lambda: hao._trust_binding_remove("local", PANE_A))
        self.assertIs(removed, False,
                      "exception-exit copied context bypassed the flock")
        self.assertIn("local|" + PANE_A, self.binding_bindings())
        self.assertEqual(self.binding_gid(PANE_A), gid_a)

    def test_copy_context_delayed_recovery_blocked_by_external_flock(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        before = self.domain_snapshot()
        ctx = self.copied_context()
        refused = False
        with self.hold_flock_subprocess(self.lock_root()):
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=self.lock_root()), \
                    mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                try:
                    result = ctx.run(
                        lambda: hao._recover_trust_journal_if_present(False))
                except (hao._TrustLockBusy, hao._TrustLockUnavailable):
                    refused = True
                except Exception as exc:
                    self.fail(f"unexpected recovery error: {exc!r}")
                else:
                    refused = result is False
        self.assertTrue(refused,
                        "copied context recovered without holding the flock")
        self.assert_domain_unchanged(before)
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assert_journal_present()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            self.assertTrue(hao._recover_trust_journal_if_present(False))
        self.assert_journal_absent()
        self.assertIn(gid_a, self.revoked_ids())
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertIn("local|" + PANE_B, bindings)

    def test_copy_context_after_release_waits_for_real_lock_then_succeeds(self):
        self.fresh_members()
        gid_a = self.binding_gid(PANE_A)
        ctx = self.copied_context()
        ready = threading.Event()
        release = threading.Event()

        def holder():
            with hao._trust_mutation_lock():
                ready.set()
                release.wait(5)

        thread = threading.Thread(target=holder, daemon=True)
        timer = None
        ok = False
        elapsed = 0.0
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            try:
                thread.start()
                self.assertTrue(ready.wait(5))
                timer = threading.Timer(0.4, release.set)
                timer.daemon = True
                timer.start()
                start = time.monotonic()
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 2.0):
                    ok = ctx.run(
                        lambda: hao._trust_binding_remove("local", PANE_B))
                elapsed = time.monotonic() - start
            finally:
                release.set()
                if timer is not None:
                    timer.cancel()
                thread.join(5)
        self.assertTrue(ok)
        self.assertGreaterEqual(
            elapsed, 0.25,
            "copied context did not wait for the held real flock")
        self.assertLess(elapsed, 2.0)
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_A, bindings)
        self.assertEqual(self.binding_gid(PANE_A), gid_a)

    def test_untrusted_revoke_in_copied_context_does_not_recover_under_lock(
            self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        before = self.domain_snapshot()
        label_b_before = self.pane_label(world, PANE_B)
        ctx = self.copied_context()
        with self.hold_flock_subprocess(self.lock_root()):
            with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                rc, out, err = ctx.run(
                    lambda: self.run_human(
                        world, self.revoke_argv(PANE_B)))
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_code(out, err), "E_TRUST_AUTHORITY",
                         (out, err))
        self.assert_domain_unchanged(before)
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assertEqual(self.pane_label(world, PANE_B), label_b_before)

    def test_untrusted_revoke_precheck_under_external_flock_is_read_only(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        before = self.domain_snapshot()
        label_b_before = self.pane_label(world, PANE_B)
        with self.hold_flock_subprocess(self.lock_root()):
            with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                rc, out, err = self.run_human(
                    world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_code(out, err), "E_TRUST_AUTHORITY",
                         (out, err))
        self.assert_domain_unchanged(before)
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assertEqual(self.pane_label(world, PANE_B), label_b_before)
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assert_active(world, PANE_C, PANE_C)

    def test_flock_acquisition_counts_and_lock_depth_contextvar_removed(self):
        try:
            with open(hao.__file__, encoding="utf-8") as fh:
                src = fh.read()
        except Exception:
            src = ""
        self.assertNotIn("_TRUST_LOCK_DEPTH", src)
        self.assertNotIn("hao_trust_lock_depth", src)
        self.assertNotIn("_trust_mutation_guard", src)
        self.assertFalse(hasattr(hao, "_TRUST_LOCK_DEPTH"))
        flock_fn = getattr(hao, "_trust_flock_lock", None)
        self.assertTrue(callable(flock_fn), "_trust_flock_lock missing")
        if not callable(flock_fn):
            return
        self.fresh_members()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with self.counting_flock() as state:
                ok = hao._trust_binding_remove("local", PANE_B)
        self.assertTrue(ok)
        self.assertEqual(state["n"], 1,
                         "default remove must acquire one real flock")
        world2 = self.fresh_members()
        led2 = self.ledger()
        self.binding_gid(PANE_A)
        self.run_crash(world2, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led2)])
        self.assert_journal_present()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with self.counting_flock() as state:
                self.assertTrue(hao._recover_trust_journal_if_present())
        self.assertEqual(state["n"], 1,
                         "default recovery must acquire one real flock")
        self.assert_journal_absent()
        world3 = self.fresh_members()
        led3 = self.ledger()
        self.binding_gid(PANE_A)
        self.run_crash(world3, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led3)])
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with self.counting_flock() as state:
                with hao._trust_mutation_lock():
                    self.assertTrue(
                        hao._recover_trust_journal_if_present(
                            in_trust_lock=True))
                    ok = hao._trust_binding_remove(
                        "local", PANE_B, in_trust_lock=True)
        self.assertTrue(ok)
        self.assertEqual(state["n"], 1,
                         "in_trust_lock=True calls must not take extra locks")
        self.assert_journal_absent()
        world4 = self.fresh_members()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with self.counting_flock() as state:
                rc, out, err = self.run_human(
                    world4, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(state["n"], 1,
                         "journal-free revoke must take exactly one flock")
        world5 = self.fresh_members()
        led5 = self.ledger()
        self.binding_gid(PANE_A)
        self.run_crash(world5, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led5)])
        self.assert_journal_present()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with self.counting_flock() as state:
                rc, out, err = self.run_human(
                    world5, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(state["n"], 2,
                         "recovery precheck and outer L2 each take one flock")
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)

    def test_trust_binding_remove_in_trust_lock_true_timing(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led)])
        self.assert_journal_present()
        start = time.monotonic()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with hao._trust_mutation_lock():
                ok = hao._trust_binding_remove(
                    "local", PANE_B, in_trust_lock=True)
        elapsed = time.monotonic() - start
        self.assertTrue(ok)
        self.assertLess(elapsed, 2.0,
                        f"in_trust_lock=True stalled for {elapsed:.2f}s")
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertIn(gid_b, revoked)
        self.assertNotIn(gid_c, revoked)
        self.assert_active(world, PANE_C, PANE_C)


class TestTombstoneMergeFailureRetention(Round4Case):
    """Item 2: post-publish tombstone failure keeps the forward journal."""

    def test_first_commit_tombstone_merge_failure_keeps_table_and_journal(
            self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.assert_journal_absent()
        with self.one_shot_merge_failure(led):
            rc, out, err = self.run_human(world, self.revoke_argv(PANE_A))
        self.assertNotEqual(rc, 0, (out, err))
        table = led.load_trust_bindings()
        self.assertIsInstance(table, dict, f"table lost: {table!r}")
        bindings = table.get("bindings") if isinstance(table, dict) else {}
        self.assertNotIn("local|" + PANE_A, bindings,
                         "published removal was rolled back")
        self.assertIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        self.assertEqual(self.binding_gid(PANE_B), gid_b)
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        self.assert_journal_present(
            "tombstone merge failure must retain the forward journal")
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assertNotIn("#trusted", self.pane_label(world, PANE_A) or "")
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertIn(gid_b, revoked)
        self.assertNotIn(gid_c, revoked)
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        self.assert_active(world, PANE_C, PANE_C)

    def test_last_binding_removal_tombstone_merge_failure_then_grant_c(self):
        world = self.custom_world([PANE_A], [PANE_C])
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.assertNotIn("local|" + PANE_C, self.binding_bindings())
        with self.one_shot_merge_failure(led):
            rc, out, err = self.run_human(world, self.revoke_argv(PANE_A))
        self.assertNotEqual(rc, 0, (out, err))
        self.assert_journal_present(
            "last-binding merge failure must retain the journal")
        self.assertIsNone(led.load_trust_bindings())
        self.assertFalse(os.path.lexists(self.binding_path()))
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assertNotIn("#trusted", self.pane_label(world, PANE_A) or "")
        rc, out, err = self.run_human(world, self.grant_argv(PANE_C))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        self.assertIn(gid_a, self.revoked_ids())
        new_gid = self.binding_gid(PANE_C)
        self.assertNotEqual(new_gid, gid_a)
        self.assertNotIn(new_gid, self.revoked_ids())
        self.assertEqual(sorted(self.binding_bindings()),
                         ["local|" + PANE_C])
        self.assert_active(world, PANE_C, PANE_C)

    def test_last_binding_removal_merge_failure_then_regrant_a(self):
        world = self.member_world([PANE_A])
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        with self.one_shot_merge_failure(led):
            rc, out, err = self.run_human(world, self.revoke_argv(PANE_A))
        self.assertNotEqual(rc, 0, (out, err))
        self.assert_journal_present()
        self.assertIsNone(led.load_trust_bindings())
        self.assertNotIn(gid_a, self.revoked_ids())
        rc, out, err = self.run_human(world, self.grant_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        self.assertIn(gid_a, self.revoked_ids())
        new_gid = self.binding_gid(PANE_A)
        self.assertNotEqual(new_gid, gid_a)
        self.assertNotIn(new_gid, self.revoked_ids())
        self.assert_active(world, PANE_A, PANE_A)

    def test_post_wal_record_revoked_failure_is_best_effort(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)

        def fail_record(_grant_id):
            raise OSError("post-wal tombstone call failed")

        with mock.patch.object(led, "record_revoked_grant",
                               side_effect=fail_record):
            rc, out, err = self.run_human(world, self.revoke_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertIn(gid_a, self.revoked_ids())
        self.assertNotIn("#trusted", self.pane_label(world, PANE_A) or "")
        self.assert_active(world, PANE_B, PANE_B)


class TestDryRunPurity(Round4Case):
    """Item 3: --dry-run never recovers or writes any trust file."""

    def test_untrusted_dry_run_mixed_journal_byte_identical(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        before = self.domain_snapshot()
        rc, out, err, gate = self.run_dry(
            world, self.revoke_dry_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        payload = self.json_payload(out, err)
        self.assertIs(payload.get("ok"), True, (out, err))
        self.assertIs(payload.get("dry_run"), True, (out, err))
        gate.assert_not_called()
        self.assert_domain_unchanged(before)
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assert_active(world, PANE_C, PANE_C)

    def test_untrusted_dry_run_full_old_journal_byte_identical(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        before = self.domain_snapshot()
        rc, out, err, gate = self.run_dry(
            world, self.revoke_dry_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assertIs(self.json_payload(out, err).get("dry_run"), True)
        gate.assert_not_called()
        self.assert_domain_unchanged(before)
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertIn(gid_b, revoked)
        self.assert_active(world, PANE_C, PANE_C)

    def test_untrusted_dry_run_full_new_journal_keeps_journal(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.journal_unlink_crash_patch()])
        self.assert_journal_present()
        self.assertIn(gid_a, self.revoked_ids())
        before = self.domain_snapshot()
        rc, out, err, gate = self.run_dry(
            world, self.revoke_dry_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assertIs(self.json_payload(out, err).get("dry_run"), True)
        gate.assert_not_called()
        self.assert_domain_unchanged(before)
        self.assert_journal_present()
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assert_active(world, PANE_C, PANE_C)

    def test_trusted_dry_run_mixed_journal_byte_identical(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        before = self.domain_snapshot()
        rc, out, err, gate = self.run_dry(
            world, self.grant_dry_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assertIs(self.json_payload(out, err).get("dry_run"), True)
        gate.assert_not_called()
        self.assert_domain_unchanged(before)
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())

    def test_dry_run_without_journal_preserves_baseline_behavior(self):
        world = self.fresh_members()
        before = self.domain_snapshot()
        rc, out, err, gate = self.run_dry(
            world, self.revoke_dry_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        payload = self.json_payload(out, err)
        self.assertIs(payload.get("ok"), True, (out, err))
        self.assertIs(payload.get("dry_run"), True, (out, err))
        self.assertEqual(payload.get("label"), "hao-raven-analyst")
        gate.assert_not_called()
        self.assert_domain_unchanged(before)
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assertNotIn("local|" + PANE_B, self.binding_bindings())


if __name__ == "__main__":
    import unittest
    unittest.main()
