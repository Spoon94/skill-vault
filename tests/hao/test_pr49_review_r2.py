"""PR #49 G3 round-1 edge regressions: enabled-profile check on canonical ID
wait, occupancy publish-failure rollback, terminal stale occupancy self-heal,
and fast non-blocking background expiry purge."""
import contextlib
import fcntl
import inspect
import json
import os
import select
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import test_pr49_review_fixes as RF

hao = RF.hao
M = RF.M
M_LABEL = RF.M_LABEL
R_PANE = RF.R_PANE
TARGET_LABEL = RF.TARGET_LABEL

_LOCK_HOLDER_SCRIPT = (
    "import fcntl, os, sys\n"
    "fd = os.open(sys.argv[1], os.O_RDWR)\n"
    "fcntl.flock(fd, fcntl.LOCK_EX)\n"
    "sys.stdout.write('L')\n"
    "sys.stdout.flush()\n"
    "sys.stdin.read()\n"
)


class PR49ReviewR2Case(unittest.TestCase):
    def setUp(self):
        self.rf = RF.PR49ReviewCase("runTest")
        self.rf.setUp()
        self.h = self.rf.h

    def tearDown(self):
        try:
            self.rf.tearDown()
        finally:
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False

    # ---- safe wrappers -------------------------------------------------
    def run_side_safe(self, which, argv, extra_env=None):
        try:
            return self.h.run_side(which, argv, extra_env)
        except Exception as exc:
            self.fail(f"{which} side raised {exc!r} for {argv!r}")

    def payload_of(self, out, err=""):
        lines = [ln for ln in (out or "").strip().splitlines() if ln.strip()]
        if not lines:
            lines = [ln for ln in (err or "").strip().splitlines()
                     if ln.strip()]
        for ln in reversed(lines):
            try:
                data = json.loads(ln)
            except Exception:
                continue
            if isinstance(data, dict):
                return data
        self.fail(f"no JSON payload: out={out!r} err={err!r}")

    def error_code_of(self, out, err):
        code = self.rf.error_code_of(out, err)
        return code

    def ask_o(self, machine=M, text="remote task body", target=R_PANE,
              extra=(), extra_env=None):
        argv = ["ask", target, text, "--machine", machine, *extra, "--json"]
        return self.run_side_safe("o", argv, extra_env)

    def dispatch_ok(self, machine=M, text="remote task body",
                    extra_env=None):
        rc, out, err = self.ask_o(machine=machine, text=text,
                                  extra_env=extra_env)
        self.assertEqual(rc, 0, (out, err))
        data = self.payload_of(out, err)
        self.assertIn("shortid", data)
        return data

    def done_r(self, sid, summary):
        return self.run_side_safe(
            "r", ["done", sid, "--summary", summary, "--json"])

    def wait_o(self, sid, machine=M, target=R_PANE, timeout=5,
               extra_env=None):
        argv = ["wait", target, "--token", sid, "--machine", machine,
                "--timeout", str(timeout), "--json"]
        return self.run_side_safe("o", argv, extra_env)

    def claim_ok(self, sid, machine=M, target=R_PANE, timeout=5,
                 extra_env=None, summary=None):
        rc, out, err = self.wait_o(sid, machine=machine, target=target,
                                   timeout=timeout, extra_env=extra_env)
        self.assertEqual(rc, 0, (out, err))
        data = self.payload_of(out, err)
        self.assertEqual(data.get("status"), "done", (out, err))
        if summary is not None:
            self.assertEqual(data.get("summary"), summary, (out, err))
        return data

    def prompt_count(self, which="o"):
        return self.rf.prompt_count(which)

    def ledger_mod(self):
        return hao._load_module("hao_ledger", "ledger.py")

    def receipt_mod(self):
        return self.rf.receipt_mod()

    def read_json(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def write_json_600(self, path, data):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.chmod(path, 0o600)

    def state_task_files(self, base):
        if not os.path.isdir(base):
            return []
        return sorted(fn for fn in os.listdir(base) if fn.endswith(".json"))

    @contextlib.contextmanager
    def held_flock_thread(self, lock_path):
        ready = threading.Event()
        release = threading.Event()
        errors = []

        def holder():
            fd = None
            try:
                fd = os.open(lock_path, os.O_RDWR)
                fcntl.flock(fd, fcntl.LOCK_EX)
                ready.set()
                release.wait(15)
            except Exception as exc:
                errors.append(exc)
                ready.set()
            finally:
                if fd is not None:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        os.close(fd)
                    except OSError:
                        pass

        thread = threading.Thread(target=holder, daemon=True)
        thread.start()
        try:
            if not ready.wait(5):
                self.fail("flock holder thread did not start")
            if errors:
                self.fail(f"flock holder thread error: {errors[0]!r}")
            yield thread
        finally:
            release.set()
            thread.join(5)
            self.assertFalse(thread.is_alive(),
                             "flock holder thread did not exit")

    @contextlib.contextmanager
    def held_occupancy_lock_subprocess(self):
        lock_path = self.rf.occ_lock_path()
        proc = subprocess.Popen(
            [sys.executable, "-B", "-I", "-c",
             _LOCK_HOLDER_SCRIPT, lock_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        try:
            got = ""
            try:
                if select.select([proc.stdout], [], [], 10)[0]:
                    got = proc.stdout.read(1)
            except Exception:
                got = ""
            if got != "L":
                self.fail("occupancy lock holder subprocess did not start")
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

    # ================= Item 1: enabled profile check on ID wait ========
    def test_p1_wait_by_saved_id_refused_when_machine_disabled(self):
        data = self.dispatch_ok(machine=M_LABEL, text="disable task")
        sid = data["shortid"]
        body = "disabled profile body"
        rc, out, err = self.done_r(sid, body)
        self.assertEqual(rc, 0, (out, err))
        saved = json.loads(json.dumps(self.h.o_world["profiles"]))
        try:
            for prof in self.h.o_world["profiles"]:
                if prof.get("id") == M:
                    prof["enabled"] = False
            rc, out, err = self.wait_o(sid, machine=M, timeout=1)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.error_code_of(out, err),
                             "E_ROUTE_DENIED", (out, err))
            self.assertNotIn(body, out + err)
            rec = self.h.o_record(sid)
            self.assertEqual(rec.get("status"), "done")
            self.assertEqual(rec.get("summary"), body)
            rc_disp, out_disp, err_disp = self.wait_o(
                sid, machine=M_LABEL, timeout=1)
            self.assertEqual(rc_disp, 11, (out_disp, err_disp))
            self.assertNotIn(body, out_disp + err_disp)
        finally:
            self.h.o_world["profiles"] = saved
        self.claim_ok(sid, machine=M, summary=body)
        rc2, out2, err2 = self.wait_o(sid, machine=M, timeout=1)
        self.assertEqual(rc2, 3, (out2, err2))

    def test_p1_wait_by_saved_id_refused_when_machine_removed(self):
        data = self.dispatch_ok(machine=M_LABEL, text="remove task")
        sid = data["shortid"]
        body = "removed profile body"
        rc, out, err = self.done_r(sid, body)
        self.assertEqual(rc, 0, (out, err))
        saved = json.loads(json.dumps(self.h.o_world["profiles"]))
        try:
            self.h.o_world["profiles"] = [
                p for p in self.h.o_world["profiles"]
                if p.get("id") != M]
            rc, out, err = self.wait_o(sid, machine=M, timeout=1)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.error_code_of(out, err),
                             "E_ROUTE_DENIED", (out, err))
            self.assertNotIn(body, out + err)
            rec = self.h.o_record(sid)
            self.assertEqual(rec.get("status"), "done")
            self.assertEqual(rec.get("summary"), body)
        finally:
            self.h.o_world["profiles"] = saved
        self.claim_ok(sid, machine=M_LABEL, summary=body)

    def test_p1_valid_enabled_id_still_claims_normally(self):
        data = self.dispatch_ok(machine=M, text="enabled control")
        sid = data["shortid"]
        rc, out, err = self.done_r(sid, "enabled body")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid, machine=M, summary="enabled body")

    def test_p1_legacy_unreadable_inventory_keeps_id_fast_path(self):
        data = self.dispatch_ok(machine=M, text="legacy inventory")
        sid = data["shortid"]
        rc, out, err = self.done_r(sid, "legacy body")
        self.assertEqual(rc, 0, (out, err))
        orig_fake = self.h._fake

        def failing_list(which, args, machine=None):
            if list(args)[:2] == ["machine", "list"]:
                return 1, "", "herdr unavailable"
            return orig_fake(which, args, machine)

        self.h._fake = failing_list
        try:
            rc, out, err = self.wait_o(sid, machine=M, timeout=5)
        finally:
            self.h._fake = orig_fake
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.payload_of(out, err).get("summary"),
                         "legacy body")

    # ================= Item 2: occupancy publish-failure rollback =====
    def test_p2_fsync_failure_after_replace_rolls_back_occupancy(self):
        led = self.ledger_mod()
        real_fsync = led._raw_fsync_dir
        state = {"n": 0}

        def flaky_fsync(path):
            try:
                name = os.path.basename(os.path.normpath(path))
            except Exception:
                name = ""
            if name == "receipt-occupancy":
                state["n"] += 1
                if state["n"] == 1:
                    raise OSError("one-shot occupancy dir fsync failure")
            return real_fsync(path)

        with mock.patch.object(led, "_raw_fsync_dir",
                               side_effect=flaky_fsync):
            rc, out, err = self.ask_o(text="fsync failure task")
        self.assertGreaterEqual(state["n"], 1)
        self.assertNotEqual(rc, 0, (out, err))
        self.assertEqual(self.state_task_files(self.h.o_state), [])
        self.assertEqual(self.prompt_count("o"), 0)
        self.assertEqual(self.h.r_files(), [])
        self.assertFalse(
            os.path.lexists(self.rf.occ_path()),
            "published occupancy must be rolled back on fsync failure")
        t2 = self.rf.state_dir("r2-o-t2")
        rc2, out2, err2 = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                    text="retry after rollback")
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(self.prompt_count("o"), 1)

    def test_p2_rollback_sid_guard_never_removes_other_occupancy(self):
        led = self.ledger_mod()
        acq = getattr(led, "acquire_receipt_occupancy", None)
        self.assertTrue(callable(acq), "acquire_receipt_occupancy missing")
        if not callable(acq):
            return
        key = self.rf.occ_key()
        occ_dir = self.rf.ensure_occ_dir()
        path = os.path.join(occ_dir, "occ-" + key + ".json")
        state_dir = self.rf.state_dir("r2-rollback-ledger")
        other_sid = "e" * 12
        other_record = os.path.join(state_dir, other_sid + ".json")
        with open(other_record, "w", encoding="utf-8") as fh:
            json.dump({"status": "running"}, fh)
        os.chmod(other_record, 0o600)
        future = time.time() + 300
        real_write = led._raw_atomic_write_file

        def fake_write(dir_path, filename, raw):
            other = {"version": 1, "key": key, "sid": other_sid,
                     "machine_id": M, "target_pane": R_PANE,
                     "expires_at": future, "ledger_dir": state_dir}
            real_write(dir_path, filename,
                       json.dumps(other).encode("ascii"))
            raise OSError("write failed after other task file")

        with self.rf.env_patch(state_dir=state_dir, side="o"):
            with mock.patch.object(led, "_raw_atomic_write_file",
                                   side_effect=fake_write):
                raised = None
                try:
                    acq(M, R_PANE, "d" * 12, future)
                except Exception as exc:
                    raised = exc
            self.assertIsNotNone(raised)
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(self.read_json(path).get("sid"), other_sid)
            ok, why = acq(M, R_PANE, "d" * 12, future)
            self.assertIs(ok, False)
            self.assertEqual(why, "busy")
            self.assertEqual(self.read_json(path).get("sid"), other_sid)

    # ================= Item 3: terminal stale occupancy self-heal ======
    def test_p2_claim_under_external_lock_contention_next_ask_succeeds(self):
        data = self.dispatch_ok(text="task one")
        sid1 = data["shortid"]
        rc, out, err = self.done_r(sid1, "task one body")
        self.assertEqual(rc, 0, (out, err))
        occ = self.rf.occ_path()
        self.assertTrue(os.path.isfile(occ), "occupancy record missing")
        occ_rec = self.read_json(occ)
        live_record = os.path.join(occ_rec["ledger_dir"],
                                   occ_rec["sid"] + ".json")
        self.assertTrue(
            os.path.isfile(live_record),
            f"occupancy sid does not map to ledger record: {live_record}")
        self.assertEqual(occ_rec["sid"], sid1)
        t2 = self.rf.state_dir("r2-o-t2")
        with self.held_occupancy_lock_subprocess():
            start = time.monotonic()
            rc_w, out_w, err_w = self.wait_o(sid1, timeout=5)
            wait_elapsed = time.monotonic() - start
        self.assertEqual(rc_w, 0, (out_w, err_w))
        self.assertLess(wait_elapsed, 2.5,
                        f"wait stalled on occupancy release: {wait_elapsed:.2f}s")
        self.assertEqual(self.payload_of(out_w, err_w).get("summary"),
                         "task one body")
        self.assertEqual(self.h.o_record(sid1).get("status"), "consumed")
        rc2, out2, err2 = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                    text="task two")
        self.assertEqual(rc2, 0, (out2, err2))
        data2 = self.payload_of(out2, err2)
        sid2 = data2.get("shortid")
        self.assertNotEqual(sid2, sid1)
        self.assertEqual(self.prompt_count("o"), 2)
        self.assertEqual(self.read_json(occ).get("sid"), sid2)
        rc_d, out_d, err_d = self.done_r(sid2, "task two body")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t2},
                      summary="task two body")
        rc_again, out_again, err_again = self.wait_o(sid1, timeout=1)
        self.assertNotEqual(rc_again, 0, (out_again, err_again))
        self.assertNotIn("task one body", out_again + err_again)

    def test_p2_terminal_stale_occupancy_self_heal_matrix(self):
        led = self.ledger_mod()
        acq = getattr(led, "acquire_receipt_occupancy", None)
        self.assertTrue(callable(acq), "acquire_receipt_occupancy missing")
        if not callable(acq):
            return
        state_dir = self.rf.state_dir("r2-heal-ledger")
        future = time.time() + 300
        cases = [
            ("consumed", {"status": "consumed"}, True),
            ("cancelled", {"status": "cancelled"}, True),
            ("failed", {"status": "failed"}, True),
            ("missing", None, True),
            ("running", {"status": "running"}, False),
            ("done", {"status": "done"}, False),
            ("corrupt", b"{bad", False),
            ("symlink", "@symlink", False),
        ]
        with self.rf.env_patch(state_dir=state_dir, side="o"):
            for idx, (name, payload, expect_reclaim) in enumerate(cases):
                with self.subTest(case=name):
                    pane = f"w9:p{30 + idx}"
                    sid_a = f"{idx + 1:012x}"
                    sid_b = f"{idx + 101:012x}"
                    ok, why = acq(M, pane, sid_a, future)
                    self.assertIs(ok, True, why)
                    rec_path = os.path.join(state_dir, sid_a + ".json")
                    if payload == "@symlink":
                        target = os.path.join(state_dir,
                                              "target-" + sid_a)
                        with open(target, "w", encoding="utf-8") as fh:
                            json.dump({"status": "consumed"}, fh)
                        os.chmod(target, 0o600)
                        os.symlink(target, rec_path)
                    elif isinstance(payload, bytes):
                        with open(rec_path, "wb") as fh:
                            fh.write(payload)
                        os.chmod(rec_path, 0o600)
                    elif isinstance(payload, dict):
                        with open(rec_path, "w", encoding="utf-8") as fh:
                            json.dump(payload, fh)
                        os.chmod(rec_path, 0o600)
                    key = self.rf.occ_key(M, pane)
                    occ_path = os.path.join(
                        self.h.o_domain, "receipt-occupancy",
                        "occ-" + key + ".json")
                    ok2, why2 = acq(M, pane, sid_b, future)
                    if expect_reclaim:
                        self.assertIs(ok2, True, (name, why2))
                        self.assertEqual(
                            self.read_json(occ_path).get("sid"), sid_b)
                    else:
                        self.assertIs(ok2, False, (name, why2))
                        self.assertEqual(why2, "busy")
                        self.assertEqual(
                            self.read_json(occ_path).get("sid"), sid_a)

    def test_p2_stale_occupancy_after_cancel_self_heals_next_ask(self):
        data = self.dispatch_ok(text="cancel me")
        sid1 = data["shortid"]
        occ = self.rf.occ_path()
        saved_occ = self.read_json(occ)
        rc_c, out_c, err_c = self.run_side_safe(
            "o", ["cancel", sid1, "--json"])
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertEqual(self.h.o_record(sid1).get("status"), "cancelled")
        self.write_json_600(occ, saved_occ)
        t2 = self.rf.state_dir("r2-o-t2")
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="after stale cancel")
        self.assertEqual(rc, 0, (out, err))
        sid2 = self.payload_of(out, err).get("shortid")
        self.assertNotEqual(sid2, sid1)
        self.assertEqual(self.read_json(occ).get("sid"), sid2)
        self.assertEqual(self.prompt_count("o"), 2)

    def test_p2_late_release_old_sid_never_removes_new_occupancy(self):
        led = self.ledger_mod()
        acq = getattr(led, "acquire_receipt_occupancy", None)
        rel = getattr(led, "release_receipt_occupancy", None)
        self.assertTrue(callable(acq) and callable(rel),
                        "occupancy helpers missing")
        if not callable(acq) or not callable(rel):
            return
        state_dir = self.rf.state_dir("r2-release-ledger")
        future = time.time() + 300
        sid_a = "a" * 12
        sid_b = "b" * 12
        with self.rf.env_patch(state_dir=state_dir, side="o"):
            self.assertIs(acq(M, R_PANE, sid_a, future)[0], True)
            self.assertTrue(rel(M, R_PANE, sid_a))
            self.assertIs(acq(M, R_PANE, sid_b, future)[0], True)
            self.assertFalse(rel(M, R_PANE, sid_a))
            self.assertEqual(self.read_json(self.rf.occ_path()).get("sid"),
                             sid_b)

    # ================= Item 4: fast non-blocking purge ================
    def test_p3_busy_expired_lock_never_stalls_unrelated_create(self):
        rcpt = self.receipt_mod()
        now = time.time()
        old = self.rf.entry_template(status="registered", now=now,
                                     expires_at=now - 120.0)
        try:
            rcpt.create_registry(self.h.r_domain, old)
            rcpt.cas_status(self.h.r_domain, old["sid"],
                            "registered", "registered")
        except Exception as exc:
            self.fail(f"setup expired registry failed: {exc!r}")
        old_path = self.h.r_registry_path(old["sid"])
        lock_path = old_path + ".lock"
        self.assertTrue(os.path.isfile(lock_path))
        new_entry = self.rf.entry_template(status="registered", now=now)
        with self.held_flock_thread(lock_path):
            t0 = time.monotonic()
            try:
                rcpt.create_registry(self.h.r_domain, new_entry)
            except Exception as exc:
                self.fail(f"unrelated create_registry raised {exc!r}")
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 0.5,
                            f"purge stalled unrelated create: {elapsed:.2f}s")
            self.assertTrue(
                os.path.isfile(self.h.r_registry_path(new_entry["sid"])))
            self.assertTrue(os.path.isfile(old_path),
                            "locked expired json must be kept")
        try:
            rcpt.create_registry(
                self.h.r_domain,
                self.rf.entry_template(status="registered", now=now))
        except Exception:
            pass
        self.assertFalse(os.path.lexists(old_path),
                         "unlocked expired json must be purged")
        self.assertFalse(os.path.lexists(lock_path),
                         "unlocked expired lock must be purged")

    def test_p3_busy_expired_lock_does_not_stall_real_paired_ask(self):
        rcpt = self.receipt_mod()
        now = time.time()
        old = self.rf.entry_template(status="registered", now=now,
                                     expires_at=now - 120.0)
        try:
            rcpt.create_registry(self.h.r_domain, old)
            rcpt.cas_status(self.h.r_domain, old["sid"],
                            "registered", "registered")
        except Exception as exc:
            self.fail(f"setup expired registry failed: {exc!r}")
        old_path = self.h.r_registry_path(old["sid"])
        lock_path = old_path + ".lock"
        with self.held_flock_thread(lock_path):
            start = time.monotonic()
            rc, out, err = self.ask_o(text="timed prepare ask")
            elapsed = time.monotonic() - start
        self.assertEqual(rc, 0, (out, err))
        self.assertLess(elapsed, 3.0,
                        f"paired ask stalled on busy purge lock: {elapsed:.2f}s")
        self.assertEqual(self.prompt_count("o"), 1)
        self.assertTrue(os.path.isfile(old_path))

    def test_p3_purge_whole_pass_budget_with_multiple_busy_entries(self):
        rcpt = self.receipt_mod()
        now = time.time()
        olds = []
        for i in range(2):
            entry = self.rf.entry_template(
                status="registered", now=now, expires_at=now + 120.0)
            try:
                rcpt.create_registry(self.h.r_domain, entry)
                rcpt.cas_status(self.h.r_domain, entry["sid"],
                                "registered", "registered")
            except Exception as exc:
                self.fail(f"setup expired entry {i} failed: {exc!r}")
            olds.append(entry)
        for entry in olds:
            path = self.h.r_registry_path(entry["sid"])
            data = self.read_json(path)
            data["expires_at"] = now - 120.0
            self.write_json_600(path, data)
        with contextlib.ExitStack() as stack:
            for entry in olds:
                lock_path = (self.h.r_registry_path(entry["sid"])
                             + ".lock")
                stack.enter_context(self.held_flock_thread(lock_path))
            t0 = time.monotonic()
            try:
                rcpt._purge_expired(self.h.r_receipts, "f" * 12)
            except Exception as exc:
                self.fail(f"direct purge raised {exc!r}")
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 0.8,
                            f"purge pass exceeded budget: {elapsed:.2f}s")
            for entry in olds:
                self.assertTrue(os.path.isfile(
                    self.h.r_registry_path(entry["sid"])))
        try:
            rcpt._purge_expired(self.h.r_receipts, "f" * 12)
        except Exception as exc:
            self.fail(f"post-release purge raised {exc!r}")
        for entry in olds:
            path = self.h.r_registry_path(entry["sid"])
            self.assertFalse(os.path.lexists(path))
            self.assertFalse(os.path.lexists(path + ".lock"))

    def test_p3_remove_registry_keeps_five_second_policy(self):
        rcpt = self.receipt_mod()
        sig_lock = inspect.signature(rcpt._registry_lock)
        self.assertIn("timeout_s", sig_lock.parameters)
        self.assertEqual(sig_lock.parameters["timeout_s"].default, 5.0)
        sig_remove = inspect.signature(rcpt._remove_registry_locked_if)
        self.assertIn("lock_timeout_s", sig_remove.parameters)
        self.assertEqual(sig_remove.parameters["lock_timeout_s"].default,
                         5.0)
        entry = self.rf.new_registry_entry(rcpt)
        path = self.h.r_registry_path(entry["sid"])
        try:
            rcpt.cas_status(self.h.r_domain, entry["sid"],
                            "registered", "registered")
        except Exception as exc:
            self.fail(f"cas_status setup failed: {exc!r}")
        self.assertTrue(os.path.isfile(path + ".lock"))
        self.assertTrue(rcpt.remove_registry(self.h.r_domain,
                                             entry["sid"]))
        self.assertFalse(os.path.lexists(path))
        self.assertFalse(os.path.lexists(path + ".lock"))


if __name__ == "__main__":
    import unittest
    unittest.main()
