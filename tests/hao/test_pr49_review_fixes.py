"""PR #49 review closure regressions (P1 remote wait machine display names,
P2 cross-task-directory atomic remote seat occupancy, P3 registry expiry lock
cleanup)."""
import contextlib
import glob
import hashlib
import json
import os
import stat
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import test_remote_peer as RP

hao = RP.hao
M = RP.M
M_LABEL = RP.M_LABEL
R_PANE = RP.R_PANE
TARGET_LABEL = RP.TARGET_LABEL
O_PANE = RP.O_PANE

_ACQ_SCRIPT = (
    "import importlib.machinery, importlib.util, json, os, sys, time\n"
    "ledger_path, root, sid, ready, start, pane, machine = sys.argv[1:8]\n"
    "os.environ['HAO_TRUST_DIR'] = root\n"
    "os.environ['HAO_TRUST_DOMAIN'] = 'local'\n"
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
    "    print(json.dumps({'ok': False, 'err': type(exc).__name__}))\n"
    "else:\n"
    "    print(json.dumps({'ok': bool(ok), 'why': why}))\n"
)


class PR49ReviewCase(unittest.TestCase):
    def setUp(self):
        self.h = RP.RemotePeerCase("runTest")
        self.h.setUp()

    def tearDown(self):
        try:
            self.h.tearDown()
        finally:
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False

    # ---- safe wrappers (convert unexpected exceptions into failures) ----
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
        for text in (err, out):
            for ln in reversed((text or "").strip().splitlines()):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    data = json.loads(ln)
                except Exception:
                    continue
                if isinstance(data, dict):
                    code = data.get("error_code") or data.get("error")
                    if isinstance(code, str) and code.startswith("E_"):
                        return code
        return None

    def ask_o(self, machine=M, text="remote task body", target=R_PANE,
              extra=(), extra_env=None):
        argv = ["ask", target, text, "--machine", machine, *extra, "--json"]
        return self.run_side_safe("o", argv, extra_env)

    def dispatch_ok(self, machine=M, text="remote task body",
                    extra_env=None, target=R_PANE):
        rc, out, err = self.ask_o(machine=machine, text=text, target=target,
                                  extra_env=extra_env)
        self.assertEqual(rc, 0, (out, err))
        data = self.payload_of(out, err)
        self.assertIn("shortid", data)
        return data

    def done_r(self, sid, summary):
        argv = ["done", sid, "--summary", summary, "--json"]
        return self.run_side_safe("r", argv)

    def wait_o(self, sid, machine=M, target=R_PANE, timeout=5,
               extra_env=None, extra=()):
        argv = ["wait", target, "--token", sid, "--machine", machine,
                "--timeout", str(timeout), *extra, "--json"]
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
        path = self.h.o_log if which == "o" else self.h.r_log
        if not os.path.isfile(path):
            return 0
        with open(path, encoding="utf-8") as fh:
            return sum(1 for ln in fh if ln.strip())

    def state_dir(self, name):
        path = os.path.join(self.h.tmp.name, name)
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)
        return path

    def state_task_files(self, base):
        if not os.path.isdir(base):
            return []
        return sorted(fn for fn in os.listdir(base) if fn.endswith(".json"))

    def occ_key(self, machine=M, pane=R_PANE):
        return hashlib.sha256(
            (machine + "\n" + pane).encode("utf-8")).hexdigest()

    def occ_path(self, machine=M, pane=R_PANE):
        return os.path.join(
            self.h.o_domain, "receipt-occupancy",
            "occ-" + self.occ_key(machine, pane) + ".json")

    def occ_lock_path(self):
        return os.path.join(self.h.o_domain, "receipt-occupancy",
                            ".occupancy.lock")

    def ensure_occ_dir(self):
        path = os.path.join(self.h.o_domain, "receipt-occupancy")
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)
        return path

    def read_json_file(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def ledger_mod(self):
        return hao._load_module("hao_ledger", "ledger.py")

    def receipt_mod(self):
        return self.h.receipt_mod()

    def env_patch(self, state_dir=None, side="o"):
        root = self.h.o_root if side == "o" else self.h.r_root
        env = {"HAO_TRUST_DIR": root, "HAO_TRUST_DOMAIN": "local"}
        if state_dir is not None:
            env["HAO_STATE_DIR"] = state_dir
        return mock.patch.dict(os.environ, env)

    def entry_template(self, sid=None, status="registered",
                       expires_at=None, now=None):
        now = time.time() if now is None else now
        sid = sid or os.urandom(6).hex()
        return {
            "version": 1, "sid": sid, "ref": os.urandom(16).hex(),
            "origin_peer": RP.O_PEER, "card_id": "card-" + sid,
            "target_pane": R_PANE, "target_label": TARGET_LABEL,
            "target_name": "raven", "target_agent_name": "raven",
            "target_process": {"agent_pid": 5200,
                               "agent_start": "start-r"},
            "target_session_digest": hashlib.sha256(
                b"sess-r-target").hexdigest(),
            "target_terminal_id": "term-r-target",
            "created": now,
            "expires_at": (now + 120 if expires_at is None else expires_at),
            "status": status, "updated": now,
        }

    def new_registry_entry(self, rcpt, status="registered",
                           expires_at=None):
        return rcpt.create_registry(
            self.h.r_domain,
            self.entry_template(status=status, expires_at=expires_at))

    def write_record(self, path, data):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.chmod(path, 0o600)

    def lock_files(self):
        return sorted(glob.glob(os.path.join(self.h.r_receipts, "*.lock")))

    # ================= P1: machine display name on remote wait =========
    def test_p1_display_name_wait_claims_by_pane_agent_and_label(self):
        summaries = {"w9:p2": "pane summary",
                     "raven": "agent summary",
                     TARGET_LABEL: "label summary"}
        for target_arg, summary in summaries.items():
            with self.subTest(target=target_arg):
                data = self.dispatch_ok(machine=M_LABEL)
                sid = data["shortid"]
                rc, out, err = self.done_r(sid, summary)
                self.assertEqual(rc, 0, (out, err))
                claimed = self.claim_ok(sid, machine=M_LABEL,
                                        target=target_arg, summary=summary)
                self.assertEqual(claimed.get("shortid"), sid)

    def test_p1_display_name_and_id_alternate_across_dispatch_wait(self):
        data = self.dispatch_ok(machine=M_LABEL)
        rc, out, err = self.done_r(data["shortid"], "display to id")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(data["shortid"], machine=M, summary="display to id")
        data2 = self.dispatch_ok(machine=M)
        rc, out, err = self.done_r(data2["shortid"], "id to display")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(data2["shortid"], machine=M_LABEL,
                      summary="id to display")

    def test_p1_display_name_wait_timeout_then_claim_once(self):
        data = self.dispatch_ok(machine=M_LABEL)
        sid = data["shortid"]
        rc, out, err = self.wait_o(sid, machine=M_LABEL, timeout=1)
        self.assertEqual(rc, 4, (out, err))
        self.assertEqual(self.h.o_record(sid).get("status"), "running")
        rc, out, err = self.done_r(sid, "after timeout")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid, machine=M_LABEL, summary="after timeout")
        rc, out, err = self.wait_o(sid, machine=M_LABEL, timeout=1)
        self.assertEqual(rc, 3, (out, err))

    def test_p1_wait_refuses_invalid_machines_preserving_task(self):
        data = self.dispatch_ok(machine=M)
        sid = data["shortid"]
        rc, out, err = self.done_r(sid, "preserved body")
        self.assertEqual(rc, 0, (out, err))
        profiles_saved = json.loads(json.dumps(self.h.o_world["profiles"]))
        cases = []
        cases.append(("unknown", [{"id": M, "label": M_LABEL,
                                   "enabled": True}], "no-such-host"))
        cases.append(("disabled", [{"id": M, "label": M_LABEL,
                                    "enabled": False}], M_LABEL))
        cases.append(("duplicate", [
            {"id": M, "label": M_LABEL, "enabled": True},
            {"id": "other-id", "label": M_LABEL, "enabled": True},
        ], M_LABEL))
        cases.append(("mismatch", [
            {"id": M, "label": M_LABEL, "enabled": True},
            {"id": "other-id", "label": "other", "enabled": True},
        ], "other-id"))
        try:
            for name, profiles, selector in cases:
                with self.subTest(case=name):
                    self.h.o_world["profiles"] = json.loads(
                        json.dumps(profiles))
                    rc, out, err = self.wait_o(sid, machine=selector,
                                               timeout=1)
                    self.assertNotEqual(rc, 0, (name, out, err))
                    self.assertEqual(self.error_code_of(out, err),
                                     "E_ROUTE_DENIED", (name, out, err))
                    rec = self.h.o_record(sid)
                    self.assertEqual(rec.get("status"), "done")
                    self.assertEqual(rec.get("summary"), "preserved body")
        finally:
            self.h.o_world["profiles"] = profiles_saved
        self.claim_ok(sid, machine=M, summary="preserved body")

    # ================= P2: cross-task-dir atomic occupancy ============
    def test_p2_cross_task_dir_duplicate_ask_refused_single_delivery(self):
        t2 = self.state_dir("o-tasks-t2")
        data = self.dispatch_ok()
        sid = data["shortid"]
        self.assertEqual(self.prompt_count("o"), 1)
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="second duplicate body")
        self.assertEqual(rc, 6, (out, err))
        self.assertIn("target pane already has an active task", err + out)
        self.assertEqual(self.prompt_count("o"), 1)
        self.assertEqual(self.state_task_files(t2), [])
        rc, out, err = self.done_r(sid, "first result")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid, summary="first result")

    def test_p2_occupancy_released_on_claim_next_task_completes(self):
        t2 = self.state_dir("o-tasks-t2")
        data = self.dispatch_ok()
        sid = data["shortid"]
        occ = self.occ_path()
        self.assertTrue(os.path.isfile(occ), "occupancy record missing")
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="blocked while first runs")
        self.assertEqual(rc, 6, (out, err))
        rc, out, err = self.done_r(sid, "task one")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid, summary="task one")
        self.assertFalse(os.path.lexists(occ),
                         "claim must release occupancy")
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="second task after claim")
        self.assertEqual(rc, 0, (out, err))
        data2 = self.payload_of(out, err)
        sid2 = data2.get("shortid")
        self.assertTrue(isinstance(sid2, str) and sid2 != sid)
        self.assertEqual(self.prompt_count("o"), 2)
        rc, out, err = self.done_r(sid2, "task two")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid2, extra_env={"HAO_STATE_DIR": t2},
                      summary="task two")
        self.assertFalse(os.path.lexists(occ))

    def test_p2_occupancy_released_on_cancel(self):
        t2 = self.state_dir("o-tasks-t2")
        data = self.dispatch_ok()
        sid = data["shortid"]
        occ = self.occ_path()
        self.assertTrue(os.path.isfile(occ), "occupancy record missing")
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="blocked before cancel")
        self.assertEqual(rc, 6, (out, err))
        rc, out, err = self.run_side_safe("o", ["cancel", sid, "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.lexists(occ),
                         "cancel must release occupancy")
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="after cancel")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.prompt_count("o"), 2)

    def test_p2_occupancy_lazy_expiry_reclaimed_by_next_ask(self):
        t2 = self.state_dir("o-tasks-t2")
        data = self.dispatch_ok()
        sid = data["shortid"]
        occ = self.occ_path()
        self.assertTrue(os.path.isfile(occ), "occupancy record missing")
        rec = self.read_json_file(occ)
        self.assertEqual(rec.get("sid"), sid)
        rec["expires_at"] = time.time() - 1.0
        self.write_record(occ, rec)
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="reclaims expired occupancy")
        self.assertEqual(rc, 0, (out, err))
        data2 = self.payload_of(out, err)
        sid2 = data2.get("shortid")
        self.assertNotEqual(sid2, sid)
        new_rec = self.read_json_file(occ)
        self.assertEqual(new_rec.get("sid"), sid2)

    def test_p2_cleanup_releases_occupancy_for_expired_task(self):
        t2 = self.state_dir("o-tasks-t2")
        data = self.dispatch_ok()
        sid = data["shortid"]
        occ = self.occ_path()
        self.assertTrue(os.path.isfile(occ), "occupancy record missing")
        rec_path = self.h.o_record_path(sid)
        rec = self.read_json_file(rec_path)
        rec["expires_at"] = time.time() - 10.0
        self.write_record(rec_path, rec)
        led = self.ledger_mod()
        with self.env_patch(state_dir=self.h.o_state):
            stats = led.Ledger().cleanup(
                ttl_s=0, dry_run=False, all_=True,
                is_running=lambda _rec: False)
        self.assertGreaterEqual(stats.get("removed", 0), 1)
        self.assertFalse(os.path.isfile(rec_path))
        self.assertFalse(os.path.lexists(occ),
                         "cleanup must release removed task occupancy")
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="after cleanup")
        self.assertEqual(rc, 0, (out, err))

    def test_p2_release_on_post_prepare_drift_refusal(self):
        orig = getattr(hao, "_receipt_fetch_target_live", None)
        self.assertTrue(callable(orig), "_receipt_fetch_target_live missing")
        if not callable(orig):
            return
        calls = {"n": 0}

        def hook(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                return None, None
            return orig(*args, **kwargs)

        with mock.patch.object(hao, "_receipt_fetch_target_live",
                               side_effect=hook):
            rc, out, err = self.ask_o(text="drift refusal")
        self.assertEqual(calls["n"], 2)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.error_code_of(out, err), "E_TRUST_BINDING",
                         (out, err))
        self.assertFalse(os.path.lexists(self.occ_path()))
        self.assertEqual(self.h.o_task_files(), [])
        self.assertEqual(self.h.r_files(), [])
        self.assertEqual(self.prompt_count("o"), 0)
        rc, out, err = self.ask_o(text="retry succeeds")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.prompt_count("o"), 1)

    def test_p2_release_on_prompt_send_failure(self):
        t2 = self.state_dir("o-tasks-t2")
        self.h.o_world["prompt_rc"] = 1
        rc, out, err = self.ask_o(text="prompt failure")
        self.h.o_world["prompt_rc"] = 0
        self.assertNotEqual(rc, 0, (out, err))
        self.assertFalse(os.path.lexists(self.occ_path()),
                         "send failure must release occupancy")
        self.assertEqual(self.h.r_files(), [])
        self.assertEqual(self.prompt_count("o"), 1)
        rc, out, err = self.ask_o(extra_env={"HAO_STATE_DIR": t2},
                                  text="after failed send")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.prompt_count("o"), 2)

    def test_p2_same_task_dir_duplicate_ask_preserved(self):
        data = self.dispatch_ok()
        sid = data["shortid"]
        self.assertTrue(os.path.isfile(self.occ_path()),
                        "occupancy record missing")
        rc, out, err = self.ask_o(text="same T duplicate")
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(self.prompt_count("o"), 1)
        rc, out, err = self.done_r(sid, "same T result")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid, summary="same T result")
        rc, out, err = self.ask_o(text="same T next")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.prompt_count("o"), 2)

    def test_p2_atomic_occupancy_acquire_across_processes(self):
        led = self.ledger_mod()
        acq_fn = getattr(led, "acquire_receipt_occupancy", None)
        rel_fn = getattr(led, "release_receipt_occupancy", None)
        self.assertTrue(callable(acq_fn),
                        "acquire_receipt_occupancy missing")
        self.assertTrue(callable(rel_fn),
                        "release_receipt_occupancy missing")
        if not callable(acq_fn) or not callable(rel_fn):
            return
        epoch = self.state_dir("occ-atomic")
        ledger_path = os.path.join(RP.SCRIPTS_DIR, "ledger.py")
        n = 8
        sids = [f"{i + 1:012x}" for i in range(n)]
        procs = []
        outputs = {}
        ready_paths = [os.path.join(epoch, f"ready-{i}")
                       for i in range(n)]
        start_path = os.path.join(epoch, "start")
        try:
            for i in range(n):
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-I", "-c", _ACQ_SCRIPT,
                     ledger_path, self.h.o_root, sids[i], ready_paths[i],
                     start_path, R_PANE, M],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True)
                procs.append(proc)
            deadline = time.time() + 10
            while any(not os.path.exists(p) for p in ready_paths):
                if time.time() >= deadline:
                    self.fail("occupancy child processes did not start")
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
                    out, err = proc.communicate()
                    self.fail(f"occupancy child {i} timed out: {err!r}")
                try:
                    outputs[i] = json.loads(out.strip().splitlines()[-1])
                except Exception:
                    self.fail(f"bad child output {i}: {out!r} {err!r}")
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
        winners = [i for i, val in outputs.items() if val.get("ok") is True]
        self.assertEqual(len(winners), 1, outputs)
        for i, val in outputs.items():
            if i != winners[0]:
                self.assertEqual(val.get("why"), "busy", (i, val))
        winner_sid = sids[winners[0]]
        occ = self.occ_path()
        rec = self.read_json_file(occ)
        self.assertEqual(rec.get("sid"), winner_sid)
        with self.env_patch(side="o"):
            self.assertFalse(rel_fn(M, R_PANE, sids[
                (winners[0] + 1) % n]))
            self.assertTrue(os.path.isfile(occ))
            self.assertTrue(rel_fn(M, R_PANE, winner_sid))
            self.assertFalse(os.path.lexists(occ))
            new_sid = "f" * 12
            ok, why = acq_fn(M, R_PANE, new_sid, time.time() + 60)
            self.assertIs(ok, True, why)
            self.assertEqual(self.read_json_file(occ).get("sid"), new_sid)
            self.assertTrue(rel_fn(M, R_PANE, new_sid))

    def test_p2_corrupt_occupancy_fails_closed(self):
        occ_dir = self.ensure_occ_dir()
        occ = self.occ_path()
        with open(occ, "wb") as fh:
            fh.write(b"{bad")
        os.chmod(occ, 0o600)
        rc, out, err = self.ask_o(text="corrupt occupancy")
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(self.prompt_count("o"), 0)
        self.assertEqual(self.h.o_task_files(), [])
        self.assertTrue(os.path.isfile(os.path.join(occ_dir,
                                                    os.path.basename(occ))))

    def test_p2_unsafe_occupancy_mode_fails_closed(self):
        self.ensure_occ_dir()
        occ = self.occ_path()
        with open(occ, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "key": self.occ_key(),
                       "sid": "a" * 12, "machine_id": M,
                       "target_pane": R_PANE,
                       "expires_at": time.time() + 120.0,
                       "ledger_dir": self.h.o_state}, fh)
        os.chmod(occ, 0o644)
        rc, out, err = self.ask_o(text="unsafe mode occupancy")
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(self.prompt_count("o"), 0)
        self.assertEqual(self.h.o_task_files(), [])

    def test_p2_occupancy_record_fields_and_persistent_lock(self):
        data = self.dispatch_ok()
        sid = data["shortid"]
        occ = self.occ_path()
        self.assertTrue(os.path.isfile(occ), "occupancy record missing")
        dir_path = os.path.dirname(occ)
        self.assertEqual(stat.S_IMODE(os.lstat(dir_path).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.lstat(occ).st_mode), 0o600)
        rec = self.read_json_file(occ)
        self.assertEqual(rec.get("version"), 1)
        self.assertEqual(rec.get("key"), self.occ_key())
        self.assertEqual(rec.get("sid"), sid)
        self.assertEqual(rec.get("machine_id"), M)
        self.assertEqual(rec.get("target_pane"), R_PANE)
        self.assertIsInstance(rec.get("expires_at"), float)
        self.assertEqual(rec.get("ledger_dir"), self.h.o_state)
        lock_path = self.occ_lock_path()
        self.assertTrue(os.path.isfile(lock_path),
                        "persistent occupancy lock missing")
        self.assertEqual(stat.S_IMODE(os.lstat(lock_path).st_mode), 0o600)
        rc, out, err = self.done_r(sid, "lock persists")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid, summary="lock persists")
        self.assertFalse(os.path.lexists(occ))
        self.assertTrue(os.path.isfile(lock_path),
                        "persistent lock must never be unlinked")

    # ================= P3: expiry cleanup removes lock ================
    def test_p3_cancel_late_done_expiry_cleanup_removes_json_and_lock(self):
        rcpt = self.receipt_mod()
        for cycle in range(3):
            with self.subTest(cycle=cycle):
                data = self.dispatch_ok(text=f"cycle task {cycle}")
                sid = data["shortid"]
                rc, out, err = self.run_side_safe(
                    "o", ["cancel", sid, "--json"])
                self.assertEqual(rc, 0, (out, err))
                rc, out, err = self.done_r(sid, "late body")
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.error_code_of(out, err),
                                 "E_ROUTE_DENIED")
                old_json = self.h.r_registry_path(sid)
                old_lock = old_json + ".lock"
                self.assertTrue(os.path.isfile(old_json))
                self.assertTrue(os.path.isfile(old_lock),
                                "late done must leave registry lock")
                old_entry = self.read_json_file(old_json)
                future = old_entry["expires_at"] + 65.0
                new_sid = os.urandom(6).hex()
                new_entry = self.entry_template(
                    sid=new_sid, status="registered",
                    now=future, expires_at=future + 3600.0)
                try:
                    with mock.patch.object(RP.time, "time",
                                           return_value=future):
                        rcpt.create_registry(self.h.r_domain, new_entry)
                except Exception as exc:
                    self.fail(f"create_registry purge failed: {exc!r}")
                self.assertFalse(
                    os.path.lexists(old_json),
                    "expired registry json must be removed")
                self.assertFalse(
                    os.path.lexists(old_lock),
                    "expired registry lock must be removed")
                try:
                    rcpt.remove_registry(self.h.r_domain, new_sid)
                except Exception as exc:
                    self.fail(f"trigger registry cleanup failed: {exc!r}")
        self.assertEqual(self.lock_files(), [],
                         "leftover registry lock files remain")
        data = self.dispatch_ok(text="new task after cleanup")
        sid = data["shortid"]
        rc, out, err = self.done_r(sid, "new task works")
        self.assertEqual(rc, 0, (out, err))
        self.claim_ok(sid, summary="new task works")

    def test_p3_expiry_thresholds_and_kept_entries(self):
        rcpt = self.receipt_mod()
        now = time.time()
        entries = {
            "keep_recent": self.entry_template(
                status="registered", now=now, expires_at=now - 30.0),
            "drop_recent": self.entry_template(
                status="registered", now=now, expires_at=now - 61.0),
            "keep_submitted": self.entry_template(
                status="submitted", now=now, expires_at=now - 120.0),
            "drop_submitted": self.entry_template(
                status="submitted", now=now, expires_at=now - 3601.0),
        }
        for name, entry in entries.items():
            try:
                rcpt.create_registry(self.h.r_domain, entry)
                rcpt.cas_status(self.h.r_domain, entry["sid"],
                                entry["status"], entry["status"])
            except Exception as exc:
                self.fail(f"setup entry {name} failed: {exc!r}")
        trigger = self.entry_template(status="registered", now=now)
        try:
            rcpt.create_registry(self.h.r_domain, trigger)
        except Exception as exc:
            self.fail(f"purge trigger failed: {exc!r}")
        for name in ("keep_recent", "keep_submitted"):
            sid = entries[name]["sid"]
            path = self.h.r_registry_path(sid)
            self.assertTrue(os.path.isfile(path),
                            f"{name} must not be purged")
            self.assertTrue(os.path.isfile(path + ".lock"),
                            f"{name} lock must be kept")
        for name in ("drop_recent", "drop_submitted"):
            sid = entries[name]["sid"]
            path = self.h.r_registry_path(sid)
            self.assertFalse(os.path.lexists(path),
                             f"{name} must be purged")
            self.assertFalse(os.path.lexists(path + ".lock"),
                             f"{name} lock must be purged with json")
        try:
            rcpt.remove_registry(self.h.r_domain, trigger["sid"])
        except Exception:
            pass

    def test_p3_expiry_cleanup_skips_locked_entry_without_stall(self):
        rcpt = self.receipt_mod()
        now = time.time()
        entry = self.entry_template(status="registered", now=now,
                                    expires_at=now - 100.0)
        try:
            rcpt.create_registry(self.h.r_domain, entry)
            rcpt.cas_status(self.h.r_domain, entry["sid"],
                            "registered", "registered")
        except Exception as exc:
            self.fail(f"setup locked entry failed: {exc!r}")
        sid = entry["sid"]
        path = self.h.r_registry_path(sid)
        lock_path = path + ".lock"
        trigger = self.entry_template(status="registered", now=now)
        mono_state = {"n": 0}

        def fast_mono():
            mono_state["n"] += 1
            return 0.0 if mono_state["n"] == 1 else 100.0

        start = time.monotonic()
        try:
            with rcpt._registry_lock(self.h.r_receipts, sid):
                with mock.patch.object(RP.time, "monotonic",
                                       side_effect=fast_mono):
                    rcpt.create_registry(self.h.r_domain, trigger)
        except Exception as exc:
            self.fail(f"locked purge run raised {exc!r}")
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, 2.0,
                        f"locked purge stalled for {elapsed:.2f}s")
        self.assertTrue(os.path.isfile(path),
                        "locked registry json must not be removed")
        self.assertTrue(os.path.isfile(lock_path),
                        "locked registry lock must not be removed")
        try:
            rcpt.remove_registry(self.h.r_domain, trigger["sid"])
        except Exception:
            pass

    def test_p3_purge_skips_corrupt_and_unsafe_registry_files(self):
        rcpt = self.receipt_mod()
        now = time.time()
        corrupt_sid = "a" * 12
        unsafe_sid = "b" * 12
        corrupt = os.path.join(self.h.r_receipts, corrupt_sid + ".json")
        unsafe = os.path.join(self.h.r_receipts, unsafe_sid + ".json")
        os.makedirs(self.h.r_receipts, mode=0o700, exist_ok=True)
        os.chmod(self.h.r_receipts, 0o700)
        with open(corrupt, "wb") as fh:
            fh.write(b"{bad")
        os.chmod(corrupt, 0o600)
        unsafe_entry = self.entry_template(
            sid=unsafe_sid, status="registered", now=now,
            expires_at=now - 100.0)
        with open(unsafe, "w", encoding="utf-8") as fh:
            json.dump(unsafe_entry, fh)
        os.chmod(unsafe, 0o644)
        trigger = self.entry_template(status="registered", now=now)
        try:
            rcpt.create_registry(self.h.r_domain, trigger)
        except Exception as exc:
            self.fail(f"purge trigger failed: {exc!r}")
        self.assertTrue(os.path.lexists(corrupt),
                        "corrupt registry file must not be removed")
        self.assertTrue(os.path.lexists(unsafe),
                        "unsafe registry file must not be removed")
        try:
            rcpt.remove_registry(self.h.r_domain, trigger["sid"])
        except Exception:
            pass

    def test_p3_remove_registry_cleans_orphan_lock_when_json_gone(self):
        rcpt = self.receipt_mod()
        data = self.dispatch_ok()
        sid = data["shortid"]
        try:
            rcpt.cas_status(self.h.r_domain, sid,
                            "registered", "registered")
        except Exception as exc:
            self.fail(f"cas_status setup failed: {exc!r}")
        path = self.h.r_registry_path(sid)
        lock_path = path + ".lock"
        self.assertTrue(os.path.isfile(lock_path))
        os.remove(path)
        self.assertTrue(os.path.isfile(lock_path))
        try:
            removed = rcpt.remove_registry(self.h.r_domain, sid)
        except Exception as exc:
            self.fail(f"remove_registry raised {exc!r}")
        self.assertTrue(removed)
        self.assertFalse(os.path.lexists(lock_path),
                         "orphan registry lock must be cleaned")

    def test_p3_remove_registry_preserves_expected_ref_contract(self):
        rcpt = self.receipt_mod()
        entry = self.new_registry_entry(rcpt)
        sid = entry["sid"]
        path = self.h.r_registry_path(sid)
        raised = None
        try:
            rcpt.remove_registry(self.h.r_domain, sid,
                                 expected_ref="f" * 32)
        except rcpt.ReceiptError as exc:
            raised = exc
        except Exception as exc:
            self.fail(f"unexpected exception: {exc!r}")
        self.assertIsInstance(raised, rcpt.ReceiptError)
        self.assertEqual(getattr(raised, "code", None), "E_ROUTE_DENIED")
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(rcpt.remove_registry(
            self.h.r_domain, sid, expected_ref=entry["ref"]))
        self.assertFalse(os.path.lexists(path))
        self.assertFalse(os.path.lexists(path + ".lock"))
        self.assertTrue(rcpt.remove_registry(self.h.r_domain, "c" * 12))


if __name__ == "__main__":
    unittest.main()
