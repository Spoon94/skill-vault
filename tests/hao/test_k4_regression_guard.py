"""F2 regression guards: internal ctx calls and wait-budget timeout detail."""
import ast
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "..", "hao")
WAIT_PATH = os.path.join(SKILL, "scripts", "waiting.py")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

import test_issue43_default_and_cross_tier as T43  # noqa: E402

SID = "aabbccddeeff"


def run_cli(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in
             ("HAO_STATE_DIR", "HERDR_PANE_ID")}
    if env:
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = hao.main(argv)
            except SystemExit as exc:
                rc = exc.code
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        hao._ERROR_DETAIL = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._WAIT_DIAG = None
        hao._WAIT_MISSING_DONE = False
    return rc, out.getvalue(), err.getvalue()


class TestWaitingInternalCtxCalls(unittest.TestCase):
    def test_module_function_calls_pass_ctx_first(self):
        with open(WAIT_PATH, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        top_funcs = {
            node.name for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertIn("cmd_done", top_funcs)
        bad = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if not (isinstance(fn, ast.Name) and fn.id in top_funcs):
                continue
            first = node.args[0] if node.args else None
            if not (isinstance(first, ast.Name) and first.id == "ctx"):
                bad.append((node.lineno, fn.id, ast.unparse(node)))
        self.assertEqual(bad, [])


class TestWaitBudgetTimeoutDetail(unittest.TestCase):
    def test_lifecycle_budget_expiry_keeps_no_record_detail_and_json(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "hao", "tasks")

            def stub(args, machine=None):
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": "idle", "state_change_seq": 0}}}), ""

            with mock.patch.object(hao, "run_herdr", side_effect=stub), \
                    mock.patch.multiple(
                        hao,
                        _sentinel_check=lambda *a, **k: (None, None, False),
                        _sentinel_scan_tail=lambda *a, **k: (None, None),
                        _confirm_sentinel=lambda *a, **k: None):
                started = time.monotonic()
                rc, out, err = run_cli(
                    ["wait", "w2:p9", SID, "--mode", "lifecycle",
                     "--timeout", "1"],
                    {"HAO_STATE_DIR": state})
                elapsed = time.monotonic() - started
            self.assertEqual(rc, 4)
            self.assertIn(
                "no ledger record was ever seen for this task", err)
            self.assertIn("HAO_STATE_DIR", err)
            self.assertNotIn("since dispatch", err)
            self.assertFalse(os.path.exists(state))
            payload = json.loads(out.strip().splitlines()[-1])
            self.assertFalse(payload.get("ok"))
            self.assertEqual(payload.get("exit"), 4)
            self.assertIn(
                "no ledger record was ever seen for this task",
                payload.get("error", ""))
            self.assertNotIn("suspected_missing_done", payload)
            self.assertLess(elapsed, 4.5)

    def test_lifecycle_budget_expiry_reports_suspected_missing_done(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "hao", "tasks")
            os.makedirs(state, mode=0o700, exist_ok=True)
            led = hao._load_module("hao_ledger", "ledger.py")
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": state}):
                led.Ledger().write_running(SID, target="w2:p9")
            gate_calls = []

            def gate(pane, machine, no_agent, accept_unknown,
                     unknown_code=9):
                gate_calls.append(1)
                if len(gate_calls) == 1:
                    return None, "working", {"state_change_seq": 1}
                return None, "idle", {"state_change_seq": 2}

            def stub(args, machine=None):
                if args[:2] == ["pane", "get"]:
                    return 0, json.dumps({
                        "result": {"pane": {"revision": 1}}}), ""
                return 0, json.dumps({"result": {"agent": {
                    "agent_status": "idle", "state_change_seq": 2}}}), ""

            with mock.patch.object(hao, "run_herdr", side_effect=stub), \
                    mock.patch.object(
                        hao, "_agent_status_gate", side_effect=gate), \
                    mock.patch.multiple(
                        hao,
                        _sentinel_check=lambda *a, **k: (None, None, False),
                        _sentinel_scan_tail=lambda *a, **k: (None, None),
                        _confirm_sentinel=lambda *a, **k: None):
                started = time.monotonic()
                rc, out, err = run_cli(
                    ["wait", "w2:p9", SID, "--mode", "lifecycle",
                     "--timeout", "1", "--json"],
                    {"HAO_STATE_DIR": state})
                elapsed = time.monotonic() - started
            self.assertEqual(rc, 4)
            self.assertIn(
                "agent_status=idle, observed working since dispatch", err)
            payload = json.loads(out.strip().splitlines()[-1])
            self.assertFalse(payload.get("ok"))
            self.assertEqual(payload.get("exit"), 4)
            self.assertIn(
                "agent_status=idle, observed working since dispatch",
                payload.get("error", ""))
            self.assertTrue(payload.get("suspected_missing_done"))
            self.assertLess(elapsed, 4.5)


class TestCmdDoneCrossLedgerRecursion(T43.Issue43Case):
    def test_done_relocates_and_recurses_with_ctx(self):
        fake_tmp = os.path.join(
            os.path.dirname(os.path.realpath(self.state)), "fake-tmp-f2")
        os.makedirs(fake_tmp, mode=0o700, exist_ok=True)
        with mock.patch("tempfile.gettempdir", return_value=fake_tmp):
            w = self.seed_into_state()
            peer_dir = os.path.join(
                os.path.dirname(os.path.realpath(self.state)),
                "peer-custom-tasks-f2")
            os.makedirs(peer_dir, mode=0o700, exist_ok=True)
            os.chmod(peer_dir, 0o700)
            rc_a, out_a, err_a = self.run_env(
                w, ["ask", "w1:p2", "f2 cross ledger done", "--json"],
                "w1:p1")
            self.assertEqual(rc_a, 0, (out_a, err_a))
            rec = [r for r in self.controlled_records()
                   if r.get("record_kind") == "cross_tier_downlink"][-1]
            sid = rec.get("shortid") or rec.get("_shortid")
            rc_d, out_d, err_d = self.run_world(
                w, ["done", sid, "--summary", "f2 cross-dir reply works",
                    "--json"],
                env={"HERDR_PANE_ID": "w1:p2",
                     "HAO_STATE_DIR": peer_dir,
                     "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_d, 0, (out_d, err_d))
            self.assertFalse(
                os.path.exists(os.path.join(peer_dir, sid + ".json")))
            rc_w, out_w, err_w = self.run_world(
                w, ["wait", "w1:p2", rec["token"], "--timeout", "1",
                    "--json"],
                env={"HERDR_PANE_ID": "w1:p1",
                     "HAO_STATE_DIR": self.state,
                     "HAO_EGRESS_CONFIG": None})
            self.assertEqual(rc_w, 0, (out_w, err_w))
            self.assertIn("f2 cross-dir reply works", out_w)


if __name__ == "__main__":
    unittest.main()
