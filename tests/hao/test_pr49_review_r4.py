"""PR #49 G3 round-3 regressions: cleanup re-checks domain occupancy live
before removing terminal controlled records, and fails closed when the
occupancy directory or its entries cannot be confirmed."""
import contextlib
import json
import os
import time
import unittest
from unittest import mock

import test_pr49_review_r3 as R3

hao = R3.hao
M = R3.M
M_LABEL = R3.M_LABEL
R_PANE = R3.R_PANE


def _norm_path(path):
    if isinstance(path, int):
        return None
    try:
        return os.path.realpath(
            os.path.abspath(os.fsdecode(os.fspath(path))))
    except Exception:
        return None


class PR49ReviewR4Case(unittest.TestCase):
    def setUp(self):
        self.r3 = R3.PR49ReviewR3Case("runTest")
        self.r3.setUp()
        self.h = self.r3.h
        self.rf = self.r3.rf

    def tearDown(self):
        try:
            self.r3.tearDown()
        finally:
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False

    # ---- delegated harness helpers ------------------------------------
    def ledger_mod(self):
        return self.r3.ledger_mod()

    def read_json(self, path):
        return self.r3.read_json(path)

    def write_json_600(self, path, data):
        self.r3.write_json_600(path, data)

    def ask_o(self, **kwargs):
        return self.r3.ask_o(**kwargs)

    def payload(self, out, err=""):
        return self.r3.payload_of(out, err)

    def clean_json(self, extra_env, extra_args=()):
        argv = ["clean", "--all", *extra_args, "--json"]
        rc, out, err = self.r3.run_side_safe(
            "o", argv, extra_env=extra_env)
        self.assertEqual(rc, 0, (out, err))
        return self.r3.payload_of(out, err)

    @contextlib.contextmanager
    def occ_listdir_failure(self, occ_dir, errno_code=5,
                            message="injected EIO listing occupancy"):
        real_listdir = os.listdir
        occ_real = os.path.realpath(os.path.abspath(occ_dir))
        calls = []

        def wrapper(path="."):
            if _norm_path(path) == occ_real:
                calls.append(path)
                raise OSError(errno_code, message)
            return real_listdir(path)

        with mock.patch.object(os, "listdir", new=wrapper):
            yield calls

    @contextlib.contextmanager
    def default_leftover_task(self, label="r4",
                              body="default ledger result body",
                              create_evidence=False):
        led = self.ledger_mod()
        with self.r3.isolated_default_tempdir() as base_tmp:
            default_t = self.r3.assert_default_state_binding(
                led, base_tmp)
            rc, out, err = self.ask_o(
                machine=M_LABEL, text="default ledger task " + label,
                extra_env={"HAO_STATE_DIR": None})
            self.assertEqual(rc, 0, (out, err))
            data = self.payload(out, err)
            sid = data.get("shortid")
            self.assertTrue(isinstance(sid, str) and bool(sid),
                            (out, err))
            rec_path = os.path.join(default_t, sid + ".json")
            occ = self.rf.occ_path()
            self.assertTrue(
                os.path.isfile(rec_path),
                "task record must land in default task dir")
            self.assertTrue(os.path.isfile(occ), "occupancy missing")
            entry = self.read_json(occ)
            self.assertEqual(entry.get("sid"), sid)
            self.assertEqual(entry.get("machine_id"), M)
            self.assertEqual(entry.get("target_pane"), R_PANE)
            self.assertEqual(
                os.path.realpath(entry.get("ledger_dir")),
                os.path.realpath(default_t))
            rc, out, err = self.r3.done_r(sid, body)
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(self.r3.prompt_count("o"), 1)
            with self.r3.held_occupancy_lock_subprocess():
                rc, out, err = self.r3.wait_o(
                    sid, machine=M, target=R_PANE, timeout=6,
                    extra_env={"HAO_STATE_DIR": None})
                self.assertEqual(rc, 0, (out, err))
                self.assertEqual(
                    self.payload(out, err).get("summary"), body)
                self.assertTrue(
                    os.path.lexists(occ),
                    "occupancy must remain after timed-out release")
                self.assertEqual(
                    self.read_json(rec_path).get("status"), "consumed")
            self.assertTrue(os.path.lexists(occ))
            self.assertEqual(
                self.read_json(rec_path).get("status"), "consumed")
            info = {
                "led": led, "base_tmp": base_tmp,
                "default_t": default_t, "sid": sid,
                "rec_path": rec_path, "occ": occ,
                "lock_path": None, "res_dir": None,
            }
            if create_evidence:
                lock_path = rec_path + ".lock"
                fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(fd)
                os.chmod(lock_path, 0o600)
                res_dir = os.path.join(default_t, sid)
                os.makedirs(res_dir, mode=0o700, exist_ok=True)
                os.chmod(res_dir, 0o700)
                info["lock_path"] = lock_path
                info["res_dir"] = res_dir
            yield info

    def redispatch_from_t2(self, t2, sid1, text="second task from another T",
                           body="second task body"):
        rc, out, err = self.ask_o(
            machine=M_LABEL, text=text,
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.r3.prompt_count("o"), 2)
        data = self.payload(out, err)
        sid2 = data.get("shortid")
        self.assertTrue(
            isinstance(sid2, str) and bool(sid2) and sid2 != sid1)
        rc, out, err = self.r3.done_r(sid2, body)
        self.assertEqual(rc, 0, (out, err))
        self.r3.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t2},
                         summary=body)
        self.assertFalse(
            os.path.lexists(self.rf.occ_path()),
            "new occupancy must be released after claim")
        rc, out, err = self.r3.wait_o(
            sid1, machine=M, target=R_PANE, timeout=1,
            extra_env={"HAO_STATE_DIR": None})
        self.assertNotEqual(rc, 0, (out, err))
        return sid2

    @contextlib.contextmanager
    def repro_b_clean(self, label, busy_lock=False):
        with self.default_leftover_task(label) as info:
            led = info["led"]
            default_t = info["default_t"]
            rec_path = info["rec_path"]
            occ = info["occ"]
            with open(rec_path, "rb") as fh:
                template_raw = fh.read()
            template = json.loads(template_raw.decode("utf-8"))
            self.assertEqual(template.get("status"), "consumed")
            self.assertNotIn("receipt_version", template)
            os.remove(rec_path)
            if os.path.lexists(occ):
                os.remove(occ)
            self.assertFalse(os.path.lexists(rec_path))
            self.assertFalse(os.path.lexists(occ))
            fresh_sid = "f1e2d3c4b5a6"
            fresh_rec = dict(template)
            fresh_rec["shortid"] = fresh_sid
            fresh_rec["updated"] = time.time() - 10
            fresh_raw = json.dumps(
                fresh_rec, ensure_ascii=True, sort_keys=True,
                separators=(",", ":")).encode("ascii")
            occ_dir = os.path.join(self.h.o_domain, "receipt-occupancy")
            key = led._occupancy_key(M, R_PANE)
            fresh_occ = os.path.join(occ_dir, "occ-" + key + ".json")
            fresh_rec_path = os.path.join(default_t, fresh_sid + ".json")
            self.r3.ensure_occ_lock_file()
            hook_state = {"fired": False}
            armed = {"on": False}
            real_listdir = os.listdir
            orig_cleanup = led.Ledger.cleanup

            def armed_cleanup(ledger_self, *args, **kwargs):
                armed["on"] = True
                try:
                    return orig_cleanup(ledger_self, *args, **kwargs)
                finally:
                    armed["on"] = False

            def fire_hook():
                wrote_dir = led._ensure_occupancy_dir()
                lock_file = os.path.join(wrote_dir, ".occupancy.lock")
                if not os.path.exists(lock_file):
                    fd = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
                    os.close(fd)
                    os.chmod(lock_file, 0o600)
                entry = {
                    "version": 1, "key": key, "sid": fresh_sid,
                    "machine_id": M, "target_pane": R_PANE,
                    "expires_at": time.time() + 3600,
                    "ledger_dir": os.path.realpath(default_t),
                }
                entry_raw = json.dumps(
                    entry, ensure_ascii=True, sort_keys=True,
                    separators=(",", ":")).encode("ascii")
                led._raw_atomic_write_file(
                    wrote_dir, "occ-" + key + ".json", entry_raw)
                try:
                    led._raw_fsync_dir(wrote_dir)
                except OSError:
                    pass
                led._raw_atomic_write_file(
                    default_t, fresh_sid + ".json", fresh_raw)
                try:
                    led._raw_fsync_dir(default_t)
                except OSError:
                    pass

            base_norm = os.path.realpath(os.path.abspath(default_t))

            def listdir_wrapper(path="."):
                norm = _norm_path(path)
                if (armed["on"] and not hook_state["fired"]
                        and norm is not None and norm == base_norm):
                    hook_state["fired"] = True
                    fire_hook()
                return real_listdir(path)

            with mock.patch.object(
                    os, "listdir", new=listdir_wrapper), \
                    mock.patch.object(
                        led.Ledger, "cleanup", new=armed_cleanup):
                if busy_lock:
                    with self.r3.held_occupancy_lock_subprocess():
                        rc, out, err = self.r3.run_side_safe(
                            "o", ["clean", "--all", "--json"],
                            extra_env={"HAO_STATE_DIR": None})
                        self.assertEqual(rc, 0, (out, err))
                        data = self.r3.payload_of(out, err)
                        snapshot = {
                            "tombstone": os.path.lexists(fresh_rec_path),
                            "occ": os.path.lexists(fresh_occ),
                            "removed": data.get("removed"),
                        }
                else:
                    rc, out, err = self.r3.run_side_safe(
                        "o", ["clean", "--all", "--json"],
                        extra_env={"HAO_STATE_DIR": None})
                    self.assertEqual(rc, 0, (out, err))
                    data = self.r3.payload_of(out, err)
                    snapshot = {
                        "tombstone": os.path.lexists(fresh_rec_path),
                        "occ": os.path.lexists(fresh_occ),
                        "removed": data.get("removed"),
                    }
            self.assertTrue(
                hook_state["fired"],
                "listdir hook must fire inside cleanup")
            yield {
                "info": info, "data": data, "snapshot": snapshot,
                "fresh_sid": fresh_sid,
                "fresh_rec_path": fresh_rec_path,
                "fresh_occ": fresh_occ,
            }

    # ================= Repro A: unconfirmed occupancy scan =============
    def test_cleanup_occ_listdir_oserror_keeps_tombstone_then_direct_reask_recovers(self):
        with self.default_leftover_task(
                "eio-direct", create_evidence=True) as info:
            rec_path = info["rec_path"]
            occ = info["occ"]
            occ_dir = os.path.dirname(occ)
            with self.occ_listdir_failure(occ_dir) as calls:
                data = self.clean_json({"HAO_STATE_DIR": None})
                self.assertGreaterEqual(
                    len(calls), 1,
                    "cleanup must attempt a live occupancy scan")
                self.assertEqual(data.get("removed"), 0)
                self.assertTrue(
                    os.path.lexists(rec_path),
                    "unconfirmed occupancy scan must keep tombstone")
                self.assertTrue(
                    os.path.lexists(occ),
                    "occupancy must stay when scan was unconfirmed")
                self.assertTrue(
                    os.path.lexists(info["lock_path"]),
                    "lock file kept with skipped tombstone")
                self.assertTrue(
                    os.path.isdir(info["res_dir"]),
                    "result directory kept with skipped tombstone")
            t2 = self.rf.state_dir("r4-o-t2-eio-direct")
            self.redispatch_from_t2(
                t2, info["sid"], text="second task after eio direct",
                body="second task body")

    def test_cleanup_occ_listdir_oserror_then_reclean_removes_both_and_redispatch(self):
        with self.default_leftover_task("eio-reclean") as info:
            rec_path = info["rec_path"]
            occ = info["occ"]
            occ_dir = os.path.dirname(occ)
            with self.occ_listdir_failure(occ_dir) as calls:
                data = self.clean_json({"HAO_STATE_DIR": None})
                self.assertGreaterEqual(len(calls), 1)
                self.assertEqual(data.get("removed"), 0)
                self.assertTrue(os.path.lexists(rec_path))
                self.assertTrue(os.path.lexists(occ))
            data2 = self.clean_json({"HAO_STATE_DIR": None})
            self.assertEqual(data2.get("removed"), 1)
            self.assertFalse(os.path.lexists(rec_path))
            self.assertFalse(
                os.path.lexists(occ),
                "re-clean must release occupancy once scan is readable")
            t2 = self.rf.state_dir("r4-o-t2-eio-reclean")
            self.redispatch_from_t2(
                t2, info["sid"], text="second task after eio reclean",
                body="second task body")

    def test_cleanup_unsafe_occ_dir_mode_0755_keeps_tombstone_until_restored(self):
        with self.default_leftover_task("mode-0755") as info:
            rec_path = info["rec_path"]
            occ = info["occ"]
            occ_dir = os.path.dirname(occ)
            try:
                os.chmod(occ_dir, 0o755)
                data = self.clean_json({"HAO_STATE_DIR": None})
                self.assertEqual(data.get("removed"), 0)
                self.assertTrue(
                    os.path.lexists(rec_path),
                    "non-0700 occupancy dir must keep tombstone")
                self.assertTrue(os.path.lexists(occ))
            finally:
                os.chmod(occ_dir, 0o700)
            t2 = self.rf.state_dir("r4-o-t2-mode-0755")
            self.redispatch_from_t2(
                t2, info["sid"], text="second task after 0755 restore",
                body="second task body")

    def test_cleanup_unreadable_occ_dir_mode_0000_keeps_tombstone_until_restored(self):
        with self.default_leftover_task(
                "mode-0000", create_evidence=True) as info:
            rec_path = info["rec_path"]
            occ = info["occ"]
            occ_dir = os.path.dirname(occ)
            try:
                os.chmod(occ_dir, 0o000)
                data = self.clean_json({"HAO_STATE_DIR": None})
                self.assertEqual(data.get("removed"), 0)
                self.assertTrue(
                    os.path.lexists(rec_path),
                    "unreadable occupancy dir must keep tombstone")
                self.assertTrue(os.path.lexists(info["lock_path"]))
                self.assertTrue(os.path.isdir(info["res_dir"]))
            finally:
                os.chmod(occ_dir, 0o700)
            self.assertTrue(
                os.path.lexists(occ),
                "occupancy must remain after unreadable scan")
            t2 = self.rf.state_dir("r4-o-t2-mode-0000")
            self.redispatch_from_t2(
                t2, info["sid"], text="second task after 0000 restore",
                body="second task body")

    # ================= Repro B: occupancy created after entry ==========
    def test_cleanup_occupancy_created_after_entry_is_rechecked_at_removal(self):
        with self.repro_b_clean("repro-b") as result:
            snap = result["snapshot"]
            self.assertEqual(snap["removed"], 1)
            self.assertFalse(
                os.path.lexists(result["fresh_occ"]),
                "cleanup must release occupancy created after snapshot")
            self.assertFalse(snap["occ"])
            self.assertFalse(os.path.lexists(result["fresh_rec_path"]))
            info = result["info"]
            t2 = self.rf.state_dir("r4-o-t2-repro-b")
            self.redispatch_from_t2(
                t2, info["sid"], text="second task after repro b",
                body="second task body")

    def test_cleanup_occupancy_created_after_entry_busy_lock_keeps_tombstone_then_self_heals(self):
        with self.repro_b_clean("repro-b-busy", busy_lock=True) as result:
            snap = result["snapshot"]
            self.assertTrue(
                snap["tombstone"],
                "busy cleanup must keep hook-created tombstone")
            self.assertTrue(
                snap["occ"],
                "busy cleanup must keep hook-created occupancy")
            self.assertEqual(snap["removed"], 0)
            self.assertTrue(os.path.lexists(result["fresh_rec_path"]))
            self.assertTrue(os.path.lexists(result["fresh_occ"]))
            info = result["info"]
            t2 = self.rf.state_dir("r4-o-t2-repro-b-busy")
            self.redispatch_from_t2(
                t2, info["sid"], text="second task after busy repro b",
                body="second task body")

    # ================= Failure modes ===================================
    def test_cleanup_corrupt_occupancy_entry_keeps_tombstone_until_fixed(self):
        t = self.rf.state_dir("r4-o-tasks-corrupt")
        sid = "a1b2c3d4e5f6"
        occ_dir = self.rf.ensure_occ_dir()
        key = self.rf.occ_key(M, R_PANE)
        occ = os.path.join(occ_dir, "occ-" + key + ".json")
        self.write_json_600(occ, {
            "version": 1, "key": key, "sid": sid,
            "machine_id": M, "target_pane": R_PANE,
            "expires_at": time.time() + 300, "ledger_dir": t})
        bad_occ = os.path.join(occ_dir, "occ-" + ("0" * 64) + ".json")
        with open(bad_occ, "w", encoding="utf-8") as fh:
            fh.write('{"version": 1, "sid": ')
        os.chmod(bad_occ, 0o600)
        self.r3.ensure_occ_lock_file()
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "consumed",
            "record_kind": "trusted_peer",
            "updated": time.time() - 100})
        try:
            data = self.clean_json({"HAO_STATE_DIR": t})
            self.assertEqual(data.get("removed"), 0)
            self.assertTrue(
                os.path.lexists(rec_path),
                "unparseable occupancy entry must keep tombstone")
            self.assertTrue(os.path.lexists(occ))
            self.assertTrue(os.path.lexists(bad_occ))
        finally:
            try:
                os.remove(bad_occ)
            except OSError:
                pass
        other_dir = self.rf.state_dir("r4-o-tasks-corrupt-other")
        other_machine = "other-machine-id"
        other_pane = "w7:p1"
        other_key = self.rf.occ_key(other_machine, other_pane)
        other_occ = os.path.join(
            occ_dir, "occ-" + other_key + ".json")
        self.write_json_600(other_occ, {
            "version": 1, "key": other_key,
            "sid": "b2c3d4e5f6a1",
            "machine_id": other_machine, "target_pane": other_pane,
            "expires_at": time.time() + 300, "ledger_dir": other_dir})
        other_raw = self.read_json(other_occ)
        data2 = self.clean_json({"HAO_STATE_DIR": t})
        self.assertEqual(data2.get("removed"), 1)
        self.assertFalse(os.path.lexists(rec_path))
        self.assertFalse(os.path.lexists(occ))
        self.assertTrue(os.path.lexists(other_occ))
        self.assertEqual(self.read_json(other_occ), other_raw)

    def test_cleanup_unsafe_occupancy_file_mode_keeps_tombstone_until_fixed(self):
        t = self.rf.state_dir("r4-o-tasks-badmode")
        sid = "c3d4e5f6a1b2"
        occ_dir = self.rf.ensure_occ_dir()
        key = self.rf.occ_key(M, R_PANE)
        occ = os.path.join(occ_dir, "occ-" + key + ".json")
        self.write_json_600(occ, {
            "version": 1, "key": key, "sid": sid,
            "machine_id": M, "target_pane": R_PANE,
            "expires_at": time.time() + 300, "ledger_dir": t})
        os.chmod(occ, 0o644)
        self.r3.ensure_occ_lock_file()
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "consumed",
            "record_kind": "trusted_peer",
            "updated": time.time() - 100})
        try:
            data = self.clean_json({"HAO_STATE_DIR": t})
            self.assertEqual(data.get("removed"), 0)
            self.assertTrue(
                os.path.lexists(rec_path),
                "unsafe occupancy file mode must keep tombstone")
            self.assertTrue(os.path.lexists(occ))
        finally:
            try:
                os.chmod(occ, 0o600)
            except OSError:
                pass
        data2 = self.clean_json({"HAO_STATE_DIR": t})
        self.assertEqual(data2.get("removed"), 1)
        self.assertFalse(os.path.lexists(rec_path))
        self.assertFalse(os.path.lexists(occ))

    # ================= Guards (pass at baseline RED) ===================
    def test_ordinary_local_cleanup_and_dryrun_unaffected_by_broken_occ_dir(self):
        t = self.rf.state_dir("r4-o-tasks-ordinary")
        sid = "ab12cd34ef56"
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "done",
            "updated": time.time() - 100})
        occ_dir = self.rf.ensure_occ_dir()
        with self.occ_listdir_failure(occ_dir):
            data = self.clean_json({"HAO_STATE_DIR": t})
        self.assertEqual(data.get("removed"), 1)
        self.assertFalse(
            os.path.lexists(rec_path),
            "ordinary non-controlled record removed despite occ listing error")
        t_dry = self.rf.state_dir("r4-o-tasks-ordinary-dry")
        sid2 = "cd34ef56ab12"
        rec_path2 = os.path.join(t_dry, sid2 + ".json")
        self.write_json_600(rec_path2, {
            "shortid": sid2, "status": "done",
            "updated": time.time() - 100})
        with self.occ_listdir_failure(occ_dir) as calls:
            data2 = self.clean_json(
                {"HAO_STATE_DIR": t_dry}, extra_args=("--dry-run",))
            self.assertEqual(
                len(calls), 0,
                "dry-run cleanup must never list the occupancy directory")
        self.assertEqual(data2.get("removed"), 1)
        self.assertTrue(os.path.lexists(rec_path2))

    def test_old_sid_late_release_still_cannot_remove_new_sid_occupancy(self):
        led = self.ledger_mod()
        t = self.rf.state_dir("r4-o-tasks-late")
        saved_state = os.environ.get("HAO_STATE_DIR")
        saved_trust = os.environ.get("HAO_TRUST_DIR")
        saved_domain = os.environ.get("HAO_TRUST_DOMAIN")
        try:
            os.environ["HAO_STATE_DIR"] = t
            os.environ["HAO_TRUST_DIR"] = self.h.o_root
            os.environ["HAO_TRUST_DOMAIN"] = "local"
            old_sid = "aa11bb22cc33"
            new_sid = "dd44ee55ff66"
            ok1, why1 = led.acquire_receipt_occupancy(
                M, R_PANE, old_sid, time.time() - 1.0)
            self.assertTrue(ok1, why1)
            ok2, why2 = led.acquire_receipt_occupancy(
                M, R_PANE, new_sid, time.time() + 120)
            self.assertTrue(ok2, why2)
            rel = led.release_receipt_occupancy(M, R_PANE, old_sid)
            self.assertFalse(rel)
            entry = self.read_json(self.rf.occ_path())
            self.assertEqual(entry.get("sid"), new_sid)
            rel2 = led.release_receipt_occupancy(M, R_PANE, new_sid)
            self.assertTrue(rel2)
            self.assertFalse(os.path.lexists(self.rf.occ_path()))
        except Exception as exc:
            self.fail(f"late release raised {exc!r}")
        finally:
            for key_name, value in (
                    ("HAO_STATE_DIR", saved_state),
                    ("HAO_TRUST_DIR", saved_trust),
                    ("HAO_TRUST_DOMAIN", saved_domain)):
                if value is None:
                    os.environ.pop(key_name, None)
                else:
                    os.environ[key_name] = value

    # ================= Helper contract =================================
    def test_occupancy_scan_for_task_confirmed_and_unconfirmed_states(self):
        led = self.ledger_mod()
        helper = getattr(led, "_occupancy_scan_for_task", None)
        self.assertTrue(
            callable(helper),
            "live occupancy scan helper _occupancy_scan_for_task must exist")
        t = self.rf.state_dir("r4-o-tasks-scan")
        base_real = os.path.realpath(t)
        missing = os.path.join(
            self.h.tmp.name, "scan-missing", "receipt-occupancy")
        self.assertEqual(
            helper(missing, base_real, "aa11bb22cc33"), (True, []))
        occ_dir = self.rf.ensure_occ_dir()
        key = self.rf.occ_key(M, R_PANE)
        occ_path = os.path.join(occ_dir, "occ-" + key + ".json")
        sid = "aa11bb22cc33"
        self.write_json_600(occ_path, {
            "version": 1, "key": key, "sid": sid,
            "machine_id": M, "target_pane": R_PANE,
            "expires_at": time.time() + 300, "ledger_dir": t})
        self.r3.ensure_occ_lock_file()
        ok, matched = helper(occ_dir, base_real, sid)
        self.assertTrue(ok)
        self.assertEqual(len(matched), 1)
        m_id, pane_id, entry = matched[0]
        self.assertEqual((m_id, pane_id), (M, R_PANE))
        self.assertEqual(entry.get("sid"), sid)
        self.assertEqual(
            helper(occ_dir, base_real, "bb22cc33dd44"), (True, []))
        other_base = os.path.realpath(
            self.rf.state_dir("r4-o-tasks-scan-other"))
        self.assertEqual(
            helper(occ_dir, other_base, sid), (True, []))
        try:
            os.chmod(occ_dir, 0o755)
            self.assertEqual(
                helper(occ_dir, base_real, sid), (False, []))
        finally:
            os.chmod(occ_dir, 0o700)
        with self.occ_listdir_failure(occ_dir) as calls:
            self.assertEqual(
                helper(occ_dir, base_real, sid), (False, []))
            self.assertGreaterEqual(len(calls), 1)
        bad = os.path.join(occ_dir, "occ-" + ("0" * 64) + ".json")
        try:
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            os.chmod(bad, 0o600)
            self.assertEqual(
                helper(occ_dir, base_real, sid), (False, []))
        finally:
            try:
                os.remove(bad)
            except OSError:
                pass
        try:
            os.chmod(occ_path, 0o644)
            self.assertEqual(
                helper(occ_dir, base_real, sid), (False, []))
        finally:
            os.chmod(occ_path, 0o600)
        link = os.path.join(occ_dir, "occ-" + ("1" * 64) + ".json")
        target = os.path.join(self.h.tmp.name, "scan-target.json")
        try:
            self.write_json_600(target, {"version": 1})
            os.symlink(target, link)
            self.assertEqual(
                helper(occ_dir, base_real, sid), (False, []))
        finally:
            try:
                os.remove(link)
            except OSError:
                pass
            try:
                os.remove(target)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
