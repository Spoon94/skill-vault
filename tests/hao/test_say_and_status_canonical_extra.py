"""Focused regressions for trusted say machine canonicalization and status sendability."""
import copy
import json
import unittest
from unittest import mock

import test_domain_diagnostics as DD
import test_remote_peer as RP

hao = DD.hao
REMOTE_PANE = "w2:p9"


def ledger_module():
    return hao._load_module("hao_ledger", "ledger.py")


class SayAndStatusCanonicalExtra(unittest.TestCase):
    def setUp(self):
        self.h = DD.DiagnosticsCase("runTest")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.addCleanup(self.h.tearDown)

    def world(self):
        return self.h.make_remote_fixture()

    def run_say(self, world, argv, caller=RP.O_PANE):
        env = {"HERDR_PANE_ID": caller, "HAO_EGRESS_CONFIG": None,
               "HAO_STATE_DIR": self.h.state}
        return self.h.run_world(world, argv, env=env)

    def prompt_calls(self, world):
        return [(m, a) for m, a in world.calls
                if a[:2] == ("agent", "prompt")]

    def add_local_handler(self, world):
        pane = copy.deepcopy(world.panes[None][0])
        agent = copy.deepcopy(world.agents[None][0])
        pane.update(pane_id="w1:p3", label="hao-lumen-analyst-#trusted",
                    terminal_id="term-w1_p3")
        agent.update(pane_id="w1:p3", name="lumen", terminal_id="term-w1_p3")
        for obj in (pane, agent):
            session = copy.deepcopy(obj.get("agent_session") or {})
            session["value"] = "sess-w1_p3"
            obj["agent_session"] = session
        world.panes[None].append(pane)
        world.agents[None].append(agent)
        ledger = ledger_module()
        table = ledger.load_trust_bindings()
        salt = table["salt"]
        record = copy.deepcopy(table["bindings"]["local|w1:p1"])
        record.update(
            grant_id="3" * 32, pane_id="w1:p3", name="lumen",
            role="analyst",
            session=dict(record["session"],
                         value=DD._digest(salt, "local|w1:p3",
                                          "sess-w1_p3")))
        table["bindings"]["local|w1:p3"] = record
        ledger.write_trust_bindings(table)
        return world

    def test_trusted_say_accepts_display_name_and_canonical_id_once(self):
        world = self.world()
        world.profiles = [{"id": "lab", "label": "display",
                           "enabled": True}]
        world.panes["display"] = world.panes["lab"]
        world.agents["display"] = world.agents["lab"]
        for selector in ("display", "lab"):
            with self.subTest(selector=selector):
                world.calls.clear()
                world.prompts.clear()
                rc, out, err = self.run_say(
                    world, ["say", REMOTE_PANE, "trusted note",
                            "--machine", selector, "--strict", "--json"])
                self.assertEqual(rc, 0, (out, err))
                prompts = self.prompt_calls(world)
                self.assertEqual(len(prompts), 1, prompts)
                machine, args = prompts[0]
                self.assertEqual(machine, "lab")
                self.assertEqual(args[:3], ("agent", "prompt", REMOTE_PANE))

    def test_trusted_say_rejects_unknown_disabled_ambiguous_machines(self):
        world = self.world()
        world.profiles = [
            {"id": "lab", "label": "display", "enabled": True},
            {"id": "off", "label": "disabled-label", "enabled": False},
            {"id": "lab2", "label": "dup-label", "enabled": True},
            {"id": "lab3", "label": "dup-label", "enabled": True},
        ]
        for selector in ("unknown-label", "disabled-label", "dup-label"):
            world.panes[selector] = world.panes["lab"]
            world.agents[selector] = world.agents["lab"]
        for selector in ("unknown-label", "disabled-label", "dup-label"):
            with self.subTest(selector=selector):
                world.calls.clear()
                world.prompts.clear()
                rc, out, err = self.run_say(
                    world, ["say", REMOTE_PANE, "trusted note",
                            "--machine", selector, "--strict", "--json"])
                self.assertEqual(rc, 8, (out, err))
                self.assertEqual(self.prompt_calls(world), [])

    def test_non_coordinator_status_hides_binding_but_reports_sayable(self):
        world = self.add_local_handler(self.world())
        rc, out, err = self.h.status(
            world, REMOTE_PANE, caller="w1:p1",
            extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        coordinator = self.h.json_payload(out, err)
        self.assertEqual(coordinator.get("binding"), "active")
        self.assertIs(coordinator["communication"].get("can_say"), True)
        self.assertEqual(coordinator["communication"].get("say_reason"),
                         "ready")

        rc, out, err = self.h.status(
            world, REMOTE_PANE, caller="w1:p3",
            extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        data = self.h.json_payload(out, err)
        self.assertNotIn("binding", data)
        self.assertNotIn("binding_hint", data)
        self.assertEqual(data.get("caller_binding"), "active")
        comm = data["communication"]
        self.assertEqual(set(comm), DD.COMM_KEYS)
        self.assertIn(comm.get("say_reason"), DD.REASON_CODES)
        self.assertIn(comm.get("ask_reason"), DD.REASON_CODES)
        self.assertIs(comm.get("can_say"), True)
        self.assertEqual(comm.get("say_reason"), "ready")
        self.assertEqual(data["task_pull"]["state"], "not_configured")

        world.calls.clear()
        world.prompts.clear()
        rc, out, err = self.run_say(
            world, ["say", REMOTE_PANE, "handler note",
                    "--machine", "lab", "--strict", "--json"],
            caller="w1:p3")
        self.assertEqual(rc, 0, (out, err))
        prompts = self.prompt_calls(world)
        self.assertEqual(len(prompts), 1, prompts)
        self.assertEqual(prompts[0][0], "lab")

    def test_true_target_unbound_still_reports_target_unbound(self):
        world = self.add_local_handler(self.world())
        ledger = ledger_module()
        table = ledger.load_trust_bindings()
        del table["bindings"]["machine:lab|" + REMOTE_PANE]
        ledger.write_trust_bindings(table)
        rc, out, err = self.h.status(
            world, REMOTE_PANE, caller="w1:p3",
            extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        data = self.h.json_payload(out, err)
        self.assertNotIn("binding", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_say"), False)
        self.assertEqual(comm.get("say_reason"), "target_unbound")
        self.assertEqual(comm.get("ask_reason"), "target_unbound")
        self.assertEqual(comm.get("repair_side"), "target")

    def test_status_binding_probe_failure_reports_unverified(self):
        world = self.add_local_handler(self.world())
        with mock.patch.object(hao, "_status_binding_fields",
                               side_effect=RuntimeError("probe failed")):
            rc, out, err = self.h.status(
                world, REMOTE_PANE, caller="w1:p3",
                extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        data = self.h.json_payload(out, err)
        self.assertNotIn("binding", data)
        self.assertNotIn("binding_hint", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_say"), False)
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("say_reason"), "unverified")
        self.assertEqual(comm.get("ask_reason"), "unverified")
        self.assertEqual(comm.get("repair_side"), "target")
        self.assertEqual(comm.get("evidence"), "unverified")


if __name__ == "__main__":
    unittest.main()
