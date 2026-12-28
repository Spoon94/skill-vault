"""G3 P1 guards: adapter identity/release, draft gate, trusted suggest."""
import json
import os
import time
import unittest
from unittest import mock

import test_adapter_lifecycle as AL
import test_remote_peer as RP
import test_task_pull as TP
import test_wait_budget as WB


class AdapterIdentityTests(AL.AdapterUnitCase):
    def _probe(self, pull):
        return self._run(
            ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
            pull)

    def test_loop_pid_equal_shell_is_not_active(self):
        self.remote.process_info = lambda *a, **k: {
            "result": {"process_info": {
                "foreground_process_group_id": 7000, "shell_pid": 7000,
                "foreground_processes": [{
                    "pid": 7000, "name": "python3",
                    "argv": ["python3", "/opt/hao-admin/restricted_pull_loop.py"]}]
            }}}
        pull = AL._FakePull(probe_effect=AL.PING)
        rc, payload, out, err = self._probe(pull)
        self.assertEqual(rc, 6, (out, err))
        self.assertNotEqual(payload.get("state"), "active")

    def test_unknown_process_info_is_not_active(self):
        self.remote.process_info = lambda *a, **k: {"result": {}}
        pull = AL._FakePull(probe_effect=AL.PING)
        rc, payload, out, err = self._probe(pull)
        self.assertNotEqual(rc, 0, (out, err))
        self.assertNotEqual(payload.get("state"), "active")

    def test_non_loop_command_shape_is_not_active(self):
        self.remote.process_info = lambda *a, **k: {
            "result": {"process_info": {
                "foreground_process_group_id": 7000, "shell_pid": 6900,
                "foreground_processes": [{
                    "pid": 7000, "name": "python3",
                    "argv": ["python3", "/usr/bin/bash"]}]
            }}}
        pull = AL._FakePull(probe_effect=AL.PING)
        rc, payload, out, err = self._probe(pull)
        self.assertNotEqual(rc, 0, (out, err))
        self.assertNotEqual(payload.get("state"), "active")

    def test_revoked_target_binding_rejects_before_ping(self):
        self.ledger.bindings_table["bindings"] = {}
        pull = AL._FakePull(probe_effect=AL.PING)
        rc, payload, out, err = self._probe(pull)
        self.assertEqual(rc, 11, (out, err))
        self.assertNotEqual(payload.get("state"), "active")
        self.assertEqual(pull.probe_calls, [])

    def test_release_final_proc_failure_sends_no_keys_keeps_lease(self):
        pull = AL._FakePull(probe_effect=AL.AdapterAuthorizationTests._inactive_probe(
            self, self.remote))
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 0, (out, err))
        lease_id = payload["lease"]
        orig = self.remote.process_info
        calls = {"n": 0}

        def proc_info(*a, **k):
            calls["n"] += 1
            if calls["n"] >= 2:
                return {"result": {}}
            return orig(*a, **k)
        self.remote.process_info = proc_info
        rc2, p2, o2, e2 = self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull, stdin=AL._TTY("y\n"))
        self.assertNotEqual(rc2, 0, (o2, e2))
        self.assertEqual(self.remote.keys, [])
        self.assertEqual(len(self._lease_files()), 1)

    def test_start_lease_active_persist_failure_is_not_success(self):
        pull = AL._FakePull(probe_effect=AL.AdapterAuthorizationTests._inactive_probe(
            self, self.remote))
        orig = AL.hao._adapter_write_json

        def write(directory, filename, obj):
            if isinstance(obj, dict) and obj.get("state") == "active":
                raise OSError("disk full")
            return orig(directory, filename, obj)
        with mock.patch.object(AL.hao, "_adapter_write_json", side_effect=write):
            rc, payload, out, err = self._run(
                ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
                pull, stdin=AL._TTY("y\n"))
        self.assertNotEqual(rc, 0, (out, err))
        self.assertFalse(payload.get("ok"), payload)


class AdapterReleasePendingTests(AL.AdapterUnitCase):
    def _start(self):
        pull = AL._FakePull(probe_effect=AL.AdapterAuthorizationTests._inactive_probe(
            self, self.remote))
        rc, payload, out, err = self._run(
            ["adapter", "start", "--machine", "lab", "--target", "w9:p2"],
            pull, stdin=AL._TTY("y\n"))
        self.assertEqual(rc, 0, (out, err))
        return pull, payload["lease"]

    def _release(self, pull, lease_id):
        return self._run(
            ["adapter", "release", "--machine", "lab", "--target", "w9:p2",
             "--lease", lease_id], pull, stdin=AL._TTY("y\n"))

    def test_pending_pull_ack_blocks_release_until_cleared(self):
        pull, lease_id = self._start()
        task_path = os.path.join(self.state, "c123456789ab.json")
        rec = {"status": "consumed", "machine": "lab",
               "shortid": "c123456789ab", "receipt_version": 2,
               "receipt_ref": "1" * 32, "pull_ack": {"receipt_ref": "1" * 32}}
        with open(task_path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
        os.chmod(task_path, 0o600)
        rc, payload, out, err = self._release(pull, lease_id)
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("reason"), "busy")
        self.assertEqual(self.remote.keys, [])
        self.assertEqual(len(self._lease_files()), 1)
        rec.pop("pull_ack")
        with open(task_path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
        os.chmod(task_path, 0o600)
        rc2, p2, o2, e2 = self._release(pull, lease_id)
        self.assertEqual(rc2, 0, (o2, e2))
        self.assertEqual(len(self.remote.keys), 1)
        self.assertEqual(self._lease_files(), [])

    def test_other_directory_locator_pending_blocks_release(self):
        pull, lease_id = self._start()
        other = os.path.join(self.root, "other-tasks")
        default = os.path.join(self.root, "default-tasks")
        os.makedirs(other, mode=0o700)
        os.makedirs(default, mode=0o700)
        with open(os.path.join(other, "c123456789ab.json"), "w", encoding="utf-8") as fh:
            json.dump({"status": "consumed", "machine": "lab",
                       "shortid": "c123456789ab", "receipt_version": 2,
                       "pull_ack": {"receipt_ref": "1" * 32}}, fh)
        os.chmod(os.path.join(other, "c123456789ab.json"), 0o600)
        ptr = os.path.join(default, ".loc-c123456789ab")
        with open(ptr, "w", encoding="utf-8") as fh:
            fh.write("{}")
        os.chmod(ptr, 0o600)
        self.ledger.default_state = default
        self.ledger.locator_targets = {"c123456789ab": other}
        rc, payload, out, err = self._release(pull, lease_id)
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("reason"), "busy")
        self.assertEqual(self.remote.keys, [])
        self.assertEqual(len(self._lease_files()), 1)


class ClosingBarrierTests(unittest.TestCase):
    def test_closing_lease_blocks_new_dispatch_register(self):
        f = RP.RemotePeerCase("runTest")
        f.setUp()
        self.addCleanup(f.tearDown)
        TP.configure(f)
        lease_dir = os.path.join(f.o_domain, ".managed-adapters")
        os.makedirs(lease_dir, mode=0o700, exist_ok=True)
        now = time.time()
        lease = {
            "version": 1, "run_id": "run-1", "lease": "0" * 16,
            "created_by_grant_id": "a" * 32, "caller_pane": "w1:p1",
            "caller_generation": "active", "domain_id": "0" * 31 + "1",
            "machine": RP.M, "target_pane": RP.R_PANE,
            "resource_type": "loop_only", "pane_id": TP.ADAPTER,
            "terminal_id": "term-helper", "foreground_pgid": 7000,
            "loop_pid": 7000, "remote_domain_id": "0" * 31 + "2",
            "created_at": now, "last_used_at": now,
            "expires_at": now + 3600, "state": "closing",
        }
        path = os.path.join(lease_dir, "lab-id-w9_p2.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(lease, fh)
        os.chmod(path, 0o600)
        spec = {"objective": "x", "constraints": ["Read only"],
                "scope": "A", "deliverables": ["D"],
                "acceptance": ["A"]}
        proc = TP.invoke(
            f, "o", ["ask", RP.R_PANE, "--task", "--machine", RP.M, "--json"],
            json.dumps(spec).encode())
        self.assertEqual(proc.returncode, 6, (proc.stdout, proc.stderr))
        log = os.path.join(f.o_log)
        self.assertFalse(os.path.exists(log) and open(log).read().strip())


class InputAndSuggestGuardTests(unittest.TestCase):
    def test_draft_like_shortcut_status_lines_are_not_empty(self):
        mod = AL.hao._load_module("pane_input", "pane_input.py")
        for text in ("❯ \nDRAFT ? for shortcuts\n",
                     "❯ \nSome warning: shortcut ? for shortcuts help\n"):
            with self.subTest(text=text):
                got = mod.classify_visible_ansi(text)
                self.assertIs(got["safe_to_send"], False, got)
                self.assertIn(got["kind"], ("draft", "unknown"))
                self.assertEqual(mod.classify_visible_ansi(text), got)
        real = ("⏵⏵ bypass permissions on (shift+tab to cycle)\n"
                "project-repo | main | cc\n❯\n")
        got = mod.classify_visible_ansi(real)
        self.assertIs(got["safe_to_send"], True, got)
        self.assertEqual(got["kind"], "empty")

    def test_binding_gate_rejects_before_snapshot_read(self):
        calls = []
        pane_obj = {"pane_id": "w2:p9",
                    "label": "hao-raven-analyst-#trusted",
                    "workspace_id": "w2"}
        agent_obj = {"pane_id": "w2:p9", "name": "raven",
                     "agent_status": "idle", "workspace_id": "w2"}
        with mock.patch.object(
                AL.hao, "_verify_trust_binding_record",
                return_value=("changed", None)), \
                mock.patch.object(
                    AL.hao, "_read_input_snapshot",
                    side_effect=lambda *a, **k: calls.append(1) or (
                        0, "❯ \nDRAFT\n")):
            ok, rc, _msg = AL.hao._check_dispatch_input(
                "w2:p9", pane_obj=pane_obj,
                label="hao-raven-analyst-#trusted", agent_obj=agent_obj)
        self.assertFalse(ok)
        self.assertEqual(rc, 11)
        self.assertEqual(calls, [])

    def test_require_trusted_suggest_filters_inactive_binding(self):
        agents = [
            {"pane_id": "w1:p1", "name": "ruth", "agent_status": "idle"},
            {"pane_id": "w1:p2", "name": "reed", "agent_status": "idle"},
            {"pane_id": "w1:p3", "name": "hawk", "agent_status": "idle"},
            {"pane_id": "w1:p4", "name": "wise", "agent_status": "idle"},
        ]
        panes = [
            {"pane_id": "w1:p1", "label": "hao-ruth-copywriter-#trusted"},
            {"pane_id": "w1:p2", "label": "hao-reed-copywriter-#trusted"},
            {"pane_id": "w1:p3", "label": "hao-hawk-reviewer-#trusted"},
            {"pane_id": "w1:p4", "label": "hao-wise-auditor-#trusted"},
        ]
        herdr_calls = []

        def fake_herdr(args, machine=None):
            a = list(args)
            herdr_calls.append(a)
            if a[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": agents}}), ""
            if a[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {"panes": panes}}), ""
            if a[:3] == ["machine", "list", "--json"]:
                return 0, json.dumps({"result": {"machines": [
                    {"id": "lab", "label": "lab", "enabled": True}]}}), ""
            return 0, "{}", ""

        statuses = {"w1:p1": "active", "w1:p2": "revoked",
                    "w1:p3": "active", "w1:p4": "changed"}
        with mock.patch.object(AL.hao, "run_herdr", side_effect=fake_herdr), \
                mock.patch.object(
                    AL.hao, "_status_binding_fields",
                    side_effect=lambda pane, *a: {
                        "binding": statuses.get(pane, "invalid")}):
            out = AL.hao.cmd_suggest(
                "撰写活动文案", True, require_trusted=True, machine="lab")
        reuse = {r["pane_id"] for r in out.get("reuse_candidates", [])}
        review = {r["pane_id"] for r in out.get("review_recommendation", {}).get("candidates", [])}
        self.assertEqual(reuse, {"w1:p1"})
        self.assertEqual(review, {"w1:p3"})
        self.assertFalse(any(a[:1] and a[0] in ("name", "rename")
                             for a in herdr_calls))


if __name__ == "__main__":
    unittest.main()
