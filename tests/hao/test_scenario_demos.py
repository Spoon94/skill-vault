"""End-to-end scenario demos (stub-verified only, offline).

Scenario A: quarterly business review (non-R&D roles + independent reviewer).
Scenario B: payment incident handling (incident lead + payment engineer + recon analyst
            with issue #43 default-mode peer and cross-tier communication).

No real pane, process, or herdr resource is touched: run_herdr is a World fake and
HAO_STATE_DIR is a temporary directory per scenario. All cross-machine/remote claims
remain stub-verified only.
"""
import contextlib
import json
import os
import shutil
import time
import unittest
from unittest import mock

import test_boundary_routing as R  # noqa: F401
import test_trust_binding_routes as TBR

hao = TBR.hao


class ScenarioDemoCase(TBR.RoutesCase):
    @contextlib.contextmanager
    def proc_sim(self):
        state = {"proc_pane": "w1:p1", "gen": {}}

        def _sample_for(pane):
            base = state["gen"].get(pane)
            if base is None:
                idx = int(pane.split(":p")[-1]) * 100
                base = {"s": 30000 + idx, "a": 30001 + idx,
                        "t0": time.monotonic(),
                        "start_s": f"start-s-{pane}",
                        "start_a": f"start-a-{pane}"}
                state["gen"][pane] = base
            wall = time.monotonic() - base["t0"]
            return {
                "agent_pid": base["a"], "agent_start": base["start_a"],
                "shell_pid": base["s"], "shell_start": base["start_s"],
                "agent_ppid": base["s"], "shell_ppid": 900,
                "agent_elapsed": 50 + wall, "shell_elapsed": 60 + wall,
                "observed_at": time.monotonic(),
            }

        def caller_binding(hint_pane, expected_agent_kind):
            if not hint_pane or state["proc_pane"] != hint_pane:
                return None
            d = _sample_for(hint_pane)
            d["pane_id"] = hint_pane
            return d

        with mock.patch.object(hao, "_caller_process_binding", side_effect=caller_binding), \
                mock.patch.object(hao, "_target_process_binding",
                                  side_effect=lambda pane, kind: _sample_for(pane)):
            yield state


class TestScenarioAQuarterlyReview(ScenarioDemoCase):
    def test_quarterly_review_full_workflow(self):
        task = "季度经营复盘：解释毛利变化、核对预算偏差并整理汇报材料"
        # Step 1: recommendation includes names and all three expected roles with metadata
        with mock.patch.object(hao, "run_herdr",
                               side_effect=AssertionError("no herdr for suggest with live lists")):
            r1 = hao.cmd_suggest(task, True, live_names=[], label_roles=[], count=3, offset=0)
            r2 = hao.cmd_suggest(task, True, live_names=[], label_roles=[], count=3, offset=3)
        self.assertTrue(r1["matched"])
        role_map = {x["role"]: x for x in r1["roles"]}
        for want in ("businessanalyst", "financeanalyst", "slidedesigner"):
            self.assertIn(want, role_map)
            self.assertTrue(role_map[want]["duty"])
            self.assertTrue(role_map[want]["forbid"])
            self.assertTrue(role_map[want]["deliverable"])
        self.assertTrue(len(r1["candidates"]) == 3 and len(r2["candidates"]) == 3)
        self.assertFalse(set(r1["candidates"]) & set(r2["candidates"]))

        # Step 2: member reuse from live catalog (online idle businessanalyst already exists)
        world = R.World(
            seed_fixture=False,
            local_panes=[
                {"pane_id": "w1:p10", "label": "hao-ratio-businessanalyst",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p11", "label": "",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p12", "label": "",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p13", "label": "",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p10", "name": "ratio", "agent_status": "idle"},
                {"pane_id": "w1:p11", "name": "", "agent_status": "idle"},
                {"pane_id": "w1:p12", "name": "", "agent_status": "idle"},
                {"pane_id": "w1:p13", "name": "", "agent_status": "idle"},
            ],
            widths={f"w1:p{i}": 120 for i in (10, 11, 12, 13)})
        # list shows the existing businessanalyst online (reuse evidence)
        rc_l, out_l, err_l = self.run_world(world, ["list", "--json"],
                                            env={"HERDR_PANE_ID": None})
        self.assertIn(rc_l, (0, 8), err_l)
        self.assertIn("ratio", out_l)

        # Existing pane w1:p10 is NOT renamed (reused); name the three vacant seats
        for pane, name, role in (("w1:p11", "fiscal", "financeanalyst"),
                                 ("w1:p12", "decks", "slidedesigner"),
                                 ("w1:p13", "facts", "factchecker")):
            rc_n, out_n, err_n = self.run_world(
                world, ["name", pane, name, "--role", role, "--json"],
                env={"HERDR_PANE_ID": None})
            self.assertEqual(rc_n, 0, (pane, out_n, err_n))
        renames = [c[1] for c in world.calls
                   if len(c[1]) > 2 and c[1][:2] == ("agent", "rename")]
        # only the 3 vacant panes renamed, never w1:p10
        renamed_panes = [c[2] for c in renames if len(c) >= 3]
        self.assertNotIn("w1:p10", renamed_panes)
        for pane in ("w1:p11", "w1:p12", "w1:p13"):
            self.assertIn(pane, renamed_panes)
        for p in world.panes[None]:
            if p["pane_id"] == "w1:p11":
                self.assertEqual(p["label"], "hao-fiscal-financeanalyst")
                self.assertNotIn("#", p["label"])
            if p["pane_id"] == "w1:p12":
                self.assertEqual(p["label"], "hao-decks-slidedesigner")

        # Step 3: dispatch to executor (slidedesigner) and independent verifier (factchecker)
        roles_meta = hao._load_module("names", "names.py").ROLES
        deliveries = {}
        for pane, role, body in (
                ("w1:p12", "slidedesigner", "Draft deck with margin and budget slides"),
                ("w1:p13", "factchecker", "Checked margin and budget totals against sources")):
            rc_a, out_a, err_a = self.run_world(
                world, ["ask", pane, "Complete your part of quarterly review", "--json"],
                env={"HERDR_PANE_ID": None})
            self.assertEqual(rc_a, 0, (pane, out_a, err_a))
            d = json.loads(out_a.strip().splitlines()[-1])
            tok = d["token"]
            sent = [x for x in world.prompt_calls() if x[1] == pane][-1][2]
            self.assertIn(f"[ROLE {role} | duty:", sent)
            self.assertIn(roles_meta[role]["forbid"], sent)
            # complete as original recipient pane
            rc_d, out_d, err_d = self.run_world(
                world, ["done", tok, "--summary", body, "--json"],
                env={"HERDR_PANE_ID": pane})
            self.assertEqual(rc_d, 0, (out_d, err_d))
            rc_w, out_w, err_w = self.run_world(
                world, ["wait", pane, "--token", tok, "--timeout", "2", "--json"],
                env={"HERDR_PANE_ID": None})
            self.assertEqual(rc_w, 0, (out_w, err_w))
            self.assertIn(body, out_w)
            deliveries[role] = body
        self.assertNotEqual(deliveries["slidedesigner"], deliveries["factchecker"])


class TestScenarioBPaymentIncident(ScenarioDemoCase):
    def test_payment_incident_full_workflow_default_mode(self):
        task = "支付故障处置：协调止损、排查交易链路并核对资金差异"
        with mock.patch.object(hao, "run_herdr",
                               side_effect=AssertionError("no herdr for suggest")):
            r1 = hao.cmd_suggest(task, True, live_names=[], label_roles=[])
        roles_got = [x["role"] for x in r1["roles"]]
        for want in ("incidentcommander", "paymentengineer", "reconanalyst"):
            self.assertIn(want, roles_got)
        rm = {x["role"]: x for x in r1["roles"] if x["role"] in (
            "incidentcommander", "paymentengineer", "reconanalyst")}
        self.assertEqual(len({rm[k]["deliverable"] for k in rm}), 3)

        # Build world with two trusted seats (#trusted) and one low-trust executor seat
        world = R.World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-outage-incidentcommander-#trusted",
                 "agent": "claude", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-remit-paymentengineer",
                 "agent": "claude", "cwd": "repo"},
                {"pane_id": "w1:p3", "label": "hao-refund-reconanalyst-#trusted",
                 "agent": "claude", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "outage", "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "remit", "agent_status": "idle"},
                {"pane_id": "w1:p3", "name": "refund", "agent_status": "idle"},
            ],
            widths={"w1:p1": 120, "w1:p2": 120, "w1:p3": 120})
        # Seed session bindings into clean self.state for the two #trusted panes
        shutil.rmtree(self.state, ignore_errors=True)
        os.makedirs(self.state, mode=0o700)
        os.chmod(self.state, 0o700)
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            os.environ.pop("HERDR_PANE_ID", None)
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            world.seed_fixture = True
            R._seed_fixture_bindings(world)
        world.seed_fixture = False

        # Default mode (no HAO_EGRESS_CONFIG) throughout
        default_env = {"HAO_EGRESS_CONFIG": None}
        with self.proc_sim() as ps:
            # high <-> high say and ask/done/wait
            rc_s, out_s, err_s = self.run_world(
                world, ["say", "w1:p3", "Maintain rollback criteria during review", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", **default_env})
            self.assertEqual(rc_s, 0, (out_s, err_s))

            ps["proc_pane"] = "w1:p1"
            rc_a1, out_a1, err_a1 = self.run_world(
                world, ["ask", "w1:p3", "核对公开样例中的资金差异", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", **default_env})
            self.assertEqual(rc_a1, 0, (out_a1, err_a1))
            peer_rec = [r for r in self.all_records()
                        if r.get("record_kind") == "trusted_peer"][-1]
            ps["proc_pane"] = "w1:p3"
            rc_d1, out_d1, err_d1 = self.run_world(
                world, ["done", peer_rec["token"], "--summary", "差异共 2 笔已定位到超时重试", "--json"],
                env={"HERDR_PANE_ID": "w1:p3", **default_env})
            self.assertEqual(rc_d1, 0, (out_d1, err_d1))
            ps["proc_pane"] = "w1:p1"
            rc_w1, out_w1, err_w1 = self.run_world(
                world, ["wait", "w1:p3", "--token", peer_rec["token"], "--timeout", "2", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", **default_env})
            self.assertEqual(rc_w1, 0, (out_w1, err_w1))
            self.assertIn("差异共 2 笔已定位到超时重试", out_w1)

            # high -> low ordinary task: executor can reply, cannot initiate back to high
            rc_a2, out_a2, err_a2 = self.run_world(
                world, ["ask", "w1:p2", "请检查公开样例的重复提交处理", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", **default_env})
            self.assertEqual(rc_a2, 0, (out_a2, err_a2))
            down_rec = [r for r in self.all_records()
                        if r.get("record_kind") == "cross_tier_downlink"][-1]

            before_p = len(world.prompt_calls())
            rc_up, _, _ = self.run_world(
                world, ["ask", "w1:p1", "顺便再帮我查个新问题", "--classification", "ordinary", "--json"],
                env={"HERDR_PANE_ID": "w1:p2", **default_env})
            self.assertEqual(rc_up, 11)
            self.assertEqual(len(world.prompt_calls()), before_p)

            ps["proc_pane"] = "w1:p2"
            rc_d2, out_d2, err_d2 = self.run_world(
                world, ["done", down_rec["token"], "--summary", "幂等校验通过，复现单已附", "--json"],
                env={"HERDR_PANE_ID": "w1:p2", **default_env})
            self.assertEqual(rc_d2, 0, (out_d2, err_d2))
            ps["proc_pane"] = "w1:p1"
            rc_w2, out_w2, err_w2 = self.run_world(
                world, ["wait", "w1:p2", "--token", down_rec["token"], "--timeout", "2", "--json"],
                env={"HERDR_PANE_ID": "w1:p1", **default_env})
            self.assertEqual(rc_w2, 0, (out_w2, err_w2))
            self.assertIn("幂等校验通过，复现单已附", out_w2)
            self.assertIn("untrusted", out_w2)

        # Executor and independent reconciliation verifier are distinct seats/roles;
        # low seat never gained a #trusted marker from its role or task card
        self.assertEqual(world.pane("w1:p2")["label"], "hao-remit-paymentengineer")
        self.assertNotIn("#", world.pane("w1:p2")["label"])


if __name__ == "__main__":
    unittest.main()
