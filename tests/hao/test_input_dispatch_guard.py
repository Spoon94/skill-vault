"""End-to-end input guard tests for ask dispatch and the prompt send seam."""
import contextlib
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
