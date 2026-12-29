"""Wait budget exhaustion must report timeout and preserve the original task."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import test_remote_peer as RP
import test_task_pull as pull


class WaitBudgetCase(unittest.TestCase):
    def setUp(self):
        self.spec = {
            "objective": "Reconcile synthetic rows",
            "constraints": ["Read only"],
            "scope": "A(1,1) B(2,1)",
            "deliverables": ["Differences"],
            "acceptance": ["All rows checked", "Net verified"],
        }
        self._reset_world()

    def _reset_world(self):
        self.f = RP.RemotePeerCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        pull.configure(self.f)

    def call(self, side, args, data=b"", expected=0):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        proc = pull.invoke(self.f, side, [*args, "--json"], data)
        self.assertEqual(proc.returncode, expected,
                         (args, proc.stdout, proc.stderr))
        lines = [ln for ln in proc.stdout.decode("utf-8").splitlines()
                 if ln.strip()]
        return json.loads(lines[-1]) if lines else {}

    def ask(self, expected=0):
        return self.call("o", ["ask", RP.R_PANE, "--task", "--machine", RP.M],
                         self.spec, expected=expected)

    def wait(self, sid, timeout, expected=0):
        return self.call(
            "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                  "--timeout", str(timeout)], b"", expected=expected)

    def wait_long_outer(self, sid, timeout, expected=0):
        root = Path(self.f.tmp.name)
        home = str(root / "o-home")
        env = dict(HOME=home, TMPDIR=home, XDG_STATE_HOME=home,
                   PATH=str(root / "empty-bin"), PYTHONUTF8="1")
        proc = subprocess.run(
            [sys.executable, "-B", "-c", pull.ENTRY, str(root), "o",
             "wait", RP.R_PANE, sid, "--machine", RP.M,
             "--timeout", str(timeout), "--json"],
            cwd=RP.HERE, env=env, input=b"", capture_output=True,
            timeout=timeout + 10)
        self.assertEqual(proc.returncode, expected,
                         (proc.stdout, proc.stderr))
        lines = [ln for ln in proc.stdout.decode("utf-8").splitlines()
                 if ln.strip()]
        return json.loads(lines[-1]) if lines else {}

    def wait_default_timeout(self, sid, expected=8):
        proc = pull.invoke(
            self.f, "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                          "--json"], b"")
        self.assertEqual(proc.returncode, expected,
                         (proc.stdout, proc.stderr))
        lines = [ln for ln in proc.stdout.decode("utf-8").splitlines()
                 if ln.strip()]
        return json.loads(lines[-1]) if lines else {}

    def stage(self, sid, summary=b"B -1, net -1"):
        return self.call(
            "r", ["done", sid, "--summary-stdin", "--share-result"], summary)

    def set_slow(self, op, delay, once=False, nth=None):
        entry = {"op": op, "delay": delay}
        if once:
            entry["once"] = True
        if nth is not None:
            entry["nth"] = nth
        self.f.o_world["slow"] = entry
        self.f.save_worlds()

    def prompt_count(self):
        log = Path(self.f.o_log)
        if not log.exists():
            return 0
        return len(log.read_text(encoding="utf-8").splitlines())

    def record(self, sid):
        return self.f.o_record(sid)

    def bytes_of(self, sid):
        return (Path(self.f.o_record_path(sid)).read_bytes(),
                Path(self.f.r_registry_path(sid)).read_bytes())

    def trace_on(self):
        self.f.o_world["trace_times"] = True
        self.f.o_world["trace_ops"] = True
        self.f.save_worlds()
        self.events_path().unlink(missing_ok=True)

    def event_lines(self):
        path = self.events_path()
        if not path.exists():
            return []
        return path.read_text(encoding="utf-8").splitlines()

    def ops(self, lines=None):
        lines = self.event_lines() if lines is None else lines
        return [line.split()[2] for line in lines
                if line.startswith("o op ")]

    def run_times(self, lines=None):
        lines = self.event_lines() if lines is None else lines
        return [float(line.split()[2]) for line in lines
                if line.startswith("o run ")]

    def wait_for_event_time(self, prefix, timeout=5.0):
        end = time.clock_gettime(time.CLOCK_MONOTONIC) + timeout
        while time.clock_gettime(time.CLOCK_MONOTONIC) < end:
            for line in self.event_lines():
                if line.startswith(prefix):
                    return float(line.split()[-1])
            time.sleep(0.01)
        self.fail(f"missing event {prefix!r}: {self.event_lines()}")

    def remote_status(self, sid):
        return json.loads(Path(self.f.r_registry_path(sid)).read_text(
            encoding="utf-8"))["status"]

    def imported_then_running(self):
        sid_a = self.ask()["shortid"]
        self.assertEqual(self.stage(sid_a)["status"], "ready")
        sid_b = self.ask()["shortid"]
        self.assertEqual(self.record(sid_a)["status"], "done")
        self.assertEqual(self.record(sid_b)["status"], "running")
        return sid_a, sid_b

    def start_wait_thread(self, sid, timeout):
        box = {}

        def run():
            box["proc"] = pull.invoke(
                self.f, "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                              "--timeout", str(timeout), "--json"], b"")

        thread = threading.Thread(target=run)
        thread.start()
        return thread, box

    def check_budget_timeout(self, op):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.set_slow(op, 2.3)
        result = self.wait(sid, 2, expected=4)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.prompt_count(), 1)
        return sid

    def test_t1_metadata_delay_exhausts_wait_budget(self):
        self.check_budget_timeout("metadata")

    def test_t2_layout_delay_exhausts_wait_budget(self):
        self.check_budget_timeout("layout")

    def test_t3_readback_delay_exhausts_wait_budget(self):
        self.check_budget_timeout("readback")

    def test_t4_recovery_single_claim_and_seat_kept_after_budget(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.set_slow("metadata", 2.3)
        self.wait(sid, 2, expected=4)
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.prompt_count(), 1)
        self.ask(expected=6)
        self.assertEqual(self.prompt_count(), 1)
        self.assertEqual(len(self.f.o_task_files()), 1)

        self.f.o_world.pop("slow", None)
        self.f.save_worlds()
        self.assertEqual(self.stage(sid)["status"], "ready")
        result = self.wait(sid, 10)
        self.assertEqual(result["summary"], "B -1, net -1")
        again = self.wait(sid, 10, expected=3)
        self.assertNotIn("summary", json.dumps(again))
        self.assertEqual(self.record(sid)["status"], "consumed")
        self.assertEqual(self.prompt_count(), 1)

    def test_t5_single_probe_budget_recovers_without_early_timeout(self):
        sid = self.ask()["shortid"]
        self.set_slow("metadata", 5.5, once=True)
        box = {}
        start = time.monotonic()

        def run_wait():
            box["proc"] = pull.invoke(
                self.f, "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                              "--timeout", "12", "--json"], b"")

        waiter = threading.Thread(target=run_wait)
        waiter.start()
        time.sleep(5.2)
        self.assertEqual(self.stage(sid)["status"], "ready")
        waiter.join(20)
        self.assertFalse(waiter.is_alive())
        proc = box["proc"]
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
        elapsed = time.monotonic() - start
        self.assertGreaterEqual(elapsed, 4.5)
        result = json.loads(
            [ln for ln in proc.stdout.decode("utf-8").splitlines()
             if ln.strip()][-1])
        self.assertEqual(result["summary"], "B -1, net -1")
        self.assertEqual(self.record(sid)["status"], "consumed")
        self.assertEqual(self.prompt_count(), 1)

    def test_t6_real_adapter_rejection_is_still_11(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.f.o_world["panes"][RP.M][pull.ADAPTER]["terminal_id"] = "changed"
        self.f.save_worlds()
        result = self.wait(sid, 2, expected=11)
        text = json.dumps(result)
        self.assertIn("E_CHANNEL_DENIED", text)
        self.assertNotIn("summary", text)
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.prompt_count(), 1)

    def test_t7_lost_register_response_is_still_8(self):
        self.f.o_world["fault"] = "lost"
        self.f.save_worlds()
        result = self.ask(expected=8)
        self.assertEqual(result.get("status"), "registration_unverified")
        files = self.f.o_task_files()
        self.assertEqual(len(files), 1)
        sid = files[0][:-5]
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.prompt_count(), 0)
        remote_files = [name for name in self.f.r_files()
                        if name.endswith(".json")]
        self.assertEqual(len(remote_files), 1)


    def occupancy(self):
        base = Path(self.f.o_domain) / "receipt-occupancy"
        if not base.is_dir():
            return []
        return [json.loads(p.read_text(encoding="utf-8")).get("sid")
                for p in sorted(base.glob("occ-*.json"))]

    def events_path(self):
        return Path(self.f.tmp.name) / "events"

    def test_t8_ask_metadata_timeout_is_8_and_releases_seat(self):
        self.set_slow("metadata", 5.5)
        result = self.ask(expected=8)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.prompt_count(), 0)
        records = [json.loads(Path(self.f.o_state, name).read_text(
            encoding="utf-8")) for name in self.f.o_task_files()]
        self.assertTrue(all(rec.get("status") != "running"
                            for rec in records))
        self.assertEqual(self.occupancy(), [])
        locators = Path(self.f.o_domain) / "receipt-origins"
        self.assertEqual(list(locators.glob("*.json")), [])
        self.f.o_world.pop("slow", None)
        self.f.save_worlds()
        result = self.ask()
        self.assertIn("shortid", result)
        self.assertEqual(self.prompt_count(), 1)

    def test_t9_cancel_metadata_timeout_is_8_and_keeps_task(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.set_slow("metadata", 5.5)
        result = self.call("o", ["cancel", sid], b"", expected=8)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.prompt_count(), 1)

    def test_t10_hung_status_readback_bounded_returns_8_then_recovers(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.f.o_world["hang_readback"] = True
        self.f.o_world["trace_times"] = True
        self.f.save_worlds()
        events = self.events_path()
        events.unlink(missing_ok=True)
        result = self.wait_long_outer(sid, 25, expected=8)
        returned = time.clock_gettime(time.CLOCK_MONOTONIC)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        lines = events.read_text(encoding="utf-8").splitlines()
        runs = [float(line.split()[2]) for line in lines
                if line.startswith("o run ")]
        self.assertEqual(len(runs), 3, lines)
        self.assertGreaterEqual(runs[1] - runs[0], 5.25, runs)
        self.assertGreaterEqual(runs[2] - runs[1], 5.75, runs)
        self.assertGreaterEqual(returned - runs[2], 4.75, runs)
        self.assertLess(returned - runs[2], 6.5, runs)
        self.f.o_world.pop("hang_readback", None)
        self.f.o_world.pop("trace_times", None)
        self.f.save_worlds()
        self.assertEqual(self.stage(sid)["status"], "ready")
        result = self.wait(sid, 10)
        self.assertEqual(result["summary"], "B -1, net -1")
        self.assertEqual(self.record(sid)["status"], "consumed")

    def test_t14_readback_after_request_deadline_is_wait_budget(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.set_slow("readback", 4.0, once=True)
        result = self.wait(sid, 2, expected=4)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        self.f.o_world.pop("slow", None)
        self.f.save_worlds()
        self.assertEqual(self.stage(sid)["status"], "ready")
        result = self.wait(sid, 10)
        self.assertEqual(result["summary"], "B -1, net -1")
        self.assertEqual(self.record(sid)["status"], "consumed")
        self.assertEqual(self.prompt_count(), 1)

    def test_w5_no_timeout_hang_returns_8_after_three_probes_then_recovers(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.f.o_world["hang_readback"] = True
        self.f.o_world["trace_times"] = True
        self.f.save_worlds()
        events = self.events_path()
        events.unlink(missing_ok=True)
        result = self.wait_default_timeout(sid, expected=8)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        lines = events.read_text(encoding="utf-8").splitlines()
        runs = [line for line in lines if line.startswith("o run ")]
        self.assertEqual(len(runs), 3, lines)
        self.f.o_world.pop("hang_readback", None)
        self.f.o_world.pop("trace_times", None)
        self.f.save_worlds()
        self.assertEqual(self.stage(sid)["status"], "ready")
        result = self.wait(sid, 10)
        self.assertEqual(result["summary"], "B -1, net -1")
        self.assertEqual(self.record(sid)["status"], "consumed")
        self.assertEqual(self.prompt_count(), 1)

    def test_t11_readonly_transport_lock_wait_timeout_is_4_no_pane_run(self):
        sid = self.ask()["shortid"]
        events = self.events_path()
        events.unlink(missing_ok=True)
        lock_path = Path(self.f.o_domain) / ".pull-transport.json.lock"
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        os.chmod(lock_path, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            result = self.wait(sid, 2, expected=4)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertNotIn("summary", json.dumps(result))
        lines = events.read_text(encoding="utf-8").splitlines()             if events.exists() else []
        self.assertEqual([line for line in lines if line == "o run"], [])

    def test_t12_duplicate_frame_after_deadline_is_8(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.f.o_world["fault"] = "duplicate"
        self.set_slow("readback", 2.3)
        result = self.wait(sid, 2, expected=8)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")

    def test_t13_min_probe_budget_and_fractional_wait(self):
        sid = self.ask()["shortid"]
        self.f.o_world["trace_times"] = True
        self.f.save_worlds()
        events = self.events_path()
        events.unlink(missing_ok=True)
        proc = pull.invoke(
            self.f, "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                          "--timeout", "3", "--json"], b"")
        returned = time.clock_gettime(time.CLOCK_MONOTONIC)
        self.assertEqual(proc.returncode, 4, (proc.stdout, proc.stderr))
        lines = events.read_text(encoding="utf-8").splitlines()
        self.assertTrue(any(line.startswith("o main-start ")
                            for line in lines), lines)
        runs = [float(line.split()[2]) for line in lines
                if line.startswith("o run ")]
        self.assertTrue(runs, lines)
        self.assertGreaterEqual(returned - runs[-1], 0.8,
                                (returned, runs, lines))
        seen = []

        def fake_exchange(ctx, machine, op, rec, timeout_s=None,
                          require_anchor=False):
            seen.append((op, timeout_s))
            return {"status": "registered"}

        real_pull = RP.hao._pull_module()
        fake_pull = SimpleNamespace(
            exchange=fake_exchange, PullError=real_pull.PullError)
        state = {"budget_count": 0, "probed": False}
        deadline = time.time() + 0.8
        with mock.patch.object(RP.hao, "_pull_module",
                               return_value=fake_pull), \
                mock.patch.object(RP.hao, "_pull_authorized",
                                  return_value=True), \
                mock.patch.object(RP.hao, "_pull_target_anchor_ok",
                                  return_value=True):
            outcome = RP.hao._pull_import_probe(
                {"delivery": "sent", "machine": RP.M}, deadline, state)
        self.assertEqual(outcome, ("pending", None, None))
        self.assertEqual([op for op, _ in seen], ["status"])
        self.assertGreater(seen[0][1], 0.0)
        self.assertLessEqual(seen[0][1], 0.8)


    def _run_t15(self, timeout):
        sid_a, sid_b = self.imported_then_running()
        self.assertEqual(self.remote_status(sid_a), "ready")
        self.trace_on()
        self.set_slow("readback", 5.35, once=True)
        result = self.wait(sid_a, timeout)
        self.assertEqual(result.get("summary"), "B -1, net -1")
        self.assertEqual(self.record(sid_a)["status"], "consumed")
        self.assertEqual(self.remote_status(sid_a), "acked")
        lines = self.event_lines()
        ops = self.ops(lines)
        self.assertGreaterEqual(ops.count("fetch"), 2, ops)
        self.assertEqual(self.record(sid_b)["status"], "running")
        self.assertEqual(self.remote_status(sid_b), "registered")
        self.assertEqual(self.prompt_count(), 2)
        again = self.wait(sid_a, 5, expected=3)
        self.assertNotIn("summary", json.dumps(again))
        self.assertEqual(self.prompt_count(), 2)

    def test_t15_slow_final_verify_once_recovers(self):
        self._run_t15(12)

    def test_t15_slow_final_verify_once_recovers_no_timeout(self):
        self._run_t15(0)

    def test_t16_hung_final_verify_returns_8_after_three_requests_then_recovers(self):
        sid_a, sid_b = self.imported_then_running()
        self.assertEqual(self.remote_status(sid_a), "ready")
        self.trace_on()
        self.f.o_world["hang_readback"] = True
        self.f.save_worlds()
        result = self.wait_long_outer(sid_a, 25, expected=8)
        self.assertNotIn("summary", json.dumps(result))
        lines = self.event_lines()
        ops = self.ops(lines)
        self.assertEqual(ops.count("fetch"), 3, ops)
        self.assertEqual(self.record(sid_a)["status"], "done")
        self.assertEqual(self.remote_status(sid_a), "ready")
        self.assertEqual(self.record(sid_b)["status"], "running")
        self.assertEqual(self.prompt_count(), 2)
        self.f.o_world.pop("hang_readback", None)
        self.f.save_worlds()
        recovered = self.wait(sid_a, 10)
        self.assertEqual(recovered.get("summary"), "B -1, net -1")
        self.assertEqual(self.record(sid_a)["status"], "consumed")
        self.assertEqual(self.remote_status(sid_a), "acked")

    def test_t17_timeout_one_remote_delivered_claims(self):
        sid = self.ask()["shortid"]
        self.assertEqual(self.stage(sid)["status"], "ready")
        self.trace_on()
        proc = pull.invoke(
            self.f, "o", ["wait", RP.R_PANE, sid, "--machine", RP.M,
                          "--timeout", "1", "--json"], b"")
        ops = self.ops()
        self.assertIn(proc.returncode, (0, 4),
                      (proc.returncode, ops, proc.stderr))
        self.assertGreaterEqual(ops.count("status"), 1, ops)
        self.assertGreaterEqual(ops.count("fetch"), 1, ops)
        result = json.loads(
            [ln for ln in proc.stdout.decode("utf-8").splitlines()
             if ln.strip()][-1])
        if proc.returncode == 0:
            self.assertEqual(result.get("summary"), "B -1, net -1")
            self.assertEqual(self.record(sid)["status"], "consumed")
            self.assertEqual(self.remote_status(sid), "acked")
        else:
            self.assertNotIn("summary", json.dumps(result))
            self.assertIn(self.record(sid)["status"], ("running", "done"))
            self.assertEqual(self.remote_status(sid), "ready")
            recovered = self.wait(sid, 10)
            self.assertEqual(recovered.get("summary"), "B -1, net -1")
            self.assertEqual(self.record(sid)["status"], "consumed")
            self.assertEqual(self.remote_status(sid), "acked")
        self.assertEqual(self.prompt_count(), 1)

    def test_t17_preimported_timeout_one_claims_with_final_verify(self):
        sid_a, sid_b = self.imported_then_running()
        self.trace_on()
        result = self.wait(sid_a, 1)
        self.assertEqual(result.get("summary"), "B -1, net -1")
        self.assertEqual(self.record(sid_a)["status"], "consumed")
        self.assertEqual(self.remote_status(sid_a), "acked")
        ops = self.ops()
        self.assertGreaterEqual(ops.count("fetch"), 1, ops)
        self.assertEqual(self.record(sid_b)["status"], "running")
        self.assertEqual(self.remote_status(sid_b), "registered")
        again = self.wait(sid_a, 5, expected=3)
        self.assertNotIn("summary", json.dumps(again))
        self.assertEqual(self.prompt_count(), 2)

    def test_t18_timeout_one_remote_undelivered_times_out_then_recovers(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.trace_on()
        result = self.wait(sid, 1, expected=4)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.remote_status(sid), "registered")
        ops = self.ops()
        self.assertGreaterEqual(ops.count("status"), 1, ops)
        self.assertEqual(ops.count("fetch"), 0, ops)
        self.assertEqual(self.stage(sid)["status"], "ready")
        recovered = self.wait(sid, 10)
        self.assertEqual(recovered.get("summary"), "B -1, net -1")
        self.assertEqual(self.record(sid)["status"], "consumed")
        self.assertEqual(self.prompt_count(), 1)

    def test_t19_expired_first_round_makes_no_request(self):
        sid = self.ask()["shortid"]
        before = self.bytes_of(sid)
        self.trace_on()
        self.set_slow("auth", 1.1, once=True)
        result = self.wait(sid, 1, expected=4)
        returned = time.clock_gettime(time.CLOCK_MONOTONIC)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.bytes_of(sid), before)
        self.assertEqual(self.record(sid)["status"], "running")
        lines = self.event_lines()
        self.assertEqual([op for op in self.ops(lines)
                          if op in ("status", "fetch", "ack")], [], lines)
        self.assertEqual(self.run_times(lines), [], lines)
        starts = [float(line.split()[2]) for line in lines
                  if line.startswith("o main-start ")]
        self.assertTrue(starts, lines)
        self.assertGreaterEqual(returned - starts[0], 0.8)

    def test_t20_record_change_during_backoff_stops_wait(self):
        for new_status, expected in (("cancelled", 11), ("consumed", 3)):
            with self.subTest(status=new_status):
                self._reset_world()
                sid_a, sid_b = self.imported_then_running()
                self.trace_on()
                self.set_slow("readback", 5.35, once=True)
                thread, box = self.start_wait_thread(sid_a, 12)
                first_ts = self.wait_for_event_time("o op fetch ")
                target = first_ts + 5.2
                while time.clock_gettime(time.CLOCK_MONOTONIC) < target:
                    time.sleep(0.01)
                self.assertTrue(thread.is_alive())
                rec = self.record(sid_a)
                rec["status"] = new_status
                self.f.write_json_600(self.f.o_record_path(sid_a), rec)
                thread.join(15)
                self.assertFalse(thread.is_alive())
                proc = box["proc"]
                self.assertEqual(proc.returncode, expected,
                                 (proc.stdout, proc.stderr))
                lines_out = [ln for ln in proc.stdout.decode("utf-8").splitlines()
                             if ln.strip()]
                payload = json.loads(lines_out[-1]) if lines_out else {}
                self.assertNotIn("summary", json.dumps(payload))
                lines = self.event_lines()
                self.assertEqual(self.ops(lines).count("fetch"), 1, lines)
                self.assertEqual(self.record(sid_a)["status"], new_status)
                self.assertEqual(self.remote_status(sid_a), "ready")
                self.assertEqual(self.record(sid_b)["status"], "running")
                self.assertEqual(self.prompt_count(), 2)

    def test_t21_ready_status_but_expired_before_fetch_then_recovers(self):
        sid = self.ask()["shortid"]
        self.assertEqual(self.stage(sid)["status"], "ready")
        self.trace_on()
        self.set_slow("auth", 1.0, once=True, nth=2)
        result = self.wait(sid, 1, expected=4)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.record(sid)["status"], "running")
        self.assertEqual(self.remote_status(sid), "ready")
        ops = self.ops()
        self.assertEqual(ops.count("status"), 1, ops)
        self.assertEqual(ops.count("fetch"), 0, ops)
        self.f.o_world.pop("slow", None)
        self.f.save_worlds()
        recovered = self.wait(sid, 10)
        self.assertEqual(recovered.get("summary"), "B -1, net -1")
        self.assertEqual(self.record(sid)["status"], "consumed")

    def test_t22_third_timeout_returns_8_immediately(self):
        sid_a, sid_b = self.imported_then_running()
        self.trace_on()
        self.f.o_world["hang_readback"] = True
        self.f.save_worlds()
        result = self.wait_long_outer(sid_a, 25, expected=8)
        returned = time.clock_gettime(time.CLOCK_MONOTONIC)
        self.assertNotIn("summary", json.dumps(result))
        lines = self.event_lines()
        runs = self.run_times(lines)
        self.assertEqual(len(runs), 3, lines)
        ops = self.ops(lines)
        self.assertEqual(ops.count("fetch"), 3, ops)
        self.assertGreaterEqual(returned - runs[2], 4.75, runs)
        self.assertLess(returned - runs[2], 6.5, runs)
        self.assertEqual(self.record(sid_a)["status"], "done")
        self.assertEqual(self.remote_status(sid_a), "ready")
        self.assertEqual(self.record(sid_b)["status"], "running")


if __name__ == "__main__":
    unittest.main()
