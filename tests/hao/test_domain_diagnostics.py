"""Wave 4: trust-domain status and doctor diagnostics (issue #48)."""
import copy
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

import test_boundary_routing as R
import test_issue43_default_and_cross_tier as T43

hao = T43.hao
ledger_module = lambda: hao._load_module("hao_ledger", "ledger.py")  # noqa: E731

BASELINE_CHECKS = [
    "profile_reachable",
    "trusted_labels_and_presence",
    "trusted_pane_width_ge_80",
    "read_source_recent_unwrapped",
    "egress_config_valid",
    "session_audit_writable",
    "os_profile_isolation",
]
REASON_CODES = {
    "ready", "caller_required", "caller_unbound", "target_unbound",
    "session_changed", "revoked", "route_denied",
    "enhanced_contract_required", "mode_invalid",
    "remote_profile_unavailable", "receipt_not_paired",
    "domain_mismatch", "unverified",
}
REPAIR_SIDES = {"caller", "target", "domain", "channel", "none"}
COMM_KEYS = {
    "mode", "route", "can_say", "can_ask", "say_reason", "ask_reason",
    "repair_side", "transport", "evidence",
}


def _digest(salt, key, value):
    raw = salt + "\0" + "hao-trust-binding\0" + "v1" + "\0" + key + \
        "\0session.value.id\0" + value
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class DiagnosticsCase(T43.Issue43Case):
    def fresh_world(self, world=None):
        self.reset_state()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        w = world if world is not None else T43._world_three()
        w.seed_fixture = True
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}):
            os.environ.pop("HERDR_PANE_ID", None)
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            R._seed_fixture_bindings(w)
        w.seed_fixture = False
        return w

    def unseeded_world(self):
        self.reset_state()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        w = T43._world_three()
        w.seed_fixture = False
        # remove any bindings written by World(seed_fixture=True) ctor
        self.reset_state()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        return w

    def status(self, world, target, caller="w1:p1", extra_env=None,
               extra_args=None, text=False):
        argv = ["status", target, "--show-trust"]
        if extra_args:
            argv.extend(extra_args)
        if text:
            argv.append("--text")
        else:
            argv.append("--json")
        env = {"HERDR_PANE_ID": caller, "HAO_EGRESS_CONFIG": None}
        if extra_env:
            env.update(extra_env)
        return self.run_world(world, argv, env=env)

    def json_payload(self, out, err):
        lines = [ln for ln in (out or "").strip().splitlines() if ln.strip()]
        if not lines:
            lines = [ln for ln in (err or "").strip().splitlines()
                     if ln.strip()]
        self.assertTrue(lines, (out, err))
        try:
            return json.loads(lines[-1])
        except Exception as exc:
            self.fail(f"no JSON payload: {exc!r}: out={out!r} err={err!r}")

    def doctor_boundary(self, world, extra_env=None):
        env = {"HERDR_ENV": "1", "HERDR_PANE_ID": None,
               "HAO_EGRESS_CONFIG": None}
        if extra_env:
            env.update(extra_env)
        ok_run = mock.Mock(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(hao.subprocess, "run", return_value=ok_run):
            rc, out, err = self.run_world(
                world, ["doctor", "--boundary", "--json"], env=env)
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertIn("boundary", data)
        return data["boundary"]

    def binding_table(self):
        return ledger_module().load_trust_bindings()

    def remove_binding(self, key):
        table = self.binding_table()
        self.assertIn(key, table.get("bindings", {}))
        del table["bindings"][key]
        ledger_module().write_trust_bindings(table)

    def binding_grant(self, key):
        table = self.binding_table()
        self.assertIn(key, table.get("bindings", {}))
        return table["bindings"][key]["grant_id"]

    def write_legacy_table(self, pane="w1:p4", name="lumen", role="developer",
                           grant_id="d" * 32, salt="8" * 64,
                           session_value=None, bad_grant=False):
        key = "local|" + pane
        if session_value is None:
            session_value = "sess-" + pane.replace(":", "_")
        gid = grant_id
        if bad_grant:
            gid = "not-a-grant"
        rec = {
            "grant_id": gid, "machine": "local", "pane_id": pane,
            "name": name, "role": role, "agent_kind": "claude",
            "anchor_kind": "session",
            "session": {
                "agent": "claude", "kind": "id",
                "source": "herdr:claude",
                "value": _digest(salt, key, session_value),
            },
            "terminal": None, "granted_by": "human",
            "granted_at": "2026-12-25T00:00:00Z",
        }
        table = {"schema_version": 1, "salt": salt,
                 "bindings": {key: rec}}
        path = os.path.join(self.state, ".trust-bindings")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(table, fh)
        os.chmod(path, 0o600)
        return path

    def write_pairings(self, root_domain, command, self_peer="peer-a"):
        cfg = {
            "version": 1, "self_peer": self_peer,
            "remotes": {"lab": {"peer": "pair-chan", "command": command,
                                "timeout_s": 8}},
            "origins": {},
        }
        path = os.path.join(root_domain, "receipt-pairings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        os.chmod(path, 0o600)
        return path

    def make_remote_fixture(self):
        pane_local = {
            "pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
            "agent": "claude", "cwd": "repo",
            "terminal_id": "term-w1_p1",
            "agent_session": {"source": "herdr:claude", "agent": "claude",
                              "kind": "id", "value": "sess-w1_p1"},
        }
        agent_local = {
            "pane_id": "w1:p1", "name": "cedar", "agent": "claude",
            "agent_status": "idle", "terminal_id": "term-w1_p1",
            "agent_session": {"source": "herdr:claude", "agent": "claude",
                              "kind": "id", "value": "sess-w1_p1"},
        }
        pane_remote = {
            "pane_id": "w2:p9", "label": "hao-raven-analyst-#trusted",
            "agent": "claude", "cwd": "repo",
            "terminal_id": "term-w2_p9",
            "agent_session": {"source": "herdr:claude", "agent": "claude",
                              "kind": "id", "value": "sess-w2_p9"},
        }
        agent_remote = {
            "pane_id": "w2:p9", "name": "raven", "agent": "claude",
            "agent_status": "idle", "terminal_id": "term-w2_p9",
            "agent_session": {"source": "herdr:claude", "agent": "claude",
                              "kind": "id", "value": "sess-w2_p9"},
        }
        world = R.World(
            seed_fixture=False, local_panes=[pane_local],
            local_agents=[agent_local], remote_panes=[pane_remote],
            remote_agents=[agent_remote],
            profiles=[{"id": "lab", "label": "lab", "enabled": True}],
            widths={("lab", "w2:p9"): 120, "w1:p1": 120})
        salt = "5" * 64
        local_key = "local|w1:p1"
        remote_key = "machine:lab|w2:p9"
        table = {
            "schema_version": 1, "salt": salt,
            "bindings": {
                local_key: {
                    "grant_id": "1" * 32, "machine": "local",
                    "pane_id": "w1:p1", "name": "cedar",
                    "role": "techlead", "agent_kind": "claude",
                    "anchor_kind": "session",
                    "session": {
                        "agent": "claude", "kind": "id",
                        "source": "herdr:claude",
                        "value": _digest(salt, local_key, "sess-w1_p1"),
                    },
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z",
                },
                remote_key: {
                    "grant_id": "2" * 32, "machine": "machine:lab",
                    "pane_id": "w2:p9", "name": "raven",
                    "role": "analyst", "agent_kind": "claude",
                    "anchor_kind": "session",
                    "session": {
                        "agent": "claude", "kind": "id",
                        "source": "herdr:claude",
                        "value": _digest(salt, remote_key, "sess-w2_p9"),
                    },
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z",
                },
            },
        }
        ledger_module().write_trust_bindings(table)
        return world

    def test_status_local_peer_active_and_route_crosscheck(self):
        world = self.fresh_world()
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("binding"), "active")
        self.assertEqual(data.get("effective_trust"), "trusted")
        self.assertEqual(data.get("trust_state"), "active")
        self.assertEqual(data.get("caller_binding"), "active")
        self.assertEqual(data.get("legacy_review"), "none")
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertEqual(set(comm), COMM_KEYS)
        self.assertEqual(comm.get("mode"), "default")
        self.assertEqual(comm.get("route"), "local_peer")
        self.assertIs(comm.get("can_say"), True)
        self.assertIs(comm.get("can_ask"), True)
        self.assertEqual(comm.get("say_reason"), "ready")
        self.assertEqual(comm.get("ask_reason"), "ready")
        self.assertEqual(comm.get("repair_side"), "none")
        self.assertEqual(comm.get("transport"), "local")
        self.assertEqual(comm.get("evidence"), "checked")
        self.assertIn(comm.get("say_reason"), REASON_CODES)
        self.assertIn(comm.get("ask_reason"), REASON_CODES)
        self.assertIn(comm.get("repair_side"), REPAIR_SIDES)
        # real ask/say from A to C succeed in same fixture
        rc_a, out_a, err_a = self.run_env(
            world, ["ask", "w1:p3", "local peer task", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0, (out_a, err_a))
        rc_s, out_s, err_s = self.run_env(
            world, ["say", "w1:p3", "local peer note", "--json"], "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))

    def test_status_target_unbound_and_caller_unbound_directions(self):
        world = self.fresh_world()
        self.remove_binding("local|w1:p4")
        # A inspects B: target B unbound in D
        rc, out, err = self.status(world, "w1:p4", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("binding"), "unbound")
        self.assertEqual(data.get("caller_binding"), "active")
        self.assertEqual(data.get("legacy_review"), "none")
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "target_unbound")
        self.assertEqual(comm.get("repair_side"), "target")
        self.assertIs(comm.get("can_say"), False)
        self.assertEqual(comm.get("say_reason"), "target_unbound")
        # B calls status C with B unbound: caller issue reported
        rc, out, err = self.status(world, "w1:p3", caller="w1:p4")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("caller_binding"), "unbound")
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "caller_unbound")
        self.assertEqual(comm.get("repair_side"), "caller")
        self.assertIs(comm.get("can_say"), False)
        self.assertEqual(comm.get("say_reason"), "caller_unbound")
        # B inspecting itself (own pane) also reports caller state
        rc, out, err = self.status(world, "w1:p4", caller="w1:p4")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("caller_binding"), "unbound")
        self.assertIn("communication", data)
        self.assertEqual(data["communication"].get("ask_reason"),
                         "caller_unbound")
        self.assertEqual(data["communication"].get("repair_side"), "caller")
        # real ask from B to C refuses; A to C succeeds
        rc_b, out_b, err_b = self.run_env(
            world, ["ask", "w1:p3", "unbound caller task", "--json"],
            "w1:p4")
        self.assertNotEqual(rc_b, 0, (out_b, err_b))
        rc_a, out_a, err_a = self.run_env(
            world, ["ask", "w1:p3", "bound caller task", "--json"], "w1:p1")
        self.assertEqual(rc_a, 0, (out_a, err_a))

    def test_status_restricted_viewer_omits_target_diagnostics(self):
        world = self.fresh_world()
        rc, out, err = self.status(world, "w1:p3", caller="w1:p2")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertNotIn("binding", data)
        self.assertNotIn("binding_hint", data)
        self.assertNotIn("communication", data)
        self.assertNotIn("legacy_review", data)
        self.assertIn(data.get("caller_binding"),
                      {"human", "unbound", "active", "changed", "revoked",
                       "suspended", "cleanup", "invalid", "unknown"})
        # real low->high ask still refused
        rc_l, out_l, err_l = self.run_env(
            world, ["ask", "w1:p3", "low to high task", "--json"], "w1:p2")
        self.assertEqual(rc_l, 11, (out_l, err_l))

    def test_status_legacy_review_never_authorizes_and_is_readonly(self):
        world = self.fresh_world()
        self.remove_binding("local|w1:p4")
        legacy_path = self.write_legacy_table()
        with open(legacy_path, "rb") as fh:
            before = fh.read()
        st_before = os.stat(legacy_path)
        rc, out, err = self.status(world, "w1:p4", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("legacy_review"), "verified_candidate")
        self.assertIn("communication", data)
        self.assertIs(data["communication"].get("can_ask"), False)
        self.assertEqual(data["communication"].get("ask_reason"),
                         "target_unbound")
        self.assertEqual(data["communication"].get("repair_side"), "target")
        with open(legacy_path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        st_after = os.stat(legacy_path)
        self.assertEqual(st_before.st_mtime_ns, st_after.st_mtime_ns)
        # malformed/mismatched session -> conflict
        self.write_legacy_table(session_value="sess-other-session")
        rc, out, err = self.status(world, "w1:p4", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("legacy_review"), "conflict")
        # revoked legacy candidate -> needs_confirmation
        self.write_legacy_table(grant_id="e" * 32)
        ledger_module().record_revoked_grant("e" * 32)
        rc, out, err = self.status(world, "w1:p4", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("legacy_review"), "needs_confirmation")
        self.assertIs(data["communication"].get("can_ask"), False)
        # no legacy file -> none
        os.remove(legacy_path)
        rc, out, err = self.status(world, "w1:p4", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.json_payload(out, err).get("legacy_review"),
                         "none")

    def test_status_cross_task_dir_consistency(self):
        world = self.fresh_world()
        rc1, out1, err1 = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc1, 0, (out1, err1))
        data1 = self.json_payload(out1, err1)
        t2 = os.path.join(self.tmp.name, "t2", "hao", "tasks")
        os.makedirs(t2, mode=0o700, exist_ok=True)
        os.chmod(t2, 0o700)
        rc2, out2, err2 = self.status(
            world, "w1:p3", caller="w1:p1",
            extra_env={"HAO_STATE_DIR": t2})
        self.assertEqual(rc2, 0, (out2, err2))
        data2 = self.json_payload(out2, err2)
        self.assertEqual(data1.get("binding"), "active")
        self.assertEqual(data2.get("binding"), "active")
        self.assertEqual(data1.get("caller_binding"), "active")
        self.assertEqual(data2.get("caller_binding"), "active")
        self.assertEqual(data1.get("legacy_review"), "none")
        self.assertEqual(data2.get("legacy_review"), "none")
        self.assertEqual(data1.get("communication"),
                         data2.get("communication"))

    def test_status_session_changed_and_revoked_reasons(self):
        world = self.fresh_world()
        original = dict(world.agent("w1:p3")["agent_session"])
        self.change_session(world, "w1:p3", value="sess-LEAK-changed")
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("binding"), "changed")
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "session_changed")
        self.assertEqual(comm.get("repair_side"), "target")
        self.assertIs(comm.get("can_say"), False)
        world.agent("w1:p3")["agent_session"] = dict(original)
        world.pane("w1:p3")["agent_session"] = dict(original)
        # target revoked grant tombstone
        grant = self.binding_grant("local|w1:p3")
        ledger_module().record_revoked_grant(grant)
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "revoked")
        self.assertEqual(comm.get("repair_side"), "target")
        self.assertNotIn(grant, out + err)

    def test_status_caller_revoked_and_enhanced_route_reasons(self):
        world = self.fresh_world()
        grant = self.binding_grant("local|w1:p1")
        ledger_module().record_revoked_grant(grant)
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("caller_binding"), "revoked")
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "revoked")
        self.assertEqual(comm.get("repair_side"), "caller")
        self.assertNotIn(grant, out + err)

        world2 = self.fresh_world()
        # activate persisted enhanced state in D
        egress = {
            "mode": "enhanced",
            "config": {
                "schema_version": 1, "revision": 1,
                "contract_id": "c-test-v1",
                "expires_at": "2099-12-22T00:00:00Z",
                "allowed_recipients": ["birch"], "deny_terms": [],
                "release_tickets": [],
            },
            "tickets": {}, "slots": {}, "groups": {}, "threads": {},
            "scope_usage": {},
        }
        egress_path = os.path.join(self.trust_dir(), ".boundary-egress")
        with open(egress_path, "w", encoding="utf-8") as fh:
            json.dump(egress, fh)
        os.chmod(egress_path, 0o600)
        try:
            rc, out, err = self.status(world2, "w1:p3", caller="w1:p1")
            self.assertEqual(rc, 0, (out, err))
            data = self.json_payload(out, err)
            self.assertIn("communication", data)
            comm = data["communication"]
            self.assertEqual(comm.get("mode"), "enhanced")
            self.assertIs(comm.get("can_ask"), False)
            self.assertEqual(comm.get("ask_reason"),
                             "enhanced_contract_required")
            self.assertEqual(comm.get("repair_side"), "domain")
            self.assertIs(comm.get("can_say"), False)
            rc_a, out_a, err_a = self.run_env(
                world2, ["ask", "w1:p3", "enhanced peer task", "--json"],
                "w1:p1")
            self.assertNotEqual(rc_a, 0, (out_a, err_a))
        finally:
            os.remove(egress_path)

    def test_status_remote_peer_pairing_and_never_spawns_command(self):
        self.reset_state()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        world = self.make_remote_fixture()
        sentinel = os.path.join(self.tmp.name, "pairing_spawned.sentinel")
        script = os.path.join(self.tmp.name, "pairing_cmd.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import sys\nopen(sys.argv[1], 'a').write('x')\n")
        rc, out, err = self.status(
            world, "w2:p9", caller="w1:p1",
            extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertEqual(data.get("binding"), "active")
        self.assertEqual(data.get("caller_binding"), "active")
        self.assertEqual(data.get("legacy_review"), "none")
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertEqual(comm.get("route"), "remote_peer")
        self.assertIs(comm.get("can_say"), True)
        self.assertEqual(comm.get("say_reason"), "ready")
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "receipt_not_paired")
        self.assertEqual(comm.get("repair_side"), "channel")
        self.assertEqual(comm.get("transport"), "unavailable")
        # real remote peer say succeeds in same fixture
        rc_s, out_s, err_s = self.run_env(
            world, ["say", "w2:p9", "remote peer note", "--machine", "lab",
                    "--json"], "w1:p1")
        self.assertEqual(rc_s, 0, (out_s, err_s))

        self.write_pairings(
            self.trust_dir(), [sys.executable, script, sentinel,
                               "/private/pairing/arg-marker-551"])
        rc, out, err = self.status(
            world, "w2:p9", caller="w1:p1",
            extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertEqual(comm.get("transport"), "paired")
        self.assertIs(comm.get("can_ask"), True)
        self.assertEqual(comm.get("ask_reason"), "ready")
        self.assertEqual(comm.get("repair_side"), "none")
        self.assertEqual(comm.get("evidence"), "checked")
        self.assertIs(comm.get("can_say"), True)
        self.assertEqual(comm.get("say_reason"), "ready")
        self.assertFalse(os.path.exists(sentinel),
                         "status must never execute pairing command")

    def test_status_remote_profile_unavailable_and_pairing_invalid(self):
        self.reset_state()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        world = self.make_remote_fixture()
        # agent get fails while pane get still succeeds
        orig_fake = world.fake

        def broken_agent(args, machine=None):
            if list(args)[:2] == ["agent", "get"] and machine == "lab":
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            return orig_fake(args, machine)

        world.fake = broken_agent
        rc, out, err = self.status(
            world, "w2:p9", caller="w1:p1",
            extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_ask"), False)
        self.assertIn(comm.get("ask_reason"),
                      ("remote_profile_unavailable", "unverified"))
        self.assertEqual(comm.get("evidence"), "unverified")
        world.fake = orig_fake
        # invalid pairing config file -> ask not paired, no RPC spawn
        sentinel = os.path.join(self.tmp.name, "invalid_pairing.sentinel")
        script = os.path.join(self.tmp.name, "pairing_cmd2.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import sys\nopen(sys.argv[1], 'a').write('x')\n")
        p = self.write_pairings(self.trust_dir(),
                                [sys.executable, script, sentinel])
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("{bad json")
        rc, out, err = self.status(
            world, "w2:p9", caller="w1:p1",
            extra_args=["--machine", "lab"])
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        self.assertIn("communication", data)
        comm = data["communication"]
        self.assertIs(comm.get("can_ask"), False)
        self.assertEqual(comm.get("ask_reason"), "receipt_not_paired")
        self.assertEqual(comm.get("repair_side"), "channel")
        self.assertEqual(comm.get("transport"), "unavailable")
        self.assertFalse(os.path.exists(sentinel))

    def test_no_marker_leak_in_status_text_json_and_doctor(self):
        world = self.fresh_world()
        # use a distinctive target session marker and matching binding digest
        marker_session = "sess-private-marker-7f3a91"
        for obj in (world.agent("w1:p3"), world.pane("w1:p3")):
            obj["agent_session"]["value"] = marker_session
        salt = self.binding_table()["salt"]
        key = "local|w1:p3"
        table = self.binding_table()
        table["bindings"][key]["session"]["value"] = _digest(
            salt, key, marker_session)
        ledger_module().write_trust_bindings(table)
        # pairings command contains a marker argv; paths contain markers
        trust_root = os.path.join(self.tmp.name, "trust-path-marker-771")
        new_domain = os.path.join(trust_root, "local")
        os.makedirs(new_domain, mode=0o700, exist_ok=True)
        os.chmod(new_domain, 0o700)
        for name in (".domain", ".trust-bindings"):
            src = os.path.join(self.trust_dir(), name)
            shutil.copy2(src, os.path.join(new_domain, name))
            os.chmod(os.path.join(new_domain, name), 0o600)
        sentinel = os.path.join(self.tmp.name, "leak_spawned.sentinel")
        script = os.path.join(self.tmp.name, "leak_cmd.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import sys\nopen(sys.argv[1], 'a').write('x')\n")
        self.write_pairings(
            new_domain, [sys.executable, script, sentinel,
                         "/private/pairing/arg-marker-551"])
        state_root = os.path.join(self.tmp.name, "state-path-marker-882")
        new_state = os.path.join(state_root, "hao", "tasks")
        os.makedirs(new_state, mode=0o700, exist_ok=True)
        os.chmod(new_state, 0o700)
        env = {"HAO_TRUST_DIR": trust_root, "HAO_STATE_DIR": new_state,
               "HERDR_PANE_ID": "w1:p1"}
        grant_ids = [r["grant_id"] for r in
                     table["bindings"].values() if r.get("grant_id")]
        outputs = []
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1",
                                   extra_env=env)
        self.assertEqual(rc, 0, (out, err))
        outputs.append(out + err)
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1",
                                   extra_env=env, text=True)
        self.assertEqual(rc, 0, (out, err))
        outputs.append(out + err)
        b = self.doctor_boundary(world, {"HAO_TRUST_DIR": trust_root,
                                         "HAO_STATE_DIR": new_state})
        self.assertIn("trust_domain", b)
        self.assertIn("remote_receipt", b)
        outputs.append(json.dumps(b))
        markers = [marker_session, "arg-marker-551",
                   "trust-path-marker-771", "state-path-marker-882",
                   salt] + grant_ids
        for text in outputs:
            for marker in markers:
                self.assertNotIn(marker, text)
        self.assertFalse(os.path.exists(sentinel))

    def test_status_and_doctor_are_read_only(self):
        world = self.fresh_world()
        sentinel = os.path.join(self.tmp.name, "ro_spawned.sentinel")
        script = os.path.join(self.tmp.name, "ro_cmd.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import sys\nopen(sys.argv[1], 'a').write('x')\n")
        self.write_pairings(self.trust_dir(),
                            [sys.executable, script, sentinel])

        def snapshot(root):
            out = {}
            if not os.path.isdir(root):
                return out
            for base, _dirs, files in os.walk(root):
                for name in files:
                    path = os.path.join(base, name)
                    rel = os.path.relpath(path, root)
                    st = os.lstat(path)
                    with open(path, "rb") as fh:
                        digest = hashlib.sha256(fh.read()).hexdigest()
                    out[rel] = (digest, stat.S_IMODE(st.st_mode))
            return out

        before_t = snapshot(self.trust_root)
        before_s = snapshot(self.state)
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1", text=True)
        self.assertEqual(rc, 0, (out, err))
        b = self.doctor_boundary(world)
        self.assertIn("checks", b)
        after_t = snapshot(self.trust_root)
        after_s = snapshot(self.state)
        self.assertEqual(before_t, after_t)
        self.assertEqual(before_s, after_s)
        self.assertFalse(os.path.exists(sentinel))

    def test_doctor_boundary_uninitialized_and_initialized(self):
        world = self.unseeded_world()
        b = self.doctor_boundary(world)
        self.assertEqual([c["name"] for c in b["checks"]], BASELINE_CHECKS)
        self.assertEqual(len(b["checks"]), 7)
        for key in ("state", "mode", "scope", "trusted_pane_count", "checks"):
            self.assertIn(key, b)
        self.assertIn("trust_domain", b)
        self.assertIn("remote_receipt", b)
        self.assertEqual(b["trust_domain"], {
            "state": "uninitialized", "migration": "not_required",
            "enhanced_required": False})
        self.assertEqual(b["remote_receipt"], {
            "configured": False, "capability": "unavailable",
            "reason": "no_pairing"})

        world2 = self.fresh_world()
        b2 = self.doctor_boundary(world2)
        self.assertEqual([c["name"] for c in b2["checks"]],
                         BASELINE_CHECKS)
        self.assertEqual(b2["state"], "valid")
        self.assertEqual(b2["trust_domain"]["state"], "ready")
        self.assertEqual(b2["trust_domain"]["migration"], "not_required")
        self.assertIs(b2["trust_domain"]["enhanced_required"], False)
        self.assertEqual(b2["remote_receipt"]["configured"], False)
        self.assertEqual(b2["remote_receipt"]["reason"], "no_pairing")
        # enhanced latch active
        ledger_module().mark_enhanced_required()
        b3 = self.doctor_boundary(world2)
        self.assertEqual(b3["trust_domain"]["state"], "ready")
        self.assertIs(b3["trust_domain"]["enhanced_required"], True)
        # broken D permissions never crash: state blocked
        os.chmod(self.trust_dir(), 0o755)
        try:
            b4 = self.doctor_boundary(world2)
            self.assertEqual(b4["trust_domain"]["state"], "blocked")
            for key in ("state", "migration", "enhanced_required"):
                self.assertIn(key, b4["trust_domain"])
        finally:
            os.chmod(self.trust_dir(), 0o700)

    def test_doctor_boundary_legacy_migration_and_pairing_states(self):
        world = self.unseeded_world()
        self.write_legacy_table()
        b = self.doctor_boundary(world)
        self.assertIn("trust_domain", b)
        self.assertEqual(b["trust_domain"].get("state"), "uninitialized")
        self.assertEqual(b["trust_domain"].get("migration"),
                         "candidates_available")
        # revoked legacy candidate -> review_needed
        self.reset_state()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        self.write_legacy_table(grant_id="e" * 32)
        os.makedirs(self.trust_dir(), mode=0o700, exist_ok=True)
        os.chmod(self.trust_dir(), 0o700)
        revoked_path = os.path.join(self.trust_dir(), ".trust-revoked")
        with open(revoked_path, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "revoked": ["e" * 32]}, fh)
        os.chmod(revoked_path, 0o600)
        b2 = self.doctor_boundary(world)
        self.assertIn("trust_domain", b2)
        self.assertEqual(b2["trust_domain"].get("state"), "uninitialized")
        self.assertEqual(b2["trust_domain"].get("migration"),
                         "review_needed")
        # valid pairing config -> configured/unverified, never runs transport
        world2 = self.fresh_world()
        sentinel = os.path.join(self.tmp.name, "doctor_spawned.sentinel")
        script = os.path.join(self.tmp.name, "doctor_cmd.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import sys\nopen(sys.argv[1], 'a').write('x')\n")
        self.write_pairings(self.trust_dir(),
                            [sys.executable, script, sentinel])
        b3 = self.doctor_boundary(world2)
        self.assertIn("remote_receipt", b3)
        self.assertEqual(b3["remote_receipt"], {
            "configured": True, "capability": "unverified",
            "reason": "configured_transport_unprobed"})
        self.assertFalse(os.path.exists(sentinel))
        # corrupt pairing file -> pairing_config_invalid
        p = os.path.join(self.trust_dir(), "receipt-pairings.json")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("not json")
        b4 = self.doctor_boundary(world2)
        self.assertIn("remote_receipt", b4)
        self.assertEqual(b4["remote_receipt"], {
            "configured": False, "capability": "unavailable",
            "reason": "pairing_config_invalid"})
        self.assertFalse(os.path.exists(sentinel))

    def test_status_without_show_trust_has_no_new_diagnostic_keys(self):
        world = self.fresh_world()
        rc, out, err = self.run_world(
            world, ["status", "w1:p3", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = self.json_payload(out, err)
        for key in ("binding", "caller_binding", "communication",
                    "legacy_review"):
            self.assertNotIn(key, data)

    def test_status_text_mode_appends_diagnostic_lines(self):
        world = self.fresh_world()
        rc, out, err = self.status(world, "w1:p3", caller="w1:p1", text=True)
        self.assertEqual(rc, 0, (out, err))
        lines = out.splitlines()
        self.assertTrue(any(ln.startswith("binding: active") for ln in lines),
                        out)
        self.assertTrue(any(ln.startswith("caller_binding: active")
                            for ln in lines), out)
        self.assertTrue(any(ln.startswith("communication:") for ln in lines),
                        out)
        self.assertTrue(any(ln.startswith("legacy_review: none")
                            for ln in lines), out)
        comm_line = next(ln for ln in lines
                         if ln.startswith("communication:"))
        self.assertIn("say=true", comm_line)
        self.assertIn("ask=true", comm_line)
        self.assertIn("repair_side=none", comm_line)


if __name__ == "__main__":
    unittest.main()
