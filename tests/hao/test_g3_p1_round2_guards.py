"""G3FIX-D1 round-2 P1 guards: strict loop proof and instance closing lock."""
import contextlib
import json
import os
import tempfile
import time
import unittest
from unittest import mock

import test_adapter_lifecycle as AL
import test_remote_peer as RP
import test_task_pull as TP


def _lease_obj(machine, target, adapter_pane=TP.ADAPTER,
               terminal="term-helper", state="closing"):
    now = time.time()
    return {
        "version": 1, "run_id": "run-1", "lease": "0" * 16,
        "created_by_grant_id": "a" * 32, "caller_pane": "w1:p1",
        "caller_generation": "active", "domain_id": "0" * 31 + "1",
        "machine": machine, "target_pane": target,
        "resource_type": "loop_only", "pane_id": adapter_pane,
        "terminal_id": terminal, "foreground_pgid": 7000,
        "loop_pid": 7000, "remote_domain_id": "0" * 31 + "2",
        "created_at": now, "last_used_at": now, "expires_at": now + 3600,
        "state": state,
    }


class Round2ProbeTests(AL.AdapterUnitCase):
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

    def _start_lease(self):
        pull = self._start_pull()
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 0, (out, err))
        return pull, payload["lease"]

    def test_first_valid_last_empty_not_active(self):
        self.remote.state = "running"
        orig = self.remote.process_info
        calls = {"n": 0}

        def proc(*a, **k):
            calls["n"] += 1
            if calls["n"] >= 2:
                return {"result": {}}
            return orig(*a, **k)
        self.remote.process_info = proc
        pull = AL._FakePull(probe_effect=AL.PING)
        rc, payload, out, err = self._probe(pull)
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(payload.get("state"), "unknown")

    def test_start_post_launch_only_shell_not_success(self):
        orig = self.remote.process_info
        shell_payload = {"result": {"process_info": {
            "foreground_process_group_id": 6900, "shell_pid": 6900,
            "foreground_processes": [{"pid": 6900, "name": "bash"}]}}}

        def proc(*a, **k):
            if self.remote.state == "running":
                return shell_payload
            return orig(*a, **k)
        self.remote.process_info = proc
        pull = self._start_pull()
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 8, (out, err))
        self.assertNotEqual(payload.get("state"), "active")
        self.assertNotEqual(payload.get("ownership"), "created")
        lease_files = self._lease_files()
        self.assertTrue(lease_files)
        lease = json.loads(open(lease_files[0], encoding="utf-8").read())
        self.assertNotEqual(lease.get("state"), "active")

    def test_same_pid_changed_domain_rejected_and_preserved(self):
        pull, lease_id = self._start_lease()
        lease_path = self._lease_files()[0]
        before = json.loads(open(lease_path, encoding="utf-8").read())
        self.assertEqual(before.get("remote_domain_id"), "e" * 32)
        pull.probe_effect = dict(AL.PING, domain_id="f" * 32)
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull)
        self.assertEqual(rc, 11, (out, err))
        after = json.loads(open(lease_path, encoding="utf-8").read())
        self.assertEqual(after.get("remote_domain_id"), "e" * 32)
        rc2, p2, o2, e2 = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc2, 11, (o2, e2))
        self.assertEqual(self.remote.keys, [])
        still = json.loads(open(lease_path, encoding="utf-8").read())
        self.assertEqual(still.get("remote_domain_id"), "e" * 32)
        self.assertNotEqual(still.get("state"), "closing")

    def test_launcher_requires_fixed_argv_position(self):
        self.remote.process_info = lambda *a, **k: {
            "result": {"process_info": {
                "foreground_process_group_id": 7000, "shell_pid": 6900,
                "foreground_processes": [{
                    "pid": 7000, "name": "python3",
                    "argv": ["python3", "/usr/bin/bash",
                             "/opt/hao-admin/restricted_pull_loop.py",
                             "w9:p8"]}]}}}
        pull = AL._FakePull(probe_effect=AL.PING)
        rc, payload, out, err = self._probe(pull)
        self.assertNotEqual(rc, 0, (out, err))
        self.assertNotEqual(payload.get("state"), "active")


class Round2ReleaseTests(AL.AdapterUnitCase):
    def _start_lease(self):
        def eff(machine, target, timeout_s=5):
            if self.remote.state == "running":
                return dict(AL.PING, pending_count=self.remote.pending)
            raise AL._PullError(11, unsent=True)
        pull = AL._FakePull(probe_effect=eff)
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 0, (out, err))
        return pull, payload["lease"]

    def test_start_closing_lease_rejects_without_reactivate(self):
        pull, lease_id = self._start_lease()
        path = self._lease_files()[0]
        lease = json.loads(open(path, encoding="utf-8").read())
        lease["state"] = "closing"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(lease, fh)
        os.chmod(path, 0o600)
        pull.probe_effect = AL.PING
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull)
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("reason"), "busy")
        after = json.loads(open(path, encoding="utf-8").read())
        self.assertEqual(after.get("state"), "closing")
        self.assertEqual(len(self.remote.launched), 1)

    def test_probe_unknown_keeps_lease(self):
        pull, lease_id = self._start_lease()
        path = self._lease_files()[0]
        before = open(path, "rb").read()
        pull.probe_effect = AL._PullError(8, unsent=True)
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull)
        self.assertEqual(rc, 8, (out, err))
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(open(path, "rb").read(), before)

    def test_missing_locator_dir_blocks_release(self):
        pull, lease_id = self._start_lease()
        default = os.path.join(self.root, "default-tasks")
        os.makedirs(default, mode=0o700)
        ptr = os.path.join(default, ".loc-c123456789ab")
        with open(ptr, "w", encoding="utf-8") as fh:
            fh.write("{}")
        os.chmod(ptr, 0o600)
        self.ledger.default_state = default
        self.ledger.locator_targets = {
            "c123456789ab": os.path.join(self.root, "missing-dir")}
        rc, payload, out, err = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("reason"), "busy")
        self.assertEqual(self.remote.keys, [])
        self.assertTrue(self._lease_files())


class Round2DispatchTests(unittest.TestCase):
    def test_cross_target_closing_blocks_dispatch(self):
        f = RP.RemotePeerCase("runTest")
        f.setUp()
        self.addCleanup(f.tearDown)
        TP.configure(f)
        lease_dir = os.path.join(f.o_domain, ".managed-adapters")
        os.makedirs(lease_dir, mode=0o700, exist_ok=True)
        path = os.path.join(lease_dir, "lab-id-w9_p99.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(_lease_obj(RP.M, "w9:p99"), fh)
        os.chmod(path, 0o600)
        spec = {"objective": "x", "constraints": ["Read only"],
                "scope": "A", "deliverables": ["D"], "acceptance": ["A"]}
        proc = TP.invoke(
            f, "o", ["ask", RP.R_PANE, "--task", "--machine", RP.M, "--json"],
            json.dumps(spec).encode())
        self.assertEqual(proc.returncode, 6, (proc.stdout, proc.stderr))

    def test_interleaved_closing_recheck_blocks_before_occupancy(self):
        hao = AL.hao
        with tempfile.TemporaryDirectory() as td:
            trust = os.path.join(td, "trust")
            state = os.path.join(td, "state")
            lease_dir = os.path.join(trust, ".managed-adapters")
            os.makedirs(lease_dir, mode=0o700)
            os.makedirs(state, mode=0o700)
            path = os.path.join(lease_dir, "lab-w9_p2.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(_lease_obj("lab", "w9:p2", state="active"), fh)
            os.chmod(path, 0o600)
            entry = {"adapter_pane": "w9:p8",
                     "adapter_terminal_id": "term-helper"}
            events = []

            class FakeLedgerObj:
                def seat_busy_controlled(self, *a, **k):
                    events.append("busy")
                    return False

            class FakeLed:
                def trust_dir(self):
                    return trust

                def state_dir(self):
                    return state

                def Ledger(self):
                    return FakeLedgerObj()

            orig_load = hao._load_module

            def fake_load(name, filename):
                if name == "hao_ledger":
                    return FakeLed()
                return orig_load(name, filename)

            rec = {"shortid": "c123456789ab", "target_pane": "w9:p2",
                   "machine": "lab", "expires_at": time.time() + 3600}

            def hook(led, machine, pane):
                events.append("reconcile")
                obj = json.loads(open(path, encoding="utf-8").read())
                obj["state"] = "closing"
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(obj, fh)
                os.chmod(path, 0o600)
                return None
            with mock.patch.object(hao, "_load_module", side_effect=fake_load), \
                    mock.patch.object(hao, "_pull_module",
                                      return_value=object()), \
                    mock.patch.object(hao, "_pull_authorized",
                                      return_value=True), \
                    mock.patch.object(hao, "_pull_reconcile_seat", side_effect=hook), \
                    mock.patch.object(hao, "_trust_mutation_lock",
                                      side_effect=lambda: contextlib.nullcontext()), \
                    mock.patch.object(hao, "_adapter_config_ready",
                                      return_value=("ok", {}, entry)):
                rc = hao._dispatch_pull(rec, "prompt", None, False, 5)
            self.assertEqual(rc, 6)
            self.assertEqual(events, ["reconcile"])
            self.assertEqual(rec.get("delivery_state"), "registering")


if __name__ == "__main__":
    unittest.main()
