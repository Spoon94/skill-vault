"""G3FIX-D2 round-2 P1 guards: draft gate fail-closed/order and claim deadline."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import time
import unittest
from unittest import mock

import test_input_dispatch_guard as IG
import test_remote_peer as RP
import test_wait_budget as WB


class DraftStatusLineTests(IG.InputGuardCase):
    def _blank_input(self, text):
        rc, payload, out, err, reads = self._ask([text])
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("error"), "input_not_empty")
        self.assertGreaterEqual(len(reads), 1)
        self._assert_no_side_effect_send(out, err)
        self.assertEqual(self._running_records(), [])

    def test_draft_pipe_esc_cancel_rejected_repeatedly(self):
        text = "❯ \nDRAFT | esc to cancel\n"
        self._blank_input(text)
        self._blank_input(text)

    def test_draft_shortcuts_line_still_rejected(self):
        self._blank_input("❯ \nDRAFT ? for shortcuts\n")

    def test_real_status_and_codex_placeholder_remain_safe(self):
        for text in (
                "⏵⏵ bypass permissions on (shift+tab to cycle)\n"
                "· esc to interrupt\n❯\n",
                "project-repo | main | cc\n❯\n",
                IG.PLACEHOLDER):
            with self.subTest(text=text[:24]):
                got = IG.pane_input.classify_visible_ansi(text)
                self.assertIs(got["safe_to_send"], True, got)


class BindingGateFailClosedTests(unittest.TestCase):
    def _call(self, verify_effect, agent_obj=True):
        pane_obj = {"pane_id": "w2:p9", "workspace_id": "w2"}
        agent = {"pane_id": "w2:p9", "name": "raven",
                 "agent_status": "idle", "workspace_id": "w2"}
        calls = []
        with mock.patch.object(
                IG.hao, "_verify_trust_binding_record",
                side_effect=verify_effect), \
                mock.patch.object(
                    IG.hao, "_read_input_snapshot",
                    side_effect=lambda *a, **k: calls.append(1) or (
                        0, IG.DRAFT)):
            ok, rc, _msg = IG.hao._check_dispatch_input(
                "w2:p9", pane_obj=pane_obj,
                label="hao-raven-analyst-#trusted",
                agent_obj=agent if agent_obj else None)
        return ok, rc, calls

    def test_verify_exception_and_bad_results_reject_zero_read(self):
        for effect in (
                RuntimeError("boom"),
                lambda *a, **k: None,
                lambda *a, **k: {},
                lambda *a, **k: ("changed", None),
                lambda *a, **k: ("invalid", None)):
            with self.subTest(effect=effect):
                ok, rc, calls = self._call(effect)
                self.assertFalse(ok)
                self.assertNotEqual(rc, 0)
                self.assertEqual(calls, [])

    def test_missing_metadata_rejects_zero_read(self):
        ok, rc, calls = self._call(
            lambda *a, **k: ("active", {}), agent_obj=False)
        self.assertFalse(ok)
        self.assertNotEqual(rc, 0)
        self.assertEqual(calls, [])

    def test_unpaired_remote_controlled_ask_zero_screen_read(self):
        calls = []
        fake_pull = mock.Mock()
        fake_pull.preflight.side_effect = RuntimeError("no pair")
        ledger = mock.Mock()
        ledger.trust_dir.return_value = "/tmp"
        hao = IG.hao
        orig_load = hao._load_module

        def fake_load(name, filename):
            if name == "hao_ledger":
                return ledger
            return orig_load(name, filename)

        with mock.patch.object(hao, "_boundary_mode_state",
                               return_value=("default", None)), \
                mock.patch.object(hao, "_resolve_canonical_machine_context",
                                  return_value=("lab", None, [])), \
                mock.patch.object(hao, "_pull_module", return_value=fake_pull), \
                mock.patch.object(hao, "_load_module", side_effect=fake_load), \
                mock.patch.object(hao, "_read_input_snapshot",
                                  side_effect=lambda *a, **k: calls.append(1) or (
                                      0, IG.DRAFT)):
            plan = hao._load_module("dispatch_plan", "dispatch_plan.py")
            req, card = plan.bundle_ask_params(
                target="w1:p2", text="task", machine="lab",
                wait=False, timeout=5, max_lines=40,
                task_spec={"objective": "x"})
            resolved = plan.ResolvedDispatch(
                pane="w1:p2", label="hao-raven-analyst-#trusted",
                workspace=None, role="analyst", tier="mid",
                caller={"kind": "trusted_coordinator",
                        "binding": "active", "pane": "w1:p1",
                        "grant_id": "a" * 32},
                route_class="trusted_to_trusted_free")
            rc = hao._dispatch_remote_trusted_peer(req, card, resolved)
        self.assertEqual(rc, 11)
        self.assertEqual(calls, [])
        self.assertEqual(hao._POLICY_ERROR.get("error_code"),
                         "E_CHANNEL_DENIED")


class ClaimLockDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.wb = WB.WaitBudgetCase("runTest")
        self.wb.setUp()
        self.addCleanup(self.wb.doCleanups)

    def _done_task(self):
        sid_a, _sid_b = self.wb.imported_then_running()
        self.assertEqual(self.wb.record(sid_a)["status"], "done")
        return sid_a

    def test_trust_lock_past_deadline_returns4_unconsumed_then_recovers(self):
        sid = self._done_task()
        started = time.monotonic()
        with RP.hao._trust_flock_lock():
            result = self.wb.wait(sid, 2, expected=4)
        elapsed = time.monotonic() - started
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.wb.record(sid)["status"], "done")
        self.assertLess(elapsed, 6.0)
        recovered = self.wb.wait(sid, 10)
        self.assertEqual(recovered.get("summary"), "B -1, net -1")

    def test_record_lock_past_deadline_returns4_unconsumed_then_recovers(self):
        sid = self._done_task()
        lock_path = self.wb.f.o_record_path(sid) + ".lock"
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


if __name__ == "__main__":
    unittest.main()
