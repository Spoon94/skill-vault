"""Route-level verification of session-bound trust (ask/release/wait/done)."""

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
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
        shutil.rmtree(self.trust_root, ignore_errors=True)

    def trust_dir(self):
        return os.path.join(self.trust_root, "local")

    def binding_path(self):
        return os.path.join(self.trust_dir(), ".trust-bindings")

    def coord_env(self, **extra):
        env = {"HERDR_PANE_ID": "w1:p1"}
        env.update(extra)
        return env

    def egress_state(self):
        path = os.path.join(self.trust_dir(), ".boundary-egress")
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
        for obj in (world.agent(pane), world.pane(pane)):
            if isinstance(obj, dict) and isinstance(
                    obj.get("agent_session"), dict):
                obj["agent_session"] = dict(obj["agent_session"],
                                            value=value)

    def change_session_both(self, world, pane, value="sess-LEAK-changed"):
        self.change_session(world, pane, value)

    def suspend_session(self, world, pane):
        for obj in (world.agent(pane), world.pane(pane)):
            if isinstance(obj, dict) and "agent_session" in obj:
                obj["agent_session"] = None

    def restore_session(self, world, pane, session):
        for obj in (world.agent(pane), world.pane(pane)):
            if isinstance(obj, dict) and "agent_session" in obj:
                obj["agent_session"] = dict(session)

    def regrant_binding(self, world, pane, value=None, grant_id=None,
                        machine=None):
        if value is not None:
            self.change_session_both(world, pane, value)
        key = ("local" if machine is None else "machine:" + machine) + \
            "|" + pane

        def mutate(table):
            rec = table["bindings"][key]
            if grant_id is not None:
                rec["grant_id"] = grant_id
            if value is not None:
                rec["session"]["value"] = hashlib.sha256((
                    table["salt"] + "\0" + "hao-trust-binding\0" + "v1" +
                    "\0" + key + "\0" + "session.value.id" + "\0" +
                    value).encode("utf-8")).hexdigest()

        self.edit_bindings(mutate)

    @contextlib.contextmanager
    def held_boundary_lock(self, world, trigger, mutate):
        """Hold the ledger lock while mutate() runs at a chosen call point."""
        os.makedirs(self.trust_dir(), mode=0o700, exist_ok=True)
        os.chmod(self.trust_dir(), 0o700)
        lock_path = os.path.join(self.trust_dir(), ".boundary.lock")
        lf = open(lock_path, "a+")
        os.chmod(lock_path, 0o600)
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        reached = threading.Event()
        skip = threading.Event()
        mutated = threading.Event()
        errors = []
        orig = world.fake
        fired = {"done": False}

        def holder():
            try:
                if not reached.wait(10):
                    errors.append("trigger timeout")
                    return
                if skip.is_set():
                    return
                mutate()
            except BaseException as exc:
                errors.append(exc)
            finally:
                mutated.set()
                if not skip.is_set():
                    time.sleep(0.15)
                try:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass

        def fake(args, machine=None):
            res = orig(args, machine)
            if not fired["done"] and trigger(list(args), machine):
                fired["done"] = True
                reached.set()
                if not mutated.wait(10):
                    raise AssertionError("lock mutation timeout")
            return res

        world.fake = fake
        thread = threading.Thread(target=holder, daemon=True)
        thread.start()
        try:
            yield fired
        finally:
            if not fired["done"]:
                skip.set()
            reached.set()
            mutated.set()
            thread.join(10)
            try:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                lf.close()
            except OSError:
                pass
            world.fake = orig
            if errors:
                exc = errors[0]
                if isinstance(exc, BaseException):
                    raise exc
                raise AssertionError(exc)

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
                self.assertIn("the calling session is not the one trust was "
                              "granted to; revoke and grant again", err)
                self.assertNotIn("trust binding record cannot be read", err)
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
                    path = self.binding_path()
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write("{corrupt")
                    os.chmod(path, 0o600)
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                if case == "unbound":
                    self.assertIn("carries a trust marker without a recorded "
                                  "session binding", err)
                else:
                    self.assertIn("trust binding record cannot be read", err)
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
        self.assertIn("the calling session is not the one trust was granted "
                      "to; revoke and grant again", err)
        self.assertNotIn("trust binding record cannot be read", err)
        self.assert_no_artifacts(world)
        self.restore_session(world, "w1:p1", original)
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertTrue(data["token"].startswith("hao-"))
        self.assertEqual(self.prompt_count(world), 1)

    def test_suspended_caller_rejected_then_restored(self):
        world = self.trusted_pair()
        original = dict(world.agent("w1:p1")["agent_session"])
        self.suspend_session(world, "w1:p1")
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("the native session of this trusted pane is not "
                      "visible right now; retry when it is restored", err)
        self.assertNotIn("trust binding record cannot be read", err)
        self.assert_no_artifacts(world)
        self.restore_session(world, "w1:p1", original)
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.prompt_count(world), 1)

    def test_conflicting_session_sides_reject_as_invalid(self):
        world = self.trusted_pair()
        agent = world.agent("w1:p1")
        agent["agent_session"] = dict(agent["agent_session"],
                                      value="sess-LEAK-conflict")
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("trust binding record cannot be read", err)
        self.assertNotIn("not the one trust was granted to", err)
        self.assert_no_artifacts(world)
        self.assertNotIn("sess-LEAK", out + err)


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
                    self.assertNotIn("trust binding record cannot be read",
                                     err)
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
        self.assertIn("the calling session is not the one trust was granted "
                      "to; revoke and grant again", err)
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
        self.assertNotIn("trust binding record cannot be read", err)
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
        self.assertIn("the calling session is not the one trust was granted "
                      "to; revoke and grant again", err)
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
                self.assertIn("the calling session is not the one trust was "
                              "granted to; revoke and grant again", err)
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
        # Human callers (no HERDR_PANE_ID) never read or write the binding table
        with mock.patch.object(led, "load_trust_bindings",
                               side_effect=AssertionError("no read")), \
                mock.patch.object(led, "write_trust_bindings",
                                  side_effect=AssertionError("no write")):
            rc, out, err = self.run_world(
                world, ["ask", "w1:p2", "hello", "--mode", "sentinel",
                        "--json"], env={"HERDR_PANE_ID": None})
            self.assertEqual(rc, 0, (out, err))
            rc, out, err = self.run_world(
                world, ["say", "w1:p2", "hello", "--json"],
                env={"HERDR_PANE_ID": None})
            self.assertEqual(rc, 0, (out, err))
            rc, out, err = self.run_world(
                world, ["name", "w1:p2", "cedar", "--json"],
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


class TestFinalRecheckRegressions(RoutesCase):
    def test_final_target_response_errors_reject_zero_dispatch(self):
        for case in ("wrong_pane", "wrong_workspace", "renamed_exited"):
            with self.subTest(case=case):
                self.reset_state()
                world = self.trusted_pair()
                orig = world.fake
                seen = {"n": 0}

                def fake(args, machine=None, _orig=orig, _case=case,
                         _seen=seen):
                    call = list(args)
                    if (call[:2] == ["agent", "get"]
                            and call[2] == "w1:p2"):
                        _seen["n"] += 1
                        if _seen["n"] >= 3:
                            if _case == "wrong_pane":
                                agent = dict(world.agent("w1:p2"))
                                agent["pane_id"] = "w9:p9"
                                return 0, json.dumps(
                                    {"result": {"agent": agent}}), ""
                            rc, out, err = _orig(args, machine)
                            data = json.loads(out)
                            agent = data["result"]["agent"]
                            if _case == "wrong_workspace":
                                agent["workspace_id"] = "w9"
                            else:
                                agent["name"] = "cedar"
                                agent["agent_status"] = "exited"
                            return rc, json.dumps(data), err
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assert_no_artifacts(world)

    def test_final_caller_response_errors_reject_zero_dispatch(self):
        for case in ("wrong_pane", "renamed_exited"):
            with self.subTest(case=case):
                self.reset_state()
                world = self.trusted_pair()
                orig = world.fake
                seen = {"n": 0}

                def fake(args, machine=None, _orig=orig, _case=case,
                         _seen=seen):
                    call = list(args)
                    if (call[:2] == ["agent", "get"]
                            and call[2] == "w1:p1"):
                        _seen["n"] += 1
                        if _seen["n"] >= 2:
                            if _case == "wrong_pane":
                                agent = dict(world.agent("w1:p1"))
                                agent["pane_id"] = "w9:p9"
                                return 0, json.dumps(
                                    {"result": {"agent": agent}}), ""
                            rc, out, err = _orig(args, machine)
                            data = json.loads(out)
                            data["result"]["agent"]["name"] = "clover"
                            data["result"]["agent"]["agent_status"] = "exited"
                            return rc, json.dumps(data), err
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assert_no_artifacts(world)


class TestTargetReadErrorRedaction(RoutesCase):
    def test_dispatch_target_read_failure_uses_fixed_text(self):
        secret = "term-LEAK-secret sess-LEAK-secret /var/LEAK/path"
        for raw, expected_rc in (
                (f"backend dump {secret}", 8),
                ('{"error":{"code":"timeout","message":"%s"}}' % secret, 4)):
            with self.subTest(raw=raw[:16]):
                self.reset_state()
                world = self.trusted_pair()
                orig = world.fake
                seen = {"n": 0}

                def fake(args, machine=None, _orig=orig, _raw=raw,
                         _seen=seen):
                    call = list(args)
                    if (call[:2] == ["agent", "get"]
                            and call[2] == "w1:p2"):
                        _seen["n"] += 1
                        if _seen["n"] >= 3:
                            return 1, "", _raw
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, expected_rc, (out, err))
                self.assertIn("herdr trust read failed", out + err)
                self.assertNotIn("LEAK", out + err)
                self.assert_no_artifacts(world)

    def test_wait_target_read_failure_uses_fixed_text(self):
        secret = "term-LEAK-secret sess-LEAK-secret /var/LEAK/path"
        for raw, expected_rc in (
                (f"backend dump {secret}", 8),
                ('{"error":{"code":"timeout","message":"%s"}}' % secret, 4)):
            with self.subTest(raw=raw[:16]):
                self.reset_state()
                world = self.trusted_pair()
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                orig = world.fake

                def fake(args, machine=None, _orig=orig, _raw=raw):
                    call = list(args)
                    if (call[:2] == ["pane", "get"]
                            and call[2] == "w1:p2"):
                        return 1, "", _raw
                    if (call[:2] == ["agent", "get"]
                            and call[2] == "w1:p2"):
                        return 1, "", _raw
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world,
                    ["wait", "w1:p2", "--token", data["token"],
                     "--timeout", "2", "--json"], env=self.coord_env())
                self.assertEqual(rc, expected_rc, (out, err))
                self.assertIn("herdr trust read failed", out + err)
                self.assertNotIn("LEAK", out + err)


class TestCardAndReleaseGenerations(RoutesCase):
    def test_card_stdin_regrant_generation_rejected(self):
        world = self.low_target_world()
        mutated = {"done": False}

        class RegrantingStdin(object):
            def read(self, *args, **kwargs):
                if not mutated["done"]:
                    mutated["done"] = True
                    self_outer.regrant_binding(
                        world, "w1:p1", value="sess-LEAK-regrant",
                        grant_id="b" * 32)
                return "\n".join(
                    f"{key}: {value}" for key, value in TASK_FIELDS) + "\n"

        self_outer = self
        with mock.patch.object(sys, "stdin", RegrantingStdin()):
            rc, out, err = self.run_world(
                world,
                ["ask", "birch", "--classification", "ordinary",
                 "--card", "task", "--card-stdin", "--json"],
                env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("not the one trust was granted to", err)
        self.assert_no_artifacts(world)
        self.assertNotIn("sess-LEAK", out + err)

    def test_lock_wait_revocation_and_target_change_rejected(self):
        with self.subTest(case="card_caller_revoked"):
            self.reset_state()
            world = self.low_target_world()

            def trigger(args, machine):
                return (args[:2] == ["agent", "get"]
                        and args[2] == "w1:p2")

            def mutate():
                table = self.binding_table()
                del table["bindings"]["local|w1:p1"]
                ledger_module().write_trust_bindings(table)

            with self.held_boundary_lock(world, trigger, mutate):
                rc, out, err = self.run_world(
                    world, self.card_argv(), env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assert_no_artifacts(world)
        with self.subTest(case="release_caller_revoked"):
            self.reset_state()
            world = self.low_target_world()

            def trigger(args, machine):
                return (args[:2] == ["pane", "get"]
                        and args[2] == "w1:p2")

            def mutate():
                table = self.binding_table()
                del table["bindings"]["local|w1:p1"]
                ledger_module().write_trust_bindings(table)

            with self.held_boundary_lock(world, trigger, mutate):
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready", "--json"],
                    env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assert_no_artifacts(world)
        with self.subTest(case="sensitive_caller_revoked"):
            self.reset_state()
            world = self.trusted_pair()
            seen = {"n": 0}

            def trigger(args, machine):
                if (args[:2] == ["agent", "get"]
                        and args[2] == "w1:p2"):
                    seen["n"] += 1
                    return seen["n"] == 2
                return False

            def mutate():
                table = self.binding_table()
                del table["bindings"]["local|w1:p1"]
                ledger_module().write_trust_bindings(table)

            with self.held_boundary_lock(world, trigger, mutate):
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assert_no_artifacts(world)
        with self.subTest(case="sensitive_target_session_changed"):
            self.reset_state()
            world = self.trusted_pair()
            seen = {"n": 0}

            def trigger(args, machine):
                if (args[:2] == ["agent", "get"]
                        and args[2] == "w1:p2"):
                    seen["n"] += 1
                    return seen["n"] == 2
                return False

            def mutate():
                self.change_session_both(world, "w1:p2")

            with self.held_boundary_lock(world, trigger, mutate):
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assert_no_artifacts(world)

    def test_release_entry_rejects_inactive_caller_before_probe(self):
        for case in ("changed", "unbound"):
            for probe in ("bad_ticket", "no_config"):
                with self.subTest(case=case, probe=probe):
                    self.reset_state()
                    if case == "changed":
                        world = self.low_target_world()
                        self.change_session_both(world, "w1:p1")
                    else:
                        world = self.low_target_world(seed=False)
                    argv = (["release", "bad_ticket", "--json"]
                            if probe == "bad_ticket"
                            else ["release", "formatcheck", "ready",
                                  "--json"])
                    env = self.coord_env()
                    if probe == "no_config":
                        env["HAO_EGRESS_CONFIG"] = None
                    rc, out, err = self.run_world(world, argv, env=env)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertEqual(
                        world.calls_for(["machine", "list"]), [])
                    self.assertEqual(world.calls_for(["pane", "list"]), [])
                    self.assert_no_artifacts(world)


class TestProtectedDoneGenerations(RoutesCase):
    def _dispatch(self):
        world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        return world, data

    def test_protected_done_rejects_new_grant_generation(self):
        with self.subTest(case="handler_token"):
            world, data = self._dispatch()
            self.regrant_binding(world, "w1:p2", grant_id="b" * 32)
            rc, out, err = self.run_world(
                world, ["done", data["token"], "--json"],
                env={"HERDR_PANE_ID": "w1:p2"})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_done(out, err)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn("HAO_DONE", out)
            rec = ledger_module().Ledger().get(data["shortid"])
            self.assertEqual(rec["status"], "running")
        with self.subTest(case="handler_auto_pick"):
            self.reset_state()
            world, data = self._dispatch()
            self.regrant_binding(world, "w1:p2", grant_id="b" * 32)
            rc, out, err = self.run_world(
                world, ["done", "--json"],
                env={"HERDR_PANE_ID": "w1:p2"})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_done(out, err)["error_code"],
                             "E_TRUST_BINDING")
            self.assertNotIn("HAO_DONE", out)
            rec = ledger_module().Ledger().get(data["shortid"])
            self.assertEqual(rec["status"], "running")
        with self.subTest(case="coordinator_token"):
            self.reset_state()
            world, data = self._dispatch()
            self.regrant_binding(world, "w1:p1", grant_id="c" * 32)
            rc, out, err = self.run_world(
                world, ["done", data["token"], "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_done(out, err)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertNotIn("HAO_DONE", out)
            rec = ledger_module().Ledger().get(data["shortid"])
            self.assertEqual(rec["status"], "running")
        with self.subTest(case="legacy_record_missing_grant_ids"):
            self.reset_state()
            world, data = self._dispatch()
            path = os.path.join(self.state, data["shortid"] + ".json")
            with open(path, encoding="utf-8") as fh:
                rec = json.load(fh)
            rec.pop("caller_grant_id", None)
            rec.pop("target_grant_id", None)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(rec, fh)
            os.chmod(path, 0o600)
            for env_pane, argv in (
                    ("w1:p2", ["done", data["token"], "--json"]),
                    ("w1:p2", ["done", "--json"])):
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": env_pane})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_done(out, err)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertNotIn("HAO_DONE", out)
                rec = ledger_module().Ledger().get(data["shortid"])
                self.assertEqual(rec["status"], "running")


class TestStopTrustHardening(RoutesCase):
    def test_stop_refuses_when_target_label_unreadable(self):
        for case in ("changed_coordinator", "active_coordinator"):
            with self.subTest(case=case):
                self.reset_state()
                world = self.trusted_pair()
                if case == "changed_coordinator":
                    self.change_session_both(world, "w1:p1")
                orig = world.fake

                def fake(args, machine=None, _orig=orig):
                    call = list(args)
                    if (call[:2] == ["pane", "get"]
                            and call[2] == "w1:p2"):
                        return 1, "", "pane read backend error term-LEAK"
                    if (call[:2] == ["agent", "get"]
                            and call[2] == "w1:p2"):
                        return 0, json.dumps({"result": {"agent": {
                            "pane_id": "w1:p2", "name": "raven",
                            "agent": "agent", "agent_status": "working"}}}), ""
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(
                    world.calls_for(["agent", "send-keys"]), [])
                self.assertNotIn("LEAK", out + err)

    def test_stop_waits_refuses_protected_cancel_after_marker_strip(self):
        world = self.trusted_pair()
        original = dict(world.agent("w1:p1")["agent_session"])
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        sid = data["shortid"]
        world.pane("w1:p2")["label"] = "hao-raven-analyst"
        self.change_session_both(world, "w1:p1")
        rc, out, err = self.run_world(
            world, ["stop", "w1:p2", "--waits", "--json"],
            env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        rec = ledger_module().Ledger().get(sid)
        self.assertEqual(rec["status"], "running")
        # an active coordinator still cancels the protected record
        world.agent("w1:p1")["agent_session"] = dict(original)
        world.pane("w1:p1")["agent_session"] = dict(original)
        rc, out, err = self.run_world(
            world, ["stop", "w1:p2", "--waits", "--json"],
            env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        rec = ledger_module().Ledger().get(sid)
        self.assertEqual(rec["status"], "cancelled")


class TestMachineResolutionOnce(RoutesCase):
    def test_ask_machine_id_is_resolved_once(self):
        profiles = [{"id": "m1", "label": "lab", "enabled": True},
                    {"id": "m2", "label": "lab2", "enabled": True}]
        world = World(seed_fixture=False, profiles=profiles,
                      local_panes=[
                          {"pane_id": "w1:p1",
                           "label": "hao-cedar-techlead-#trusted",
                           "agent": "agent", "cwd": "repo"}],
                      local_agents=[
                          {"pane_id": "w1:p1", "name": "cedar",
                           "agent_status": "idle"}],
                      widths={("m1", "w2:p9"): 112,
                              ("m2", "w2:p9"): 112})
        for mid in ("m1", "m2"):
            world.panes[mid] = [
                {"pane_id": "w2:p9",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"}]
            world.agents[mid] = [
                {"pane_id": "w2:p9", "name": "raven",
                 "agent_status": "idle"}]
        routing._ensure_fixture_identities(world)
        world.seed_fixture = True
        routing._seed_fixture_bindings(world)
        world.seed_fixture = False
        orig = world.fake
        mutated = {"done": False}

        def fake(args, machine=None, _orig=orig):
            res = _orig(args, machine)
            call = list(args)
            if (not mutated["done"] and machine == "m1"
                    and call[:2] == ["agent", "get"]
                    and call[2] == "w2:p9"):
                mutated["done"] = True
                world.profiles = [{"id": "m2", "label": "m1",
                                   "enabled": True}]
            return res

        world.fake = fake
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p9", "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/demo-batch-07",
             "--machine", "lab", "--json"],
            env=self.coord_env())
        self.assertEqual(rc, 8, (out, err))
        self.assertIn("herdr machine selector did not match one enabled "
                      "profile", out + err)
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        self.assertEqual(
            [c for c in world.calls if c[0] == "m2"], [])


class TestStatusBindingHiding(RoutesCase):
    def test_status_hides_for_inactive_binding_caller(self):
        world = World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p3", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "raven",
                 "agent_status": "idle"},
                {"pane_id": "w1:p3", "name": "birch",
                 "agent_status": "idle"}],
            widths={"w1:p2": 112})
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.change_session_both(world, "w1:p1")
        rc, out1, err1 = self.run_world(
            world, ["status", "w1:p2", "--json"], env=self.coord_env())
        self.assertEqual(rc, 0, (out1, err1))
        rc, out2, err2 = self.run_world(
            world, ["status", "w1:p2", "--json"],
            env={"HERDR_PANE_ID": "w1:p3"})
        self.assertEqual(rc, 0, (out2, err2))
        self.assertEqual(json.loads(out1.strip()), json.loads(out2.strip()))
        self.assertNotIn(data["shortid"], out1)
        self.assertNotIn("herdr pane read", out1)


class TestStopLabelThreeWay(RoutesCase):
    def _stop_world(self, pane_response):
        world = self.low_target_world()
        world.agent("w1:p2")["agent_status"] = "working"
        orig = world.fake

        def fake(args, machine=None, _orig=orig):
            call = list(args)
            if call[:2] == ["pane", "get"] and call[2] == "w1:p2":
                return pane_response
            return _orig(args, machine)

        world.fake = fake
        return world

    def test_stop_rejects_unreadable_or_malformed_label(self):
        cases = (
            ("read_failure", (1, "", "backend error term-LEAK")),
            ("invalid_json", (0, "not json", "")),
            ("label_non_string",
             (0, '{"result":{"pane":{"pane_id":"w1:p2","label":123}}}',
              "")),
        )
        for label, response in cases:
            with self.subTest(case=label):
                self.reset_state()
                world = self._stop_world(response)
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--json"],
                    env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(
                    world.calls_for(["agent", "send-keys"]), [])
                self.assertNotIn("LEAK", out + err)

    def test_stop_treats_missing_or_empty_label_as_unlabeled(self):
        cases = (
            ("empty_pane_object", (0, '{"result":{"pane":{}}}', "")),
            ("top_level_object", (0, "{}", "")),
            ("null_label",
             (0, '{"result":{"pane":{"pane_id":"w1:p2",'
                 '"label":null}}}', "")),
            ("empty_label",
             (0, '{"result":{"pane":{"pane_id":"w1:p2",'
                 '"label":""}}}', "")),
        )
        for label, response in cases:
            with self.subTest(case=label):
                self.reset_state()
                world = self._stop_world(response)
                with mock.patch.object(routing.hao, "_settled_status",
                                       return_value=("idle", True)):
                    rc, out, err = self.run_world(
                        world, ["stop", "w1:p2", "--json"],
                        env=self.coord_env())
                self.assertEqual(rc, 0, (out, err))
                keys = world.calls_for(["agent", "send-keys"])
                self.assertEqual(
                    [c[-1] for c in keys], ["esc", "ctrl+c"])

    def test_stop_rejects_error_envelope_and_non_object_result(self):
        cases = (
            ("error_envelope",
             (0, '{"error":{"code":"backend_error","message":"term-LEAK"}}',
              "")),
            ("result_false", (0, '{"result":false}', "")),
            ("result_string", (0, '{"result":"term-LEAK"}', "")),
        )
        for label, response in cases:
            with self.subTest(case=label):
                self.reset_state()
                world = self._stop_world(response)
                with mock.patch.object(routing.hao, "_settled_status",
                                       return_value=("idle", True)):
                    rc, out, err = self.run_world(
                        world, ["stop", "w1:p2", "--json"],
                        env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(
                    world.calls_for(["agent", "send-keys"]), [])
                self.assertNotIn("LEAK", out + err)

    def test_stop_rejects_null_result(self):
        self.reset_state()
        world = self._stop_world((0, '{"result":null}', ""))
        cancel = mock.Mock()
        with mock.patch.object(routing.hao, "_settled_status",
                               return_value=("idle", True)), \
                mock.patch.object(ledger_module().Ledger, "cancel", cancel):
            rc, out, err = self.run_world(
                world, ["stop", "w1:p2", "--json"],
                env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assertEqual(world.calls_for(["agent", "send-keys"]), [])
        cancel.assert_not_called()

    def test_stop_rejects_wrong_or_missing_target_coordinates(self):
        cases = (
            ("wrong_pane",
             (0, '{"result":{"pane":{"pane_id":"w9:p9",'
                 '"label":"hao-raven-analyst"}}}', "")),
            ("missing_pane",
             (0, '{"result":{"pane":{"label":"hao-raven-analyst"}}}', "")),
        )
        for label, response in cases:
            with self.subTest(case=label):
                self.reset_state()
                world = self._stop_world(response)
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--json"],
                    env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(
                    world.calls_for(["agent", "send-keys"]), [])


class TestStopWaitsCandidates(RoutesCase):
    def test_stop_waits_checks_all_candidates_before_cancelling(self):
        world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        protected_sid = data["shortid"]
        ledger_module().Ledger().write_running(
            "111111111111", target="w1:p2", status="running", created=1.0)
        world.pane("w1:p2")["label"] = "hao-raven-analyst"
        self.change_session_both(world, "w1:p1")
        rc, out, err = self.run_world(
            world, ["stop", "w1:p2", "--waits", "--json"],
            env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertEqual(
            ledger_module().Ledger().get("111111111111")["status"],
            "running")
        self.assertEqual(
            ledger_module().Ledger().get(protected_sid)["status"],
            "running")

    def _waits_world(self):
        world = self.trusted_pair()
        procs = [
            {"pid": 102, "ppid": 1, "pgid": 102, "elapsed_s": 9,
             "command": "claude"},
            {"pid": 200, "ppid": 102, "pgid": 200, "elapsed_s": 20,
             "command": "python3 hao wait w1:p2 --token aaaaaaaaaaaa"},
        ]
        classes = {
            "root": [], "shell": [], "other": [],
            "agent": {"pid": 102},
            "hao_wait": [dict(procs[1])],
        }
        return world, procs, classes

    def test_stop_waits_read_failure_aborts_before_actions(self):
        world, procs, classes = self._waits_world()
        terminate = mock.Mock()
        with mock.patch.object(routing.hao, "pane_processes",
                               return_value=procs), \
                mock.patch.object(routing.hao, "classify_processes",
                                  return_value=classes), \
                mock.patch.object(routing.hao, "_terminate_pids", terminate), \
                mock.patch.object(ledger_module().Ledger, "get",
                                  side_effect=OSError("ledger read failure")):
            rc, out, err = self.run_world(
                world, ["stop", "w1:p2", "--waits", "--json"],
                env=self.coord_env())
        self.assertNotEqual(rc, 0, (out, err))
        self.assertIn("protected ledger", out + err)
        terminate.assert_not_called()
        self.assertEqual(world.calls_for(["agent", "send-keys"]), [])

    def test_stop_waits_unreadable_candidate_aborts_before_actions(self):
        world, procs, classes = self._waits_world()
        world.agent("w1:p2")["agent_status"] = "working"
        led = ledger_module()
        ledger = led.Ledger()
        ledger.write_running("111111111111", target="w1:p2",
                             status="running", created=1.0)
        ledger.write_running("222222222222", target="w1:p2",
                             status="running", created=2.0,
                             protected=True)
        protected_path = os.path.join(self.state, "222222222222.json")
        real_open = open
        denied = []

        def guarded_open(file, *args, **kwargs):
            try:
                target = os.fspath(file)
            except TypeError:
                target = None
            if target == protected_path:
                denied.append(target)
                raise PermissionError("protected record unreadable")
            return real_open(file, *args, **kwargs)

        terminate = mock.Mock()
        with mock.patch.object(routing.hao, "pane_processes",
                               return_value=procs), \
                mock.patch.object(routing.hao, "classify_processes",
                                  return_value=classes), \
                mock.patch.object(routing.hao, "_terminate_pids", terminate), \
                mock.patch.object(routing.hao, "_settled_status",
                                  return_value=("idle", True)), \
                mock.patch("builtins.open", side_effect=guarded_open):
            rc, out, err = self.run_world(
                world, ["stop", "w1:p2", "--waits", "--json"],
                env=self.coord_env())
        self.assertEqual(rc, 8, (out, err))
        self.assertIn("protected ledger read failed", out + err)
        self.assertEqual(denied, [protected_path])
        self.assertEqual(ledger.get("111111111111")["status"], "running")
        self.assertEqual(ledger.get("222222222222")["status"], "running")
        terminate.assert_not_called()
        self.assertEqual(world.calls_for(["agent", "send-keys"]), [])

    def test_stop_waits_missing_record_is_not_a_read_failure(self):
        world, procs, classes = self._waits_world()
        terminate = mock.Mock()
        with mock.patch.object(routing.hao, "pane_processes",
                               return_value=procs), \
                mock.patch.object(routing.hao, "classify_processes",
                                  return_value=classes), \
                mock.patch.object(routing.hao, "_terminate_pids", terminate):
            rc, out, err = self.run_world(
                world, ["stop", "w1:p2", "--waits", "--json"],
                env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        terminate.assert_called_once()


class TestSensitiveFinalResponses(RoutesCase):
    def _wrap_target_reads(self, world, mutate):
        orig = world.fake
        seen = {"n": 0}

        def fake(args, machine=None, _orig=orig, _seen=seen):
            res = _orig(args, machine)
            call = list(args)
            if call[:2] == ["agent", "get"] and call[2] == "w1:p2":
                _seen["n"] += 1
                return mutate(_seen["n"], res)
            return res

        world.fake = fake
        return seen

    def test_target_status_must_be_known_valid(self):
        for case in ("missing", "unknown"):
            with self.subTest(case=case):
                self.reset_state()
                world = self.trusted_pair()

                def mutate(n, res, _case=case):
                    if n == 2:
                        rc, out, err = res
                        data = json.loads(out)
                        agent = data["result"]["agent"]
                        if _case == "missing":
                            agent.pop("agent_status", None)
                        else:
                            agent["agent_status"] = "unknown"
                        return rc, json.dumps(data), err
                    return res

                self._wrap_target_reads(world, mutate)
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assert_no_artifacts(world)

    def test_lock_recheck_updates_submit_fields(self):
        world = self.trusted_pair()
        led = ledger_module()
        orig_reserve = led.Ledger.reserve_protected
        mutated = {"done": False}

        def reserve(self, *args, **kwargs):
            if not mutated["done"]:
                mutated["done"] = True
                agent = world.agent("w1:p2")
                agent["agent_status"] = "done"
                agent["state_change_seq"] = 42
            return orig_reserve(self, *args, **kwargs)

        with mock.patch.object(led.Ledger, "reserve_protected", reserve):
            rc, out, err = self.run_world(
                world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        rec = led.Ledger().get(data["shortid"])
        self.assertEqual(rec["submit_seq"], 42)
        self.assertEqual(rec["submit_state"], "done")

    def test_lock_recheck_rejects_unknown_status_before_audit(self):
        world = self.trusted_pair()
        led = ledger_module()
        orig_reserve = led.Ledger.reserve_protected
        mutated = {"done": False}

        def reserve(self, *args, **kwargs):
            if not mutated["done"]:
                mutated["done"] = True
                world.agent("w1:p2")["agent_status"] = "unknown"
            return orig_reserve(self, *args, **kwargs)

        with mock.patch.object(led.Ledger, "reserve_protected", reserve):
            rc, out, err = self.run_world(
                world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assert_no_artifacts(world)


class TestProtectedDoneFinalRecheck(RoutesCase):
    def _dispatch(self):
        world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        return world, json.loads(out.strip())

    def _mutate_on_state_query(self, world, sid):
        orig = world.fake
        seen = {"n": 0}

        def fake(args, machine=None, _orig=orig, _seen=seen):
            res = _orig(args, machine)
            call = list(args)
            if call[:2] == ["agent", "get"] and call[2] == "w1:p2":
                _seen["n"] += 1
                if _seen["n"] == 2:
                    table = ledger_module().load_trust_bindings()
                    table["bindings"]["local|w1:p2"]["grant_id"] = "b" * 32
                    ledger_module().write_trust_bindings(table)
            return res

        world.fake = fake

    def test_protected_done_final_rechecks_after_blocking_query(self):
        for case, argv in (
                ("handler_token", lambda d: ["done", d["token"], "--final",
                                             "--json"]),
                ("handler_auto", lambda d: ["done", "--final", "--json"])):
            with self.subTest(case=case):
                self.reset_state()
                world, data = self._dispatch()
                self._mutate_on_state_query(world, data["shortid"])
                rc, out, err = self.run_world(
                    world, argv(data), env={"HERDR_PANE_ID": "w1:p2"})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_done(out, err)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assertNotIn("HAO_DONE", out)
                rec = ledger_module().Ledger().get(data["shortid"])
                self.assertEqual(rec["status"], "running")


class TestLowSideCoordinateConflicts(RoutesCase):
    def test_explicit_low_side_coordinate_conflicts_rejected(self):
        for command in ("card", "release"):
            for key, value in (("pane_id", "w9:p9"),
                               ("workspace_id", "w9")):
                with self.subTest(command=command, key=key):
                    self.reset_state()
                    world = self.low_target_world()
                    orig = world.fake

                    def fake(args, machine=None, _orig=orig, _key=key,
                             _value=value):
                        res = _orig(args, machine)
                        call = list(args)
                        if (call[:2] == ["agent", "get"]
                                and call[2] == "w1:p2"):
                            rc, out, err = res
                            data = json.loads(out)
                            data["result"]["agent"][_key] = _value
                            return rc, json.dumps(data), err
                        return res

                    world.fake = fake
                    argv = (self.card_argv() if command == "card"
                            else ["release", "formatcheck", "ready",
                                  "--json"])
                    rc, out, err = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_BINDING")
                    self.assert_no_artifacts(world)

    def test_dispatch_second_target_read_failure_is_redacted(self):
        secret = "term-LEAK-secret sess-LEAK-secret /var/LEAK/path"
        for raw, expected_rc in (
                (f"backend dump {secret}", 8),
                ('{"error":{"code":"timeout","message":"%s"}}' % secret, 4)):
            with self.subTest(raw=raw[:16]):
                self.reset_state()
                world = self.trusted_pair()
                orig = world.fake
                seen = {"n": 0}

                def fake(args, machine=None, _orig=orig, _raw=raw,
                         _seen=seen):
                    call = list(args)
                    if (call[:2] == ["agent", "get"]
                            and call[2] == "w1:p2"):
                        _seen["n"] += 1
                        if _seen["n"] >= 2:
                            return 1, "", _raw
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world, self.dispatch_argv(), env=self.coord_env())
                self.assertEqual(rc, expected_rc, (out, err))
                self.assertIn("herdr trust read failed", out + err)
                self.assertNotIn("LEAK", out + err)
                self.assert_no_artifacts(world)


class TestCleanupRoutes(RoutesCase):
    def _terminal_caller_world(self):
        return World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo",
                 "terminal_id": "term-w1_p1", "agent_session": None},
                {"pane_id": "w1:p2",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle", "terminal_id": "term-w1_p1",
                 "agent_session": None},
                {"pane_id": "w1:p2", "name": "raven",
                 "agent_status": "idle"}],
            widths={"w1:p2": 112})

    def test_caller_cleanup_route_prints_full_cleanup_hint(self):
        world = self._terminal_caller_world()
        session = {"source": "herdr:agent", "agent": "agent",
                   "kind": "id", "value": "sess-LEAK-brief"}
        world.pane("w1:p1")["agent_session"] = dict(session)
        world.agent("w1:p1")["agent_session"] = dict(session)
        with mock.patch.object(ledger_module(), "write_trust_bindings",
                               side_effect=OSError("disk full")):
            rc, out, err = self.run_world(
                world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("the session binding of this trusted pane needs "
                      "manual cleanup; revoke and grant again", err)
        self.assertNotIn("sess-LEAK", out + err)
        self.assert_no_artifacts(world)

    def test_target_cleanup_error_and_route_hint_redacted(self):
        with self.subTest(case="dispatch"):
            world = World(
                seed_fixture=False,
                local_panes=[
                    {"pane_id": "w1:p1",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p2",
                     "label": "hao-raven-analyst-#trusted",
                     "agent": "agent", "cwd": "repo",
                     "terminal_id": "term-w1_p2",
                     "agent_session": None}],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p2", "name": "raven",
                     "agent_status": "idle",
                     "terminal_id": "term-w1_p2",
                     "agent_session": None}],
                widths={"w1:p2": 112})
            routing._ensure_fixture_identities(world)
            world.seed_fixture = True
            routing._seed_fixture_bindings(world)
            world.seed_fixture = False

            def mark(table):
                table["bindings"]["local|w1:p2"]["pending_cleanup"] = True

            self.edit_bindings(mark)
            rc, out, err = self.run_world(
                world, self.dispatch_argv(), env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertIn("the session binding of this trusted pane needs "
                          "manual cleanup; revoke and grant again", err)
            self.assertNotIn("sess-w1_p2", out + err)
            self.assertNotIn("term-w1_p2", out + err)
            self.assert_no_artifacts(world)
        with self.subTest(case="wait"):
            self.reset_state()
            world = self.trusted_pair()
            rc, out, err = self.run_world(
                world, self.dispatch_argv(), env=self.coord_env())
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip())

            def mark(table):
                table["bindings"]["local|w1:p2"]["pending_cleanup"] = True

            self.edit_bindings(mark)
            world.agent("w1:p2")["agent_session"] = None
            world.pane("w1:p2")["agent_session"] = None
            body = "SECRET-BODY-MUST-NOT-LEAK"
            world.read_fn = lambda w, m, p, l, s: routing.frame_text(
                data["shortid"], data["token"][4:], body=body)
            rc, out, err = self.run_world(
                world,
                ["wait", "w1:p2", "--token", data["token"],
                 "--timeout", "2", "--json"], env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertIn("the session binding of this trusted pane needs "
                          "manual cleanup; revoke and grant again", err)
            self.assertNotIn(body, out + err)


class TestProtectedManagementLock(RoutesCase):
    """Locked re-verification before protected management writes."""

    def lock_root(self):
        @contextlib.contextmanager
        def cm():
            root = tempfile.mkdtemp(dir=self.tmp.name)
            os.chmod(root, 0o700)
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=root):
                yield root
        return cm()

    @contextlib.contextmanager
    def held_trust_lock(self):
        ready = threading.Event()
        release = threading.Event()

        def holder():
            with hao._trust_mutation_lock():
                ready.set()
                release.wait(10)

        thread = threading.Thread(target=holder, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(10))
        try:
            yield
        finally:
            release.set()
            thread.join(10)

    def prepare_world(self, terminal_caller=False):
        self.reset_state()
        if terminal_caller:
            world = World(
                seed_fixture=True,
                local_panes=[
                    {"pane_id": "w1:p1",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo",
                     "terminal_id": "term-w1_p1", "agent_session": None},
                    {"pane_id": "w1:p2",
                     "label": "hao-raven-analyst-#trusted",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar",
                     "agent_status": "idle", "terminal_id": "term-w1_p1",
                     "agent_session": None},
                    {"pane_id": "w1:p2", "name": "raven",
                     "agent_status": "idle"}],
                widths={"w1:p2": 112})
        else:
            world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        world.reset_calls()
        return world, data["shortid"], data

    def install_hook(self, world, predicate, action, nth=1):
        orig = world.fake
        state = {"n": 0, "fired": False}

        def fake(args, machine=None):
            res = orig(args, machine)
            call = list(args)
            if not state["fired"] and predicate(call, machine):
                state["n"] += 1
                if state["n"] == nth:
                    state["fired"] = True
                    action()
            return res

        world.fake = fake
        return state

    def revoke_caller(self, world, pane="w1:p1",
                      stripped="hao-cedar-techlead"):
        self.assertTrue(hao._trust_binding_remove("local", pane))
        world.pane(pane)["label"] = stripped

    def revoke_and_regrant(self, world, pane="w1:p1",
                           stripped="hao-cedar-techlead",
                           restored="hao-cedar-techlead-#trusted",
                           new_grant_id="b" * 32):
        original_table = self.binding_table()
        record = json.loads(json.dumps(
            original_table["bindings"]["local|" + pane]))
        self.revoke_caller(world, pane, stripped)
        record["grant_id"] = new_grant_id
        table = self.binding_table()
        if table is None:
            table = json.loads(json.dumps(original_table))
            table["bindings"] = {"local|" + pane: record}
        else:
            table["bindings"]["local|" + pane] = record
        ledger_module().write_trust_bindings(table)
        world.pane(pane)["label"] = restored
        return original_table["bindings"]["local|" + pane]["grant_id"], \
            new_grant_id

    def management_cases(self):
        return (
            ("cancel", lambda sid: ["cancel", sid, "--json"]),
            ("abort", lambda sid: ["abort", sid, "--json"]),
            ("abort_interrupt",
             lambda sid: ["abort", sid, "--interrupt", "--json"]),
            ("stop_waits",
             lambda sid: ["stop", "w1:p2", "--waits", "--json"]),
        )

    def install_revoke_hook(self, world, command, action):
        if command == "stop_waits":
            predicate = lambda call, m: call[:3] == ["pane", "get", "w1:p1"]
            nth = 3
        else:
            predicate = lambda call, m: call[:3] == [
                "agent", "get", "w1:p2"]
            nth = 1
        return self.install_hook(world, predicate, action, nth=nth)

    def test_revoke_during_status_query_blocks_management_write(self):
        for command, argv_fn in self.management_cases():
            with self.subTest(command=command):
                with self.lock_root():
                    world, sid, _data = self.prepare_world()
                    if command == "stop_waits":
                        world.agent("w1:p2")["agent_status"] = "working"
                    fired = self.install_revoke_hook(
                        world, command, lambda: self.revoke_caller(world))
                    cancel = mock.Mock()
                    with mock.patch.object(
                            ledger_module().Ledger, "cancel", cancel), \
                            mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)):
                        rc, out, err = self.run_world(
                            world, argv_fn(sid), env=self.coord_env())
                    self.assertTrue(fired["fired"])
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    cancel.assert_not_called()
                    self.assertEqual(
                        ledger_module().Ledger().get(sid)["status"],
                        "running")
                    self.assertEqual(
                        world.calls_for(["agent", "send-keys"]), [])

    def test_revoke_and_regrant_during_query_rejects_old_request(self):
        for command, argv_fn in self.management_cases():
            with self.subTest(command=command):
                with self.lock_root():
                    world, sid, _data = self.prepare_world()
                    if command == "stop_waits":
                        world.agent("w1:p2")["agent_status"] = "working"
                    fired = self.install_revoke_hook(
                        world, command,
                        lambda: self.revoke_and_regrant(world))
                    cancel = mock.Mock()
                    with mock.patch.object(
                            ledger_module().Ledger, "cancel", cancel), \
                            mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)):
                        rc, out, err = self.run_world(
                            world, argv_fn(sid), env=self.coord_env())
                    self.assertTrue(fired["fired"])
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    cancel.assert_not_called()
                    self.assertEqual(
                        ledger_module().Ledger().get(sid)["status"],
                        "running")
                    self.assertEqual(
                        world.calls_for(["agent", "send-keys"]), [])
                    with mock.patch.object(
                            routing.hao, "_settled_status",
                            return_value=("idle", True)):
                        rc2, out2, err2 = self.run_world(
                            world, argv_fn(sid), env=self.coord_env())
                    self.assertEqual(rc2, 0, (out2, err2))
                    self.assertEqual(
                        ledger_module().Ledger().get(sid)["status"],
                        "cancelled")

    def test_authorization_valid_throughout_cancels_as_before(self):
        for command, argv_fn in self.management_cases():
            with self.subTest(command=command):
                with self.lock_root():
                    world, sid, _data = self.prepare_world()
                    if command == "stop_waits":
                        world.agent("w1:p2")["agent_status"] = "working"
                    with mock.patch.object(
                            routing.hao, "_settled_status",
                            return_value=("idle", True)):
                        rc, out, err = self.run_world(
                            world, argv_fn(sid), env=self.coord_env())
                    self.assertEqual(rc, 0, (out, err))
                    self.assertEqual(
                        ledger_module().Ledger().get(sid)["status"],
                        "cancelled")

    def test_trust_lock_busy_refuses_management_write(self):
        for command, argv_fn in self.management_cases():
            with self.subTest(command=command):
                with self.lock_root():
                    world, sid, _data = self.prepare_world()
                    if command == "stop_waits":
                        world.agent("w1:p2")["agent_status"] = "working"
                    with self.held_trust_lock(), \
                            mock.patch.object(
                                hao, "_TRUST_LOCK_TIMEOUT", 0.2), \
                            mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)):
                        rc, out, err = self.run_world(
                            world, argv_fn(sid), env=self.coord_env())
                    self.assertEqual(rc, 11, (out, err))
                    payload = self.policy(out)
                    self.assertEqual(payload["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertEqual(payload.get("field"),
                                     "trust_write_lock")
                    self.assertEqual(
                        ledger_module().Ledger().get(sid)["status"],
                        "running")
                    self.assertEqual(
                        world.calls_for(["agent", "send-keys"]), [])

    def test_unreadable_record_refuses_cancel_and_abort(self):
        cases = (
            ("cancel", lambda sid: ["cancel", sid, "--json"]),
            ("abort", lambda sid: ["abort", sid, "--json"]),
            ("abort_interrupt",
             lambda sid: ["abort", sid, "--interrupt", "--json"]),
        )
        for command, argv_fn in cases:
            for mode in ("invalid_json", "read_error"):
                with self.subTest(command=command, mode=mode):
                    with self.lock_root():
                        world, sid, _data = self.prepare_world()
                        path = os.path.join(self.state, sid + ".json")
                        if mode == "invalid_json":
                            with open(path, "w", encoding="utf-8") as fh:
                                fh.write("{not json")
                        with open(path, "rb") as fh:
                            expected = fh.read()
                        cancel = mock.Mock()
                        patches = [mock.patch.object(
                            ledger_module().Ledger, "cancel", cancel)]
                        if mode == "read_error":
                            real_open = open

                            def guarded(file, *args, **kwargs):
                                try:
                                    target = os.fspath(file)
                                except TypeError:
                                    target = None
                                if target == path:
                                    raise PermissionError("unreadable")
                                return real_open(file, *args, **kwargs)

                            patches.append(mock.patch(
                                "builtins.open", side_effect=guarded))
                        with contextlib.ExitStack() as stack:
                            for p in patches:
                                stack.enter_context(p)
                            rc, out, err = self.run_world(
                                world, argv_fn(sid), env=self.coord_env())
                        self.assertEqual(rc, 8, (out, err))
                        self.assertIn("task record could not be read",
                                      out + err)
                        cancel.assert_not_called()
                        with open(path, "rb") as fh:
                            self.assertEqual(fh.read(), expected)

    def test_terminal_anchor_reporting_session_rejects_without_deadlock(self):
        with self.lock_root():
            world, sid, _data = self.prepare_world(terminal_caller=True)

            def appear():
                session = {"source": "herdr:agent", "agent": "agent",
                           "kind": "id", "value": "sess-LATE-session"}
                for obj in (world.pane("w1:p1"), world.agent("w1:p1")):
                    obj["agent_session"] = dict(session)

            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["agent", "get", "w1:p2"],
                appear)
            started = time.monotonic()
            rc, out, err = self.run_world(
                world, ["cancel", sid, "--json"], env=self.coord_env())
            elapsed = time.monotonic() - started
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertLess(elapsed, 2.0)
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")
            self.assertNotIn("sess-LATE", out + err)

    def test_cancel_waits_for_trust_lock_then_succeeds(self):
        with self.lock_root() as root:
            world, sid, _data = self.prepare_world()
            status_returned = threading.Event()
            lock_held = threading.Event()
            orig = world.fake

            def fake(args, machine=None):
                res = orig(args, machine)
                call = list(args)
                if (call[:3] == ["agent", "get", "w1:p2"]
                        and not status_returned.is_set()):
                    status_returned.set()
                    if not lock_held.wait(10):
                        raise AssertionError("trust lock was not acquired")
                return res

            world.fake = fake
            result = {}

            def run_cancel():
                try:
                    result["value"] = self.run_world(
                        world, ["cancel", sid, "--json"],
                        env=self.coord_env())
                except BaseException as exc:
                    result["error"] = exc

            thread = threading.Thread(target=run_cancel, daemon=True)
            thread.start()
            self.assertTrue(status_returned.wait(10))
            fd = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                lock_held.set()
                time.sleep(0.3)
                self.assertEqual(
                    ledger_module().Ledger().get(sid)["status"], "running")
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                os.close(fd)
            thread.join(10)
            self.assertFalse(thread.is_alive())
            if "error" in result:
                raise result["error"]
            rc, out, err = result["value"]
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "cancelled")

    def test_abort_interrupt_regrant_during_confirmation_rejects(self):
        with self.lock_root():
            world, sid, _data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "blocked"
            confirmed = {"called": False}

            def confirm(_sid):
                confirmed["called"] = True
                self.revoke_and_regrant(world)
                return True

            cancel = mock.Mock()
            with mock.patch.object(
                    routing.hao, "_abort_approved", side_effect=confirm), \
                    mock.patch.object(
                        ledger_module().Ledger, "cancel", cancel):
                rc, out, err = self.run_world(
                    world, ["abort", sid, "--interrupt", "--json"],
                    env=self.coord_env())
            self.assertTrue(confirmed["called"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            cancel.assert_not_called()
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])

    def test_stop_waits_revoke_and_regrant_during_target_status_query(self):
        with self.lock_root():
            world, sid, _data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "working"
            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["agent", "get", "w1:p2"],
                lambda: self.revoke_and_regrant(world),
                nth=1)
            cancel = mock.Mock()
            with mock.patch.object(
                    ledger_module().Ledger, "cancel", cancel), \
                    mock.patch.object(
                        routing.hao, "_settled_status",
                        return_value=("idle", True)):
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            cancel.assert_not_called()
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])

    def test_stop_waits_stripped_target_regrant_during_status_query_rejects(self):
        with self.lock_root():
            world, sid, _data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "working"
            ledger = ledger_module().Ledger()
            ledger.write_running("111111111111", target="w1:p2",
                                 status="running", created=1.0)
            world.pane("w1:p2")["label"] = "hao-raven-analyst"
            ordinary_path = os.path.join(self.state, "111111111111.json")
            protected_path = os.path.join(self.state, sid + ".json")
            with open(ordinary_path, "rb") as fh:
                ordinary_before = fh.read()
            with open(protected_path, "rb") as fh:
                protected_before = fh.read()
            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["agent", "get", "w1:p2"],
                lambda: self.revoke_and_regrant(world),
                nth=1)
            cancel = mock.Mock()
            terminate = mock.Mock()
            with mock.patch.object(
                    ledger_module().Ledger, "cancel", cancel), \
                    mock.patch.object(
                        routing.hao, "_terminate_pids", terminate), \
                    mock.patch.object(
                        routing.hao, "_settled_status",
                        return_value=("idle", True)):
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            cancel.assert_not_called()
            terminate.assert_not_called()
            self.assertEqual(ledger.get("111111111111")["status"], "running")
            self.assertEqual(ledger.get(sid)["status"], "running")
            with open(ordinary_path, "rb") as fh:
                self.assertEqual(fh.read(), ordinary_before)
            with open(protected_path, "rb") as fh:
                self.assertEqual(fh.read(), protected_before)
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])
            with mock.patch.object(
                    routing.hao, "_terminate_pids", mock.Mock()), \
                    mock.patch.object(
                        routing.hao, "_settled_status",
                        return_value=("idle", True)):
                rc2, out2, err2 = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertEqual(rc2, 0, (out2, err2))
            self.assertEqual(
                ledger.get("111111111111")["status"], "cancelled")
            self.assertEqual(ledger.get(sid)["status"], "cancelled")

    def test_stop_waits_waiter_candidate_revoked_during_status_query(self):
        with self.lock_root():
            world = self.trusted_pair()
            world.panes[None].append({
                "pane_id": "w1:p3", "label": "hao-rowan-analyst",
                "agent": "agent", "cwd": "repo"})
            world.agents[None].append({
                "pane_id": "w1:p3", "name": "rowan", "agent": "agent",
                "agent_status": "working"})
            rc, out, err = self.run_world(
                world, self.dispatch_argv(), env=self.coord_env())
            self.assertEqual(rc, 0, (out, err))
            sid = json.loads(out.strip())["shortid"]
            wait_proc = {
                "pid": 300, "ppid": 102, "pgid": 300, "elapsed_s": 20,
                "command": f"python3 hao wait w1:p2 --token {sid}"}
            procs = [
                {"pid": 102, "ppid": 1, "pgid": 102, "elapsed_s": 9,
                 "command": "claude"},
                wait_proc,
            ]
            classes = {
                "root": [], "shell": [], "other": [],
                "agent": {"pid": 102},
                "hao_wait": [dict(wait_proc)],
            }
            record_path = os.path.join(self.state, sid + ".json")
            with open(record_path, "rb") as fh:
                before = fh.read()
            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["agent", "get", "w1:p3"],
                lambda: self.revoke_and_regrant(world),
                nth=1)
            cancel = mock.Mock()
            terminate = mock.Mock()
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    routing.hao, "pane_processes", return_value=procs))
                stack.enter_context(mock.patch.object(
                    routing.hao, "classify_processes",
                    return_value=classes))
                stack.enter_context(mock.patch.object(
                    ledger_module().Ledger, "cancel", cancel))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_terminate_pids", terminate))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)))
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p3", "--waits", "--json"],
                    env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            cancel.assert_not_called()
            terminate.assert_not_called()
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")
            with open(record_path, "rb") as fh:
                self.assertEqual(fh.read(), before)
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    routing.hao, "pane_processes", return_value=procs))
                stack.enter_context(mock.patch.object(
                    routing.hao, "classify_processes",
                    return_value=classes))
                terminate2 = stack.enter_context(mock.patch.object(
                    routing.hao, "_terminate_pids", mock.Mock()))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)))
                rc2, out2, err2 = self.run_world(
                    world, ["stop", "w1:p3", "--waits", "--json"],
                    env=self.coord_env())
            terminate2.assert_called()
            self.assertEqual(rc2, 0, (out2, err2))
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "cancelled")

    def test_stop_waits_consumed_protected_pre_scan_is_not_stale(self):
        with self.lock_root():
            world = World(
                seed_fixture=False,
                local_panes=[
                    {"pane_id": "w1:p3", "label": "hao-rowan-analyst",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p4", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w1:p3", "name": "rowan",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p4", "name": "birch",
                     "agent_status": "idle"}])
            ledger = ledger_module().Ledger()
            ledger.write_running("222222222222", target="w1:p3",
                                 status="running", protected=True,
                                 created=1.0)
            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["agent", "get", "w1:p3"],
                lambda: ledger_module().Ledger().consume("222222222222"),
                nth=1)
            terminate = mock.Mock()
            with mock.patch.object(
                    routing.hao, "pane_processes", return_value=[]), \
                    mock.patch.object(
                        routing.hao, "classify_processes",
                        return_value={"root": [], "shell": [], "other": [],
                                      "agent": None, "hao_wait": []}), \
                    mock.patch.object(
                        routing.hao, "_terminate_pids", terminate):
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p3", "--waits", "--json"],
                    env={"HERDR_PANE_ID": "w1:p4"})
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 0, (out, err))
            terminate.assert_not_called()
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])
            self.assertIsNone(ledger.get("222222222222"))

    def test_stop_waits_new_protected_during_query_rejects(self):
        with self.lock_root():
            world = World(
                seed_fixture=False,
                local_panes=[
                    {"pane_id": "w1:p1",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p3", "label": "hao-rowan-analyst",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p3", "name": "rowan",
                     "agent_status": "working"}])
            ledger = ledger_module().Ledger()

            def add_protected():
                ledger.write_running("333333333333", target="w1:p3",
                                     status="running", protected=True,
                                     created=1.0)

            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["agent", "get", "w1:p3"],
                add_protected, nth=1)
            cancel = mock.Mock()
            terminate = mock.Mock()
            with mock.patch.object(
                    routing.hao, "pane_processes", return_value=[]), \
                    mock.patch.object(
                        routing.hao, "classify_processes",
                        return_value={"root": [], "shell": [], "other": [],
                                      "agent": {"pid": 102},
                                      "hao_wait": []}), \
                    mock.patch.object(
                        ledger_module().Ledger, "cancel", cancel), \
                    mock.patch.object(
                        routing.hao, "_terminate_pids", terminate), \
                    mock.patch.object(
                        routing.hao, "_settled_status",
                        return_value=("idle", True)):
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p3", "--waits", "--json"],
                    env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            cancel.assert_not_called()
            terminate.assert_not_called()
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])
            self.assertEqual(
                ledger.get("333333333333")["status"], "running")

    def test_stop_waits_labeled_direct_pane_regrant_during_pane_get(self):
        with self.lock_root():
            world, sid, _data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "working"
            path = os.path.join(self.state, sid + ".json")
            with open(path, "rb") as fh:
                before = fh.read()
            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["pane", "get", "w1:p2"],
                lambda: self.revoke_and_regrant(world),
                nth=1)
            cancel = mock.Mock()
            terminate = mock.Mock()
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    ledger_module().Ledger, "cancel", cancel))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_terminate_pids", terminate))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)))
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            cancel.assert_not_called()
            terminate.assert_not_called()
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), before)
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    routing.hao, "_terminate_pids", mock.Mock()))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)))
                rc2, out2, err2 = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertEqual(rc2, 0, (out2, err2))
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "cancelled")

    def test_stop_waits_stripped_direct_pane_regrant_during_pane_get(self):
        with self.lock_root():
            world, sid, _data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "working"
            world.pane("w1:p2")["label"] = "hao-raven-analyst"
            path = os.path.join(self.state, sid + ".json")
            with open(path, "rb") as fh:
                before = fh.read()
            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["pane", "get", "w1:p2"],
                lambda: self.revoke_and_regrant(world),
                nth=1)
            cancel = mock.Mock()
            terminate = mock.Mock()
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    ledger_module().Ledger, "cancel", cancel))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_terminate_pids", terminate))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)))
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            cancel.assert_not_called()
            terminate.assert_not_called()
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), before)
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    routing.hao, "_terminate_pids", mock.Mock()))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)))
                rc2, out2, err2 = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertEqual(rc2, 0, (out2, err2))
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "cancelled")

    def test_stop_waits_pins_caller_before_first_target_read(self):
        with self.lock_root():
            world, sid, _data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "working"
            world.reset_calls()
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(
                    routing.hao, "_terminate_pids", mock.Mock()))
                stack.enter_context(mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)))
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--waits", "--json"],
                    env=self.coord_env())
            self.assertEqual(rc, 0, (out, err))
            calls = [a[:3] for _m, a in world.calls]
            self.assertGreaterEqual(len(calls), 3)
            self.assertEqual(calls[:2],
                             [("pane", "get", "w1:p1"),
                              ("agent", "get", "w1:p1")])
            self.assertEqual(calls[2], ("pane", "get", "w1:p2"))

    def test_stop_waits_mixed_candidates_revoked_keeps_both(self):
        for timing, nth in (("collection", 2), ("recheck", 3)):
            with self.subTest(timing=timing):
                with self.lock_root():
                    world, sid, _data = self.prepare_world()
                    world.agent("w1:p2")["agent_status"] = "working"
                    led = ledger_module().Ledger()
                    led.write_running("111111111111", target="w1:p2",
                                      status="running", created=1.0)
                    ordinary_path = os.path.join(
                        self.state, "111111111111.json")
                    with open(ordinary_path, "rb") as fh:
                        ordinary_before = fh.read()
                    protected_path = os.path.join(self.state, sid + ".json")
                    with open(protected_path, "rb") as fh:
                        protected_before = fh.read()
                    fired = self.install_hook(
                        world,
                        lambda call, m: call[:3] == ["pane", "get", "w1:p1"],
                        lambda: self.revoke_caller(world), nth=nth)
                    cancel = mock.Mock()
                    with mock.patch.object(
                            ledger_module().Ledger, "cancel", cancel), \
                            mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)):
                        rc, out, err = self.run_world(
                            world, ["stop", "w1:p2", "--waits", "--json"],
                            env=self.coord_env())
                    self.assertTrue(fired["fired"])
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    cancel.assert_not_called()
                    self.assertEqual(led.get("111111111111")["status"],
                                     "running")
                    self.assertEqual(led.get(sid)["status"], "running")
                    with open(ordinary_path, "rb") as fh:
                        self.assertEqual(fh.read(), ordinary_before)
                    with open(protected_path, "rb") as fh:
                        self.assertEqual(fh.read(), protected_before)
                    self.assertEqual(
                        world.calls_for(["agent", "send-keys"]), [])

    def test_ordinary_ask_refuses_protected_inflight_and_read_failure(self):
        with self.subTest(case="protected_inflight"):
            with self.lock_root():
                world, sid, _data = self.prepare_world()
                world.pane("w1:p2")["label"] = "hao-raven-analyst"
                path = os.path.join(self.state, sid + ".json")
                with open(path, "rb") as fh:
                    before = fh.read()
                world.reset_calls()
                rc, out, err = self.run_world(
                    world, ["ask", "w1:p2", "hello", "--mode", "sentinel",
                            "--json"], env={"HERDR_PANE_ID": None})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                with open(path, "rb") as fh:
                    self.assertEqual(fh.read(), before)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(len(self.all_records()), 1)
        with self.subTest(case="read_failure"):
            with self.lock_root():
                world, sid, _data = self.prepare_world()
                world.pane("w1:p2")["label"] = "hao-raven-analyst"
                dead = os.path.join(self.state, "dddddddddddd.json")
                with open(dead, "w", encoding="utf-8") as fh:
                    fh.write("{not json")
                world.reset_calls()
                rc, out, err = self.run_world(
                    world, ["ask", "w1:p2", "hello", "--mode", "sentinel",
                            "--json"], env={"HERDR_PANE_ID": None})
                self.assertEqual(rc, 8, (out, err))
                self.assertIn("protected ledger read failed", out + err)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(
                    sorted(fn for fn in os.listdir(self.state)
                           if fn.endswith(".json")),
                    sorted([sid + ".json", "dddddddddddd.json"]))
                self.assertEqual(
                    ledger_module().Ledger().get(sid)["status"], "running")

    def test_labeled_stop_revoked_during_confirmation_blocks_actions(self):
        with self.lock_root():
            world, _sid, _data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "blocked"
            confirmed = {"called": False}

            def approve(_pane):
                confirmed["called"] = True
                self.revoke_caller(world)
                return True

            terminate = mock.Mock()
            with mock.patch.object(
                    routing.hao, "_stop_approved", side_effect=approve), \
                    mock.patch.object(
                        routing.hao, "_terminate_pids", terminate):
                rc, out, err = self.run_world(
                    world, ["stop", "w1:p2", "--json"],
                    env=self.coord_env())
            self.assertTrue(confirmed["called"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            terminate.assert_not_called()
            self.assertEqual(
                world.calls_for(["agent", "send-keys"]), [])

    def test_done_final_handler_revoked_during_state_query(self):
        with self.lock_root():
            world, sid, data = self.prepare_world()
            world.agent("w1:p2")["agent_status"] = "idle"
            fired = self.install_hook(
                world,
                lambda call, m: call[:3] == ["agent", "get", "w1:p2"],
                lambda: self.revoke_caller(
                    world, "w1:p2", "hao-raven-analyst"),
                nth=2)
            rc, out, err = self.run_world(
                world, ["done", data["token"], "--final", "--json"],
                env={"HERDR_PANE_ID": "w1:p2"})
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertNotIn("HAO_DONE", out)
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")

    def test_protected_wait_handler_revoked_during_delivery_read(self):
        with self.lock_root():
            world, sid, data = self.prepare_world()
            body = "SECRET-BODY-MUST-NOT-LEAK"
            mutated = {"done": False}

            def read_fn(w, machine, pane, lines, source):
                if not mutated["done"]:
                    mutated["done"] = True
                    self.revoke_caller(
                        world, "w1:p2", "hao-raven-analyst")
                return routing.frame_text(sid, data["token"][4:], body=body)

            world.read_fn = read_fn
            rc, out, err = self.run_world(
                world,
                ["wait", "w1:p2", "--token", data["token"],
                 "--timeout", "2", "--json"], env=self.coord_env())
            self.assertTrue(mutated["done"])
            self.assertEqual(rc, 11, (out, err))
            self.assertNotIn("HAO_DONE", out + err)
            self.assertNotIn(body, out + err)
            self.assertEqual(
                ledger_module().Ledger().get(sid)["status"], "running")

    def test_protected_done_final_and_wait_take_trust_lock(self):
        with self.lock_root():
            for case in ("done_final", "wait"):
                with self.subTest(case=case):
                    self.reset_state()
                    world, sid, data = self.prepare_world()
                    world.agent("w1:p2")["agent_status"] = "idle"
                    body = "SECRET-BODY-MUST-NOT-LEAK"
                    if case == "wait":
                        world.read_fn = lambda w, m, p, l, s: (
                            routing.frame_text(sid, data["token"][4:],
                                               body=body))
                        argv = ["wait", "w1:p2", "--token", data["token"],
                                "--timeout", "2", "--json"]
                        env = self.coord_env()
                    else:
                        argv = ["done", data["token"], "--final", "--json"]
                        env = {"HERDR_PANE_ID": "w1:p2"}
                    with self.held_trust_lock(), \
                            mock.patch.object(
                                hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                        rc, out, err = self.run_world(
                            world, argv, env=env)
                    self.assertEqual(rc, 11, (out, err))
                    payload = self.policy_done(out, err)
                    self.assertEqual(payload["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertEqual(payload.get("field"),
                                     "trust_write_lock")
                    self.assertNotIn("HAO_DONE", out + err)
                    self.assertNotIn(body, out + err)
                    self.assertEqual(
                        ledger_module().Ledger().get(sid)["status"],
                        "running")


class TestStatusBindingFields(RoutesCase):
    """status --show-trust reports the live session binding separately."""

    def status_argv(self, pane, *extra):
        return ["status", pane, *extra, "--json"]

    def assert_no_identity(self, text):
        table = self.binding_table()
        if table is not None:
            self.assertNotIn(table["salt"], text)
            for rec in table["bindings"].values():
                grant_id = rec.get("grant_id")
                if grant_id:
                    self.assertNotIn(grant_id, text)
        for pane in ("w1:p1", "w1:p2"):
            self.assertNotIn("sess-" + pane.replace(":", "_"), text)
            self.assertNotIn("term-" + pane.replace(":", "_"), text)
        self.assertNotIn("sess-LEAK", text)

    def test_session_switch_and_restore_change_binding(self):
        world = self.trusted_pair()
        original = dict(world.agent("w1:p2")["agent_session"])
        self.change_session(world, "w1:p2")
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2", "--show-trust"))
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["trust_state"], "active")
        self.assertEqual(data["effective_trust"], "trusted")
        self.assertEqual(data["binding"], "changed")
        self.assertEqual(
            data["binding_hint"], hao._TRUST_BINDING_MESSAGES["changed"])
        self.assert_no_identity(out + err)
        self.restore_session(world, "w1:p2", original)
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2", "--show-trust"))
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["binding"], "active")
        self.assertNotIn("binding_hint", data)
        self.assert_no_identity(out + err)

    def test_marker_without_record_reports_unbound(self):
        world = self.trusted_pair()
        self.assertTrue(hao._trust_binding_remove("local", "w1:p2"))
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2", "--show-trust"))
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["trust_state"], "active")
        self.assertEqual(data["binding"], "unbound")
        self.assertEqual(data["binding_hint"],
                         hao._TRUST_BINDING_MESSAGES["unbound"])
        self.assert_no_identity(out + err)

    def test_ordinary_label_reports_absent_without_table_read(self):
        world = World(
            local_panes=[
                {"pane_id": "w2:p1", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w2:p1", "name": "alder",
                 "agent_status": "idle"}])
        with mock.patch.object(ledger_module(), "load_trust_bindings",
                               side_effect=AssertionError("no table read")):
            rc, out, err = self.run_world(
                world, self.status_argv("w2:p1", "--show-trust"))
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["binding"], "absent")
        self.assertNotIn("binding_hint", data)

    def test_without_show_trust_omits_binding_keys(self):
        world = self.trusted_pair()
        rc, out, err = self.run_world(world, self.status_argv("w1:p2"))
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertNotIn("binding", data)
        self.assertNotIn("binding_hint", data)

    def test_text_mode_prints_binding_line_and_hint(self):
        world = self.trusted_pair()
        original = dict(world.agent("w1:p2")["agent_session"])
        self.change_session(world, "w1:p2")
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2", "--show-trust", "--text"))
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(any(line.startswith("binding: changed")
                            for line in out.splitlines()), out)
        self.assertIn(hao._TRUST_BINDING_MESSAGES["changed"], out)
        self.assert_no_identity(out + err)
        self.restore_session(world, "w1:p2", original)
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2", "--show-trust", "--text"))
        self.assertEqual(rc, 0, (out, err))
        binding_lines = [ln for ln in out.splitlines()
                         if ln.startswith("binding:")]
        self.assertEqual(len(binding_lines), 1, out)
        self.assertEqual(binding_lines[0], "binding: active")

    def test_visibility_for_low_trust_self_coordinator_and_human(self):
        world = World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p3", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "raven",
                 "agent_status": "idle"},
                {"pane_id": "w1:p3", "name": "birch",
                 "agent_status": "idle"}],
            widths={"w1:p2": 112})
        world.seed_fixture = False
        cases = (
            ("human", {"HERDR_PANE_ID": None}, True),
            ("coordinator", {"HERDR_PANE_ID": "w1:p1"}, True),
            ("self", {"HERDR_PANE_ID": "w1:p2"}, True),
            ("low_trust", {"HERDR_PANE_ID": "w1:p3"}, False),
        )
        for label, env, visible in cases:
            with self.subTest(case=label):
                rc, out, err = self.run_world(
                    world, self.status_argv("w1:p2", "--show-trust"),
                    env=env)
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                if visible:
                    self.assertEqual(data["binding"], "active")
                else:
                    self.assertNotIn("binding", data)
                    self.assertNotIn("binding_hint", data)
                self.assert_no_identity(out + err)
        with self.subTest(case="changed_cross_seat"):
            self.change_session(world, "w1:p1")
            rc, out, err = self.run_world(
                world, self.status_argv("w1:p2", "--show-trust"),
                env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip())
            self.assertNotIn("binding", data)
            self.assertNotIn("binding_hint", data)
        with self.subTest(case="changed_self"):
            self.change_session(world, "w1:p2")
            rc, out, err = self.run_world(
                world, self.status_argv("w1:p2", "--show-trust"),
                env={"HERDR_PANE_ID": "w1:p2"})
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip())
            self.assertEqual(data["binding"], "changed")
            self.assertEqual(
                data["binding_hint"],
                hao._TRUST_BINDING_MESSAGES["changed"])

    def test_local_status_herdr_call_sequence_unchanged(self):
        world = self.trusted_pair()
        world.reset_calls()
        rc, out, err = self.run_world(world, self.status_argv("w1:p2"))
        self.assertEqual(rc, 0, (out, err))
        plain_calls = list(world.calls)
        world.reset_calls()
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2", "--show-trust"))
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(world.calls, plain_calls)
        self.assertEqual(world.calls_for(["machine", "list"]), [])
        self.assertEqual(
            [a[:3] for _m, a in world.calls],
            [("agent", "get", "w1:p2"), ("pane", "get", "w1:p2")])

    def test_unresolvable_remote_selector_reports_invalid(self):
        world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, ["status", "w1:p2", "--machine", "nosuch",
                    "--show-trust", "--json"])
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["binding"], "invalid")
        self.assertEqual(data["binding_hint"],
                         hao._TRUST_BINDING_MESSAGES["invalid"])
        self.assertNotEqual(data["binding"], "active")

    def _terminal_world(self):
        world = World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo",
                 "terminal_id": "term-w1_p1", "agent_session": None},
                {"pane_id": "w1:p2",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle", "terminal_id": "term-w1_p1",
                 "agent_session": None},
                {"pane_id": "w1:p2", "name": "raven",
                 "agent_status": "idle"}],
            widths={"w1:p2": 112})
        world.seed_fixture = False
        return world

    def test_terminal_anchor_reporting_session_is_read_only(self):
        world = self._terminal_world()
        session = {"source": "herdr:agent", "agent": "agent",
                   "kind": "id", "value": "sess-LEAK-late"}
        world.pane("w1:p1")["agent_session"] = dict(session)
        world.agent("w1:p1")["agent_session"] = dict(session)
        binding_path = self.binding_path()
        with open(binding_path, "rb") as fh:
            before_table = fh.read()
        before_listing = sorted(os.listdir(self.trust_dir()))
        lock = mock.Mock(
            side_effect=AssertionError("status must not take the lock"))
        with mock.patch.object(hao, "_trust_mutation_lock", lock):
            rc, out, err = self.run_world(
                world, self.status_argv("w1:p1", "--show-trust"))
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["binding"], "changed")
        self.assertEqual(data["binding_hint"],
                         hao._TRUST_BINDING_MESSAGES["changed"])
        self.assert_no_identity(out + err)
        lock.assert_not_called()
        with open(binding_path, "rb") as fh:
            self.assertEqual(fh.read(), before_table)
        self.assertEqual(sorted(os.listdir(self.trust_dir())), before_listing)
        self.assertFalse(any(
            fn.startswith(".trust-pending.")
            for fn in os.listdir(self.trust_dir())))

    def test_caller_probe_terminal_anchor_is_read_only(self):
        world = self._terminal_world()
        session = {"source": "herdr:agent", "agent": "agent",
                   "kind": "id", "value": "sess-LEAK-late"}
        world.pane("w1:p1")["agent_session"] = dict(session)
        world.agent("w1:p1")["agent_session"] = dict(session)
        binding_path = self.binding_path()
        with open(binding_path, "rb") as fh:
            before_table = fh.read()
        before_listing = sorted(os.listdir(self.trust_dir()))
        lock = mock.Mock(
            side_effect=AssertionError("status must not take the lock"))
        with mock.patch.object(hao, "_trust_mutation_lock", lock):
            rc, out, err = self.run_world(
                world, self.status_argv("w1:p2", "--show-trust"),
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertNotIn("binding", data)
        self.assertNotIn("binding_hint", data)
        self.assert_no_identity(out + err)
        lock.assert_not_called()
        with open(binding_path, "rb") as fh:
            self.assertEqual(fh.read(), before_table)
        self.assertEqual(sorted(os.listdir(self.trust_dir())), before_listing)
        self.assertFalse(any(
            fn.startswith(".trust-pending.")
            for fn in os.listdir(self.trust_dir())))

    def test_pending_cleanup_states_are_read_only(self):
        with self.subTest(case="pending_marker"):
            self.reset_state()
            world = self._terminal_world()
            rec = self.binding_table()["bindings"]["local|w1:p1"]
            grant_id = rec["grant_id"]
            marker = ledger_module().write_trust_pending_marker(grant_id)
            self.assertTrue(marker)
            binding_path = self.binding_path()
            with open(binding_path, "rb") as fh:
                before_table = fh.read()
            before_listing = sorted(os.listdir(self.trust_dir()))
            lock = mock.Mock(
                side_effect=AssertionError("status must not take the lock"))
            with mock.patch.object(hao, "_trust_mutation_lock", lock):
                rc, out, err = self.run_world(
                    world, self.status_argv("w1:p1", "--show-trust"))
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip())
            self.assertEqual(data["binding"], "cleanup")
            self.assertEqual(data["binding_hint"],
                             hao._TRUST_BINDING_MESSAGES["cleanup"])
            lock.assert_not_called()
            with open(binding_path, "rb") as fh:
                self.assertEqual(fh.read(), before_table)
            self.assertEqual(sorted(os.listdir(self.trust_dir())), before_listing)
        with self.subTest(case="in_table_pending"):
            self.reset_state()
            world = self._terminal_world()

            def mark(table):
                table["bindings"]["local|w1:p1"]["pending_cleanup"] = True

            self.edit_bindings(mark)
            binding_path = self.binding_path()
            with open(binding_path, "rb") as fh:
                before_table = fh.read()
            before_listing = sorted(os.listdir(self.trust_dir()))
            lock = mock.Mock(
                side_effect=AssertionError("status must not take the lock"))
            with mock.patch.object(hao, "_trust_mutation_lock", lock):
                rc, out, err = self.run_world(
                    world, self.status_argv("w1:p1", "--show-trust"))
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip())
            self.assertEqual(data["binding"], "cleanup")
            lock.assert_not_called()
            with open(binding_path, "rb") as fh:
                self.assertEqual(fh.read(), before_table)
            self.assertEqual(sorted(os.listdir(self.trust_dir())), before_listing)


    def test_unknown_agent_status_reports_invalid_binding(self):
        for case in ("missing", "unknown"):
            with self.subTest(case=case):
                self.reset_state()
                world = self.trusted_pair()
                if case == "missing":
                    orig = world.fake

                    def fake(args, machine=None, _orig=orig):
                        res = _orig(args, machine)
                        if list(args)[:3] == ["agent", "get", "w1:p2"]:
                            data = json.loads(res[1])
                            data["result"]["agent"].pop(
                                "agent_status", None)
                            return res[0], json.dumps(data), res[2]
                        return res

                    world.fake = fake
                else:
                    world.agent("w1:p2")["agent_status"] = "unknown"
                rc, out, err = self.run_world(
                    world, self.status_argv("w1:p2", "--show-trust"))
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                self.assertEqual(data["trust_marker"], "trusted")
                self.assertEqual(data["effective_trust"], "trusted")
                self.assertEqual(data["trust_state"], "active")
                self.assertEqual(data["binding"], "invalid")
                self.assertEqual(
                    data["binding_hint"],
                    hao._TRUST_BINDING_MESSAGES["invalid"])
                self.assert_no_identity(out + err)

    def test_caller_unknown_status_hides_binding_fields(self):
        world = self.trusted_pair()
        orig = world.fake

        def fake(args, machine=None, _orig=orig):
            res = _orig(args, machine)
            if (res[0] == 0
                    and list(args)[:3] == ["agent", "get", "w1:p1"]):
                data = json.loads(res[1])
                data["result"]["agent"].pop("agent_status", None)
                return res[0], json.dumps(data), res[2]
            return res

        world.fake = fake
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2", "--show-trust"),
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertNotIn("binding", data)
        self.assertNotIn("binding_hint", data)

    def test_status_double_query_failure_is_redacted(self):
        world = self.trusted_pair()
        leak = "term-LEAK-secret"

        def fake(args, machine=None):
            call = list(args)
            if call[:2] == ["agent", "get"]:
                return 1, "", ('{"error":{"code":"backend_error",'
                               '"message":"%s-agent"}}' % leak)
            if call[:2] == ["pane", "get"]:
                return 1, "", ('{"error":{"code":"backend_error",'
                               '"message":"%s-pane"}}' % leak)
            return 0, "{}", ""

        world.fake = fake
        rc, out, err = self.run_world(
            world, self.status_argv("w1:p2"))
        self.assertEqual(rc, 8, (out, err))
        self.assertNotIn("LEAK", out + err)
        self.assertIn("status query failed", err)
        self.assertEqual(json.loads(out.strip())["exit"], 8)


class TestCommandStartCallerGeneration(RoutesCase):
    """Entry generation snapshot recorded in main() before backend calls."""

    def lock_root(self):
        @contextlib.contextmanager
        def cm():
            root = tempfile.mkdtemp(dir=self.tmp.name)
            os.chmod(root, 0o700)
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=root):
                yield root
        return cm()

    def install_hook(self, world, predicate, action, nth=1):
        orig = world.fake
        state = {"n": 0, "fired": False}

        def fake(args, machine=None):
            res = orig(args, machine)
            call = list(args)
            if not state["fired"] and predicate(call, machine):
                state["n"] += 1
                if state["n"] == nth:
                    state["fired"] = True
                    action()
            return res

        world.fake = fake
        return state

    def revoke_and_regrant(self, world, pane="w1:p1",
                           stripped="hao-cedar-techlead",
                           restored="hao-cedar-techlead-#trusted",
                           new_grant_id="b" * 32):
        original_table = self.binding_table()
        record = json.loads(json.dumps(
            original_table["bindings"]["local|" + pane]))
        self.assertTrue(hao._trust_binding_remove("local", pane))
        world.pane(pane)["label"] = stripped
        record["grant_id"] = new_grant_id
        table = self.binding_table()
        if table is None:
            table = json.loads(json.dumps(original_table))
            table["bindings"] = {"local|" + pane: record}
        else:
            table["bindings"]["local|" + pane] = record
        ledger_module().write_trust_bindings(table)
        world.pane(pane)["label"] = restored

    def prepare_protected_world(self):
        self.reset_state()
        world = self.trusted_pair()
        rc, out, err = self.run_world(
            world, self.dispatch_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        world.reset_calls()
        return world, data["shortid"]

    def sensitive_by_name_argv(self, cmd="ask"):
        return [cmd, "raven", "--classification", "sensitive",
                "--intent", "inspect_failure",
                "--ref", "ref://local-readonly/demo-batch-07", "--json"]

    def test_stop_waits_regrant_during_resolution_and_target_read(self):
        modes = (
            ("pane", "w1:p2", (
                ("caller_pane_get", ["pane", "get", "w1:p1"]),
                ("caller_agent_get", ["agent", "get", "w1:p1"]),
                ("target_pane_get", ["pane", "get", "w1:p2"]),
                ("target_agent_get", ["agent", "get", "w1:p2"]),
            )),
            ("name", "raven", (
                ("resolve_pane_list", ["pane", "list"]),
                ("resolve_agent_list", ["agent", "list"]),
                ("target_agent_get", ["agent", "get", "w1:p2"]),
            )),
            ("label", "hao-raven-analyst-#trusted", (
                ("resolve_pane_list", ["pane", "list"]),
                ("target_agent_get", ["agent", "get", "w1:p2"]),
            )),
        )
        for mode_name, target, timings in modes:
            for timing, prefix in timings:
                with self.subTest(mode=mode_name, timing=timing):
                    with self.lock_root():
                        world, sid = self.prepare_protected_world()
                        world.agent("w1:p2")["agent_status"] = "working"
                        path = os.path.join(self.state, sid + ".json")
                        with open(path, "rb") as fh:
                            before = fh.read()
                        fired = self.install_hook(
                            world,
                            lambda call, m, _p=prefix:
                                call[:len(_p)] == _p,
                            lambda: self.revoke_and_regrant(world),
                            nth=1)
                        cancel = mock.Mock()
                        terminate = mock.Mock()
                        with contextlib.ExitStack() as stack:
                            stack.enter_context(mock.patch.object(
                                ledger_module().Ledger, "cancel", cancel))
                            stack.enter_context(mock.patch.object(
                                routing.hao, "_terminate_pids", terminate))
                            stack.enter_context(mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)))
                            rc, out, err = self.run_world(
                                world,
                                ["stop", target, "--waits", "--json"],
                                env=self.coord_env())
                        self.assertTrue(fired["fired"], (mode_name, timing))
                        self.assertEqual(rc, 11, (out, err))
                        self.assertEqual(self.policy(out)["error_code"],
                                         "E_TRUST_AUTHORITY")
                        self.assertIn(
                            "the calling session is not the one trust was "
                            "granted to; revoke and grant again", err)
                        cancel.assert_not_called()
                        terminate.assert_not_called()
                        self.assertEqual(
                            world.calls_for(["agent", "send-keys"]), [])
                        self.assertEqual(
                            ledger_module().Ledger().get(sid)["status"],
                            "running")
                        with open(path, "rb") as fh:
                            self.assertEqual(fh.read(), before)
                        world.reset_calls()
                        with contextlib.ExitStack() as stack:
                            stack.enter_context(mock.patch.object(
                                routing.hao, "_terminate_pids",
                                mock.Mock()))
                            stack.enter_context(mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)))
                            rc2, out2, err2 = self.run_world(
                                world,
                                ["stop", target, "--waits", "--json"],
                                env=self.coord_env())
                        self.assertEqual(rc2, 0, (out2, err2))
                        self.assertEqual(
                            ledger_module().Ledger().get(sid)["status"],
                            "cancelled")

    def test_stop_without_waits_marked_target_regrant_in_resolution(self):
        cases = (
            ("name", "raven", (
                ("resolve_pane_list", ["pane", "list"]),
                ("resolve_agent_list", ["agent", "list"]),
            )),
            ("label", "hao-raven-analyst-#trusted", (
                ("resolve_pane_list", ["pane", "list"]),
            )),
        )
        for mode, target, timings in cases:
            for timing, prefix in timings:
                with self.subTest(mode=mode, timing=timing):
                    with self.lock_root():
                        self.reset_state()
                        world = self.trusted_pair()
                        world.agent("w1:p2")["agent_status"] = "working"
                        fired = self.install_hook(
                            world,
                            lambda call, m, _p=prefix:
                                call[:len(_p)] == _p,
                            lambda: self.revoke_and_regrant(world),
                            nth=1)
                        terminate = mock.Mock()
                        with contextlib.ExitStack() as stack:
                            stack.enter_context(mock.patch.object(
                                routing.hao, "_terminate_pids", terminate))
                            stack.enter_context(mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)))
                            rc, out, err = self.run_world(
                                world, ["stop", target, "--json"],
                                env=self.coord_env())
                        self.assertTrue(fired["fired"])
                        self.assertEqual(rc, 11, (out, err))
                        self.assertEqual(self.policy(out)["error_code"],
                                         "E_TRUST_AUTHORITY")
                        self.assertIn(
                            "the calling session is not the one trust was "
                            "granted to; revoke and grant again", err)
                        terminate.assert_not_called()
                        self.assertEqual(
                            world.calls_for(["agent", "send-keys"]), [])
                        world.reset_calls()
                        with mock.patch.object(
                                routing.hao, "_settled_status",
                                return_value=("idle", True)):
                            rc2, out2, err2 = self.run_world(
                                world, ["stop", target, "--json"],
                                env=self.coord_env())
                        self.assertEqual(rc2, 0, (out2, err2))
                        keys = world.calls_for(["agent", "send-keys"])
                        self.assertEqual([c[-1] for c in keys],
                                         ["esc", "ctrl+c"])

    def test_ask_sensitive_name_regrant_during_resolution_rejected(self):
        cases = (
            ("pane_list", "ask", ["pane", "list"]),
            ("agent_list", "ask", ["agent", "list"]),
            ("alias_pane_list", "a", ["pane", "list"]),
        )
        for label, cmd, prefix in cases:
            with self.subTest(case=label):
                with self.lock_root():
                    self.reset_state()
                    world = self.trusted_pair()
                    fired = self.install_hook(
                        world,
                        lambda call, m, _p=prefix: call[:len(_p)] == _p,
                        lambda: self.revoke_and_regrant(world), nth=1)
                    argv = self.sensitive_by_name_argv(cmd=cmd)
                    rc, out, err = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertTrue(fired["fired"])
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertIn(
                        "the calling session is not the one trust was granted "
                        "to; revoke and grant again", err)
                    self.assert_no_artifacts(world)
                    rc2, out2, err2 = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertEqual(rc2, 0, (out2, err2))
                    self.assertEqual(self.prompt_count(world), 1)
                    recs = self.all_records()
                    self.assertEqual(len(recs), 1)
                    self.assertEqual(recs[0]["status"], "running")

    def test_card_and_release_regrant_during_resolution_rejected(self):
        cases = (
            ("card_pane_list", "card", ["pane", "list"]),
            ("card_agent_list", "card", ["agent", "list"]),
            ("release_pane_list", "release", ["pane", "list"]),
            ("release_agent_list", "release", ["agent", "list"]),
        )
        for label, command, prefix in cases:
            with self.subTest(case=label):
                with self.lock_root():
                    self.reset_state()
                    world = self.low_target_world()
                    fired = self.install_hook(
                        world,
                        lambda call, m, _p=prefix: call[:len(_p)] == _p,
                        lambda: self.revoke_and_regrant(world), nth=1)
                    argv = (self.card_argv() if command == "card"
                            else ["release", "formatcheck", "ready",
                                  "--json"])
                    rc, out, err = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertTrue(fired["fired"], label)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertIn(
                        "the calling session is not the one trust was granted "
                        "to; revoke and grant again", err)
                    self.assert_no_artifacts(world)
                    world.reset_calls()
                    rc2, out2, err2 = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertEqual(rc2, 0, (out2, err2))
                    self.assertEqual(self.prompt_count(world), 1)

    def _remote_stop_world(self):
        world = World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"}],
            remote_panes=[
                {"pane_id": "w2:p9",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            remote_agents=[
                {"pane_id": "w2:p9", "name": "raven",
                 "agent_status": "working"}],
            widths={("lab", "w2:p9"): 112})
        world.seed_fixture = False
        return world

    def test_machine_preflight_regrant_rejected_then_retry_succeeds(self):
        cases = (
            ("machine_status", ["machine", "status"]),
            ("machine_list", ["machine", "list"]),
        )
        for label, prefix in cases:
            with self.subTest(case=label):
                with self.lock_root():
                    self.reset_state()
                    world = self._remote_stop_world()
                    self.assertEqual(
                        sorted(self.binding_table()["bindings"]),
                        ["local|w1:p1", "machine:lab|w2:p9"])
                    fired = self.install_hook(
                        world,
                        lambda call, m, _p=prefix: call[:len(_p)] == _p,
                        lambda: self.revoke_and_regrant(world), nth=1)
                    with mock.patch.object(
                            routing.hao, "_settled_status",
                            return_value=("idle", True)):
                        rc, out, err = self.run_world(
                            world, ["stop", "w2:p9", "--machine", "lab",
                                    "--json"], env=self.coord_env())
                    self.assertTrue(fired["fired"], label)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertIn(
                        "the calling session is not the one trust was "
                        "granted to; revoke and grant again", err)
                    self.assertEqual(
                        world.calls_for(["agent", "send-keys"]), [])
                    world.reset_calls()
                    with mock.patch.object(
                            routing.hao, "_settled_status",
                            return_value=("idle", True)):
                        rc2, out2, err2 = self.run_world(
                            world, ["stop", "w2:p9", "--machine", "lab",
                                    "--json"], env=self.coord_env())
                    self.assertEqual(rc2, 0, (out2, err2))
                    keys = world.calls_for(["agent", "send-keys"])
                    self.assertEqual([c[-1] for c in keys],
                                     ["esc", "ctrl+c"])

    def test_caller_self_query_regrant_rejected_for_ask_and_release(self):
        cases = (
            ("ask_pane_get", "ask", ["pane", "get", "w1:p1"]),
            ("ask_agent_get", "ask", ["agent", "get", "w1:p1"]),
            ("release_pane_get", "release", ["pane", "get", "w1:p1"]),
            ("release_agent_get", "release", ["agent", "get", "w1:p1"]),
        )
        for label, command, prefix in cases:
            with self.subTest(case=label):
                with self.lock_root():
                    self.reset_state()
                    world = (self.trusted_pair() if command == "ask"
                             else self.low_target_world())
                    fired = self.install_hook(
                        world,
                        lambda call, m, _p=prefix: call[:len(_p)] == _p,
                        lambda: self.revoke_and_regrant(world), nth=1)
                    argv = (self.sensitive_by_name_argv()
                            if command == "ask"
                            else ["release", "formatcheck", "ready",
                                  "--json"])
                    rc, out, err = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertTrue(fired["fired"], label)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertIn(
                        "the calling session is not the one trust was granted "
                        "to; revoke and grant again", err)
                    self.assert_no_artifacts(world)
                    rc2, out2, err2 = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertEqual(rc2, 0, (out2, err2))
                    self.assertEqual(self.prompt_count(world), 1)

    def test_ask_inline_wait_uses_outer_entry(self):
        with self.lock_root():
            self.reset_state()
            world = self.trusted_pair()
            fired = self.install_hook(
                world,
                lambda call, m: call[:2] == ["agent", "prompt"],
                lambda: self.revoke_and_regrant(world), nth=1)
            rc, out, err = self.run_world(
                world,
                ["ask", "w1:p2", "--classification", "sensitive",
                 "--wait", "--intent", "inspect_failure",
                 "--ref", "ref://local-readonly/demo-batch-07",
                 "--timeout", "2", "--json"],
                env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("not the one trust was granted to", err)
            self.assertEqual(self.prompt_count(world), 1)

    def test_management_and_clean_self_query_regrant_rejected(self):
        for command in ("cancel", "abort", "clean"):
            with self.subTest(command=command):
                with self.lock_root():
                    world, sid = self.prepare_protected_world()
                    path = os.path.join(self.state, sid + ".json")
                    with open(path, "rb") as fh:
                        before = fh.read()
                    fired = self.install_hook(
                        world,
                        lambda call, m: call[:3] == ["pane", "get", "w1:p1"],
                        lambda: self.revoke_and_regrant(world), nth=1)
                    argv = (["clean", "--json"] if command == "clean"
                            else [command, sid, "--json"])
                    terminate = mock.Mock()
                    with mock.patch.object(
                            routing.hao, "_terminate_pids", terminate):
                        rc, out, err = self.run_world(
                            world, argv, env=self.coord_env())
                    self.assertTrue(fired["fired"], command)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertIn(
                        "the calling session is not the one trust was "
                        "granted to; revoke and grant again", err)
                    terminate.assert_not_called()
                    self.assertEqual(
                        world.calls_for(["agent", "send-keys"]), [])
                    self.assertEqual(
                        ledger_module().Ledger().get(sid)["status"],
                        "running")
                    with open(path, "rb") as fh:
                        self.assertEqual(fh.read(), before)
                    world.reset_calls()
                    rc2, out2, err2 = self.run_world(
                        world, argv, env=self.coord_env())
                    self.assertEqual(rc2, 0, (out2, err2))

    def test_entry_state_absent_granted_mid_command_rejected(self):
        for case in ("missing_file", "missing_record"):
            with self.subTest(case=case):
                with self.lock_root():
                    self.reset_state()
                    world = self.trusted_pair()
                    world.agent("w1:p2")["agent_status"] = "working"
                    saved = json.loads(json.dumps(self.binding_table()))
                    caller_record = json.loads(json.dumps(
                        saved["bindings"]["local|w1:p1"]))
                    ledger = ledger_module()
                    binding_path = self.binding_path()
                    if case == "missing_file":
                        os.remove(binding_path)

                        def restore():
                            ledger.write_trust_bindings(
                                json.loads(json.dumps(saved)))
                    else:
                        part = json.loads(json.dumps(saved))
                        part["bindings"].pop("local|w1:p1")
                        ledger.write_trust_bindings(part)

                        def restore():
                            current = ledger.load_trust_bindings()
                            current["bindings"]["local|w1:p1"] = \
                                json.loads(json.dumps(caller_record))
                            ledger.write_trust_bindings(current)
                    fired = self.install_hook(
                        world,
                        lambda call, m: call[:2] == ["pane", "list"],
                        restore, nth=1)
                    with mock.patch.object(
                            routing.hao, "_settled_status",
                            return_value=("idle", True)):
                        rc, out, err = self.run_world(
                            world, ["stop", "raven", "--json"],
                            env=self.coord_env())
                    self.assertTrue(fired["fired"], case)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_TRUST_AUTHORITY")
                    self.assertIn("without a recorded session binding", err)
                    self.assertEqual(
                        world.calls_for(["agent", "send-keys"]), [])
                    world.reset_calls()
                    with mock.patch.object(
                            routing.hao, "_settled_status",
                            return_value=("idle", True)):
                        rc2, out2, err2 = self.run_world(
                            world, ["stop", "raven", "--json"],
                            env=self.coord_env())
                    self.assertEqual(rc2, 0, (out2, err2))
                    keys = world.calls_for(["agent", "send-keys"])
                    self.assertEqual([c[-1] for c in keys],
                                     ["esc", "ctrl+c"])

    def test_entry_state_invalid_repaired_mid_command_rejected(self):
        with self.lock_root():
            self.reset_state()
            world = self.trusted_pair()
            world.agent("w1:p2")["agent_status"] = "working"
            saved = json.loads(json.dumps(self.binding_table()))
            binding_path = self.binding_path()
            with open(binding_path, "w", encoding="utf-8") as fh:
                fh.write("{corrupt")
            os.chmod(binding_path, 0o600)
            ledger = ledger_module()
            fired = self.install_hook(
                world,
                lambda call, m: call[:2] == ["pane", "list"],
                lambda: ledger.write_trust_bindings(
                    json.loads(json.dumps(saved))), nth=1)
            with mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)):
                rc, out, err = self.run_world(
                    world, ["stop", "raven", "--json"],
                    env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("trust binding record cannot be read", err)
            self.assertEqual(world.calls_for(["agent", "send-keys"]), [])
            self.assertEqual(self.binding_table(), saved)
            world.reset_calls()
            with mock.patch.object(
                    routing.hao, "_settled_status",
                    return_value=("idle", True)):
                rc2, out2, err2 = self.run_world(
                    world, ["stop", "raven", "--json"],
                    env=self.coord_env())
            self.assertEqual(rc2, 0, (out2, err2))
            keys = world.calls_for(["agent", "send-keys"])
            self.assertEqual([c[-1] for c in keys], ["esc", "ctrl+c"])

    def test_nested_cli_revoke_regrant_keeps_outer_entry(self):
        with self.lock_root():
            self.reset_state()
            world = self.trusted_pair()
            old_grant = self.binding_table()["bindings"]["local|w1:p1"][
                "grant_id"]
            nested = {}

            def nested_revoke_regrant():
                allow = lambda *args, **kwargs: None
                rc1, out1, err1 = self.run_with_gate(
                    world,
                    ["name", "w1:p1", "cedar", "--role", "techlead",
                     "--untrusted", "--json"],
                    allow, env={"HERDR_PANE_ID": None})
                rc2, out2, err2 = self.run_with_gate(
                    world,
                    ["name", "w1:p1", "cedar", "--role", "techlead",
                     "--trusted", "--json"],
                    allow, env={"HERDR_PANE_ID": None})
                nested["rc"] = (rc1, rc2)
                nested["text"] = (out1, out2, err1, err2)

            fired = self.install_hook(
                world,
                lambda call, m: call[:2] == ["pane", "list"],
                nested_revoke_regrant, nth=1)
            argv = self.sensitive_by_name_argv()
            rc, out, err = self.run_world(
                world, argv, env=self.coord_env())
            self.assertTrue(fired["fired"])
            self.assertEqual(nested["rc"], (0, 0), nested["text"])
            new_grant = self.binding_table()["bindings"]["local|w1:p1"][
                "grant_id"]
            self.assertNotEqual(new_grant, old_grant)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("the calling session is not the one trust was "
                          "granted to; revoke and grant again", err)
            self.assert_no_artifacts(world)
            rc2, out2, err2 = self.run_world(
                world, argv, env=self.coord_env())
            self.assertEqual(rc2, 0, (out2, err2))
            self.assertEqual(self.prompt_count(world), 1)

    def test_status_show_trust_generation_change_display_rules(self):
        for label, cmd, env, own in (
                ("cross_seat", "status", self.coord_env(), False),
                ("cross_seat_alias", "st", self.coord_env(), False),
                ("self_check", "status", {"HERDR_PANE_ID": "w1:p2"}, True)):
            with self.subTest(case=label):
                self.reset_state()
                world = self.trusted_pair()
                if own:
                    action = lambda: self.revoke_and_regrant(
                        world, "w1:p2", stripped="hao-raven-analyst",
                        restored="hao-raven-analyst-#trusted")
                else:
                    action = lambda: self.revoke_and_regrant(world)
                fired = self.install_hook(
                    world,
                    lambda call, m: call[:3] == ["agent", "get", "w1:p2"],
                    action, nth=1)
                rc, out, err = self.run_world(
                    world, [cmd, "w1:p2", "--show-trust", "--json"],
                    env=env)
                self.assertTrue(fired["fired"], label)
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                if own:
                    self.assertEqual(data["binding"], "active")
                    self.assertNotIn("binding_hint", data)
                else:
                    self.assertNotIn("binding", data)
                    self.assertNotIn("binding_hint", data)

    def test_status_without_show_trust_hides_details_after_regrant(self):
        for timing, prefix in (
                ("resolve_pane_list", ["pane", "list"]),
                ("resolve_agent_list", ["agent", "list"])):
            with self.subTest(timing=timing):
                self.reset_state()
                world, sid = self.prepare_protected_world()
                binding_before = json.loads(json.dumps(self.binding_table()))
                path = os.path.join(self.state, sid + ".json")
                with open(path, "rb") as fh:
                    record_before = fh.read()
                fired = self.install_hook(
                    world,
                    lambda call, m, _p=prefix: call[:len(_p)] == _p,
                    lambda: self.revoke_and_regrant(world), nth=1)
                lock = mock.Mock(
                    side_effect=AssertionError("status must be read-only"))
                with mock.patch.object(hao, "_trust_mutation_lock", lock):
                    rc, out, err = self.run_world(
                        world, ["status", "raven", "--json"],
                        env=self.coord_env())
                lock.assert_not_called()
                self.assertTrue(fired["fired"], timing)
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                self.assertEqual(data["pane_id"], "w1:p2")
                self.assertEqual(data["processes"]["count"], 0)
                self.assertEqual(data["processes"]["items"], [])
                self.assertEqual(data["waiters"], [])
                self.assertEqual(data["tasks"]["running"], [])
                self.assertNotIn("binding", data)
                self.assertNotIn("binding_hint", data)
                self.assertNotIn(sid, out)
                self.assertNotIn("next", data)
                self.assertEqual(
                    ledger_module().Ledger().get(sid)["status"], "running")
                with open(path, "rb") as fh:
                    self.assertEqual(fh.read(), record_before)
                after_binding = self.binding_table()
                self.assertEqual(
                    sorted(after_binding["bindings"]),
                    sorted(binding_before["bindings"]))
                self.assertNotEqual(
                    after_binding["bindings"]["local|w1:p1"]["grant_id"],
                    binding_before["bindings"]["local|w1:p1"]["grant_id"])
                self.assertEqual(
                    after_binding["bindings"]["local|w1:p2"],
                    binding_before["bindings"]["local|w1:p2"])
                rc2, out2, err2 = self.run_world(
                    world, ["status", "raven", "--json"],
                    env=self.coord_env())
                self.assertEqual(rc2, 0, (out2, err2))
                data2 = json.loads(out2.strip())
                self.assertEqual(
                    [t["shortid"] for t in data2["tasks"]["running"]],
                    [sid])
                self.assertNotIn("binding", data2)
                self.assertNotIn("binding_hint", data2)

    def test_remote_same_pane_id_target_side_not_restricted(self):
        self.reset_state()
        world = World(
            seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"}],
            remote_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            remote_agents=[
                {"pane_id": "w1:p1", "name": "raven",
                 "agent_status": "idle"}],
            widths={("lab", "w1:p1"): 112})
        world.seed_fixture = False
        table = self.binding_table()
        self.assertEqual(sorted(table["bindings"]),
                         ["local|w1:p1", "machine:lab|w1:p1"])
        rc, out, err = self.run_world(
            world,
            ["ask", "w1:p1", "--machine", "lab", "--classification",
             "sensitive", "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/demo-batch-07", "--json"],
            env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.prompt_count(world), 1)
        calls = world.prompt_calls()
        self.assertEqual(calls[0][0], "lab")
        self.assertEqual(calls[0][1], "w1:p1")
        data = json.loads(out.strip())
        rec = ledger_module().Ledger().get(data["shortid"])
        self.assertEqual(rec["caller_grant_id"],
                         table["bindings"]["local|w1:p1"]["grant_id"])
        self.assertEqual(rec["target_grant_id"],
                         table["bindings"]["machine:lab|w1:p1"]["grant_id"])

    def test_status_entry_capture_absent_table_skips_binding_read(self):
        self.reset_state()
        world = World(
            local_panes=[
                {"pane_id": "w2:p1", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w2:p1", "name": "alder",
                 "agent_status": "idle"}],
            widths={"w2:p1": 112})
        world.seed_fixture = False
        led = ledger_module()
        with mock.patch.object(led, "load_trust_bindings",
                               side_effect=AssertionError("no table read")):
            rc, out, err = self.run_world(
                world, ["status", "w2:p1", "--show-trust", "--json"],
                env={"HERDR_PANE_ID": "w2:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["binding"], "absent")
        self.assertEqual(
            [a[:3] for _m, a in world.calls],
            [("agent", "get", "w2:p1"), ("pane", "get", "w2:p1")])

    def test_ordinary_commands_binding_table_read_rules(self):
        world = World(
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch", "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "alder", "agent_status": "idle"},
            ],
            widths={"w1:p2": 112})
        world.seed_fixture = False
        led = ledger_module()

        def _fresh_state(with_table):
            shutil.rmtree(self.state, ignore_errors=True)
            os.makedirs(self.state, mode=0o700, exist_ok=True)
            os.chmod(self.state, 0o700)
            if with_table:
                led.write_trust_bindings(
                    {"schema_version": 1, "salt": "0" * 64, "bindings": {}})

        _fresh_state(True)
        with mock.patch.object(led, "load_trust_bindings",
                               side_effect=AssertionError("no read")), \
                mock.patch.object(led, "write_trust_bindings",
                                  side_effect=AssertionError("no write")):
            for argv, extra in (
                    (["name", "w1:p2", "cedar", "--json"], {}),
                    (["list", "--json"], {}),
                    (["doctor", "--json"], {"HERDR_ENV": "1"})):
                with self.subTest(argv=argv[0]):
                    env = {"HERDR_PANE_ID": "w1:p1", **extra}
                    rc, out, err = self.run_world(world, argv, env=env)
                    if argv[0] == "doctor":
                        self.assertIn(rc, (0, 8), (out, err))
                        self.assertIn("checks", json.loads(out.strip()))
                    else:
                        self.assertEqual(rc, 0, (out, err))

        for cmd_argv in (["ask", "w1:p2", "hello", "--mode", "sentinel", "--json"],
                         ["say", "w1:p2", "hello", "--json"]):
            with self.subTest(bare=cmd_argv[0]):
                _fresh_state(True)
                with mock.patch.object(led, "write_trust_bindings",
                                       side_effect=AssertionError("no write")):
                    with mock.patch.object(led, "load_trust_bindings",
                                           wraps=led.load_trust_bindings) as loader:
                        rc, out, err = self.run_world(
                            world, cmd_argv, env={"HERDR_PANE_ID": "w1:p1"})
                        self.assertEqual(rc, 0, (out, err))
                        self.assertEqual(loader.call_count, 1,
                                         (cmd_argv[0], loader.call_count))
            def _seq(calls):
                return [(c[1][:3] if c[1][:2] == ("agent", "prompt") else c[1])
                        for c in calls]
            _fresh_state(True)
            world.reset_calls()
            rc1, out1, err1 = self.run_world(
                world, cmd_argv, env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc1, 0, (out1, err1))
            with_table_seq = _seq(world.calls)
            _fresh_state(False)
            world.reset_calls()
            rc2, out2, err2 = self.run_world(
                world, cmd_argv, env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc2, 0, (out2, err2))
            no_table_seq = _seq(world.calls)
            self.assertGreater(len(with_table_seq), 0)
            self.assertEqual(with_table_seq, no_table_seq)


if __name__ == "__main__":
    unittest.main()
