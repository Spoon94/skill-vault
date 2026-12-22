"""Route-level verification of session-bound trust (ask/release/wait/done)."""

import json
import os
import shutil
import sys
import unittest
from unittest import mock

import test_boundary_routing as routing

hao = routing.hao
BoundaryCase = routing.BoundaryCase
World = routing.World

TASK_FIELDS = [
    ("scope", "checkout"),
    ("goal", "Add nil-guard when parsing optional billing profile in "
     "checkout handler."),
    ("target_files", "src/checkout/profile.py,tests/test_profile.py"),
    ("constraints", "Keep public response schema unchanged;Cover null "
     "profile with synthetic unit test"),
    ("fixture", "SYNTHETIC: {account: 'acct_demo', tier: 'standard', "
     "profile: null}"),
]


def ledger_module():
    return hao._load_module("hao_ledger", "ledger.py")


class RoutesCase(BoundaryCase):
    def reset_state(self):
        shutil.rmtree(self.state, ignore_errors=True)
        parent = os.path.dirname(self.state)
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)

    def coord_env(self, **extra):
        env = {"HERDR_PANE_ID": "w1:p1"}
        env.update(extra)
        return env

    def egress_state(self):
        path = os.path.join(self.state, ".boundary-egress")
        if not os.path.exists(path):
            return {}
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def trusted_pair(self, seed=True):
        world = World(
            seed_fixture=seed,
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={"w1:p2": 112})
        world.seed_fixture = False
        return world

    def low_target_world(self, seed=True):
        world = World(
            seed_fixture=seed,
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "birch",
                 "agent_status": "idle"},
            ],
            widths={"w1:p2": 112})
        world.seed_fixture = False
        return world

    def dispatch_argv(self, *extra):
        return ["ask", "w1:p2", "--classification", "sensitive",
                "--intent", "inspect_failure",
                "--ref", "ref://local-readonly/demo-batch-07",
                *extra, "--json"]

    def card_argv(self, *extra):
        argv = ["ask", "birch", "--classification", "ordinary",
                "--card", "task"]
        for key, value in TASK_FIELDS:
            argv += ["-f", f"{key}={value}"]
        return argv + list(extra) + ["--json"]

    def change_session(self, world, pane, value="sess-LEAK-changed"):
        agent = world.agent(pane)
        agent["agent_session"] = dict(agent["agent_session"],
                                      value=value)

    def binding_table(self):
        return ledger_module().load_trust_bindings()

    def edit_bindings(self, fn):
        table = self.binding_table()
        fn(table)
        ledger_module().write_trust_bindings(table)

    def run_with_gate(self, world, argv, side_effect, env=None,
                      stdin_tty=None):
        with mock.patch.object(hao, "_trust_gate",
                               mock.Mock(side_effect=side_effect)):
            return self.run_world(world, argv, env=env,
                                  stdin_tty=stdin_tty)

    def prompt_count(self, world):
        return len(world.prompt_calls())

    def assert_no_artifacts(self, world):
        self.assertEqual(self.prompt_count(world), 0)
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})


class TestCallerAuthorityRoutes(RoutesCase):
    def test_changed_caller_blocks_sensitive_release_and_card(self):
        cases = (
            ("sensitive", "trusted_pair", lambda w: self.dispatch_argv()),
            ("release", "low_target",
             lambda w: ["release", "formatcheck", "ready"]),
            ("card", "low_target", lambda w: self.card_argv()),
        )
        for label, world_name, argv_fn in cases:
            with self.subTest(cmd=label):
                self.reset_state()
                world = (self.trusted_pair() if world_name == "trusted_pair"
                         else self.low_target_world())
                self.change_session(world, "w1:p1")
                rc, out, err = self.run_world(
                    world, argv_fn(world), env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assert_no_artifacts(world)
                self.assertNotIn("sess-LEAK", out + err)

    def test_unbound_and_corrupt_caller_blocked(self):
        for case in ("unbound", "corrupt"):
            with self.subTest(case=case):
                self.reset_state()
                if case == "unbound":
                    world = World(
                        seed_fixture=False,
                        local_panes=[
                            {"pane_id": "w1:p1",
                             "label": "hao-cedar-techlead-#trusted",
                             "agent": "agent", "cwd": "repo"},
                            {"pane_id": "w1:p2",
                             "label": "hao-raven-analyst-#trusted",
                             "agent": "agent", "cwd": "repo"}],
                        local_agents=[
                            {"pane_id": "w1:p1", "name": "cedar",
                             "agent_status": "idle"},
                            {"pane_id": "w1:p2", "name": "raven",
                             "agent_status": "idle"}],
                        widths={"w1:p2": 112})
                    routing._ensure_fixture_identities(world)
                else:
                    world = self.trusted_pair()
                    path = os.path.join(self.state, ".trust-bindings")
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write("{corrupt")
                    os.chmod(path, 0o600)
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assert_no_artifacts(world)

    def test_restore_original_session_recovers_authority(self):
        world = self.trusted_pair()
        original = dict(world.agent("w1:p1")["agent_session"])
        self.change_session(world, "w1:p1")
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assert_no_artifacts(world)
        world.agent("w1:p1")["agent_session"] = dict(original)
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertTrue(data["token"].startswith("hao-"))
        self.assertEqual(self.prompt_count(world), 1)


class TestTargetAuthorityRoutes(RoutesCase):
    def test_changed_or_unbound_target_blocks_sensitive_dispatch(self):
        for caller in ("trusted", "human"):
            for target_state in ("changed", "unbound"):
                with self.subTest(caller=caller, target=target_state):
                    self.reset_state()
                    world = self.trusted_pair()
                    if target_state == "changed":
                        self.change_session(world, "w1:p2")
                    else:
                        def drop(table):
                            table["bindings"].pop("local|w1:p2")
                        self.edit_bindings(drop)
                    env = (self.coord_env() if caller == "trusted"
                           else {"HERDR_PANE_ID": None})
                    argv = self.dispatch_argv()
                    if caller == "human":
                        argv = ["ask", "w1:p2", "--classification",
                                "sensitive", "--as-human", "--wait",
                                "--intent", "inspect_failure",
                                "--ref",
                                "ref://local-readonly/demo-batch-07",
                                "--json"]
                    rc, out, err = self.run_world(
                        world, argv, env=env, stdin_tty=(caller == "human"))
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_BINDING")
                    self.assert_no_artifacts(world)
                    self.assertNotIn("sess-LEAK", out + err)

    def test_card_stdin_rechecks_caller_binding_before_reserve(self):
        world = self.low_target_world()
        mutated = {"done": False}

        class SwappingStdin(object):
            def read(self, *args, **kwargs):
                if not mutated["done"]:
                    mutated["done"] = True
                    self_outer.change_session(world, "w1:p1",
                                              value="sess-LEAK-stdin")
                return "\n".join(
                    f"{key}: {value}" for key, value in TASK_FIELDS) + "\n"

        self_outer = self
        stdin = SwappingStdin()
        with mock.patch.object(sys, "stdin", stdin):
            rc, out, err = self.run_world(
                world,
                ["ask", "birch", "--classification", "ordinary",
                 "--card", "task", "--card-stdin", "--json"],
                env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assert_no_artifacts(world)
        self.assertNotIn("sess-LEAK", out + err)

    def test_wait_target_change_during_read_rejects_before_body(self):
        world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        token, sid = data["token"], data["shortid"]
        token_hex = token[4:]
        body = "SECRET-BODY-MUST-NOT-LEAK"
        mutated = {"done": False}

        def read_fn(w, machine, pane, lines, source):
            if not mutated["done"]:
                mutated["done"] = True
                self.change_session(w, "w1:p2")
            return routing.frame_text(sid, token_hex, body=body)

        world.read_fn = read_fn
        rc, out, err = self.run_world(
            world,
            ["wait", "w1:p2", "--token", token, "--timeout", "2",
             "--json"], env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_TRUST_BINDING")
        self.assertNotIn(body, out + err)


class TestTaskGrantGenerations(RoutesCase):
    def dispatch_record(self, world):
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        sid = data["shortid"]
        rec = ledger_module().Ledger().get(sid)
        return data, rec

    def frame_read_fn(self, data, body="alpha\nbeta"):
        sid = data["shortid"]
        token_hex = data["token"][4:]
        return lambda w, m, p, l, s: routing.frame_text(
            sid, token_hex, body=body)

    def test_dispatch_stores_both_grant_ids_without_identity_values(self):
        world = self.trusted_pair()
        table = self.binding_table()
        caller_grant = table["bindings"]["local|w1:p1"]["grant_id"]
        target_grant = table["bindings"]["local|w1:p2"]["grant_id"]
        data, rec = self.dispatch_record(world)
        self.assertEqual(rec["caller_grant_id"], caller_grant)
        self.assertEqual(rec["target_grant_id"], target_grant)
        dumped = json.dumps(rec)
        for raw in ("sess-w1_p1", "sess-w1_p2", "term-w1_p1",
                    "term-w1_p2"):
            self.assertNotIn(raw, dumped)
        self.assertEqual(rec["status"], "running")
        world.read_fn = self.frame_read_fn(data)
        rc, out, err = self.run_world(
            world,
            ["wait", "w1:p2", "--token", data["token"], "--timeout", "2",
             "--json"], env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        payload = json.loads(out.strip())
        self.assertEqual(payload["status"], "done")
        self.assertEqual(payload["tail"], "alpha\nbeta")

    def test_wait_rejects_changed_caller_or_target_grant_generation(self):
        with self.subTest(case="caller_changed_session"):
            world = self.trusted_pair()
            data, _rec = self.dispatch_record(world)
            world.read_fn = self.frame_read_fn(data, "NO-LEAK")
            self.change_session(world, "w1:p1")
            rc, out, err = self.run_world(
                world,
                ["wait", "w1:p2", "--token", data["token"],
                 "--timeout", "2", "--json"], env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertNotIn("NO-LEAK", out + err)
        with self.subTest(case="new_caller_grant_id"):
            self.reset_state()
            world = self.trusted_pair()
            data, _rec = self.dispatch_record(world)
            world.read_fn = self.frame_read_fn(data, "NO-LEAK")

            def new_grant(table):
                table["bindings"]["local|w1:p1"]["grant_id"] = "b" * 32

            self.edit_bindings(new_grant)
            rc, out, err = self.run_world(
                world,
                ["wait", "w1:p2", "--token", data["token"],
                 "--timeout", "2", "--json"], env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertNotIn("NO-LEAK", out + err)
        with self.subTest(case="new_target_grant_id"):
            self.reset_state()
            world = self.trusted_pair()
            data, _rec = self.dispatch_record(world)
            world.read_fn = self.frame_read_fn(data, "NO-LEAK")

            def new_target(table):
                table["bindings"]["local|w1:p2"]["grant_id"] = "c" * 32

            self.edit_bindings(new_target)
            rc, out, err = self.run_world(
                world,
                ["wait", "w1:p2", "--token", data["token"],
                 "--timeout", "2", "--json"], env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn("NO-LEAK", out + err)
        with self.subTest(case="legacy_record_without_grant_ids"):
            self.reset_state()
            world = self.trusted_pair()
            data, _rec = self.dispatch_record(world)
            world.read_fn = self.frame_read_fn(data, "NO-LEAK")
            path = os.path.join(self.state, data["shortid"] + ".json")
            with open(path, encoding="utf-8") as fh:
                rec = json.load(fh)
            rec.pop("caller_grant_id", None)
            rec.pop("target_grant_id", None)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(rec, fh)
            os.chmod(path, 0o600)
            rc, out, err = self.run_world(
                world,
                ["wait", "w1:p2", "--token", data["token"],
                 "--timeout", "2", "--json"], env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn("NO-LEAK", out + err)

    def test_protected_done_rejects_changed_handler_session(self):
        world = self.trusted_pair()
        data, _rec = self.dispatch_record(world)
        self.change_session(world, "w1:p2")
        rc, out, err = self.run_world(
            world, ["done", data["token"], "--json"],
            env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_done(out, err)["error_code"],
                         "E_TRUST_AUTHORITY")
        rec = ledger_module().Ledger().get(data["shortid"])
        self.assertEqual(rec["status"], "running")


class TestManagementRoutes(RoutesCase):
    def test_protected_management_requires_active_coordinator(self):
        world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        sid = data["shortid"]
        self.change_session(world, "w1:p1")
        for argv in (["cancel", sid, "--json"],
                     ["abort", sid, "--json"],
                     ["stop", "w1:p2", "--json"]):
            with self.subTest(argv=argv[:1]):
                before_keys = len(world.calls_for(["agent", "send-keys"]))
                rc, out, err = self.run_world(
                    world, argv, env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assertEqual(
                    len(world.calls_for(["agent", "send-keys"])),
                    before_keys)
        rec = ledger_module().Ledger().get(sid)
        self.assertEqual(rec["status"], "running")
        # humans can still manage protected tasks
        rc, out, err = self.run_world(
            world, ["cancel", sid, "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        rec = ledger_module().Ledger().get(sid)
        self.assertEqual(rec["status"], "cancelled")
        rc, out, err = self.run_world(
            world, ["stop", "w1:p2", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))


class TestOrdinaryAndRemoteRoutes(RoutesCase):
    def test_ordinary_commands_do_not_read_bindings(self):
        world = World(
            seed_fixture=False,
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "alder",
                 "agent_status": "idle"},
            ],
            widths={"w1:p2": 112})
        routing._ensure_fixture_identities(world)
        led = ledger_module()
        with mock.patch.object(led, "load_trust_bindings",
                               side_effect=AssertionError("no read")), \
                mock.patch.object(led, "write_trust_bindings",
                                  side_effect=AssertionError("no write")):
            rc, out, err = self.run_world(
                world, ["ask", "w1:p2", "hello", "--mode", "sentinel",
                        "--json"], env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 0, (out, err))
            rc, out, err = self.run_world(
                world, ["say", "w1:p2", "hello", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 0, (out, err))

    def _alias_world(self, marked=False, both_trusted=True):
        label = "hao-raven-analyst-#trusted" if marked else "hao-alder-developer"
        name = "raven" if marked else "alder"
        profiles = [{"id": "m1", "label": "lab", "enabled": True},
                    {"id": "m2", "label": "other", "enabled": True}]
        world = World(seed_fixture=False, profiles=profiles,
                      local_panes=[], local_agents=[],
                      widths={("m1", "w2:p9"): 112,
                              ("m2", "w2:p9"): 112})
        for mid in ("m1", "m2"):
            world.panes[mid] = [
                {"pane_id": "w2:p9", "label": label, "agent": "agent",
                 "cwd": "repo"}]
            world.agents[mid] = [
                {"pane_id": "w2:p9", "name": name, "agent_status": "idle"}]
        routing._ensure_fixture_identities(world)
        if marked and both_trusted:
            world.seed_fixture = True
            routing._seed_fixture_bindings(world)
        world.seed_fixture = False

        def resolve_alias(world_obj, selector):
            if selector in (None, "m1", "m2"):
                return selector
            for p in world_obj.profiles:
                if p.get("enabled") and p.get("label") == selector:
                    return p.get("id")
            return selector

        orig = world.fake

        def alias_fake(args, machine=None):
            resolved = resolve_alias(world, machine)
            return orig(args, resolved)

        world.fake = alias_fake
        return world

    def test_alias_drift_revoke_keeps_key_and_marker_on_same_machine(self):
        world = self._alias_world(marked=True)
        self.assertEqual(sorted(self.binding_table()["bindings"]),
                         ["machine:m1|w2:p9", "machine:m2|w2:p9"])

        def drift(*_a, **_k):
            world.profiles[0]["label"] = "moved"
            world.profiles[1]["label"] = "lab"
            return None

        rc, out, err = self.run_with_gate(
            world,
            ["name", "w2:p9", "raven", "--role", "analyst",
             "--untrusted", "--machine", "lab", "--json"], drift)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(world.pane("w2:p9", "m1")["label"],
                         "hao-raven-analyst")
        self.assertEqual(world.pane("w2:p9", "m2")["label"],
                         "hao-raven-analyst-#trusted")
        self.assertEqual(sorted(self.binding_table()["bindings"]),
                         ["machine:m2|w2:p9"])

    def test_same_number_two_machines_restore_is_consistent(self):
        world = self._alias_world(marked=True)
        rc, out, err = self.run_world(
            world,
            ["restore", "w2", "--machine", "lab", "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(world.pane("w2:p9", "m1")["label"],
                         "hao-raven-analyst")
        self.assertEqual(world.pane("w2:p9", "m2")["label"],
                         "hao-raven-analyst-#trusted")
        self.assertEqual(sorted(self.binding_table()["bindings"]),
                         ["machine:m2|w2:p9"])

    def test_restore_alias_drift_before_write_stays_consistent(self):
        world = self._alias_world(marked=True)
        orig = world.fake
        swapped = {"done": False}

        def drifting(args, machine=None):
            result = orig(args, machine)
            if (not swapped["done"] and machine is not None
                    and list(args)[:2] == ["pane", "list"]):
                swapped["done"] = True
                world.profiles[0]["label"] = "moved"
                world.profiles[1]["label"] = "lab"
            return result

        world.fake = drifting
        rc, out, err = self.run_world(
            world,
            ["restore", "w2", "--machine", "lab", "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        m1_label = world.pane("w2:p9", "m1")["label"]
        m2_label = world.pane("w2:p9", "m2")["label"]
        keys = sorted(self.binding_table()["bindings"])
        if m1_label == "hao-raven-analyst":
            self.assertEqual(m2_label, "hao-raven-analyst-#trusted")
            self.assertEqual(keys, ["machine:m2|w2:p9"])
        else:
            self.assertEqual(m2_label, "hao-raven-analyst")
            self.assertEqual(m1_label, "hao-raven-analyst-#trusted")
            self.assertEqual(keys, ["machine:m1|w2:p9"])

    def test_remote_restore_without_marked_panes_skips_machine_list(self):
        for extra in ((), ("--dry-run",)):
            with self.subTest(extra=extra):
                self.reset_state()
                world = self._alias_world(marked=False)
                rc, out, err = self.run_world(
                    world,
                    ["restore", "w2", "--machine", "display",
                     *extra, "--json"],
                    env={"HAO_EGRESS_CONFIG": None,
                         "HERDR_PANE_ID": None})
                self.assertEqual(rc, 0, (out, err))
                self.assertFalse(any(
                    list(a[:3]) == ["machine", "list", "--json"]
                    for _m, a in world.calls))

    def test_ordinary_remote_say_has_no_machine_list(self):
        world = self._alias_world(marked=False)
        rc, out, err = self.run_world(
            world,
            ["say", "w2:p9", "hello", "--machine", "display", "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(any(
            list(a[:3]) == ["machine", "list", "--json"]
            for _m, a in world.calls))


if __name__ == "__main__":
    unittest.main()
