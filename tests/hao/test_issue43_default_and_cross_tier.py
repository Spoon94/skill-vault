"""Issue #43 acceptance and controlled cross-tier communication tests."""
import contextlib
import hashlib
import json
import os
import shutil
import time
import unittest
from unittest import mock

import test_boundary_routing as R  # noqa: F401
import test_trust_binding_routes as TBR

hao = TBR.hao
led_mod = hao._load_module("hao_ledger", "ledger.py")


def _world_three():
    return R.World(
        seed_fixture=True,
        local_panes=[
            {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
             "agent": "claude", "cwd": "repo"},
            {"pane_id": "w1:p2", "label": "hao-birch-developer",
             "agent": "claude", "cwd": "repo"},
            {"pane_id": "w1:p3", "label": "hao-raven-analyst-#trusted",
             "agent": "claude", "cwd": "repo"},
            {"pane_id": "w1:p4", "label": "hao-lumen-developer-#trusted",
             "agent": "claude", "cwd": "repo"},
            {"pane_id": "w1:p5", "label": "hao-alder-developer",
             "agent": "claude", "cwd": "repo"},
        ],
        local_agents=[
            {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
            {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
            {"pane_id": "w1:p3", "name": "raven", "agent_status": "idle"},
            {"pane_id": "w1:p4", "name": "lumen", "agent_status": "idle"},
            {"pane_id": "w1:p5", "name": "alder", "agent_status": "idle"},
        ],
        widths={f"w1:p{i}": 120 for i in range(1, 6)},
    )


class Issue43Case(TBR.RoutesCase):
    def setUp(self):
        super().setUp()
        self._proc_state = {"proc_pane": None, "gen": {}, "strict_pane": False}
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(hao, "_caller_process_binding", side_effect=self._caller_binding))
        stack.enter_context(mock.patch.object(hao, "_target_process_binding",
                                              side_effect=lambda pane, kind=None: self._sample_for(pane, kind or "claude")))

    def _sample_for(self, pane, kind="claude"):
        st = self._proc_state
        base = st["gen"].get(pane)
        if base is None:
            idx = int(str(pane).split(":p")[-1]) * 100
            base = {"s": 20000 + idx, "a": 20001 + idx,
                    "t0": time.monotonic(), "start_s": f"start-s-{pane}", "start_a": f"start-a-{pane}"}
            st["gen"][pane] = base
        wall = time.monotonic() - base["t0"]
        return {"agent_pid": base["a"], "agent_start": base["start_a"],
                "shell_pid": base["s"], "shell_start": base["start_s"],
                "agent_ppid": base["s"], "shell_ppid": 900,
                "agent_elapsed": 50 + wall, "shell_elapsed": 60 + wall,
                "observed_at": time.monotonic()}

    def _caller_binding(self, hint_pane, expected_agent_kind):
        st = self._proc_state
        cp = st["proc_pane"]
        if not hint_pane:
            return None
        if st["strict_pane"] or cp is not None:
            eff = cp if cp is not None else "w1:p5"
            if eff != hint_pane:
                return None
        d = self._sample_for(hint_pane, expected_agent_kind or "claude")
        d["pane_id"] = hint_pane
        return d

    def run_doctor_env(self, world, extra_env=None):
        e = {"HERDR_ENV": "1"}
        if extra_env:
            e.update(extra_env)
        ok_run = mock.Mock(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(hao.subprocess, "run", return_value=ok_run):
            return self.run_world(world, ["doctor", "--boundary", "--json"], env=e)

    def seed_into_state(self):
        shutil.rmtree(self.state, ignore_errors=True)
        os.makedirs(self.state, mode=0o700)
        os.chmod(self.state, 0o700)
        w = _world_three()
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            os.environ.pop("HERDR_PANE_ID", None)
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            w.seed_fixture = True
            R._seed_fixture_bindings(w)
        w.seed_fixture = False
        return w

    @contextlib.contextmanager
    def proc_sim(self):
        st = self._proc_state
        st["strict_pane"] = True
        if st["proc_pane"] is None:
            st["proc_pane"] = "w1:p1"
        st["run_as"] = lambda p: st.__setitem__("proc_pane", p)
        try:
            yield st, self._sample_for
        finally:
            st["strict_pane"] = False
            st["proc_pane"] = None

    def run_env(self, world, argv, caller, extra_env=None):
        e = {"HERDR_PANE_ID": caller, "HAO_EGRESS_CONFIG": None}
        if extra_env:
            e.update(extra_env)
        return self.run_world(world, argv, env=e)

    def controlled_records(self):
        return [r for r in self.all_records()
                if r.get("record_kind") in ("trusted_peer", "cross_tier_downlink")]


class TestIssue43DefaultCommunication(Issue43Case):
    def test_peer_four_pairings_ask_and_say_allowed(self):
        for c in ("w1:p1", "w1:p3"):
            for t in ("w1:p1", "w1:p3", "w1:p4"):
                if c == t:
                    continue
                w = self.seed_into_state()
                rc, out, err = self.run_env(
                    w, ["ask", t, "review the design doc", "--json"], c)
                self.assertEqual(rc, 0, (out, err))
                recs = self.controlled_records()
                self.assertTrue(any(r.get("target_pane") == t or r.get("target") == t for r in recs),
                                (c, t, recs, out))
                # find prompt sent to target containing controlled done command
                prompts = [p for p in w.prompt_calls() if p[1] == t]
                self.assertTrue(prompts, (c, t, w.calls))
                self.assertIn("done ", prompts[-1][2])

        w = self.seed_into_state()
        rc, out, err = self.run_env(w, ["say", "w1:p3", "hello peer", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.controlled_records(), [])
        self.assertTrue(any(p[1] == "w1:p3" and "hello peer" in p[2]
                            for p in w.prompt_calls()))

    def test_default_rejects_low_to_high_ask_and_say_zero_side_effect(self):
        for argv in (["ask", "w1:p1", "please review this"],
                     ["ask", "w1:p1", "please review", "--classification", "ordinary"],
                     ["ask", "w1:p3", "please review"],
                     ["say", "w1:p1", "status update"],
                     ["say", "w1:p1", "status", "--classification", "ordinary"],
                     ["say", "w1:p3", "status"],
                     ["ask", "w1:p1", "x", "--as-human"],
                     ["ask", "w1:p1", "--classification", "ordinary", "--wait"]):
            w = self.seed_into_state()
            before_prompts = len(w.prompt_calls())
            rc, out, err = self.run_env(w, argv + ["--json"], "w1:p2")
            self.assertEqual(rc, 11, (argv, out, err))
            self.assertEqual(len(w.prompt_calls()), before_prompts, (argv, w.prompt_calls()))
            self.assertEqual(self.controlled_records(), [])

    def test_default_root_secret_rejected_on_free_routes(self):
        w = self.seed_into_state()
        with self.proc_sim() as (ps, _):
            ps["run_as"]("w1:p1")
            rc0, out0, err0 = self.run_env(
                w, ["ask", "w1:p3", "benign peer review request", "--json"], "w1:p1")
            self.assertEqual(rc0, 0, (out0, err0))
        w.reset_calls()
        secret = "-----BEGIN " + "PRIVATE KEY-----"
        for cmd in ("ask", "say"):
            rc, out, err = self.run_env(w, [cmd, "w1:p3", "prefix " + secret], "w1:p1")
            self.assertEqual(rc, 11)
            self.assertNotIn("PRIVATE KEY", out + err)
        self.assertEqual(w.prompt_calls(), [])

    def test_default_high_to_low_plain_ask_and_reply_lifecycle(self):
        w = self.seed_into_state()
        with self.proc_sim() as (ps, sample_for):
            ps["run_as"]("w1:p1")
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", "add tests for public parser", "--json"], "w1:p1")
            self.assertEqual(rc, 0, (out, err))
            recs = self.controlled_records()
            self.assertEqual(len(recs), 1)
            rec = recs[0]
            self.assertEqual(rec.get("record_kind"), "cross_tier_downlink")
            sid = rec.get("shortid") or rec.get("_shortid")
            tok = rec["token"]
            # find prompt sent to w1:p2
            p = [x for x in w.prompt_calls() if x[1] == "w1:p2"][-1][2]
            self.assertNotIn(tok, p)  # credential-free prompt: no full token shown to recipient

            # spoofed HERDR_PANE_ID with wrong process owner refused
            ps["run_as"]("w1:p5")
            rc_bad, _, _ = self.run_env(
                w, ["done", tok, "--summary", "wrong-process-reply", "--json"], "w1:p2")
            self.assertNotEqual(rc_bad, 0)

            # another pane (even high-trust) cannot reply
            ps["run_as"]("w1:p4")
            rc_b4, _, _ = self.run_env(
                w, ["done", tok, "--summary", "other-seat-reply", "--json"], "w1:p4")
            self.assertNotEqual(rc_b4, 0)

            # unknown/other shortid still refused
            ps["run_as"]("w1:p2")
            rc_short, _, _ = self.run_env(
                w, ["done", "0" * 12, "--summary", "shortid-reply", "--json"], "w1:p2")
            self.assertNotEqual(rc_short, 0)

            # correct recipient with full token and summary succeeds
            body = "added three unit tests for parser"
            rc_ok, out_ok, err_ok = self.run_env(
                w, ["done", tok, "--summary", body, "--json"], "w1:p2")
            self.assertEqual(rc_ok, 0, (out_ok, err_ok))

            # repeat done refused
            rc_rep, out_rep, err_rep = self.run_env(
                w, ["done", tok, "--summary", "overwrite-attempt", "--json"], "w1:p2")
            self.assertNotEqual(rc_rep, 0)
            blob = json.dumps(self.controlled_records(), ensure_ascii=False)
            self.assertNotIn("overwrite-attempt", blob)

            # result refused (11) for original requester and others
            for who in ("w1:p1", "w1:p4", "w1:p2"):
                ps["run_as"](who)
                rc_r, out_r, err_r = self.run_env(w, ["result", sid, "--json"], who)
                self.assertEqual(rc_r, 11, (who, rc_r, out_r, err_r))
                self.assertNotIn(body, out_r + err_r)

            # third party wait cannot claim
            ps["run_as"]("w1:p4")
            rc_w4, out_w4, err_w4 = self.run_env(
                w, ["wait", "w1:p2", "--token", tok, "--timeout", "1", "--json"], "w1:p4")
            self.assertNotEqual(rc_w4, 0)
            self.assertNotIn(body, out_w4 + err_w4)

            # original requester claims via wait and gets summary + untrusted marker
            ps["run_as"]("w1:p1")
            rc_w1, out_w1, err_w1 = self.run_env(
                w, ["wait", "w1:p2", "--token", tok, "--timeout", "2", "--json"], "w1:p1")
            self.assertEqual(rc_w1, 0, (out_w1, err_w1))
            self.assertIn(body, out_w1)
            self.assertIn("untrusted", (out_w1 + err_w1))

            # a second wait cannot claim again
            rc_w2, out_w2, err_w2 = self.run_env(
                w, ["wait", "w1:p2", "--token", tok, "--timeout", "1", "--json"], "w1:p1")
            self.assertNotEqual(rc_w2, 0)
            self.assertNotIn(body, out_w2 + err_w2)

    def test_cross_tier_root_secret_reply_refused(self):
        w = self.seed_into_state()
        with self.proc_sim() as (ps, _):
            ps["run_as"]("w1:p1")
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", "public task", "--json"], "w1:p1")
            self.assertEqual(rc, 0, (out, err))
            rec = self.controlled_records()[0]
            tok = rec["token"]
            ps["run_as"]("w1:p2")
            rc_d, out_d, err_d = self.run_env(
                w, ["done", tok, "--summary", "key -----BEGIN " + "PRIVATE KEY-----", "--json"], "w1:p2")
            self.assertNotEqual(rc_d, 0)
            self.assertNotIn("PRIVATE KEY", out_d + err_d)
            rec_after = self.controlled_records()[0]
            self.assertEqual(rec_after.get("status"), "running")


class TestIssue43LifecycleInvalidationAndModes(Issue43Case):
    def _dispatch_cross(self, w, ps):
        ps["run_as"]("w1:p1")
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", "public task for cross tier", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        return self.controlled_records()[0]

    def test_caller_revocation_or_session_change_blocks_late_reply(self):
        for mode in ("revoke", "session_change"):
            w = self.seed_into_state()
            with self.proc_sim() as (ps, _):
                rec = self._dispatch_cross(w, ps)
                tok = rec["token"]
                if mode == "revoke":
                    with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
                        hao._trust_binding_remove("local", "w1:p1")
                else:
                    w.agent("w1:p1")["agent_session"]["value"] = "sess-changed-new"
                    pobj = w.pane("w1:p1")
                    if isinstance(pobj.get("agent_session"), dict):
                        pobj["agent_session"]["value"] = "sess-changed-new"
                ps["run_as"]("w1:p2")
                rc_d, out_d, err_d = self.run_env(
                    w, ["done", tok, "--summary", "late-reply-after-revoke", "--json"], "w1:p2")
                self.assertNotEqual(rc_d, 0, (mode, out_d, err_d))
                recs = self.controlled_records()
                self.assertTrue(recs and recs[0].get("status") == "running", recs)

    def test_caller_revocation_after_done_blocks_wait_delivery(self):
        w = self.seed_into_state()
        with self.proc_sim() as (ps, _):
            rec = self._dispatch_cross(w, ps)
            tok = rec["token"]
            ps["run_as"]("w1:p2")
            rc_d, out_d, err_d = self.run_env(
                w, ["done", tok, "--summary", "good-reply-body", "--json"], "w1:p2")
            self.assertEqual(rc_d, 0, (out_d, err_d))
            # requester re-grants (revoke + new binding grant_id) before claim
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
                old_tbl = led_mod.load_trust_bindings()
                old_rec = dict(old_tbl["bindings"]["local|w1:p1"])
                hao._trust_binding_remove("local", "w1:p1")
                fresh = led_mod.load_trust_bindings() or {
                    "schema_version": 1, "salt": old_tbl["salt"], "bindings": {}}
                fresh["bindings"]["local|w1:p1"] = dict(old_rec, grant_id="f" * 32)
                led_mod.write_trust_bindings(fresh)
            ps["run_as"]("w1:p1")
            rc_w, out_w, err_w = self.run_env(
                w, ["wait", "w1:p2", "--token", tok, "--timeout", "1", "--json"], "w1:p1")
            self.assertNotEqual(rc_w, 0)
            self.assertNotIn("good-reply-body", out_w + err_w)

    def test_expired_task_cannot_complete(self):
        w = self.seed_into_state()
        with self.proc_sim() as (ps, _):
            rec = self._dispatch_cross(w, ps)
            tok = rec["token"]
            sid = rec.get("shortid") or rec.get("_shortid")
            p = os.path.join(self.state, sid + ".json")
            data = json.loads(open(p, encoding="utf-8").read())
            data["expires_at"] = time.time() - 10
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            ps["run_as"]("w1:p2")
            rc_d, out_d, err_d = self.run_env(
                w, ["done", tok, "--summary", "expired-reply", "--json"], "w1:p2")
            self.assertNotEqual(rc_d, 0)
            self.assertEqual(json.loads(open(p, encoding="utf-8").read()).get("status"), "running")

    def test_status_hides_cross_tier_details_from_bystanders(self):
        w = self.seed_into_state()
        with self.proc_sim() as (ps, _):
            rec = self._dispatch_cross(w, ps)
            rc_b, out_b, err_b = self.run_env(
                w, ["status", "w1:p2", "--json"], "w1:p5")
            self.assertEqual(rc_b, 0, (out_b, err_b))
            data_b = json.loads(out_b.strip().splitlines()[-1])
            running = (data_b.get("tasks") or {}).get("running") or []
            self.assertFalse(any(isinstance(t, dict) and t.get("shortid") in json.dumps(rec, default=str)
                                 for t in running), running)
            self.assertNotIn("public task for cross tier", out_b)


class TestIssue43DoctorAndEnhancedMode(Issue43Case):
    def test_default_doctor_boundary_passes_config_and_reports_valid(self):
        w = self.seed_into_state()
        orig_fake = w.fake
        def fake(args, machine=None):
            if list(args)[:3] == ["pane", "read", "--help"]:
                return 0, "--source recent-unwrapped\n", ""
            return orig_fake(args, machine)
        w.fake = fake
        try:
            rc, out, err = self.run_doctor_env(
                w, {"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": None})
        finally:
            w.fake = orig_fake
        self.assertEqual(rc, 0, (out, err[-300:]))
        data = json.loads(out.strip().splitlines()[-1])
        b = data["boundary"]
        st = {c["name"]: c["status"] for c in b["checks"]}
        self.assertEqual(st["egress_config_valid"], "pass", b)
        self.assertIn(b["state"], ("valid", "inactive"), b)
        self.assertNotEqual(b["state"], "blocked")
        self.assertIn("mode", b)
        self.assertEqual(b["mode"], "default")

    def test_enhanced_activation_survives_env_removal_and_no_silent_downgrade(self):
        # Step 1: run a real sensitive dispatch with valid HAO_EGRESS_CONFIG to activate persisted .boundary-egress
        w = self.seed_into_state()
        rc1, out1, err1 = self.run_world(
            w, ["ask", "w1:p3", "--classification", "sensitive",
                "--intent", "inspect_failure",
                "--ref", "ref://local-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": self.conf_path})
        self.assertEqual(rc1, 0, (out1, err1))
        self.assertTrue(os.path.exists(os.path.join(self.trust_dir(), ".boundary-egress")))

        # Step 2: unset HAO_EGRESS_CONFIG env (None) -> plain high->low ask must still be refused (enhanced persists)
        before_prompts = len(w.prompt_calls())
        rc2, out2, err2 = self.run_world(
            w, ["ask", "w1:p2", "plain text after env removed", "--json"],
            env={"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc2, 11, (out2, err2))
        self.assertEqual(len(w.prompt_calls()), before_prompts)
        # doctor --boundary must report blocked (enhanced without live config)
        rc_d, out_d, err_d = self.run_doctor_env(
            w, {"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc_d, 0, (out_d, err_d[-300:]))
        data = json.loads(out_d.strip().splitlines()[-1])
        self.assertEqual(data["boundary"]["state"], "blocked", data)
        st = {c["name"]: c["status"] for c in data["boundary"]["checks"]}
        self.assertEqual(st["egress_config_valid"], "fail")

        # Step 3: clean --all must NOT wipe .boundary-egress
        rc_c, out_c, err_c = self.run_world(
            w, ["clean", "--all", "--json"],
            env={"HERDR_PANE_ID": None, "HAO_EGRESS_CONFIG": self.conf_path})
        self.assertTrue(os.path.exists(os.path.join(self.trust_dir(), ".boundary-egress")),
                        (rc_c, out_c, err_c))


if __name__ == "__main__":
    unittest.main()
