"""End-to-end input guard tests for ask dispatch and the prompt send seam."""
import contextlib
import fcntl
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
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
import test_pane_input as _PANE  # noqa: E402
import test_task_review as _TR  # noqa: E402
import test_egress as _EGRESS  # noqa: E402
import test_boundary_routing as _BR  # noqa: E402
import test_remote_peer as _RP  # noqa: E402
import test_pull_lifecycle as _PL  # noqa: E402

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
        self.prompt_reply = (0, "{}", "")
        self.agent_status = "idle"
        self.agent_kind = "claude"

    def _fake_herdr(self, args, machine=None):
        a = list(args)
        self.calls.append((a, machine))
        if a[:2] == ["pane", "get"]:
            return 0, json.dumps({"result": {"pane": {
                "pane_id": a[2], "label": "", "workspace_id": "w2"}}}), ""
        if a[:2] == ["agent", "get"]:
            return 0, json.dumps({"result": {"agent": {
                "agent": self.agent_kind,
                "agent_status": self.agent_status,
                "name": "buddy"}}}), ""
        if a[:2] == ["pane", "layout"]:
            pane = a[a.index("--pane") + 1] if "--pane" in a else a[-1]
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane, "rect": {"width": 100}}]}}}), ""
        if a[:2] == ["agent", "prompt"]:
            self.prompts.append((a, machine))
            return self.prompt_reply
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


class InputGuardK1Case(InputGuardCase):
    def _run_snapshots(self, argv, snapshots):
        reads = []

        def read_snapshot(pane, machine=None):
            reads.append((pane, machine))
            value = snapshots.pop(0) if len(snapshots) > 1 else snapshots[0]
            if isinstance(value, tuple):
                return value
            return 0, value

        with mock.patch.object(hao, "_read_input_snapshot",
                               side_effect=read_snapshot):
            rc, out, err = self._run_cli(argv)
        payload = {}
        lines = [ln for ln in out.splitlines() if ln.strip()]
        if lines:
            try:
                payload = json.loads(lines[-1])
            except Exception:
                payload = {}
        return rc, payload, out, err, reads

    def test_check_dispatch_input_accepts_agent_status_and_kind(self):
        with mock.patch.object(hao, "_read_input_snapshot",
                               return_value=(0, EMPTY)):
            try:
                blocked = hao._check_dispatch_input(
                    "w2:p9", agent_status="blocked", agent_kind="claude")
                idle = hao._check_dispatch_input(
                    "w2:p9", agent_status="idle", agent_kind="claude")
            except TypeError as exc:
                self.fail(f"_check_dispatch_input signature: {exc}")
        self.assertEqual(blocked, (False, 5, "approval_pending"))
        self.assertEqual(idle, (True, 0, ""))

    def test_ask_blocks_when_receiver_metadata_is_blocked(self):
        self.agent_status = "blocked"
        rc, payload, out, err, reads = self._run_snapshots(
            ["ask", "w2:p9", "ordinary task text", "--json"], [EMPTY])
        self.assertEqual(rc, 5, (out, err))
        self.assertEqual(payload.get("error"), "approval_pending")
        self.assertEqual(self.prompts, [])
        self.assertEqual(self._running_records(), [])

    def test_say_has_initial_and_submit_checks(self):
        rc, payload, out, err, reads = self._run_snapshots(
            ["say", "w2:p9", "hello", "--json"], [EMPTY, DRAFT])
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(payload.get("error"), "input_not_empty")
        self.assertEqual(self.prompts, [])
        self.assertGreaterEqual(len(reads), 2)
        self.assertFalse(any(c[0][:2] in (["send-keys"], ["send-text"])
                             for c in self.calls))

    def test_backend_guard_prefix_string_is_not_a_guard_refusal(self):
        try:
            got = hao._input_guard_message(
                (1, "", "hao_input_guard:input_not_empty"))
        except Exception as exc:
            self.fail(f"_input_guard_message raised: {exc}")
        self.assertIsNone(got)
        self.prompt_reply = (1, "", "hao_input_guard:input_not_empty")
        rc, payload, out, err, reads = self._run_snapshots(
            ["ask", "w2:p9", "ordinary task text", "--json"], [EMPTY])
        self.assertNotEqual(payload.get("error"), "input_not_empty")
        self.assertEqual(rc, 8, (out, err))


class V2GuardCompensationCase(unittest.TestCase):
    def _run_v2(self, cancel_result):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        events = {"released": [], "removed_locator": [], "locators": [],
                  "unverified": [], "failed": [], "cancel_calls": []}
        rec = {
            "shortid": "c123456789ab", "target_pane": "w1:p2",
            "machine": "lab-remote", "target_label": "hao-birch-developer",
            "target_agent_name": "birch", "target_agent_kind": "claude",
            "target_grant_id": "grant-1", "target_session_digest": "digest-1",
            "target_terminal_id": "term-1", "receipt_ref": "ref-1",
            "token": "hao-" + "a" * 16, "expires_at": time.time() + 3600,
            "card_id": "card-1", "role": "developer", "tier": "standard",
            "max_lines": None, "record_kind": "trusted_peer",
            "receipt_version": 2, "status": "running",
            "delivery": "pending", "delivery_state": "registering",
        }

        class FakeLedgerObj:
            def __init__(self):
                self.current = {}

            def seat_busy_controlled(self, *a, **k):
                return False

            def create_controlled_exclusive(self, sid, fields):
                self.current = dict(fields)
                self.current.update(shortid=sid, status="running",
                                    delivery="pending",
                                    delivery_state="registering")

            def _controlled_txn(self, sid, fn):
                fn(self.current, time.time())
                return None, True

            def mark_controlled_failed(self, sid, token, **kw):
                events["failed"].append((sid, kw))
                self.current["status"] = "cancelled"
                self.current.update(kw)

            def mark_controlled_delivery_unverified(self, sid, token):
                events["unverified"].append(sid)
                self.current["delivery_state"] = "pending_verification"

            def confirm_state_dir_sync(self):
                return True

        ledger_obj = FakeLedgerObj()

        class FakeLedModule:
            def Ledger(self):
                return ledger_obj

            def state_dir(self):
                return tmp.name

            def write_origin_locator(self, sid, directory, expires_at):
                events["locators"].append((sid, directory, expires_at))

            def acquire_receipt_occupancy(self, *a):
                return True, None

            def release_receipt_occupancy(self, *a):
                events["released"].append(a)

            def remove_origin_locator(self, *a):
                events["removed_locator"].append(a)

        led_mod = FakeLedModule()

        class FakePull:
            class PullError(Exception):
                pass

            def exchange(self, ctx, machine, op, record, timeout_s=None):
                if op == "register":
                    return {"status": "registered", "target_process": {"p": 1}}
                if op == "cancel":
                    events["cancel_calls"].append(machine)
                    if isinstance(cancel_result, Exception):
                        raise cancel_result
                    return cancel_result
                raise AssertionError(op)

        orig_load = hao._load_module

        def fake_load(name, filename):
            if name == "hao_ledger":
                return led_mod
            return orig_load(name, filename)

        def read_strict(sid):
            return dict(ledger_obj.current), None

        out, err = io.StringIO(), io.StringIO()
        saved_err = (hao._ERROR_DETAIL, hao._JSON_OUTPUT, hao._JSON_HANDLED)
        try:
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    hao, "_load_module", side_effect=fake_load))
                stack.enter_context(mock.patch.object(
                    hao, "_pull_module", return_value=FakePull()))
                stack.enter_context(mock.patch.object(
                    hao, "_pull_authorized", return_value=True))
                stack.enter_context(mock.patch.object(
                    hao, "_pull_reconcile_seat", return_value=None))
                stack.enter_context(mock.patch.object(
                    hao, "_read_controlled_rec_strict",
                    side_effect=read_strict))
                stack.enter_context(mock.patch.object(
                    hao, "_trust_mutation_lock",
                    side_effect=lambda: contextlib.nullcontext()))
                stack.enter_context(mock.patch.object(
                    hao, "_read_input_snapshot",
                    side_effect=lambda pane, machine=None: (0, DRAFT)))
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    rc = hao._dispatch_pull(rec, "task prompt", None, False,
                                            5)
        finally:
            detail = hao._ERROR_DETAIL
            hao._ERROR_DETAIL, hao._JSON_OUTPUT, hao._JSON_HANDLED = saved_err
        payload = {}
        lines = [ln for ln in out.getvalue().splitlines() if ln.strip()]
        if lines:
            try:
                payload = json.loads(lines[-1])
            except Exception:
                payload = {}
        return (rc, payload, out.getvalue(), err.getvalue(), events,
                ledger_obj, detail)

    def test_v2_guard_cancel_unknown_preserves_state_and_calls_compensation(self):
        rc, payload, out, err, events, ledger_obj, detail = self._run_v2(
            TimeoutError("cancel timed out"))
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(payload.get("shortid"), "c123456789ab")
        self.assertEqual(payload.get("status"), "pending_verification")
        self.assertEqual(ledger_obj.current.get("status"), "running")
        self.assertEqual(ledger_obj.current.get("token"), "hao-" + "a" * 16)
        self.assertEqual(events["released"], [])
        self.assertEqual(events["removed_locator"], [])
        self.assertEqual(events["failed"], [])
        self.assertEqual(len(events["locators"]), 1)
        self.assertEqual(events["unverified"], ["c123456789ab"])
        self.assertEqual(len(events["cancel_calls"]), 1)

    def test_v2_guard_cancel_confirmed_releases_same_generation(self):
        rc, payload, out, err, events, ledger_obj, detail = self._run_v2(
            {"ok": True, "status": "cancelled"})
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(detail, "input_not_empty")
        self.assertEqual(ledger_obj.current.get("status"), "cancelled")
        self.assertEqual(len(events["released"]), 1)
        self.assertEqual(len(events["removed_locator"]), 1)


class ReleaseInputGuardTests(_EGRESS.EgressCase):
    def test_release_initial_draft_blocks_before_audit_and_quota(self):
        world = _EGRESS.structured_local_world()
        reads = []

        def snap(pane, machine=None):
            reads.append((pane, machine))
            return 0, DRAFT

        with mock.patch.object(_EGRESS.hao, "_read_input_snapshot",
                               side_effect=snap):
            rc, out, err = self.run_world(
                world, ["release", "formatcheck", "ready"],
                env=self.coord_env())
        self.assertEqual(rc, 6, (out, err))
        payload = self.policy(out)
        self.assertEqual(payload.get("error"), "input_not_empty")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        self.assertGreaterEqual(len(reads), 1)
        self.assertFalse(any(c[1][:2] in (("pane", "send-keys"),
                                          ("agent", "send-keys"))
                             for c in world.calls))


class PrivateReworkGuardTests(_TR._IssueBase):
    def test_protect_result_private_first_round_blocks_before_reservation(self):
        w = self.fresh()
        reads = []

        def snap(pane, machine=None):
            reads.append((pane, machine))
            return 0, (DRAFT if len(reads) == 1 else EMPTY)

        with mock.patch.object(_TR.hao, "_read_input_snapshot",
                               side_effect=snap):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p3", json.dumps(_TR._copy_spec()),
                    "--task", "--protect-result", "--json"], "w1:p1")
        self.assertEqual(rc, 6, (out, err))
        payload = self._json_one(out, err)
        self.assertEqual(payload.get("error"), "input_not_empty")
        self.assertEqual(self._prompt_count(w), 0)
        self.assertEqual(self._task_files(), [])
        self.assertFalse(os.path.lexists(self._occ_path("w1:p3")))
        self.assertEqual(len(reads), 1)

    def test_rework_auth_checked_before_screen_read_and_draft_blocks(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        reads = []

        def snap(pane, machine=None):
            reads.append((pane, machine))
            return 0, DRAFT

        with mock.patch.object(_TR.hao, "_read_input_snapshot",
                               side_effect=snap):
            rc, out, err = self._review(
                w, sid, "rework", caller="w1:p2",
                stdin_text=self._rework_json())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(reads, [])
        prompts_before = self._prompt_count(w)
        files_before = self._task_files()
        state_before = self._read_bytes(self._state_path(sid))
        with mock.patch.object(_TR.hao, "_read_input_snapshot",
                               side_effect=snap):
            rc2, out2, err2 = self._review(
                w, sid, "rework", caller="w1:p1",
                stdin_text=self._rework_json())
        self.assertEqual(rc2, 6, (out2, err2))
        data = self._json_one(out2, err2)
        self.assertEqual(data.get("error"), "input_not_empty")
        self.assertEqual(len(reads), 1)
        self.assertEqual(self._prompt_count(w), prompts_before)
        self.assertEqual(self._task_files(), files_before)
        self.assertEqual(self._rework_reservations(sid), [])
        self.assertEqual(self._read_bytes(self._state_path(sid)),
                         state_before)


class WakeGuardTests(_BR.BoundaryCase):
    def test_wake_second_check_draft_suppresses_notify_keeps_done(self):
        world = _BR.World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "rowan",
                 "agent_status": "idle"},
            ])
        rc, out, err = self.run_world(
            world,
            ["ask", "w1:p2", "ordinary request", "--wake", "w1:p1",
             "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        token, sid = data["token"], data["shortid"]
        orig = world.fake

        def fake(args, machine=None, _orig=orig):
            if args[:3] == ["pane", "get", "w1:p1"]:
                return 0, json.dumps(
                    {"result": {"pane": {"pane_id": "w1:p1"}}}), ""
            return _orig(args, machine)
        world.fake = fake
        world.reset_calls()
        reads = []

        def snap(pane, machine=None):
            reads.append((pane, machine))
            return 0, (EMPTY if len(reads) == 1 else DRAFT)

        with mock.patch.object(_BR.hao, "_read_input_snapshot",
                               side_effect=snap):
            rc2, out2, err2 = self.run_world(
                world,
                ["done", token, "--summary", "ordinary done", "--json"],
                env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(world.prompt_calls(), [])
        self.assertIn("HAO_DONE " + token, out2)
        self.assertGreaterEqual(len(reads), 2)
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec.get("status"), "done")
        self.assertEqual(rec.get("summary"), "ordinary done")


if __name__ == "__main__":
    unittest.main()


class FrontendInputGuardTests(InputGuardK1Case):
    def _ask_meta(self, snapshots, agent_kind, agent_status="idle",
                  argv=None):
        self.agent_kind = agent_kind
        self.agent_status = agent_status
        return self._run_snapshots(
            argv or ["ask", "w2:p9", "ordinary task text", "--json"],
            snapshots)

    def _fresh(self):
        case = FrontendInputGuardTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        return case

    def test_pi_empty_boxes_two_reads_one_prompt(self):
        for sample in (_PANE.PI_BOX_P1, _PANE.PI_BOX_P3):
            case = self._fresh()
            with self.subTest(sample=sample[:20]):
                rc, payload, out, err, reads = case._ask_meta(
                    [sample], "pi", "idle")
                self.assertEqual(rc, 0, (out, err))
                self.assertGreaterEqual(len(reads), 2, reads)
                self.assertEqual(len(case.prompts), 1)

    def test_agy_placeholder_two_reads_one_prompt(self):
        rc, payload, out, err, reads = self._ask_meta(
            [_PANE.AGY_PLACEHOLDER], "agy", "idle")
        self.assertEqual(rc, 0, (out, err))
        self.assertGreaterEqual(len(reads), 2, reads)
        self.assertEqual(len(self.prompts), 1)

    def test_pi_text_only_two_reads_one_prompt(self):
        rc, payload, out, err, reads = self._ask_meta(
            [_PANE.PI_BOX_P1], "pi", "idle",
            argv=["ask", "w2:p9", "ordinary task text", "--text-only",
                  "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertGreaterEqual(len(reads), 2, reads)
        self.assertEqual(len(self.prompts), 1)

    def test_strict_say_direct_pane_uses_pi_metadata_once(self):
        case = self._fresh()
        case.agent_kind = "pi"
        case.agent_status = "idle"
        rc, payload, out, err, reads = case._run_snapshots(
            ["say", "w2:p9", "hi", "--strict", "--json"],
            [_PANE.PI_BOX_P1])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(case.prompts), 1)
        self.assertEqual(len(reads), 2, reads)
        gets = [c for c in case.calls if c[0][:2] == ["agent", "get"]]
        self.assertEqual(len(gets), 1)
        case2 = self._fresh()
        case2.agent_kind = "pi"
        case2.agent_status = "idle"
        rc2, _p2, out2, err2, reads2 = case2._run_snapshots(
            ["say", "w2:p9", "hi", "--strict", "--json"],
            [_PANE.PI_BOX_P1, _PANE.PI_BOX_DRAFT])
        self.assertEqual(rc2, 6, (out2, err2))
        self.assertEqual(case2.prompts, [])
        self.assertEqual(len(reads2), 2, reads2)

    def _run_ask_final_variant(self, initial, final, buffer=None):
        case = self._fresh()
        case.agent_kind = "pi"
        case.agent_status = "idle"
        state = {"at_send": False, "initial_reads": 0,
                 "final_reads": 0}
        orig_send = hao._send_agent_prompt

        def wrapped_send(*a, _orig=orig_send, **k):
            state["at_send"] = True
            try:
                return _orig(*a, **k)
            finally:
                state["at_send"] = False

        def snap(pane, machine=None):
            if state["at_send"]:
                state["final_reads"] += 1
                value = final if buffer is None else buffer["final"]
                return value if isinstance(value, tuple) else (0, value)
            state["initial_reads"] += 1
            value = initial if buffer is None else buffer["initial"]
            return value if isinstance(value, tuple) else (0, value)

        with mock.patch.object(hao, "_send_agent_prompt",
                               side_effect=wrapped_send), \
                mock.patch.object(hao, "_read_input_snapshot",
                                  side_effect=snap):
            rc, out, err = case._run_cli(
                ["ask", "w2:p9", "ordinary task text", "--json"])
        return case, rc, out, err, state

    def test_pi_full_status_two_line_and_single_lines_ordinary(self):
        for footer in [
                _PANE.PI_FULL_FOOTER,
                [_PANE.PI_FULL_R4],
                [_PANE.PI_FULL_M4],
        ]:
            case = self._fresh()
            full = _PANE.pi_box_text(footer)
            rc, payload, out, err, reads = case._ask_meta(
                [full], "pi", "idle")
            self.assertEqual(rc, 0, (out, err))
            self.assertGreaterEqual(len(reads), 2, reads)
            self.assertEqual(len(case.prompts), 1)

    def test_pi_full_box_final_send_variation_ordinary(self):
        full = _PANE.pi_box_text(_PANE.PI_FULL_FOOTER)
        for variant, want_rc, want_prompts in (
                (full, 0, 1),
                (_PANE.PI_BOX_DRAFT, 6, 0),
                (_PANE.PI_BOX_APPROVAL, 5, 0),
                ((8, None), 8, 0)):
            with self.subTest(want=want_rc):
                case, rc, out, err, state = self._run_ask_final_variant(
                    full, variant)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(len(case.prompts), want_prompts)

    def test_pi_box_rejected_without_pi_kind(self):
        rc, payload, out, err, reads = self._ask_meta(
            [_PANE.PI_BOX_P1], "claude", "idle")
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(payload.get("error"), "input_unverified")
        self.assertEqual(self.prompts, [])
        self.assertEqual(self._running_records(), [])

    def test_pi_unclear_status_initial_reject_keeps_old_records(self):
        for status in ("working", "unknown", None):
            for form, sample in (
                    ("box_gt", _PANE.pi_raw_box(">", _PANE.PI_FULL_FOOTER)),
                    ("box_gt2", _PANE.pi_raw_box("❯", _PANE.PI_FULL_FOOTER)),
                    ("nobox_gt", ">\n")):
                with self.subTest(status=status, form=form):
                    case = self._fresh()
                    os.makedirs(case.state, mode=0o700, exist_ok=True)
                    old_path = os.path.join(case.state,
                                            "abcd12345678.json")
                    old_body = ('{"shortid":"abcd12345678",'
                                '"status":"running","target":"w2:p9"}')
                    with open(old_path, "w", encoding="utf-8") as fh:
                        fh.write(old_body)
                    before_files = sorted(os.listdir(case.state))
                    rc, payload, out, err, reads = case._ask_meta(
                        [sample], "pi", status)
                    self.assertEqual(rc, 8, (out, err))
                    self.assertEqual(payload.get("error"),
                                     "input_unverified")
                    self.assertEqual(case.prompts, [])
                    self.assertEqual(sorted(os.listdir(case.state)),
                                     before_files)
                    with open(old_path, encoding="utf-8") as fh:
                        self.assertEqual(fh.read(), old_body)

    def test_pi_unclear_status_send_seam_final_reject_zero_prompt(self):
        for status in ("working", "unknown", None):
            for form, sample in (
                    ("box_gt", _PANE.pi_raw_box(">", _PANE.PI_FULL_FOOTER)),
                    ("box_gt2", _PANE.pi_raw_box("❯", _PANE.PI_FULL_FOOTER)),
                    ("nobox_gt", ">\n")):
                with self.subTest(status=status, form=form):
                    case = self._fresh()
                    with mock.patch.object(
                            hao, "_read_input_snapshot",
                            return_value=(0, sample)), \
                            mock.patch.object(hao, "run_herdr",
                                              side_effect=case._fake_herdr):
                        res = hao._send_agent_prompt(
                            "w2:p9", "ordinary task text",
                            agent_status=status, agent_kind="pi")
                        direct = hao._check_dispatch_input(
                            "w2:p9", agent_status=status,
                            agent_kind="pi")
                    self.assertEqual(res[0], 8)
                    self.assertEqual(hao._input_guard_message(res),
                                     "input_unverified")
                    self.assertEqual(direct[0:3:2],
                                     (False, "input_unverified"))
                    self.assertEqual(case.prompts, [])

    def test_pi_and_agy_initial_draft_or_approval_zero_records(self):
        cases = [
            (_PANE.PI_BOX_DRAFT, "pi", "idle", 6),
            (_PANE.PI_BOX_APPROVAL, "pi", "idle", 5),
            (_PANE.AGY_WHITE, "agy", "idle", 6),
            (_PANE.AGY_SUFFIX, "agy", "idle", 6),
        ]
        for sample, kind, status, want_rc in cases:
            case = self._fresh()
            with self.subTest(kind=kind, want=want_rc):
                rc, payload, out, err, reads = case._ask_meta(
                    [sample], kind, status)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(case.prompts, [])
                self.assertEqual(case._running_records(), [])

    def test_pi_agy_toctou_second_read_draft_approval_failure(self):
        cases = [
            (_PANE.PI_BOX_P1, _PANE.PI_BOX_DRAFT, "pi", 6),
            (_PANE.PI_BOX_P1, _PANE.PI_BOX_APPROVAL, "pi", 5),
            (_PANE.PI_BOX_P1, (8, None), "pi", 8),
            (_PANE.AGY_PLACEHOLDER, _PANE.AGY_SUFFIX, "agy", 6),
            (_PANE.AGY_PLACEHOLDER, (8, None), "agy", 8),
        ]
        for first, second, kind, want_rc in cases:
            case = self._fresh()
            with self.subTest(kind=kind, want=want_rc):
                rc, payload, out, err, reads = case._ask_meta(
                    [first, second], kind, "idle")
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(len(reads), 2, reads)
                self.assertEqual(case.prompts, [])
                self.assertEqual(case._running_records(), [])


    def test_pi_home_and_display_refresh(self):
        def run_variants(screen, base, label):
            for mode, initial, final in (
                    ("initial", screen, base),
                    ("final", base, screen),
                    ("both", screen, screen)):
                with self.subTest(screen=label, mode=mode):
                    case, rc, out, err, state = \
                        self._run_ask_final_variant(initial, final)
                    self.assertEqual(rc, 0, (out, err))
                    self.assertEqual(len(case.prompts), 1)
                    self.assertEqual(state["final_reads"], 1)

        row1 = "…/demo | main | demo | pi"
        multi_row = ("↑20K ↓5K | R3K | 23%/128K | Example V1.2 Mode"
                     " 2027 · Red Go North · low")
        base69 = _PANE.pi_box_text([], width=69)
        multi_screen = _PANE.pi_box_text([row1, multi_row], width=69)
        run_variants(multi_screen, base69, "multiword")
        control_row = ("↑20K ↓5K | R3K | 23%/128K | Example V1.2 Mode"
                       " 2027 · Red2 · low")
        control_screen = _PANE.pi_box_text([row1, control_row],
                                           width=69)
        run_variants(control_screen, base69, "red2_control")
        for width in (56, 106):
            base = _PANE.pi_box_text([], width=width)
            tilde_screen = _PANE.pi_box_text(["~"], width=width)
            run_variants(tilde_screen, base, "tilde_%d" % width)
            usage_screen = _PANE.pi_box_text(
                ["~", "↑20K ↓5K | R3K | 23%/128K"], width=width)
            run_variants(usage_screen, base, "tilde_usage_%d" % width)
            subdir_screen = _PANE.pi_box_text(["~/demo"], width=width)
            run_variants(subdir_screen, base, "subdir_%d" % width)

    def test_pi_display_rejection_controls(self):
        base = _PANE.pi_box_text([], width=69)

        def assert_reject(screen, want_rc, label):
            for mode, initial, final, want_final in (
                    ("initial", screen, base, 0),
                    ("final", base, screen, 1)):
                with self.subTest(label=label, mode=mode):
                    case, rc, out, err, state = \
                        self._run_ask_final_variant(initial, final)
                    self.assertEqual(rc, want_rc, (out, err))
                    self.assertEqual(len(case.prompts), 0)
                    self.assertEqual(state["final_reads"], want_final)

        guard_lines = (
            "hello",
            "Build",
            "please choose one of these options now",
            "type yes to continue",
            "Build 2",
            "Step 1",
            "/quit",
        )
        for line in guard_lines:
            assert_reject(_PANE.pi_box_text([line], width=69), 8, line)
        assert_reject(
            _PANE.pi_box_text(["…demo | main | section | pi",
                               "3K/1M ▄4%"], width=69), 8, "single_space")
        assert_reject(
            _PANE.pi_box_text(["Do you want to proceed?"], width=69),
            5, "approval")
        assert_reject(
            _PANE.pi_box_text([], width=69, interior="draft text"),
            6, "draft")
        assert_reject(
            _PANE.pi_box_text([], width=69)
            + _PANE.pi_box_text([], width=69), 8, "double_box")
        assert_reject(
            "─" * 60 + "\n \n" + "─" * 69 + "\n"
            + "…demo | main | demo | pi\n", 8, "truncated_border")
        good = _PANE.pi_box_text([], width=69)
        home_box = _PANE.pi_box_text(["~"], width=69)
        for kind, status in (("pi", "working"), ("pi", "unknown"),
                             ("pi", None), ("claude", "idle"),
                             ("codex", "idle"), ("agy", "idle"),
                             (None, "idle")):
            for screen, label in ((good, "good"), (home_box, "home")):
                with self.subTest(kind=kind, status=status,
                                  screen=label):
                    case = self._fresh()
                    rc, payload, out, err, _reads = case._ask_meta(
                        [screen, screen], kind, status)
                    self.assertEqual(rc, 8, (out, err))
                    self.assertEqual(payload.get("error"),
                                     "input_unverified")
                    self.assertEqual(len(case.prompts), 0)

    def test_pi_abbreviation_initial(self):
        row1 = "…/demo | main | demo | pi"
        row_tmpl = ("↑20K ↓5K | R3K | 23%/128K | Example V1.2 Mode"
                    " 2027 · {mid} · low")

        def screen(mid=None, row=None, interior=None):
            line = row if row is not None else row_tmpl.format(mid=mid)
            return _PANE.pi_box_text([row1, line], width=69,
                                     interior=interior)

        def assert_no_keys_or_records(case):
            for call in case.calls:
                self.assertNotIn("send-keys", call[0])
                self.assertNotIn("send-text", call[0])
            self.assertEqual(case._running_records(), [])
            names = (sorted(os.listdir(case.state))
                     if os.path.isdir(case.state) else [])
            self.assertEqual([n for n in names if n.endswith(".json")],
                             [])

        good = screen("Red Ab North")
        for mid in ("Red Ab North", "AB Red North"):
            cand = screen(mid)
            for label, initial, final in (
                    ("initial_only", cand, good),
                    ("both", cand, cand)):
                with self.subTest(mid=mid, mode=label):
                    case, rc, out, err, state = \
                        self._run_ask_final_variant(initial, final)
                    self.assertEqual(rc, 0, (out, err))
                    self.assertEqual(len(case.prompts), 1)
                    self.assertEqual(state["final_reads"], 1)
        bad_screens = (
            ("interaction_no", screen("Red NO North"), 8),
            ("interaction_yes", screen("Red YES North"), 8),
            ("truncated_border",
             "─" * 60 + "\n \n" + "─" * 69 + "\n" + row1 + "\n"
             + row_tmpl.format(mid="Red AB North") + "\n", 8),
            ("approval",
             good + "Do you want to proceed? [y/N]\n", 5),
            ("draft", screen("Red AB North", interior="draft text"), 6),
        )
        for label, bad, want_rc in bad_screens:
            with self.subTest(negative=label):
                case, rc, out, err, state = \
                    self._run_ask_final_variant(bad, good)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(len(case.prompts), 0)
                self.assertEqual(state["final_reads"], 0)
                assert_no_keys_or_records(case)

    def test_pi_abbreviation_final(self):
        row1 = "…/demo | main | demo | pi"
        row_tmpl = ("↑20K ↓5K | R3K | 23%/128K | Example V1.2 Mode"
                    " 2027 · {mid} · low")

        def screen(mid=None, row=None, interior=None):
            line = row if row is not None else row_tmpl.format(mid=mid)
            return _PANE.pi_box_text([row1, line], width=69,
                                     interior=interior)

        def assert_no_keys_or_records(case):
            for call in case.calls:
                self.assertNotIn("send-keys", call[0])
                self.assertNotIn("send-text", call[0])
            self.assertEqual(case._running_records(), [])
            names = (sorted(os.listdir(case.state))
                     if os.path.isdir(case.state) else [])
            self.assertEqual([n for n in names if n.endswith(".json")],
                             [])

        good = screen("Red Ab North")
        for mid in ("Red Ab North", "AB Red North"):
            cand = screen(mid)
            for label, initial, final in (
                    ("final_only", good, cand),
                    ("both", cand, cand)):
                with self.subTest(mid=mid, mode=label):
                    case, rc, out, err, state = \
                        self._run_ask_final_variant(initial, final)
                    self.assertEqual(rc, 0, (out, err))
                    self.assertEqual(len(case.prompts), 1)
                    self.assertEqual(state["final_reads"], 1)
        bad_screens = (
            ("interaction_no", screen("Red NO North"), 8),
            ("interaction_yes", screen("Red YES North"), 8),
            ("truncated_border",
             "─" * 60 + "\n \n" + "─" * 69 + "\n" + row1 + "\n"
             + row_tmpl.format(mid="Red AB North") + "\n", 8),
            ("approval",
             good + "Do you want to proceed? [y/N]\n", 5),
            ("draft", screen("Red AB North", interior="draft text"), 6),
        )
        for label, bad, want_rc in bad_screens:
            with self.subTest(negative=label):
                case, rc, out, err, state = \
                    self._run_ask_final_variant(good, bad)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(len(case.prompts), 0)
                self.assertEqual(state["final_reads"], 1)
                assert_no_keys_or_records(case)


class FrontendReworkAndEgressGuardTests(_TR._IssueBase):
    def _seed_pi_local(self):
        self.case.reset_state()
        os.makedirs(self.case.state, mode=0o700)
        os.chmod(self.case.state, 0o700)
        panes = [
            {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
             "agent": "claude", "cwd": "repo"},
            {"pane_id": "w1:p2", "label": "hao-birch-developer",
             "agent": "pi", "cwd": "repo"},
            {"pane_id": "w1:p3", "label": "hao-raven-analyst-#trusted",
             "agent": "claude", "cwd": "repo"},
            {"pane_id": "w1:p4", "label": "hao-lumen-developer-#trusted",
             "agent": "claude", "cwd": "repo"},
            {"pane_id": "w1:p5", "label": "hao-alder-developer",
             "agent": "claude", "cwd": "repo"},
        ]
        agents = [
            {"pane_id": "w1:p1", "name": "cedar", "agent": "claude",
             "agent_status": "idle"},
            {"pane_id": "w1:p2", "name": "birch", "agent": "pi",
             "agent_status": "idle"},
            {"pane_id": "w1:p3", "name": "raven", "agent": "claude",
             "agent_status": "idle"},
            {"pane_id": "w1:p4", "name": "lumen", "agent": "claude",
             "agent_status": "idle"},
            {"pane_id": "w1:p5", "name": "alder", "agent": "claude",
             "agent_status": "idle"},
        ]
        w = _BR.World(seed_fixture=False, local_panes=panes,
                      local_agents=agents,
                      widths={f"w1:p{i}": 120 for i in range(1, 6)})
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.case.state}):
            os.environ.pop("HERDR_PANE_ID", None)
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            w.seed_fixture = True
            _BR._seed_fixture_bindings(w)
        w.seed_fixture = False
        return w

    def _claim_pi_local(self, sample=_PANE.PI_BOX_P1):
        w = self._seed_pi_local()

        def snap(pane, machine=None):
            return 0, sample
        with mock.patch.object(_TR.hao, "_read_input_snapshot",
                               side_effect=snap):
            info = self._claim_payment(w)
        return w, info

    def test_local_pi_rework_initial_check_draft_or_approval_zero_reserve(self):
        for sample, want in ((_PANE.PI_BOX_DRAFT, 6),
                             (_PANE.PI_BOX_APPROVAL, 5)):
            w, info = self._claim_pi_local()
            sid = info["sid"]
            before_prompts = self._prompt_count(w)
            before_res = list(self._rework_reservations(sid))
            with mock.patch.object(_TR.hao, "_read_input_snapshot",
                                   side_effect=lambda *a, **k: (0, sample)):
                rc, out, err = self._review(
                    w, sid, "rework", "w1:p1",
                    stdin_text=self._rework_json())
            self.assertEqual(rc, want, (out, err))
            self.assertEqual(self._prompt_count(w), before_prompts)
            self.assertEqual(self._rework_reservations(sid), before_res)

    def test_local_pi_claim_then_rework_sends_once(self):
        w, info = self._claim_pi_local()
        sid = info["sid"]
        before_prompts = self._prompt_count(w)
        before_res = list(self._rework_reservations(sid))
        reads = []

        def snap(pane, machine=None):
            reads.append((pane, machine))
            return 0, _PANE.PI_BOX_P1
        with mock.patch.object(_TR.hao, "_read_input_snapshot",
                               side_effect=snap):
            rc, out, err = self._review(
                w, sid, "rework", "w1:p1",
                stdin_text=self._rework_json())
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        self.assertEqual(data.get("action"), "rework")
        self.assertEqual(self._prompt_count(w), before_prompts + 1)
        self.assertEqual(len(self._rework_reservations(sid)),
                         len(before_res) + 1)
        self.assertGreaterEqual(len(reads), 2)

    def test_local_pi_rework_second_check_changes_zero_prompt(self):
        for second, want in ((_PANE.PI_BOX_DRAFT, 6),
                             (_PANE.PI_BOX_APPROVAL, 11),
                             ((8, None), 8)):
            w, info = self._claim_pi_local()
            sid = info["sid"]
            before_prompts = self._prompt_count(w)
            seq = [_PANE.PI_BOX_P1, second]
            reads = []

            def snap(pane, machine=None):
                reads.append((pane, machine))
                value = seq.pop(0) if len(seq) > 1 else seq[0]
                return value if isinstance(value, tuple) else (0, value)
            with mock.patch.object(_TR.hao, "_read_input_snapshot",
                                   side_effect=snap):
                rc, out, err = self._review(
                    w, sid, "rework", "w1:p1",
                    stdin_text=self._rework_json())
            self.assertEqual(rc, want, (out, err))
            self.assertEqual(self._prompt_count(w), before_prompts)
            self.assertEqual(len(reads), 2, reads)


    def test_full_pi_box_controlled_rework_and_final_send_variants(self):
        full = _PANE.pi_box_text(_PANE.PI_FULL_FOOTER)
        for variant, want_delta in (
                (full, 1), (_PANE.PI_BOX_DRAFT, 0),
                (_PANE.PI_BOX_APPROVAL, 0), ((8, None), 0)):
            w, info = self._claim_pi_local(sample=full)
            sid = info["sid"]
            before_prompts = self._prompt_count(w)
            state = {"at_send": False, "final_reads": 0}
            orig_send = _TR.hao._send_agent_prompt

            def wrapped_send(*a, _orig=orig_send, **k):
                state["at_send"] = True
                try:
                    return _orig(*a, **k)
                finally:
                    state["at_send"] = False

            def snap(pane, machine=None):
                if state["at_send"]:
                    state["final_reads"] += 1
                    return (variant if isinstance(variant, tuple)
                            else (0, variant))
                return 0, full
            with mock.patch.object(_TR.hao, "_send_agent_prompt",
                                   side_effect=wrapped_send), \
                    mock.patch.object(_TR.hao, "_read_input_snapshot",
                                      side_effect=snap):
                rc, out, err = self._review(
                    w, sid, "rework", "w1:p1",
                    stdin_text=self._rework_json())
            self.assertEqual(state["final_reads"], 1)
            self.assertEqual(self._prompt_count(w) - before_prompts,
                             want_delta)
            if want_delta:
                self.assertEqual(rc, 0, (out, err))
            else:
                self.assertNotEqual(rc, 0, (out, err))


class FrontendReleaseGuardTests(_EGRESS.EgressCase):
    def _world(self, kind, status="idle"):
        panes = [
            {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
             "agent": "claude", "agent_status": "idle", "cwd": "repo"},
            {"pane_id": "w1:p2", "label": "hao-birch-developer",
             "agent": kind, "agent_status": status, "cwd": "repo"},
            {"pane_id": "w1:p3", "label": "hao-alder-developer",
             "agent": "claude", "agent_status": "idle", "cwd": "repo"},
            {"pane_id": "w1:p4", "label": "hao-rowan-developer",
             "agent": "claude", "agent_status": "idle", "cwd": "repo"},
        ]
        agents = [
            {"pane_id": "w1:p1", "name": "cedar", "agent": "claude",
             "agent_status": "idle"},
            {"pane_id": "w1:p2", "name": "birch", "agent": kind,
             "agent_status": status},
            {"pane_id": "w1:p3", "name": "alder", "agent": "claude",
             "agent_status": "idle"},
            {"pane_id": "w1:p4", "name": "rowan", "agent": "claude",
             "agent_status": "idle"},
        ]
        return _EGRESS.World(seed_fixture=True, local_panes=panes,
                             local_agents=agents)

    def test_release_and_card_full_pi_status_box(self):
        full = _PANE.pi_box_text(_PANE.PI_FULL_FOOTER, sgr=True)
        for mode in ("release", "card"):
            self.reset_state()
            world = self._world("pi")
            reads = []

            def snap(pane, machine=None):
                reads.append((pane, machine))
                return 0, full
            argv = (["release", "formatcheck", "ready"]
                    if mode == "release" else self.card_argv())
            with mock.patch.object(_EGRESS.hao, "_read_input_snapshot",
                                   side_effect=snap):
                rc, out, err = self.run_world(
                    world, argv, env=self.coord_env())
            self.assertEqual(rc, 0, (mode, out, err))
            self.assertEqual(len(world.prompt_calls()), 1)
            self.assertGreaterEqual(len(reads), 2)

    def test_release_pi_and_agy_placeholder_pass_final_check(self):
        for kind, sample in (("pi", _PANE.PI_BOX_P1),
                             ("agy", _PANE.AGY_PLACEHOLDER)):
            self.reset_state()
            world = self._world(kind)
            reads = []

            def snap(pane, machine=None):
                reads.append((pane, machine))
                return 0, sample
            with mock.patch.object(_EGRESS.hao, "_read_input_snapshot",
                                   side_effect=snap):
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready"],
                    env=self.coord_env())
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(len(world.prompt_calls()), 1)
            self.assertGreaterEqual(len(reads), 2)

    def test_release_pi_final_check_changes_zero_send(self):
        for second, want in ((_PANE.PI_BOX_DRAFT, 6),
                             (_PANE.PI_BOX_APPROVAL, 5),
                             ((8, None), 8)):
            self.reset_state()
            world = self._world("pi")
            seq = [_PANE.PI_BOX_P1, second]
            reads = []

            def snap(pane, machine=None):
                reads.append((pane, machine))
                value = seq.pop(0) if len(seq) > 1 else seq[0]
                return value if isinstance(value, tuple) else (0, value)
            with mock.patch.object(_EGRESS.hao, "_read_input_snapshot",
                                   side_effect=snap):
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready"],
                    env=self.coord_env())
            self.assertEqual(rc, want, (out, err))
            self.assertEqual(world.prompt_calls(), [])
            self.assertEqual(len(reads), 2, reads)

    def test_card_pi_and_agy_placeholder_pass_final_check(self):
        for kind, sample in (("pi", _PANE.PI_BOX_P1),
                             ("agy", _PANE.AGY_PLACEHOLDER)):
            self.reset_state()
            world = self._world(kind)
            reads = []

            def snap(pane, machine=None):
                reads.append((pane, machine))
                return 0, sample
            with mock.patch.object(_EGRESS.hao, "_read_input_snapshot",
                                   side_effect=snap):
                rc, out, err = self.run_world(
                    world, self.card_argv(), env=self.coord_env())
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(len(world.prompt_calls()), 1)
            self.assertGreaterEqual(len(reads), 2)


class RemotePiReworkGuardTests(unittest.TestCase):
    def setUp(self):
        self.f = _PL.PullCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.spec = {
            "objective": "Reconcile synthetic rows",
            "constraints": ["Read only"],
            "scope": "A(1,1) B(2,1)",
            "deliverables": ["Differences"],
            "acceptance": ["All rows checked", "Net verified"],
        }

    def _make_pi(self):
        for table in ("panes", "agents"):
            obj = self.f.o_world[table][_RP.M][_RP.R_PANE]
            obj["agent"] = "pi"
            if isinstance(obj.get("agent_session"), dict):
                obj["agent_session"]["agent"] = "pi"
        self.f.o_world["agents"][_RP.M][_RP.R_PANE]["agent_status"] = "idle"
        self.f.save_worlds()
        led = _RP.hao._load_module("hao_ledger", "ledger.py")
        saved = {k: os.environ.get(k) for k in
                 ("HAO_TRUST_DIR", "HAO_TRUST_DOMAIN")}
        os.environ["HAO_TRUST_DIR"] = self.f.o_root
        os.environ["HAO_TRUST_DOMAIN"] = "local"
        try:
            data = led.load_trust_bindings()
            for key, rec in data.get("bindings", {}).items():
                if key.endswith("|" + _RP.R_PANE):
                    rec["agent_kind"] = "pi"
                    if isinstance(rec.get("session"), dict):
                        rec["session"]["agent"] = "pi"
            led.write_trust_bindings(data)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def _prompt_count(self):
        path = Path(self.f.o_log)
        if not path.exists():
            return 0
        return len(path.read_text(encoding="utf-8").splitlines())

    def _rework_files(self):
        root = Path(self.f.o_state) / ".reviews"
        if not root.is_dir():
            return []
        return sorted(str(p) for p in root.rglob("rework-*.json"))

    def _claim(self, sample):
        with mock.patch.object(
                _RP.hao, "_read_input_snapshot",
                side_effect=lambda *a, **k: (0, sample)):
            rc, out, err = self.f.run_side(
                "o", ["ask", _RP.R_PANE, json.dumps(self.spec), "--task",
                      "--machine", _RP.M, "--json"])
            self.assertEqual(rc, 0, (out, err))
            sid = self.f.last_json(out, err)["shortid"]
        rc3, out3, err3 = self.f.r_done(sid, "Net -1 only")
        self.assertEqual(rc3, 0, (out3, err3))
        with mock.patch.object(
                _RP.hao, "_read_input_snapshot",
                side_effect=lambda *a, **k: (0, sample)):
            rc4, out4, err4 = self.f.o_wait(sid, timeout=10)
        self.assertEqual(rc4, 0, (out4, err4))
        return sid

    def _rework(self, sid, snap):
        decision = {
            "checks": [
                {"id": "A1", "state": "failed", "note": "missing rows"},
                {"id": "A2", "state": "verified", "evidence_ref": "net"}],
            "reason": "redo rows",
        }
        reads = []
        seq = list(snap) if isinstance(snap, list) else [snap]

        def read_snapshot(pane, machine=None):
            reads.append((pane, machine))
            value = seq.pop(0) if len(seq) > 1 else seq[0]
            return value if isinstance(value, tuple) else (0, value)
        with mock.patch.object(_RP.hao, "_read_input_snapshot",
                               side_effect=read_snapshot), \
                mock.patch.object(sys, "stdin",
                                  io.StringIO(json.dumps(decision))):
            rc, out, err = self.f.run_side(
                "o", ["review", sid, "rework", "--json"])
        return rc, out, err, reads

    def test_remote_pi_rework_initial_draft_zero_reserve(self):
        self._make_pi()
        sid = self._claim(_PANE.PI_BOX_P1)
        before_prompts = self._prompt_count()
        before_files = self._rework_files()
        rc, out, err, reads = self._rework(sid, _PANE.PI_BOX_DRAFT)
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(self._prompt_count(), before_prompts)
        self.assertEqual(self._rework_files(), before_files)

    def test_remote_pi_rework_succeeds_once_and_second_check_blocks(self):
        self._make_pi()
        sid = self._claim(_PANE.PI_BOX_P1)
        before_prompts = self._prompt_count()
        before_files = self._rework_files()
        rc, out, err, reads = self._rework(sid, _PANE.PI_BOX_P1)
        self.assertEqual(rc, 0, (out, err))
        data = self.f.last_json(out, err)
        self.assertEqual(data.get("action"), "rework")
        self.assertEqual(self._prompt_count(), before_prompts + 1)
        self.assertEqual(len(self._rework_files()),
                         len(before_files) + 1)
        self.assertGreaterEqual(len(reads), 2)

    def test_remote_pi_rework_second_check_change_zero_prompt(self):
        for second, want in ((_PANE.PI_BOX_DRAFT, 6),
                             (_PANE.PI_BOX_APPROVAL, 11),
                             ((8, None), 8)):
            self.f.tearDown()
            self.f = _PL.PullCase("runTest")
            self.f.setUp()
            self._make_pi()
            sid = self._claim(_PANE.PI_BOX_P1)
            before_prompts = self._prompt_count()
            rc, out, err, reads = self._rework(
                sid, [_PANE.PI_BOX_P1, second])
            self.assertEqual(rc, want, (out, err))
            self.assertEqual(self._prompt_count(), before_prompts)
            self.assertEqual(len(reads), 2, reads)


class TestPiExtendedDispatch(unittest.TestCase):
    NEW_FOOTER = [
        "…demo | main +2 | section | pi · demo",
        "↑1K ↓2K | R3.2M | 4.5%/100K | Demo 1.0 test · X...",
    ]
    NEW_HEADER = "…demo | main +2 | section | pi · demo"
    R4_H1 = "…demo | main +2 | section | pi · 12h34m"
    R4_M1 = ("↑1.2M ↓30K | R12.3M | 12.34%/100K | "
             "Examples V1.2 Alpha 1234 · Abc...")
    R4_M2 = ("↑1.2M ↓30K | R12.3M | 12.34%/1.2M | "
             "Demo V1.2 Alpha · beta · abc")

    def _new_box(self):
        return _PANE.pi_box_text(self.NEW_FOOTER)

    def _variants(self):
        box = self._new_box()
        draft = _PANE.pi_raw_box("draft text", self.NEW_FOOTER)
        approval = (box + "Do you want to proceed?\\n"
                    "❯ 1. Yes\\n  2. No\\n")
        bad_footer = _PANE.pi_box_text([
            self.NEW_HEADER,
            "↑1K ↓2K | R3.2M | 4.5%/100K | ordinary sentence",
        ])
        return [
            ("valid", box, 0, 1),
            ("draft", draft, 6, 0),
            ("approval", approval, 5, 0),
            ("bad_footer", bad_footer, 8, 0),
            ("read_fail", (8, None), 8, 0),
        ]

    def _input_case(self):
        case = FrontendInputGuardTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        case.agent_kind = "pi"
        case.agent_status = "idle"
        return case

    def _run_send_variant(self, hao_mod, initial, run_fn, variant):
        state = {"at_send": False, "initial_reads": 0,
                 "final_reads": 0, "guard_code": None}
        orig_send = hao_mod._send_agent_prompt

        def wrapped_send(*a, _orig=orig_send, **k):
            state["at_send"] = True
            try:
                result = _orig(*a, **k)
                state["guard_code"] = (result[0]
                                       if isinstance(result, tuple)
                                       else None)
                return result
            finally:
                state["at_send"] = False

        def snap(pane, machine=None):
            if state["at_send"]:
                state["final_reads"] += 1
                return variant if isinstance(variant, tuple) else (0, variant)
            state["initial_reads"] += 1
            return 0, initial

        with mock.patch.object(hao_mod, "_send_agent_prompt",
                               side_effect=wrapped_send), \
                mock.patch.object(hao_mod, "_read_input_snapshot",
                                  side_effect=snap):
            result = run_fn()
        return result, state

    def test_extended_footer_ordinary_dispatch_matrix(self):
        new_box = self._new_box()
        for name, variant, want_rc, want_prompts in self._variants():
            with self.subTest(name=name):
                case = self._input_case()
                (rc, out, err), state = self._run_send_variant(
                    hao, new_box,
                    lambda c=case: c._run_cli(
                        ["ask", "w2:p9", "ordinary task text", "--json"]),
                    variant)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(len(case.prompts), want_prompts)

    def test_extended_footer_same_machine_controlled_dispatch_matrix(self):
        new_box = self._new_box()
        for name, variant, _want_rc, want_delta in self._variants():
            with self.subTest(name=name):
                case = FrontendReworkAndEgressGuardTests("runTest")
                case.setUp()
                self.addCleanup(case.doCleanups)
                self.addCleanup(case.tearDown)
                w, info = case._claim_pi_local(sample=new_box)
                sid = info["sid"]
                before = case._prompt_count(w)
                (rc, out, err), state = self._run_send_variant(
                    _TR.hao, new_box,
                    lambda c=case, ww=w, ssid=sid: c._review(
                        ww, ssid, "rework", "w1:p1",
                        stdin_text=c._rework_json()),
                    variant)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(case._prompt_count(w) - before,
                                 want_delta, (name, rc, out, err))
                if want_delta:
                    self.assertEqual(rc, 0, (out, err))
                else:
                    self.assertNotEqual(rc, 0, (out, err))
    def _r4_variants(self):
        box = self._new_box()
        footer = list(self.NEW_FOOTER)
        draft = _PANE.pi_raw_box("draft text", footer)
        approval = (box + "Do you want to proceed?\n"
                    "❯ 1. Yes\n  2. No\n")
        slots = footer[1].split(" | ")
        slots[3] = "A V1.2 · b... draft"
        bad_footer = _PANE.pi_box_text(
            [self.NEW_HEADER, " | ".join(slots)])
        return [
            ("valid", box, 0, 1),
            ("draft", draft, 6, 0),
            ("approval", approval, 5, 0),
            ("bad_footer", bad_footer, 8, 0),
            ("read_fail", (8, None), 8, 0),
        ]

    def test_r4_refined_screens_ordinary_matrix(self):
        for metric in (self.R4_M1, self.R4_M2):
            with mock.patch.object(self, "NEW_HEADER", self.R4_H1), \
                    mock.patch.object(self, "NEW_FOOTER",
                                      [self.R4_H1, metric]):
                initial = self._new_box()
                for name, variant, want_rc, want_prompts in self._r4_variants():
                    with self.subTest(metric=metric[:28], name=name):
                        case = self._input_case()
                        (rc, out, err), state = self._run_send_variant(
                            hao, initial,
                            lambda c=case: c._run_cli(
                                ["ask", "w2:p9", "ordinary task text",
                                 "--json"]), variant)
                        self.assertEqual(rc, want_rc, (out, err))
                        self.assertGreaterEqual(state["initial_reads"], 1)
                        self.assertEqual(state["final_reads"], 1)
                        self.assertEqual(state["guard_code"], want_rc)
                        self.assertEqual(len(case.prompts), want_prompts)

    def test_r4_refined_screens_controlled_matrix(self):
        for metric in (self.R4_M1, self.R4_M2):
            with mock.patch.object(self, "NEW_HEADER", self.R4_H1), \
                    mock.patch.object(self, "NEW_FOOTER",
                                      [self.R4_H1, metric]):
                initial = self._new_box()
                for name, variant, want_rc, want_delta in self._r4_variants():
                    with self.subTest(metric=metric[:28], name=name):
                        case = FrontendReworkAndEgressGuardTests("runTest")
                        case.setUp()
                        self.addCleanup(case.doCleanups)
                        self.addCleanup(case.tearDown)
                        w, info = case._claim_pi_local(sample=initial)
                        sid = info["sid"]
                        before = case._prompt_count(w)
                        (rc, out, err), state = self._run_send_variant(
                            _TR.hao, initial,
                            lambda c=case, ww=w, ssid=sid: c._review(
                                ww, ssid, "rework", "w1:p1",
                                stdin_text=c._rework_json()),
                            variant)
                        self.assertGreaterEqual(state["initial_reads"], 1)
                        self.assertEqual(state["final_reads"], 1)
                        self.assertEqual(state["guard_code"], want_rc)
                        self.assertEqual(case._prompt_count(w) - before,
                                         want_delta, (name, rc, out, err))
                        if want_delta:
                            self.assertEqual(rc, 0, (out, err))
                        else:
                            self.assertNotEqual(rc, 0, (out, err))

    R5_HEADER = "…demo | main +2 | section | pi · 12h34m"

    def _r5_lines(self, tag, version, suffix=" · 12h34m", bad_e=False):
        header = f"…demo | main +2 | section | {tag}{suffix}"
        e = "A V1.2 · b... draft" if bad_e else f"Demo {version}1.2 Alpha · beta · abc"
        metric = f"↑1.2M ↓30K | R12.3M | 12.34%/1.2M | {e}"
        return [header, metric]

    def _r5_screen(self, tag, version, bad_e=False):
        return _PANE.pi_box_text(self._r5_lines(tag, version, bad_e=bad_e))

    def _r5_variants(self, version):
        lines = self._r5_lines("pi", version)
        box = _PANE.pi_box_text(lines)
        draft = _PANE.pi_raw_box("draft text", lines)
        approval = box + "Do you want to proceed?\n❯ 1. Yes\n  2. No\n"
        bad_footer = self._r5_screen("pi", version, bad_e=True)
        return [
            ("valid", box, 0, 1),
            ("draft", draft, 6, 0),
            ("approval", approval, 5, 0),
            ("bad_footer", bad_footer, 8, 0),
            ("read_fail", (8, None), 8, 0),
        ]

    def test_r5_bad_title_prefix_guard_ordinary(self):
        for version in ("V", "Q"):
            initial = self._r5_screen("pi", version)
            for bad_tag in ("PI", "ab"):
                final = self._r5_screen(bad_tag, version)
                with self.subTest(version=version, bad_tag=bad_tag):
                    case = self._input_case()
                    (rc, out, err), state = self._run_send_variant(
                        hao, initial,
                        lambda c=case: c._run_cli(
                            ["ask", "w2:p9", "ordinary task text", "--json"]),
                        final)
                    self.assertEqual(rc, 8, (out, err))
                    self.assertGreaterEqual(state["initial_reads"], 1)
                    self.assertEqual(state["final_reads"], 1)
                    self.assertEqual(state["guard_code"], 8)
                    self.assertEqual(case.prompts, [])

    def test_r5_bad_title_prefix_guard_controlled(self):
        for version in ("V", "Q"):
            initial = self._r5_screen("pi", version)
            for bad_tag in ("PI", "ab"):
                final = self._r5_screen(bad_tag, version)
                with self.subTest(version=version, bad_tag=bad_tag):
                    case = FrontendReworkAndEgressGuardTests("runTest")
                    case.setUp()
                    self.addCleanup(case.doCleanups)
                    self.addCleanup(case.tearDown)
                    w, info = case._claim_pi_local(sample=initial)
                    sid = info["sid"]
                    before = case._prompt_count(w)
                    (rc, out, err), state = self._run_send_variant(
                        _TR.hao, initial,
                        lambda c=case, ww=w, ssid=sid: c._review(
                            ww, ssid, "rework", "w1:p1",
                            stdin_text=c._rework_json()),
                        final)
                    self.assertGreaterEqual(state["initial_reads"], 1)
                    self.assertEqual(state["final_reads"], 1)
                    self.assertEqual(state["guard_code"], 8)
                    self.assertEqual(case._prompt_count(w), before)
                    self.assertNotEqual(rc, 0, (out, err))

    def test_r5_refined_prefix_variants_ordinary(self):
        for version in ("V", "Q"):
            initial = self._r5_screen("pi", version)
            for name, variant, want_rc, want_prompts in self._r5_variants(version):
                with self.subTest(version=version, name=name):
                    case = self._input_case()
                    (rc, out, err), state = self._run_send_variant(
                        hao, initial,
                        lambda c=case: c._run_cli(
                            ["ask", "w2:p9", "ordinary task text", "--json"]),
                        variant)
                    self.assertEqual(rc, want_rc, (out, err))
                    self.assertGreaterEqual(state["initial_reads"], 1)
                    self.assertEqual(state["final_reads"], 1)
                    self.assertEqual(state["guard_code"], want_rc)
                    self.assertEqual(len(case.prompts), want_prompts)

    def test_r5_refined_prefix_variants_controlled(self):
        for version in ("V", "Q"):
            initial = self._r5_screen("pi", version)
            for name, variant, want_rc, want_delta in self._r5_variants(version):
                with self.subTest(version=version, name=name):
                    case = FrontendReworkAndEgressGuardTests("runTest")
                    case.setUp()
                    self.addCleanup(case.doCleanups)
                    self.addCleanup(case.tearDown)
                    w, info = case._claim_pi_local(sample=initial)
                    sid = info["sid"]
                    before = case._prompt_count(w)
                    (rc, out, err), state = self._run_send_variant(
                        _TR.hao, initial,
                        lambda c=case, ww=w, ssid=sid: c._review(
                            ww, ssid, "rework", "w1:p1",
                            stdin_text=c._rework_json()),
                        variant)
                    self.assertGreaterEqual(state["initial_reads"], 1)
                    self.assertEqual(state["final_reads"], 1)
                    self.assertEqual(state["guard_code"], want_rc)
                    self.assertEqual(case._prompt_count(w) - before,
                                     want_delta, (name, rc, out, err))
                    if want_delta:
                        self.assertEqual(rc, 0, (out, err))
                    else:
                        self.assertNotEqual(rc, 0, (out, err))


    def test_pr56_custom_footer_controlled_refresh_and_refusal(self):
        lits = _PANE.TestPiEditorFooterDecoupling.LITERALS
        initial = _PANE.pi_box_text([lits[0]], width=64)
        first_case = FrontendReworkAndEgressGuardTests("runTest")
        first_case.setUp()
        self.addCleanup(first_case.doCleanups)
        self.addCleanup(first_case.tearDown)
        _w, info = first_case._claim_pi_local(sample=initial)
        self.assertTrue(info.get("sid"))
        good_variants = (
            _PANE.pi_box_text([lits[2]], width=64),
            _PANE.pi_box_text([lits[0], lits[1]], width=64),
            _PANE.pi_raw_box(" ", [], width=64),
        )
        bad_variants = (
            _PANE.pi_raw_box("draft", [lits[0]], width=64),
            _PANE.pi_box_text([lits[0]], width=64)
            + "Do you want to proceed? [y/N]\n",
            _PANE.pi_box_text([lits[0]], width=64) + "─" * 64 + "\n",
        )
        for variant, want_delta in (
                [(v, True) for v in good_variants]
                + [(v, False) for v in bad_variants]):
            case = FrontendReworkAndEgressGuardTests("runTest")
            case.setUp()
            self.addCleanup(case.doCleanups)
            self.addCleanup(case.tearDown)
            w, info = case._claim_pi_local(sample=initial)
            sid = info["sid"]
            before = case._prompt_count(w)
            (rc, out, err), state = self._run_send_variant(
                _TR.hao, initial,
                lambda c=case, ww=w, ssid=sid: c._review(
                    ww, ssid, "rework", "w1:p1",
                    stdin_text=c._rework_json()),
                variant)
            self.assertGreaterEqual(state["initial_reads"], 1)
            self.assertEqual(state["final_reads"], 1)
            if want_delta:
                self.assertEqual(rc, 0, (out, err))
                self.assertEqual(case._prompt_count(w) - before, 1)
            else:
                self.assertNotEqual(rc, 0, (out, err))
                self.assertEqual(case._prompt_count(w), before)


class TestClaudeGhostAndCodexBgDispatch(unittest.TestCase):
    DIM = "\x1b[0m\x1b[2m"
    RESET = "\x1b[0m"

    def _input_case(self, kind):
        case = FrontendInputGuardTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        case.agent_kind = kind
        case.agent_status = "idle"
        return case

    def _run(self, initial, final, kind, old_record_body=None):
        case = self._input_case(kind)
        if old_record_body is not None:
            os.makedirs(case.state, mode=0o700, exist_ok=True)
            old_path = os.path.join(case.state, "abcd12345678.json")
            with open(old_path, "w", encoding="utf-8") as fh:
                fh.write(old_record_body)
        state = {"at_send": False, "initial_reads": 0,
                 "final_reads": 0, "guard_code": None}
        orig_send = hao._send_agent_prompt

        def wrapped_send(*a, _orig=orig_send, **k):
            state["at_send"] = True
            try:
                result = _orig(*a, **k)
                state["guard_code"] = (result[0]
                                       if isinstance(result, tuple)
                                       else None)
                return result
            finally:
                state["at_send"] = False

        def snap(pane, machine=None):
            if state["at_send"]:
                state["final_reads"] += 1
                return final if isinstance(final, tuple) else (0, final)
            state["initial_reads"] += 1
            return 0, initial

        with mock.patch.object(hao, "_send_agent_prompt",
                               side_effect=wrapped_send), \
                mock.patch.object(hao, "_read_input_snapshot",
                                  side_effect=snap):
            rc, out, err = case._run_cli(
                ["ask", "w2:p9", "ordinary task text", "--json"])
        return case, rc, out, err, state

    def _dim(self, text):
        return self.DIM + text + self.RESET

    def _cc(self, ghost, label="agent", width=49, space="\xa0"):
        top = ("─" * width if label is None else
               "─" * (width - len(label) - 3) + " " + label + " ─")
        return (top + "\n❯" + space + ghost + "\n" + "─" * width + "\n")

    def _codex(self, inner, footer=None, history=None, width=49):
        if footer is None:
            footer = ("  ~repo | codex…",
                      "  ← for agents          ⚠ 1 warning · f2 to view")
        if history is None:
            history = ("› [TASK 112233445566] [ROLE worker]",)
        sgr = (self.RESET + "\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m")
        pad = sgr + " " * width + self.RESET + "\n"
        return "".join(
            list(history) + [pad, sgr + inner + self.RESET + "\n", pad]
            + [line + "\n" for line in footer])

    def _assert_variant(self, initial, final, kind, want_rc,
                        want_prompts):
        case, rc, out, err, state = self._run(initial, final, kind)
        self.assertEqual(rc, want_rc, (out, err))
        self.assertGreaterEqual(state["initial_reads"], 1)
        self.assertEqual(state["final_reads"], 1)
        self.assertEqual(state["guard_code"], want_rc)
        self.assertEqual(len(case.prompts), want_prompts)

    def test_claude_ghost_send_seam_matrix(self):
        initial = self._cc(self._dim("运行测试确认结果…"))
        wrapped = ("─" * 49 + "\n❯\xa0" + self._dim("第一行")
                   + "\n" + self._dim("stale\n") + "─" * 49 + "\n")
        variants = (
            ("valid", initial, 0, 1),
            ("draft", self._cc("写一段草稿"), 6, 0),
            ("approval", self._cc(self._dim("Do you want to proceed?")),
             5, 0),
            ("unknown", self._cc(self._dim("some ghost…"), space=" "),
             8, 0),
            ("read_fail", (8, None), 8, 0),
        )
        for name, final, want_rc, want_prompts in variants:
            with self.subTest(name=name):
                self._assert_variant(initial, final, "claude", want_rc,
                                     want_prompts)

    def test_codex_bg_send_seam_matrix(self):
        initial = self._codex("› ")
        bg = "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
        pad = bg + " " * 23 + "\x1b[0m\n"
        wrapped = (pad + bg + "› first line of long draft\x1b[0m\n"
                   + bg + "  wrapped second line\x1b[0m\n" + pad)
        missing = (bg + "› \x1b[2mAsk Codex to do anything\x1b[0m\n" + pad)
        variants = (
            ("valid", initial, 0, 1),
            ("draft_wrap", wrapped, 6, 0),
            ("approval", APPROVAL, 5, 0),
            ("unknown", missing, 8, 0),
            ("read_fail", (8, None), 8, 0),
        )
        for name, final, want_rc, want_prompts in variants:
            with self.subTest(name=name):
                self._assert_variant(initial, final, "codex", want_rc,
                                     want_prompts)

    def test_pr55_review_final_check_regressions(self):
        old_body = ('{"shortid":"abcd12345678",'
                    '"status":"done","target":"w2:p9"}')
        initial_cc = self._cc(self._dim("运行测试确认结果…"))
        initial_cx = self._codex("› ")
        top = "─" * 41 + " agent ─"
        bot = "─" * 49
        bg = "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
        pad = bg + " " * 40 + "\x1b[0m\n"
        variants = (
            ("cc_below_approval", "claude", initial_cc,
             initial_cc + "Do you want to proceed? [y/N]\n", 5),
            ("codex_mid_no_bg", "codex", initial_cx,
             pad + "› \n" + pad, 8),
            ("cc_bright_space", "claude", initial_cc,
             top + "\n❯\xa0" + self._dim("Ask") + " "
             + self._dim("anything") + "\n" + bot + "\n", 8),
            ("cc_bright_draft", "claude", initial_cc,
             self._cc("\x1b[0mhello draft\x1b[0m"), 6),
        )
        for name, kind, initial, final, want_rc in variants:
            with self.subTest(name=name):
                case, rc, out, err, state = self._run(
                    initial, final, kind, old_record_body=old_body)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertGreaterEqual(state["initial_reads"], 1)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(state["guard_code"], want_rc)
                self.assertEqual(case.prompts, [])
                self.assertFalse(any(
                    "send-keys" in c[0] or "send-text" in c[0]
                    for c in case.calls))
                self.assertEqual(
                    sorted(n for n in os.listdir(case.state)
                           if n.endswith(".json")),
                    ["abcd12345678.json"])
                old_path = os.path.join(case.state, "abcd12345678.json")
                with open(old_path, encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), old_body)

    def test_pr55_round2_final_check_regressions(self):
        old_body = ('{"shortid":"abcd12345678",'
                    '"status":"done","target":"w2:p9"}')
        initial_cc = self._cc(self._dim("运行测试确认结果…"))
        initial_cx = self._codex("› ")
        top = "─" * 41 + " agent ─"
        bot = "─" * 49
        bg = "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
        pad = bg + " " * 40 + "\x1b[0m\n"
        variants = (
            ("cc_bar_pipe", "claude", initial_cc,
             top + "\n❯\xa0│\n" + bot + "\n", 6),
            ("cc_bar_heavy", "claude", initial_cc,
             top + "\n❯\xa0┃\n" + bot + "\n", 6),
            ("cc_bar_double", "claude", initial_cc,
             top + "\n❯\xa0║\n" + bot + "\n", 6),
            ("cc_dim_trailing_pipe", "claude", initial_cc,
             top + "\n❯\xa0" + self._dim("运行测试…") + "│\n"
             + bot + "\n", 6),
            ("cc_mismatched_borders", "claude", initial_cc,
             top + "\n│ ❯\xa0║\n" + bot + "\n", 6),
            ("cc_inner_pipe", "claude", initial_cc,
             top + "\n│ ❯\xa0│ │\n" + bot + "\n", 6),
            ("codex_only_prompt_bg_empty", "codex", initial_cx,
             pad + bg + "›\x1b[0m \n" + pad, 8),
            ("codex_only_prompt_bg_placeholder", "codex", initial_cx,
             pad + bg + "›\x1b[0m \x1b[2mAsk Codex to do anything"
             "\x1b[0m\n" + pad, 8),
            ("codex_placeholder_lost_bg", "codex", initial_cx,
             pad + bg + "› \x1b[0m\x1b[2mAsk Codex to do anything"
             "\x1b[0m\n" + pad, 8),
            ("codex_placeholder_gap_no_bg", "codex", initial_cx,
             pad + bg + "› \x1b[2mAsk\x1b[0m \x1b[2mCodex to do anything"
             "\x1b[0m\n" + pad, 8),
            ("codex_shaded_dim_ask_anything", "codex", initial_cx,
             self._codex("› \x1b[2mAsk anything\x1b[0m", history=()),
             8),
        )
        for name, kind, initial, final, want_rc in variants:
            with self.subTest(name=name):
                case, rc, out, err, state = self._run(
                    initial, final, kind, old_record_body=old_body)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertGreaterEqual(state["initial_reads"], 1)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(state["guard_code"], want_rc)
                self.assertEqual(case.prompts, [])
                self.assertFalse(any(
                    "send-keys" in c[0] or "send-text" in c[0]
                    for c in case.calls))
                self.assertEqual(
                    sorted(n for n in os.listdir(case.state)
                           if n.endswith(".json")),
                    ["abcd12345678.json"])
                old_path = os.path.join(case.state, "abcd12345678.json")
                with open(old_path, encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), old_body)

    def test_pr55_round3_extended_footer_dispatch(self):
        old_body = ('{"shortid":"abcd12345678",'
                    '"status":"done","target":"w2:p9"}')
        bg, reset = "\x1b[48;5;239m", "\x1b[0m"
        pad = bg + " " * 69 + reset + "\n"
        mid = (bg + "› \x1b[2mAsk Codex to do anything\x1b[22m"
               + " " * 43 + reset + "\n")
        path = ("~/workspace/" + "x" * 24
                + " | sample +2 | x1A | codex ·…")
        usage = ("↑123K ↓45K | AB12.34% | 1.23%/100K | TIME 1.2s"
                 " | ABC-1.2 Alpha ·…")
        usage2 = ("↑123K ↓45.67K | AB12.34% | 1.23%/100K | TIME 1.2s"
                  " | ABC-1.2 Alpha ·…")
        keys = "← for agents · ? for shortcuts"
        initial_cx = self._codex("› ")

        def box_with(footer):
            return pad + mid + pad + "".join(
                line + "\n" for line in footer)

        valid = (
            ("path_only", initial_cx, box_with([path]), 0, 1),
            ("usage_only", initial_cx, box_with([usage]), 0, 1),
            ("full_three_rows", initial_cx,
             box_with([path, usage, keys]), 0, 1),
            ("down_decimal_change",
             box_with([path, usage, keys]),
             box_with([path, usage2, keys]), 0, 1),
        )
        invalid = (
            ("input_draft", initial_cx,
             self._codex("› hello draft"), 6),
            ("approval", initial_cx, APPROVAL, 5),
            ("incomplete_bg", initial_cx, pad + "› \n" + pad, 8),
            ("pct_overflow", initial_cx,
             box_with(["↑123K ↓45K | AB101% | 1.23%/100K | TIME 1.2s"
                       " | ABC-1.2 Alpha ·…"]), 6),
            ("extra_free_text", initial_cx,
             box_with([path, "free text draft"]), 6),
        )
        for name, initial, final, want_rc, want_prompts in valid:
            with self.subTest(name=name):
                case, rc, out, err, state = self._run(
                    initial, final, "codex", old_record_body=old_body)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertGreaterEqual(state["initial_reads"], 1)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(state["guard_code"], want_rc)
                self.assertEqual(len(case.prompts), want_prompts)
                self.assertFalse(any(
                    "send-keys" in c[0] or "send-text" in c[0]
                    for c in case.calls))
                old_path = os.path.join(case.state, "abcd12345678.json")
                with open(old_path, encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), old_body)
        for name, initial, final, want_rc in invalid:
            with self.subTest(name=name):
                case, rc, out, err, state = self._run(
                    initial, final, "codex", old_record_body=old_body)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertGreaterEqual(state["initial_reads"], 1)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(state["guard_code"], want_rc)
                self.assertEqual(case.prompts, [])
                self.assertFalse(any(
                    "send-keys" in c[0] or "send-text" in c[0]
                    for c in case.calls))
                self.assertEqual(
                    sorted(n for n in os.listdir(case.state)
                           if n.endswith(".json")),
                    ["abcd12345678.json"])
                old_path = os.path.join(case.state, "abcd12345678.json")
                with open(old_path, encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), old_body)


class TestPiEditorFooterDispatch(unittest.TestCase):
    LITERALS = (
        "λ=warm │ ◇7 │ dev",
        "Δ9 · ◌2 · 缓存",
        "mode=quiet    q=3",
        "✦7 | sync=off | ⌁42",
        "栈=轻量  风向=北",
    )

    def _run_ask(self, initial, final, buffer=None):
        host = FrontendInputGuardTests("runTest")
        self.addCleanup(host.doCleanups)
        return host._run_ask_final_variant(initial, final, buffer=buffer)

    def _assert_no_keys(self, case):
        for call in case.calls:
            self.assertNotIn("send-keys", call[0])
            self.assertNotIn("send-text", call[0])

    def _assert_no_refusal_leak(self, case, out, err, markers):
        blob = out + err
        for marker in markers:
            self.assertNotIn(marker, blob)
        for dirpath, _dirs, files in os.walk(case.tmp.name):
            for name in files:
                path = os.path.join(dirpath, name)
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                for marker in markers:
                    self.assertNotIn(marker.encode("utf-8"), data)

    def test_pi_refresh_at_send_positive_matrix(self):
        def screen(branch="main", usage="20K/10K | ▄30%", inside=" ",
                   width=64):
            lines = ["─" * width, inside, "─" * width]
            if branch is not None:
                lines.append("…/demo | " + branch + " | demo | pi")
            if usage is not None:
                lines.append(usage)
            return "\n".join(lines) + "\n"

        branches = ["main", "main +2", "main ↑0↓0", "main ~1",
                    "feat/…demo", "main ↑1↓2 +3 ~1 ✱2"]
        cases = [(screen(b), screen(b)) for b in branches]
        cases += [(screen("main"), screen(b)) for b in branches[2:]]
        cases.append((screen(), screen(
            usage="↑20K ↓5K | R3K CH75.00% CP1 | 23.10%/128K TTFT 1.2s")))
        for width in (24, 25, 26, 64, 112):
            original = _PANE.pi_box_text(
                ["…/demo | main | demo | pi", "20K/10K | ▄30%"],
                width=width)
            custom = _PANE.pi_box_text([self.LITERALS[0]], width=width)
            notail = _PANE.pi_raw_box(" ", [], width=width)
            cases.extend([(custom, custom), (original, custom),
                          (custom, notail)])
        c1 = _PANE.pi_box_text([self.LITERALS[0]], width=64)
        c2 = _PANE.pi_box_text([self.LITERALS[0], self.LITERALS[1]], width=64)
        c3 = _PANE.pi_box_text([self.LITERALS[2], self.LITERALS[3],
                          self.LITERALS[4]], width=64)
        cases.extend([(c1, c2), (c2, c3)])
        for idx, (initial, final) in enumerate(cases):
            with self.subTest(idx=idx, initial=initial[:48],
                              final=final[:48]):
                buf = {"initial": initial, "final": final}
                snapshot = dict(buf)
                case, rc, out, err, state = self._run_ask(
                    initial, final, buffer=buf)
                self.assertEqual(buf, snapshot)
                self.assertEqual(rc, 0, (out, err))
                self.assertGreaterEqual(state["initial_reads"], 1)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(len(case.prompts), 1)
                self._assert_no_keys(case)

    def test_pi_refusal_matrix_no_side_effects_or_leaks(self):
        lits = self.LITERALS
        marker = "~/canary/path CANARY-77"
        native = _PANE.pi_box_text(["…/demo | main | demo | pi",
                              "20K/10K | ▄30%"], width=64)
        notail = _PANE.pi_raw_box(" ", [], width=64)
        custom = _PANE.pi_box_text([lits[0]], width=64)
        backgrounds = {"native": native, "notail": notail,
                       "custom": custom}

        def with_inner(text, inner):
            lines = text.splitlines()
            lines[1] = inner
            return "\n".join(lines) + "\n"

        for bg_name, good in backgrounds.items():
            bads = (
                ("draft", 6,
                 with_inner(good, "CANARY-DRAFT-77 " + marker)),
                ("approval", 5,
                 good + "Do you want to proceed? [y/N] " + marker + "\n"),
                ("conflict", 8,
                 good + "─" * 64 + " " + marker + "\n"),
                ("interaction", 8,
                 good + "Select an option: Press 1 to continue "
                 + marker + "\n"),
                ("prose", 8,
                 good + "some trailing terminal output text "
                 + marker + "\n"),
            )
            for label, want_rc, bad in bads:
                for position in ("initial", "final"):
                    with self.subTest(bg=bg_name, label=label,
                                      position=position):
                        if position == "initial":
                            initial, final = bad, good
                        else:
                            initial, final = good, bad
                        buf = {"initial": initial, "final": final}
                        snapshot = dict(buf)
                        case, rc, out, err, state = self._run_ask(
                            initial, final, buffer=buf)
                        self.assertEqual(buf, snapshot)
                        self.assertEqual(rc, want_rc, (out, err))
                        self.assertGreaterEqual(state["initial_reads"], 1)
                        self.assertEqual(
                            state["final_reads"],
                            0 if position == "initial" else 1)
                        self.assertEqual(case.prompts, [])
                        self._assert_no_keys(case)
                        self._assert_no_refusal_leak(
                            case, out, err,
                            [marker, "CANARY-DRAFT-77", "Do you want",
                             "Select an option",
                             "some trailing terminal output text"])
                        self.assertEqual(case._running_records(), [])

    def test_pi_priority_combinations_at_send(self):
        good = _PANE.pi_box_text(["…/demo | main | demo | pi",
                            "20K/10K | ▄30%"], width=64)
        bads = (
            ("draft_over_bad_footer", 6,
             _PANE.pi_raw_box("draft", ["Select an option: Press 1 to continue"],
                        width=64)),
            ("approval_over_bad_footer", 5,
             _PANE.pi_raw_box("Do you want to proceed? [y/N]",
                        ["Select an option: Press 1 to continue"],
                        width=64)),
            ("conflict_over_draft", 8,
             _PANE.pi_raw_box("draft", ["─" * 64], width=64)),
            ("approval_over_conflict", 5,
             _PANE.pi_raw_box(" ", ["─" * 64, "Do you want to proceed? [y/N]"],
                        width=64)),
        )
        for label, want_rc, bad in bads:
            for position in ("initial", "final"):
                with self.subTest(label=label, position=position):
                    if position == "initial":
                        initial, final = bad, good
                    else:
                        initial, final = good, bad
                    case, rc, out, err, state = self._run_ask(
                        initial, final)
                    self.assertEqual(rc, want_rc, (out, err))
                    self.assertGreaterEqual(state["initial_reads"], 1)
                    self.assertEqual(
                        state["final_reads"],
                        0 if position == "initial" else 1)
                    self.assertEqual(case.prompts, [])
                    self._assert_no_keys(case)
                    self.assertEqual(case._running_records(), [])


    def test_g3_approval_overlay_and_softwrap_at_send(self):
        def box(pre=(), tail=(), width=64):
            return "\n".join([*pre, "─" * width, " ", "─" * width,
                              *tail]) + "\n"

        menu = ["Do you want to proceed?", "❯ 1. Yes", "  2. No"]
        cases = []
        for marker in ("Last output", "✓ Done"):
            for gap in ([], [" "]):
                cases.append((box(pre=[marker] + menu + gap), 5))
                cases.append((box(pre=menu + [marker] + gap), 0))
        cases.extend([
            (box(pre=menu + [" ", " "]), 0),
            (box(pre=["  1. Yes", "❯ 2. No"]), 5),
            (box(tail=["q=1 | state=idle | appro", "val | y=2"], width=24),
             5),
            (box(tail=["Do you wa", "nt to proceed?"]), 5),
            (box(tail=["ap", "pro", "val"]), 5),
            (box(tail=["q=1 | user", "input | y=2"]), 0),
            (box(tail=["q=1 | state=idle | appro ", "val | y=2"]), 0),
            (box(tail=["Do you wa ", "nt to proceed?"]), 8),
            (box(tail=["appro", "valx"]), 8),
            (box(tail=["Build 2"]), 8),
            (box(tail=["Step 1"]), 8),
            (box(tail=["v2"]), 8),
            (box(tail=["/quit"]), 8),
            (box(tail=["mode=on · 1. Start"]), 8),
            (box(tail=["mode=on · $ 3"]), 8),
            (box(tail=["mode=on · # 3"]), 8),
            (box(tail=["device=4 | user input 2x · other"]), 8),
            (box(tail=["…demo | main | section | pi", "3K/1M ▄4%"]), 8),
            (box(tail=["⏣ custom-widget v2 ▪ 73"]), 8),
            (box(tail=["main ↑1↓2 +3 ~1 ✱2"]), 8),
            (box(tail=["R3K CH75.00% CP1"]), 8),
            (box(tail=["~/demo"]), 0),
            (box(tail=["feat/…demo"]), 0),
            (box(tail=["~/demo (dev)"]), 0),
            (box(tail=["phase=calm"]), 0),
            (box(tail=["q:7 unit=秒"]), 0),
            (box(tail=["⏣ custom-widget v2 | ▪ 73"]), 0),
            (box(tail=["main | ↑1↓2 +3 ~1 ✱2"]), 0),
            (box(tail=["R3K | CH75.00% | CP1"]), 0),
        ])
        good = box(tail=["…demo | main | demo | pi", "20K/10K | ▄30%"])
        for idx, (bad, want_rc) in enumerate(cases):
            for position in ("initial", "final"):
                with self.subTest(idx=idx, position=position):
                    if position == "initial":
                        initial, final = bad, good
                    else:
                        initial, final = good, bad
                    case, rc, out, err, state = self._run_ask(
                        initial, final)
                    self.assertEqual(rc, want_rc, (out, err))
                    self.assertGreaterEqual(state["initial_reads"], 1)
                    self.assertEqual(
                        state["final_reads"],
                        0 if position == "initial" and want_rc else 1)
                    self.assertEqual(len(case.prompts),
                                     1 if want_rc == 0 else 0)
                    self._assert_no_keys(case)
                    if want_rc:
                        self.assertEqual(case._running_records(), [])

    def test_blocked_pi_invalid_ansi_at_send(self):
        bad = "\x1b[1;1H"
        host = FrontendInputGuardTests("runTest")
        host.setUp()
        self.addCleanup(host.doCleanups)
        self.addCleanup(host.tearDown)
        rc, payload, out, err, reads = host._ask_meta(
            [bad], "pi", "blocked")
        self.assertEqual(rc, 5, (out, err))
        self.assertEqual(payload.get("error"), "approval_pending")
        self.assertEqual(host.prompts, [])
        host2 = FrontendInputGuardTests("runTest")
        host2.setUp()
        self.addCleanup(host2.doCleanups)
        self.addCleanup(host2.tearDown)
        rc2, payload2, out2, err2, reads2 = host2._ask_meta(
            [bad], "claude", "blocked")
        self.assertEqual(rc2, 8, (out2, err2))
        self.assertEqual(payload2.get("error"), "input_unverified")
        self.assertEqual(host2.prompts, [])


class TestIssue56BPriorPiWork(unittest.TestCase):
    OLD_SID = "a1b2c3d4e5f6"
    OTHER_SID = "b2c3d4e5f6a1"
    LITERALS = (
        "λ=warm │ ◇7 │ dev",
        "Δ9 · ◌2 · 缓存",
        "mode=quiet    q=3",
        "✦7 | sync=off | ⌁42",
        "栈=轻量  风向=北",
    )

    @contextlib.contextmanager
    def _ledger_env(self, case):
        keys = ("HAO_STATE_DIR", "HAO_TRUST_DIR", "HOME", "TMPDIR",
                "XDG_STATE_HOME", "HERDR_PANE_ID", "HAO_EGRESS_CONFIG")
        saved = {k: os.environ.get(k) for k in keys}
        os.environ.update({
            "HAO_STATE_DIR": case.state,
            "HAO_TRUST_DIR": case.trust,
            "HOME": case.tmp.name,
            "TMPDIR": case.tmp.name,
            "XDG_STATE_HOME": os.path.join(case.tmp.name, "xdg"),
        })
        os.environ.pop("HERDR_PANE_ID", None)
        os.environ.pop("HAO_EGRESS_CONFIG", None)
        try:
            yield
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def _make_case(self, kind="pi", width=None):
        case = FrontendInputGuardTests("runTest")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        case.agent_kind = kind
        case.agent_status = "idle"
        if width is not None:
            orig = case._fake_herdr

            def fake_herdr(args, machine=None, _orig=orig, _w=width,
                           _case=case):
                if args[:2] == ["pane", "layout"]:
                    _case.calls.append((list(args), machine))
                    pane = (args[args.index("--pane") + 1]
                            if "--pane" in args else args[-1])
                    return 0, json.dumps({"result": {"layout": {
                        "panes": [{"pane_id": pane,
                                   "rect": {"width": _w}}]}}}), ""
                return _orig(args, machine)
            case._fake_herdr = fake_herdr
        return case

    def _run_ask(self, case, initial, final, argv=None):
        state = {"at_send": False, "initial_reads": 0,
                 "final_reads": 0, "guard_code": None}
        orig_send = hao._send_agent_prompt

        def wrapped_send(*a, _orig=orig_send, **k):
            state["at_send"] = True
            try:
                res = _orig(*a, **k)
                if isinstance(res, tuple):
                    state["guard_code"] = res[0]
                return res
            finally:
                state["at_send"] = False

        def snap(pane, machine=None):
            if state["at_send"]:
                state["final_reads"] += 1
                return final if isinstance(final, tuple) else (0, final)
            state["initial_reads"] += 1
            return 0, initial

        with mock.patch.object(hao, "_send_agent_prompt",
                               side_effect=wrapped_send), \
                mock.patch.object(hao, "_read_input_snapshot",
                                  side_effect=snap):
            rc, out, err = case._run_cli(
                argv or ["ask", "w2:p9", "ordinary task text", "--json"])
        return rc, out, err, state

    def _seed_old(self, case, sid=None, target="w2:p9", mode="file",
                  body="OLD-RESULT-CANARY"):
        sid = sid or self.OLD_SID
        token = "hao-" + sid + "ff01"
        result_path = None
        with self._ledger_env(case):
            ledger_mod = hao._load_module("hao_ledger", "ledger.py")
            if mode == "file":
                result_path = ledger_mod.pane_result_path(target)
                os.makedirs(os.path.dirname(result_path), exist_ok=True)
                with open(result_path, "w", encoding="utf-8") as fh:
                    fh.write(body)
            fields = {"token": token, "target": target, "mode": mode,
                      "wake": None, "prompt": "old task prompt"}
            if result_path is not None:
                fields["result_path"] = result_path
            lg = ledger_mod.Ledger()
            lg.write_running(sid, **fields)
            hits = [r.get("shortid")
                    for r in lg.running_for(target, None)]
            self.assertIn(sid, hits)
        seeded = {
            "sid": sid,
            "token": token,
            "record_path": os.path.join(case.state, sid + ".json"),
            "result_path": result_path,
        }
        self.assertTrue(os.path.exists(seeded["record_path"]))
        if result_path is not None:
            self.assertTrue(os.path.exists(result_path))
        return seeded

    def _fingerprint(self, path):
        self.assertTrue(os.path.exists(path), "missing file: " + path)
        st = os.stat(path)
        with open(path, "rb") as fh:
            data = fh.read()
        return data, st.st_mtime_ns

    def _assert_no_keys(self, case):
        for call in case.calls:
            self.assertNotIn("send-keys", call[0])
            self.assertNotIn("send-text", call[0])

    def _assert_untouched(self, case, seeded, state_files, result_files,
                          old_state_fp, old_result_fp, target="w2:p9"):
        self.assertTrue(os.path.exists(seeded["record_path"]))
        self.assertEqual(self._fingerprint(seeded["record_path"]),
                         old_state_fp)
        if seeded["result_path"] is not None:
            self.assertTrue(os.path.exists(seeded["result_path"]))
            self.assertEqual(self._fingerprint(seeded["result_path"]),
                             old_result_fp)
            results_dir = os.path.dirname(seeded["result_path"])
            self.assertEqual(sorted(os.listdir(results_dir)),
                             result_files)
        self.assertEqual(sorted(os.listdir(case.state)), state_files)
        with self._ledger_env(case):
            lg = hao._load_module("hao_ledger", "ledger.py").Ledger()
            rec = lg.get(seeded["sid"])
            self.assertIsNotNone(rec)
            self.assertEqual(rec.get("status"), "running")
            self.assertEqual(rec, json.loads(old_state_fp[0].decode("utf-8")))
            hits = [r.get("shortid")
                    for r in lg.running_for(target, None)]
            self.assertEqual(hits, [seeded["sid"]])

    def _standard_pi(self, width=64, interior=" "):
        return _PANE.pi_box_text(
            ["…demo | main | demo | pi", "20K/10K | ▄30%"],
            width=width, interior=interior)

    def test_final_refusal_preserves_prior_pi_running_and_file_result(self):
        initial = self._standard_pi()
        variants = (
            ("draft", self._standard_pi(interior="draft"), 6),
            ("approval", initial + "Do you want to proceed? [y/N]\n", 5),
            ("interaction",
             initial + "Select an option: Press 1 to continue\n", 8),
            ("unassigned",
             initial + "some trailing terminal output text\n", 8),
            ("geometry", initial + "─" * 64 + "\n", 8),
        )
        for argv in (
                ["ask", "w2:p9", "ordinary task text", "--mode", "file",
                 "--json"],
                ["ask", "w2:p9", "ordinary task text", "--json"]):
            for name, final, want_rc in variants:
                with self.subTest(mode=argv[-2], name=name):
                    case = self._make_case("pi")
                    seeded = self._seed_old(case)
                    state_files = sorted(os.listdir(case.state))
                    results_dir = os.path.dirname(seeded["result_path"])
                    result_files = sorted(os.listdir(results_dir))
                    old_state_fp = self._fingerprint(seeded["record_path"])
                    old_result_fp = self._fingerprint(seeded["result_path"])
                    rc, out, err, state = self._run_ask(
                        case, initial, final, argv)
                    self.assertEqual(rc, want_rc, (out, err))
                    self.assertGreaterEqual(state["initial_reads"], 1)
                    self.assertEqual(state["final_reads"], 1)
                    self.assertEqual(state["guard_code"], want_rc)
                    self.assertEqual(case.prompts, [])
                    self._assert_no_keys(case)
                    self._assert_untouched(
                        case, seeded, state_files, result_files,
                        old_state_fp, old_result_fp)

    def test_explicit_and_narrow_file_mode_preserve_old_result(self):
        initial = self._standard_pi(width=24)
        final = self._standard_pi(width=24, interior="draft")
        for name, width, argv, want_rc in (
                ("explicit", None,
                 ["ask", "w2:p9", "ordinary task text", "--mode", "file",
                  "--json"], 6),
                ("narrow_auto", 24,
                 ["ask", "w2:p9", "ordinary task text", "--json"], 6),
                ("explicit_approval", None,
                 ["ask", "w2:p9", "ordinary task text", "--mode", "file",
                  "--json"], 5)):
            with self.subTest(name=name):
                case = self._make_case("pi", width=width)
                seeded = self._seed_old(case)
                state_files = sorted(os.listdir(case.state))
                results_dir = os.path.dirname(seeded["result_path"])
                result_files = sorted(os.listdir(results_dir))
                old_state_fp = self._fingerprint(seeded["record_path"])
                old_result_fp = self._fingerprint(seeded["result_path"])
                bad = (initial + "Do you want to proceed? [y/N]\n"
                       if want_rc == 5 else final)
                rc, out, err, state = self._run_ask(
                    case, initial, bad, argv)
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(state["guard_code"], want_rc)
                self.assertEqual(case.prompts, [])
                self._assert_no_keys(case)
                self._assert_untouched(
                    case, seeded, state_files, result_files,
                    old_state_fp, old_result_fp)
                if width is not None:
                    layout_calls = [c for c in case.calls
                                    if c[0][:2] == ["pane", "layout"]]
                    self.assertGreaterEqual(len(layout_calls), 1)

    def test_final_allow_supersedes_old_running_and_replaces_old_result(self):
        initial = self._standard_pi()
        good_final = _PANE.pi_box_text([self.LITERALS[0], self.LITERALS[3]],
                                       width=64)
        for name, width, argv in (
                ("explicit", None,
                 ["ask", "w2:p9", "ordinary task text", "--mode", "file",
                  "--json"]),
                ("narrow_auto", 24,
                 ["ask", "w2:p9", "ordinary task text", "--json"])):
            with self.subTest(name=name):
                case = self._make_case("pi", width=width)
                seeded = self._seed_old(case)
                old_exists = {"at_prompt": None}
                orig = case._fake_herdr

                def watch(args, machine=None, _orig=orig,
                          _path=seeded["result_path"], _flag=old_exists,
                          _case=case):
                    if args[:2] == ["agent", "prompt"]:
                        _flag["at_prompt"] = os.path.exists(_path)
                        _case.agent_status = "working"
                    return _orig(args, machine)
                case._fake_herdr = watch
                rc, out, err, state = self._run_ask(
                    case, initial, good_final, argv)
                self.assertEqual(rc, 0, (out, err))
                self.assertGreaterEqual(state["initial_reads"], 1)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(state["guard_code"], 0)
                self.assertEqual(len(case.prompts), 1)
                self._assert_no_keys(case)
                self.assertIs(old_exists["at_prompt"], False)
                self.assertTrue(os.path.exists(seeded["record_path"]))
                self.assertFalse(os.path.exists(seeded["result_path"]))
                with self._ledger_env(case):
                    lg = hao._load_module("hao_ledger", "ledger.py").Ledger()
                    old_rec = lg.get(seeded["sid"])
                    self.assertEqual(old_rec.get("status"), "cancelled")
                    data = json.loads(out)
                    new_sid = data["shortid"]
                    self.assertEqual(old_rec.get("superseded_by"), new_sid)
                    new_rec = lg.get(new_sid)
                    self.assertEqual(new_rec.get("status"), "running")
                    self.assertEqual(new_rec.get("result_path"),
                                     seeded["result_path"])
                    self.assertEqual(data.get("mode"), "file")
                    self.assertEqual(data.get("result_path"),
                                     seeded["result_path"])

    def test_other_target_running_and_non_pi_control(self):
        initial = self._standard_pi()
        final = self._standard_pi(interior="draft")
        case = self._make_case("pi")
        seeded = self._seed_old(case, sid=self.OTHER_SID, target="w2:p1")
        state_files = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files = sorted(os.listdir(results_dir))
        old_state_fp = self._fingerprint(seeded["record_path"])
        old_result_fp = self._fingerprint(seeded["result_path"])
        rc, out, err, state = self._run_ask(
            case, initial, final,
            ["ask", "w2:p9", "ordinary task text", "--mode", "file",
             "--json"])
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(case.prompts, [])
        self._assert_no_keys(case)
        self._assert_untouched(
            case, seeded, state_files, result_files,
            old_state_fp, old_result_fp, target="w2:p1")
        # Non-Pi ordinary ask keeps its original behavior on final refusal.
        case_claude = self._make_case("claude")
        seeded_claude = self._seed_old(case_claude)
        rc2, out2, err2, state2 = self._run_ask(
            case_claude, EMPTY, DRAFT,
            ["ask", "w2:p9", "ordinary task text", "--mode", "file",
             "--json"])
        self.assertEqual(rc2, 6, (out2, err2))
        self.assertEqual(state2["final_reads"], 1)
        self.assertEqual(case_claude.prompts, [])
        self._assert_no_keys(case_claude)
        with self._ledger_env(case_claude):
            lg = hao._load_module("hao_ledger", "ledger.py").Ledger()
            old_rec = lg.get(seeded_claude["sid"])
            self.assertEqual(old_rec.get("status"), "cancelled")
            self.assertTrue(old_rec.get("superseded_by"))
        self.assertFalse(os.path.exists(seeded_claude["result_path"]))
        # Non-Pi ordinary ask positive replacement still sends once.
        case_claude2 = self._make_case("claude")
        seeded_claude2 = self._seed_old(case_claude2)
        orig_c = case_claude2._fake_herdr

        def claude_watch(args, machine=None, _orig=orig_c,
                         _case=case_claude2):
            if args[:2] == ["agent", "prompt"]:
                _case.agent_status = "working"
            return _orig(args, machine)
        case_claude2._fake_herdr = claude_watch
        rc3, out3, err3, state3 = self._run_ask(
            case_claude2, EMPTY, EMPTY,
            ["ask", "w2:p9", "ordinary task text", "--mode", "file",
             "--json"])
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertEqual(len(case_claude2.prompts), 1)
        with self._ledger_env(case_claude2):
            lg = hao._load_module("hao_ledger", "ledger.py").Ledger()
            old_rec = lg.get(seeded_claude2["sid"])
            self.assertEqual(old_rec.get("status"), "cancelled")
            self.assertEqual(old_rec.get("superseded_by"),
                             json.loads(out3)["shortid"])
        self.assertFalse(os.path.exists(seeded_claude2["result_path"]))

    # ---- G3 rework: preflight lock / staging / publish behavior ----

    def _g3_ledger(self):
        return hao._load_module("hao_ledger", "ledger.py")

    def _g3_read_record(self, case, sid):
        with self._ledger_env(case):
            return self._g3_ledger().Ledger().get(sid)

    def _g3_file_argv(self, extra=()):
        return ["ask", "w2:p9", "ordinary task text", "--mode", "file",
                *list(extra), "--json"]

    def _g3_run_with(self, case, initial, final, argv=None, on_final=None):
        state = {"at_send": False, "initial_reads": 0, "final_reads": 0,
                 "guard_code": None}
        orig_send = hao._send_agent_prompt

        def wrapped_send(*a, _orig=orig_send, **k):
            state["at_send"] = True
            try:
                res = _orig(*a, **k)
                if isinstance(res, tuple):
                    state["guard_code"] = res[0]
                return res
            finally:
                state["at_send"] = False

        def snap(pane, machine=None):
            if state["at_send"]:
                state["final_reads"] += 1
                if on_final is not None and state["final_reads"] == 1:
                    on_final()
                return final if isinstance(final, tuple) else (0, final)
            state["initial_reads"] += 1
            return 0, initial

        with mock.patch.object(hao, "_send_agent_prompt",
                               side_effect=wrapped_send), \
                mock.patch.object(hao, "_read_input_snapshot",
                                  side_effect=snap):
            rc, out, err = case._run_cli(
                argv or ["ask", "w2:p9", "ordinary task text", "--json"])
        return rc, out, err, state

    def _g3_fake_ledger_time(self):
        real_time = time
        clock = {"now": 1000.0, "sleeps": []}

        class FakeTime:
            def __getattr__(self, name):
                if name == "time":
                    return lambda: clock["now"]
                if name == "monotonic":
                    return lambda: clock["now"]
                if name == "sleep":
                    def sleep(sec):
                        clock["sleeps"].append(sec)
                        clock["now"] += float(sec)
                    return sleep
                return getattr(real_time, name)

        return FakeTime(), clock

    def _g3_assert_no_temp(self, case, extra_dirs=()):
        dirs = [case.state, *list(extra_dirs)]
        for directory in dirs:
            if not os.path.isdir(directory):
                continue
            for name in os.listdir(directory):
                self.assertFalse(name.startswith(".pi-"),
                                 (directory, name))

    def _g3_assert_locks_free(self, case):
        if not os.path.isdir(case.state):
            return
        for name in os.listdir(case.state):
            if not name.endswith(".json.lock"):
                continue
            path = os.path.join(case.state, name)
            fd = os.open(path, os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _g3_assert_no_marker(self, case, out, err, marker):
        self.assertNotIn(marker, out + err)
        for dirpath, _dirs, files in os.walk(case.tmp.name):
            for name in files:
                path = os.path.join(dirpath, name)
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                except OSError:
                    continue
                self.assertNotIn(marker.encode("utf-8"), data, path)

    def test_lock_busy(self):
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi()
        case = self._make_case("pi")
        seeded = self._seed_old(case)
        state_files = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files = sorted(os.listdir(results_dir))
        old_state_fp = self._fingerprint(seeded["record_path"])
        old_result_fp = self._fingerprint(seeded["result_path"])
        old_lock = seeded["record_path"] + ".lock"
        fd = os.open(old_lock, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fake_time, clock = self._g3_fake_ledger_time()
        attempts = []
        orig_try = getattr(ledger_mod, "_try_pi_record_lock", None)
        try:
            with contextlib.ExitStack() as stack:
                stack.enter_context(
                    mock.patch.object(ledger_mod, "time", fake_time))
                if orig_try is not None:
                    def spy(path, _orig=orig_try):
                        attempts.append(path)
                        return _orig(path)
                    stack.enter_context(mock.patch.object(
                        ledger_mod, "_try_pi_record_lock", side_effect=spy))
                rc, out, err, state = self._run_ask(
                    case, initial, initial,
                    self._g3_file_argv())
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(case.prompts, [])
        self.assertGreaterEqual(state["initial_reads"], 1)
        self.assertEqual(state["final_reads"], 0)
        self.assertEqual(clock["sleeps"], [])
        self.assertEqual(len(attempts), len(set(attempts)))
        self._assert_no_keys(case)
        self._assert_untouched(case, seeded, state_files, result_files,
                               old_state_fp, old_result_fp)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        # Target placeholder conflict: existing foreign placeholder is busy
        # and must not be preempted or removed.
        with self._ledger_env(case):
            placeholder = ledger_mod._pi_pane_lock_path("w2:p9")
        ph_fd = os.open(placeholder, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                        | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.write(ph_fd, b"foreign-pane-holder")
        finally:
            os.close(ph_fd)
        ph_st = os.lstat(placeholder)
        with_state = sorted(os.listdir(case.state))
        fake2, clock2 = self._g3_fake_ledger_time()
        with mock.patch.object(ledger_mod, "time", fake2):
            rc2, out2, err2, state2 = self._run_ask(
                case, initial, initial, self._g3_file_argv())
        self.assertEqual(rc2, 6, (out2, err2))
        self.assertEqual(case.prompts, [])
        self.assertEqual(state2["final_reads"], 0)
        self.assertEqual(clock2["sleeps"], [])
        self.assertEqual(os.lstat(placeholder).st_ino, ph_st.st_ino)
        with open(placeholder, "rb") as fh:
            self.assertEqual(fh.read(), b"foreign-pane-holder")
        self.assertEqual(sorted(os.listdir(case.state)), with_state)
        self.assertEqual(self._fingerprint(seeded["record_path"]),
                         old_state_fp)
        self.assertEqual(self._fingerprint(seeded["result_path"]),
                         old_result_fp)
        self.assertEqual(sorted(os.listdir(results_dir)), result_files)
        with self._ledger_env(case):
            lg = ledger_mod.Ledger()
            rec = lg.get(seeded["sid"])
            self.assertEqual(rec.get("status"), "running")
            hits = [r.get("shortid") for r in lg.running_for("w2:p9", None)]
            self.assertEqual(hits, [seeded["sid"]])
        os.unlink(placeholder)
        # After releasing both the lock and the placeholder, a fresh
        # retry reads the screen again and succeeds.
        fake3, clock3 = self._g3_fake_ledger_time()
        with mock.patch.object(ledger_mod, "time", fake3):
            rc3, out3, err3, state3 = self._run_ask(
                case, initial, initial, self._g3_file_argv())
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertGreaterEqual(state3["initial_reads"], 1)
        self.assertEqual(state3["final_reads"], 1)
        self.assertEqual(len(case.prompts), 1)
        self.assertEqual(clock3["sleeps"], [])
        self.assertEqual(len(case._running_records()), 1)
        self._assert_no_keys(case)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)

    def test_stale_generation(self):
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi()
        # (a) old record completes via write_done before the lock is taken.
        case = self._make_case("pi")
        seeded = self._seed_old(case)
        state_files = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files = sorted(os.listdir(results_dir))
        orig_rf = ledger_mod.Ledger.running_for
        fired = {"done": False}

        def done_hook(self_led, *a, **k):
            res = orig_rf(self_led, *a, **k)
            if not fired["done"] and a and a[0] == "w2:p9":
                fired["done"] = True
                with open(seeded["result_path"], "w",
                          encoding="utf-8") as fh:
                    fh.write("FRESH-RESULT-33")
                ledger_mod.Ledger().write_done(
                    seeded["sid"], result_path=seeded["result_path"])
            return res

        with mock.patch.object(ledger_mod.Ledger, "running_for",
                               done_hook):
            rc, out, err, state = self._run_ask(
                case, initial, initial, self._g3_file_argv())
        self.assertTrue(fired["done"])
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(case.prompts, [])
        self.assertEqual(state["final_reads"], 0)
        rec = self._g3_read_record(case, seeded["sid"])
        self.assertEqual(rec.get("status"), "done")
        with open(seeded["result_path"], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "FRESH-RESULT-33")
        self.assertEqual(sorted(os.listdir(case.state)), state_files)
        self.assertEqual(sorted(os.listdir(results_dir)), result_files)
        self._assert_no_keys(case)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        # (b) old record token changes before the lock is taken.
        case_t = self._make_case("pi")
        seeded_t = self._seed_old(case_t)
        state_files_t = sorted(os.listdir(case_t.state))
        results_dir_t = os.path.dirname(seeded_t["result_path"])
        result_files_t = sorted(os.listdir(results_dir_t))
        old_res_fp_t = self._fingerprint(seeded_t["result_path"])
        fired_t = {"done": False}

        def token_hook(self_led, *a, **k):
            res = orig_rf(self_led, *a, **k)
            if not fired_t["done"] and a and a[0] == "w2:p9":
                fired_t["done"] = True
                ledger_mod.Ledger().write_running(
                    seeded_t["sid"], token="fresh-token-77")
            return res

        with mock.patch.object(ledger_mod.Ledger, "running_for",
                               token_hook):
            rc_t, out_t, err_t, state_t = self._run_ask(
                case_t, initial, initial, self._g3_file_argv())
        self.assertTrue(fired_t["done"])
        self.assertEqual(rc_t, 6, (out_t, err_t))
        self.assertEqual(case_t.prompts, [])
        self.assertEqual(state_t["final_reads"], 0)
        rec_t = self._g3_read_record(case_t, seeded_t["sid"])
        self.assertEqual(rec_t.get("token"), "fresh-token-77")
        self.assertEqual(rec_t.get("status"), "running")
        self.assertEqual(self._fingerprint(seeded_t["result_path"]),
                         old_res_fp_t)
        self.assertEqual(sorted(os.listdir(case_t.state)),
                         state_files_t)
        self.assertEqual(sorted(os.listdir(results_dir_t)),
                         result_files_t)
        self._assert_no_keys(case_t)
        self._g3_assert_no_temp(case_t, [results_dir_t])
        self._g3_assert_locks_free(case_t)
        # (c) an unclaimed done record begins pointing at the result file.
        case_o = self._make_case("pi")
        seeded_o = self._seed_old(case_o)
        state_files_o = sorted(os.listdir(case_o.state))
        results_dir_o = os.path.dirname(seeded_o["result_path"])
        result_files_o = sorted(os.listdir(results_dir_o))
        old_rec_fp_o = self._fingerprint(seeded_o["record_path"])
        old_res_fp_o = self._fingerprint(seeded_o["result_path"])
        other_sid = "b2c3d4e5f6a1"
        fired_o = {"done": False}

        def owner_hook(self_led, *a, **k):
            res = orig_rf(self_led, *a, **k)
            if not fired_o["done"] and a and a[0] == "w2:p9":
                fired_o["done"] = True
                ledger_mod.Ledger().write_done(
                    other_sid, result_path=seeded_o["result_path"],
                    target="w2:p1")
            return res

        with mock.patch.object(ledger_mod.Ledger, "running_for",
                               owner_hook):
            rc_o, out_o, err_o, state_o = self._run_ask(
                case_o, initial, initial, self._g3_file_argv())
        self.assertTrue(fired_o["done"])
        self.assertEqual(rc_o, 6, (out_o, err_o))
        self.assertEqual(case_o.prompts, [])
        self.assertEqual(state_o["final_reads"], 0)
        self.assertEqual(self._fingerprint(seeded_o["record_path"]),
                         old_rec_fp_o)
        self.assertEqual(self._fingerprint(seeded_o["result_path"]),
                         old_res_fp_o)
        other_rec = self._g3_read_record(case_o, other_sid)
        self.assertEqual(other_rec.get("status"), "done")
        expected_files = sorted(state_files_o + [
            other_sid + ".json", other_sid + ".json.lock"])
        self.assertEqual(sorted(os.listdir(case_o.state)), expected_files)
        self.assertEqual(sorted(os.listdir(results_dir_o)),
                         result_files_o)
        self._assert_no_keys(case_o)
        self._g3_assert_no_temp(case_o, [results_dir_o])
        self._g3_assert_locks_free(case_o)
        # (d) the shared result file is replaced during the final read.
        case_r = self._make_case("pi")
        seeded_r = self._seed_old(case_r)
        state_files_r = sorted(os.listdir(case_r.state))
        results_dir_r = os.path.dirname(seeded_r["result_path"])
        result_files_r = sorted(os.listdir(results_dir_r))
        old_rec_fp_r = self._fingerprint(seeded_r["record_path"])

        def replace_during_final():
            with open(seeded_r["result_path"], "w",
                      encoding="utf-8") as fh:
                fh.write("REPLACED-IN-FINAL-READ")

        rc_r, out_r, err_r, state_r = self._g3_run_with(
            case_r, initial, initial, argv=self._g3_file_argv(),
            on_final=replace_during_final)
        self.assertEqual(rc_r, 6, (out_r, err_r))
        self.assertEqual(case_r.prompts, [])
        self.assertEqual(state_r["final_reads"], 1)
        self.assertEqual(self._fingerprint(seeded_r["record_path"]),
                         old_rec_fp_r)
        with open(seeded_r["result_path"], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "REPLACED-IN-FINAL-READ")
        self.assertEqual(sorted(os.listdir(case_r.state)), state_files_r)
        self.assertEqual(sorted(os.listdir(results_dir_r)),
                         result_files_r)
        self._assert_no_keys(case_r)
        self._g3_assert_no_temp(case_r, [results_dir_r])
        self._g3_assert_locks_free(case_r)

    def test_strict_stage_failure(self):
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi()
        # (a) strict new-record staging failure: 8, zero send, old untouched.
        case = self._make_case("pi")
        seeded = self._seed_old(case)
        state_files = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files = sorted(os.listdir(results_dir))
        old_state_fp = self._fingerprint(seeded["record_path"])
        old_result_fp = self._fingerprint(seeded["result_path"])
        with mock.patch.object(ledger_mod, "_stage_pi_json",
                               side_effect=OSError("injected stage"),
                               create=True), \
                mock.patch.object(ledger_mod.Ledger, "write_running",
                                  side_effect=OSError("injected write")):
            rc, out, err, state = self._run_ask(
                case, initial, initial,
                self._g3_file_argv(["--strict-ledger"]))
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self.assertEqual(state["final_reads"], 0)
        self._assert_no_keys(case)
        self._assert_untouched(case, seeded, state_files, result_files,
                               old_state_fp, old_result_fp)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        # (b) non-strict first dispatch may degrade after final read.
        case_d = self._make_case("pi")
        with mock.patch.object(ledger_mod, "_stage_pi_json",
                               side_effect=OSError("injected stage"),
                               create=True), \
                mock.patch.object(ledger_mod.Ledger, "write_running",
                                  side_effect=OSError("injected write")):
            rc_d, out_d, err_d, state_d = self._run_ask(
                case_d, initial, initial)
        self.assertEqual(rc_d, 0, (out_d, err_d))
        self.assertEqual(len(case_d.prompts), 1)
        self.assertEqual(state_d["final_reads"], 1)
        self.assertEqual(case_d._running_records(), [])
        self._assert_no_keys(case_d)
        self._g3_assert_no_temp(case_d)
        # (c) strict publish failure: 8, zero send, old untouched.
        case_p = self._make_case("pi")
        seeded_p = self._seed_old(case_p)
        state_files_p = sorted(os.listdir(case_p.state))
        results_dir_p = os.path.dirname(seeded_p["result_path"])
        result_files_p = sorted(os.listdir(results_dir_p))
        old_state_fp_p = self._fingerprint(seeded_p["record_path"])
        old_result_fp_p = self._fingerprint(seeded_p["result_path"])
        real_link = os.link
        failed_p = {"done": False}

        def link_wrapper(src, dst, *a, **k):
            if (not failed_p["done"] and isinstance(dst, str)
                    and dst.endswith(".json")
                    and os.path.dirname(dst) == case_p.state
                    and not os.path.basename(dst).startswith(".")):
                failed_p["done"] = True
                raise OSError("injected publish link")
            return real_link(src, dst, *a, **k)

        with mock.patch.object(os, "link", side_effect=link_wrapper):
            rc_p, out_p, err_p, state_p = self._run_ask(
                case_p, initial, initial,
                self._g3_file_argv(["--strict-ledger"]))
        self.assertTrue(failed_p["done"])
        self.assertEqual(rc_p, 8, (out_p, err_p))
        self.assertEqual(case_p.prompts, [])
        self.assertEqual(state_p["final_reads"], 1)
        self._assert_no_keys(case_p)
        self._assert_untouched(case_p, seeded_p, state_files_p,
                               result_files_p, old_state_fp_p,
                               old_result_fp_p)
        self._g3_assert_no_temp(case_p, [results_dir_p])
        self._g3_assert_locks_free(case_p)

    def test_publish_rollback(self):
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi()
        # (a) second old-record replace fails mid-publish.
        case = self._make_case("pi")
        seeded1 = self._seed_old(case, sid="a1b2c3d4e5f6", target="w2:p9",
                                 mode="sentinel")
        seeded2 = self._seed_old(case, sid="b2c3d4e5f6a1", target="w2:p9",
                                 mode="sentinel")
        state_files = sorted(os.listdir(case.state))
        fp1 = self._fingerprint(seeded1["record_path"])
        fp2 = self._fingerprint(seeded2["record_path"])
        real_replace = os.replace
        failed = {"done": False}

        def replace_fail_old(src, dst, *a, **k):
            if not failed["done"] and dst == seeded2["record_path"]:
                failed["done"] = True
                raise OSError("injected second replace")
            return real_replace(src, dst, *a, **k)

        with mock.patch.object(ledger_mod.os, "replace",
                               side_effect=replace_fail_old):
            rc, out, err, state = self._run_ask(
                case, initial, initial)
        self.assertTrue(failed["done"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self.assertEqual(state["final_reads"], 1)
        self._assert_no_keys(case)
        self.assertEqual(self._fingerprint(seeded1["record_path"]), fp1)
        self.assertEqual(self._fingerprint(seeded2["record_path"]), fp2)
        self.assertEqual(self._g3_read_record(
            case, seeded1["sid"]).get("status"), "running")
        self.assertEqual(self._g3_read_record(
            case, seeded2["sid"]).get("status"), "running")
        self.assertEqual(sorted(os.listdir(case.state)), state_files)
        self._g3_assert_no_temp(case)
        self._g3_assert_locks_free(case)
        # (b) moving the old result file fails once mid-publish.
        case_r = self._make_case("pi")
        seeded_r = self._seed_old(case_r)
        state_files_r = sorted(os.listdir(case_r.state))
        results_dir_r = os.path.dirname(seeded_r["result_path"])
        result_files_r = sorted(os.listdir(results_dir_r))
        fp_rec_r = self._fingerprint(seeded_r["record_path"])
        fp_res_r = self._fingerprint(seeded_r["result_path"])
        failed_r = {"done": False}

        def replace_fail_result(src, dst, *a, **k):
            if (not failed_r["done"] and src == seeded_r["result_path"]):
                failed_r["done"] = True
                raise OSError("injected result move")
            return real_replace(src, dst, *a, **k)

        with mock.patch.object(ledger_mod.os, "replace",
                               side_effect=replace_fail_result):
            rc_r, out_r, err_r, state_r = self._run_ask(
                case_r, initial, initial, self._g3_file_argv())
        self.assertTrue(failed_r["done"])
        self.assertEqual(rc_r, 8, (out_r, err_r))
        self.assertEqual(case_r.prompts, [])
        self.assertEqual(state_r["final_reads"], 1)
        self._assert_no_keys(case_r)
        self._assert_untouched(case_r, seeded_r, state_files_r,
                               result_files_r, fp_rec_r, fp_res_r)
        self._g3_assert_no_temp(case_r, [results_dir_r])
        self._g3_assert_locks_free(case_r)

    def test_success(self):
        ledger_mod = self._g3_ledger()
        self.assertTrue(hasattr(ledger_mod.Ledger, "prepare_pi_dispatch"))
        self.assertTrue(hasattr(ledger_mod, "_PiDispatchTransaction"))
        initial = self._standard_pi()
        good_final = _PANE.pi_box_text([self.LITERALS[0], self.LITERALS[3]],
                                       width=64)
        case = self._make_case("pi")
        seeded = self._seed_old(case)
        results_dir = os.path.dirname(seeded["result_path"])
        at_prompt = {"exists": None}
        orig = case._fake_herdr

        def watch(args, machine=None, _orig=orig,
                  _path=seeded["result_path"], _flag=at_prompt,
                  _case=case):
            if args[:2] == ["agent", "prompt"]:
                _flag["exists"] = os.path.exists(_path)
                _case.agent_status = "working"
            return _orig(args, machine)

        case._fake_herdr = watch
        orig_commit = ledger_mod._PiDispatchTransaction.commit
        commits = []

        def commit_spy(tx_self):
            commits.append(1)
            return orig_commit(tx_self)

        with mock.patch.object(ledger_mod._PiDispatchTransaction,
                               "commit", new=commit_spy):
            rc, out, err, state = self._run_ask(
                case, initial, good_final, self._g3_file_argv())
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(commits, [1])
        self.assertGreaterEqual(state["initial_reads"], 1)
        self.assertEqual(state["final_reads"], 1)
        self.assertEqual(state["guard_code"], 0)
        self.assertEqual(len(case.prompts), 1)
        self.assertIs(at_prompt["exists"], False)
        self._assert_no_keys(case)
        data = json.loads(out)
        new_sid = data["shortid"]
        self.assertEqual(data.get("mode"), "file")
        self.assertEqual(data.get("result_path"), seeded["result_path"])
        self.assertFalse(os.path.exists(seeded["result_path"]))
        self.assertEqual(os.listdir(results_dir), [])
        old_rec = self._g3_read_record(case, seeded["sid"])
        self.assertEqual(old_rec.get("status"), "cancelled")
        self.assertEqual(old_rec.get("superseded_by"), new_sid)
        self.assertIn("cancelled_at", old_rec)
        self.assertEqual(old_rec.get("token"), seeded["token"])
        self.assertEqual(old_rec.get("result_path"),
                         seeded["result_path"])
        new_rec = self._g3_read_record(case, new_sid)
        self.assertEqual(new_rec.get("status"), "running")
        self.assertEqual(new_rec.get("target"), "w2:p9")
        self.assertIsNone(new_rec.get("machine"))
        self.assertEqual(new_rec.get("mode"), "file")
        self.assertEqual(new_rec.get("result_path"),
                         seeded["result_path"])
        self.assertEqual(new_rec.get("token"), data.get("token"))
        self.assertTrue(new_rec.get("prompt"))
        with self._ledger_env(case):
            lg = self._g3_ledger().Ledger()
            hits = [r.get("shortid")
                    for r in lg.running_for("w2:p9", None)]
        self.assertEqual(hits, [new_sid])
        expected_files = sorted([
            os.path.basename(seeded["record_path"]),
            os.path.basename(seeded["record_path"]) + ".lock",
            new_sid + ".json", new_sid + ".json.lock"])
        self.assertEqual(sorted(os.listdir(case.state)), expected_files)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)

    def test_final_refusal(self):
        ledger_mod = self._g3_ledger()
        self.assertTrue(hasattr(ledger_mod.Ledger, "prepare_pi_dispatch"))
        initial = self._standard_pi()
        marker = "G3-FINAL-CANARY-88"
        variants = (
            ("draft", self._standard_pi(interior="draft " + marker), 6),
            ("approval",
             initial + "Do you want to proceed? [y/N] " + marker + "\n", 5),
            ("read_failure", (8, None), 8),
            ("interaction",
             initial + "Select an option: Press 1 to continue "
             + marker + "\n", 8),
        )
        for name, final, want_rc in variants:
            with self.subTest(name=name):
                case = self._make_case("pi")
                seeded = self._seed_old(case)
                state_files = sorted(os.listdir(case.state))
                results_dir = os.path.dirname(seeded["result_path"])
                result_files = sorted(os.listdir(results_dir))
                old_state_fp = self._fingerprint(seeded["record_path"])
                old_result_fp = self._fingerprint(seeded["result_path"])
                orig_commit = ledger_mod._PiDispatchTransaction.commit
                commits = []

                def commit_spy(tx_self, _orig=orig_commit):
                    commits.append(1)
                    return _orig(tx_self)

                with mock.patch.object(
                        ledger_mod._PiDispatchTransaction,
                        "commit", new=commit_spy):
                    rc, out, err, state = self._run_ask(
                        case, initial, final, self._g3_file_argv())
                self.assertEqual(rc, want_rc, (out, err))
                self.assertEqual(commits, [])
                self.assertGreaterEqual(state["initial_reads"], 1)
                self.assertEqual(state["final_reads"], 1)
                self.assertEqual(state["guard_code"], want_rc)
                self.assertEqual(case.prompts, [])
                self._assert_no_keys(case)
                self._assert_untouched(
                    case, seeded, state_files, result_files,
                    old_state_fp, old_result_fp)
                self._g3_assert_no_marker(case, out, err, marker)
                self._g3_assert_no_temp(case, [results_dir])
                self._g3_assert_locks_free(case)

    def test_publish_link_lstat_fault_no_residue(self):
        import errno
        initial = self._standard_pi(width=26)
        case = self._make_case("pi", width=26)
        seeded = self._seed_old(case)
        state_files = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files = sorted(os.listdir(results_dir))
        old_state_fp = self._fingerprint(seeded["record_path"])
        old_result_fp = self._fingerprint(seeded["result_path"])
        argv = self._g3_file_argv(["--strict-ledger"])
        real_link = os.link
        real_lstat = os.lstat
        seen = {"new_path": None, "fired": False}

        def link_wrapper(src, dst, *a, **k):
            res = real_link(src, dst, *a, **k)
            if (isinstance(dst, str) and dst.endswith(".json")
                    and os.path.dirname(dst) == case.state
                    and not os.path.basename(dst).startswith(".")):
                seen["new_path"] = dst
            return res

        def lstat_wrapper(path, *a, **k):
            if (not seen["fired"] and seen["new_path"] is not None
                    and path == seen["new_path"]):
                seen["fired"] = True
                raise OSError(errno.EIO, "injected lstat fault")
            return real_lstat(path, *a, **k)

        with mock.patch.object(os, "link", side_effect=link_wrapper), \
                mock.patch.object(os, "lstat", side_effect=lstat_wrapper):
            rc, out, err, state = self._run_ask(
                case, initial, initial, argv)
        self.assertTrue(seen["fired"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self.assertGreaterEqual(state["initial_reads"], 1)
        self._assert_no_keys(case)
        self._assert_untouched(case, seeded, state_files, result_files,
                               old_state_fp, old_result_fp)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        orig = case._fake_herdr
        watch = {"exists": None}

        def fake_watch(args, machine=None, _orig=orig,
                       _path=seeded["result_path"], _flag=watch,
                       _case=case):
            if args[:2] == ["agent", "prompt"]:
                _flag["exists"] = os.path.exists(_path)
                _case.agent_status = "working"
            return _orig(args, machine)

        case._fake_herdr = fake_watch
        rc2, out2, err2, state2 = self._run_ask(
            case, initial, initial, argv)
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(len(case.prompts), 1)
        self.assertEqual(state2["final_reads"], 1)
        self.assertIs(watch["exists"], False)
        self._assert_no_keys(case)
        running = case._running_records()
        self.assertEqual(len(running), 1)
        self.assertEqual(running[0].get("target"), "w2:p9")
        self.assertFalse(os.path.exists(seeded["result_path"]))
        for name in os.listdir(case.state):
            self.assertFalse(name.startswith(".pi-"), name)
        self._g3_assert_locks_free(case)
        self.assertEqual(os.listdir(results_dir), [])

    def test_backup_link_lstat_fault_no_residue(self):
        import errno
        initial = self._standard_pi(width=26)
        case = self._make_case("pi", width=26)
        seeded = self._seed_old(case)
        state_files = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files = sorted(os.listdir(results_dir))
        old_state_fp = self._fingerprint(seeded["record_path"])
        old_result_fp = self._fingerprint(seeded["result_path"])
        argv = self._g3_file_argv(["--strict-ledger"])
        real_link = os.link
        real_lstat = os.lstat
        seen = {"backup_path": None, "fired": False}

        def link_wrapper(src, dst, *a, **k):
            res = real_link(src, dst, *a, **k)
            if (src == seeded["record_path"]
                    and isinstance(dst, str)
                    and os.path.basename(dst).startswith(".pi-bak-")):
                seen["backup_path"] = dst
            return res

        def lstat_wrapper(path, *a, **k):
            if (not seen["fired"] and seen["backup_path"] is not None
                    and path == seen["backup_path"]):
                seen["fired"] = True
                raise OSError(errno.EIO, "injected backup lstat fault")
            return real_lstat(path, *a, **k)

        with mock.patch.object(os, "link", side_effect=link_wrapper), \
                mock.patch.object(os, "lstat", side_effect=lstat_wrapper):
            rc, out, err, state = self._run_ask(
                case, initial, initial, argv)
        self.assertTrue(seen["fired"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self._assert_no_keys(case)
        self._assert_untouched(case, seeded, state_files, result_files,
                               old_state_fp, old_result_fp)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        orig = case._fake_herdr
        watch = {"exists": None}

        def fake_watch(args, machine=None, _orig=orig,
                       _path=seeded["result_path"], _flag=watch,
                       _case=case):
            if args[:2] == ["agent", "prompt"]:
                _flag["exists"] = os.path.exists(_path)
                _case.agent_status = "working"
            return _orig(args, machine)

        case._fake_herdr = fake_watch
        rc2, out2, err2, state2 = self._run_ask(
            case, initial, initial, argv)
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(len(case.prompts), 1)
        self.assertEqual(state2["final_reads"], 1)
        self.assertIs(watch["exists"], False)
        self._assert_no_keys(case)
        running = case._running_records()
        self.assertEqual(len(running), 1)
        self.assertEqual(running[0].get("target"), "w2:p9")
        self.assertFalse(os.path.exists(seeded["result_path"]))
        for name in os.listdir(case.state):
            self.assertFalse(name.startswith(".pi-"), name)
        self._g3_assert_locks_free(case)
        self.assertEqual(os.listdir(results_dir), [])

    def test_backup_link_collision_keeps_foreign_files(self):
        import errno
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi(width=26)
        argv = self._g3_file_argv(["--strict-ledger"])
        # (a) one collision with a foreign same-name file, then success.
        case = self._make_case("pi", width=26)
        seeded = self._seed_old(case)
        results_dir = os.path.dirname(seeded["result_path"])
        real_link = os.link
        state = {"collided": False, "sentinel": None}

        def link_wrapper(src, dst, *a, **k):
            if (src == seeded["record_path"]
                    and isinstance(dst, str)
                    and os.path.basename(dst).startswith(".pi-bak-")
                    and not state["collided"]):
                state["collided"] = True
                fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                             0o600)
                try:
                    os.write(fd, b"foreign-backup-sentinel")
                finally:
                    os.close(fd)
                state["sentinel"] = dst
                raise FileExistsError(errno.EEXIST, "injected collision")
            return real_link(src, dst, *a, **k)

        with mock.patch.object(os, "link", side_effect=link_wrapper):
            rc, out, err, _st = self._run_ask(
                case, initial, initial, argv)
        self.assertTrue(state["collided"])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(case.prompts), 1)
        with open(state["sentinel"], "rb") as fh:
            self.assertEqual(fh.read(), b"foreign-backup-sentinel")
        for name in os.listdir(case.state):
            if name.startswith(".pi-"):
                self.assertEqual(name, os.path.basename(state["sentinel"]))
        self.assertEqual(len(case._running_records()), 1)
        self.assertFalse(os.path.exists(seeded["result_path"]))
        self.assertEqual(os.listdir(results_dir), [])
        self._g3_assert_locks_free(case)
        # (b) all eight backup candidates collide with foreign files.
        case2 = self._make_case("pi", width=26)
        seeded2 = self._seed_old(case2)
        results_dir2 = os.path.dirname(seeded2["result_path"])
        state_files2 = sorted(os.listdir(case2.state))
        result_files2 = sorted(os.listdir(results_dir2))
        old_fp2 = self._fingerprint(seeded2["record_path"])
        res_fp2 = self._fingerprint(seeded2["result_path"])
        sentinels = []

        def all_collide(src, dst, *a, **k):
            if (src == seeded2["record_path"]
                    and isinstance(dst, str)
                    and os.path.basename(dst).startswith(".pi-bak-")):
                fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                             0o600)
                try:
                    os.write(fd, ("foreign-%d" % len(sentinels))
                             .encode("ascii"))
                finally:
                    os.close(fd)
                sentinels.append(dst)
                raise FileExistsError(errno.EEXIST, "injected collision")
            return real_link(src, dst, *a, **k)

        with mock.patch.object(os, "link", side_effect=all_collide):
            rc2, out2, err2, _st2 = self._run_ask(
                case2, initial, initial, argv)
        self.assertEqual(len(sentinels), 8)
        self.assertEqual(rc2, 8, (out2, err2))
        self.assertEqual(case2.prompts, [])
        self._assert_no_keys(case2)
        for idx, path in enumerate(sentinels):
            self.assertTrue(os.path.exists(path))
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(),
                                 ("foreign-%d" % idx).encode("ascii"))
        expected = sorted(state_files2 + [os.path.basename(p)
                                         for p in sentinels])
        self.assertEqual(sorted(os.listdir(case2.state)), expected)
        self.assertEqual(sorted(os.listdir(results_dir2)), result_files2)
        self.assertEqual(self._fingerprint(seeded2["record_path"]), old_fp2)
        self.assertEqual(self._fingerprint(seeded2["result_path"]),
                         res_fp2)
        self.assertEqual(len(case2._running_records()), 1)
        with self._ledger_env(case2):
            lg = ledger_mod.Ledger()
            rec = lg.get(seeded2["sid"])
            self.assertEqual(rec.get("status"), "running")
            hits = [r.get("shortid")
                    for r in lg.running_for("w2:p9", None)]
            self.assertEqual(hits, [seeded2["sid"]])
        self._g3_assert_locks_free(case2)

    def test_cleanup_skips_replaced_inode_backup(self):
        import errno
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi(width=26)
        case = self._make_case("pi", width=26)
        seeded1 = self._seed_old(case)
        seeded2 = self._seed_old(case, sid=self.OTHER_SID, target="w2:p9",
                                 mode="sentinel")
        state_files = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded1["result_path"])
        result_files = sorted(os.listdir(results_dir))
        fp1 = self._fingerprint(seeded1["record_path"])
        fp2 = self._fingerprint(seeded2["record_path"])
        res_fp = self._fingerprint(seeded1["result_path"])
        argv = self._g3_file_argv(["--strict-ledger"])
        real_link = os.link
        info = {"first": None, "fired": False, "sentinel": None}

        def link_wrapper(src, dst, *a, **k):
            if (isinstance(dst, str)
                    and os.path.basename(dst).startswith(".pi-bak-")):
                if info["first"] is None:
                    res = real_link(src, dst, *a, **k)
                    info["first"] = dst
                    return res
                if not info["fired"]:
                    info["fired"] = True
                    first = info["first"]
                    try:
                        os.unlink(first)
                    except OSError:
                        pass
                    fd = os.open(first, os.O_WRONLY | os.O_CREAT
                                 | os.O_EXCL, 0o600)
                    try:
                        os.write(fd, b"foreign-different-inode")
                    finally:
                        os.close(fd)
                    info["sentinel"] = first
                    raise OSError(errno.EIO, "injected backup fault")
            return real_link(src, dst, *a, **k)

        with mock.patch.object(os, "link", side_effect=link_wrapper):
            rc, out, err, _st = self._run_ask(
                case, initial, initial, argv)
        self.assertTrue(info["fired"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self._assert_no_keys(case)
        self.assertEqual(self._fingerprint(seeded1["record_path"]), fp1)
        self.assertEqual(self._fingerprint(seeded2["record_path"]), fp2)
        self.assertEqual(self._fingerprint(seeded1["result_path"]), res_fp)
        self.assertTrue(os.path.exists(info["sentinel"]))
        with open(info["sentinel"], "rb") as fh:
            self.assertEqual(fh.read(), b"foreign-different-inode")
        expected = sorted(state_files
                          + [os.path.basename(info["sentinel"])])
        self.assertEqual(sorted(os.listdir(case.state)), expected)
        self.assertEqual(sorted(os.listdir(results_dir)), result_files)
        self.assertEqual(len(case._running_records()), 2)
        with self._ledger_env(case):
            lg = ledger_mod.Ledger()
            self.assertEqual(
                lg.get(seeded1["sid"]).get("status"), "running")
            self.assertEqual(
                lg.get(seeded2["sid"]).get("status"), "running")
            hits = sorted(r.get("shortid")
                          for r in lg.running_for("w2:p9", None))
            self.assertEqual(hits, sorted([seeded1["sid"],
                                           seeded2["sid"]]))
        self._g3_assert_locks_free(case)

    def test_stage_new_lstat_fault_no_residue(self):
        import errno
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi(width=26)
        case = self._make_case("pi", width=26)
        seeded = self._seed_old(case)
        state_files0 = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files0 = sorted(os.listdir(results_dir))
        rec_fp0 = self._fingerprint(seeded["record_path"])
        res_fp0 = self._fingerprint(seeded["result_path"])
        real_stage = ledger_mod._stage_pi_json
        real_lstat = os.lstat
        stages_created = []
        failed_once = {"done": False}

        def stage_spy(*a, **k):
            r = real_stage(*a, **k)
            p = r[0] if isinstance(r, tuple) else r
            stages_created.append(p)
            return r

        def lstat_wrap(path, *a, **k):
            if (not failed_once["done"] and stages_created
                    and path == stages_created[0]):
                failed_once["done"] = True
                raise OSError(errno.EIO, "injected new stage lstat fault")
            return real_lstat(path, *a, **k)

        with mock.patch.object(ledger_mod, "_stage_pi_json",
                               side_effect=stage_spy), \
                mock.patch.object(os, "lstat", side_effect=lstat_wrap):
            rc, out, err, _st = self._run_ask(
                case, initial, initial,
                self._g3_file_argv(["--strict-ledger"]))
        self.assertTrue(failed_once["done"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self._assert_no_keys(case)
        self._assert_untouched(case, seeded, state_files0, result_files0,
                               rec_fp0, res_fp0)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        rc_retry, out_retry, err_retry, _st_retry = self._run_ask(
            case, initial, initial,
            self._g3_file_argv(["--strict-ledger"]))
        self.assertEqual(rc_retry, 0, (out_retry, err_retry))
        self.assertEqual(len(case.prompts), 1)

    def test_stage_cancel_lstat_fault_no_residue(self):
        import errno
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi(width=26)
        case = self._make_case("pi", width=26)
        seeded = self._seed_old(case)
        state_files0 = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files0 = sorted(os.listdir(results_dir))
        rec_fp0 = self._fingerprint(seeded["record_path"])
        res_fp0 = self._fingerprint(seeded["result_path"])
        real_stage = ledger_mod._stage_pi_json
        real_lstat = os.lstat
        stages_created = []
        failed_once = {"done": False}

        def stage_spy(*a, **k):
            r = real_stage(*a, **k)
            p = r[0] if isinstance(r, tuple) else r
            stages_created.append(p)
            return r

        def lstat_wrap(path, *a, **k):
            if (not failed_once["done"] and len(stages_created) >= 2
                    and path == stages_created[1]):
                failed_once["done"] = True
                raise OSError(errno.EIO, "injected cancel stage lstat fault")
            return real_lstat(path, *a, **k)

        with mock.patch.object(ledger_mod, "_stage_pi_json",
                               side_effect=stage_spy), \
                mock.patch.object(os, "lstat", side_effect=lstat_wrap):
            rc, out, err, _st = self._run_ask(
                case, initial, initial,
                self._g3_file_argv(["--strict-ledger"]))
        self.assertTrue(failed_once["done"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self._assert_no_keys(case)
        self._assert_untouched(case, seeded, state_files0, result_files0,
                               rec_fp0, res_fp0)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        rc_retry, out_retry, err_retry, _st_retry = self._run_ask(
            case, initial, initial,
            self._g3_file_argv(["--strict-ledger"]))
        self.assertEqual(rc_retry, 0, (out_retry, err_retry))
        self.assertEqual(len(case.prompts), 1)

    def test_result_reserve_lstat_fault_no_residue(self):
        import errno
        ledger_mod = self._g3_ledger()
        initial = self._standard_pi(width=26)
        case = self._make_case("pi", width=26)
        seeded = self._seed_old(case)
        state_files0 = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files0 = sorted(os.listdir(results_dir))
        rec_fp0 = self._fingerprint(seeded["record_path"])
        res_fp0 = self._fingerprint(seeded["result_path"])
        real_reserve = ledger_mod._pi_reserve_hidden
        real_lstat = os.lstat
        reserved_created = []
        failed_once = {"done": False}

        def reserve_spy(*a, **k):
            r = real_reserve(*a, **k)
            p = r[0] if isinstance(r, tuple) else r
            reserved_created.append(p)
            return r

        def lstat_wrap(path, *a, **k):
            if (not failed_once["done"] and reserved_created
                    and path == reserved_created[0]):
                failed_once["done"] = True
                raise OSError(errno.EIO, "injected reserve lstat fault")
            return real_lstat(path, *a, **k)

        with mock.patch.object(ledger_mod, "_pi_reserve_hidden",
                               side_effect=reserve_spy), \
                mock.patch.object(os, "lstat", side_effect=lstat_wrap):
            rc, out, err, _st = self._run_ask(
                case, initial, initial,
                self._g3_file_argv(["--strict-ledger"]))
        self.assertTrue(failed_once["done"])
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(case.prompts, [])
        self._assert_no_keys(case)
        self._assert_untouched(case, seeded, state_files0, result_files0,
                               rec_fp0, res_fp0)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        rc_retry, out_retry, err_retry, _st_retry = self._run_ask(
            case, initial, initial,
            self._g3_file_argv(["--strict-ledger"]))
        self.assertEqual(rc_retry, 0, (out_retry, err_retry))
        self.assertEqual(len(case.prompts), 1)

    def test_pi_remote_refusal_preserves_prior(self):
        profiles = [
            {"id": "lab-alpha", "label": "Lab-Display-Alpha",
             "enabled": True},
            {"id": "lab-beta", "label": "Lab-Display-Beta",
             "enabled": True},
        ]
        initial = self._standard_pi(width=64)
        bad_finals = (
            ("draft", 6,
             self._standard_pi(width=64, interior="draft refusal")),
            ("approval", 5,
             initial + "Do you want to proceed? [y/N]\n"),
            ("geometry", 8,
             "─" * 63 + "\n \n" + "─" * 64
             + "\n…demo | main | demo | pi\n"),
        )

        def make_case(selector, old_machine, mode, width=None):
            case = self._make_case("pi", width=width)
            seeded = self._seed_old(case, mode=mode)
            with self._ledger_env(case):
                self._g3_ledger().Ledger().write_running(
                    seeded["sid"], machine=old_machine)
            orig = case._fake_herdr
            width_val = width or 100

            def fake(args, machine=None, _orig=orig, _w=width_val,
                     _case=case):
                a = list(args)
                if a[:3] == ["machine", "list", "--json"]:
                    _case.calls.append((a, machine))
                    return 0, json.dumps({"result": {
                        "machines": profiles}}), ""
                if a[:2] == ["pane", "layout"]:
                    _case.calls.append((a, machine))
                    pane = (a[a.index("--pane") + 1]
                            if "--pane" in a else a[-1])
                    return 0, json.dumps({"result": {"layout": {
                        "panes": [{"pane_id": pane,
                                   "rect": {"width": _w}}]}}}), ""
                return _orig(a, machine)

            case._fake_herdr = fake
            return case, seeded

        def assert_remote_untouched(case, seeded, state_files0,
                                    result_files0, rec_fp0, res_fp0):
            self.assertEqual(sorted(os.listdir(case.state)),
                             state_files0)
            self.assertEqual(self._fingerprint(seeded["record_path"]),
                             rec_fp0)
            rec = json.loads(
                open(seeded["record_path"], encoding="utf-8").read())
            self.assertEqual(rec.get("status"), "running")
            self.assertEqual(rec.get("machine"), seeded["machine"])
            if seeded["result_path"] is not None:
                self.assertEqual(
                    self._fingerprint(seeded["result_path"]), res_fp0)
                results_dir = os.path.dirname(seeded["result_path"])
                self.assertEqual(sorted(os.listdir(results_dir)),
                                 result_files0)
            with self._ledger_env(case):
                lg = self._g3_ledger().Ledger()
                hits = [r.get("shortid") for r in lg.running_for(
                    "w2:p9", "lab-alpha",
                    machine_match=lambda s: s in (
                        "lab-alpha", "Lab-Display-Alpha"))]
                self.assertEqual(hits, [seeded["sid"]])

        selector_old = (
            ("Lab-Display-Alpha", "lab-alpha"),
            ("lab-alpha", "lab-alpha"),
            ("Lab-Display-Alpha", "Lab-Display-Alpha"),
            ("lab-alpha", "Lab-Display-Alpha"),
        )
        for selector, old_machine in selector_old:
            for mode in ("sentinel", "file"):
                for name, want_rc, bad_final in bad_finals:
                    with self.subTest(selector=selector,
                                      old_machine=old_machine,
                                      mode=mode, final=name):
                        case, seeded = make_case(selector, old_machine,
                                                 mode)
                        stored = json.loads(open(
                            seeded["record_path"],
                            encoding="utf-8").read())
                        state_files0 = sorted(os.listdir(case.state))
                        results_dir = (
                            os.path.dirname(seeded["result_path"])
                            if seeded["result_path"] else None)
                        result_files0 = (
                            sorted(os.listdir(results_dir))
                            if results_dir else [])
                        rec_fp0 = self._fingerprint(seeded["record_path"])
                        res_fp0 = (self._fingerprint(seeded["result_path"])
                                   if seeded["result_path"] else None)
                        seeded = dict(seeded, machine=stored.get("machine"))
                        argv = ["ask", "w2:p9", "ordinary task text",
                                "--machine", selector, "--mode", mode,
                                "--json"]
                        rc, out, err, st = self._run_ask(
                            case, initial, bad_final, argv)
                        self.assertEqual(rc, want_rc, (out, err))
                        self.assertEqual(case.prompts, [])
                        self.assertEqual(st["final_reads"], 1)
                        self.assertEqual(st["guard_code"], want_rc)
                        self._assert_no_keys(case)
                        assert_remote_untouched(
                            case, seeded, state_files0, result_files0,
                            rec_fp0, res_fp0)
                        self._g3_assert_no_temp(
                            case, [results_dir] if results_dir else [])
                        self._g3_assert_locks_free(case)
        # Initial refusal keeps prior work unchanged with zero final reads.
        with self.subTest(phase="initial_refusal"):
            case, seeded = make_case("Lab-Display-Alpha", "lab-alpha",
                                     "file")
            stored = json.loads(open(seeded["record_path"],
                                     encoding="utf-8").read())
            seeded = dict(seeded, machine=stored.get("machine"))
            state_files0 = sorted(os.listdir(case.state))
            results_dir = os.path.dirname(seeded["result_path"])
            result_files0 = sorted(os.listdir(results_dir))
            rec_fp0 = self._fingerprint(seeded["record_path"])
            res_fp0 = self._fingerprint(seeded["result_path"])
            bad_draft = bad_finals[0][2]
            rc, out, err, st = self._run_ask(
                case, bad_draft, initial,
                ["ask", "w2:p9", "ordinary task text", "--machine",
                 "Lab-Display-Alpha", "--mode", "file", "--json"])
            self.assertEqual(rc, 6, (out, err))
            self.assertEqual(case.prompts, [])
            self.assertEqual(st["final_reads"], 0)
            self._assert_no_keys(case)
            assert_remote_untouched(
                case, seeded, state_files0, result_files0, rec_fp0,
                res_fp0)
            self._g3_assert_no_temp(case, [results_dir])
            self._g3_assert_locks_free(case)
        # Final read failure (8, None) keeps prior work unchanged.
        with self.subTest(phase="read_failure"):
            case, seeded = make_case("lab-alpha", "Lab-Display-Alpha",
                                     "file")
            stored = json.loads(open(seeded["record_path"],
                                     encoding="utf-8").read())
            seeded = dict(seeded, machine=stored.get("machine"))
            state_files0 = sorted(os.listdir(case.state))
            results_dir = os.path.dirname(seeded["result_path"])
            result_files0 = sorted(os.listdir(results_dir))
            rec_fp0 = self._fingerprint(seeded["record_path"])
            res_fp0 = self._fingerprint(seeded["result_path"])
            rc, out, err, st = self._run_ask(
                case, initial, (8, None),
                ["ask", "w2:p9", "ordinary task text", "--machine",
                 "lab-alpha", "--mode", "file", "--json"])
            self.assertEqual(rc, 8, (out, err))
            self.assertEqual(case.prompts, [])
            self.assertEqual(st["final_reads"], 1)
            self._assert_no_keys(case)
            assert_remote_untouched(
                case, seeded, state_files0, result_files0, rec_fp0,
                res_fp0)
            self._g3_assert_no_temp(case, [results_dir])
            self._g3_assert_locks_free(case)
        # Narrow pane auto-selects file mode and still preserves prior work.
        with self.subTest(phase="narrow_auto_file"):
            case, seeded = make_case("Lab-Display-Alpha", "lab-alpha",
                                     "file", width=26)
            stored = json.loads(open(seeded["record_path"],
                                     encoding="utf-8").read())
            seeded = dict(seeded, machine=stored.get("machine"))
            state_files0 = sorted(os.listdir(case.state))
            results_dir = os.path.dirname(seeded["result_path"])
            result_files0 = sorted(os.listdir(results_dir))
            rec_fp0 = self._fingerprint(seeded["record_path"])
            res_fp0 = self._fingerprint(seeded["result_path"])
            rc, out, err, st = self._run_ask(
                case, initial, bad_finals[0][2],
                ["ask", "w2:p9", "ordinary task text", "--machine",
                 "Lab-Display-Alpha", "--json"])
            self.assertEqual(rc, 6, (out, err))
            self.assertEqual(case.prompts, [])
            self.assertEqual(st["final_reads"], 1)
            self._assert_no_keys(case)
            assert_remote_untouched(
                case, seeded, state_files0, result_files0, rec_fp0,
                res_fp0)
            self._g3_assert_no_temp(case, [results_dir])
            self._g3_assert_locks_free(case)

    def test_pi_remote_replace_and_result_isolation(self):
        import hashlib
        profiles = [
            {"id": "lab-alpha", "label": "Lab-Display-Alpha",
             "enabled": True},
            {"id": "lab-beta", "label": "Lab-Display-Beta",
             "enabled": True},
        ]
        initial = self._standard_pi(width=64)

        def k_for(machine, pane="w2:p9"):
            raw = json.dumps([machine, pane], ensure_ascii=True,
                             separators=(",", ":")).encode("utf-8")
            return hashlib.sha256(raw).hexdigest()

        def read_json(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)

        def attach_fake(case, prompt_hook=None, profs=None,
                        list_reply=None):
            orig = case._fake_herdr
            chosen = profiles if profs is None else profs

            def fake(args, machine=None):
                a = list(args)
                if a[:3] == ["machine", "list", "--json"]:
                    case.calls.append((a, machine))
                    if list_reply is not None:
                        return list_reply
                    return 0, json.dumps({"result": {
                        "machines": chosen}}), ""
                if a[:2] == ["agent", "prompt"] and prompt_hook:
                    prompt_hook(case, a, machine)
                return orig(a, machine)

            case._fake_herdr = fake

        def seed_record(case, sid, machine, mode, result_path=None,
                        body="OLD-RESULT-CANARY"):
            if mode == "file" and result_path is None:
                seeded = self._seed_old(case, sid=sid, mode="file",
                                        body=body)
            else:
                seeded = self._seed_old(case, sid=sid, mode="sentinel")
                if mode == "file":
                    os.makedirs(os.path.dirname(result_path),
                                exist_ok=True)
                    with open(result_path, "w", encoding="utf-8") as fh:
                        fh.write(body)
                fields = {"mode": mode}
                if result_path is not None:
                    fields["result_path"] = result_path
                if machine is not None:
                    fields["machine"] = machine
                with self._ledger_env(case):
                    self._g3_ledger().Ledger().write_running(
                        sid, **fields)
                seeded["result_path"] = result_path
            if machine is not None and (mode == "file"
                                        and result_path is None):
                with self._ledger_env(case):
                    self._g3_ledger().Ledger().write_running(
                        sid, machine=machine)
            return seeded

        def capture(case, paths):
            state_files = sorted(os.listdir(case.state))
            fps = {}
            for path in paths:
                if path and os.path.exists(path):
                    fps[path] = self._fingerprint(path)
            return state_files, fps

        def assert_capture(case, cap, seeded_list, result_dir=None,
                           result_files=None):
            state_files, fps = cap
            for path, fp in fps.items():
                self.assertTrue(os.path.exists(path), path)
                self.assertEqual(self._fingerprint(path), fp, path)
            for seeded in seeded_list:
                rec = read_json(seeded["record_path"])
                self.assertEqual(rec.get("status"), "running",
                                 seeded["sid"])
            self.assertEqual(sorted(os.listdir(case.state)), state_files)
            if result_dir is not None:
                self.assertEqual(sorted(os.listdir(result_dir)),
                                 result_files)

        # (a) same pane: local + two remote machines; A legacy path upgraded.
        case = self._make_case("pi")
        seeded_local = self._seed_old(case, sid="111111111111",
                                      target="w2:p9", mode="sentinel")
        seeded_a = seed_record(case, self.OLD_SID,
                               "Lab-Display-Alpha", "file",
                               body="OLD-A-RESULT")
        results_dir = os.path.dirname(seeded_a["result_path"])
        iso_b = os.path.join(
            results_dir, "remote@%s@%s.md" % (k_for("lab-beta"),
                                              self.OTHER_SID))
        seeded_b = seed_record(case, self.OTHER_SID,
                               "Lab-Display-Beta", "file",
                               result_path=iso_b, body="OLD-B-RESULT")
        snap = capture(case, [
            seeded_local["record_path"],
            seeded_local["record_path"] + ".lock",
            seeded_a["record_path"], seeded_a["record_path"] + ".lock",
            seeded_a["result_path"], iso_b,
            seeded_b["record_path"], seeded_b["record_path"] + ".lock"])
        b_rec_fp = self._fingerprint(seeded_b["record_path"])
        b_lock_fp = self._fingerprint(seeded_b["record_path"] + ".lock")
        b_res_fp = self._fingerprint(iso_b)
        local_fp = self._fingerprint(seeded_local["record_path"])
        prompt_seen = {}

        def prompt_hook(case_obj, a, machine):
            recs = {}
            for fn in os.listdir(case_obj.state):
                if fn.endswith(".json"):
                    recs[fn[:-5]] = read_json(
                        os.path.join(case_obj.state, fn))
            prompt_seen["recs"] = recs
            prompt_seen["listing"] = sorted(os.listdir(case_obj.state))
            prompt_seen["legacy_exists"] = os.path.exists(
                seeded_a["result_path"])
            prompt_seen["b_exists"] = os.path.exists(iso_b)
            prompt_seen["prompt_machine"] = machine
            case_obj.agent_status = "working"

        attach_fake(case, prompt_hook=prompt_hook)
        rc, out, err, st = self._run_ask(
            case, initial, initial,
            ["ask", "w2:p9", "ordinary task text", "--machine",
             "Lab-Display-Alpha", "--mode", "file", "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(case.prompts), 1)
        self.assertEqual(st["final_reads"], 1)
        data = json.loads(out)
        new_sid = data["shortid"]
        new_path = data.get("result_path")
        expected_new = os.path.join(
            results_dir, "remote@%s@%s.md" % (k_for("lab-alpha"),
                                              new_sid))
        self.assertEqual(new_path, expected_new)
        self.assertTrue(prompt_seen["prompt_machine"] == "lab-alpha")
        self.assertIs(prompt_seen["legacy_exists"], False)
        self.assertIs(prompt_seen["b_exists"], True)
        seen_recs = prompt_seen["recs"]
        self.assertEqual(seen_recs[seeded_a["sid"]].get("status"),
                         "cancelled")
        self.assertEqual(seen_recs[seeded_a["sid"]].get("superseded_by"),
                         new_sid)
        self.assertEqual(seen_recs[seeded_a["sid"]].get("machine"),
                         "Lab-Display-Alpha")
        self.assertNotIn("result_path", seen_recs[seeded_a["sid"]])
        self.assertEqual(seen_recs[new_sid].get("status"), "running")
        self.assertEqual(seen_recs[new_sid].get("machine"), "lab-alpha")
        self.assertEqual(seen_recs[new_sid].get("result_path"),
                         expected_new)
        self.assertEqual(seen_recs[seeded_b["sid"]].get("status"),
                         "running")
        self.assertEqual(seen_recs[seeded_local["sid"]].get("status"),
                         "running")
        self.assertFalse(any("Lab-Display" in name
                             for name in prompt_seen["listing"]))
        self.assertEqual(self._fingerprint(seeded_b["record_path"]),
                         b_rec_fp)
        self.assertEqual(self._fingerprint(seeded_b["record_path"]
                                           + ".lock"), b_lock_fp)
        self.assertEqual(self._fingerprint(iso_b), b_res_fp)
        self.assertEqual(self._fingerprint(seeded_local["record_path"]),
                         local_fp)
        old_a_rec = read_json(seeded_a["record_path"])
        self.assertNotIn("result_path", old_a_rec)
        self.assertEqual(old_a_rec.get("status"), "cancelled")
        self.assertEqual(sorted(os.listdir(results_dir)),
                         [os.path.basename(iso_b)])
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        # Late old consume and new consume do not delete the other result.
        with open(expected_new, "w", encoding="utf-8") as fh:
            fh.write("NEW-A-RESULT")
        new_res_fp = self._fingerprint(expected_new)
        with self._ledger_env(case):
            lg = self._g3_ledger().Ledger()
            lg.consume(seeded_a["sid"])
            self.assertTrue(os.path.exists(expected_new))
            self.assertEqual(self._fingerprint(expected_new),
                             new_res_fp)
            self.assertTrue(os.path.exists(iso_b))
            lg.consume(new_sid)
            self.assertFalse(os.path.exists(expected_new))
            self.assertTrue(os.path.exists(iso_b))
            self.assertEqual(self._fingerprint(iso_b), b_res_fp)
            self.assertIsNotNone(lg.get(seeded_b["sid"]))
            self.assertIsNotNone(lg.get(seeded_local["sid"]))

        # (b) isolated old path is also withdrawn on remote replacement.
        case_iso = self._make_case("pi")
        results_dir_iso = os.path.join(os.path.dirname(case_iso.state),
                                       "results")
        old_iso_a = os.path.join(
            results_dir_iso,
            "remote@%s@%s.md" % (k_for("lab-alpha"), self.OLD_SID))
        seeded_iso = seed_record(case_iso, self.OLD_SID, "lab-alpha",
                                 "file", result_path=old_iso_a,
                                 body="OLD-ISO-A")

        def working_hook(case_obj, a, machine):
            case_obj.agent_status = "working"

        attach_fake(case_iso, prompt_hook=working_hook)
        rc_iso, out_iso, err_iso, _st_iso = self._run_ask(
            case_iso, initial, initial,
            ["ask", "w2:p9", "ordinary task text", "--machine",
             "lab-alpha", "--mode", "file", "--json"])
        self.assertEqual(rc_iso, 0, (out_iso, err_iso))
        data_iso = json.loads(out_iso)
        self.assertFalse(os.path.exists(old_iso_a))
        self.assertEqual(
            data_iso["result_path"],
            os.path.join(os.path.dirname(old_iso_a),
                         "remote@%s@%s.md" % (k_for("lab-alpha"),
                                              data_iso["shortid"])))
        self.assertNotIn("result_path",
                         read_json(seeded_iso["record_path"]))

        # (c) shared legacy old path conflicts defer until commit.
        case_sh = self._make_case("pi")
        s1 = seed_record(case_sh, self.OLD_SID, "Lab-Display-Alpha",
                         "file", body="SHARED-OLD")
        s2 = seed_record(case_sh, self.OTHER_SID, "lab-alpha", "file",
                         body="SHARED-OLD")
        res_dir_sh = os.path.dirname(s1["result_path"])
        snap_sh = capture(case_sh, [
            s1["record_path"], s1["record_path"] + ".lock",
            s2["record_path"], s2["record_path"] + ".lock",
            s1["result_path"]])
        result_files_sh = sorted(os.listdir(res_dir_sh))
        attach_fake(case_sh)
        for name, final, want_rc, marker in (
                ("draft", self._standard_pi(width=64,
                                           interior="draft conflict"), 6,
                 "input_not_empty"),
                ("approval", initial
                 + "Do you want to proceed? [y/N]\n", 5,
                 "approval_pending"),
                ("geometry", "─" * 63 + "\n \n" + "─" * 64
                 + "\n…demo | main | demo | pi\n", 8,
                 "input_unverified"),
                ("legal", initial, 6, "target busy")):
            with self.subTest(conflict=name):
                rc_sh, out_sh, err_sh, st_sh = self._run_ask(
                    case_sh, initial, final,
                    ["ask", "w2:p9", "ordinary task text", "--machine",
                     "lab-alpha", "--mode", "file", "--json"])
                self.assertEqual(rc_sh, want_rc, (out_sh, err_sh))
                self.assertEqual(len(case_sh.prompts), 0)
                self.assertEqual(st_sh["final_reads"], 1)
                self.assertIn(marker, out_sh + err_sh)
                self._assert_no_keys(case_sh)
                assert_capture(case_sh, snap_sh, [s1, s2], res_dir_sh,
                               result_files_sh)
                self._g3_assert_no_temp(case_sh, [res_dir_sh])
                self._g3_assert_locks_free(case_sh)

        # (d) unclaimed done reference to the old result path conflicts.
        case_done = self._make_case("pi")
        s_old = seed_record(case_done, self.OLD_SID, "lab-alpha",
                            "file", body="DONE-REF-OLD")
        res_dir_done = os.path.dirname(s_old["result_path"])
        with self._ledger_env(case_done):
            self._g3_ledger().Ledger().write_done(
                self.OTHER_SID, target="w2:p9", machine="lab-beta",
                result_path=s_old["result_path"])
        snap_done = capture(case_done, [
            s_old["record_path"], s_old["record_path"] + ".lock",
            s_old["result_path"],
            os.path.join(case_done.state, self.OTHER_SID + ".json"),
            os.path.join(case_done.state, self.OTHER_SID + ".json.lock")])
        result_files_done = sorted(os.listdir(res_dir_done))
        attach_fake(case_done)
        rc_d, out_d, err_d, st_d = self._run_ask(
            case_done, initial, initial,
            ["ask", "w2:p9", "ordinary task text", "--machine",
             "lab-alpha", "--mode", "file", "--json"])
        self.assertEqual(rc_d, 6, (out_d, err_d))
        self.assertEqual(len(case_done.prompts), 0)
        self.assertEqual(st_d["final_reads"], 1)
        assert_capture(case_done, snap_done, [s_old], res_dir_done,
                       result_files_done)
        done_rec = read_json(os.path.join(case_done.state,
                                          self.OTHER_SID + ".json"))
        self.assertEqual(done_rec.get("status"), "done")
        self._g3_assert_no_temp(case_done, [res_dir_done])
        self._g3_assert_locks_free(case_done)

        # (e) ambiguous alias, missing/malformed list, unknown selector: 8/0.
        def invalid_selector_case(profs, list_reply, selector):
            case_x = self._make_case("pi")
            seeded_x = seed_record(case_x, self.OLD_SID, "lab-alpha",
                                   "file", body="KEEP-X")
            res_dir_x = os.path.dirname(seeded_x["result_path"])
            snap_x = capture(case_x, [
                seeded_x["record_path"],
                seeded_x["record_path"] + ".lock",
                seeded_x["result_path"]])
            result_files_x = sorted(os.listdir(res_dir_x))
            attach_fake(case_x, profs=profs, list_reply=list_reply)
            rc_x, out_x, err_x, st_x = self._run_ask(
                case_x, initial, initial,
                ["ask", "w2:p9", "ordinary task text", "--machine",
                 selector, "--mode", "file", "--json"])
            self.assertEqual(rc_x, 8, (out_x, err_x))
            self.assertEqual(len(case_x.prompts), 0)
            self._assert_no_keys(case_x)
            assert_capture(case_x, snap_x, [seeded_x], res_dir_x,
                           result_files_x)
            self._g3_assert_no_temp(case_x, [res_dir_x])
            self._g3_assert_locks_free(case_x)

        dupe_profiles = [
            {"id": "lab-alpha", "label": "Lab-Dupe", "enabled": True},
            {"id": "lab-gamma", "label": "Lab-Dupe", "enabled": True},
        ]
        with self.subTest(selector_case="ambiguous"):
            invalid_selector_case(dupe_profiles, None, "Lab-Dupe")
        with self.subTest(selector_case="missing_list"):
            invalid_selector_case(
                profiles, (8, "", "herdr unavailable"), "lab-alpha")
        with self.subTest(selector_case="malformed_list"):
            invalid_selector_case(
                profiles, (0, '{"result":{"machines":"bad"}}', ""),
                "lab-alpha")
        with self.subTest(selector_case="unknown_selector"):
            invalid_selector_case(profiles, None, "lab-unknown")

        # (f) old completion before lock and result fingerprint change.
        case_fin = self._make_case("pi")
        s_fin = seed_record(case_fin, self.OLD_SID, "lab-alpha", "file",
                            body="FINISHED-OLD")
        res_dir_fin = os.path.dirname(s_fin["result_path"])
        ledger_mod = self._g3_ledger()
        orig_rf = ledger_mod.Ledger.running_for
        fired = {"done": False}

        def done_hook(self_led, *a, **k):
            res = orig_rf(self_led, *a, **k)
            if not fired["done"] and a and a[0] == "w2:p9":
                fired["done"] = True
                ledger_mod.Ledger().write_done(
                    self.OLD_SID, result_path=s_fin["result_path"])
            return res

        attach_fake(case_fin)
        with mock.patch.object(ledger_mod.Ledger, "running_for",
                               done_hook):
            rc_f, out_f, err_f, st_f = self._run_ask(
                case_fin, initial, initial,
                ["ask", "w2:p9", "ordinary task text", "--machine",
                 "lab-alpha", "--mode", "file", "--json"])
        self.assertTrue(fired["done"])
        self.assertEqual(rc_f, 6, (out_f, err_f))
        self.assertEqual(len(case_fin.prompts), 0)
        self.assertEqual(st_f["final_reads"], 0)
        self.assertEqual(read_json(s_fin["record_path"]).get("status"),
                         "done")
        self.assertTrue(os.path.exists(s_fin["result_path"]))
        self.assertEqual(sorted(os.listdir(res_dir_fin)),
                         [os.path.basename(s_fin["result_path"])])
        self._g3_assert_no_temp(case_fin, [res_dir_fin])
        self._g3_assert_locks_free(case_fin)

        case_fp = self._make_case("pi")
        s_fp = seed_record(case_fp, self.OLD_SID, "lab-alpha", "file",
                           body="ORIGINAL-FP")
        res_dir_fp = os.path.dirname(s_fp["result_path"])
        rec_fp_before = self._fingerprint(s_fp["record_path"])

        def replace_during_final():
            with open(s_fp["result_path"], "w", encoding="utf-8") as fh:
                fh.write("REPLACED-IN-FINAL-READ")

        attach_fake(case_fp)
        rc_p, out_p, err_p, st_p = self._g3_run_with(
            case_fp, initial, initial,
            argv=["ask", "w2:p9", "ordinary task text", "--machine",
                  "lab-alpha", "--mode", "file", "--json"],
            on_final=replace_during_final)
        self.assertEqual(rc_p, 6, (out_p, err_p))
        self.assertEqual(len(case_fp.prompts), 0)
        self.assertEqual(st_p["final_reads"], 1)
        self.assertEqual(self._fingerprint(s_fp["record_path"]),
                         rec_fp_before)
        with open(s_fp["result_path"], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "REPLACED-IN-FINAL-READ")
        self.assertEqual(sorted(os.listdir(res_dir_fp)),
                         [os.path.basename(s_fp["result_path"])])
        self._g3_assert_no_temp(case_fp, [res_dir_fp])
        self._g3_assert_locks_free(case_fp)

        # (g) clean protects new-namespace running/done, removes orphans.
        case_cl = self._make_case("pi")
        res_dir_cl = os.path.join(os.path.dirname(case_cl.state),
                                  "results")
        os.makedirs(res_dir_cl, mode=0o700, exist_ok=True)
        key_cl = k_for("lab-alpha")
        done_sid = "abcdef123456"
        run_sid = "bcdef123456a"
        orphan_sid = "cdef123456ab"
        rp_done = os.path.join(
            res_dir_cl, "remote@%s@%s.md" % (key_cl, done_sid))
        rp_run = os.path.join(
            res_dir_cl, "remote@%s@%s.md" % (key_cl, run_sid))
        rp_orphan = os.path.join(
            res_dir_cl, "remote@%s@%s.md" % (key_cl, orphan_sid))
        rp_old_orphan = os.path.join(res_dir_cl, "w2_p1.md")
        for path, text in ((rp_done, "KEEP-DONE"),
                           (rp_run, "KEEP-RUN"),
                           (rp_orphan, "ORPHAN-NEW"),
                           (rp_old_orphan, "ORPHAN-OLD")):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        with self._ledger_env(case_cl):
            lg = self._g3_ledger().Ledger()
            lg.write_done(done_sid, target="w2:p9",
                          result_path=rp_done)
            lg.write_running(run_sid, target="w2:p9",
                             machine="lab-alpha", mode="file",
                             result_path=rp_run)
            dry = hao._clean_results(dry_run=True)
            self.assertGreaterEqual(dry, 2)
            self.assertTrue(os.path.exists(rp_done))
            self.assertTrue(os.path.exists(rp_run))
            self.assertTrue(os.path.exists(rp_orphan))
            removed = hao._clean_results()
            self.assertGreaterEqual(removed, 2)
        for path, text in ((rp_done, "KEEP-DONE"),
                           (rp_run, "KEEP-RUN")):
            self.assertTrue(os.path.exists(path))
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), text)
        self.assertFalse(os.path.exists(rp_orphan))
        self.assertFalse(os.path.exists(rp_old_orphan))

    def test_pi_remote_lock_identity(self):
        import hashlib
        profiles = [
            {"id": "lab-alpha", "label": "Lab-Display-Alpha",
             "enabled": True},
            {"id": "lab-beta", "label": "Lab-Display-Beta",
             "enabled": True},
        ]
        initial = self._standard_pi(width=64)

        def k_for(machine, pane="w2:p9"):
            raw = json.dumps([machine, pane], ensure_ascii=True,
                             separators=(",", ":")).encode("utf-8")
            return hashlib.sha256(raw).hexdigest()

        case = self._make_case("pi")
        seeded = self._seed_old(case)
        with self._ledger_env(case):
            self._g3_ledger().Ledger().write_running(
                seeded["sid"], machine="Lab-Display-Alpha")
        state_files0 = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files0 = sorted(os.listdir(results_dir))
        rec_fp0 = self._fingerprint(seeded["record_path"])
        res_fp0 = self._fingerprint(seeded["result_path"])
        k_a = k_for("lab-alpha")
        k_b = k_for("lab-beta")
        ph_a = os.path.join(case.state, ".pi-remote-%s.lock" % k_a)
        ph_b = os.path.join(case.state, ".pi-remote-%s.lock" % k_b)
        self.assertNotIn("Lab-Display", ph_a)
        self.assertNotIn("lab-alpha", ph_a)
        ph_fd = os.open(ph_a, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                        | getattr(os, "O_NOFOLLOW", 0), 0o600)
        os.fchmod(ph_fd, 0o600)
        fcntl.flock(ph_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prompt_seen = {}
        orig = case._fake_herdr

        def fake(args, machine=None):
            a = list(args)
            if a[:3] == ["machine", "list", "--json"]:
                case.calls.append((a, machine))
                return 0, json.dumps({"result": {
                    "machines": profiles}}), ""
            if a[:2] == ["agent", "prompt"]:
                prompt_seen["listing"] = sorted(os.listdir(case.state))
                prompt_seen["machine"] = machine
                case.agent_status = "working"
            return orig(a, machine)

        case._fake_herdr = fake
        try:
            for selector in ("Lab-Display-Alpha", "lab-alpha"):
                with self.subTest(held_busy=selector):
                    rc, out, err, st = self._run_ask(
                        case, initial, initial,
                        ["ask", "w2:p9", "ordinary task text",
                         "--machine", selector, "--mode", "file",
                         "--json"])
                    self.assertEqual(rc, 6, (out, err))
                    self.assertEqual(len(case.prompts), 0)
                    self.assertEqual(st["initial_reads"], 1)
                    self.assertEqual(st["final_reads"], 0)
                    self._assert_no_keys(case)
                    self.assertEqual(sorted(os.listdir(case.state)),
                                     sorted(state_files0
                                            + [os.path.basename(ph_a)]))
                    self.assertEqual(self._fingerprint(seeded["record_path"]),
                                     rec_fp0)
                    self.assertEqual(self._fingerprint(seeded["result_path"]),
                                     res_fp0)
                    self.assertEqual(sorted(os.listdir(results_dir)),
                                     result_files0)
                    hidden = [n for n in os.listdir(case.state)
                              if n.startswith(".pi-")]
                    self.assertEqual(hidden, [os.path.basename(ph_a)])
            case.agent_status = "idle"
            with self.subTest(machine_b_independent=True):
                rc_b, out_b, err_b, st_b = self._run_ask(
                    case, initial, initial,
                    ["ask", "w2:p9", "ordinary task text", "--machine",
                     "Lab-Display-Beta", "--mode", "file", "--json"])
                self.assertEqual(rc_b, 0, (out_b, err_b))
                self.assertEqual(len(case.prompts), 1)
                self.assertEqual(st_b["final_reads"], 1)
                self.assertEqual(prompt_seen.get("machine"), "lab-beta")
                data_b = json.loads(out_b)
                new_b = data_b["shortid"]
                self.assertEqual(
                    data_b["result_path"],
                    os.path.join(results_dir,
                                 "remote@%s@%s.md" % (k_b, new_b)))
                self.assertEqual(self._fingerprint(seeded["record_path"]),
                                 rec_fp0)
                self.assertEqual(self._fingerprint(seeded["result_path"]),
                                 res_fp0)
                self.assertEqual(sorted(os.listdir(results_dir)),
                                 result_files0)
                self.assertIn(os.path.basename(ph_a),
                              prompt_seen["listing"])
                self.assertIn(".pi-remote-%s.lock" % k_b,
                              prompt_seen["listing"])
                self.assertTrue(all("Lab-Display" not in n
                                    for n in prompt_seen["listing"]))
                self.assertTrue(os.path.exists(ph_a))
                self.assertFalse(os.path.exists(ph_b))
                rc_b2 = json.loads(
                    open(os.path.join(case.state, new_b + ".json"),
                         encoding="utf-8").read())
                self.assertEqual(rc_b2.get("machine"), "lab-beta")
                self.assertEqual(rc_b2.get("result_path"),
                                 data_b["result_path"])
            case.agent_status = "idle"
            with self.subTest(local_other_pane=True):
                rc_l, out_l, err_l, st_l = self._run_ask(
                    case, initial, initial,
                    ["ask", "w2:p1", "ordinary task text", "--mode",
                     "file", "--json"])
                self.assertEqual(rc_l, 0, (out_l, err_l))
                self.assertEqual(len(case.prompts), 2)
                self.assertEqual(st_l["final_reads"], 1)
                self.assertEqual(prompt_seen.get("machine"), None)
                self.assertTrue(os.path.exists(ph_a))
            case.agent_status = "idle"
            with self.subTest(remote_other_pane=True):
                rc_o, out_o, err_o, st_o = self._run_ask(
                    case, initial, initial,
                    ["ask", "w2:p1", "ordinary task text", "--machine",
                     "lab-alpha", "--mode", "sentinel", "--json"])
                self.assertEqual(rc_o, 0, (out_o, err_o))
                self.assertEqual(len(case.prompts), 3)
                self.assertEqual(st_o["final_reads"], 1)
                self.assertEqual(prompt_seen.get("machine"), "lab-alpha")
                self.assertTrue(os.path.exists(ph_a))
                self.assertEqual(os.stat(ph_a).st_size, 0)
        finally:
            fcntl.flock(ph_fd, fcntl.LOCK_UN)
            os.close(ph_fd)
            try:
                os.unlink(ph_a)
            except OSError:
                pass

    def test_pi_prepare_interrupt_and_retry(self):
        import subprocess
        child_src = r'''
import json, os, signal, sys
import test_input_dispatch_guard as M
hao = M.hao
ledger_mod = hao._load_module("hao_ledger", "ledger.py")
mode = sys.argv[1]
log_path = sys.argv[2]
empty = M._PANE.pi_box_text([], width=64)
counts = {"reads": 0, "prompts": 0}
def log(line):
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
def fake_herdr(args, machine=None):
    a = list(args)
    if a[:2] == ["pane", "get"]:
        return 0, json.dumps({"result": {"pane": {
            "pane_id": a[2], "label": "", "workspace_id": "w2"}}}), ""
    if a[:2] == ["agent", "get"]:
        return 0, json.dumps({"result": {"agent": {
            "agent": "pi", "agent_status": "idle",
            "state_change_seq": 1}}}), ""
    if a[:2] == ["agent", "prompt"]:
        counts["prompts"] += 1
        log("prompt")
        return 0, "{}", ""
    return 0, "{}", ""
hao.run_herdr = fake_herdr
def read_snapshot(pane, machine=None):
    counts["reads"] += 1
    log("read %d" % counts["reads"])
    if mode == "sigint_final" and counts["reads"] == 2:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        os.kill(os.getpid(), signal.SIGINT)
    return 0, empty
hao._read_input_snapshot = read_snapshot
stage_modes = ("sigint_stage", "keyboard_stage", "systemexit_stage",
               "sigint_stage_secondary", "systemexit_stage_secondary")
if mode in stage_modes:
    real_stage = ledger_mod._stage_pi_json
    state = {"n": 0}
    if mode.endswith("_secondary"):
        orig_release = ledger_mod._PiDispatchTransaction._release_record_locks
        def release_wrap(self_tx, keep_created):
            orig_release(self_tx, keep_created)
            raise RuntimeError("secondary cleanup failure")
        ledger_mod._PiDispatchTransaction._release_record_locks = release_wrap
    def stage_wrap(*a, **k):
        state["n"] += 1
        if state["n"] == 1:
            if mode in ("sigint_stage", "sigint_stage_secondary"):
                signal.signal(signal.SIGINT, signal.default_int_handler)
                os.kill(os.getpid(), signal.SIGINT)
            elif mode == "keyboard_stage":
                raise KeyboardInterrupt()
            elif mode in ("systemexit_stage",
                          "systemexit_stage_secondary"):
                raise SystemExit(23)
        return real_stage(*a, **k)
    ledger_mod._stage_pi_json = stage_wrap
rc = hao.main(["ask", "w2:p9", "ordinary task text", "--mode", "file",
               "--strict-ledger", "--json"])
sys.exit(rc)
'''
        base_case = self._make_case("pi")
        env = {k: v for k, v in base_case.env.items() if v is not None}
        env["PATH"] = "/usr/bin:/bin"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["XDG_STATE_HOME"] = os.path.join(base_case.tmp.name, "xdg")
        self.addCleanup(base_case.doCleanups)
        self.addCleanup(base_case.tearDown)

        def run_child(mode, log_path):
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", child_src, mode, log_path],
                cwd=HERE, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            try:
                out, err = proc.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                self.fail("child timeout: " + mode)
            return proc.returncode, out, err

        def log_lines(path):
            if not os.path.exists(path):
                return []
            with open(path, encoding="utf-8") as fh:
                return [ln.strip() for ln in fh if ln.strip()]

        def make_state_case():
            case = FrontendInputGuardTests("runTest")
            case.setUp()
            self.addCleanup(case.doCleanups)
            self.addCleanup(case.tearDown)
            case.agent_kind = "pi"
            case.agent_status = "idle"
            saved = {k: os.environ.get(k) for k in env}
            for k, v in env.items():
                os.environ[k] = v
            try:
                seeded = self._seed_old(case)
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            return case, seeded

        def prepare_retry_env(case):
            env["HAO_STATE_DIR"] = case.state
            env["HAO_TRUST_DIR"] = case.trust
            env["HOME"] = case.tmp.name
            env["TMPDIR"] = case.tmp.name

        cases = (
            ("sigint_stage", -2),
            ("keyboard_stage", -2),
            ("systemexit_stage", 23),
            ("sigint_stage_secondary", -2),
            ("systemexit_stage_secondary", 23),
            ("sigint_final", -2),
        )
        for mode, want_exit in cases:
            with self.subTest(mode=mode):
                case, seeded = make_state_case()
                prepare_retry_env(case)
                state_files0 = sorted(os.listdir(case.state))
                results_dir = os.path.dirname(seeded["result_path"])
                result_files0 = sorted(os.listdir(results_dir))
                rec_fp0 = self._fingerprint(seeded["record_path"])
                res_fp0 = self._fingerprint(seeded["result_path"])
                log_path = os.path.join(case.tmp.name, "child.log")
                rc, out, err = run_child(mode, log_path)
                lines = log_lines(log_path)
                self.assertEqual(rc, want_exit, (out, err))
                self.assertFalse([ln for ln in lines
                                  if ln.startswith("prompt")])
                if mode == "sigint_final":
                    self.assertGreaterEqual(len(lines), 2)
                if mode.endswith("_secondary"):
                    self.assertNotIn("secondary cleanup failure", err)
                self._assert_untouched(
                    case, seeded, state_files0, result_files0,
                    rec_fp0, res_fp0)
                self._g3_assert_no_temp(case, [results_dir])
                self._g3_assert_locks_free(case)
                retry_log = os.path.join(case.tmp.name, "retry.log")
                rc2, out2, err2 = run_child("normal", retry_log)
                lines2 = log_lines(retry_log)
                self.assertEqual(rc2, 0, (out2, err2))
                self.assertEqual(
                    len([ln for ln in lines2 if ln.startswith("prompt")]),
                    1)
                self.assertEqual(len(case._running_records()), 1)
                self.assertFalse(os.path.exists(seeded["result_path"]))
                self._g3_assert_no_temp(case, [results_dir])
                self._g3_assert_locks_free(case)

    def test_pi_live_holder_and_exit_recovery(self):
        import hashlib
        import select
        import signal
        import subprocess
        child_src = r'''
import json, os, sys
import test_input_dispatch_guard as M
hao = M.hao
ledger_mod = hao._load_module("hao_ledger", "ledger.py")
mode = sys.argv[1]
log_path = sys.argv[2]
ready_w = int(sys.argv[3])
release_r = int(sys.argv[4])
selector = sys.argv[5]
mode_arg = sys.argv[6]
empty = M._PANE.pi_box_text([], width=64)
draft = M._PANE.pi_box_text([], width=64, interior="draft")
profiles = [
    {"id": "lab-alpha", "label": "Lab-Display-Alpha", "enabled": True},
    {"id": "lab-beta", "label": "Lab-Display-Beta", "enabled": True},
]
counts = {"reads": 0}
def log(line):
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
def fake_herdr(args, machine=None):
    a = list(args)
    if a[:3] == ["machine", "list", "--json"]:
        return 0, json.dumps({"result": {"machines": profiles}}), ""
    if a[:2] == ["pane", "get"]:
        return 0, json.dumps({"result": {"pane": {
            "pane_id": a[2], "label": "", "workspace_id": "w2"}}}), ""
    if a[:2] == ["agent", "get"]:
        return 0, json.dumps({"result": {"agent": {
            "agent": "pi", "agent_status": "idle",
            "state_change_seq": 1}}}), ""
    if a[:2] == ["agent", "prompt"]:
        log("prompt")
        return 0, "{}", ""
    return 0, "{}", ""
hao.run_herdr = fake_herdr
def read_snapshot(pane, machine=None):
    counts["reads"] += 1
    log("read %d" % counts["reads"])
    if mode == "holder" and counts["reads"] >= 2:
        return 0, draft
    return 0, empty
hao._read_input_snapshot = read_snapshot
if mode == "holder":
    real_stage = ledger_mod._stage_pi_json
    state = {"n": 0}
    def stage_wrap(*a, **k):
        state["n"] += 1
        if state["n"] == 1:
            os.write(ready_w, b"R")
            os.read(release_r, 1)
        return real_stage(*a, **k)
    ledger_mod._stage_pi_json = stage_wrap
rc = hao.main(["ask", "w2:p9", "ordinary task text", "--machine",
               selector, "--mode", mode_arg, "--strict-ledger",
               "--json"])
sys.exit(rc)
'''
        profiles = [
            {"id": "lab-alpha", "label": "Lab-Display-Alpha",
             "enabled": True},
            {"id": "lab-beta", "label": "Lab-Display-Beta",
             "enabled": True},
        ]

        def k_for(machine, pane="w2:p9"):
            raw = json.dumps([machine, pane], ensure_ascii=True,
                             separators=(",", ":")).encode("utf-8")
            return hashlib.sha256(raw).hexdigest()

        def env_for(case):
            e = {k: v for k, v in case.env.items() if v is not None}
            e["PATH"] = "/usr/bin:/bin"
            e["PYTHONDONTWRITEBYTECODE"] = "1"
            e["XDG_STATE_HOME"] = os.path.join(case.tmp.name, "xdg")
            return e

        def make_remote_case():
            case = self._make_case("pi")
            seeded = self._seed_old(case)
            with self._ledger_env(case):
                self._g3_ledger().Ledger().write_running(
                    seeded["sid"], machine="Lab-Display-Alpha")
            return case, seeded

        def log_lines(path):
            if not os.path.exists(path):
                return []
            with open(path, encoding="utf-8") as fh:
                return [ln.strip() for ln in fh if ln.strip()]

        def spawn_holder(env, log_path, selector="lab-alpha"):
            ready_r, ready_w = os.pipe()
            release_r, release_w = os.pipe()
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", child_src, "holder",
                 log_path, str(ready_w), str(release_r), selector,
                 "file"],
                cwd=HERE, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True,
                pass_fds=(ready_w, release_r))
            os.close(ready_w)
            os.close(release_r)
            return proc, ready_r, release_w

        def spawn_oneshot(env, log_path, selector):
            return subprocess.Popen(
                [sys.executable, "-B", "-c", child_src, "oneshot",
                 log_path, "-1", "-1", selector, "file"],
                cwd=HERE, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)

        def finish(proc, timeout=30):
            try:
                out, err = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                self.fail("child timeout")
            return proc.returncode, out, err

        def wait_ready(fd, timeout=20):
            if fd is None or fd < 0:
                return False
            end = time.monotonic() + timeout
            data = b""
            while b"R" not in data:
                rem = end - time.monotonic()
                if rem <= 0:
                    return False
                ready, _w, _x = select.select([fd], [], [], rem)
                if not ready:
                    return False
                chunk = os.read(fd, 1)
                if not chunk:
                    return False
                data += chunk
            return True

        def close_fd(fd):
            if fd is None or fd < 0:
                return
            try:
                os.close(fd)
            except OSError:
                pass

        def baseline(case, seeded):
            res_dir = os.path.dirname(seeded["result_path"])
            return {
                "state_files": sorted(os.listdir(case.state)),
                "res_dir": res_dir,
                "result_files": sorted(os.listdir(res_dir)),
                "rec_fp": self._fingerprint(seeded["record_path"]),
                "res_fp": self._fingerprint(seeded["result_path"]),
            }

        def assert_unchanged(case, seeded, snap):
            self.assertEqual(sorted(os.listdir(case.state)),
                             snap["state_files"])
            self.assertEqual(self._fingerprint(seeded["record_path"]),
                             snap["rec_fp"])
            self.assertEqual(self._fingerprint(seeded["result_path"]),
                             snap["res_fp"])
            with open(seeded["record_path"], encoding="utf-8") as fh:
                rec = json.load(fh)
            self.assertEqual(rec.get("status"), "running")
            self.assertEqual(sorted(os.listdir(snap["res_dir"])),
                             snap["result_files"])

        def prompt_count(lines):
            return len([ln for ln in lines if ln.startswith("prompt")])

        # (a) live holder: alias busy, release -> graceful refusal, then retry.
        case, seeded = make_remote_case()
        snap = baseline(case, seeded)
        env = env_for(case)
        log_a = os.path.join(case.tmp.name, "a.log")
        proc = None
        ready_r = release_w = None
        try:
            proc, ready_r, release_w = spawn_holder(
                env, log_a, "lab-alpha")
            self.assertTrue(wait_ready(ready_r))
            log_b = os.path.join(case.tmp.name, "b.log")
            proc_b = spawn_oneshot(env, log_b, "Lab-Display-Alpha")
            rc_b, out_b, err_b = finish(proc_b)
            self.assertEqual(rc_b, 6, (out_b, err_b))
            lines_b = log_lines(log_b)
            self.assertEqual(prompt_count(lines_b), 0)
            self.assertEqual(
                len([ln for ln in lines_b if ln.startswith("read")]), 1)
            self.assertEqual(self._fingerprint(seeded["record_path"]),
                             snap["rec_fp"])
            self.assertEqual(self._fingerprint(seeded["result_path"]),
                             snap["res_fp"])
            self.assertEqual(sorted(os.listdir(snap["res_dir"])),
                             snap["result_files"])
            os.write(release_w, b"x")
            close_fd(release_w)
            release_w = None
            rc_a, out_a, err_a = finish(proc)
            self.assertEqual(rc_a, 6, (out_a, err_a))
            self.assertEqual(prompt_count(log_lines(log_a)), 0)
            close_fd(ready_r)
            ready_r = None
            assert_unchanged(case, seeded, snap)
            self._g3_assert_no_temp(
                case, [os.path.dirname(seeded["result_path"])])
            self._g3_assert_locks_free(case)
            log_c = os.path.join(case.tmp.name, "c.log")
            proc_c = spawn_oneshot(env, log_c, "Lab-Display-Alpha")
            rc_c, out_c, err_c = finish(proc_c)
            self.assertEqual(rc_c, 0, (out_c, err_c))
            self.assertEqual(prompt_count(log_lines(log_c)), 1)
            self.assertFalse(os.path.exists(seeded["result_path"]))
            self.assertEqual(len(case._running_records()), 1)
            for name in os.listdir(case.state):
                self.assertFalse(name.startswith(".pi-"), name)
            self._g3_assert_locks_free(case)
        finally:
            close_fd(ready_r)
            close_fd(release_w)
            if proc is not None and proc.poll() is None:
                proc.kill()
                try:
                    proc.communicate(timeout=10)
                except Exception:
                    pass

        # (b) SIGKILL while holding the placeholder, then new process reuse.
        case2, seeded2 = make_remote_case()
        snap2 = baseline(case2, seeded2)
        env2 = env_for(case2)
        log_k = os.path.join(case2.tmp.name, "k.log")
        proc2 = None
        ready_r2 = release_w2 = None
        try:
            proc2, ready_r2, release_w2 = spawn_holder(
                env2, log_k, "lab-alpha")
            self.assertTrue(wait_ready(ready_r2))
            proc2.kill()
            rc_k, out_k, err_k = finish(proc2)
            self.assertEqual(rc_k, -signal.SIGKILL, (out_k, err_k))
            self.assertEqual(self._fingerprint(seeded2["record_path"]),
                             snap2["rec_fp"])
            self.assertEqual(self._fingerprint(seeded2["result_path"]),
                             snap2["res_fp"])
            ph_a = os.path.join(case2.state,
                                ".pi-remote-%s.lock" % k_for("lab-alpha"))
            self.assertTrue(os.path.exists(ph_a))
            self.assertEqual(os.stat(ph_a).st_size, 0)
            log_c2 = os.path.join(case2.tmp.name, "c2.log")
            proc_c2 = spawn_oneshot(env2, log_c2, "Lab-Display-Alpha")
            rc_c2, out_c2, err_c2 = finish(proc_c2)
            self.assertEqual(rc_c2, 0, (out_c2, err_c2))
            self.assertEqual(prompt_count(log_lines(log_c2)), 1)
            self.assertFalse(os.path.exists(ph_a))
            self.assertFalse(os.path.exists(seeded2["result_path"]))
            self.assertEqual(len(case2._running_records()), 1)
            for name in os.listdir(case2.state):
                self.assertFalse(name.startswith(".pi-"), name)
            self._g3_assert_locks_free(case2)
        finally:
            close_fd(ready_r2)
            close_fd(release_w2)
            if proc2 is not None and proc2.poll() is None:
                proc2.kill()
                try:
                    proc2.communicate(timeout=10)
                except Exception:
                    pass

        # (c) nonempty foreign marker and link-count validation controls.
        case3, seeded3 = make_remote_case()
        snap3 = baseline(case3, seeded3)
        env3 = env_for(case3)
        ph_f = os.path.join(case3.state,
                            ".pi-remote-%s.lock" % k_for("lab-alpha"))
        fd_f = os.open(ph_f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.fchmod(fd_f, 0o600)
        os.write(fd_f, b"foreign-marker")
        os.close(fd_f)
        ino_f = os.lstat(ph_f).st_ino
        log_f = os.path.join(case3.tmp.name, "f.log")
        proc_f = spawn_oneshot(env3, log_f, "Lab-Display-Alpha")
        rc_f, out_f, err_f = finish(proc_f)
        self.assertEqual(rc_f, 6, (out_f, err_f))
        self.assertEqual(prompt_count(log_lines(log_f)), 0)
        self.assertEqual(os.lstat(ph_f).st_ino, ino_f)
        with open(ph_f, "rb") as fh:
            self.assertEqual(fh.read(), b"foreign-marker")
        self.assertEqual(sorted(os.listdir(case3.state)),
                         sorted(snap3["state_files"]
                                + [os.path.basename(ph_f)]))
        self.assertEqual(self._fingerprint(seeded3["record_path"]),
                         snap3["rec_fp"])
        self.assertEqual(self._fingerprint(seeded3["result_path"]),
                         snap3["res_fp"])
        self.assertEqual(sorted(os.listdir(snap3["res_dir"])),
                         snap3["result_files"])
        self._g3_assert_locks_free(case3)
        os.unlink(ph_f)
        ph_l = os.path.join(case3.state,
                            ".pi-remote-%s.lock" % k_for("lab-beta"))
        ph_link = ph_l + ".alias"
        fd_l = os.open(ph_l, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.fchmod(fd_l, 0o600)
        os.close(fd_l)
        os.link(ph_l, ph_link)
        log_l = os.path.join(case3.tmp.name, "l.log")
        proc_l = spawn_oneshot(env3, log_l, "Lab-Display-Beta")
        rc_l, out_l, err_l = finish(proc_l)
        self.assertEqual(rc_l, 6, (out_l, err_l))
        self.assertEqual(prompt_count(log_lines(log_l)), 0)
        self.assertTrue(os.path.exists(ph_l))
        self.assertTrue(os.path.exists(ph_link))
        self.assertEqual(os.lstat(ph_l).st_nlink, 2)
        self.assertEqual(sorted(os.listdir(case3.state)),
                         sorted(snap3["state_files"]
                                + [os.path.basename(ph_l),
                                   os.path.basename(ph_link)]))
        self.assertEqual(self._fingerprint(seeded3["record_path"]),
                         snap3["rec_fp"])
        self.assertEqual(self._fingerprint(seeded3["result_path"]),
                         snap3["res_fp"])
        os.unlink(ph_l)
        os.unlink(ph_link)

        # (d) holder fd detached from replaced path: release must not unlink
        # the foreign replacement path.
        case4, seeded4 = make_remote_case()
        snap4 = baseline(case4, seeded4)
        env4 = env_for(case4)
        log_d = os.path.join(case4.tmp.name, "d.log")
        proc4 = None
        ready_r4 = release_w4 = None
        try:
            proc4, ready_r4, release_w4 = spawn_holder(
                env4, log_d, "lab-alpha")
            self.assertTrue(wait_ready(ready_r4))
            ph_d = os.path.join(case4.state,
                                ".pi-remote-%s.lock" % k_for("lab-alpha"))
            os.unlink(ph_d)
            fd_d = os.open(ph_d, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                           0o600)
            os.fchmod(fd_d, 0o600)
            os.close(fd_d)
            new_ino = os.lstat(ph_d).st_ino
            os.write(release_w4, b"x")
            close_fd(release_w4)
            release_w4 = None
            rc_d, out_d, err_d = finish(proc4)
            self.assertEqual(rc_d, 6, (out_d, err_d))
            self.assertTrue(os.path.exists(ph_d))
            self.assertEqual(os.lstat(ph_d).st_ino, new_ino)
            self.assertEqual(os.lstat(ph_d).st_size, 0)
            self.assertEqual(sorted(os.listdir(case4.state)),
                             sorted(snap4["state_files"]
                                    + [os.path.basename(ph_d)]))
            self.assertEqual(self._fingerprint(seeded4["record_path"]),
                             snap4["rec_fp"])
            self.assertEqual(self._fingerprint(seeded4["result_path"]),
                             snap4["res_fp"])
            self.assertEqual(sorted(os.listdir(snap4["res_dir"])),
                             snap4["result_files"])
            os.unlink(ph_d)
        finally:
            close_fd(ready_r4)
            close_fd(release_w4)
            if proc4 is not None and proc4.poll() is None:
                proc4.kill()
                try:
                    proc4.communicate(timeout=10)
                except Exception:
                    pass

    def test_clean_results_remote_post_snapshot_preservation(self):
        import hashlib
        profiles = [
            {"id": "node-a", "label": "Node-A-Display", "enabled": True},
        ]
        initial = self._standard_pi(width=64)

        def k_for(machine, pane="w2:p9"):
            raw = json.dumps([machine, pane], ensure_ascii=True,
                             separators=(",", ":")).encode("utf-8")
            return hashlib.sha256(raw).hexdigest()

        def read_json(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)

        def make_case():
            case = self._make_case("pi")
            bystander = self._seed_old(
                case, sid=self.OTHER_SID, target="w2:p1", mode="file",
                body="BYSTANDER-RESULT")
            orig = case._fake_herdr

            def fake(args, machine=None, _orig=orig, _case=case):
                a = list(args)
                if a[:3] == ["machine", "list", "--json"]:
                    _case.calls.append((a, machine))
                    return 0, json.dumps({"result": {
                        "machines": profiles}}), ""
                if a[:2] == ["agent", "prompt"]:
                    _case.agent_status = "working"
                return _orig(a, machine)

            case._fake_herdr = fake
            return case, bystander

        def dispatch_remote(case, status):
            info = {}
            rc, out, err, st = self._run_ask(
                case, initial, initial,
                ["ask", "w2:p9", "ordinary task text", "--machine",
                 "Node-A-Display", "--mode", "file", "--json"])
            info["ask_rc"] = rc
            info["ask_out"] = out
            info["ask_err"] = err
            info["ask_state"] = st
            info["prompts"] = len(case.prompts)
            if rc != 0:
                return info
            sid = json.loads(out).get("shortid")
            info["sid"] = sid
            with self._ledger_env(case):
                rec = self._g3_ledger().Ledger().get(sid)
            info["record"] = rec
            rp = rec.get("result_path") if isinstance(rec, dict) else None
            info["result_path"] = rp
            info["record_path"] = os.path.join(case.state, sid + ".json")
            if rp:
                os.makedirs(os.path.dirname(rp), mode=0o700, exist_ok=True)
                with open(rp, "w", encoding="utf-8") as fh:
                    fh.write("FRESH-REMOTE-RESULT-" + status)
                info["result_fp"] = self._fingerprint(rp)
            if status == "done":
                with self._ledger_env(case):
                    self._g3_ledger().Ledger().write_done(
                        sid, create=False, result_path=rp)
            info["record_fp"] = self._fingerprint(info["record_path"])
            with self._ledger_env(case):
                info["record_after"] = self._g3_ledger().Ledger().get(sid)
            return info

        def clean_with_hook(case, argv, hook):
            results_dir = os.path.abspath(
                os.path.join(os.path.dirname(case.state), "results"))
            state_abs = os.path.abspath(case.state)
            real_listdir = os.listdir
            flag = {"listed_state": False, "fired": False,
                    "hook_error": None}

            def list_wrapper(path="."):
                try:
                    text = os.fsdecode(path)
                except Exception:
                    text = None
                if text is not None:
                    ab = os.path.abspath(text)
                    if ab == state_abs:
                        flag["listed_state"] = True
                    elif (ab == results_dir and not flag["fired"]
                            and flag["listed_state"]):
                        flag["fired"] = True
                        saved = {
                            name: getattr(hao, name) for name in
                            ("_ERROR_DETAIL", "_POLICY_ERROR",
                             "_JSON_OUTPUT", "_JSON_HANDLED",
                             "_LEDGER_WARNED")}
                        try:
                            hook()
                        except BaseException as exc:
                            flag["hook_error"] = "%s: %s" % (
                                type(exc).__name__, exc)
                        finally:
                            for name, value in saved.items():
                                setattr(hao, name, value)
                return real_listdir(path)

            with mock.patch.object(os, "listdir",
                                   side_effect=list_wrapper):
                rc, out, err = case._run_cli(argv)
            return rc, out, err, flag

        def assert_kept(case, bystander, base_rec_fp, base_res_fp, info,
                        status, payload, expected_removed=0):
            self.assertEqual(info.get("ask_rc"), 0,
                             (info.get("ask_out"), info.get("ask_err")))
            self.assertEqual(info.get("prompts"), 1)
            st = info.get("ask_state") or {}
            self.assertEqual(st.get("final_reads"), 1)
            rec = info.get("record")
            self.assertIsInstance(rec, dict)
            self.assertEqual(rec.get("machine"), "node-a")
            self.assertEqual(rec.get("status"), "running")
            sid = info.get("sid")
            rp = info.get("result_path")
            self.assertTrue(isinstance(rp, str) and rp)
            self.assertEqual(
                os.path.basename(rp),
                "remote@%s@%s.md" % (k_for("node-a"), sid))
            self.assertEqual(
                os.path.dirname(os.path.abspath(rp)),
                os.path.join(os.path.dirname(state_abs_of(case)),
                             "results"))
            self.assertTrue(os.path.exists(rp),
                            "remote result file disappeared")
            self.assertEqual(self._fingerprint(rp), info.get("result_fp"))
            self.assertTrue(os.path.exists(info["record_path"]))
            self.assertEqual(self._fingerprint(info["record_path"]),
                             info.get("record_fp"))
            after = read_json(info["record_path"])
            self.assertEqual(after.get("status"),
                             "done" if status == "done" else "running")
            self.assertEqual(payload.get("results_removed"),
                             expected_removed, payload)
            self.assertTrue(os.path.exists(bystander["record_path"]))
            self.assertEqual(self._fingerprint(bystander["record_path"]),
                             base_rec_fp)
            self.assertTrue(os.path.exists(bystander["result_path"]))
            self.assertEqual(self._fingerprint(bystander["result_path"]),
                             base_res_fp)
            self.assertEqual(
                read_json(bystander["record_path"]).get("status"),
                "running")

        def state_abs_of(case):
            return os.path.abspath(case.state)

        def run_post(status, dry_run):
            case, bystander = make_case()
            base_rec_fp = self._fingerprint(bystander["record_path"])
            base_res_fp = self._fingerprint(bystander["result_path"])
            info = {}

            def hook():
                info.update(dispatch_remote(case, status))

            argv = (["clean", "--dry-run", "--json"] if dry_run
                    else ["clean", "--json"])
            rc, out, err, flag = clean_with_hook(case, argv, hook)
            self.assertIsNone(flag["hook_error"], flag["hook_error"])
            self.assertTrue(flag["fired"],
                            "results enumeration hook not reached")
            self.assertEqual(rc, 0, (out, err))
            lines = [ln for ln in out.splitlines() if ln.strip()]
            self.assertTrue(lines, out)
            payload = json.loads(lines[-1])
            self.assertIs(payload.get("ok"), True, payload)
            assert_kept(case, bystander, base_rec_fp, base_res_fp, info,
                        status, payload)

        def run_pre(status):
            case, bystander = make_case()
            base_rec_fp = self._fingerprint(bystander["record_path"])
            base_res_fp = self._fingerprint(bystander["result_path"])
            info = dispatch_remote(case, status)
            rc, out, err = case._run_cli(["clean", "--json"])
            self.assertEqual(rc, 0, (out, err))
            lines = [ln for ln in out.splitlines() if ln.strip()]
            self.assertTrue(lines, out)
            payload = json.loads(lines[-1])
            self.assertIs(payload.get("ok"), True, payload)
            assert_kept(case, bystander, base_rec_fp, base_res_fp, info,
                        status, payload)

        # Group A (running) and group B (unclaimed done) published only
        # after the ledger scan and before the results listing.
        run_post("running", dry_run=False)
        run_post("done", dry_run=False)
        # Dry-run must use the same fresh-visibility criteria.
        run_post("running", dry_run=True)
        run_post("done", dry_run=True)
        # Pre-publish controls: publishing before clean keeps the results.
        run_pre("running")
        run_pre("done")

        # Explicit orphan (no record) is removable; local legacy behavior
        # is unchanged: running local result kept, legacy orphan removed.
        case, bystander = make_case()
        base_rec_fp = self._fingerprint(bystander["record_path"])
        base_res_fp = self._fingerprint(bystander["result_path"])
        info = dispatch_remote(case, "done")
        results_dir = os.path.dirname(info["result_path"])
        orphan_new = os.path.join(
            results_dir,
            "remote@%s@%s.md" % (k_for("node-a"), "cdef123456ab"))
        legacy_orphan = os.path.join(results_dir, "w2_p5.md")
        with open(orphan_new, "w", encoding="utf-8") as fh:
            fh.write("ORPHAN-NEW-NAMESPACE")
        with open(legacy_orphan, "w", encoding="utf-8") as fh:
            fh.write("ORPHAN-LEGACY")
        dry_rc, dry_out, dry_err = case._run_cli(
            ["clean", "--dry-run", "--json"])
        self.assertEqual(dry_rc, 0, (dry_out, dry_err))
        dry_lines = [ln for ln in dry_out.splitlines() if ln.strip()]
        self.assertTrue(dry_lines, dry_out)
        dry_payload = json.loads(dry_lines[-1])
        self.assertEqual(dry_payload.get("results_removed"), 2,
                         dry_payload)
        self.assertTrue(os.path.exists(orphan_new))
        self.assertTrue(os.path.exists(legacy_orphan))
        rc, out, err = case._run_cli(["clean", "--json"])
        self.assertEqual(rc, 0, (out, err))
        lines = [ln for ln in out.splitlines() if ln.strip()]
        self.assertTrue(lines, out)
        payload = json.loads(lines[-1])
        self.assertIs(payload.get("ok"), True, payload)
        assert_kept(case, bystander, base_rec_fp, base_res_fp, info,
                    "done", payload, expected_removed=2)
        self.assertFalse(os.path.exists(orphan_new))
        self.assertFalse(os.path.exists(legacy_orphan))

    def test_prepare_handoff_sigint_no_residue(self):
        import signal
        import subprocess
        child_src = r'''
import json, os, signal, sys
from unittest import mock
import test_input_dispatch_guard as M
hao = M.hao
ledger_mod = hao._load_module("hao_ledger", "ledger.py")
point = sys.argv[1]
log_path = sys.argv[2]
result_path = sys.argv[3] if len(sys.argv) > 3 else ""
signal.signal(signal.SIGINT, signal.default_int_handler)
empty = M._PANE.pi_box_text([], width=64)
counts = {"reads": 0, "prompts": 0, "first_prompts": 0}
def log(line):
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
def fake_herdr(args, machine=None):
    a = list(args)
    if a[:2] == ["pane", "get"]:
        return 0, json.dumps({"result": {"pane": {
            "pane_id": a[2], "label": "", "workspace_id": "w2"}}}), ""
    if a[:2] == ["agent", "get"]:
        return 0, json.dumps({"result": {"agent": {
            "agent": "pi", "agent_status": "idle",
            "state_change_seq": 1}}}), ""
    if a[:2] == ["agent", "prompt"]:
        counts["prompts"] += 1
        log("prompt")
        return 0, "{}", ""
    return 0, "{}", ""
def read_snapshot(pane, machine=None):
    counts["reads"] += 1
    log("read %d" % counts["reads"])
    return 0, empty
stage_code = ledger_mod._stage_pi_json.__code__
enter_code = ledger_mod._PiDispatchTransaction._enter_locked.__code__
path_code = ledger_mod._path.__code__
seen = {"stage_returns": 0, "enter_exc": False, "injected": False}
def inject():
    seen["injected"] = True
    sys.settrace(None)
    os.kill(os.getpid(), signal.SIGINT)
def tracer(frame, event, arg):
    code = frame.f_code
    if code is stage_code:
        if event == "return":
            seen["stage_returns"] += 1
            if (point == "stage_first" and seen["stage_returns"] == 1
                    and not seen["injected"]):
                inject()
            elif (point == "stage_second" and seen["stage_returns"] == 2
                    and not seen["injected"]):
                inject()
        return tracer
    if code is enter_code:
        if event == "exception":
            seen["enter_exc"] = True
        elif (event == "return"
              and (point == "enter_tail" or point == "enter_tail_retry")
              and not seen["enter_exc"] and not seen["injected"]):
            inject()
        return tracer
    if (code is path_code and event == "call"
            and point == "after_registered"
            and seen["stage_returns"] >= 2 and not seen["injected"]):
        inject()
    return tracer
argv = ["ask", "w2:p9", "ordinary task text", "--mode", "file",
        "--strict-ledger", "--json"]
with mock.patch.object(hao, "run_herdr", fake_herdr), \
        mock.patch.object(hao, "_read_input_snapshot", read_snapshot):
    if point == "enter_tail_retry":
        sys.settrace(tracer)
        first = "completed"
        try:
            rc1 = hao.main(argv)
            first = "returned:%d" % rc1
        except KeyboardInterrupt:
            first = "interrupted"
        sys.settrace(None)
        counts["first_prompts"] = counts["prompts"]
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._LEDGER_WARNED = False
        rc2 = hao.main(argv)
        payload = {"first": first, "retry_rc": rc2,
                   "first_prompts": counts["first_prompts"],
                   "retry_prompts": counts["prompts"]
                   - counts["first_prompts"]}
        with open(result_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        sys.exit(0)
    if point != "normal":
        sys.settrace(tracer)
    rc = hao.main(argv)
    sys.exit(rc)
'''
        base_case = self._make_case("pi")
        env = {k: v for k, v in base_case.env.items() if v is not None}
        env["PATH"] = "/usr/bin:/bin"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["XDG_STATE_HOME"] = os.path.join(base_case.tmp.name, "xdg")
        self.addCleanup(base_case.doCleanups)
        self.addCleanup(base_case.tearDown)

        def make_state_case():
            case = FrontendInputGuardTests("runTest")
            case.setUp()
            self.addCleanup(case.doCleanups)
            self.addCleanup(case.tearDown)
            case.agent_kind = "pi"
            case.agent_status = "idle"
            saved = {k: os.environ.get(k) for k in env}
            for k, v in env.items():
                os.environ[k] = v
            try:
                seeded = self._seed_old(case)
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            return case, seeded

        def prepare_env(case):
            env["HAO_STATE_DIR"] = case.state
            env["HAO_TRUST_DIR"] = case.trust
            env["HOME"] = case.tmp.name
            env["TMPDIR"] = case.tmp.name

        def run_child(point, log_path, res_arg):
            try:
                proc = subprocess.run(
                    [sys.executable, "-B", "-c", child_src, point,
                     log_path, res_arg],
                    cwd=HERE, env=env, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, timeout=30)
            except Exception as exc:
                self.fail("child %s failed: %s" % (point, exc))
            return proc.returncode, proc.stdout, proc.stderr

        def log_lines(path):
            if not os.path.exists(path):
                return []
            with open(path, encoding="utf-8") as fh:
                return [ln.strip() for ln in fh if ln.strip()]

        def prompt_count(lines):
            return len([ln for ln in lines if ln.startswith("prompt")])

        for point in ("stage_first", "stage_second", "enter_tail",
                      "after_registered"):
            case, seeded = make_state_case()
            prepare_env(case)
            state_files0 = sorted(os.listdir(case.state))
            results_dir = os.path.dirname(seeded["result_path"])
            result_files0 = sorted(os.listdir(results_dir))
            rec_fp0 = self._fingerprint(seeded["record_path"])
            res_fp0 = self._fingerprint(seeded["result_path"])
            log_path = os.path.join(case.tmp.name, point + ".log")
            rc, out, err = run_child(point, log_path, "-")
            lines = log_lines(log_path)
            self.assertEqual(rc, -signal.SIGINT, (point, out, err))
            self.assertEqual(prompt_count(lines), 0, (point, lines))
            self._assert_untouched(
                case, seeded, state_files0, result_files0, rec_fp0, res_fp0)
            self._g3_assert_no_temp(case, [results_dir])
            self._g3_assert_locks_free(case)
            retry_log = os.path.join(case.tmp.name, point + ".retry.log")
            rc2, out2, err2 = run_child("normal", retry_log, "-")
            lines2 = log_lines(retry_log)
            self.assertEqual(rc2, 0, (point, out2, err2))
            self.assertEqual(prompt_count(lines2), 1, (point, lines2))
            self.assertEqual(len(case._running_records()), 1)
            self.assertFalse(os.path.exists(seeded["result_path"]))
            self._g3_assert_no_temp(case, [results_dir])
            self._g3_assert_locks_free(case)

        # Point 3 same-process immediate retry after catching the interrupt.
        case, seeded = make_state_case()
        prepare_env(case)
        results_dir = os.path.dirname(seeded["result_path"])
        log_path = os.path.join(case.tmp.name, "retry_same.log")
        res_arg = os.path.join(case.tmp.name, "retry_same.json")
        rc, out, err = run_child("enter_tail_retry", log_path, res_arg)
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(os.path.exists(res_arg), (out, err))
        with open(res_arg, encoding="utf-8") as fh:
            payload = json.load(fh)
        self.assertEqual(payload.get("first"), "interrupted", payload)
        self.assertEqual(payload.get("retry_rc"), 0, payload)
        self.assertEqual(payload.get("first_prompts"), 0, payload)
        self.assertEqual(payload.get("retry_prompts"), 1, payload)
        self.assertEqual(prompt_count(log_lines(log_path)), 1)
        self.assertFalse(os.path.exists(seeded["result_path"]))
        self.assertEqual(len(case._running_records()), 1)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)

    def test_prepare_manager_return_sigint_no_residue(self):
        import signal
        import subprocess
        child_src = r'''
import json, os, signal, sys
from unittest import mock
import test_input_dispatch_guard as M
hao = M.hao
ledger_mod = hao._load_module("hao_ledger", "ledger.py")
mode = sys.argv[1]
log_path = sys.argv[2]
result_path = sys.argv[3] if len(sys.argv) > 3 else ""
signal.signal(signal.SIGINT, signal.default_int_handler)
empty = M._PANE.pi_box_text([], width=64)
counts = {"reads": 0, "prompts": 0, "first_prompts": 0}
def log(line):
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
def fake_herdr(args, machine=None):
    a = list(args)
    if a[:2] == ["pane", "get"]:
        return 0, json.dumps({"result": {"pane": {
            "pane_id": a[2], "label": "", "workspace_id": "w2"}}}), ""
    if a[:2] == ["agent", "get"]:
        return 0, json.dumps({"result": {"agent": {
            "agent": "pi", "agent_status": "idle",
            "state_change_seq": 1}}}), ""
    if a[:2] == ["agent", "prompt"]:
        counts["prompts"] += 1
        log("prompt")
        return 0, "{}", ""
    return 0, "{}", ""
def read_snapshot(pane, machine=None):
    counts["reads"] += 1
    log("read %d" % counts["reads"])
    return 0, empty
seen = {"injected": False}
def trace(frame, event, arg):
    if (event == "return"
            and frame.f_code is ledger_mod._PiDispatchTransaction.__enter__.__code__
            and arg is frame.f_locals.get("self")
            and not seen["injected"]):
        seen["injected"] = True
        sys.settrace(None)
        os.kill(os.getpid(), signal.SIGINT)
    return trace
argv = ["ask", "w2:p9", "ordinary task text", "--mode", "file",
        "--strict-ledger", "--json"]
with mock.patch.object(hao, "run_herdr", fake_herdr), \
        mock.patch.object(hao, "_read_input_snapshot", read_snapshot):
    if mode == "retry_same_process":
        sys.settrace(trace)
        first = "completed"
        try:
            rc1 = hao.main(argv)
            first = "returned:%d" % rc1
        except KeyboardInterrupt:
            first = "interrupted"
        sys.settrace(None)
        counts["first_prompts"] = counts["prompts"]
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._LEDGER_WARNED = False
        rc2 = hao.main(argv)
        payload = {"first": first, "retry_rc": rc2,
                   "first_prompts": counts["first_prompts"],
                   "retry_prompts": counts["prompts"]
                   - counts["first_prompts"]}
        with open(result_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        sys.exit(0)
    if mode != "normal":
        sys.settrace(trace)
    rc = hao.main(argv)
    sys.exit(rc)
'''
        base_case = self._make_case("pi")
        env = {k: v for k, v in base_case.env.items() if v is not None}
        env["PATH"] = "/usr/bin:/bin"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["XDG_STATE_HOME"] = os.path.join(base_case.tmp.name, "xdg")
        self.addCleanup(base_case.doCleanups)
        self.addCleanup(base_case.tearDown)

        def make_state_case():
            case = FrontendInputGuardTests("runTest")
            case.setUp()
            self.addCleanup(case.doCleanups)
            self.addCleanup(case.tearDown)
            case.agent_kind = "pi"
            case.agent_status = "idle"
            saved = {k: os.environ.get(k) for k in env}
            for k, v in env.items():
                os.environ[k] = v
            try:
                seeded = self._seed_old(case)
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            return case, seeded

        def prepare_env(case):
            env["HAO_STATE_DIR"] = case.state
            env["HAO_TRUST_DIR"] = case.trust
            env["HOME"] = case.tmp.name
            env["TMPDIR"] = case.tmp.name

        def run_child(mode, log_path, res_arg):
            try:
                proc = subprocess.run(
                    [sys.executable, "-B", "-c", child_src, mode,
                     log_path, res_arg],
                    cwd=HERE, env=env, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, timeout=30)
            except Exception as exc:
                self.fail("child %s failed: %s" % (mode, exc))
            return proc.returncode, proc.stdout, proc.stderr

        def log_lines(path):
            if not os.path.exists(path):
                return []
            with open(path, encoding="utf-8") as fh:
                return [ln.strip() for ln in fh if ln.strip()]

        def prompt_count(lines):
            return len([ln for ln in lines if ln.startswith("prompt")])

        # Natural exit group: uncaught KeyboardInterrupt at __enter__ return.
        case, seeded = make_state_case()
        prepare_env(case)
        state_files0 = sorted(os.listdir(case.state))
        results_dir = os.path.dirname(seeded["result_path"])
        result_files0 = sorted(os.listdir(results_dir))
        rec_fp0 = self._fingerprint(seeded["record_path"])
        res_fp0 = self._fingerprint(seeded["result_path"])
        log_path = os.path.join(case.tmp.name, "natural.log")
        rc, out, err = run_child("natural", log_path, "-")
        lines = log_lines(log_path)
        self.assertEqual(rc, -signal.SIGINT, (out, err))
        self.assertEqual(prompt_count(lines), 0, lines)
        self._assert_untouched(
            case, seeded, state_files0, result_files0, rec_fp0, res_fp0)
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)
        retry_log = os.path.join(case.tmp.name, "natural.retry.log")
        rc2, out2, err2 = run_child("normal", retry_log, "-")
        lines2 = log_lines(retry_log)
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertEqual(prompt_count(lines2), 1, lines2)
        self.assertEqual(len(case._running_records()), 1)
        self.assertFalse(os.path.exists(seeded["result_path"]))
        self._g3_assert_no_temp(case, [results_dir])
        self._g3_assert_locks_free(case)

        # Same-process catch and immediate retry group.
        case2, seeded2 = make_state_case()
        prepare_env(case2)
        results_dir2 = os.path.dirname(seeded2["result_path"])
        log_path2 = os.path.join(case2.tmp.name, "retry_same.log")
        res_arg = os.path.join(case2.tmp.name, "retry_same.json")
        rc3, out3, err3 = run_child(
            "retry_same_process", log_path2, res_arg)
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertTrue(os.path.exists(res_arg), (out3, err3))
        try:
            with open(res_arg, encoding="utf-8") as fh:
                payload = json.load(fh)
        except Exception as exc:
            self.fail("retry result unreadable: %s" % exc)
        self.assertEqual(payload.get("first"), "interrupted", payload)
        self.assertEqual(payload.get("retry_rc"), 0, payload)
        self.assertEqual(payload.get("first_prompts"), 0, payload)
        self.assertEqual(payload.get("retry_prompts"), 1, payload)
        self.assertEqual(prompt_count(log_lines(log_path2)), 1)
        self.assertFalse(os.path.exists(seeded2["result_path"]))
        self.assertEqual(len(case2._running_records()), 1)
        self._g3_assert_no_temp(case2, [results_dir2])
        self._g3_assert_locks_free(case2)
