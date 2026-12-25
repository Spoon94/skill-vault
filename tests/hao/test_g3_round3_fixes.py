"""G3 round-3 closure regressions for issue #48 (binding WAL recovery before
decision-table reads and revocation tombstones inside remove transactions)."""
import base64
import contextlib
import inspect
import json
import os
import threading
import time
from unittest import mock

import test_boundary_routing as R
import test_g3_round2_fixes as R2

hao = R2.hao
ledger_module = R2.ledger_module


class _CrashPowerLoss(BaseException):
    """Simulated process interruption: not an Exception, so rollback skips it."""


PANE_A, NAME_A, ROLE_A = "w1:p1", "cedar", "techlead"
PANE_B, NAME_B, ROLE_B = "w1:p3", "raven", "analyst"
PANE_C, NAME_C, ROLE_C = "w1:p4", "lumen", "developer"
PANE_D, NAME_D, ROLE_D = "w1:p5", "alder", "developer"
MEMBER_SPECS = {
    PANE_A: (NAME_A, ROLE_A, "hao-cedar-techlead-#trusted"),
    PANE_B: (NAME_B, ROLE_B, "hao-raven-analyst-#trusted"),
    PANE_C: (NAME_C, ROLE_C, "hao-lumen-developer-#trusted"),
}


class Round3Case(R2.G3R2LocalCase):
    def member_world(self, panes):
        local_panes = []
        local_agents = []
        for pane in panes:
            name, role, label = MEMBER_SPECS[pane]
            local_panes.append({"pane_id": pane, "label": label,
                                "agent": "claude", "cwd": "repo"})
            local_agents.append({"pane_id": pane, "name": name,
                                 "agent_status": "idle"})
        world = R.World(seed_fixture=False, local_panes=local_panes,
                        local_agents=local_agents,
                        widths={pane: 120 for pane in panes})
        return self.fresh_world(world)

    def fresh_members(self):
        return self.fresh_world()

    def ledger(self):
        return ledger_module()

    def binding_gid(self, pane):
        bindings = self.binding_bindings()
        key = "local|" + pane
        self.assertIn(key, bindings, f"missing binding {key}")
        rec = bindings[key]
        self.assertIsInstance(rec, dict, f"bad binding record {key}")
        gid = rec.get("grant_id") if isinstance(rec, dict) else None
        self.assertTrue(isinstance(gid, str) and len(gid) == 32,
                        f"bad grant id for {key}: {gid!r}")
        return gid

    def binding_bindings(self):
        led = self.ledger()
        table = led.load_trust_bindings()
        self.assertIsInstance(table, dict, "trust binding table missing")
        bindings = table.get("bindings") if isinstance(table, dict) else None
        self.assertIsInstance(bindings, dict, "trust bindings mapping missing")
        return bindings

    def revoked_ids(self):
        led = self.ledger()
        revoked = led.revoked_grant_ids()
        self.assertIsInstance(revoked, set, "revoked grant ids unreadable")
        return revoked

    def revoke_argv(self, pane):
        name, role, _label = MEMBER_SPECS[pane]
        return ["name", pane, name, "--role", role, "--untrusted", "--json"]

    def grant_argv(self, pane):
        if pane == PANE_D:
            name, role = NAME_D, ROLE_D
        else:
            name, role, _label = MEMBER_SPECS[pane]
        return ["name", pane, name, "--role", role, "--trusted", "--json"]

    def run_human(self, world, argv, env=None):
        gate = mock.Mock(return_value=None)
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()), \
                mock.patch.object(hao, "_trust_gate", gate):
            return self.run_world(world, argv, env=env)

    def run_crash(self, world, argv, patches):
        raised = None
        gate = mock.Mock(return_value=None)
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()), \
                mock.patch.object(hao, "_trust_gate", gate):
            with contextlib.ExitStack() as stack:
                for patcher in patches:
                    stack.enter_context(patcher)
                try:
                    self.run_world(world, argv)
                except _CrashPowerLoss as exc:
                    raised = exc
        self.assertIsInstance(raised, _CrashPowerLoss,
                              "power-loss interruption was not triggered")
        return raised

    def manifest_crash_patch(self, led):
        def crash(*_args, **_kwargs):
            raise _CrashPowerLoss()
        return mock.patch.object(led, "_write_domain_manifest",
                                 side_effect=crash)

    def table_write_crash_patch(self, led):
        real_fn = getattr(led, "_raw_atomic_write_file", None)
        self.assertTrue(callable(real_fn), "raw atomic write helper missing")
        state = {"n": 0}

        def hook(dir_path, filename, raw):
            if filename == led.TRUST_BINDINGS_NAME and state["n"] == 0:
                state["n"] += 1
                raise _CrashPowerLoss()
            return real_fn(dir_path, filename, raw)

        return mock.patch.object(led, "_raw_atomic_write_file",
                                 side_effect=hook)

    def path_remove_crash_patch(self, target_path):
        real_remove = os.remove
        state = {"n": 0}

        def hook(path, *args, **kwargs):
            try:
                target = os.fspath(path)
            except TypeError:
                target = None
            if target == target_path and state["n"] == 0:
                state["n"] += 1
                raise _CrashPowerLoss()
            return real_remove(path, *args, **kwargs)

        return mock.patch.object(os, "remove", side_effect=hook)

    def journal_unlink_crash_patch(self):
        return self.path_remove_crash_patch(self.journal_path())

    def table_remove_crash_patch(self):
        return self.path_remove_crash_patch(self.binding_path())

    def assert_journal_present(self, msg="binding journal missing"):
        self.assertTrue(os.path.lexists(self.journal_path()), msg)

    def assert_journal_absent(self, msg="binding journal still present"):
        self.assertFalse(os.path.lexists(self.journal_path()), msg)

    def assert_load_refused(self, led):
        try:
            led.load_trust_bindings()
        except led.TrustBindingError:
            return
        except Exception as exc:
            self.fail(f"load raised unexpected exception: {exc!r}")
        self.fail("load accepted a binding journal state")

    def assert_policy_binding_error(self, rc, out, err):
        self.assertEqual(rc, 11, (out, err))
        code = None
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
                        code = val
                        break
            if code is not None:
                break
        self.assertEqual(code, "E_TRUST_BINDING", (out, err))

    def assert_active(self, world, pane, caller):
        rc, out, err = self.status(world, pane, caller=caller)
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("binding"), "active", (out, err))

    def pane_label(self, world, pane):
        return world.pane(pane).get("label")


class TestBindingWalRecovery(Round3Case):
    """Item A: recover binding WAL under L2 before reading decision tables."""

    def test_mixed_crash_then_regrant_a_recovers(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        rc, out, err = self.run_human(world, self.grant_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertIn("local|" + PANE_A, bindings)
        self.assertIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        new_gid_a = self.binding_gid(PANE_A)
        self.assertNotEqual(new_gid_a, gid_a)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertNotIn(new_gid_a, revoked)
        self.assertEqual(self.binding_gid(PANE_B), gid_b)
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        self.assert_active(world, PANE_C, PANE_C)

    def test_mixed_crash_then_revoke_b_recovers_without_prerecorded_tombstone(
            self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids(),
                         "test must not pre-record tombstones")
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

    def test_full_old_crash_then_revoke_b_does_not_resurrect_a(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assertIn("local|" + PANE_A, self.binding_bindings())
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

    def test_full_old_crash_then_regrant_a_uses_fresh_generation(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        rc, out, err = self.run_human(world, self.grant_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        new_gid_a = self.binding_gid(PANE_A)
        self.assertNotEqual(new_gid_a, gid_a)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertNotIn(new_gid_a, revoked)
        self.assertEqual(self.binding_gid(PANE_B), gid_b)
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        self.assert_active(world, PANE_C, PANE_C)

    def test_full_new_crash_before_journal_unlink_tombstones_and_cleans(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.journal_unlink_crash_patch()])
        self.assert_journal_present()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        self.assertIn(gid_a, self.revoked_ids(),
                      "tombstone must be persisted before journal unlink")
        self.assertNotIn(gid_b, self.revoked_ids())
        self.assertNotIn(gid_c, self.revoked_ids())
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
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        self.assert_active(world, PANE_C, PANE_C)

    def test_full_old_journal_lock_free_read_and_readonly_commands(self):
        world = self.fresh_members()
        led = self.ledger()
        table_before = self.read_bytes(self.binding_path())
        manifest_before = self.read_bytes(self.manifest_path())
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led)])
        self.assert_journal_present()
        self.assertEqual(self.read_bytes(self.binding_path()), table_before)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         manifest_before)
        table = led.load_trust_bindings()
        self.assertIsInstance(table, dict, "old pair should read cleanly")
        bindings = table.get("bindings") if isinstance(table, dict) else {}
        self.assertIn("local|" + PANE_A, bindings)
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assert_journal_present()
        status_rc, _out, _err = self.status(world, PANE_A, caller=PANE_A)
        self.assertIsInstance(status_rc, int)
        self.assert_journal_present("status must not recover the journal")
        doctor_rc, _dout, _derr = self.run_doctor_env(world)
        self.assertIsInstance(doctor_rc, int)
        self.assert_journal_present("doctor must not recover the journal")
        self.assertEqual(self.read_bytes(self.binding_path()), table_before)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         manifest_before)

    def test_mixed_journal_lock_free_read_refused_and_readonly_commands(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        table_before = self.read_bytes(self.binding_path())
        manifest_before = self.read_bytes(self.manifest_path())
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assert_load_refused(led)
        self.assert_journal_present()
        status_rc, _out, _err = self.status(world, PANE_C, caller=PANE_C)
        self.assertIsInstance(status_rc, int)
        self.assert_journal_present("status must not recover the journal")
        doctor_rc, _dout, _derr = self.run_doctor_env(world)
        self.assertIsInstance(doctor_rc, int)
        self.assert_journal_present("doctor must not recover the journal")
        self.assertEqual(self.read_bytes(self.binding_path()), table_before)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         manifest_before)
        self.assert_load_refused(led)

    def test_corrupt_or_unsafe_journal_normal_command_fails_closed(self):
        cases = (
            ("corrupt_json", b"{bad", 0o600),
            ("unsafe_mode", b"{}", 0o644),
        )
        for case, payload, mode in cases:
            with self.subTest(case=case):
                world = self.fresh_members()
                table_before = self.read_bytes(self.binding_path())
                manifest_before = self.read_bytes(self.manifest_path())
                journal = self.journal_path()
                with open(journal, "wb") as fh:
                    fh.write(payload)
                os.chmod(journal, mode)
                label_before = self.pane_label(world, PANE_B)
                rc, out, err = self.run_human(
                    world, self.revoke_argv(PANE_B))
                self.assert_policy_binding_error(rc, out, err)
                self.assertEqual(self.pane_label(world, PANE_B),
                                 label_before)
                self.assertTrue(os.path.lexists(journal))
                self.assertEqual(self.read_bytes(self.binding_path()),
                                 table_before)
                self.assertEqual(self.read_bytes(self.manifest_path()),
                                 manifest_before)

    def test_tampered_new_table_in_journal_refused_without_commit(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        journal = self.journal_path()
        data = json.loads(self.read_bytes(journal).decode("utf-8"))
        raw_new = base64.b64decode(data["new_table_b64"])
        self.assertTrue(raw_new)
        tampered = bytes([raw_new[0] ^ 0x01]) + raw_new[1:]
        data["new_table_b64"] = base64.b64encode(tampered).decode("ascii")
        with open(journal, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.chmod(journal, 0o600)
        table_before = self.read_bytes(self.binding_path())
        manifest_before = self.read_bytes(self.manifest_path())
        self.assert_load_refused(led)
        with self.l2():
            try:
                led._recover_binding_txn_locked(led.trust_dir())
            except led.TrustBindingError:
                refused = True
            except Exception as exc:
                self.fail(f"recovery raised unexpected error: {exc!r}")
            else:
                refused = False
        self.assertTrue(refused, "tampered journal must be refused")
        self.assert_journal_present()
        self.assertEqual(self.read_bytes(self.binding_path()), table_before)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         manifest_before)
        self.assertNotIn(gid_a, self.revoked_ids())
        label_before = self.pane_label(world, PANE_B)
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assert_policy_binding_error(rc, out, err)
        self.assertEqual(self.pane_label(world, PANE_B), label_before)
        self.assert_journal_present()
        self.assertEqual(self.read_bytes(self.binding_path()), table_before)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         manifest_before)

    def test_write_kind_crash_rolls_back_without_tombstoning_old_grants(self):
        world = self.fresh_world()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.grant_argv(PANE_D),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        journal = self.journal_path()
        data = json.loads(self.read_bytes(journal).decode("utf-8"))
        new_table = json.loads(
            base64.b64decode(data["new_table_b64"]).decode("utf-8"))
        new_bindings = new_table.get("bindings") or {}
        self.assertIn("local|" + PANE_D, new_bindings)
        gid_d = new_bindings["local|" + PANE_D].get("grant_id")
        self.assertTrue(isinstance(gid_d, str) and len(gid_d) == 32)
        self.assert_load_refused(led)
        for gid in (gid_a, gid_b, gid_c, gid_d):
            self.assertNotIn(gid, self.revoked_ids())
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_D, bindings)
        self.assertNotIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_A, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_b, revoked)
        self.assertNotIn(gid_a, revoked)
        self.assertNotIn(gid_c, revoked)
        self.assertNotIn(gid_d, revoked)
        self.assertEqual(self.binding_gid(PANE_A), gid_a)
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        self.assert_active(world, PANE_C, PANE_C)

    def test_write_kind_recovery_rolls_back_once_without_tombstones(self):
        world = self.fresh_world()
        led = self.ledger()
        table_before = self.read_bytes(self.binding_path())
        manifest_before = self.read_bytes(self.manifest_path())
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.grant_argv(PANE_D),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        with self.l2():
            first = led._recover_binding_txn_locked(led.trust_dir())
            second = led._recover_binding_txn_locked(led.trust_dir())
        self.assertTrue(first)
        self.assertFalse(second)
        self.assert_journal_absent()
        self.assertEqual(self.read_bytes(self.binding_path()), table_before)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         manifest_before)
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_D, bindings)
        self.assertEqual(self.binding_gid(PANE_A), gid_a)
        self.assertEqual(self.binding_gid(PANE_B), gid_b)
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        for gid in (gid_a, gid_b, gid_c):
            self.assertNotIn(gid, self.revoked_ids())

    def test_trust_binding_remove_outside_lock_recovers_and_timing(self):
        params = inspect.signature(hao._trust_binding_remove).parameters
        if "in_trust_lock" not in params:
            self.fail("_trust_binding_remove missing in_trust_lock parameter")
            return
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        start = time.monotonic()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            ok = hao._trust_binding_remove("local", PANE_B)
        elapsed = time.monotonic() - start
        self.assertTrue(ok)
        self.assertLess(elapsed, 3.0,
                        f"lock acquisition stalled for {elapsed:.2f}s")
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
        ready = threading.Event()
        release = threading.Event()

        def holder():
            with hao._trust_mutation_lock():
                ready.set()
                release.wait(5)

        thread = threading.Thread(target=holder, daemon=True)
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            thread.start()
            self.assertTrue(ready.wait(5))
            try:
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    blocked = hao._trust_binding_remove("local", PANE_C)
            finally:
                release.set()
                thread.join(5)
        self.assertFalse(blocked, "remove must contend on the L2 lock")
        self.assertIn("local|" + PANE_C, self.binding_bindings())

    def test_trust_binding_remove_inside_lock_no_deadlock_timing(self):
        params = inspect.signature(hao._trust_binding_remove).parameters
        if "in_trust_lock" not in params:
            self.fail("_trust_binding_remove missing in_trust_lock parameter")
            return
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_write_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        start = time.monotonic()
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with hao._trust_mutation_lock():
                ok = hao._trust_binding_remove(
                    "local", PANE_B, in_trust_lock=True)
        elapsed = time.monotonic() - start
        self.assertTrue(ok)
        self.assertLess(elapsed, 3.0,
                        f"in_trust_lock=True re-entered L2 ({elapsed:.2f}s)")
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

    def test_no_extra_l2_lock_acquisitions_on_normal_reads_and_commands(self):
        world = self.fresh_members()
        real_lock = hao._trust_mutation_lock

        @contextlib.contextmanager
        def counting_lock(*args, **kwargs):
            state["n"] += 1
            with real_lock(*args, **kwargs):
                yield

        state = {"n": 0}
        with mock.patch.object(hao, "_trust_mutation_lock", counting_lock):
            result = hao._trust_binding_lookup("local", PANE_A)
        self.assertEqual(result, "present")
        self.assertEqual(state["n"], 0, "read lookup must not take L2")
        state["n"] = 0
        with mock.patch.object(hao, "_trust_mutation_lock", counting_lock):
            rc, out, err = self.status(world, PANE_C, caller=PANE_C)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(state["n"], 0, "status read must not take L2")
        state["n"] = 0
        gate = mock.Mock(return_value=None)
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()), \
                mock.patch.object(hao, "_trust_gate", gate), \
                mock.patch.object(hao, "_trust_mutation_lock",
                                  counting_lock):
            rc, out, err = self.run_world(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(state["n"], 1,
                         "normal revoke must take exactly one L2")
        state["n"] = 0
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()), \
                mock.patch.object(hao, "_trust_gate", gate), \
                mock.patch.object(hao, "_trust_mutation_lock",
                                  counting_lock):
            rc, out, err = self.run_world(world, self.grant_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(state["n"], 1,
                         "normal grant must take exactly one L2")


class TestBindingWalRemovalsAndTombstones(Round3Case):
    """Item B: tombstone removals inside the shared WAL transaction."""

    def test_tombstone_merge_failure_keeps_journal_then_retry_succeeds(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.manifest_crash_patch(led)])
        self.assert_journal_present()
        self.assertNotIn(gid_a, self.revoked_ids())
        merge_fn = getattr(led, "_merge_revoked_grants_raw", None)
        self.assertTrue(callable(merge_fn),
                        "tombstone merge helper missing")
        if not callable(merge_fn):
            return
        label_before = self.pane_label(world, PANE_B)
        with mock.patch.object(led, "_merge_revoked_grants_raw",
                               side_effect=OSError("disk full")):
            rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assert_policy_binding_error(rc, out, err)
        self.assert_journal_present(
            "tombstone merge failure must keep the journal")
        self.assertEqual(self.pane_label(world, PANE_B), label_before)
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
        self.assertNotIn(gid_c, revoked)
        self.assert_active(world, PANE_C, PANE_C)

    def test_recovery_forward_is_idempotent_and_keeps_removed_grants(self):
        world = self.fresh_members()
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        gid_c = self.binding_gid(PANE_C)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.journal_unlink_crash_patch()])
        self.assert_journal_present()
        self.assertIn(gid_a, self.revoked_ids(),
                      "remove commit must persist tombstones")
        with self.l2():
            first = led._recover_binding_txn_locked(led.trust_dir())
            second = led._recover_binding_txn_locked(led.trust_dir())
        self.assertTrue(first)
        self.assertFalse(second)
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertIn("local|" + PANE_B, bindings)
        self.assertIn("local|" + PANE_C, bindings)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertNotIn(gid_b, revoked)
        self.assertNotIn(gid_c, revoked)
        self.assertEqual(self.binding_gid(PANE_B), gid_b)
        self.assertEqual(self.binding_gid(PANE_C), gid_c)
        self.assert_active(world, PANE_C, PANE_C)

    def test_last_binding_removal_crash_recovers_through_normal_command(self):
        world = self.member_world([PANE_A, PANE_B])
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        gid_b = self.binding_gid(PANE_B)
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        bindings = self.binding_bindings()
        self.assertNotIn("local|" + PANE_A, bindings)
        self.assertIn("local|" + PANE_B, bindings)
        self.assertIn(gid_a, self.revoked_ids())
        self.run_crash(world, self.revoke_argv(PANE_B),
                       [self.table_remove_crash_patch()])
        self.assert_journal_present(
            "last-binding removal must be journaled")
        self.assertNotIn(gid_b, self.revoked_ids())
        self.assert_load_refused(led)
        rc, out, err = self.run_human(world, self.revoke_argv(PANE_B))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        self.assertIsNone(led.load_trust_bindings())
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertIn(gid_b, revoked)
        self.assertNotIn("#trusted", self.pane_label(world, PANE_B) or "")

    def test_single_binding_removal_wal_journal_created_and_recovers(self):
        world = self.member_world([PANE_A])
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.table_remove_crash_patch()])
        self.assert_journal_present("single-binding removal must journal")
        self.assertNotIn(gid_a, self.revoked_ids())
        self.assert_load_refused(led)
        rc, out, err = self.run_human(world, self.grant_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        new_gid = self.binding_gid(PANE_A)
        self.assertNotEqual(new_gid, gid_a)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertNotIn(new_gid, revoked)
        self.assert_active(world, PANE_A, PANE_A)

    def test_full_new_last_removal_crash_keeps_tombstones_before_unlink(self):
        world = self.member_world([PANE_A])
        led = self.ledger()
        gid_a = self.binding_gid(PANE_A)
        self.run_crash(world, self.revoke_argv(PANE_A),
                       [self.journal_unlink_crash_patch()])
        self.assert_journal_present()
        self.assertIsNone(led.load_trust_bindings())
        self.assertIn(gid_a, self.revoked_ids(),
                      "last-binding removal must tombstone before unlink")
        rc, out, err = self.run_human(world, self.grant_argv(PANE_A))
        self.assertEqual(rc, 0, (out, err))
        self.assert_journal_absent()
        new_gid = self.binding_gid(PANE_A)
        self.assertNotEqual(new_gid, gid_a)
        revoked = self.revoked_ids()
        self.assertIn(gid_a, revoked)
        self.assertNotIn(new_gid, revoked)
        self.assert_active(world, PANE_A, PANE_A)


if __name__ == "__main__":
    import unittest
    unittest.main()
