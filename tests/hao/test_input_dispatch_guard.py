"""End-to-end input guard tests for ask dispatch and the prompt send seam."""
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

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "..", "hao")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
REAL_READ_INPUT_SNAPSHOT = hao._read_input_snapshot
install_offline_guard(hao)
import pane_input  # noqa: E402

EMPTY_LINE = "\x1b[0m\x1b[38;2;168;168;168m❯\xa0\x1b[0m"
EMPTY = EMPTY_LINE + "\n"
DRAFT = (EMPTY_LINE
         + "\x1b[38;2;248;248;242mUNSENT-DRAFT-MARKER\x1b[0m\n")
APPROVAL = "Do you want to proceed?\n❯ 1. Yes\n  2. No\n"
PLACEHOLDER = (
    "\x1b[0m\x1b[1m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m›"
    "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m \x1b[0m"
    "\x1b[2m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
    "Ask Codex to do anything\x1b[0m...\n")
UNKNOWN = "just log output\nno input prompt here\n"


class InputGuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.trust = os.path.join(self.tmp.name, "trust")
        self.env = {
            "HAO_STATE_DIR": self.state,
            "HAO_TRUST_DIR": self.trust,
            "HERDR_PANE_ID": None,
            "HERDR_ENV": "1",
            "HAO_EGRESS_CONFIG": None,
            "HOME": self.tmp.name,
            "TMPDIR": self.tmp.name,
        }
        self.calls = []
        self.prompts = []

    def _fake_herdr(self, args, machine=None):
        a = list(args)
        self.calls.append((a, machine))
        if a[:2] == ["pane", "get"]:
            return 0, json.dumps({"result": {"pane": {
                "pane_id": a[2], "label": "", "workspace_id": "w2"}}}), ""
        if a[:2] == ["agent", "get"]:
            return 0, json.dumps({"result": {"agent": {
                "agent": "claude", "agent_status": "idle", "name": "buddy"}}}), ""
        if a[:2] == ["pane", "layout"]:
            pane = a[a.index("--pane") + 1] if "--pane" in a else a[-1]
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane, "rect": {"width": 100}}]}}}), ""
        if a[:2] == ["agent", "prompt"]:
            self.prompts.append((a, machine))
            return 0, "{}", ""
        if a[:2] in (["pane", "read"], ["send-keys"], ["send-text"]):
            return 0, "", ""
        return 0, "{}", ""

    def _run_cli(self, argv, extra_env=None):
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        saved = {k: os.environ.get(k) for k in env}
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        out, err = io.StringIO(), io.StringIO()
        try:
            with mock.patch.object(hao, "run_herdr",
                                   side_effect=self._fake_herdr), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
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
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False
            hao._LEDGER_WARNED = False
        return rc, out.getvalue(), err.getvalue()

    def _ask(self, snapshots):
        reads = []

        def read_snapshot(pane, machine=None):
            reads.append((pane, machine))
            value = snapshots.pop(0) if len(snapshots) > 1 else snapshots[0]
            if isinstance(value, tuple):
                return value
            return 0, value

        with mock.patch.object(hao, "_read_input_snapshot",
                               side_effect=read_snapshot):
            rc, out, err = self._run_cli(
                ["ask", "w2:p9", "ordinary task text", "--json"])
        payload = {}
        lines = [ln for ln in out.splitlines() if ln.strip()]
        if lines:
            try:
                payload = json.loads(lines[-1])
            except Exception:
                payload = {}
        return rc, payload, out, err, reads

    def _assert_no_side_effect_send(self, out, err):
        self.assertEqual(self.prompts, [])
        self.assertFalse(any(c[0][:2] in (["send-keys"], ["send-text"])
                             for c in self.calls))
        blob = out + err
        self.assertNotIn("UNSENT-DRAFT-MARKER", blob)
        self.assertNotIn("Do you want", blob)

    def _running_records(self):
        if not os.path.isdir(self.state):
            return []
        out = []
        for name in os.listdir(self.state):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(self.state, name), encoding="utf-8") as fh:
                rec = json.load(fh)
            if isinstance(rec, dict) and rec.get("status") == "running":
                out.append(rec)
        return out

    def test_draft_blocks_before_side_effects(self):
        rc, payload, out, err, reads = self._ask([DRAFT])
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("error"), "input_not_empty")
        self.assertIn("hao ask: input_not_empty (exit 6)", err)
        self.assertGreaterEqual(len(reads), 1)
        self._assert_no_side_effect_send(out, err)
        self.assertEqual(self._running_records(), [])

    def test_approval_blocks_with_exit_5(self):
        rc, payload, out, err, reads = self._ask([APPROVAL])
        self.assertEqual(rc, 5, (out, err))
        self.assertEqual(payload.get("error"), "approval_pending")
        self.assertIn("hao ask: approval_pending (exit 5)", err)
        self._assert_no_side_effect_send(out, err)
        self.assertEqual(self._running_records(), [])

    def test_unknown_blocks_with_exit_8(self):
        rc, payload, out, err, reads = self._ask([UNKNOWN])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(payload.get("error"), "input_unverified")
        self.assertIn("hao ask: input_unverified (exit 8)", err)
        self._assert_no_side_effect_send(out, err)
        self.assertEqual(self._running_records(), [])

    def test_placeholder_allows_with_two_reads_and_one_prompt(self):
        rc, payload, out, err, reads = self._ask([PLACEHOLDER])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(reads), 2, reads)
        self.assertEqual(len(self.prompts), 1)
        self.assertFalse(any(c[0][:2] in (["send-keys"], ["send-text"])
                             for c in self.calls))

    def test_empty_allows_with_two_reads_and_one_prompt(self):
        rc, payload, out, err, reads = self._ask([EMPTY])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(reads), 2, reads)
        self.assertEqual(len(self.prompts), 1)

    def test_toctou_second_check_draft_blocks_and_cleans_new_record(self):
        rc, payload, out, err, reads = self._ask([EMPTY, DRAFT])
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("error"), "input_not_empty")
        self.assertEqual(len(reads), 2, reads)
        self._assert_no_side_effect_send(out, err)
        self.assertEqual(self._running_records(), [])

    def test_toctou_second_check_approval_blocks(self):
        rc, payload, out, err, reads = self._ask([EMPTY, APPROVAL])
        self.assertEqual(rc, 5, (out, err))
        self.assertEqual(payload.get("error"), "approval_pending")
        self.assertEqual(len(reads), 2, reads)
        self._assert_no_side_effect_send(out, err)
        self.assertEqual(self._running_records(), [])

    def test_toctou_second_check_read_failure_blocks(self):
        rc, payload, out, err, reads = self._ask([EMPTY, (8, None)])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(payload.get("error"), "input_unverified")
        self.assertEqual(len(reads), 2, reads)
        self._assert_no_side_effect_send(out, err)
        self.assertEqual(self._running_records(), [])

    def test_real_read_input_snapshot_issues_visible_ansi_query(self):
        expected = EMPTY
        reads = []

        def herdr(args, machine=None):
            a = list(args)
            reads.append((a, machine))
            if a == ["pane", "read", "w2:p9", "--source", "visible",
                     "--format", "ansi", "--lines", "30"]:
                return 0, expected, ""
            return 8, "", "unexpected"

        with mock.patch.object(hao, "run_herdr", side_effect=herdr):
            rc, text = REAL_READ_INPUT_SNAPSHOT("w2:p9")
        self.assertEqual((rc, text), (0, expected))
        self.assertEqual(reads, [
            (["pane", "read", "w2:p9", "--source", "visible",
              "--format", "ansi", "--lines", "30"], None)])
        ok, lines = pane_input.parse_ansi_lines(text)
        self.assertTrue(ok)
        self.assertEqual("".join(c[0] for c in lines[0]), "❯\xa0")

    def test_read_input_snapshot_failures_and_length_limit(self):
        cases = [
            (lambda *a, **k: (8, "", "offline"), (8, None)),
            (lambda *a, **k: (0, "x" * 131073, ""), (8, None)),
            (lambda *a, **k: (0, None, ""), (8, None)),
            (lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
             (8, None)),
        ]
        for stub, expected in cases:
            with mock.patch.object(hao, "run_herdr", side_effect=stub):
                self.assertEqual(REAL_READ_INPUT_SNAPSHOT("w2:p9"), expected)


if __name__ == "__main__":
    unittest.main()
