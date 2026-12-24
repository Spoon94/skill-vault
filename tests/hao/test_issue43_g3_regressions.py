"""G3 final-review regression tests (R-items fixed in this PR)."""
import contextlib
import json
import os
import stat
import time
import unittest
from unittest import mock

import test_boundary_routing as R
import test_issue43_default_and_cross_tier as T43

hao = T43.hao
led_mod = hao._load_module("hao_ledger", "ledger.py")


class G3RegressionCase(T43.Issue43Case):
    def _dispatch_one(self, w, target, text, caller, kind, extra=None):
        argv = ["ask", target, text, "--json"]
        if extra:
            argv.extend(extra)
        rc, out, err = self.run_env(w, argv, caller)
        self.assertEqual(rc, 0, (out, err))
        matches = [r for r in self.controlled_records()
                   if r.get("record_kind") == kind and r.get("status") == "running"]
        self.assertEqual(len(matches), 1, matches)
        return matches[0]

    def _one_rec(self, kind, status=None):
        rows = [r for r in self.controlled_records()
                if r.get("record_kind") == kind
                and (status is None or r.get("status") == status)]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def _assert_single_json(self, out):
        lines = [l for l in out.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, out)
        try:
            return json.loads(lines[0])
        except ValueError as exc:
            self.fail(f"expected JSON output, got non-JSON: {exc}")

    def _sid_path(self, rec):
        return os.path.join(self.state, (rec.get("shortid") or rec["_shortid"]) + ".json")


class TestR1ControlledWaitOutput(G3RegressionCase):
    def test_controlled_wait_with_and_without_json_keeps_trust_fields(self):
        for kind, target, caller in (
                ("trusted_peer", "w1:p4", "w1:p1"),
                ("cross_tier_downlink", "w1:p2", "w1:p1")):
            for json_flag in (False, True):
                with self.subTest(kind=kind, json_flag=json_flag):
                    w = self.seed_into_state()
                    rec = self._dispatch_one(w, target, "public task text", caller, kind)
                    body = "clean reply body " + kind
                    rc_d, out_d, err_d = self.run_env(
                        w, ["done", rec["token"], "--summary", body, "--json"], target)
                    self.assertEqual(rc_d, 0, (out_d, err_d))
                    argv = ["wait", target, rec["token"], "--timeout", "2"]
                    if json_flag:
                        argv.append("--json")
                    rc_w, out_w, err_w = self.run_env(w, argv, caller)
                    self.assertEqual(rc_w, 0, (out_w, err_w))
                    data = self._assert_single_json(out_w)
                    self.assertEqual(data.get("summary"), body)
                    self.assertEqual(data.get("reply_trust"),
                                     "trusted" if kind == "trusted_peer" else "untrusted")
                    self.assertEqual(data.get("mode"), "ledger")
                    self.assertIn("role", data)
                    if kind == "cross_tier_downlink":
                        self.assertIn("untrusted_data_notice", data)
                    else:
                        self.assertNotIn("untrusted_data_notice", data)
                    rc_w2, out_w2, err_w2 = self.run_env(
                        w, ["wait", target, rec["token"], "--timeout", "1", "--json"], caller)
                    self.assertNotEqual(rc_w2, 0, (out_w2, err_w2))
                    self.assertNotIn(body, out_w2)

    def test_inline_ask_wait_returns_controlled_result_dict(self):
        w = self.seed_into_state()
        sentinel = {"ok": True, "shortid": "c123456789ab", "status": "done",
                    "summary": "inline body", "reply_trust": "untrusted",
                    "untrusted_data_notice": "notice", "mode": "ledger"}
        with mock.patch.object(hao, "_wait_controlled_task", return_value=sentinel):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", "inline ask task", "--wait", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self._assert_single_json(out)
        self.assertEqual(data.get("reply_trust"), "untrusted")
        self.assertEqual(data.get("summary"), "inline body")


class TestR2PeerSayLockAndOwnership(G3RegressionCase):
    def test_peer_say_sends_prompt_while_holding_l2_and_not_l1(self):
        w = self.seed_into_state()
        depth = {"l1": 0, "l2": 0}
        seen = []
        real_bl = led_mod._boundary_lock
        real_ul = led_mod._unlock
        real_tl = hao._trust_mutation_lock
        orig_fake = w.fake

        def fake_bl(base):
            depth["l1"] += 1
            return real_bl(base)

        def fake_ul(lf):
            try:
                return real_ul(lf)
            finally:
                depth["l1"] = max(0, depth["l1"] - 1)

        @contextlib.contextmanager
        def fake_tl(*a, **kw):
            with real_tl(*a, **kw):
                depth["l2"] += 1
                try:
                    yield
                finally:
                    depth["l2"] -= 1

        def fake_herdr(args, machine=None):
            if list(args)[:2] == ["agent", "prompt"]:
                seen.append((depth["l1"], depth["l2"]))
            return orig_fake(args, machine)

        w.fake = fake_herdr
        try:
            with mock.patch.object(led_mod, "_boundary_lock", side_effect=fake_bl), \
                    mock.patch.object(led_mod, "_unlock", side_effect=fake_ul), \
                    mock.patch.object(hao, "_trust_mutation_lock", fake_tl):
                rc, out, err = self.run_env(
                    w, ["say", "w1:p4", "plain peer message for review"], "w1:p1")
        finally:
            w.fake = orig_fake
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(seen), 1, seen)
        self.assertEqual(seen[0][1], 1, seen)   # L2 held during prompt
        self.assertEqual(seen[0][0], 0, seen)   # L1 released before prompt

    def test_peer_say_refuses_when_caller_process_does_not_match(self):
        for caller, target in (("w1:p1", "w1:p4"), ("w1:p4", "w1:p3")):
            with self.subTest(caller=caller, target=target):
                w = self.seed_into_state()
                with mock.patch.object(hao, "_caller_process_binding", return_value=None):
                    rc, out, err = self.run_env(
                        w, ["say", target, "plain peer message for review", "--json"], caller)
                self.assertNotEqual(rc, 0, (out, err))
                self.assertEqual(w.prompt_calls(), [])


class TestR3AnchorsAndTokenChecks(G3RegressionCase):
    def test_wait_with_wrong_full_token_does_not_consume(self):
        w = self.seed_into_state()
        rec = self._dispatch_one(w, "w1:p2", "cross task", "w1:p1", "cross_tier_downlink")
        tok = rec["token"]
        rc_d, out_d, err_d = self.run_env(
            w, ["done", tok, "--summary", "authentic reply", "--json"], "w1:p2")
        self.assertEqual(rc_d, 0, (out_d, err_d))
        wrong_tail = "0000" if not tok.endswith("0000") else "1111"
        wrong_full = tok[:-4] + wrong_tail
        self.assertEqual(len(wrong_full), len(tok))
        rc_bad, out_b, err_b = self.run_env(
            w, ["wait", "w1:p2", "--token", wrong_full, "--timeout", "1", "--json"], "w1:p1")
        self.assertNotEqual(rc_bad, 0, (out_b, err_b))
        self.assertNotIn("authentic reply", out_b)
        cur = json.load(open(self._sid_path(rec), encoding="utf-8"))
        self.assertEqual(cur.get("status"), "done", cur)
        rc_ok, out_ok, err_ok = self.run_env(
            w, ["wait", "w1:p2", "--token", tok, "--timeout", "2", "--json"], "w1:p1")
        self.assertEqual(rc_ok, 0, (out_ok, err_ok))
        self.assertIn("authentic reply", out_ok)

    def test_originator_process_restart_blocks_wait_claim(self):
        w = self.seed_into_state()
        rec = self._dispatch_one(w, "w1:p2", "cross task", "w1:p1", "cross_tier_downlink")
        rc_d, _, _ = self.run_env(
            w, ["done", rec["token"], "--summary", "reply before restart", "--json"], "w1:p2")
        self.assertEqual(rc_d, 0)
        base = self._proc_state["gen"]["w1:p1"]
        base["a"] += 5555
        base["s"] += 5555
        base["start_a"] = "start-a-restarted"
        base["start_s"] = "start-s-restarted"
        rc_w, out_w, err_w = self.run_env(
            w, ["wait", "w1:p2", "--token", rec["token"], "--timeout", "1", "--json"], "w1:p1")
        self.assertNotEqual(rc_w, 0, (out_w, err_w))
        self.assertNotIn("reply before restart", out_w)

    def test_low_side_session_change_blocks_done(self):
        w = self.seed_into_state()
        rec = self._dispatch_one(w, "w1:p2", "cross task", "w1:p1", "cross_tier_downlink")
        if isinstance(w.agent("w1:p2").get("agent_session"), dict):
            w.agent("w1:p2")["agent_session"]["value"] = "sess-low-rotated"
        pobj = w.pane("w1:p2")
        if isinstance(pobj.get("agent_session"), dict):
            pobj["agent_session"]["value"] = "sess-low-rotated"
        rc_d, out_d, err_d = self.run_env(
            w, ["done", rec["token"], "--summary", "reply after low session change", "--json"], "w1:p2")
        self.assertNotEqual(rc_d, 0, (out_d, err_d))
        cur = json.load(open(self._sid_path(rec), encoding="utf-8"))
        self.assertEqual(cur.get("status"), "running", cur)


class TestR5ModeStateAndFsync(G3RegressionCase):
    def test_group_readable_state_dir_is_invalid_not_default(self):
        w = self.seed_into_state()
        rc1, out1, err1 = self.run_env(
            w, ["ask", "w1:p3", "--classification", "sensitive",
                "--intent", "inspect_failure",
                "--ref", "ref://local-readonly/demo-batch-07", "--json"],
            "w1:p1", extra_env={"HAO_EGRESS_CONFIG": self.conf_path})
        self.assertEqual(rc1, 0, (out1, err1))
        self.assertTrue(os.path.exists(os.path.join(self.state, ".boundary-egress")))
        for perm in (0o750, 0o755):
            with self.subTest(perm=oct(perm)):
                os.chmod(self.state, perm)
                try:
                    with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
                        os.environ.pop("HAO_EGRESS_CONFIG", None)
                        mode, _ = hao._boundary_mode_state()
                    self.assertEqual(mode, "invalid", (perm, mode))
                finally:
                    os.chmod(self.state, 0o700)

    def test_directory_fsync_failure_on_egress_state_fails_dispatch(self):
        w = self.seed_into_state()
        real_fsync = os.fsync

        def flaky_fsync(fd):
            try:
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError("simulated dir fsync failure")
            except OSError as e:
                if str(e) == "simulated dir fsync failure":
                    raise
            return real_fsync(fd)

        with mock.patch("os.fsync", side_effect=flaky_fsync):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p3", "--classification", "sensitive",
                    "--intent", "inspect_failure",
                    "--ref", "ref://local-readonly/demo-batch-07", "--json"],
                "w1:p1", extra_env={"HAO_EGRESS_CONFIG": self.conf_path})
        self.assertNotEqual(rc, 0, (out[:200], err[-200:]))
        self.assertNotIn("Traceback", err)


class TestR6R7LedgerLifecycle(G3RegressionCase):
    def test_create_controlled_exclusive_never_overwrites_existing(self):
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        l = led_mod.Ledger()
        sid = "c123456789ab"
        first = {"shortid": sid, "token": "hao-" + "1" * 16, "status": "running"}
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            l.create_controlled_exclusive(sid, dict(first))
            before = open(os.path.join(self.state, sid + ".json"), "rb").read()
            with self.assertRaises(Exception):
                l.create_controlled_exclusive(sid, dict(first, token="hao-" + "2" * 16))
        after = open(os.path.join(self.state, sid + ".json"), "rb").read()
        self.assertEqual(before, after)

    def test_failed_prompt_rollback_error_is_reported_on_stderr(self):
        w = self.seed_into_state()
        orig_fake = w.fake

        def failing_prompt(args, machine=None):
            if list(args)[:2] == ["agent", "prompt"]:
                return 1, "", "herdr prompt transport failed"
            return orig_fake(args, machine)

        w.fake = failing_prompt
        try:
            with mock.patch.object(led_mod.Ledger, "mark_controlled_failed",
                                   side_effect=OSError("rollback write failed")):
                rc, out, err = self.run_env(
                    w, ["ask", "w1:p2", "cross task failing prompt", "--json"], "w1:p1")
        finally:
            w.fake = orig_fake
        self.assertNotEqual(rc, 0, (out, err))
        self.assertIn("rollback", err.lower(), err[-300:])

    def test_expired_controlled_released_from_seat_and_clean_reclaims(self):
        w = self.seed_into_state()
        rec1 = self._dispatch_one(w, "w1:p2", "expired task", "w1:p1", "cross_tier_downlink")
        sid1 = rec1.get("shortid") or rec1.get("_shortid")
        p1 = os.path.join(self.state, sid1 + ".json")
        data = json.load(open(p1, encoding="utf-8"))
        data["expires_at"] = time.time() - 120
        data["updated"] = time.time() - 7200
        with open(p1, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            l = led_mod.Ledger()
            running = l.running_for("w1:p2")
            self.assertFalse(any(r.get("shortid") == sid1 for r in running), running)
            stats = l.cleanup(ttl_s=3600)
        self.assertFalse(os.path.exists(p1), (stats, p1))

        # Unexpired running controlled record must still be kept and occupy its seat.
        w2 = self.seed_into_state()
        rec2 = self._dispatch_one(w2, "w1:p2", "live task", "w1:p1", "cross_tier_downlink")
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            l = led_mod.Ledger()
            self.assertTrue(l.seat_busy_controlled("w1:p2", None))
            l.cleanup(ttl_s=3600)
        self.assertTrue(os.path.exists(self._sid_path(rec2)))


class TestR8R9StatusAndRoutes(G3RegressionCase):
    def test_status_hides_other_requesters_new_task_from_previous_requester(self):
        w = self.seed_into_state()
        r1 = self._dispatch_one(w, "w1:p2", "task from first requester", "w1:p4", "cross_tier_downlink")
        self.run_env(w, ["done", r1["token"], "--summary", "reply one", "--json"], "w1:p2")
        self.run_env(w, ["wait", "w1:p2", r1["token"], "--timeout", "2", "--json"], "w1:p4")
        r2 = self._dispatch_one(w, "w1:p2", "secret detail from second requester", "w1:p3", "cross_tier_downlink")
        sid2 = r2.get("shortid") or r2.get("_shortid")
        rc_old, out_old, err_old = self.run_env(w, ["status", "w1:p2", "--json"], "w1:p4")
        self.assertEqual(rc_old, 0, (out_old, err_old))
        self.assertNotIn(sid2, out_old)
        rc_own, out_own, err_own = self.run_env(w, ["status", "w1:p2", "--json"], "w1:p3")
        self.assertEqual(rc_own, 0, (out_own, err_own))
        self.assertIn(sid2, out_own)
        rc_c, out_c, err_c = self.run_env(w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertIn(sid2, out_c)

    def test_status_active_coordinator_with_history_still_sees_all_non_tombstone(self):
        w = self.seed_into_state()
        r0 = self._dispatch_one(w, "w1:p2", "earlier task by coordinator", "w1:p1", "cross_tier_downlink")
        self.run_env(w, ["done", r0["token"], "--summary", "earlier reply", "--json"], "w1:p2")
        self.run_env(w, ["wait", "w1:p2", r0["token"], "--timeout", "2", "--json"], "w1:p1")
        r2 = self._dispatch_one(w, "w1:p2", "new handler task detail", "w1:p3", "cross_tier_downlink")
        sid2 = r2.get("shortid") or r2.get("_shortid")
        rc_c, out_c, err_c = self.run_env(w, ["status", "w1:p2", "--json"], "w1:p1")
        self.assertEqual(rc_c, 0, (out_c, err_c))
        self.assertIn(sid2, out_c)

    def test_stop_prescan_listdir_error_fails_closed_without_keys(self):
        w = self.seed_into_state()
        self._dispatch_one(w, "w1:p2", "controlled running", "w1:p1", "cross_tier_downlink")
        real_listdir = os.listdir
        state_real = os.path.realpath(self.state)

        def guarded_listdir(p):
            if p and os.path.realpath(p) == state_real:
                raise PermissionError("denied ledger directory scan")
            return real_listdir(p)

        with mock.patch("os.listdir", side_effect=guarded_listdir):
            rc, out, err = self.run_env(w, ["stop", "w1:p2", "--json"], "w1:p3")
        keys = [c for c in w.calls if tuple(c[1][:2]) == ("agent", "send-keys")]
        self.assertNotEqual(rc, 0, (out[:200], err[-200:]))
        self.assertEqual(keys, [], keys)

    def test_pure_route_binding_state_precedes_contract_and_human_card_denied(self):
        b = hao._boundary()
        caller = {"kind": "trusted_coordinator", "trusted": True, "binding": "stale",
                  "trust_state": "stale", "pane": "w1:p1"}
        target = {"kind": "trusted_handler", "trusted": True, "binding": "active",
                  "trust_state": "active", "pane": "w1:p4"}
        for enh in (False, True):
            d = b.decide_route(caller, target, "ask", classification="sensitive", enhanced=enh)
            self.assertFalse(d.get("allowed"))
            self.assertEqual(d.get("error_code"), "E_TRUST_AUTHORITY", d)
        d2 = b.decide_route({"kind": "human", "trusted": False},
                            {"kind": "untrusted", "trusted": False, "trust_state": "absent"},
                            "ask", classification="ordinary", card="card-1", enhanced=False)
        self.assertFalse(d2.get("allowed"), d2)


class TestR10R11NameAndFileSafety(G3RegressionCase):
    def test_explicit_names_rejected_before_machine_and_zero_echo(self):
        cases = [
            ["name", "w1:p2", "muse", "--machine", "no-such-host", "--json"],
            ["name", "w1:p2", "muse ", "--machine", "no-such-host", "--json"],
            ["name", "w1:p2", "muse", "--trusted", "--machine", "no-such-host", "--json"],
            ["suggest", "some task", "--custom", "muse", "--machine", "no-such-host", "--json"],
            ["formation", "compact", "coordinator=w1:p1", "architect=w1:p3", "worker=w1:p2",
             "--names", "hawk,muse,lens", "--machine", "no-such-host", "--json"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                w = self.seed_into_state()
                rc, out, err = self.run_env(w, list(argv), "w1:p1")
                self.assertEqual(rc, 2, (out, err))
                self.assertNotIn("muse", (out + err).lower(), (out, err))
                machine_calls = [c for c in w.calls if tuple(c[1][:2]) == ("machine", "status")]
                self.assertEqual(machine_calls, [], machine_calls)
                rename_calls = [c for c in w.calls if tuple(c[1][:2]) == ("pane", "rename")]
                self.assertEqual(rename_calls, [], rename_calls)

    def test_strict_controlled_read_distinguishes_missing_from_corrupt(self):
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        missing = "c99999999999"
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            res_missing = hao._read_controlled_rec_strict(missing)
            self.assertEqual(res_missing[0], None)
            self.assertIn(res_missing[1], (None, 0))
            bad = os.path.join(self.state, "c88888888888.json")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("{broken json")
            os.chmod(bad, 0o600)
            res_bad = hao._read_controlled_rec_strict("c88888888888")
            self.assertEqual(res_bad[1], 8, res_bad)
