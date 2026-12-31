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
