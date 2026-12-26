"""Issue #50 Wave 1: domain-wide seats released at done and expiry status."""
import hashlib
import json
import os
import subprocess
import sys
import time
import unittest

import test_issue43_default_and_cross_tier as T43
import test_remote_peer as RP

hao = T43.hao
led_mod = T43.led_mod

LOCAL_SEAT_KEY = "local-seat-internal"
_DONE_MSG = "target pane already has an active task"


class _LocalSeatBase(unittest.TestCase):
    def setUp(self):
        self.case = T43.Issue43Case("runTest")
        self.case.setUp()

    def tearDown(self):
        try:
            self.case.tearDown()
        finally:
            try:
                self.case.doCleanups()
            finally:
                hao._ERROR_DETAIL = None
                hao._POLICY_ERROR = None
                hao._JSON_OUTPUT = False
                hao._JSON_HANDLED = False
                hao._LEDGER_WARNED = False
                hao._WAIT_DIAG = None
                hao._WAIT_MISSING_DONE = False

    def fresh(self):
        self.case.reset_state()
        return self.case.seed_into_state()

    def run_env(self, world, argv, caller="w1:p1", extra_env=None):
        return self.case.run_env(world, argv, caller, extra_env=extra_env)

    def _json_one(self, out, err=""):
        try:
            data = json.loads((out or "").strip())
        except Exception as exc:
            self.fail(f"expected one JSON object: out={out!r} err={err!r} "
                      f"({exc})")
        if not isinstance(data, dict):
            self.fail(f"expected JSON object, got {type(data).__name__}: "
                      f"{data!r}")
        return data

    def _records_in(self, state_dir):
        out = []
        if not os.path.isdir(state_dir):
            return out
        for fn in sorted(os.listdir(state_dir)):
            if not fn.endswith(".json"):
                continue
            path = os.path.join(state_dir, fn)
            try:
                with open(path, encoding="utf-8") as fh:
                    rec = json.load(fh)
            except Exception as exc:
                self.fail(f"task record unreadable {fn}: {exc!r}")
            if isinstance(rec, dict):
                rec = dict(rec)
                rec["_shortid"] = fn[:-5]
                out.append(rec)
        return out

    def _read_json(self, path, label="json"):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            self.fail(f"{label} unreadable {path}: {exc!r}")
        if not isinstance(data, dict):
            self.fail(f"{label} is not an object: {data!r}")
        return data

    def _write_json_600(self, path, data):
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.chmod(path, 0o600)
        except Exception as exc:
            self.fail(f"write json failed {path}: {exc!r}")

    def _set_expires(self, path, ts, required):
        if not os.path.lexists(path):
            if required:
                self.fail(f"missing record file {path}")
            return False
        data = self._read_json(path, "expiry target")
        data["expires_at"] = ts
        self._write_json_600(path, data)
        return True

    def _occ_path(self, pane, machine_key=LOCAL_SEAT_KEY):
        key = hashlib.sha256(
            (machine_key + "\n" + pane).encode("utf-8")).hexdigest()
        return os.path.join(
            self.case.trust_dir(), "receipt-occupancy",
            "occ-" + key + ".json")

    def _prompt_calls_to(self, world, pane):
        return [p for p in world.prompt_calls() if p[1] == pane]

    def _record_path(self, state_dir, sid):
        return os.path.join(state_dir, sid + ".json")


class TestLocalDomainSeats(_LocalSeatBase):
    def test_local_high_low_cross_state_duplicate_busy_exit6(self):
        for round_idx in range(3):
            with self.subTest(round=round_idx):
                w = self.fresh()
                t2 = os.path.join(self.case.tmp.name,
                                  f"t2-low-{round_idx}")
                rc, out, err = self.run_env(
                    w, ["ask", "w1:p2", "first public task", "--json"],
                    "w1:p1")
                self.assertEqual(rc, 0, (out, err))
                self.assertEqual(len(w.prompt_calls()), 1)
                self.assertEqual(len(self.case.controlled_records()), 1)
                rc2, out2, err2 = self.run_env(
                    w, ["ask", "w1:p2", "second blocked task", "--json"],
                    "w1:p1", extra_env={"HAO_STATE_DIR": t2})
                self.assertEqual(rc2, 6, (out2, err2))
                self.assertIn(_DONE_MSG, out2 + err2)
                self.assertEqual(len(w.prompt_calls()), 1)
                self.assertEqual(self._records_in(t2), [])
                self.assertTrue(os.path.lexists(self._occ_path("w1:p2")),
                                "local D occupancy missing after first ask")

    def test_local_high_high_peer_cross_state_duplicate_busy_exit6(self):
        for round_idx in range(3):
            with self.subTest(round=round_idx):
                w = self.fresh()
                t2 = os.path.join(self.case.tmp.name,
                                  f"t2-peer-{round_idx}")
                rc, out, err = self.run_env(
                    w, ["ask", "w1:p3", "peer task one", "--json"], "w1:p1")
                self.assertEqual(rc, 0, (out, err))
                self.assertEqual(len(w.prompt_calls()), 1)
                recs = self.case.controlled_records()
                self.assertEqual(len(recs), 1, recs)
                self.assertEqual(recs[0].get("record_kind"), "trusted_peer")
                rc2, out2, err2 = self.run_env(
                    w, ["ask", "w1:p3", "peer task blocked", "--json"],
                    "w1:p1", extra_env={"HAO_STATE_DIR": t2})
                self.assertEqual(rc2, 6, (out2, err2))
                self.assertIn(_DONE_MSG, out2 + err2)
                self.assertEqual(len(w.prompt_calls()), 1)
                self.assertEqual(self._records_in(t2), [])
                self.assertTrue(os.path.lexists(self._occ_path("w1:p3")),
                                "peer D occupancy missing after first ask")

    def test_local_different_panes_parallel_cross_state_ok(self):
        w = self.fresh()
        t2 = os.path.join(self.case.tmp.name, "t2-parallel")
        rc1, out1, err1 = self.run_env(
            w, ["ask", "w1:p2", "pane one task", "--json"], "w1:p1")
        self.assertEqual(rc1, 0, (out1, err1))
        rc2, out2, err2 = self.run_env(
            w, ["ask", "w1:p3", "pane two task", "--json"],
            "w1:p1", extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(len(self._prompt_calls_to(w, "w1:p2")), 1)
        self.assertEqual(len(self._prompt_calls_to(w, "w1:p3")), 1)
        recs_t1 = self._records_in(self.case.state)
        recs_t2 = self._records_in(t2)
        self.assertEqual(len(recs_t1), 1, recs_t1)
        self.assertEqual(len(recs_t2), 1, recs_t2)
        for pane, rec in (("w1:p2", recs_t1[0]), ("w1:p3", recs_t2[0])):
            path = self._occ_path(pane)
            self.assertTrue(os.path.lexists(path),
                            f"missing occupancy for {pane}")
            entry = self._read_json(path, "occupancy")
            self.assertEqual(entry.get("sid"), rec.get("_shortid"))
            self.assertEqual(entry.get("machine_id"), LOCAL_SEAT_KEY)
            self.assertEqual(entry.get("target_pane"), pane)

    def test_local_occupancy_atomic_multiprocess_single_winner(self):
        self.assertEqual(getattr(led_mod, "LOCAL_SEAT_MACHINE_KEY", None),
                         LOCAL_SEAT_KEY)
        self.fresh()
        ledger_path = os.path.join(
            os.path.dirname(os.path.abspath(hao.__file__)), "ledger.py")
        script = (
            "import importlib.machinery, importlib.util, json, os, sys, time\n"
            "ledger_path, root, state, pane, machine, sid, ready, start = "
            "sys.argv[1:9]\n"
            "os.environ['HAO_TRUST_DIR'] = root\n"
            "os.environ['HAO_TRUST_DOMAIN'] = 'local'\n"
            "os.environ['HAO_STATE_DIR'] = state\n"
            "loader = importlib.machinery.SourceFileLoader("
            "'hao_ledger_probe', ledger_path)\n"
            "spec = importlib.util.spec_from_loader(loader.name, loader)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "loader.exec_module(mod)\n"
            "open(ready, 'w').write('1')\n"
            "while not os.path.exists(start):\n"
            "    time.sleep(0.005)\n"
            "try:\n"
            "    ok, why = mod.acquire_receipt_occupancy("
            "machine, pane, sid, time.time() + 120)\n"
            "except Exception as exc:\n"
            "    print(json.dumps({'ok': False, 'err': "
            "type(exc).__name__}))\n"
            "else:\n"
            "    print(json.dumps({'ok': bool(ok), 'why': why}))\n"
        )
        epoch = os.path.join(self.case.tmp.name, "occ-atomic")
        os.makedirs(epoch, mode=0o700)
        n = 4
        sids = [f"{i + 1:012x}" for i in range(n)]
        for sid in sids:
            self._write_json_600(
                self._record_path(self.case.state, sid),
                {"shortid": sid, "status": "running",
                 "record_kind": "cross_tier_downlink"})
        ready_paths = [os.path.join(epoch, f"ready-{i}") for i in range(n)]
        start_path = os.path.join(epoch, "start")
        procs = []
        outputs = {}
        try:
            for i in range(n):
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-I", "-c", script,
                     ledger_path, self.case.trust_root, self.case.state,
                     "w1:p2", LOCAL_SEAT_KEY, sids[i],
                     ready_paths[i], start_path],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True)
                procs.append(proc)
            deadline = time.time() + 10
            while any(not os.path.exists(p) for p in ready_paths):
                if time.time() >= deadline:
                    self.fail("occupancy children did not start")
                if any(proc.poll() is not None for proc in procs):
                    self.fail("occupancy child exited before start")
                time.sleep(0.01)
            with open(start_path, "w", encoding="utf-8") as fh:
                fh.write("go")
            for i, proc in enumerate(procs):
                try:
                    out, err = proc.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    self.fail(f"occupancy child {i} timed out: {err!r}")
                lines = [ln for ln in (out or "").splitlines() if ln.strip()]
                try:
                    outputs[i] = json.loads(lines[-1])
                except Exception as exc:
                    self.fail(f"bad child output {i}: {out!r} {err!r} "
                              f"({exc})")
        finally:
            for proc in procs:
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
        winners = [i for i, val in outputs.items()
                   if isinstance(val, dict) and val.get("ok") is True]
        self.assertEqual(len(winners), 1, outputs)
        for i, val in outputs.items():
            if i != winners[0]:
                self.assertEqual(val.get("why"), "busy", (i, val))
        occ = self._occ_path("w1:p2")
        self.assertTrue(os.path.lexists(occ), "occupancy file missing")
        entry = self._read_json(occ, "occupancy")
        self.assertEqual(entry.get("sid"), sids[winners[0]])
        self.assertEqual(entry.get("machine_id"), LOCAL_SEAT_KEY)

    def _run_done_release_scenario(self, target, label):
        w = self.fresh()
        t2 = os.path.join(self.case.tmp.name, "t2-" + label)
        rc, out, err = self.run_env(
            w, ["ask", target, "first task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        rec = recs[0]
        sid = rec.get("_shortid")
        tok = rec.get("token")
        self.assertTrue(isinstance(sid, str) and len(sid) == 12, rec)
        occ = self._occ_path(target)
        self.assertTrue(os.path.lexists(occ),
                        "D occupancy must exist while task is running")
        entry = self._read_json(occ, "occupancy")
        self.assertEqual(entry.get("sid"), sid)
        self.assertEqual(entry.get("machine_id"), LOCAL_SEAT_KEY)

        rc_d, out_d, err_d = self.run_env(
            w, ["done", tok, "--summary", "first summary body", "--json"],
            target)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        rec_done = self._read_json(
            self._record_path(self.case.state, sid), "done record")
        self.assertEqual(rec_done.get("status"), "done")
        self.assertEqual(rec_done.get("summary"), "first summary body")
        self.assertFalse(os.path.lexists(occ),
                         "done must release D occupancy before wait")

        rc2, out2, err2 = self.run_env(
            w, ["ask", target, "second task", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(len(w.prompt_calls()), 2)
        recs2 = self._records_in(t2)
        self.assertEqual(len(recs2), 1, recs2)
        rec2 = recs2[0]
        sid2 = rec2.get("_shortid")
        tok2 = rec2.get("token")
        self.assertNotEqual(sid2, sid)
        self.assertEqual(rec2.get("status"), "running")
        self.assertTrue(os.path.lexists(occ),
                        "second task must occupy D while running")
        entry2 = self._read_json(occ, "occupancy")
        self.assertEqual(entry2.get("sid"), sid2)

        rc_w1, out_w1, err_w1 = self.run_env(
            w, ["wait", target, tok, "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc_w1, 0, (out_w1, err_w1))
        self.assertIn("first summary body", out_w1)
        self.assertNotIn("second summary body", out_w1)

        rc_d2, out_d2, err_d2 = self.run_env(
            w, ["done", tok2, "--summary", "second summary body", "--json"],
            target, extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc_d2, 0, (out_d2, err_d2))
        self.assertFalse(os.path.lexists(occ),
                         "second done must release D occupancy")

        rc_w2, out_w2, err_w2 = self.run_env(
            w, ["wait", target, tok2, "--timeout", "2", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc_w2, 0, (out_w2, err_w2))
        self.assertIn("second summary body", out_w2)
        self.assertNotIn("first summary body", out_w2)

        rc_again1, out_again1, err_again1 = self.run_env(
            w, ["wait", target, tok, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_again1, 3, (out_again1, err_again1))
        rc_again2, out_again2, err_again2 = self.run_env(
            w, ["wait", target, tok2, "--timeout", "1", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc_again2, 3, (out_again2, err_again2))

    def test_local_high_low_done_releases_before_wait_and_results_independent(self):
        self._run_done_release_scenario("w1:p2", "high-low")

    def test_local_high_high_peer_done_releases_before_wait_and_results_independent(self):
        self._run_done_release_scenario("w1:p3", "high-high")

    def test_local_cancel_releases_domain_occupancy_and_t2_succeeds(self):
        w = self.fresh()
        t2 = os.path.join(self.case.tmp.name, "t2-cancel")
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", "cancel seat task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        sid = recs[0].get("_shortid")
        occ = self._occ_path("w1:p2")
        self.assertTrue(os.path.lexists(occ), "occupancy missing before cancel")
        rc_c, out_c, err_c = self.run_env(
            w, ["cancel", sid, "--json"], "w1:p1")
        self.assertEqual(rc_c, 0, (out_c, err_c))
        rec_after = self._read_json(
            self._record_path(self.case.state, sid), "cancelled record")
        self.assertEqual(rec_after.get("status"), "cancelled")
        self.assertFalse(os.path.lexists(occ),
                         "cancel must release local domain occupancy")
        rc2, out2, err2 = self.run_env(
            w, ["ask", "w1:p2", "task after cancel", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(len(w.prompt_calls()), 2)
        recs2 = self._records_in(t2)
        self.assertEqual(len(recs2), 1, recs2)
        self.assertEqual(recs2[0].get("status"), "running")

    def test_local_prompt_failure_releases_domain_occupancy_and_t2_succeeds(self):
        for target in ("w1:p2", "w1:p3"):
            with self.subTest(target=target):
                w = self.fresh()
                t2 = os.path.join(self.case.tmp.name,
                                  "t2-fail-" + target.replace(":", "_"))
                occ = self._occ_path(target)
                observed = []

                def on_prompt(pane, prompt_text, machine, _target=target,
                              _occ=occ):
                    if pane == _target:
                        observed.append(os.path.lexists(_occ))

                w.on_prompt = on_prompt
                w.prompt_result = (
                    1, "", json.dumps(
                        {"error": {"code": "agent_pane_not_found"}}))
                rc, out, err = self.run_env(
                    w, ["ask", target, "failing prompt task", "--json"],
                    "w1:p1")
                self.assertNotEqual(rc, 0, (out, err))
                self.assertEqual(observed, [True],
                                 "local occupancy must be held at prompt time")
                recs = self.case.controlled_records()
                self.assertEqual(len(recs), 1, recs)
                self.assertEqual(recs[0].get("status"), "cancelled")
                self.assertFalse(os.path.lexists(occ),
                                 "prompt failure must release occupancy")
                w.prompt_result = (0, '{"result":{}}', "")
                rc2, out2, err2 = self.run_env(
                    w, ["ask", target, "retry after failure", "--json"],
                    "w1:p1", extra_env={"HAO_STATE_DIR": t2})
                self.assertEqual(rc2, 0, (out2, err2))
                self.assertEqual(len(w.prompt_calls()), 2)
                recs2 = self._records_in(t2)
                self.assertEqual(len(recs2), 1, recs2)
                self.assertEqual(recs2[0].get("status"), "running")

    def test_local_expired_task_excluded_from_status_and_seat_reclaimed(self):
        w = self.fresh()
        t2 = os.path.join(self.case.tmp.name, "t2-expired")
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", "old expiry task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        rec = recs[0]
        sid = rec.get("_shortid")
        tok = rec.get("token")
        rec_path = self._record_path(self.case.state, sid)
        occ = self._occ_path("w1:p2")
        old_exp = time.time() - 5
        self._set_expires(rec_path, old_exp, required=True)
        self._set_expires(occ, old_exp, required=False)

        rc_s, out_s, err_s = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        status = self._json_one(out_s, err_s)
        tasks = status.get("tasks")
        self.assertIsInstance(tasks, dict, status)
        self.assertEqual(set(tasks.keys()),
                         {"running", "done", "cancelled"})
        running_ids = [t.get("shortid") for t in tasks.get("running") or []
                       if isinstance(t, dict)]
        self.assertNotIn(sid, running_ids)
        self.assertEqual(running_ids, [])

        rc_d, out_d, err_d = self.run_env(
            w, ["done", tok, "--summary", "expired reply", "--json"],
            "w1:p2")
        self.assertEqual(rc_d, 11, (out_d, err_d))
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", tok, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_w, 11, (out_w, err_w))

        rc2, out2, err2 = self.run_env(
            w, ["ask", "w1:p2", "new after expired seat", "--json"],
            "w1:p1", extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 0, (out2, err2))
        data2 = self._json_one(out2, err2)
        sid2 = data2.get("shortid")
        self.assertRegex(sid2 or "", r"^[0-9a-f]{12}$")
        self.assertNotEqual(sid2, sid)
        self.assertEqual(len(w.prompt_calls()), 2)
        self.assertTrue(os.path.lexists(occ),
                        "new task must reacquire domain occupancy")
        entry = self._read_json(occ, "occupancy")
        self.assertEqual(entry.get("sid"), sid2)
        recs2 = self._records_in(t2)
        self.assertEqual(len(recs2), 1, recs2)
        self.assertEqual(recs2[0].get("status"), "running")

        rc_s2, out_s2, err_s2 = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc_s2, 0, (out_s2, err_s2))
        status2 = self._json_one(out_s2, err_s2)
        tasks2 = status2.get("tasks") or {}
        running2 = [t.get("shortid") for t in tasks2.get("running") or []
                    if isinstance(t, dict)]
        self.assertEqual(running2, [sid2])
        self.assertNotIn(sid, running2)

    def test_expiry_flow_timeout4_expired11_status_running_and_late_done_bytes(self):
        w = self.fresh()
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", "old flow task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        rec = recs[0]
        sid = rec.get("_shortid")
        tok = rec.get("token")
        rec_path = self._record_path(self.case.state, sid)
        occ = self._occ_path("w1:p2")

        rc_to, out_to, err_to = self.run_env(
            w, ["wait", "w1:p2", tok, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_to, 4, (out_to, err_to))
        self.assertEqual(self._read_json(rec_path, "running record")
                         .get("status"), "running")
        rc_s, out_s, err_s = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))
        status = self._json_one(out_s, err_s)
        running_ids = [t.get("shortid")
                       for t in (status.get("tasks") or {}).get("running", [])
                       if isinstance(t, dict)]
        self.assertIn(sid, running_ids)
        self.assertEqual(len(running_ids), 1)

        old_exp = time.time() - 5
        self._set_expires(rec_path, old_exp, required=True)
        self._set_expires(occ, old_exp, required=False)
        rc_d, out_d, err_d = self.run_env(
            w, ["done", tok, "--summary", "expired late reply", "--json"],
            "w1:p2")
        self.assertEqual(rc_d, 11, (out_d, err_d))
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", tok, "--timeout", "1", "--json"], "w1:p1")
        self.assertEqual(rc_w, 11, (out_w, err_w))

        rc_n, out_n, err_n = self.run_env(
            w, ["ask", "w1:p2", "new task after expiry", "--json"], "w1:p1")
        self.assertEqual(rc_n, 0, (out_n, err_n))
        data_n = self._json_one(out_n, err_n)
        sid2 = data_n.get("shortid")
        self.assertRegex(sid2 or "", r"^[0-9a-f]{12}$")
        self.assertNotEqual(sid2, sid)
        self.assertEqual(len(w.prompt_calls()), 2)
        new_path = self._record_path(self.case.state, sid2)
        with open(new_path, "rb") as fh:
            before_bytes = fh.read()
        new_rec = self._read_json(new_path, "new record")
        self.assertEqual(new_rec.get("status"), "running")
        new_tok = new_rec.get("token")

        rc_s2, out_s2, err_s2 = self.run_env(
            w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_s2, 0, (out_s2, err_s2))
        status2 = self._json_one(out_s2, err_s2)
        running2 = [t.get("shortid")
                    for t in (status2.get("tasks") or {}).get("running", [])
                    if isinstance(t, dict)]
        self.assertEqual(running2, [sid2])
        self.assertNotIn(sid, running2)

        rc_late, out_late, err_late = self.run_env(
            w, ["done", tok, "--summary", "late old summary", "--json"],
            "w1:p2")
        self.assertEqual(rc_late, 11, (out_late, err_late))
        with open(new_path, "rb") as fh:
            after_bytes = fh.read()
        self.assertEqual(after_bytes, before_bytes)
        self.assertNotIn("late old summary", json.dumps(new_rec))
        rc_old_wait, out_old_wait, err_old_wait = self.run_env(
            w, ["wait", "w1:p2", tok, "--timeout", "1", "--json"], "w1:p1")
        self.assertNotEqual(rc_old_wait, 0, (out_old_wait, err_old_wait))

        rc_d2, out_d2, err_d2 = self.run_env(
            w, ["done", new_tok, "--summary", "new task summary", "--json"],
            "w1:p2")
        self.assertEqual(rc_d2, 0, (out_d2, err_d2))
        rc_w2, out_w2, err_w2 = self.run_env(
            w, ["wait", "w1:p2", new_tok, "--timeout", "2", "--json"],
            "w1:p1")
        self.assertEqual(rc_w2, 0, (out_w2, err_w2))
        self.assertIn("new task summary", out_w2)
        self.assertNotIn("late old summary", out_w2)
        rc_w2b, out_w2b, err_w2b = self.run_env(
            w, ["wait", "w1:p2", new_tok, "--timeout", "1", "--json"],
            "w1:p1")
        self.assertEqual(rc_w2b, 3, (out_w2b, err_w2b))

    def test_same_t_duplicate_and_done_once_second_done_guard(self):
        w = self.fresh()
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", "guard task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        rec = recs[0]
        sid = rec.get("_shortid")
        tok = rec.get("token")
        rc_dup, out_dup, err_dup = self.run_env(
            w, ["ask", "w1:p2", "same T duplicate", "--json"], "w1:p1")
        self.assertEqual(rc_dup, 6, (out_dup, err_dup))
        self.assertIn(_DONE_MSG, out_dup + err_dup)
        self.assertEqual(len(w.prompt_calls()), 1)
        self.assertEqual(len(self.case.controlled_records()), 1)
        rc_d, out_d, err_d = self.run_env(
            w, ["done", tok, "--summary", "guard summary", "--json"],
            "w1:p2")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        rec_done = self._read_json(
            self._record_path(self.case.state, sid), "done record")
        self.assertEqual(rec_done.get("status"), "done")
        self.assertEqual(rec_done.get("summary"), "guard summary")
        rc_d2, out_d2, err_d2 = self.run_env(
            w, ["done", tok, "--summary", "second attempt", "--json"],
            "w1:p2")
        self.assertNotEqual(rc_d2, 0, (out_d2, err_d2))
        rec_after = self._read_json(
            self._record_path(self.case.state, sid), "done record")
        self.assertEqual(rec_after.get("summary"), "guard summary")
        self.assertNotIn("second attempt", json.dumps(rec_after))

    def test_low_low_ordinary_ask_and_say_unchanged_guard(self):
        w = self.fresh()
        rc, out, err = self.run_env(
            w, ["ask", "w1:p5", "ordinary low question", "--json"], "w1:p2")
        self.assertEqual(rc, 0, (out, err))
        rc2, out2, err2 = self.run_env(
            w, ["say", "w1:p5", "ordinary low note", "--json"], "w1:p2")
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(self.case.controlled_records(), [])
        self.assertEqual(len(self._prompt_calls_to(w, "w1:p5")), 2)
        self.assertFalse(os.path.lexists(self._occ_path("w1:p5")))


class TestRemoteSeatRelease(unittest.TestCase):
    def setUp(self):
        self.h = RP.RemotePeerCase("runTest")
        self.h.setUp()

    def tearDown(self):
        try:
            self.h.tearDown()
        finally:
            hao_r = RP.hao
            hao_r._ERROR_DETAIL = None
            hao_r._POLICY_ERROR = None
            hao_r._JSON_OUTPUT = False
            hao_r._JSON_HANDLED = False
            hao_r._LEDGER_WARNED = False
            hao_r._WAIT_DIAG = None
            hao_r._WAIT_MISSING_DONE = False

    def _run(self, which, argv, extra_env=None):
        try:
            return self.h.run_side(which, argv, extra_env)
        except Exception as exc:
            self.fail(f"{which} side raised {exc!r} for {argv!r}")

    def _ask_o(self, text, extra_env=None):
        return self._run(
            "o", ["ask", RP.R_PANE, text, "--machine", RP.M, "--json"],
            extra_env)

    def _r_done(self, sid, summary):
        return self._run(
            "r", ["done", sid, "--summary", summary, "--json"])

    def _o_wait(self, sid, timeout=5, extra_env=None):
        return self._run(
            "o", ["wait", RP.R_PANE, "--token", sid, "--machine", RP.M,
                  "--timeout", str(timeout), "--json"], extra_env)

    def _json_one(self, out, err=""):
        try:
            data = json.loads((out or "").strip())
        except Exception as exc:
            self.fail(f"expected one JSON object: out={out!r} err={err!r} "
                      f"({exc})")
        if not isinstance(data, dict):
            self.fail(f"expected JSON object, got {type(data).__name__}")
        return data

    def _prompt_count(self):
        if not os.path.exists(self.h.o_log):
            return 0
        with open(self.h.o_log, encoding="utf-8") as fh:
            return sum(1 for line in fh if line.strip())

    def _occ_path(self):
        key = hashlib.sha256(
            (RP.M + "\n" + RP.R_PANE).encode("utf-8")).hexdigest()
        return os.path.join(
            self.h.o_domain, "receipt-occupancy", "occ-" + key + ".json")

    def _o_record(self, sid):
        path = self.h.o_record_path(sid)
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception as exc:
            self.fail(f"O record missing for {sid}: {exc!r}")

    def test_remote_v1_done_frees_seat_for_other_state_dir_before_claim(self):
        rc, out, err = self._ask_o("remote seat task one")
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        sid1 = data.get("shortid")
        self.assertRegex(sid1 or "", r"^[0-9a-f]{12}$")
        self.assertTrue(os.path.isfile(self._occ_path()),
                        "remote occupancy file missing")
        rec1 = self._o_record(sid1)
        self.assertEqual(rec1.get("status"), "running")

        rc_d1, out_d1, err_d1 = self._r_done(sid1, "remote summary one")
        self.assertEqual(rc_d1, 0, (out_d1, err_d1))
        rec1_done = self._o_record(sid1)
        self.assertEqual(rec1_done.get("status"), "done")
        self.assertEqual(rec1_done.get("summary"), "remote summary one")

        t2 = os.path.join(self.h.tmp.name, "o-tasks-t2")
        rc2, out2, err2 = self._ask_o(
            "remote seat task two", extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(self._prompt_count(), 2)
        data2 = self._json_one(out2, err2)
        sid2 = data2.get("shortid")
        self.assertRegex(sid2 or "", r"^[0-9a-f]{12}$")
        self.assertNotEqual(sid2, sid1)
        rec2_path = os.path.join(t2, sid2 + ".json")
        try:
            with open(rec2_path, encoding="utf-8") as fh:
                rec2 = json.load(fh)
        except Exception as exc:
            self.fail(f"second O record missing: {exc!r}")
        self.assertEqual(rec2.get("status"), "running")

        rc_w1, out_w1, err_w1 = self._o_wait(sid1, timeout=5)
        self.assertEqual(rc_w1, 0, (out_w1, err_w1))
        self.assertIn("remote summary one", out_w1)
        self.assertNotIn("remote summary two", out_w1)

        rc_d2, out_d2, err_d2 = self._r_done(sid2, "remote summary two")
        self.assertEqual(rc_d2, 0, (out_d2, err_d2))
        rc_w2, out_w2, err_w2 = self._o_wait(
            sid2, timeout=5, extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc_w2, 0, (out_w2, err_w2))
        self.assertIn("remote summary two", out_w2)
        self.assertNotIn("remote summary one", out_w2)

        rc_again1, out_again1, err_again1 = self._o_wait(sid1, timeout=1)
        self.assertEqual(rc_again1, 3, (out_again1, err_again1))
        rc_again2, out_again2, err_again2 = self._o_wait(
            sid2, timeout=1, extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc_again2, 3, (out_again2, err_again2))


if __name__ == "__main__":
    unittest.main()
