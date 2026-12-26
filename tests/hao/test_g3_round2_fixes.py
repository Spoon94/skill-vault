"""G3 round-2 closure regressions for issue #48 (local wait scope, L1 window
live recheck, rpc process-group cleanup, origin locator cleanup, binding
transaction journal, paired task-dir permissions, and status text sanitizing)."""
import base64
import contextlib
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import test_g3_pr48_fixes as G3
import test_remote_peer as RP

hao = G3.hao
ledger_module = G3.ledger_module
M = RP.M
R_PANE = RP.R_PANE


def _task_files(base):
    return G3._task_files(base)


def _mode(path):
    return G3._mode(path)


def _write_json_600(path, data):
    G3._write_json_600(path, data)


def _pid_gone(pid):
    return G3._pid_gone(pid)


class _PowerLoss(BaseException):
    """Simulated power loss: not an Exception, so rollback must not catch it."""


class G3R2LocalCase(G3.G3LocalCase):
    def lock_root(self):
        path = os.path.join(self.tmp.name, "r2-lock-root")
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)
        return path

    @contextlib.contextmanager
    def l2(self):
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=self.lock_root()):
            with hao._trust_mutation_lock():
                yield

    def journal_path(self):
        return os.path.join(self.trust_dir(), ".bindings-txn.json")

    def origin_path(self, sid):
        return os.path.join(self.trust_dir(), "receipt-origins",
                            sid + ".json")

    def read_bytes(self, path):
        with open(path, "rb") as fh:
            return fh.read()


class TestLocalWaitScope(G3R2LocalCase):
    """Item 1: local controlled wait reads only the current task dir."""

    def test_local_completed_controlled_not_claimable_from_other_dir(self):
        world = self.fresh_world()
        fake_tmp = os.path.join(self.tmp.name, "r2-default-root")
        os.makedirs(fake_tmp, mode=0o700, exist_ok=True)
        os.chmod(fake_tmp, 0o700)
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            led = ledger_module()
            default_t = led.default_state_dir_without_env()
            os.makedirs(default_t, mode=0o700, exist_ok=True)
            os.chmod(default_t, 0o700)
            rc, out, err = self.run_env(
                world, ["ask", "w1:p3", "local conclusion task", "--json"],
                "w1:p1", extra_env={"HAO_STATE_DIR": default_t})
            self.assertEqual(rc, 0, (out, err))
            data = self.json_payload(out, err)
            sid = data.get("shortid")
            token = data.get("token")
            self.assertRegex(sid or "", r"^[0-9a-f]{12}$")
            self.assertTrue(isinstance(token, str)
                            and token.startswith("hao-" + sid))
            rc_done, out_done, err_done = self.run_env(
                world, ["done", token, "--summary", "local completed body",
                        "--json"], "w1:p3",
                extra_env={"HAO_STATE_DIR": default_t})
            self.assertEqual(rc_done, 0, (out_done, err_done))
            rec_path = os.path.join(default_t, sid + ".json")
            with open(rec_path, encoding="utf-8") as fh:
                rec_done = json.load(fh)
            self.assertEqual(rec_done.get("status"), "done")
            self.assertEqual(rec_done.get("summary"), "local completed body")
            t2 = os.path.join(self.tmp.name, "r2-local-t2")
            os.makedirs(t2, mode=0o700, exist_ok=True)
            os.chmod(t2, 0o700)
            for token_arg in (sid, token):
                rc_w, out_w, err_w = self.run_env(
                    world, ["wait", "w1:p3", token_arg, "--timeout", "1",
                            "--json"], "w1:p1",
                    extra_env={"HAO_STATE_DIR": t2})
                self.assertEqual(rc_w, 3, (out_w, err_w))
                self.assertNotIn("local completed body", out_w + err_w)
            with open(rec_path, encoding="utf-8") as fh:
                rec_after = json.load(fh)
            self.assertEqual(rec_after.get("status"), "done")
            self.assertEqual(rec_after.get("summary"),
                             "local completed body")
            rc_t1, out_t1, err_t1 = self.run_env(
                world, ["wait", "w1:p3", sid, "--timeout", "1", "--json"],
                "w1:p1", extra_env={"HAO_STATE_DIR": default_t})
            self.assertEqual(rc_t1, 0, (out_t1, err_t1))
            self.assertEqual(self.json_payload(out_t1, err_t1).get("summary"),
                             "local completed body")
            rc_t1b, out_t1b, err_t1b = self.run_env(
                world, ["wait", "w1:p3", sid, "--timeout", "1", "--json"],
                "w1:p1", extra_env={"HAO_STATE_DIR": default_t})
            self.assertEqual(rc_t1b, 3, (out_t1b, err_t1b))


class TestRemoteRound2(G3.G3RemoteCase):
    """Items 1/2/6 remote paired receipt behavior."""

    def test_remote_receipt_cross_task_dir_wait_still_works(self):
        t2 = os.path.join(self.tmp.name, "r2-o-t2")
        t3 = os.path.join(self.tmp.name, "r2-o-t3")
        for path in (t2, t3):
            os.makedirs(path, mode=0o700, exist_ok=True)
            os.chmod(path, 0o700)
        rc, out, err = self.run_o(
            ["ask", R_PANE, "cross dir remote task", "--machine", M,
             "--json"], extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc, 0, (out, err))
        sid = self.last_json(out, err).get("shortid")
        self.assertTrue(os.path.isfile(self.origin_locator_path(sid)))
        rc_d, out_d, err_d = self.r_done(sid, "Cross dir conclusion.")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        with open(os.path.join(t2, sid + ".json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh).get("status"), "done")
        rc_w, out_w, err_w = self.run_o(
            ["wait", R_PANE, "--token", sid, "--machine", M,
             "--timeout", "5", "--json"],
            extra_env={"HAO_STATE_DIR": t3})
        self.assertEqual(rc_w, 0, (out_w, err_w))
        self.assertEqual(self.last_json(out_w, err_w).get("summary"),
                         "Cross dir conclusion.")
        with open(os.path.join(t2, sid + ".json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh).get("status"), "consumed")
        self.assertFalse(os.path.exists(self.origin_locator_path(sid)))
        self.assertEqual(self.r_files(), [])

    def test_post_l1_session_drift_refuses_zero_side_effects(self):
        led = RP.hao._load_module("hao_ledger", "ledger.py")
        real_lock = led._boundary_lock
        state = {"drift": True, "locks": 0}

        def hooked_lock(base, timeout=5.0):
            lock = real_lock(base, timeout)
            state["locks"] += 1
            if state["drift"]:
                for tbl in (self.o_world["panes"][M][R_PANE],
                            self.o_world["agents"][M][R_PANE]):
                    tbl["agent_session"] = dict(
                        tbl["agent_session"],
                        value="sess-drifted-while-waiting-l1")
            return lock

        with mock.patch.object(led, "_boundary_lock",
                               side_effect=hooked_lock):
            rc, out, err = self.run_o(
                ["ask", R_PANE, "l1 window task", "--machine", M,
                 "--json"])
        self.assertEqual(state["locks"], 1)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_TRUST_BINDING")
        self.assertEqual(self.o_task_files(), [])
        self.assertEqual(self.r_files(), [])
        self.assertFalse(os.path.exists(self.o_log))

    def test_post_l1_status_drift_refuses_and_positive_control(self):
        led = RP.hao._load_module("hao_ledger", "ledger.py")
        real_lock = led._boundary_lock
        state = {"drift": True, "locks": 0}

        def hooked_lock(base, timeout=5.0):
            lock = real_lock(base, timeout)
            state["locks"] += 1
            if state["drift"]:
                self.o_world["agents"][M][R_PANE]["agent_status"] = "unknown"
            return lock

        with mock.patch.object(led, "_boundary_lock",
                               side_effect=hooked_lock):
            rc, out, err = self.run_o(
                ["ask", R_PANE, "l1 status drift", "--machine", M,
                 "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_TRUST_BINDING")
        self.assertEqual(self.o_task_files(), [])
        self.assertEqual(self.r_files(), [])
        self.assertFalse(os.path.exists(self.o_log))
        self.o_world = self._o_world()
        self.save_worlds()
        state["drift"] = False
        with mock.patch.object(led, "_boundary_lock",
                               side_effect=hooked_lock):
            rc2, out2, err2 = self.run_o(
                ["ask", R_PANE, "l1 positive task", "--machine", M,
                 "--json"])
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(len(self.o_task_files()), 1)
        self.assertEqual(len(self.r_files()), 1)
        self.assertTrue(os.path.exists(self.o_log))

    def test_paired_ask_rejects_insecure_task_dir_before_rpc(self):
        counter_script = os.path.join(self.tmp.name, "count_proxy.py")
        with open(counter_script, "w", encoding="utf-8") as fh:
            fh.write(
                "import subprocess, sys\n"
                "log_path = sys.argv[1]\n"
                "rest = sys.argv[2:]\n"
                "data = sys.stdin.buffer.read()\n"
                "with open(log_path, 'a', encoding='utf-8') as fh:\n"
                "    fh.write('call\\n')\n"
                "res = subprocess.run(rest, input=data, capture_output=True)\n"
                "sys.stdout.buffer.write(res.stdout)\n"
                "sys.stderr.buffer.write(res.stderr)\n"
                "sys.exit(res.returncode)\n")
        real_cmd = list(self.o_pairings_cfg["remotes"][M]["command"])
        log_path = os.path.join(self.tmp.name, "rpc-calls.log")
        self.o_pairings_cfg["remotes"][M]["command"] = [
            sys.executable, counter_script, log_path] + real_cmd
        self.write_pairings("o", self.o_pairings_cfg)
        for wanted in (0o750, 0o755):
            with self.subTest(mode=oct(wanted)):
                if os.path.exists(log_path):
                    os.remove(log_path)
                base = os.path.join(self.tmp.name, f"r2-t-{oct(wanted)}")
                os.makedirs(base, mode=0o700, exist_ok=True)
                os.chmod(base, wanted)
                rc, out, err = self.run_o(
                    ["ask", R_PANE, "insecure paired task", "--machine", M,
                     "--json"], extra_env={"HAO_STATE_DIR": base})
                self.assertEqual(rc, 8, (out, err))
                self.assertFalse(
                    os.path.exists(log_path),
                    "RPC must not be invoked before task-dir validation")
                self.assertEqual(_task_files(base), [])
                self.assertEqual(_mode(base), wanted)

    def test_paired_ask_accepts_private_and_missing_task_dirs(self):
        parent = os.path.join(self.tmp.name, "r2-private-parent")
        os.makedirs(parent, mode=0o700, exist_ok=True)
        os.chmod(parent, 0o700)
        t_private = os.path.join(parent, "existing-0700")
        os.makedirs(t_private, mode=0o700, exist_ok=True)
        os.chmod(t_private, 0o700)
        rc, out, err = self.run_o(
            ["ask", R_PANE, "private dir task", "--machine", M, "--json"],
            extra_env={"HAO_STATE_DIR": t_private})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(_mode(t_private), 0o700)
        self.assertEqual(len(_task_files(t_private)), 1)
        sid = self.last_json(out, err).get("shortid")
        rc_c, out_c, err_c = self.run_o(
            ["cancel", sid, "--json"],
            extra_env={"HAO_STATE_DIR": t_private})
        self.assertEqual(rc_c, 0, (out_c, err_c))
        missing = os.path.join(parent, "brand-new-dir")
        self.assertFalse(os.path.exists(missing))
        rc2, out2, err2 = self.run_o(
            ["ask", R_PANE, "new private dir task", "--machine", M,
             "--json"], extra_env={"HAO_STATE_DIR": missing})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(_mode(missing), 0o700)
        self.assertEqual(len(_task_files(missing)), 1)


class TestLocalPairedPermissions(G3R2LocalCase):
    """Item 6 local contract: 0755 task dir still works for local ask."""

    def test_local_ask_on_0755_task_dir_still_works(self):
        world = self.fresh_world()
        t = os.path.join(self.tmp.name, "r2-local-0755")
        os.makedirs(t, mode=0o700, exist_ok=True)
        os.chmod(t, 0o755)
        rc, out, err = self.run_env(
            world, ["ask", "w1:p3", "local 0755 task", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(_mode(t), 0o755)
        self.assertEqual(len(_task_files(t)), 1)


WRAPPER_TIMEOUT = r'''
import os, subprocess, sys
marker = sys.argv[1]
pidfile = sys.argv[2]
sys.stdin.buffer.readline()
child = subprocess.Popen([
    sys.executable, "-c",
    "import os, sys, time\n"
    "open(sys.argv[2], 'w').write(str(os.getpid()))\n"
    "time.sleep(1.2)\n"
    "open(sys.argv[1], 'w').write('done')\n",
    marker, pidfile])
sys.exit(0)
'''

WRAPPER_CHUNKED = r'''
import json, sys, time
raw = sys.stdin.buffer.readline()
req = json.loads(raw)
resp = {"version": 1, "type": "receipt_response",
        "req_id": req.get("req_id"), "ok": True, "still_same": True}
data = (json.dumps(resp) + "\n").encode("utf-8")
out = sys.stdout.buffer
for i in range(0, len(data), 5):
    out.write(data[i:i + 5])
    out.flush()
    time.sleep(0.01)
sys.exit(0)
'''

WRAPPER_LARGE = r'''
import json, sys
raw = sys.stdin.buffer.readline()
req = json.loads(raw)
resp = {"version": 1, "type": "receipt_response",
        "req_id": req.get("req_id"), "ok": True,
        "target_process": {"agent_pid": 1, "agent_start": "s"},
        "target_session_digest": "a" * 64, "target_terminal_id": None,
        "target_label": "x" * 32768, "target_name": "raven",
        "target_agent_name": "raven"}
sys.stdout.write(json.dumps(resp) + "\n")
sys.stdout.flush()
sys.exit(0)
'''

WRAPPER_NORMAL_LEFTOVER = r'''
import json, os, subprocess, sys, time
marker = sys.argv[1]
pidfile = sys.argv[2]
raw = sys.stdin.buffer.readline()
req = json.loads(raw)
child = subprocess.Popen([
    sys.executable, "-c",
    "import os, sys, time\n"
    "open(sys.argv[2], 'w').write(str(os.getpid()))\n"
    "time.sleep(1.2)\n"
    "open(sys.argv[1], 'w').write('done')\n",
    marker, pidfile],
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL)
resp = {"version": 1, "type": "receipt_response",
        "req_id": req.get("req_id"), "ok": True}
sys.stdout.write(json.dumps(resp) + "\n")
sys.stdout.flush()
sys.exit(0)
'''


class TestRpcGroupCleanup(unittest.TestCase):
    """Item 3: always clean the spawned process group, even after leader exit."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.rcpt = hao._load_module("hao_receipt", "receipt.py")
        self.payload = {"peer": RP.CHANNEL, "op": "close",
                        "sid": "c" * 12, "ref": "a" * 32}

    def tearDown(self):
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False

    def write_script(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_rpc_timeout_kills_child_after_group_leader_exit(self):
        wrapper = self.write_script("wrapper_timeout.py", WRAPPER_TIMEOUT)
        marker = os.path.join(self.tmp.name, "wake-marker")
        pidfile = os.path.join(self.tmp.name, "child.pid")
        start = time.time()
        with self.assertRaises(self.rcpt.ReceiptError):
            self.rcpt.rpc_call(
                [sys.executable, wrapper, marker, pidfile],
                self.payload, timeout_s=0.5)
        elapsed = time.time() - start
        self.assertLess(elapsed, 1.1, f"timeout cleanup took {elapsed:.2f}s")
        time.sleep(1.5)
        self.assertFalse(os.path.exists(marker),
                         "delayed child in same process group survived")
        if os.path.isfile(pidfile):
            with open(pidfile, encoding="utf-8") as fh:
                pid = int(fh.read().strip())
            self.assertTrue(_pid_gone(pid), "child process still alive")

    def test_rpc_normal_chunked_large_and_leftover_cleanup(self):
        chunked = self.write_script("wrapper_chunked.py", WRAPPER_CHUNKED)
        payload = {"peer": RP.CHANNEL, "op": "verify_target",
                   "sid": "c" * 12, "ref": "a" * 32}
        resp = self.rcpt.rpc_call(
            [sys.executable, chunked], payload, timeout_s=2.0)
        self.assertIs(resp.get("ok"), True)
        self.assertIs(resp.get("still_same"), True)
        self.assertRegex(resp.get("req_id") or "", r"^[0-9a-f]{32}$")
        large = self.write_script("wrapper_large.py", WRAPPER_LARGE)
        prep_payload = {
            "peer": RP.CHANNEL, "origin_peer": RP.O_PEER, "op": "prepare",
            "sid": "c" * 12, "ref": "a" * 32, "expires_in": 60,
            "card_id": "card-1234567890ab", "target_pane": R_PANE,
            "target_label": RP.TARGET_LABEL, "target_name": "raven",
            "target_agent_name": "raven",
            "expected_session_digest": "a" * 64,
            "expected_terminal_id": None}
        resp2 = self.rcpt.rpc_call(
            [sys.executable, large], prep_payload, timeout_s=2.0)
        self.assertIs(resp2.get("ok"), True)
        self.assertEqual(len(resp2.get("target_label") or ""), 32768)
        leftover = self.write_script("wrapper_leftover.py",
                                     WRAPPER_NORMAL_LEFTOVER)
        marker = os.path.join(self.tmp.name, "normal-marker")
        pidfile = os.path.join(self.tmp.name, "normal.pid")
        resp3 = self.rcpt.rpc_call(
            [sys.executable, leftover, marker, pidfile],
            self.payload, timeout_s=2.0)
        self.assertIs(resp3.get("ok"), True)
        time.sleep(1.5)
        self.assertFalse(os.path.exists(marker),
                         "leftover group child survived normal return")


class TestOriginCleanup(unittest.TestCase):
    """Item 4: cleanup removes origin locators only after successful delete."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.root = os.path.join(self.tmp.name, "trust-root")
        self.domain = os.path.join(self.root, "local")
        self.t = os.path.join(self.tmp.name, "tasks")
        for path in (self.domain, self.t):
            os.makedirs(path, mode=0o700, exist_ok=True)
            os.chmod(path, 0o700)
        self.led = ledger_module()
        self.env = mock.patch.dict(os.environ, {
            "HAO_STATE_DIR": self.t, "HAO_TRUST_DIR": self.root,
            "HAO_TRUST_DOMAIN": "local"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def locator_path(self, sid):
        return os.path.join(self.domain, "receipt-origins", sid + ".json")

    def make_task(self, sid, status, expires_at, updated, ttl_future=3600):
        rec = {
            "shortid": sid, "record_kind": "trusted_peer",
            "status": status, "target": "w9:p2", "target_pane": "w9:p2",
            "machine": "lab-id", "target_machine": "lab-id",
            "receipt_version": 1, "token": "hao-" + sid + "0000",
            "created": updated, "updated": updated,
            "expires_at": expires_at,
        }
        _write_json_600(os.path.join(self.t, sid + ".json"), rec)
        self.led.write_origin_locator(
            sid, self.t, time.time() + ttl_future)
        self.assertTrue(os.path.lexists(self.locator_path(sid)))

    def test_cleanup_removes_origin_locators_for_expired_tasks(self):
        now = time.time()
        s1, s2 = "a" * 12, "b" * 12
        self.make_task(s1, "running", now - 10, now - 100)
        self.make_task(s2, "done", now - 10, now - 100)
        with mock.patch("time.time", return_value=now + 1000):
            stats = self.led.Ledger().cleanup(
                ttl_s=0, all_=True, dry_run=False)
        self.assertEqual(stats.get("removed"), 2)
        self.assertFalse(os.path.lexists(
            os.path.join(self.t, s1 + ".json")))
        self.assertFalse(os.path.lexists(
            os.path.join(self.t, s2 + ".json")))
        self.assertFalse(os.path.lexists(self.locator_path(s1)))
        self.assertFalse(os.path.lexists(self.locator_path(s2)))

    def test_cleanup_keeps_origin_locators_on_dryrun_unexpired_fail(self):
        now = time.time()
        s_dry = "c" * 12
        self.make_task(s_dry, "running", now - 10, now - 100)
        with mock.patch("time.time", return_value=now + 1000):
            stats = self.led.Ledger().cleanup(
                ttl_s=0, all_=True, dry_run=True)
        self.assertGreater(stats.get("removed", 0), 0)
        self.assertTrue(os.path.lexists(
            os.path.join(self.t, s_dry + ".json")))
        self.assertTrue(os.path.lexists(self.locator_path(s_dry)))
        s_fresh = "d" * 12
        self.make_task(s_fresh, "done", now + 3600, now)
        stats2 = self.led.Ledger().cleanup(
            ttl_s=3600, all_=False, dry_run=False)
        self.assertEqual(stats2.get("removed"), 0)
        self.assertTrue(os.path.lexists(
            os.path.join(self.t, s_fresh + ".json")))
        self.assertTrue(os.path.lexists(self.locator_path(s_fresh)))
        s_fail = "e" * 12
        self.make_task(s_fail, "running", now - 10, now - 100)
        task_path = os.path.join(self.t, s_fail + ".json")
        real_remove = os.remove
        state = {"hit": 0}

        def fail_once(path, *args, **kwargs):
            if os.fspath(path) == task_path:
                state["hit"] += 1
                raise OSError("simulated delete failure")
            return real_remove(path, *args, **kwargs)

        with mock.patch("time.time", return_value=now + 1000), \
                mock.patch.object(os, "remove", side_effect=fail_once):
            self.led.Ledger().cleanup(
                ttl_s=0, all_=True, dry_run=False)
        self.assertEqual(state["hit"], 1)
        self.assertTrue(os.path.lexists(task_path))
        self.assertTrue(os.path.lexists(self.locator_path(s_fail)))


class TestBindingJournal(G3R2LocalCase):
    """Item 5: recoverable two-file binding table + seal transaction."""

    def modified_table(self, mode):
        led = ledger_module()
        table = json.loads(json.dumps(led.load_trust_bindings()))
        if mode == "remove":
            table["bindings"].pop("local|w1:p4")
        elif mode == "write":
            rec = json.loads(json.dumps(table["bindings"]["local|w1:p3"]))
            rec["grant_id"] = "9" * 32
            rec["pane_id"] = "w1:p5"
            rec["name"] = "alder"
            rec["role"] = "developer"
            table["bindings"]["local|w1:p5"] = rec
        return table

    def test_manifest_failure_rolls_back_table_and_seal(self):
        world = self.fresh_world()
        led = ledger_module()
        original_table = self.read_bytes(self.binding_path())
        original_manifest = self.read_bytes(self.manifest_path())
        modified = self.modified_table("remove")
        real_wdm = led._write_domain_manifest
        state = {"n": 0}

        def fail_first(*args, **kwargs):
            if state["n"] == 0:
                state["n"] += 1
                raise OSError("one-shot I/O error")
            return real_wdm(*args, **kwargs)

        raised = None
        with mock.patch.object(led, "_write_domain_manifest",
                               side_effect=fail_first):
            try:
                with self.l2():
                    led.write_trust_bindings(modified)
            except Exception as exc:
                raised = exc
        self.assertIsNotNone(raised)
        self.assertIsInstance(raised, led.TrustBindingWriteError)
        self.assertFalse(os.path.lexists(self.journal_path()))
        self.assertEqual(self.read_bytes(self.binding_path()),
                         original_table)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         original_manifest)
        t1 = led.load_trust_bindings()
        t2 = led.load_trust_bindings()
        self.assertIsInstance(t1, dict)
        self.assertEqual(t1, t2)
        self.assertIn("local|w1:p4", t1.get("bindings", {}))
        rc, out, err = self.status(world, "w1:p4", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.json_payload(out, err).get("binding"),
                         "active")

    def test_table_raw_failure_rolls_back_consistently(self):
        self.fresh_world()
        led = ledger_module()
        raw_fn = getattr(led, "_raw_atomic_write_file", None)
        self.assertTrue(callable(raw_fn),
                        "raw atomic write helper missing")
        if not callable(raw_fn):
            return
        original_table = self.read_bytes(self.binding_path())
        original_manifest = self.read_bytes(self.manifest_path())
        modified = self.modified_table("remove")
        state = {"n": 0}

        def fail_table_once(dir_path, filename, raw):
            if filename == led.TRUST_BINDINGS_NAME and state["n"] == 0:
                state["n"] += 1
                raise OSError("raw table write failed")
            return raw_fn(dir_path, filename, raw)

        raised = None
        with mock.patch.object(led, "_raw_atomic_write_file",
                               side_effect=fail_table_once):
            try:
                with self.l2():
                    led.write_trust_bindings(modified)
            except Exception as exc:
                raised = exc
        self.assertIsNotNone(raised)
        self.assertIsInstance(raised, led.TrustBindingWriteError)
        self.assertFalse(os.path.lexists(self.journal_path()))
        self.assertEqual(self.read_bytes(self.binding_path()),
                         original_table)
        self.assertEqual(self.read_bytes(self.manifest_path()),
                         original_manifest)
        self.assertIn("local|w1:p4",
                      (led.load_trust_bindings() or {}).get(
                          "bindings", {}))

    def test_powerloss_mixed_state_refused_then_recovered(self):
        world = self.fresh_world()
        led = ledger_module()
        original_table = self.read_bytes(self.binding_path())
        journal = self.journal_path()

        def crash_manifest(*args, **kwargs):
            raise _PowerLoss()

        modified_write = self.modified_table("write")
        raised = None
        with mock.patch.object(led, "_write_domain_manifest",
                               side_effect=crash_manifest):
            try:
                with self.l2():
                    led.write_trust_bindings(modified_write)
            except BaseException as exc:
                raised = exc
        self.assertIsInstance(raised, _PowerLoss,
                              f"unexpected outcome: {raised!r}")
        self.assertTrue(os.path.lexists(journal), "crash journal missing")
        for _ in range(2):
            with self.assertRaises(led.TrustBindingError):
                led.load_trust_bindings()
        fn = getattr(led, "_recover_binding_txn_locked", None)
        self.assertTrue(callable(fn),
                        "binding transaction recovery helper missing")
        if not callable(fn):
            return
        with self.l2():
            self.assertTrue(fn(led.trust_dir()))
        self.assertFalse(os.path.lexists(journal))
        recovered = led.load_trust_bindings()
        self.assertNotIn("local|w1:p5", recovered.get("bindings", {}))
        self.assertIn("local|w1:p4", recovered.get("bindings", {}))
        self.assertEqual(self.read_bytes(self.binding_path()),
                         original_table)
        rc, out, err = self.status(world, "w1:p1", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.json_payload(out, err).get("binding"),
                         "active", (out, err))

    def test_powerloss_remove_commits_forward_and_keeps_revoked(self):
        world = self.fresh_world()
        led = ledger_module()
        table = led.load_trust_bindings()
        gid4 = table["bindings"]["local|w1:p4"]["grant_id"]
        led.record_revoked_grant(gid4)
        journal = self.journal_path()
        modified_remove = self.modified_table("remove")
        raised = None
        with mock.patch.object(led, "_write_domain_manifest",
                               side_effect=_PowerLoss()):
            try:
                with self.l2():
                    led.write_trust_bindings(modified_remove)
            except BaseException as exc:
                raised = exc
        self.assertIsInstance(raised, _PowerLoss,
                              f"unexpected outcome: {raised!r}")
        self.assertTrue(os.path.lexists(journal))
        with self.assertRaises(led.TrustBindingError):
            led.load_trust_bindings()
        fn = getattr(led, "_recover_binding_txn_locked", None)
        self.assertTrue(callable(fn))
        if not callable(fn):
            return
        with self.l2():
            self.assertTrue(fn(led.trust_dir()))
        self.assertFalse(os.path.lexists(journal))
        recovered = led.load_trust_bindings()
        self.assertNotIn("local|w1:p4", recovered.get("bindings", {}))
        self.assertIn("local|w1:p1", recovered.get("bindings", {}))
        self.assertIn(gid4, led.revoked_grant_ids())
        rc, out, err = self.status(world, "w1:p1", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.json_payload(out, err).get("binding"),
                         "active", (out, err))
        rc_b, out_b, err_b = self.status(world, "w1:p4", caller="w1:p1")
        self.assertEqual(rc_b, 0, (out_b, err_b))
        self.assertNotEqual(self.json_payload(out_b, err_b).get("binding"),
                            "active")

    def test_full_new_pair_with_journal_is_accepted_then_forwarded(self):
        self.fresh_world()
        led = ledger_module()
        journal = self.journal_path()
        modified = self.modified_table("remove")
        real_remove = os.remove
        state = {"n": 0}

        def crash_unlink(path, *args, **kwargs):
            if os.fspath(path) == journal and state["n"] == 0:
                state["n"] += 1
                raise _PowerLoss()
            return real_remove(path, *args, **kwargs)

        raised = None
        with mock.patch.object(os, "remove", side_effect=crash_unlink):
            try:
                with self.l2():
                    led.write_trust_bindings(modified)
            except BaseException as exc:
                raised = exc
        self.assertIsInstance(raised, _PowerLoss,
                              f"unexpected outcome: {raised!r}")
        self.assertTrue(os.path.lexists(journal))
        new_table = led.load_trust_bindings()
        self.assertIsInstance(new_table, dict)
        self.assertNotIn("local|w1:p4", new_table.get("bindings", {}))
        fn = getattr(led, "_recover_binding_txn_locked", None)
        self.assertTrue(callable(fn))
        if not callable(fn):
            return
        with self.l2():
            self.assertTrue(fn(led.trust_dir()))
        self.assertFalse(os.path.lexists(journal))
        after = led.load_trust_bindings()
        self.assertNotIn("local|w1:p4", after.get("bindings", {}))
        self.assertIn("local|w1:p1", after.get("bindings", {}))

    def test_corrupt_or_unsafe_journal_fails_closed(self):
        self.fresh_world()
        led = ledger_module()
        journal = self.journal_path()
        os.makedirs(os.path.dirname(journal), mode=0o700, exist_ok=True)
        fn = getattr(led, "_recover_binding_txn_locked", None)
        cases = [
            ("corrupt_json", b"{bad", 0o600),
            ("bad_mode", b"{}", 0o644),
            ("bad_schema", json.dumps({
                "version": 1, "kind": "write", "domain_id": "a" * 32,
                "old_table_b64": "", "old_manifest_b64": "",
                "new_table_b64": "", "new_manifest_b64": "",
                "extra": 1}).encode("ascii"), 0o600),
            ("bad_b64", json.dumps({
                "version": 1, "kind": "write", "domain_id": "a" * 32,
                "old_table_b64": "!!!", "old_manifest_b64": "!!!",
                "new_table_b64": "!!!", "new_manifest_b64": "!!!"}
            ).encode("ascii"), 0o600),
        ]
        for name, payload, mode in cases:
            with self.subTest(case=name):
                with open(journal, "wb") as fh:
                    fh.write(payload)
                os.chmod(journal, mode)
                with self.assertRaises(led.TrustBindingError):
                    led.load_trust_bindings()
                if callable(fn):
                    with self.l2():
                        with self.assertRaises(led.TrustBindingError):
                            fn(led.trust_dir())
                os.remove(journal)


class TestStatusTextSanitize(G3R2LocalCase):
    """Item 7: text mode renders the same sanitized dict as JSON."""

    def test_agent_name_path_marker_hidden_in_text_and_json(self):
        world = self.fresh_world()
        marker = os.path.join(self.tmp.name, "agent-name-path-marker-877")
        world.agent("w1:p3")["name"] = marker
        rc_t, out_t, err_t = self.status(
            world, "w1:p3", caller="w1:p1", text=True)
        self.assertEqual(rc_t, 0, (out_t, err_t))
        self.assertNotIn(marker, out_t + err_t)
        self.assertIn("name: -", out_t)
        rc_j, out_j, err_j = self.status(
            world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc_j, 0, (out_j, err_j))
        self.assertNotIn(marker, out_j + err_j)
        self.assertEqual(self.json_payload(out_j, err_j).get("name"), "-")

    def test_label_path_marker_and_long_name_hidden(self):
        world = self.fresh_world()
        marker = os.path.join(self.tmp.name, "label-path-marker-878")
        world.pane("w1:p3")["label"] = "hao-raven-analyst-#trusted/" + marker
        rc_t, out_t, err_t = self.status(
            world, "w1:p3", caller="w1:p1", text=True)
        self.assertEqual(rc_t, 0, (out_t, err_t))
        self.assertNotIn(marker, out_t + err_t)
        self.assertIn("label: -", out_t)
        rc_j, out_j, err_j = self.status(
            world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc_j, 0, (out_j, err_j))
        self.assertNotIn(marker, out_j + err_j)
        self.assertEqual(self.json_payload(out_j, err_j).get("label"), "-")
        world2 = self.fresh_world()
        long_name = "n" * 140
        world2.agent("w1:p3")["name"] = long_name
        rc2, out2, err2 = self.status(
            world2, "w1:p3", caller="w1:p1", text=True)
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertNotIn(long_name, out2 + err2)
        rc3, out3, err3 = self.status(
            world2, "w1:p3", caller="w1:p1")
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertNotIn(long_name, out3 + err3)
        self.assertEqual(self.json_payload(out3, err3).get("name"), "-")

    def test_clean_names_labels_and_plain_status_unchanged(self):
        world = self.fresh_world()
        rc_t, out_t, err_t = self.status(
            world, "w1:p3", caller="w1:p1", text=True)
        self.assertEqual(rc_t, 0, (out_t, err_t))
        self.assertIn("label: hao-raven-analyst-#trusted", out_t)
        self.assertIn("name: raven", out_t)
        rc_j, out_j, err_j = self.status(
            world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc_j, 0, (out_j, err_j))
        data = self.json_payload(out_j, err_j)
        self.assertEqual(data.get("label"), "hao-raven-analyst-#trusted")
        self.assertEqual(data.get("name"), "raven")
        rc_p, out_p, err_p = self.run_world(
            world, ["status", "w1:p3", "--text"],
            env={"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc_p, 0, (out_p, err_p))
        self.assertIn("label: hao-raven-analyst-#trusted", out_p)
        self.assertIn("name: raven", out_p)


if __name__ == "__main__":
    unittest.main()
