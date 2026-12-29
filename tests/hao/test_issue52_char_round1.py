"""Issue #52 round-1 characterization: doctor, process clock, and elapsed checks."""
import contextlib
import io
import json
import os
import tempfile
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_HAO_PATH = os.path.join(_HERE, "..", "..", "hao", "scripts", "hao")
_loader = SourceFileLoader("hao", _HAO_PATH)
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

BASELINE_CHECKS = [
    "profile_reachable",
    "trusted_labels_and_presence",
    "trusted_pane_width_ge_80",
    "read_source_recent_unwrapped",
    "egress_config_valid",
    "session_audit_writable",
    "os_profile_isolation",
]
DOCTOR_CHECK_NAMES = ["python3", "herdr", "HERDR_ENV", "state dir", "ledger"]


def _sample(observed_at=100.0, agent_elapsed=10.0, shell_elapsed=20.0,
            **changes):
    sample = {
        "agent_pid": 4100,
        "agent_start": "start-a",
        "shell_pid": 4000,
        "shell_start": "start-s",
        "observed_at": observed_at,
        "agent_elapsed": agent_elapsed,
        "shell_elapsed": shell_elapsed,
    }
    sample.update(changes)
    return sample


class TestIssue52CharRound1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.trust = os.path.join(self.tmp.name, "trust")
        self.env = {
            "HAO_STATE_DIR": self.state,
            "HAO_TRUST_DIR": self.trust,
            "HOME": os.path.join(self.tmp.name, "home"),
            "TMPDIR": os.path.join(self.tmp.name, "tmp"),
            "XDG_STATE_HOME": os.path.join(self.tmp.name, "xdg"),
            "HERDR_ENV": "1",
            "HERDR_PANE_ID": None,
        }
        for key in ("HOME", "TMPDIR", "XDG_STATE_HOME"):
            os.makedirs(self.env[key], mode=0o700, exist_ok=True)
        self.run = types.SimpleNamespace(
            returncode=0, stdout="Python 3.9.6\n", stderr="")

    def _version_run(self, argv, *args, **kwargs):
        text = ("Python 3.9.6\n" if argv[0] == "python3"
                else "herdr 0.9.5\n")
        return types.SimpleNamespace(returncode=0, stdout=text, stderr="")

    def _herdr(self, args, machine=None):
        a = list(args)
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps({"result": {"machines": []}}), ""
        if a[:2] in (["pane", "list"], ["agent", "list"]):
            key = "panes" if a[0] == "pane" else "agents"
            return 0, json.dumps({"result": {key: []}}), ""
        if a[:3] == ["pane", "read", "--help"]:
            return 0, "Options: --source recent-unwrapped --lines N", ""
        return 0, "{}", ""

    def _run_main(self, argv):
        saved = {k: os.environ.get(k) for k in self.env}
        for key, value in self.env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        out, err = io.StringIO(), io.StringIO()
        try:
            with mock.patch.object(hao.subprocess, "run",
                                   side_effect=self._version_run), \
                    mock.patch.object(hao, "run_herdr",
                                      side_effect=self._herdr), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = hao.main(argv)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False
        return rc, out.getvalue(), err.getvalue()

    def test_normal_doctor_json_check_names_unchanged(self):
        rc, out, err = self._run_main(["doctor", "--json"])
        self.assertEqual(rc, 0, (out, err))
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual([c["name"] for c in payload["checks"]],
                         DOCTOR_CHECK_NAMES)
        ledger = payload["checks"][-1]
        self.assertEqual(set(ledger), {"name", "ok", "removed", "kept"})
        self.assertEqual(ledger["removed"], 0)
        self.assertEqual(ledger["kept"], 0)

    def test_doctor_boundary_checks_unchanged(self):
        rc, out, err = self._run_main(["doctor", "--json", "--boundary"])
        self.assertEqual(rc, 0, (out, err))
        payload = json.loads(out.strip().splitlines()[-1])
        boundary = payload["boundary"]
        self.assertEqual([c["name"] for c in boundary["checks"]],
                         BASELINE_CHECKS)
        self.assertEqual(len(boundary["checks"]), 7)

    def test_compare_process_bindings_legacy_observed_at(self):
        initial = _sample(observed_at=100.0, agent_elapsed=10.0,
                          shell_elapsed=20.0)
        current = _sample(observed_at=102.0, agent_elapsed=12.0,
                          shell_elapsed=22.0)
        self.assertEqual(hao._compare_process_bindings(initial, current),
                         "ok")
        changed = _sample(observed_at=102.0, agent_elapsed=12.0,
                          shell_elapsed=22.0, agent_pid=4101)
        self.assertEqual(hao._compare_process_bindings(initial, changed),
                         "changed")
        regressed = _sample(observed_at=102.0, agent_elapsed=9.0,
                            shell_elapsed=22.0)
        self.assertEqual(hao._compare_process_bindings(initial, regressed),
                         "ambiguous")

    def test_elapsed_consistent_tolerance_boundary(self):
        self.assertTrue(hao._elapsed_consistent(10.0, 15.5, 2.0))
        self.assertFalse(hao._elapsed_consistent(10.0, 15.6, 2.0))
        self.assertFalse(hao._elapsed_consistent(10.0, 9.0, 2.0))
        self.assertFalse(hao._elapsed_consistent(-1, 3.0, 2.0))
        self.assertFalse(hao._elapsed_consistent(True, 3.0, 2.0))

    def test_clock_compat_module_matches_elapsed_rules(self):
        clock = hao._load_module("clock_compat", "clock_compat.py")
        self.assertTrue(clock.valid_elapsed(0))
        self.assertTrue(clock.valid_elapsed(1.5))
        self.assertFalse(clock.valid_elapsed(True))
        self.assertFalse(clock.valid_elapsed(-0.1))
        self.assertFalse(clock.valid_elapsed("1"))
        self.assertTrue(clock.elapsed_consistent(10.0, 15.5, 2.0))
        self.assertFalse(clock.elapsed_consistent(10.0, 15.6, 2.0))
        self.assertFalse(clock.elapsed_consistent(10.0, 9.0, 2.0))

    def test_diagnostics_inspect_ledger_readonly(self):
        diag = hao._load_module("diagnostics", "diagnostics.py")
        state = os.path.join(self.tmp.name, "diag-ledger")
        os.makedirs(state, mode=0o700)
        path = os.path.join(state, "abcd12345678.json")
        rec = {"status": "running", "target": "w2:p9",
               "updated": time.time() - 90000}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
        os.chmod(path, 0o600)

        def snapshot():
            with open(path, "rb") as fh:
                data = fh.read()
            return (sorted(os.listdir(state)), data,
                    os.stat(path).st_mtime_ns, os.stat(state).st_mtime_ns)

        before = snapshot()
        calls = []
        out = diag.inspect_ledger_readonly(
            None, state, lambda rec: calls.append(rec) or True)
        self.assertEqual(out, {"ok": True, "removed": 0, "kept": 1})
        self.assertEqual(len(calls), 1)
        after = snapshot()
        self.assertEqual(before, after)
        out = diag.inspect_ledger_readonly(None, state, lambda rec: False)
        self.assertEqual(out, {"ok": True, "removed": 0, "kept": 0})
        missing = os.path.join(self.tmp.name, "absent-ledger")
        self.assertEqual(diag.inspect_ledger_readonly(None, missing, None),
                         {"ok": True, "removed": 0, "kept": 0})
        bad = os.path.join(self.tmp.name, "not-a-dir")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("x")
        self.assertFalse(diag.inspect_ledger_readonly(None, bad, None)["ok"])


if __name__ == "__main__":
    unittest.main()
