"""E1 round-3 guards: commit deadline, adapter proofs/locks, remote rework gate."""
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import test_adapter_lifecycle as AL
import test_remote_peer as RP
import test_task_pull as TP
import test_wait_budget as WB
from test_pull_lifecycle import PullCase


class ClaimCommitDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.wb = WB.WaitBudgetCase("runTest")
        self.wb.setUp()
        self.addCleanup(self.wb.doCleanups)

    def _done_task(self):
        sid_a, _sid_b = self.wb.imported_then_running()
        self.assertEqual(self.wb.record(sid_a)["status"], "done")
        return sid_a

    def test_review_root_lock_past_deadline_returns4_unconsumed_then_recovers(self):
        sid = self._done_task()
        rec = self.wb.record(sid)
        root_sid = rec.get("root_sid") or sid
        led = RP.hao._load_module("hao_ledger", "ledger.py")
        state_dir = self.wb.f.o_state
        led.review_ensure_dirs(state_dir, root_sid)
        lock_path = os.path.join(
            led.review_root_dir(state_dir, root_sid), "root.lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        os.chmod(lock_path, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        started = time.monotonic()
        try:
            result = self.wb.wait(sid, 2, expected=4)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        elapsed = time.monotonic() - started
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.wb.record(sid)["status"], "done")
        self.assertLess(elapsed, 6.0)
        recovered = self.wb.wait(sid, 10)
        self.assertEqual(recovered.get("summary"), "B -1, net -1")
        again = self.wb.wait(sid, 10, expected=3)
        self.assertNotIn("summary", json.dumps(again))


class _ClaimedPullCase(unittest.TestCase):
    def setUp(self):
        self.f = PullCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.spec = {
            "objective": "Reconcile synthetic rows",
            "constraints": ["Read only"],
            "scope": "A(1,1) B(2,1)",
            "deliverables": ["Differences"],
            "acceptance": ["All rows checked", "Net verified"],
        }

    def ask(self):
        rc, out, err = self.f.run_side(
            "o", ["ask", RP.R_PANE, json.dumps(self.spec), "--task",
                  "--machine", RP.M, "--json"])
        self.assertEqual(rc, 0, (rc, out, err))
        return self.f.last_json(out, err)["shortid"]

    def stage(self, sid, summary="Net -1 only"):
        rc, out, err = self.f.r_done(sid, summary)
        self.assertEqual(rc, 0, (rc, out, err))


class DelayedSnapshotCommitTests(_ClaimedPullCase):
    def test_delayed_snapshot_read_returns4_unreplaced_then_recovers(self):
        sid_a = self.ask()
        self.stage(sid_a)
        _sid_b = self.ask()
        self.assertEqual(self.f.o_record(sid_a)["status"], "done")
        rec_path = Path(self.f.o_record_path(sid_a))
        before_bytes = rec_path.read_bytes()
        before_mtime = os.lstat(rec_path).st_mtime_ns
        led = RP.hao._load_module("hao_ledger", "ledger.py")
        orig = led._review_claim_snapshot_binding

        def slow_snapshot(*a, **k):
            out = orig(*a, **k)
            time.sleep(2.5)
            return out

        started = time.monotonic()
        with mock.patch.object(led, "_review_claim_snapshot_binding",
                               side_effect=slow_snapshot):
            rc, out, err = self.f.o_wait(sid_a, timeout=2)
        elapsed = time.monotonic() - started
        self.assertEqual(rc, 4, (rc, out, err))
        self.assertNotIn("Net -1 only", out + err)
        self.assertEqual(self.f.o_record(sid_a)["status"], "done")
        self.assertEqual(rec_path.read_bytes(), before_bytes)
        self.assertEqual(os.lstat(rec_path).st_mtime_ns, before_mtime)
        self.assertLess(elapsed, 6.0)
        rc2, out2, err2 = self.f.o_wait(sid_a, timeout=10)
        self.assertEqual(rc2, 0, (rc2, out2, err2))
        payload = self.f.last_json(out2, err2)
        self.assertEqual(payload.get("summary"), "Net -1 only")
        self.assertEqual(self.f.o_record(sid_a)["status"], "consumed")
        rc3, out3, err3 = self.f.o_wait(sid_a, timeout=10)
        self.assertEqual(rc3, 3, (rc3, out3, err3))
        self.assertNotIn("Net -1 only", out3 + err3)


def _active_lease(machine, target, adapter_pane=TP.ADAPTER,
                  terminal="term-helper", state="active"):
    now = time.time()
    return {
        "version": 1, "run_id": "run-1", "lease": "0" * 16,
        "created_by_grant_id": RP.O_CALLER_GRANT, "caller_pane": RP.O_PANE,
        "caller_generation": "active", "domain_id": RP.O_DOMAIN_ID,
        "machine": machine, "target_pane": target,
        "resource_type": "loop_only", "pane_id": adapter_pane,
        "terminal_id": terminal, "foreground_pgid": 7000,
        "loop_pid": 7000, "remote_domain_id": RP.R_DOMAIN_ID,
        "created_at": now, "last_used_at": now, "expires_at": now + 3600,
        "state": state,
    }


class Round3AdapterTests(AL.AdapterUnitCase):
    def _probe(self, pull):
        return self._run(
            ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
            pull)

    def _start_pull(self):
        def eff(machine, target, timeout_s=5):
            if self.remote.state == "running":
                return dict(AL.PING, pending_count=self.remote.pending)
            raise AL._PullError(11, unsent=True)
        return AL._FakePull(probe_effect=eff)

    def test_same_name_launcher_other_path_rejected_before_ping(self):
        self.remote.process_info = lambda *a, **k: {
            "result": {"process_info": {
                "foreground_process_group_id": 7000, "shell_pid": 6900,
                "foreground_processes": [{
                    "pid": 7000, "name": "python3",
                    "argv": ["python3",
                             "/tmp/evil/restricted_pull_loop.py",
                             "/opt/hao/scripts/pull.py", "w9:p8"]}]}}}
        pull = AL._FakePull(probe_effect=AL.PING)
        rc, payload, out, err = self._probe(pull)
        self.assertNotEqual(rc, 0, (out, err))
        self.assertNotEqual(payload.get("state"), "active")
        self.assertEqual(pull.probe_calls, [])

    def test_wrong_script_or_pane_position_rejected_before_ping(self):
        for argv in (
                ["python3", "/opt/hao-admin/restricted_pull_loop.py",
                 "/tmp/other_pull.py", "w9:p8"],
                ["python3", "/opt/hao-admin/restricted_pull_loop.py",
                 "w9:p8", "/opt/hao/scripts/pull.py"]):
            with self.subTest(argv=argv):
                self.remote.process_info = lambda *a, _argv=argv, **k: {
                    "result": {"process_info": {
                        "foreground_process_group_id": 7000,
                        "shell_pid": 6900,
                        "foreground_processes": [{
                            "pid": 7000, "name": "python3",
                            "argv": list(_argv)}]}}}
                pull = AL._FakePull(probe_effect=AL.PING)
                rc, payload, out, err = self._probe(pull)
                self.assertNotEqual(rc, 0, (out, err))
                self.assertNotEqual(payload.get("state"), "active")
                self.assertEqual(pull.probe_calls, [])

    def test_start_lost_ping_retry_recovers_full_lease_then_releases(self):
        state = {"lost": True}

        def eff(machine, target, timeout_s=5):
            if self.remote.state != "running":
                raise AL._PullError(11, unsent=True)
            if state["lost"]:
                raise AL._PullError(8, unsent=True)
            return dict(AL.PING, pending_count=self.remote.pending)
        pull = AL._FakePull(probe_effect=eff)
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 8, (out, err))
        lease_id = payload.get("lease")
        self.assertRegex(lease_id or "", r"^[0-9a-f]{16}$")
        lease_files = self._lease_files()
        self.assertEqual(len(lease_files), 1)
        before = json.loads(Path(lease_files[0]).read_text(encoding="utf-8"))
        self.assertEqual(before.get("state"), "starting")
        self.assertIsNone(before.get("loop_pid"))
        state["lost"] = False
        rc2, payload2, out2, err2 = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull)
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(payload2.get("state"), "active")
        self.assertEqual(payload2.get("ownership"), "created")
        self.assertEqual(payload2.get("reason"), "ready")
        after = json.loads(Path(lease_files[0]).read_text(encoding="utf-8"))
        self.assertEqual(after.get("state"), "active")
        self.assertEqual(after.get("loop_pid"), 7000)
        self.assertEqual(after.get("foreground_pgid"), 7000)
        self.assertEqual(after.get("remote_domain_id"), "e" * 32)
        rc3, payload3, out3, err3 = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertEqual(payload3.get("state"), "released")
        self.assertEqual(len(self.remote.keys), 1)
        self.assertEqual(self._lease_files(), [])

    def test_release_lock_open_failure_rejected_zero_keys(self):
        pull = self._start_pull()
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 0, (out, err))
        lease_id = payload["lease"]
        lease_path = self._lease_files()[0]
        before = Path(lease_path).read_bytes()
        orig_open = os.open

        def fail_lock_open(path, flags, *a, **k):
            if (isinstance(path, str) and ".adapter-instance-locks" in path
                    and path.endswith(".lock")):
                raise PermissionError("lock denied")
            return orig_open(path, flags, *a, **k)
        with mock.patch.object(os, "open", side_effect=fail_lock_open):
            rc2, p2, o2, e2 = self._run(
                ["adapter", "release", "--machine", "lab", "--target",
                 "w9:p2", "--lease", lease_id], pull,
                stdin=AL._TTY("y\n"))
        self.assertIn(rc2, (6, 8), (o2, e2))
        self.assertIn(p2.get("reason"), ("busy", "unknown"))
        self.assertEqual(self.remote.keys, [])
        self.assertEqual(Path(lease_path).read_bytes(), before)


class InstanceLockDispatchTests(_ClaimedPullCase):
    def setUp(self):
        super().setUp()
        self.lease_dir = Path(self.f.o_domain) / ".managed-adapters"
        self.lease_dir.mkdir(mode=0o700, exist_ok=True)
        self.lease_path = self.lease_dir / "lab-id-w9_p2.json"
        self.lease_path.write_text(
            json.dumps(_active_lease(RP.M, RP.R_PANE)), encoding="utf-8")
        self.lease_path.chmod(0o600)

    def test_dispatch_lock_open_failure_rejected_zero_sides(self):
        before = self.lease_path.read_bytes()
        orig_open = os.open

        def fail_lock_open(path, flags, *a, **k):
            if (isinstance(path, str) and ".adapter-instance-locks" in path
                    and path.endswith(".lock")):
                raise PermissionError("lock denied")
            return orig_open(path, flags, *a, **k)
        with mock.patch.object(os, "open", side_effect=fail_lock_open):
            rc, out, err = self.f.run_side(
                "o", ["ask", RP.R_PANE, json.dumps(self.spec), "--task",
                      "--machine", RP.M, "--json"])
        self.assertIn(rc, (6, 8), (out, err))
        self.assertEqual(self.f.o_task_files(), [])
        self.assertEqual(self.f.r_files(), [])
        occ_dir = Path(self.f.o_domain) / "receipt-occupancy"
        if occ_dir.is_dir():
            self.assertEqual(list(occ_dir.glob("occ-*.json")), [])
        self.assertEqual(self.lease_path.read_bytes(), before)
        self.assertFalse(Path(self.f.o_log).exists())


class QueuedDispatchAfterCloseTests(unittest.TestCase):
    def test_queued_dispatch_after_release_rechecks_loop_no_register(self):
        hao = RP.hao
        with tempfile.TemporaryDirectory() as td:
            trust = os.path.join(td, "trust")
            state = os.path.join(td, "state")
            lease_dir = os.path.join(trust, ".managed-adapters")
            os.makedirs(lease_dir, mode=0o700)
            os.makedirs(state, mode=0o700)
            path = os.path.join(lease_dir, "lab-w9_p2.json")
            lease = _active_lease(RP.M, RP.R_PANE)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(lease, fh)
            os.chmod(path, 0o600)
            entry = {"adapter_pane": TP.ADAPTER,
                     "adapter_terminal_id": "term-helper",
                     "script": "/opt/hao/scripts/pull.py"}
            lock_dir = os.path.join(trust, ".adapter-instance-locks")
            os.makedirs(lock_dir, mode=0o700)
            lock_path = os.path.join(
                lock_dir, hao._adapter_instance_key(RP.M, entry) + ".lock")
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            os.chmod(lock_path, 0o600)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            calls = {"exchange": [], "occupancy": [], "record": []}

            class FakeLedgerObj:
                def seat_busy_controlled(self, *a, **k):
                    return False

                def create_controlled_exclusive(self, *a, **k):
                    calls["record"].append(1)

            class FakeLed:
                def trust_dir(self):
                    return trust

                def state_dir(self):
                    return state

                def Ledger(self):
                    return FakeLedgerObj()

                def acquire_receipt_occupancy(self, *a, **k):
                    calls["occupancy"].append(1)
                    return (True, None)

                def write_origin_locator(self, *a, **k):
                    return None

            fake_pull = types.SimpleNamespace(
                PullError=AL._PullError,
                exchange=lambda *a, **k: calls["exchange"].append(1) or
                {"status": "registered", "target_process": {}})
            orig_load = hao._load_module

            def fake_load(name, filename):
                if name == "hao_ledger":
                    return FakeLed()
                return orig_load(name, filename)
            rec = {"shortid": "c123456789ab", "target_pane": RP.R_PANE,
                   "machine": RP.M, "expires_at": time.time() + 3600,
                   "token": "a" * 32, "caller_grant_id": RP.O_CALLER_GRANT,
                   "target_grant_id": RP.O_TARGET_GRANT,
                   "card_id": "card-c123456789ab", "receipt_ref": "1" * 32,
                   "target_label": RP.TARGET_LABEL,
                   "target_agent_name": "raven", "target_agent_kind": "claude",
                   "target_grant_id": RP.O_TARGET_GRANT,
                   "target_session_digest": "0" * 64,
                   "target_terminal_id": "term-r-target",
                   "target_binding_key": "machine:" + RP.M + "|" + RP.R_PANE,
                   "domain_id": RP.O_DOMAIN_ID, "receipt_version": 2,
                   "target_workspace": "w9", "target_anchor": {}}
            box = {}
            shell_proc = {"known": True, "foreground_pgid": 6900,
                          "shell_pid": 6900, "foreground_pids": [6900]}
            adapter_pane = {"pane_id": TP.ADAPTER,
                            "terminal_id": "term-helper", "label": "",
                            "agent": None, "agent_session": None}

            def worker():
                box["rc"] = hao._dispatch_pull(rec, "prompt", None, False, 5)
            with mock.patch.object(hao, "_load_module",
                                   side_effect=fake_load), \
                    mock.patch.object(hao, "_pull_module",
                                      return_value=fake_pull), \
                    mock.patch.object(hao, "_pull_authorized",
                                      return_value=True), \
                    mock.patch.object(hao, "_pull_reconcile_seat",
                                      return_value=None), \
                    mock.patch.object(hao, "_trust_mutation_lock",
                                      side_effect=lambda: contextlib.nullcontext()), \
                    mock.patch.object(hao, "_adapter_config_ready",
                                      return_value=("ok", {}, entry)), \
                    mock.patch.object(hao, "_adapter_process_info",
                                      return_value=shell_proc), \
                    mock.patch.object(hao, "_adapter_get_pane",
                                      return_value=(adapter_pane, "ok")), \
                    mock.patch.object(hao, "_adapter_check_pane",
                                      return_value=True):
                thread = threading.Thread(target=worker)
                thread.start()
                time.sleep(0.25)
                os.unlink(path)
                time.sleep(0.1)
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)
                thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertIn(box.get("rc"), (6, 8))
            self.assertEqual(calls["exchange"], [])
            self.assertEqual(calls["occupancy"], [])
            self.assertEqual(calls["record"], [])
            self.assertEqual(rec.get("delivery_state"), "registering")


class RemoteReworkGateTests(_ClaimedPullCase):
    def _claimed(self):
        sid = self.ask()
        self.stage(sid)
        rc, out, err = self.f.o_wait(sid, timeout=10)
        self.assertEqual(rc, 0, (rc, out, err))
        self.assertEqual(self.f.o_record(sid)["status"], "consumed")
        return sid

    def _rework_files(self):
        return sorted(str(p) for p in
                      (Path(self.f.o_state) / ".reviews").rglob(
                          "rework-*.json"))

    def _rework(self, sid):
        decision = {
            "checks": [
                {"id": "A1", "state": "failed", "note": "missing rows"},
                {"id": "A2", "state": "verified", "evidence_ref": "net"}],
            "reason": "redo rows",
        }
        calls = []
        orig_snapshot = RP.hao._read_input_snapshot

        def snapshot(*a, **k):
            calls.append(1)
            return orig_snapshot(*a, **k)
        with mock.patch.object(RP.hao, "_read_input_snapshot",
                               side_effect=snapshot), \
                mock.patch.object(sys, "stdin",
                                  io.StringIO(json.dumps(decision))):
            rc, out, err = self.f.run_side(
                "o", ["review", sid, "rework", "--json"])
        return rc, out, err, calls

    def test_removed_pairing_blocks_rework_before_screen_read(self):
        sid = self._claimed()
        before = self._rework_files()
        (Path(self.f.o_domain) / "herdr-pull.json").unlink()
        rc, out, err, calls = self._rework(sid)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(calls, [])
        self.assertEqual(self._rework_files(), before)
        self.assertEqual(self.f.o_record(sid)["status"], "consumed")

    def test_changed_target_session_blocks_rework_before_screen_read(self):
        sid = self._claimed()
        before = self._rework_files()
        for table in ("panes", "agents"):
            obj = self.f.o_world[table][RP.M][RP.R_PANE]
            obj["agent_session"]["value"] = "sess-r-changed"
        self.f.save_worlds()
        rc, out, err, calls = self._rework(sid)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(calls, [])
        self.assertEqual(self._rework_files(), before)
        self.assertEqual(self.f.o_record(sid)["status"], "consumed")


class UpdateAvailableStatusLineTests(unittest.TestCase):
    def setUp(self):
        self.pane_input = RP.hao._load_module("pane_input", "pane_input.py")

    def test_update_available_for_draft_rejected_repeatedly(self):
        text = "❯ \nUpdate available for the draft\n"
        for _ in range(2):
            got = self.pane_input.classify_visible_ansi(text)
            self.assertIs(got.get("safe_to_send"), False, got)
            self.assertIn(got.get("kind"), ("draft", "unknown"), got)

    def test_real_update_status_lines_remain_safe(self):
        for line in ("Update available",
                     "Update available! 1.2.3 → 1.2.4",
                     "Update available! Run: claude update"):
            with self.subTest(line=line):
                got = self.pane_input.classify_visible_ansi(
                    line + "\n❯\n")
                self.assertIs(got.get("safe_to_send"), True, got)


def _round4_lease(machine, target, lease_id, run_id="run-1", state="active",
                  adapter_pane=TP.ADAPTER, terminal="term-helper"):
    now = time.time()
    active = state in ("active", "closing")
    return {
        "version": 1, "run_id": run_id, "lease": lease_id,
        "created_by_grant_id": "grant-1", "caller_pane": "w1:p1",
        "caller_generation": "active", "domain_id": "d" * 32,
        "machine": machine, "target_pane": target,
        "resource_type": "loop_only", "pane_id": adapter_pane,
        "terminal_id": terminal,
        "foreground_pgid": 7000 if active else 6900,
        "loop_pid": 7000 if active else None,
        "remote_domain_id": "e" * 32 if active else "0" * 32,
        "created_at": now, "last_used_at": now, "expires_at": now + 3600,
        "state": state,
    }


class Round4LeaseOwnerTests(AL.AdapterUnitCase):
    B_TARGET = "w9:p3"
    B_TERM = "term-target-b"
    B_SESS = "sess-target-b"

    def setUp(self):
        super().setUp()
        self.b_pane = {
            "pane_id": self.B_TARGET,
            "label": AL._Remote.TARGET_LABEL,
            "agent": "claude", "workspace_id": "w9",
            "terminal_id": self.B_TERM,
            "agent_session": {"agent": "claude", "kind": "id",
                              "source": "herdr:agent",
                              "value": self.B_SESS},
        }
        self.b_agent = {
            "pane_id": self.B_TARGET, "name": "raven", "agent": "claude",
            "agent_status": "idle", "workspace_id": "w9",
            "terminal_id": self.B_TERM,
            "agent_session": {"agent": "claude", "kind": "id",
                              "source": "herdr:agent",
                              "value": self.B_SESS},
        }
        salt = "1" * 64
        key = "machine:lab|" + self.B_TARGET
        digest = AL.hao._trust_digest(
            salt, key, "session.value.id", self.B_SESS)
        self.ledger.bindings_table["bindings"][key] = {
            "grant_id": "c" * 32, "machine": "machine:lab",
            "pane_id": self.B_TARGET, "name": "raven", "role": "analyst",
            "agent_kind": "claude", "anchor_kind": "session",
            "session": {"agent": "claude", "kind": "id",
                        "source": "herdr:agent", "value": digest},
            "terminal": None, "granted_by": "human",
            "granted_at": "2026-12-25T00:00:00Z",
        }

    def _pull(self):
        def eff(machine, target, timeout_s=5):
            if self.remote.state == "running":
                return dict(AL.PING, pending_count=self.remote.pending)
            raise AL._PullError(11, unsent=True)
        return AL._FakePull(probe_effect=eff)

    def _herdr(self, fail_run=False):
        def call(args, machine=None):
            a = list(args)
            if len(a) > 2 and a[:2] == ["pane", "get"] \
                    and a[2] == self.B_TARGET:
                return 0, json.dumps(
                    {"result": {"pane": dict(self.b_pane)}}), ""
            if len(a) > 2 and a[:2] == ["agent", "get"] \
                    and a[2] == self.B_TARGET:
                return 0, json.dumps(
                    {"result": {"agent": dict(self.b_agent)}}), ""
            if fail_run and a[:2] == ["pane", "run"]:
                return 8, "", "herdr unavailable"
            return self.remote(a, machine)
        return call

    def _start(self, target, pull, fail_run=False, lease=None):
        argv = ["adapter", "start", "--machine", "lab",
                "--target", target]
        if lease is not None:
            argv += ["--lease", lease]
        return self._run(argv, pull, stdin=AL._TTY("y\n"),
                         herdr=self._herdr(fail_run=fail_run))

    def _write_lease(self, target, obj):
        d = os.path.join(self.ledger.trust_dir(), ".managed-adapters")
        os.makedirs(d, mode=0o700, exist_ok=True)
        path = os.path.join(d, "lab-" + target.replace(":", "_") + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh)
        os.chmod(path, 0o600)
        return path

    def test_pending_starting_reservation_blocks_second_target_start(self):
        pull = self._pull()
        rc_a, p_a, o_a, e_a = self._start("w9:p2", pull, fail_run=True)
        self.assertEqual(rc_a, 8, (o_a, e_a))
        lease_a = p_a.get("lease")
        self.assertRegex(lease_a or "", r"^[0-9a-f]{16}$")
        self.assertEqual(self._lease_files().__len__(), 1)
        la = json.loads(Path(self._lease_files()[0]).read_text())
        self.assertEqual(la.get("state"), "starting")
        self.assertIsNone(la.get("loop_pid"))
        self.assertEqual(self.remote.launched, [])
        rc_b, p_b, o_b, e_b = self._start(self.B_TARGET, pull)
        self.assertEqual(rc_b, 6, (o_b, e_b))
        self.assertEqual(p_b.get("reason"), "busy")
        self.assertEqual(p_b.get("ownership"), "none")
        self.assertEqual(self.remote.launched, [])
        files = self._lease_files()
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(Path(files[0]).read_text()).get("state"),
                         "starting")

    def test_conflicting_lease_rejects_recovery_and_release_stop(self):
        pull = self._pull()
        rc_a, p_a, o_a, e_a = self._start("w9:p2", pull, fail_run=True)
        self.assertEqual(rc_a, 8, (o_a, e_a))
        lease_a = p_a.get("lease")
        path_a = self._lease_files()[0]
        la_before = Path(path_a).read_bytes()
        lb = _round4_lease("lab", self.B_TARGET, "b" * 16, run_id="run-b",
                           state="active")
        path_b = self._write_lease(self.B_TARGET, lb)
        lb_before = Path(path_b).read_bytes()
        self.remote.state = "running"
        rc_r, p_r, o_r, e_r = self._start("w9:p2", pull, lease=lease_a)
        self.assertEqual(rc_r, 8, (o_r, e_r))
        self.assertEqual(p_r.get("state"), "unknown")
        self.assertNotEqual(p_r.get("ownership"), "created")
        self.assertEqual(Path(path_a).read_bytes(), la_before)
        self.assertEqual(Path(path_b).read_bytes(), lb_before)

        la = json.loads(la_before)
        la.update(_round4_lease("lab", "w9:p2", lease_a, run_id=la["run_id"],
                                state="active"))
        path_a = self._write_lease("w9:p2", la)
        la_active_before = Path(path_a).read_bytes()
        rc_x, p_x, o_x, e_x = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_a], pull, stdin=AL._TTY("y\n"),
            herdr=self._herdr())
        self.assertNotEqual(rc_x, 0, (o_x, e_x))
        self.assertEqual(self.remote.keys, [])
        self.assertEqual(Path(path_a).read_bytes(), la_active_before)
        self.assertEqual(Path(path_b).read_bytes(), lb_before)
        self.assertEqual(len(self._lease_files()), 2)

    def test_active_lease_reverified_borrowed_for_new_target(self):
        pull = self._pull()
        rc_b, p_b, o_b, e_b = self._start(self.B_TARGET, pull)
        self.assertEqual(rc_b, 0, (o_b, e_b))
        self.assertEqual(p_b.get("ownership"), "created")
        launched = len(self.remote.launched)
        files_before = sorted(self._lease_files())
        rc_a, p_a, o_a, e_a = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, herdr=self._herdr())
        self.assertEqual(rc_a, 0, (o_a, e_a))
        self.assertEqual(p_a.get("state"), "active")
        self.assertEqual(p_a.get("ownership"), "borrowed")
        self.assertEqual(len(self.remote.launched), launched)
        self.assertEqual(sorted(self._lease_files()), files_before)

    def test_active_lease_with_dead_loop_blocks_new_start(self):
        pull = self._pull()
        rc_b, p_b, o_b, e_b = self._start(self.B_TARGET, pull)
        self.assertEqual(rc_b, 0, (o_b, e_b))
        self.remote.state = "shell"
        launched = len(self.remote.launched)
        lb_path = self._lease_files()[0]
        lb_before = Path(lb_path).read_bytes()
        rc_a, p_a, o_a, e_a = self._start("w9:p2", pull)
        self.assertEqual(rc_a, 6, (o_a, e_a))
        self.assertEqual(p_a.get("ownership"), "none")
        self.assertEqual(len(self.remote.launched), launched)
        self.assertEqual(self._lease_files(), [lb_path])
        self.assertEqual(Path(lb_path).read_bytes(), lb_before)


if __name__ == "__main__":
    unittest.main()
