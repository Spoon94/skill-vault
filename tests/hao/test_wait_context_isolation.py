"""R2-B: explicit wait contexts, dependency wiring, and call isolation."""
import contextlib
import io
import json
import os
import sys
import subprocess
import types
import unittest
from importlib.machinery import SourceFileLoader
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
WAIT_PATH = os.path.join(HERE, "..", "..", "hao", "scripts", "waiting.py")
HAO_PATH = os.path.join(HERE, "..", "..", "hao", "scripts", "hao")

from hao_test_guard import install_offline_guard, restore_real_herdr  # noqa: E402


def _load_waiting():
    loader = SourceFileLoader("waiting_isolation_under_test", WAIT_PATH)
    mod = types.ModuleType(loader.name)
    loader.exec_module(mod)
    return mod


def _load_hao():
    loader = SourceFileLoader("hao", HAO_PATH)
    hao = types.ModuleType(loader.name)
    loader.exec_module(hao)
    install_offline_guard(hao)
    return hao


class TestWaitCoreContexts(unittest.TestCase):
    def test_classes_fresh_state_readonly_and_set_global_allowlist(self):
        w = _load_waiting()
        for name in ("WaitState", "CommandOutcome", "WaitConfig", "WaitContext",
                     "Clock", "Transport", "Store", "Policy", "WaitDeps"):
            self.assertTrue(hasattr(w, name), name)
        a, b = w.WaitState(), w.WaitState()
        self.assertIsNone(a._LAST_PANE_TEXT)
        self.assertFalse(a._LAST_PANE_VISIBLE)
        self.assertFalse(a._CONFIRM_DEEP)
        self.assertIsNone(a._WAIT_DIAG)
        self.assertFalse(a._WAIT_MISSING_DONE)
        self.assertFalse(a._LEDGER_WARNED)
        self.assertIsNone(a._WAIT_COMMITTED_RESULT)
        a._WAIT_PANE = "wA:p1"
        a._LAST_PANE_TEXT = "screen-A"
        a._WAIT_GUARD_RC = 5
        self.assertIsNone(b._WAIT_PANE)
        self.assertIsNone(b._LAST_PANE_TEXT)
        self.assertIsNone(b._WAIT_GUARD_RC)
        o, o2 = w.CommandOutcome(_JSON_OUTPUT=True), w.CommandOutcome()
        self.assertTrue(o._JSON_OUTPUT)
        self.assertFalse(o._JSON_HANDLED)
        self.assertIsNone(o._POLICY_ERROR)
        self.assertFalse(o._DONE_RELOCATED_SKIP_TIDY)
        self.assertFalse(o2._JSON_OUTPUT)
        with self.assertRaises(AttributeError):
            o._JSON_OUTPUT = False
        cfg = w.WaitConfig()
        self.assertEqual(cfg.FAST_PATH_SECONDS, 30)
        self.assertEqual(cfg.FILE_GRACE_SECONDS, 5)
        self.assertEqual(cfg.MISSING_RECORD_GRACE_SECONDS, 10)
        self.assertEqual(cfg.RESPONSE_WARN_S, 15)
        self.assertEqual(cfg.SETTLED_SCAN_INTERVAL, 2)
        with self.assertRaises(AttributeError):
            cfg.FAST_PATH_SECONDS = 1
        deps = w.WaitDeps(clock=w.Clock(time=lambda: 101.0,
                                        monotonic=lambda: 7.0,
                                        sleep=lambda _s: None),
                          transport=w.Transport(run_herdr=lambda a, m=None: (0, "{}", ""),
                                                current_state=lambda t, m=None: "idle",
                                                pane_width=lambda p, m=None: 80,
                                                safe_read=lambda s, p: "body"),
                          store=w.Store(load_module=lambda n, f: SimpleNamespace(name=n)),
                          policy=w.Policy(_roles=lambda: ["reviewer"]))
        ctx = w.WaitContext(a, o, cfg, deps)
        ctx_b = w.WaitContext(b, o2, cfg, deps)
        self.assertEqual(ctx._WAIT_PANE, "wA:p1")
        self.assertEqual(ctx.time.time(), 101.0)
        self.assertEqual(ctx.time.monotonic(), 7.0)
        self.assertEqual(ctx.current_state("x"), "idle")
        self.assertEqual(ctx.pane_width("x"), 80)
        self.assertEqual(ctx._roles(), ["reviewer"])
        self.assertEqual(ctx._load_module("n", "f").name, "n")
        ctx.set_global("_WAIT_COMMITTED_RESULT", {"A": 1})
        self.assertEqual(a._WAIT_COMMITTED_RESULT, {"A": 1})
        self.assertIsNone(b._WAIT_COMMITTED_RESULT)
        with self.assertRaises(AttributeError):
            ctx.set_global("run_herdr", object())
        with self.assertRaises(AttributeError):
            ctx._WAIT_DIAG = "mutate"
        with self.assertRaises(TypeError):
            ctx["_WAIT_DIAG"] = "mutate"
        with self.assertRaises(AttributeError):
            ctx.outcome = o2

    def test_isolated_timeout_guard_errors_warnings_and_committed(self):
        w = _load_waiting()
        def make():
            return w.WaitContext(
                w.WaitState(), w.CommandOutcome(), w.WaitConfig(),
                w.WaitDeps(clock=w.Clock(time=lambda: 1.0),
                           transport=w.Transport(),
                           store=w.Store(),
                           policy=w.Policy()))
        a, b = make(), make()
        a.set_global("_WAIT_PANE", "A:pane")
        b.set_global("_WAIT_PANE", "B:pane")
        w._wait_timeout(a, True, "done", 5, True)
        self.assertIn("A:pane", a._WAIT_DIAG)
        self.assertTrue(a._WAIT_MISSING_DONE)
        self.assertIsNone(b._WAIT_DIAG)
        self.assertFalse(b._WAIT_MISSING_DONE)
        b._set_error("B timeout")
        b._policy_fail("E_ROUTE_DENIED")
        self.assertEqual(a.outcome._ERROR_DETAIL, None)
        self.assertIsNone(a.outcome._POLICY_ERROR)
        self.assertEqual(b.outcome._ERROR_DETAIL, "policy blocked")
        self.assertEqual(b.outcome._POLICY_ERROR["error_code"],
                         "E_ROUTE_DENIED")
        with contextlib.redirect_stderr(io.StringIO()) as err_a:
            w._ledger_warn(a, RuntimeError("A ledger"))
        self.assertTrue(a._LEDGER_WARNED)
        self.assertFalse(b._LEDGER_WARNED)
        self.assertIn("A ledger", err_a.getvalue())
        a.set_global("_WAIT_READ_GUARD", lambda: 5)
        b.set_global("_WAIT_READ_GUARD", lambda: 6)
        self.assertEqual(w._wait_read_guard_rc(a), 5)
        self.assertEqual(w._wait_read_guard_rc(b), 6)
        a.set_global("_WAIT_COMMITTED_RESULT", {"summary": "A done"})
        b.set_global("_WAIT_COMMITTED_RESULT", {"summary": "B done"})
        self.assertEqual(a._WAIT_COMMITTED_RESULT, {"summary": "A done"})
        self.assertEqual(b._WAIT_COMMITTED_RESULT, {"summary": "B done"})

    def test_embed_b_during_a_transport_and_lock_callbacks(self):
        w = _load_waiting()
        events = []

        def make(calls):
            def run_herdr(args, machine=None):
                calls.append(list(args))
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": "working",
                    "state_change_seq": 1}}}), ""
            return w.WaitContext(
                w.WaitState(), w.CommandOutcome(), w.WaitConfig(),
                w.WaitDeps(
                    clock=w.Clock(time=lambda: 10.0,
                                  monotonic=lambda: 2.0,
                                  sleep=lambda s: calls.append(["sleep", s])),
                    transport=w.Transport(run_herdr=run_herdr,
                                          current_state=lambda t, m=None: "idle",
                                          pane_width=lambda p, m=None: 80,
                                          safe_read=lambda s, p: "body"),
                    store=w.Store(_load_module=lambda n, f: SimpleNamespace(
                        name=n)),
                    policy=w.Policy(_herdr_err_code=lambda e: None)))
        calls_a, calls_b = [], []
        ctx_a = make(calls_a)
        ctx_b = make(calls_b)
        ctx_a.set_global("_WAIT_PANE", "A:pane")
        ctx_b.set_global("_WAIT_PANE", "B:pane")

        orig_run = ctx_a.deps.transport

        def wrap_run(args, machine=None):
            calls_a.append(list(args))
            # Embed B while A is in transport: B times out/denies and
            # records its own diagnostic/outcome/committed result.
            ctx_b.set_global("_WAIT_PANE", "B:inner")
            w._wait_timeout(ctx_b, True, "idle", 9, True)
            ctx_b._set_error("B refused")
            ctx_b._policy_fail("E_ROUTE_DENIED")
            ctx_b.set_global("_WAIT_COMMITTED_RESULT", {"B": True})
            w._ledger_warn(ctx_b, RuntimeError("B ledger"))
            return 0, json.dumps({"result": {"agent": {
                "agent_status": "working",
                "state_change_seq": 2}}}), ""

        ctx_a.deps.transport = w.Transport(run_herdr=wrap_run,
                                           current_state=lambda t, m=None: "idle",
                                           pane_width=lambda p, m=None: 80,
                                           safe_read=lambda s, p: "body")
        rc, status, agent = w._agent_status_gate(
            ctx_a, "A:pane", None, False, False)
        self.assertIsNone(rc)
        self.assertEqual(status, "working")
        self.assertEqual(calls_a, [["agent", "get", "A:pane"]])
        self.assertEqual(ctx_a._WAIT_PANE, "A:pane")
        self.assertIsNone(ctx_a._WAIT_DIAG)
        self.assertFalse(ctx_a._WAIT_MISSING_DONE)
        self.assertIsNone(ctx_a._WAIT_COMMITTED_RESULT)
        self.assertFalse(ctx_a._LEDGER_WARNED)
        self.assertIsNone(ctx_a.outcome._ERROR_DETAIL)
        self.assertIsNone(ctx_a.outcome._POLICY_ERROR)
        self.assertEqual(ctx_b._WAIT_PANE, "B:inner")
        self.assertIn("B:inner", ctx_b._WAIT_DIAG)
        self.assertTrue(ctx_b._WAIT_MISSING_DONE)
        self.assertEqual(ctx_b._WAIT_COMMITTED_RESULT, {"B": True})
        self.assertTrue(ctx_b._LEDGER_WARNED)
        self.assertEqual(ctx_b.outcome._POLICY_ERROR["error_code"],
                         "E_ROUTE_DENIED")
        # Reverse order: embed A inside B's guard callback.
        seen = {}
        ctx_b.deps.transport = orig_run
        ctx_b.set_global("_WAIT_READ_GUARD", lambda: 6)
        ctx_a.set_global("_WAIT_READ_GUARD",
                         lambda: (w._wait_timeout(ctx_b, False, "working", 7, False),
                                  8)[1])
        self.assertEqual(w._wait_read_guard_rc(ctx_a), 8)
        self.assertEqual(ctx_a._WAIT_GUARD_RC, 8)
        self.assertEqual(w._wait_read_guard_rc(ctx_b), 6)
        self.assertEqual(ctx_b._WAIT_GUARD_RC, 6)

    def test_two_clocks_ledgers_and_transports_do_not_cross(self):
        w = _load_waiting()
        clock_a = w.Clock(monotonic=lambda: 1.0, time=lambda: 11.0,
                          sleep=lambda s: None)
        clock_b = w.Clock(monotonic=lambda: 2.0, time=lambda: 22.0,
                          sleep=lambda s: None)
        ledger_a = SimpleNamespace(name="A")
        ledger_b = SimpleNamespace(name="B")
        store_a = w.Store(load_module=lambda n, f: ledger_a)
        store_b = w.Store(load_module=lambda n, f: ledger_b)
        calls = {"a": [], "b": []}

        def run_a(args, machine=None):
            calls["a"].append(list(args))
            return 0, json.dumps({"result": {"agent": {
                "agent_status": "idle"}}}), ""

        def run_b(args, machine=None):
            calls["b"].append(list(args))
            return 0, json.dumps({"result": {"agent": {
                "agent_status": "blocked"}}}), ""

        ctx_a = w.WaitContext(
            w.WaitState(), w.CommandOutcome(), w.WaitConfig(),
            w.WaitDeps(clock=clock_a,
                       transport=w.Transport(run_herdr=run_a),
                       store=store_a,
                       policy=w.Policy(_herdr_err_code=lambda e: None)))
        ctx_b = w.WaitContext(
            w.WaitState(), w.CommandOutcome(), w.WaitConfig(),
            w.WaitDeps(clock=clock_b,
                       transport=w.Transport(run_herdr=run_b),
                       store=store_b,
                       policy=w.Policy(_herdr_err_code=lambda e: None)))
        self.assertEqual(ctx_a.time.time(), 11.0)
        self.assertEqual(ctx_b.time.time(), 22.0)
        self.assertEqual(ctx_a.time.monotonic(), 1.0)
        self.assertEqual(ctx_b.time.monotonic(), 2.0)
        self.assertEqual(ctx_a._load_module("x", "y").name, "A")
        self.assertEqual(ctx_b._load_module("x", "y").name, "B")
        rc_a, st_a, _ = w._agent_status_gate(ctx_a, "A", None, False, False)
        rc_b, st_b, _ = w._agent_status_gate(ctx_b, "B", None, False, False)
        self.assertEqual((rc_a, st_a), (None, "idle"))
        self.assertEqual((rc_b, st_b), (5, "blocked"))
        self.assertEqual(calls["a"], [["agent", "get", "A"]])
        self.assertEqual(calls["b"], [["agent", "get", "B"]])


class TestHaoContextWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hao = _load_hao()
        cls.w = cls.hao._waiting_mod()

    def test_late_patch_visibility_for_transport_clock_loader_and_review(self):
        hao = self.hao
        ctx = hao._make_wait_context()
        calls = []

        def run_herdr(args, machine=None):
            calls.append(("herdr", args, machine))
            return 0, "{}", ""

        with mock.patch.object(hao, "run_herdr", new=run_herdr):
            self.assertIs(ctx.run_herdr, run_herdr)
            self.assertEqual(ctx.run_herdr(["pane", "read", "x"], "m"),
                             (0, "{}", ""))
        self.assertEqual(calls, [("herdr", ["pane", "read", "x"], "m")])
        self.assertIs(ctx.run_herdr, hao.run_herdr)

        fake_time = SimpleNamespace(
            monotonic=lambda: 123.0, time=lambda: 456.0,
            sleep=lambda s: calls.append(("sleep", s)))
        with mock.patch.object(hao, "time", fake_time):
            self.assertEqual(ctx.time.monotonic(), 123.0)
            self.assertEqual(ctx.time.time(), 456.0)
            ctx.time.sleep(0.5)
        self.assertIn(("sleep", 0.5), calls)
        self.assertNotEqual(ctx.time.time(), 456.0)

        orig_loader = hao._load_module
        fake_loader = lambda name, filename: SimpleNamespace(
            name=name, filename=filename)
        with mock.patch.object(hao, "_load_module", new=fake_loader):
            self.assertIs(ctx._load_module, hao._load_module)
            self.assertEqual(ctx._load_module("n", "f.py").name, "n")
        self.assertIs(ctx._load_module, orig_loader)

        fake_review = lambda *a, **k: ("reviewed", a, k)
        with mock.patch.object(hao, "_prepare_claim_review",
                               new=fake_review):
            self.assertEqual(ctx._prepare_claim_review("x", 1),
                             ("reviewed", ("x", 1), {}))
        self.assertNotEqual(ctx._prepare_claim_review("x", 1)[0],
                            "reviewed")

    def test_consecutive_wait_commands_fresh_state_and_missing_done(self):
        hao = self.hao
        seen = []
        outputs = []
        calls = {"n": 0}

        def fake_wait(*args, **kwargs):
            calls["n"] += 1
            seen.append(calls["n"])
            if calls["n"] == 1:
                hao._WAIT_MISSING_DONE = True
            return 4

        def run():
            out = io.StringIO()
            with mock.patch.object(hao, "_wait_sentinel", side_effect=fake_wait), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = hao.main(["wait", "w2:p9", "aabbccddeeff",
                               "--timeout", "1", "--json"])
            return rc, out.getvalue()

        rc1, out1 = run()
        rc2, out2 = run()
        self.assertEqual((rc1, rc2), (4, 4))
        self.assertEqual(seen, [1, 2])
        p1 = json.loads(out1.strip().splitlines()[-1])
        p2 = json.loads(out2.strip().splitlines()[-1])
        self.assertTrue(p1.get("suspected_missing_done"))
        self.assertNotIn("suspected_missing_done", p2)

    def test_production_sources_have_no_globals_ctx_or_exec(self):
        hao_src = open(HAO_PATH, encoding="utf-8").read()
        wait_src = open(WAIT_PATH, encoding="utf-8").read()
        self.assertNotIn("_NamespaceCtx(globals())", hao_src)
        self.assertNotIn("_NamespaceCtx(globals())", wait_src)
        self.assertNotIn("exec(", hao_src)
        self.assertNotIn("getattr(globals", hao_src)
        self.assertNotIn("globals()[name]", hao_src)




def _load_fresh_hao():
    loader = SourceFileLoader("hao_wait_guards_fresh", HAO_PATH)
    hao = types.ModuleType(loader.name)
    hao.__file__ = HAO_PATH
    loader.exec_module(hao)
    install_offline_guard(hao)
    return hao


def _wait_json(hao, pane="w2:p9", timeout=10):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = hao.main(["wait", pane, "aabbccddeeff",
                       "--timeout", str(timeout), "--json"])
    return rc, json.loads(out.getvalue())


class TestWaitOutcomeGuards(unittest.TestCase):
    def _prepare_hao(self):
        hao = _load_fresh_hao()
        fake_time = SimpleNamespace(monotonic=lambda: 100.0,
                                    time=lambda: 100.0,
                                    sleep=lambda _s: (_ for _ in ()).throw(
                                        AssertionError("unexpected sleep")))
        patches = [
            mock.patch.object(hao, "time", fake_time),
            mock.patch.object(hao, "_arm_wait_alarm", lambda end: None),
            mock.patch.object(hao, "_pull_policy_state", lambda: "absent"),
            mock.patch.object(hao, "_capture_trust_caller_entry",
                              lambda *a: None),
            mock.patch.object(hao, "_explicit_name_local_precheck",
                              lambda *a: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return hao

    def test_committed_result_survives_pre_output_timeout_once(self):
        hao = self._prepare_hao()
        hao.run_herdr = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("unexpected herdr"))
        waiting = hao._waiting_mod()
        payload = {"status": "done", "synthetic": True}
        events = []

        def claim(ctx, *args, **kwargs):
            ctx.set_global("_WAIT_COMMITTED_RESULT", payload)
            events.append("committed")
            return payload

        def late_once(cmd, args, **kwargs):
            self.assertEqual(cmd, "wait")
            self.assertEqual(events, ["committed"])
            events.append("before_output")
            hao._post_state_change = lambda *a, **kw: None
            raise hao._WaitBudgetExpired()

        with mock.patch.object(waiting, "cmd_wait", claim), \
                mock.patch.object(hao, "_post_state_change", late_once):
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = hao.main(["wait", "w2:p9", "aabbccddeeff",
                               "--timeout", "10", "--json"])
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        self.assertEqual(json.loads(out.getvalue()), payload)
        self.assertEqual(events, ["committed", "before_output"])

    def test_pull_send_receives_single_call_herdr_deadline(self):
        hao = self._prepare_hao()
        waiting = hao._waiting_mod()
        restore_real_herdr(hao)
        pull = hao._pull_module()
        time_patch = mock.patch.object(pull, "time", hao.time)
        time_patch.start()
        self.addCleanup(time_patch.stop)
        fake_signal = SimpleNamespace(
            SIGTERM=15, SIGHUP=1, getsignal=lambda sig: None,
            signal=lambda sig, handler: None)
        observed = {}

        class Process:
            returncode = 0

            def __init__(self, argv, **kwargs):
                observed["argv"] = argv

            def communicate(self, timeout):
                observed["timeout"] = timeout
                return "synthetic", ""

            def poll(self):
                return self.returncode

        def transport(ctx, machine, entry, req, timeout, deadline):
            observed["step_end"] = deadline
            observed["call_end"] = hao._HERDR_CALL_DEADLINE.get()
            rc, text, err = ctx.run_herdr(
                ["pane", "read", "synthetic"], machine)
            self.assertEqual((rc, text, err), (0, "synthetic", ""))
            return {"status": "done"}

        def probe(ctx, *args, **kwargs):
            self.assertEqual(hao.time.monotonic(), 100.0)
            self.assertEqual(hao._WAIT_BUDGET_END.get(), 119.0)
            return pull._send(ctx, "stub", {}, {}, 5.0)

        with mock.patch.object(hao, "signal", fake_signal), \
                mock.patch.object(waiting, "cmd_wait", probe), \
                mock.patch.object(pull, "_send_with_deadline", transport), \
                mock.patch.object(subprocess, "Popen", Process):
            rc, data = _wait_json(hao, timeout=19)
        self.assertEqual(rc, 0)
        self.assertEqual(data, {"status": "done"})
        self.assertEqual(observed.get("step_end"), 105.0)
        self.assertEqual(observed.get("call_end"), 105.0)
        self.assertEqual(observed.get("timeout"), 5)
        self.assertIsNone(hao._HERDR_CALL_DEADLINE.get())
        self.assertIsNone(hao._WAIT_BUDGET_END.get())

    def test_nested_main_and_direct_wait_diagnostics_stay_isolated(self):
        hao = self._prepare_hao()
        hao.run_herdr = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("unexpected herdr"))
        waiting = hao._waiting_mod()
        seen = {}

        def inner_timeout(b, *args, **kwargs):
            b.set_global("_WAIT_PANE", "B")
            return waiting._wait_timeout(b, True, "idle", 2, True)

        def outer_timeout(a, *args, **kwargs):
            with mock.patch.object(waiting, "cmd_wait", inner_timeout):
                seen["B_main"] = _wait_json(hao, "w2:p8", 2)
            a.set_global("_WAIT_PANE", "A")
            waiting._wait_timeout(a, False, "working", 10, True)
            a._set_error(a._WAIT_DIAG)
            return 4

        with mock.patch.object(waiting, "cmd_wait", outer_timeout):
            rc1, first = _wait_json(hao)
        b_rc, b_json = seen["B_main"]
        self.assertEqual((rc1, b_rc), (4, 4))
        self.assertTrue(b_json.get("suspected_missing_done"))
        self.assertIn("never observed working", first["error"])
        self.assertNotIn("suspected_missing_done", first)
        self.assertIsNone(getattr(hao, "_WAIT_DIAG", None))

        def inner_deny(b, *args, **kwargs):
            return b._policy_fail("E_ROUTE_DENIED")

        def outer_policy(a, *args, **kwargs):
            seen["before"] = a._POLICY_ERROR
            with mock.patch.object(waiting, "cmd_wait", inner_deny):
                seen["B_direct_rc"] = hao.cmd_wait(
                    "B", "aabbccddeeff", 1)
            seen["after"] = a._POLICY_ERROR
            return 4

        with mock.patch.object(waiting, "cmd_wait", outer_policy):
            rc2, second = _wait_json(hao)
        self.assertEqual((rc2, seen["B_direct_rc"]), (4, 11))
        self.assertIsNone(seen["before"])
        self.assertIsNone(seen["after"])
        self.assertNotEqual(second.get("error"), "policy blocked")

if __name__ == "__main__":
    unittest.main()
