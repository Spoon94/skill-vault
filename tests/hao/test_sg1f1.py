"""SG1-F1 targeted adversarial tests: one in-flight task per pane.

Synthetic data only; no real result content is written.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(__file__)
SKILL = os.path.join(HERE, "..", "..", "hao")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

PANE = "w2:p9"
OTHER = "w2:p1"


def run_cli(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in
             ("HAO_STATE_DIR", "HERDR_PANE_ID", "HERDR_ENV",
              "HAO_ABORT_ALLOW", "XDG_CONFIG_HOME")}
    if env:
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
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
        hao._LEDGER_WARNED = False
    return rc, out.getvalue(), err.getvalue()


def ledger():
    return hao._load_module("hao_ledger", "ledger.py")


def seed(sid, pane, mode="sentinel", result_path=None, submit_seq=None):
    fields = {"token": "hao-" + sid + "ff01", "target": pane,
              "mode": mode, "wake": None}
    if result_path:
        fields["result_path"] = result_path
    if submit_seq is not None:
        fields["submit_seq"] = submit_seq
    ledger().Ledger().write_running(sid, **fields)
    return sid


def dispatch_stub(get_status="idle", get_seq=7, on_get=None):
    def stub(args, machine=None):
        if args[:2] == ["agent", "prompt"]:
            return 0, "{}", ""
        if args[:2] == ["agent", "get"]:
            if on_get is not None:
                on_get()
            return 0, json.dumps({"result": {"agent": {
                "agent_status": get_status,
                "state_change_seq": get_seq}}}), ""
        if args[:2] == ["agent", "wait"]:
            return 0, "{}", ""
        return 0, "{}", ""
    return stub


class TestSg1F1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self._saved_state = os.environ.get("HAO_STATE_DIR")
        os.environ["HAO_STATE_DIR"] = self.state
        self.env = {"HAO_STATE_DIR": self.state, "HERDR_PANE_ID": None}

    def tearDown(self):
        if self._saved_state is None:
            os.environ.pop("HAO_STATE_DIR", None)
        else:
            os.environ["HAO_STATE_DIR"] = self._saved_state
        self.tmp.cleanup()

    def test_t1_reask_cancels_old_running_and_notifies_old_waiter(self):
        old = seed("aaaaaaaaaaaa", PANE)
        # dispatch while the old task is being processed (realistic re-ask;
        # also keeps the cancelled tombstone alive for the old waiter)
        with mock.patch.object(hao, "run_herdr",
                               side_effect=dispatch_stub(get_status="working",
                                                         get_seq=7)):
            rc, out, err = run_cli(
                ["ask", PANE, "task2", "--mode", "sentinel", "--json"],
                self.env)
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertNotIn("cancelled", data)
        self.assertEqual(
            ledger().Ledger().get(old)["status"], "cancelled")
        self.assertEqual(
            ledger().Ledger().get(data["shortid"])["status"], "running")
        with mock.patch.object(hao, "run_herdr",
                               side_effect=dispatch_stub()), \
                mock.patch.object(hao, "_sentinel_scan_tail",
                                  return_value=("", None)), \
                mock.patch.object(hao, "_confirm_sentinel",
                                  return_value=None), \
                mock.patch.object(hao, "_finish_sentinel",
                                  return_value={"status": "done"}):
            rcw, _wout, werr = run_cli(
                ["wait", PANE, "--token", old, "--timeout", "2", "--json"],
                self.env)
        self.assertEqual(rcw, 10, werr)
        self.assertIn("superseded by a newer dispatch", werr)

    def test_t2_late_tokenless_done_refuses_and_spares_new_task(self):
        old = seed("aaaaaaaaaaaa", PANE)
        # the new task supersedes the old one through a real dispatch
        with mock.patch.object(hao, "run_herdr",
                               side_effect=dispatch_stub(get_status="working",
                                                         get_seq=7)):
            rca, outa, erra = run_cli(
                ["ask", PANE, "task2", "--mode", "sentinel", "--json"],
                self.env)
        self.assertEqual(rca, 0, erra)
        new = json.loads(outa)["shortid"]
        self.assertEqual(
            ledger().Ledger().get(old).get("superseded_by"), new)
        rc, _out, err = run_cli(["done", "--summary", "LATE-SUMMARY"],
                                dict(self.env, HERDR_PANE_ID=PANE))
        self.assertEqual(rc, 6, err)
        rec = ledger().Ledger().get(new)
        self.assertEqual(rec["status"], "running")
        self.assertIsNone(rec.get("summary"))
        rc2, _o2, _e2 = run_cli(["done", "--token", old, "--summary", "X"],
                                dict(self.env, HERDR_PANE_ID=None))
        self.assertEqual(rc2, 6)

    def test_t3_redispatch_clears_file_and_new_wait_ignores_late_write(self):
        pf = ledger().pane_result_path(PANE)
        os.makedirs(os.path.dirname(pf), exist_ok=True)
        old = seed("aaaaaaaaaaaa", PANE, mode="file", result_path=pf,
                   submit_seq=1)
        with open(pf, "w") as f:
            f.write("STALE-OLD")
        with mock.patch.object(hao, "run_herdr",
                               side_effect=dispatch_stub(get_status="working",
                                                         get_seq=5)):
            rc, out, err = run_cli(["ask", PANE, "task2", "--mode", "file",
                                    "--json"], self.env)
        self.assertEqual(rc, 0, err)
        new = json.loads(out)["shortid"]
        self.assertEqual(
            ledger().Ledger().get(old)["status"], "cancelled")
        self.assertFalse(os.path.exists(pf))
        armed = {"on": False}

        def late_write():
            if armed["on"]:
                with open(pf, "w") as f:
                    f.write("LATE-OLD")

        armed["on"] = True
        with mock.patch.object(hao, "run_herdr",
                               side_effect=dispatch_stub(
                                   get_status="working", get_seq=5,
                                   on_get=late_write)):
            rcw, _wout, werr = run_cli(
                ["wait", PANE, "--token", new, "--mode", "file",
                 "--timeout", "4", "--json"], self.env)
        self.assertEqual(rcw, 4, werr)
        rec_new = ledger().Ledger().get(new)
        self.assertNotEqual(rec_new.get("status"), "done")
        self.assertIsNone(rec_new.get("summary"))

    def test_t5_unrelated_cancellation_does_not_block_tokenless_done(self):
        # audit residual R-a: a plain `hao cancel` on this pane leaves a
        # tombstone; it must not make every later token-less done fail
        old = seed("aaaaaaaaaaaa", PANE)
        ledger().Ledger().cancel(old)
        new = seed("bbbbbbbbbbbb", PANE, submit_seq=5)
        rc, _out, err = run_cli(["done", "--summary", "CURRENT"],
                                dict(self.env, HERDR_PANE_ID=PANE))
        self.assertEqual(rc, 0, err)
        self.assertEqual(ledger().Ledger().get(new)["summary"], "CURRENT")

    def test_t4_dispatch_to_other_pane_leaves_records_untouched(self):
        x = seed("cccccccccccc", OTHER)
        with mock.patch.object(hao, "run_herdr",
                               side_effect=dispatch_stub()):
            rc, out, err = run_cli(
                ["ask", PANE, "task-y", "--mode", "sentinel", "--json"],
                self.env)
        self.assertEqual(rc, 0, err)
        data4 = json.loads(out)
        self.assertNotIn("cancelled", data4)
        self.assertEqual(ledger().Ledger().get(x)["status"], "running")


if __name__ == "__main__":
    unittest.main()
