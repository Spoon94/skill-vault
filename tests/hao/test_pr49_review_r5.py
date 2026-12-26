"""PR #49 G3 round-4 regressions: cleanup occupancy scan treats only an
explicit FileNotFoundError as confirmed absence; lstat EIO/EACCES is
unconfirmed and must preserve the terminal record and occupancy."""
import errno
import os
import shutil
import time
import unittest
from unittest import mock

import test_pr49_review_r4 as R4

hao = R4.hao
M = R4.M
M_LABEL = R4.M_LABEL
R_PANE = R4.R_PANE


def _abs_path_arg(path):
    if isinstance(path, int):
        return None
    try:
        return os.path.abspath(os.fspath(path))
    except Exception:
        return None


class PR49ReviewR5Case(unittest.TestCase):
    def setUp(self):
        self.r4 = R4.PR49ReviewR4Case("runTest")
        self.r4.setUp()
        self.r3 = self.r4.r3
        self.h = self.r4.h
        self.rf = self.r4.rf

    def tearDown(self):
        try:
            self.r4.tearDown()
        finally:
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False

    # ---- delegated harness helpers ------------------------------------
    def ledger_mod(self):
        return self.r4.ledger_mod()

    def read_json(self, path):
        return self.r4.read_json(path)

    def write_json_600(self, path, data):
        self.r4.write_json_600(path, data)

    def clean_json(self, extra_env, extra_args=()):
        return self.r4.clean_json(extra_env, extra_args)

    def assert_path_exists(self, real_lstat, path, msg):
        try:
            real_lstat(path)
        except OSError as exc:
            self.fail(f"{msg} (path={path}): {exc!r}")

    def assert_path_missing(self, real_lstat, path, msg):
        try:
            real_lstat(path)
        except FileNotFoundError:
            return
        except OSError as exc:
            self.fail(f"{msg} (path={path}): unexpected {exc!r}")
        self.fail(f"{msg} (path={path}): path still exists")

    def reset_recovery_state(self):
        shutil.rmtree(
            os.path.join(self.h.tmp.name, "default-tmp"),
            ignore_errors=True)
        for log_path in (self.h.o_log, self.h.r_log):
            try:
                os.remove(log_path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                self.fail(f"cannot reset prompt log: {exc!r}")
        try:
            os.remove(self.rf.occ_path())
        except FileNotFoundError:
            pass
        except OSError as exc:
            self.fail(f"cannot reset occupancy entry: {exc!r}")

    def run_eio_clean_repro(self, mode, kind):
        self.reset_recovery_state()
        label = f"r5-{kind}-{mode}"
        body = f"r5 {kind} eio body {mode}"
        with self.r4.default_leftover_task(
                label, body=body, create_evidence=True) as info:
            rec_path = info["rec_path"]
            occ = info["occ"]
            occ_dir = os.path.dirname(occ)
            real_lstat = os.lstat
            target = os.path.abspath(os.fspath(
                occ_dir if kind == "dir" else occ))
            hits = []

            if kind == "dir":
                def wrapper(path, *args, **kwargs):
                    if _abs_path_arg(path) == target and not hits:
                        hits.append(path)
                        raise OSError(
                            errno.EIO,
                            "injected first occ_dir lstat EIO")
                    return real_lstat(path, *args, **kwargs)
            else:
                def wrapper(path, *args, **kwargs):
                    if _abs_path_arg(path) == target:
                        hits.append(path)
                        raise OSError(
                            errno.EIO,
                            "injected entry lstat EIO")
                    return real_lstat(path, *args, **kwargs)

            with mock.patch.object(os, "lstat", new=wrapper):
                data = self.clean_json({"HAO_STATE_DIR": None})
            self.assertGreaterEqual(
                len(hits), 1,
                f"{kind} lstat EIO must be injected; hits={hits!r}")
            self.assertEqual(
                data.get("removed"), 0,
                f"{kind} lstat EIO must keep tombstone; "
                f"hits={len(hits)}, data={data!r}")
            self.assert_path_exists(
                real_lstat, rec_path,
                f"{kind} lstat EIO must keep tombstone")
            self.assert_path_exists(
                real_lstat, occ,
                f"{kind} lstat EIO must keep occupancy")
            self.assert_path_exists(
                real_lstat, info["lock_path"],
                f"{kind} lstat EIO must keep task lock")
            self.assertTrue(
                os.path.isdir(info["res_dir"]),
                f"{kind} lstat EIO must keep result directory")
            t2 = self.rf.state_dir(f"r5-o-t2-{kind}-{mode}")
            if mode == "direct":
                self.r4.redispatch_from_t2(
                    t2, info["sid"],
                    text=f"second task after {kind} lstat EIO direct",
                    body=f"second task body {kind} direct")
            else:
                data2 = self.clean_json({"HAO_STATE_DIR": None})
                self.assertEqual(
                    data2.get("removed"), 1,
                    f"re-clean must remove tombstone once lstat works; "
                    f"data={data2!r}")
                self.assert_path_missing(
                    real_lstat, rec_path,
                    "re-clean must remove tombstone")
                self.assert_path_missing(
                    real_lstat, occ,
                    "re-clean must release occupancy")
                self.r4.redispatch_from_t2(
                    t2, info["sid"],
                    text=f"second task after {kind} lstat EIO reclean",
                    body=f"second task body {kind} reclean")

    # ================= Repro 1: occ_dir first lstat EIO =================
    def test_cleanup_first_occ_dir_lstat_eio_keeps_tombstone_then_recovers(self):
        for mode in ("direct", "reclean"):
            with self.subTest(recovery=mode):
                self.run_eio_clean_repro(mode, "dir")

    # ================= Repro 2: entry lstat EIO =========================
    def test_cleanup_entry_lstat_eio_keeps_tombstone_then_recovers(self):
        for mode in ("direct", "reclean"):
            with self.subTest(recovery=mode):
                self.run_eio_clean_repro(mode, "entry")

    # ================= Helper semantics =================================
    def test_lstat_missing_only_semantics(self):
        led = self.ledger_mod()
        fn = getattr(led, "_lstat_missing_only", None)
        self.assertTrue(
            callable(fn),
            "_lstat_missing_only helper must exist")
        probe = os.path.join(self.h.tmp.name, "r5-lstat-probe", "file")

        def missing_wrapper(path, *args, **kwargs):
            raise FileNotFoundError(
                errno.ENOENT, "injected missing", path)

        with mock.patch.object(os, "lstat", new=missing_wrapper):
            self.assertTrue(
                fn(probe),
                "FileNotFoundError is the only confirmed absent state")

        def eio_wrapper(path, *args, **kwargs):
            raise OSError(errno.EIO, "injected EIO", path)

        with mock.patch.object(os, "lstat", new=eio_wrapper):
            self.assertFalse(
                fn(probe),
                "lstat EIO must not be treated as confirmed absent")

        def eacces_wrapper(path, *args, **kwargs):
            raise OSError(errno.EACCES, "injected EACCES", path)

        with mock.patch.object(os, "lstat", new=eacces_wrapper):
            self.assertFalse(
                fn(probe),
                "lstat EACCES must not be treated as confirmed absent")

        os.makedirs(os.path.dirname(probe), mode=0o700, exist_ok=True)
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("x")
        os.chmod(probe, 0o600)
        try:
            self.assertFalse(
                fn(probe), "existing path must not be reported absent")
        finally:
            try:
                os.remove(probe)
            except OSError:
                pass

    def test_occupancy_scan_dir_enoent_vs_eio(self):
        led = self.ledger_mod()
        helper = getattr(led, "_occupancy_scan_for_task", None)
        self.assertTrue(
            callable(helper),
            "_occupancy_scan_for_task helper must exist")
        base = self.rf.state_dir("r5-o-tasks-scan")
        base_real = os.path.realpath(base)
        sid = "e5f6a1b2c3d4"
        missing = os.path.join(
            self.h.tmp.name, "r5-scan-missing", "receipt-occupancy")
        self.assertEqual(
            helper(missing, base_real, sid), (True, []),
            "real ENOENT occupancy dir is confirmed empty")
        real_lstat = os.lstat
        target = os.path.abspath(os.fspath(missing))

        def missing_wrapper(path, *args, **kwargs):
            if _abs_path_arg(path) == target:
                raise FileNotFoundError(
                    errno.ENOENT, "injected dir missing", path)
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", new=missing_wrapper):
            self.assertEqual(
                helper(missing, base_real, sid), (True, []))

        def eio_missing_wrapper(path, *args, **kwargs):
            if _abs_path_arg(path) == target:
                raise OSError(errno.EIO, "injected dir EIO", path)
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", new=eio_missing_wrapper):
            self.assertEqual(
                helper(missing, base_real, sid), (False, []),
                "dir lstat EIO is unconfirmed, not absent")

        occ_dir = self.rf.ensure_occ_dir()
        occ_target = os.path.abspath(os.fspath(occ_dir))

        def eio_existing_wrapper(path, *args, **kwargs):
            if _abs_path_arg(path) == occ_target:
                raise OSError(errno.EIO, "injected dir EIO", path)
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", new=eio_existing_wrapper):
            self.assertEqual(
                helper(occ_dir, base_real, sid), (False, []),
                "existing dir lstat EIO is unconfirmed")

        def eacces_existing_wrapper(path, *args, **kwargs):
            if _abs_path_arg(path) == occ_target:
                raise OSError(errno.EACCES, "injected dir EACCES", path)
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", new=eacces_existing_wrapper):
            self.assertEqual(
                helper(occ_dir, base_real, sid), (False, []),
                "dir lstat EACCES is unconfirmed")

    def test_confirm_clear_and_release_record_dir_enoent_vs_eio(self):
        led = self.ledger_mod()
        confirm = getattr(
            led, "_confirm_clear_and_release_for_record", None)
        self.assertTrue(
            callable(confirm),
            "_confirm_clear_and_release_for_record helper must exist")
        t = self.rf.state_dir("r5-o-tasks-confirm")
        sid = "f6a1b2c3d4e5"
        key = self.rf.occ_key(M, R_PANE)
        occ_dir = os.path.join(self.h.o_domain, "receipt-occupancy")
        occ = os.path.join(occ_dir, "occ-" + key + ".json")
        real_lstat = os.lstat
        target_dir = os.path.abspath(os.fspath(occ_dir))
        env = {
            "HAO_TRUST_DIR": self.h.o_root,
            "HAO_TRUST_DOMAIN": "local",
        }
        with mock.patch.dict(os.environ, env):
            try:
                os.lstat(occ_dir)
            except FileNotFoundError:
                pass
            else:
                self.fail("receipt-occupancy dir must start absent")
            self.assertTrue(
                confirm(t, sid),
                "genuinely absent occupancy dir is confirmed clear")

            def missing_wrapper(path, *args, **kwargs):
                if _abs_path_arg(path) == target_dir:
                    raise FileNotFoundError(
                        errno.ENOENT, "injected missing occ_dir", path)
                return real_lstat(path, *args, **kwargs)

            with mock.patch.object(os, "lstat", new=missing_wrapper):
                self.assertTrue(
                    confirm(t, sid),
                    "explicit FileNotFoundError allows cleanup")

            self.rf.ensure_occ_dir()

            def dir_eio_wrapper(path, *args, **kwargs):
                if _abs_path_arg(path) == target_dir:
                    raise OSError(
                        errno.EIO, "injected confirm occ_dir EIO", path)
                return real_lstat(path, *args, **kwargs)

            with mock.patch.object(os, "lstat", new=dir_eio_wrapper):
                self.assertFalse(
                    confirm(t, sid),
                    "occ_dir lstat EIO must fail closed")

            self.write_json_600(occ, {
                "version": 1, "key": key, "sid": sid,
                "machine_id": M, "target_pane": R_PANE,
                "expires_at": time.time() + 300, "ledger_dir": t})
            self.r3.ensure_occ_lock_file()
            target_entry = os.path.abspath(os.fspath(occ))
            entry_hits = []

            def entry_eio_wrapper(path, *args, **kwargs):
                if _abs_path_arg(path) == target_entry:
                    entry_hits.append(path)
                    raise OSError(
                        errno.EIO, "injected confirm entry EIO", path)
                return real_lstat(path, *args, **kwargs)

            with mock.patch.object(os, "lstat", new=entry_eio_wrapper):
                self.assertFalse(
                    confirm(t, sid),
                    f"entry lstat EIO must fail closed; "
                    f"hits={len(entry_hits)}")
            self.assertGreaterEqual(
                len(entry_hits), 1,
                "entry lstat EIO must be injected")
            self.assert_path_exists(
                real_lstat, occ,
                "entry lstat EIO must not release occupancy")

    # ================= Guards (pass at baseline RED) ====================
    def test_real_missing_occ_dir_allows_controlled_cleanup(self):
        occ_dir = os.path.join(self.h.o_domain, "receipt-occupancy")
        real_lstat = os.lstat
        self.assert_path_missing(
            real_lstat, occ_dir,
            "receipt-occupancy dir must be absent at start")
        t = self.rf.state_dir("r5-o-tasks-missing-occ")
        sid = "d4e5f6a1b2c3"
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "consumed",
            "record_kind": "trusted_peer",
            "updated": time.time() - 100})
        data = self.clean_json({"HAO_STATE_DIR": t})
        self.assertEqual(
            data.get("removed"), 1,
            f"ENOENT occupancy dir must allow cleanup; data={data!r}")
        self.assert_path_missing(
            real_lstat, rec_path,
            "controlled record removed with missing occupancy dir")
        self.assert_path_missing(
            real_lstat, occ_dir,
            "cleanup must not create missing occupancy dir")

    def test_ordinary_cleanup_does_not_lstat_occ_dir(self):
        t = self.rf.state_dir("r5-o-tasks-ordinary")
        sid = "ab12cd34ef56"
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "done",
            "updated": time.time() - 100})
        occ_dir = self.rf.ensure_occ_dir()
        real_lstat = os.lstat
        target = os.path.abspath(os.fspath(occ_dir))
        calls = []

        def wrapper(path, *args, **kwargs):
            if _abs_path_arg(path) == target:
                calls.append(path)
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", new=wrapper):
            data = self.clean_json({"HAO_STATE_DIR": t})
        self.assertEqual(
            len(calls), 0,
            "ordinary cleanup must not lstat occupancy dir")
        self.assertEqual(
            data.get("removed"), 1,
            f"ordinary record must still be removed; data={data!r}")
        self.assert_path_missing(
            real_lstat, rec_path,
            "ordinary record removed")

    def test_dryrun_cleanup_does_not_lstat_occ_dir(self):
        t = self.rf.state_dir("r5-o-tasks-dryrun")
        sid = "cd34ef56ab12"
        occ_dir = self.rf.ensure_occ_dir()
        key = self.rf.occ_key(M, R_PANE)
        occ = os.path.join(occ_dir, "occ-" + key + ".json")
        self.write_json_600(occ, {
            "version": 1, "key": key, "sid": sid,
            "machine_id": M, "target_pane": R_PANE,
            "expires_at": time.time() + 300, "ledger_dir": t})
        self.r3.ensure_occ_lock_file()
        rec_path = os.path.join(t, sid + ".json")
        self.write_json_600(rec_path, {
            "shortid": sid, "status": "consumed",
            "record_kind": "trusted_peer",
            "updated": time.time() - 100})
        real_lstat = os.lstat
        target = os.path.abspath(os.fspath(occ_dir))
        calls = []

        def wrapper(path, *args, **kwargs):
            if _abs_path_arg(path) == target:
                calls.append(path)
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", new=wrapper):
            data = self.clean_json(
                {"HAO_STATE_DIR": t}, extra_args=("--dry-run",))
        self.assertEqual(
            len(calls), 0,
            "dry-run cleanup must not lstat occupancy dir")
        self.assertEqual(
            data.get("removed"), 1,
            f"dry-run must count the record; data={data!r}")
        self.assert_path_exists(
            real_lstat, rec_path,
            "dry-run must keep the record")
        self.assert_path_exists(
            real_lstat, occ,
            "dry-run must keep occupancy")


if __name__ == "__main__":
    unittest.main()
