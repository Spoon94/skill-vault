"""Session-bound trust records: storage, grant, revoke, restore."""

import contextlib
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_trust_marker import FullWorld, TrustCase, hao, run_cli  # noqa: E402

PROFILES = [
    {"id": "m1", "label": "lab", "target": "labhost", "session": "lab",
     "enabled": True},
    {"id": "m2", "label": "lab2", "target": "lab2host", "session": "lab2",
     "enabled": True},
    {"id": "m3", "label": "Build machine", "target": "buildhost",
     "session": "build", "enabled": True},
]

BINDING_NAME = ".trust-bindings"


class BindingCase(TrustCase):
    MANAGED_ENV = {"HERDR_PANE_ID": "w1:p1"}

    def world(self, profiles=True):
        w = FullWorld()
        w.profiles = [dict(p) for p in PROFILES] if profiles else []
        return w

    def ledger(self):
        return hao._load_module("hao_ledger", "ledger.py")

    def trust_dir(self):
        return os.path.join(self.trust_root, "local")

    def binding_path(self):
        return os.path.join(self.trust_dir(), BINDING_NAME)

    def marker_path(self, grant_id):
        return os.path.join(self.trust_dir(),
                            f".trust-pending.{grant_id}")

    def pending_markers(self):
        base = self.trust_dir()
        if not os.path.isdir(base):
            return []
        return sorted(fn for fn in os.listdir(base)
                      if fn.startswith(".trust-pending."))

    def reset_state(self):
        if os.path.islink(self.state) or os.path.isfile(self.state):
            try:
                os.unlink(self.state)
            except OSError:
                pass
        shutil.rmtree(self.state, ignore_errors=True)
        parent = os.path.dirname(self.state)
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)
        shutil.rmtree(self.trust_root, ignore_errors=True)

    @contextlib.contextmanager
    def patched_lock_root(self):
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root, 0o700)
            with mock.patch.object(hao, "_trust_lock_root",
                                   return_value=root):
                yield root

    def load_bindings(self):
        return self.ledger().load_trust_bindings()

    def raw_bindings_text(self):
        with open(self.binding_path(), encoding="utf-8") as fh:
            return fh.read()

    def write_raw(self, text, mode=0o600):
        with open(self.binding_path(), "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(self.binding_path(), mode)

    def run_full(self, world, argv, env=None, patch_gate=None):
        e = dict(self.base_env)
        if env:
            e.update(env)
        if patch_gate is None:
            gate = mock.Mock(
                side_effect=AssertionError("human gate must not run"))
        else:
            gate = patch_gate
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake), \
                mock.patch.object(hao, "_os_process_info",
                                  side_effect=world.os_info), \
                mock.patch.object(hao, "_os_direct_children",
                                  side_effect=world.os_children), \
                mock.patch.object(hao, "_os_process_pane_env_values",
                                  side_effect=world.os_env_values), \
                mock.patch.object(hao, "_trust_gate", gate):
            return run_cli(argv, e)

    def grant_human(self, world, pane="w2:p9", name="raven",
                    role="analyst", extra=()):
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", pane, name, "--role", role, "--trusted", *extra,
                    "--json"], patch_gate=gate)
        return rc, out, err, gate

    def revoke_human(self, world, pane="w2:p9", name="raven",
                     role="analyst", extra=()):
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", pane, name, "--role", role, "--untrusted",
                    *extra, "--json"], patch_gate=gate)
        return rc, out, err, gate

    def delegate(self, world, caller_pane="w1:p1", target_pane="w2:p9",
                 name="birch", role="analyst", extra=()):
        env = {"HERDR_PANE_ID": caller_pane}
        rc, out, err = self.run_full(
            world, ["name", target_pane, name, "--role", role, "--trusted",
                    *extra, "--json"], env=env)
        return rc, out, err

    def assert_no_sensitive(self, *texts):
        for text in texts:
            self.assertNotIn("sess-", text)
            self.assertNotIn("term-", text)

    def valid_record(self, pane="w2:p9", name="raven", role="analyst",
                     kind="claude", anchor="session",
                     session=None, terminal_digest="0" * 64,
                     key=None, grant_id=None, machine="local"):
        rec = {
            "grant_id": grant_id or "a" * 32,
            "machine": machine,
            "pane_id": pane,
            "name": name,
            "role": role,
            "agent_kind": kind,
            "anchor_kind": anchor,
            "session": session,
            "terminal": terminal_digest,
            "granted_by": "human",
            "granted_at": "2026-12-22T00:00:00Z",
        }
        return rec


class TestBindingStorage(BindingCase):
    def test_grant_writes_hashed_binding_with_private_modes(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                                kind="claude", name="alder")
        rc, out, err, gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        gate.assert_called_once()
        self.assertTrue(os.path.isfile(self.binding_path()))
        st = os.lstat(self.trust_dir())
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o700)
        st = os.lstat(self.binding_path())
        self.assertTrue(stat.S_ISREG(st.st_mode))
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
        self.assertEqual(st.st_uid, os.geteuid())
        raw = self.raw_bindings_text()
        self.assertNotIn("sess-w2_p9", raw)
        self.assertNotIn("term-w2_p9", raw)
        table = json.loads(raw)
        self.assertEqual(table["schema_version"], 1)
        self.assertRegex(table["salt"], r"^[0-9a-f]{64}$")
        self.assertEqual(list(table["bindings"]), ["local|w2:p9"])
        rec = table["bindings"]["local|w2:p9"]
        self.assertEqual(rec["machine"], "local")
        self.assertEqual(rec["pane_id"], "w2:p9")
        self.assertEqual(rec["name"], "raven")
        self.assertEqual(rec["role"], "analyst")
        self.assertEqual(rec["agent_kind"], "claude")
        self.assertEqual(rec["anchor_kind"], "session")
        self.assertEqual(rec["granted_by"], "human")
        self.assertRegex(rec["granted_at"],
                         r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertRegex(rec["grant_id"], r"^[0-9a-f]{32}$")
        self.assertEqual(set(rec["session"]),
                         {"agent", "kind", "source", "value"})
        self.assertEqual(rec["session"]["agent"], "claude")
        self.assertEqual(rec["session"]["kind"], "id")
        self.assertEqual(rec["session"]["source"], "herdr:claude")
        self.assertRegex(rec["session"]["value"], r"^[0-9a-f]{64}$")
        self.assertRegex(rec["terminal"], r"^[0-9a-f]{64}$")
        salt = table["salt"]
        expected = hashlib.sha256((
            salt + "\0" + "hao-trust-binding\0" + "v1" + "\0" +
            "local|w2:p9" + "\0" + "session.value.id" + "\0" +
            "sess-w2_p9").encode("utf-8")).hexdigest()
        self.assertEqual(rec["session"]["value"], expected)
        expected_term = hashlib.sha256((
            salt + "\0" + "hao-trust-binding\0" + "v1" + "\0" +
            "local|w2:p9" + "\0" + "terminal" + "\0" +
            "term-w2_p9").encode("utf-8")).hexdigest()
        self.assertEqual(rec["terminal"], expected_term)
        self.assertNotIn(salt, out + err)

    def test_first_grant_without_identity_is_rejected_before_gate(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        target["agent"]["terminal_id"] = None
        target["agent"]["agent_session"] = None
        gate = mock.Mock(side_effect=AssertionError("gate must not run"))
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        gate.assert_not_called()
        self.assertEqual(world.renames(), [])
        self.assertFalse(os.path.exists(self.binding_path()))

    def test_terminal_anchor_recorded_for_grant(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="codex", name="alder")
        a["agent"]["agent_session"] = None
        rc, out, err, gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(a["pane"]["label"], "hao-raven-analyst-#trusted")
        rec = self.load_bindings()["bindings"]["local|w1:p1"]
        self.assertEqual(rec["anchor_kind"], "terminal")
        self.assertIsNone(rec["session"])
        self.assertRegex(rec["terminal"], r"^[0-9a-f]{64}$")

    def test_terminal_anchor_rejects_terminal_change(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="codex", name="alder")
        a["agent"]["agent_session"] = None
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="birch")
        world.add_pane("w3:p3", label="", workspace="w3",
                       kind="claude", name="alder")
        world.connect_caller(a["agent_pid"])
        old_table = self.load_bindings()
        world.calls = []
        rc, out, err = self.delegate(world, caller_pane="w1:p1",
                                     target_pane="w2:p9", name="cedar")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("a human must grant --trusted from an interactive "
                      "terminal", err)
        self.assertEqual(world.renames(), [])
        self.assertEqual(self.load_bindings(), old_table)
        # terminal rotation still invalidates this seat's other permissions
        a["agent"]["terminal_id"] = "term-rotated"
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles()), "changed")
        world.calls = []
        rc, out, err = self.delegate(world, caller_pane="w1:p1",
                                     target_pane="w3:p3", name="dune")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("not the one trust was granted to", err)
        self.assertEqual(world.renames(), [])
        self.assertIn("local|w1:p1", self.load_bindings()["bindings"])

    def test_terminal_anchor_rejects_session_reference_appearing(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="codex", name="alder")
        a["agent"]["agent_session"] = None
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="birch")
        world.connect_caller(a["agent_pid"])
        world.calls = []
        a["agent"]["agent_session"] = {
            "source": "herdr:codex", "agent": "codex",
            "kind": "id", "value": "sess-new"}
        rc, out, err = self.delegate(world, caller_pane="w1:p1",
                                     target_pane="w2:p9", name="cedar")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("not the one trust was granted to", err)
        self.assertEqual(world.renames(), [])
        table = self.load_bindings()
        self.assertTrue(table is None
                        or "local|w1:p1" not in table["bindings"])

    def test_terminal_anchor_session_burst_is_permanently_invalidated(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="codex", name="alder")
        a["agent"]["agent_session"] = None
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        roles = hao._roles()
        first = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], roles)
        self.assertEqual(first, "active")
        a["agent"]["agent_session"] = {
            "source": "herdr:codex", "agent": "codex",
            "kind": "id", "value": "sess-brief"}
        second = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], roles)
        self.assertEqual(second, "changed")
        a["agent"]["agent_session"] = None
        third = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], roles)
        self.assertNotEqual(third, "active")

    def test_path_anchor_normalization_and_validation(self):
        for label, value in (
                ("relative", "session.json"),
                ("dotdot", "/var/sessions/../session.json"),
                ("control", "/var/sessions/sess\n.json"),
                ("blank", "   ")):
            with self.subTest(case=label):
                world = self.world()
                a = world.add_pane("w2:p9", label="", workspace="w2",
                                   kind="pi", name="alder",
                                   agent_fields={
                                       "agent_session": {
                                           "source": "herdr:pi",
                                           "agent": "pi", "kind": "path",
                                           "value": value}})
                gate = mock.Mock(
                    side_effect=AssertionError("gate must not run"))
                rc, out, err = self.run_full(
                    world, ["name", "w2:p9", "raven", "--role", "analyst",
                            "--trusted", "--json"], patch_gate=gate)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_BINDING")
                gate.assert_not_called()
                self.assertEqual(world.renames(), [])
        world = self.world()
        a = world.add_pane("w2:p9", label="", workspace="w2", kind="pi",
                           name="alder", agent_fields={
                               "agent_session": {
                                   "source": "herdr:pi", "agent": "pi",
                                   "kind": "path",
                                   "value": "/var/sessions//u/./session.json"}})
        rc, out, err, gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        raw = self.raw_bindings_text()
        self.assertNotIn("/var/sessions/u", raw)
        self.assertNotIn("session.json", raw)
        table = json.loads(raw)
        rec = table["bindings"]["local|w2:p9"]
        self.assertEqual(rec["anchor_kind"], "session")
        self.assertEqual(rec["session"]["kind"], "path")
        expected = hashlib.sha256((
            table["salt"] + "\0" + "hao-trust-binding\0" + "v1" + "\0" +
            "local|w2:p9" + "\0" + "session.value.path" + "\0" +
            "/var/sessions/u/session.json").encode("utf-8")).hexdigest()
        self.assertEqual(rec["session"]["value"], expected)
        # path anchor without terminal id is rejected on first grant
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2", kind="pi",
                       name="alder", agent_fields={
                           "terminal_id": None,
                           "agent_session": {
                               "source": "herdr:pi", "agent": "pi",
                               "kind": "path",
                               "value": "/var/sessions/u/session.json"}})
        gate = mock.Mock(side_effect=AssertionError("gate must not run"))
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        gate.assert_not_called()

    def test_stale_record_blocks_grant_until_cleanup(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        old = self.load_bindings()["bindings"]["local|w2:p9"]
        # Simulate a marker removed outside hao while the record remains.
        target["pane"]["label"] = ""
        before_renames = world.renames()
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "birch", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assertEqual(world.renames(), before_renames)
        self.assertEqual(self.load_bindings()["bindings"]["local|w2:p9"],
                         old)
        self.assertIn("--untrusted", err)
        # Markerless cleanup mode clears the record without renaming.
        world.calls = []
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--untrusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        gate.assert_called_once()
        self.assertEqual(world.renames(), [])
        self.assertFalse(os.path.exists(self.binding_path()))
        rc, out, err, gate = self.grant_human(world, name="birch")
        self.assertEqual(rc, 0, (out, err))

    def test_cleanup_gate_revalidates_marker_still_absent(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        target["pane"]["label"] = ""
        world.calls = []

        def mutate(*_a, **_k):
            target["pane"]["label"] = "hao-raven-analyst-#trusted"
            return None

        gate = mock.Mock(side_effect=mutate)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--untrusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assertEqual(world.renames(), [])
        self.assertTrue(os.path.exists(self.binding_path()))

    def test_revoke_deletes_binding_before_marker_removal(self):
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        events = []
        events_lock = threading.Lock()
        original_remove = self.ledger().remove_trust_bindings_file

        def recording_remove():
            with events_lock:
                events.append("binding_delete")
            return original_remove()

        def after_hook(w, call, machine):
            if call[:2] == ["pane", "rename"]:
                with events_lock:
                    events.append("pane_rename")

        world.after_hooks.append(after_hook)
        with mock.patch.object(self.ledger(),
                               "remove_trust_bindings_file",
                               side_effect=recording_remove):
            rc, out, err, gate = self.revoke_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        self.assertGreaterEqual(len(events), 2)
        self.assertLess(events.index("binding_delete"),
                        events.index("pane_rename"))
        self.assertFalse(os.path.exists(self.binding_path()))
        self.assertEqual(world._pane("w2:p9")["label"],
                         "hao-raven-analyst")

    def test_revoke_record_cleanup_failure_still_removes_marker(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        with mock.patch.object(self.ledger(), "remove_trust_bindings_file",
                               side_effect=OSError("disk full")):
            rc, out, err, gate = self.revoke_human(world, name="raven")
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(target["pane"]["label"], "hao-raven-analyst")
        self.assertIn("session binding record could not be cleared", err)
        self.assertNotIn('"ok": true', out)
        self.assertTrue(os.path.exists(self.binding_path()))

    def test_revoke_still_allowed_with_corrupt_binding_table(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        self.write_raw("{corrupt")
        rc, out, err, gate = self.revoke_human(world, name="raven")
        self.assertEqual(rc, 8, (out, err))
        gate.assert_called_once()
        self.assertEqual(target["pane"]["label"], "hao-raven-analyst")
        self.assertIn("session binding record could not be cleared", err)

    def test_restore_deletes_binding_only_after_strip(self):
        world = self.world()
        target = world.add_pane("w2:p1", label="", workspace="w2",
                                kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w2:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err = self.run_full(
            world, ["restore", "w2", "--dry-run", "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(os.path.exists(self.binding_path()))
        self.assertEqual(target["pane"]["label"],
                         "hao-raven-analyst-#trusted")
        events = []
        original_remove = self.ledger().remove_trust_bindings_file

        def recording_remove():
            events.append("binding_delete")
            return original_remove()

        def after_hook(w, call, machine):
            if call[:2] == ["pane", "rename"]:
                events.append("pane_rename")

        world.after_hooks.append(after_hook)
        with mock.patch.object(self.ledger(),
                               "remove_trust_bindings_file",
                               side_effect=recording_remove):
            rc, out, err = self.run_full(
                world, ["restore", "w2", "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(events[:2], ["binding_delete", "pane_rename"])
        self.assertFalse(os.path.exists(self.binding_path()))
        self.assertEqual(target["pane"]["label"], "hao-raven-analyst")

    def test_restore_delete_failure_and_strip_failure_never_backfill(self):
        # delete fails: marker is still stripped, failure reported, key stays
        world = self.world()
        target = world.add_pane("w2:p1", label="", workspace="w2",
                                kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w2:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        with mock.patch.object(self.ledger(), "remove_trust_bindings_file",
                               side_effect=OSError("disk full")):
            rc, out, err = self.run_full(
                world, ["restore", "w2", "--json"])
        self.assertNotEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertFalse(data["ok"])
        self.assertEqual(target["pane"]["label"], "hao-raven-analyst")
        self.assertTrue(os.path.exists(self.binding_path()))
        self.reset_state()
        # marker strip fails: key was already deleted and is not restored
        world = self.world()
        target = world.add_pane("w2:p1", label="", workspace="w2",
                                kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w2:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.pane_rename_mode = "fail"
        rc, out, err = self.run_full(
            world, ["restore", "w2", "--json"])
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(target["pane"]["label"],
                         "hao-raven-analyst-#trusted")
        self.assertFalse(os.path.exists(self.binding_path()))
        self.reset_state()
        # interruption after delete: record stays deleted
        world = self.world()
        target = world.add_pane("w2:p1", label="", workspace="w2",
                                kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w2:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        original_fake = world.fake

        def interrupted(args, machine=None):
            if list(args)[:2] == ["pane", "rename"]:
                raise KeyboardInterrupt()
            return original_fake(args, machine)

        world.fake = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.run_full(world, ["restore", "w2", "--json"])
        self.assertFalse(os.path.exists(self.binding_path()))
        self.assertEqual(target["pane"]["label"],
                         "hao-raven-analyst-#trusted")

    def test_grant_write_failure_before_replace_leaves_no_record(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        with mock.patch.object(self.ledger().os, "replace",
                               side_effect=OSError("disk full")):
            rc, out, err, gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 8, (out, err))
        self.assertNotIn('"ok": true', out)
        self.assertNotIn("granted_by", out)
        self.assertIn("session binding could not be recorded", err)
        self.assertIn("--untrusted", err)
        self.assertEqual(target["pane"]["label"],
                         "hao-raven-analyst-#trusted")
        entries = (os.listdir(self.state)
                   if os.path.isdir(self.state) else [])
        self.assertFalse(any(e.endswith(".json") or
                             "trust-bindings" in e for e in entries))
        # The marked but unrecorded seat is unbound for delegated grants.
        world.add_pane("w3:p3", label="", workspace="w3",
                       kind="claude", name="alder")
        world.connect_caller(target["agent_pid"])
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w2:p9", target_pane="w3:p3", name="birch")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("without a recorded session binding", err)
        self.assertEqual(world.renames(), [])

    def test_grant_write_failure_after_replace_reports_unknown_and_revokes(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        with mock.patch.object(self.ledger(), "_fsync_dir",
                               side_effect=OSError("fsync failed")):
            rc, out, err, gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 8, (out, err))
        self.assertNotIn('"ok": true', out)
        self.assertNotIn("granted_by", out)
        self.assertIn("actual permissions unknown", err)
        self.assertTrue(os.path.exists(self.binding_path()))
        # The replaced record may already be active; manual revoke must
        # remove the marker and the record.
        rc, out, err, gate = self.revoke_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(target["pane"]["label"], "hao-raven-analyst")
        self.assertFalse(os.path.exists(self.binding_path()))

    def test_corrupt_binding_tables_fail_closed(self):
        def check(name, mutate):
            with self.subTest(case=name):
                self.reset_state()
                world = self.world()
                target = world.add_pane("w2:p9", label="", workspace="w2",
                                        kind="claude", name="alder")
                rc, out, err, _gate = self.grant_human(world, name="ravel")
                self.assertEqual(rc, 0, (out, err))
                mutate(world, target)
                world.calls = []
                gate = mock.Mock(
                    side_effect=AssertionError("gate must not run"))
                rc, out, err = self.run_full(
                    world, ["name", "w2:p9", "birch", "--role", "analyst",
                            "--trusted", "--json"], patch_gate=gate)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(world.renames(), [])
                # revocation remains allowed and reports the leftover
                world.calls = []
                rc, out, err, gate = self.revoke_human(
                    world, name="ravel", role="analyst")
                self.assertEqual(rc, 8, (out, err))
                self.assertEqual(world.renames(("pane", "rename")),
                                 [("pane", "rename", "w2:p9",
                                   "hao-ravel-analyst")])
                self.assertIn("session binding record could not be cleared",
                              err)

        def symlink(world, target):
            real = self.binding_path() + ".real"
            os.rename(self.binding_path(), real)
            os.symlink(real, self.binding_path())

        def mode0644(world, target):
            os.chmod(self.binding_path(), 0o644)

        def dir0755(world, target):
            os.chmod(self.trust_dir(), 0o755)

        def bad_json(world, target):
            self.write_raw("{not json")

        def schema2(world, target):
            data = json.loads(self.raw_bindings_text())
            data["schema_version"] = 2
            self.write_raw(json.dumps(data))

        def dup_keys(world, target):
            text = self.raw_bindings_text()
            self.write_raw(text[:-1] + ', "schema_version": 1}')

        def dup_inner(world, target):
            data = json.loads(self.raw_bindings_text())
            grant_id = data["bindings"]["local|w2:p9"]["grant_id"]
            text = self.raw_bindings_text()
            needle = '"grant_id":"' + grant_id + '"'
            self.assertTrue(text.count(needle) >= 1)
            self.write_raw(text.replace(
                needle, needle + "," + needle, 1))

        def missing_field(world, target):
            data = json.loads(self.raw_bindings_text())
            del data["bindings"]["local|w2:p9"]["grant_id"]
            self.write_raw(json.dumps(data))

        def wrong_type(world, target):
            data = json.loads(self.raw_bindings_text())
            data["bindings"]["local|w2:p9"]["session"]["value"] = 12
            self.write_raw(json.dumps(data))

        def key_mismatch(world, target):
            data = json.loads(self.raw_bindings_text())
            data["bindings"]["local|w2:p9"]["pane_id"] = "w2:p8"
            self.write_raw(json.dumps(data))

        for name, mutate in (
                ("symlink", symlink), ("mode0644", mode0644),
                ("dir0755", dir0755), ("bad_json", bad_json),
                ("schema2", schema2), ("dup_keys", dup_keys),
                ("dup_inner", dup_inner), ("missing_field", missing_field),
                ("wrong_type", wrong_type), ("key_mismatch", key_mismatch)):
            check(name, mutate)

    def test_relative_session_digest_binds_kind_in_field_name(self):
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2", kind="pi",
                       name="alder", agent_fields={
                           "agent_session": {
                               "source": "herdr:pi", "agent": "pi",
                               "kind": "path",
                               "value": "/var/sessions/u/session.json"}})
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        table = self.load_bindings()
        rec = table["bindings"]["local|w2:p9"]
        value_digest = rec["session"]["value"]
        # same raw value with kind id must not produce the same digest
        other = hashlib.sha256((
            table["salt"] + "\0" + "hao-trust-binding\0" + "v1" + "\0" +
            "local|w2:p9" + "\0" + "session.value.id" + "\0" +
            "/var/sessions/u/session.json").encode("utf-8")).hexdigest()
        self.assertNotEqual(value_digest, other)

    def test_remote_binding_key_uses_canonical_machine_id(self):
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        world.widths[("m1", "w2:p9")] = 112
        rc, out, err, gate = self.grant_human(
            world, name="raven", extra=("--machine", "lab"))
        self.assertEqual(rc, 0, (out, err))
        table = self.load_bindings()
        self.assertEqual(list(table["bindings"]), ["machine:m1|w2:p9"])
        rec = table["bindings"]["machine:m1|w2:p9"]
        self.assertEqual(rec["machine"], "machine:m1")
        self.assertEqual(rec["pane_id"], "w2:p9")
        # revoke with the canonical id removes the same key
        rc, out, err, gate = self.revoke_human(
            world, name="raven", extra=("--machine", "m1"))
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.exists(self.binding_path()))
        # reverse spelling: grant canonical, revoke display label
        world2 = self.world()
        world2.add_pane("w2:p9", label="", workspace="w2",
                        kind="claude", name="bilbo")
        world2.widths[("m1", "w2:p9")] = 112
        rc, out, err, gate = self.grant_human(
            world2, name="bilbo", extra=("--machine", "m1"))
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(list(self.load_bindings()["bindings"]),
                         ["machine:m1|w2:p9"])
        rc, out, err, gate = self.revoke_human(
            world2, name="bilbo", extra=("--machine", "lab"))
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.exists(self.binding_path()))

    def test_local_and_remote_same_pane_keys_are_independent(self):
        remote = self.world()
        remote.add_pane("w2:p9", label="", workspace="w2",
                        kind="claude", name="alder")
        remote.widths[("m1", "w2:p9")] = 112
        rc, out, err, _gate = self.grant_human(
            remote, name="raven", extra=("--machine", "lab"))
        self.assertEqual(rc, 0, (out, err))
        local = self.world()
        local.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="bilbo")
        rc, out, err, _gate = self.grant_human(
            local, name="bilbo")
        self.assertEqual(rc, 0, (out, err))
        keys = sorted(self.load_bindings()["bindings"])
        self.assertEqual(keys, ["local|w2:p9", "machine:m1|w2:p9"])
        rc, out, err, _gate = self.revoke_human(
            remote, name="raven", extra=("--machine", "m1"))
        self.assertEqual(rc, 0, (out, err))
        keys = sorted(self.load_bindings()["bindings"])
        self.assertEqual(keys, ["local|w2:p9"])

    def test_empty_state_root_has_no_bindings(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven")
        self.assertEqual(rc, 0, (out, err))
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="birch")
        world.connect_caller(a["agent_pid"])
        world.calls = []
        with tempfile.TemporaryDirectory() as other:
            env = dict(self.MANAGED_ENV)
            env["HAO_STATE_DIR"] = os.path.join(other, "hao", "tasks")
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "cedar", "--role", "analyst",
                        "--trusted", "--json"], env=env)
        # Bindings live in the trust domain, not the task state root.
        self.assertEqual(rc, 0, (out, err))
        self.assertIn("local|w2:p9", self.load_bindings()["bindings"])
        # A new empty trust domain has no bindings and refuses delegation.
        world.add_pane("w2:p10", label="", workspace="w2",
                       kind="claude", name="rowan")
        world.calls = []
        with tempfile.TemporaryDirectory() as other_domain:
            env = dict(self.MANAGED_ENV)
            env["HAO_TRUST_DIR"] = os.path.join(other_domain, "trust-root")
            rc, out, err = self.run_full(
                world, ["name", "w2:p10", "bilbo", "--role", "analyst",
                        "--trusted", "--json"], env=env)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("without a recorded session binding", err)
        self.assertEqual(world.renames(), [])

    def test_clean_and_clean_all_keep_active_bindings(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        before = self.raw_bindings_text()
        for argv in (["clean", "--json"],
                     ["clean", "--all", "--json"]):
            with self.subTest(argv=argv):
                rc, out, err = self.run_full(world, argv)
                self.assertEqual(rc, 0, (out, err))
                self.assertEqual(self.raw_bindings_text(), before)
                self.assertTrue(os.path.isfile(self.binding_path()))

    def test_zero_residue_after_all_revoked_and_clear(self):
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err, _gate = self.revoke_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.exists(self.binding_path()))
        rc, out, err = self.run_full(
            world, ["clear", "w2:p9", "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.exists(self.state))

    def test_no_sensitive_values_echoed(self):
        world = self.world()
        secret_value = "sess-LEAK-session-secret"
        secret_terminal = "term-LEAK-terminal-secret"
        secret_path = "/var/sessions/LEAK-path/session.json"
        pi = world.add_pane("w2:p9", label="", workspace="w2", kind="pi",
                            name="alder", agent_fields={
                                "terminal_id": secret_terminal,
                                "agent_session": {
                                    "source": "herdr:pi", "agent": "pi",
                                    "kind": "path", "value": secret_path}})
        rc, out1, err1, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out1, err1))
        table = self.load_bindings()
        salt = table["salt"]
        digest = table["bindings"]["local|w2:p9"]["session"]["value"]
        term_digest = table["bindings"]["local|w2:p9"]["terminal"]
        rc, out2, err2, _gate = self.revoke_human(world, name="raven")
        self.assertEqual(rc, 0, (out2, err2))
        for text in (out1, err1, out2, err2):
            for secret in (secret_value, secret_terminal, secret_path,
                           salt, digest, term_digest,
                           "sess-w2_p9", "term-w2_p9"):
                self.assertNotIn(secret, text)
        # also with a session-id ticket
        world = self.world()
        idval = "sess-LEAK-id-secret"
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder",
                       agent_fields={"agent_session": {
                           "source": "herdr:claude", "agent": "claude",
                           "kind": "id", "value": idval}})
        rc, out3, err3, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out3, err3))
        raw = self.raw_bindings_text()
        self.assertNotIn(idval, raw)
        self.assertNotIn(idval, out3 + err3)

    def test_ordinary_commands_do_not_read_bindings(self):
        from test_trust_marker import World
        world = World(
            panes=[{"pane_id": "w2:p9", "label": "hao-alder-developer",
                    "agent": "agent", "cwd": "repo"}],
            agents=[{"pane_id": "w2:p9", "name": "alder",
                     "agent_status": "idle"}],
            widths={"w2:p9": 120})
        patches = [
            mock.patch.object(self.ledger(), "load_trust_bindings",
                              side_effect=AssertionError("no binding read")),
            mock.patch.object(self.ledger(), "write_trust_bindings",
                              side_effect=AssertionError("no binding write")),
        ]
        for patch in patches:
            patch.start()
        try:
            rc, out, err = self.run_world(
                world, ["name", "w2:p9", "coder", "--json"])
            self.assertEqual(rc, 0, (out, err))
            rc, out, err = self.run_world(
                world, ["ask", "w2:p9", "hello", "--mode", "sentinel",
                        "--json"])
            self.assertEqual(rc, 0, (out, err))
        finally:
            for patch in reversed(patches):
                patch.stop()


class TestDelegatedBindingVerification(BindingCase):
    def setup_delegating_world(self, kind="claude", agent_fields=None):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1", kind=kind,
                           name="alder", agent_fields=agent_fields)
        b = world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(a["agent_pid"])
        return world, a, b

    def test_review_row_unchanged_session_delegates(self):
        world, a, b = self.setup_delegating_world()
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:raven")
        self.assertEqual(b["pane"]["label"], "hao-birch-analyst-#trusted")
        self.assertEqual(b["agent"]["name"], "birch")
        table = self.load_bindings()
        self.assertEqual(sorted(table["bindings"]),
                         ["local|w1:p1", "local|w2:p9"])
        a_rec = table["bindings"]["local|w1:p1"]
        b_rec = table["bindings"]["local|w2:p9"]
        self.assertNotEqual(a_rec["grant_id"], b_rec["grant_id"])
        self.assertEqual(b_rec["granted_by"], "agent:raven")
        self.assertEqual(b_rec["anchor_kind"], "session")
        expected = hashlib.sha256((
            table["salt"] + "\0" + "hao-trust-binding\0" + "v1" + "\0" +
            "local|w2:p9" + "\0" + "session.value.id" + "\0" +
            "sess-w2_p9").encode("utf-8")).hexdigest()
        self.assertEqual(b_rec["session"]["value"], expected)
        self.assert_no_sensitive(out, err)
        self.assertNotIn("sess-w1_p1", out + err)
        self.assertNotIn("sess-w2_p9", out + err)

    def test_review_row_new_session_value_rejected_zero_writes(self):
        world, a, b = self.setup_delegating_world()
        old_table = self.load_bindings()
        a["agent"]["agent_session"]["value"] = "sess-NEW-secret-value"
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("the calling session is not the one trust was granted "
                      "to; revoke and grant again", err)
        self.assertEqual(world.renames(), [])
        self.assertEqual(b["pane"]["label"], "")
        self.assertEqual(b["agent"]["name"], "alder")
        self.assertNotIn("granted_by", out)
        self.assertNotIn("sess-NEW-secret-value", out + err)
        self.assertNotIn("sess-w1_p1", out + err)
        self.assertEqual(self.load_bindings(), old_table)

    def test_review_row_missing_session_suspends_then_restores(self):
        world, a, b = self.setup_delegating_world()
        original = dict(a["agent"]["agent_session"])
        old_table = self.load_bindings()
        a["agent"]["agent_session"] = None
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("the native session of this trusted pane is not "
                      "visible right now; retry when it is restored", err)
        self.assertEqual(world.renames(), [])
        self.assertEqual(b["pane"]["label"], "")
        self.assertNotIn("granted_by", out)
        self.assertEqual(self.load_bindings(), old_table)
        a["agent"]["agent_session"] = original
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(b["pane"]["label"], "hao-birch-analyst-#trusted")
        self.assertIn("local|w2:p9", self.load_bindings()["bindings"])

    def test_delegated_chain_revoke_unbinds_without_reviving(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="claude", name="alder")
        b = world.add_pane("w2:p2", label="", workspace="w2",
                           kind="claude", name="alder")
        c = world.add_pane("w3:p3", label="", workspace="w3",
                           kind="claude", name="alder")
        d = world.add_pane("w4:p4", label="", workspace="w4",
                           kind="claude", name="alder")
        e = world.add_pane("w5:p5", label="", workspace="w5",
                           kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(a["agent_pid"])
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p2", name="birch",
            role="developer")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(b["agent_pid"])
        rc, out, err = self.delegate(
            world, caller_pane="w2:p2", target_pane="w3:p3", name="cedar",
            role="reviewer")
        self.assertEqual(rc, 0, (out, err))
        table = self.load_bindings()
        records = table["bindings"]
        self.assertEqual(sorted(records),
                         ["local|w1:p1", "local|w2:p2", "local|w3:p3"])
        self.assertEqual(len({r["grant_id"] for r in records.values()}), 3)
        self.assertEqual(records["local|w1:p1"]["granted_by"], "human")
        self.assertEqual(records["local|w2:p2"]["granted_by"],
                         "agent:raven")
        self.assertEqual(records["local|w3:p3"]["granted_by"],
                         "agent:birch")
        for pane in ("w1:p1", "w2:p2", "w3:p3"):
            expected = hashlib.sha256((
                table["salt"] + "\0" + "hao-trust-binding\0" + "v1" +
                "\0" + f"local|{pane}" + "\0" + "session.value.id" + "\0" +
                "sess-" + pane.replace(":", "_")).encode("utf-8")).hexdigest()
            self.assertEqual(records[f"local|{pane}"]["session"]["value"],
                             expected)
        rc, out, err, gate = self.revoke_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        table = self.load_bindings()
        self.assertEqual(sorted(table["bindings"]),
                         ["local|w2:p2", "local|w3:p3"])
        self.assertEqual(table["bindings"]["local|w2:p2"],
                         records["local|w2:p2"])
        self.assertEqual(table["bindings"]["local|w3:p3"],
                         records["local|w3:p3"])
        world.connect_caller(a["agent_pid"])
        a["pane"]["label"] = "hao-raven-analyst-#trusted"
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w4:p4", name="dune")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("without a recorded session binding", err)
        self.assertEqual(world.renames(), [])
        self.assertEqual(d["pane"]["label"], "")
        a["pane"]["label"] = "hao-raven-analyst"
        world.connect_caller(b["agent_pid"])
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w2:p2", target_pane="w5:p5", name="finch")
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:birch")
        self.assertEqual(e["pane"]["label"], "hao-finch-analyst-#trusted")

    def test_label_name_and_role_mismatch_rejected(self):
        with self.subTest(case="role"):
            world, a, b = self.setup_delegating_world()
            a["pane"]["label"] = "hao-raven-developer-#trusted"
            world.calls = []
            rc, out, err = self.delegate(
                world, caller_pane="w1:p1", target_pane="w2:p9",
                name="birch")
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("not the one trust was granted to", err)
            self.assertEqual(world.renames(), [])
            self.assertIn("local|w1:p1", self.load_bindings()["bindings"])
            self.reset_state()
        with self.subTest(case="name"):
            world, a, b = self.setup_delegating_world()
            a["pane"]["label"] = "hao-cedar-analyst-#trusted"
            a["agent"]["name"] = "cedar"
            world.calls = []
            rc, out, err = self.delegate(
                world, caller_pane="w1:p1", target_pane="w2:p9",
                name="birch")
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertEqual(world.renames(), [])
            self.assertIn("local|w1:p1", self.load_bindings()["bindings"])

    def test_path_anchor_rejects_terminal_change_and_kind_tamper(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1", kind="pi",
                           name="alder", agent_fields={
                               "terminal_id": "term-pi-1",
                               "agent_session": {
                                   "source": "herdr:pi", "agent": "pi",
                                   "kind": "path",
                                   "value": "/var/sessions/u/session.json"}})
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        world.add_pane("w3:p3", label="", workspace="w3",
                       kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(a["agent_pid"])
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 0, (out, err))
        status = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "active")
        a["agent"]["terminal_id"] = "term-pi-2"
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w3:p3", name="cedar")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("not the one trust was granted to", err)
        self.assertEqual(world.renames(), [])
        # tampering only with the stored kind breaks the digest match
        a["agent"]["terminal_id"] = "term-pi-1"
        table = self.load_bindings()
        saved = table["bindings"]["local|w1:p1"]
        saved["session"]["kind"] = "id"
        self.ledger().write_trust_bindings(table)
        status = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "changed")
        status = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "changed")

    def test_id_anchor_allows_terminal_change(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="claude", name="alder")
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        world.add_pane("w3:p3", label="", workspace="w3",
                       kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(a["agent_pid"])
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 0, (out, err))
        a["agent"]["terminal_id"] = "term-rotated"
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w3:p3", name="cedar")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(world.renames(("pane", "rename"))[-1][3],
                         "hao-cedar-analyst-#trusted")

    def test_delegated_grant_target_terminal_only_rejected(self):
        world, a, b = self.setup_delegating_world()
        b["pane"]["agent_session"] = None
        b["agent"]["agent_session"] = None
        old_table = self.load_bindings()
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("a human must grant --trusted from an interactive "
                      "terminal", err)
        self.assertEqual(world.renames(), [])
        self.assertEqual(b["pane"]["label"], "")
        self.assertEqual(b["agent"]["name"], "alder")
        self.assertNotIn("granted_by", out)
        self.assertEqual(self.load_bindings(), old_table)

    def test_human_grant_allows_sessionless_seat(self):
        world = self.world()
        b = world.add_pane("w2:p9", label="", workspace="w2",
                           kind="codex", name="alder")
        b["agent"]["agent_session"] = None
        rc, out, err, gate = self.grant_human(
            world, pane="w2:p9", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        gate.assert_called_once()
        self.assertEqual(b["pane"]["label"], "hao-raven-analyst-#trusted")
        rec = self.load_bindings()["bindings"]["local|w2:p9"]
        self.assertEqual(rec["anchor_kind"], "terminal")
        self.assertIsNone(rec["session"])
        self.assertEqual(rec["granted_by"], "human")

    def test_delegated_grant_anchorless_target_reports_authority(self):
        world, a, b = self.setup_delegating_world()
        b["pane"]["agent_session"] = None
        b["pane"]["terminal_id"] = None
        b["agent"]["agent_session"] = None
        b["agent"]["terminal_id"] = None
        old_table = self.load_bindings()
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("a human must grant --trusted from an interactive "
                      "terminal", err)
        self.assertEqual(world.renames(), [])
        self.assertEqual(b["pane"]["label"], "")
        self.assertEqual(b["agent"]["name"], "alder")
        self.assertNotIn("granted_by", out)
        self.assertEqual(self.load_bindings(), old_table)

    def test_human_grant_anchorless_target_keeps_binding_error(self):
        world = self.world()
        b = world.add_pane("w2:p9", label="", workspace="w2",
                           kind="codex", name="alder")
        b["agent"]["agent_session"] = None
        b["agent"]["terminal_id"] = None
        gate = mock.Mock(side_effect=AssertionError("gate must not run"))
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assertNotIn("a human must grant --trusted", err)
        gate.assert_not_called()
        self.assertEqual(world.renames(), [])
        self.assertFalse(os.path.exists(self.binding_path()))

    def test_native_session_chain_delegates_a_to_b_to_c(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="claude", name="alder")
        b = world.add_pane("w2:p2", label="", workspace="w2",
                           kind="claude", name="alder")
        c = world.add_pane("w3:p3", label="", workspace="w3",
                           kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(a["agent_pid"])
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p2", name="birch",
            role="developer")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(b["agent_pid"])
        rc, out, err = self.delegate(
            world, caller_pane="w2:p2", target_pane="w3:p3", name="cedar",
            role="reviewer")
        self.assertEqual(rc, 0, (out, err))
        table = self.load_bindings()
        self.assertEqual(sorted(table["bindings"]),
                         ["local|w1:p1", "local|w2:p2", "local|w3:p3"])
        self.assertEqual(table["bindings"]["local|w2:p2"]["granted_by"],
                         "agent:raven")
        self.assertEqual(table["bindings"]["local|w3:p3"]["granted_by"],
                         "agent:birch")
        self.assertEqual(c["pane"]["label"], "hao-cedar-reviewer-#trusted")

    def test_verification_rejects_agent_kind_conflict_and_malformed(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1", kind="codex",
                           name="alder")
        a["agent"]["agent_session"] = None
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(a["agent_pid"])
        pane = dict(a["pane"])
        agent = dict(a["agent"])
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", pane, agent, hao._roles()), "active")
        # terminal unchanged but the CLI kind changed
        pane_kind = dict(pane, agent="claude")
        agent_kind = dict(agent, agent="claude")
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", pane_kind, agent_kind, hao._roles()),
            "changed")
        # malformed reference while the terminal is still present
        agent_bad = dict(agent, agent_session=[])
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", pane, agent_bad, hao._roles()), "invalid")
        pane_bad = dict(pane, agent_session={"source": "s", "agent": "codex",
                                              "kind": "id", "value": "one"})
        agent_conflict = dict(agent, agent_session={
            "source": "s", "agent": "codex", "kind": "id", "value": "two"})
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", pane_bad, agent_conflict, hao._roles()),
            "invalid")
        # CLI rejection keeps the record while a reference is malformed
        a["agent"]["agent_session"] = "garbage"
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("trust binding record cannot be read", err)
        self.assertEqual(world.renames(), [])
        self.assertIn("local|w1:p1", self.load_bindings()["bindings"])

    def test_record_key_mismatch_rejected_on_use(self):
        world, a, b = self.setup_delegating_world()
        raw = json.loads(self.raw_bindings_text())
        raw["bindings"]["local|w1:p1"]["pane_id"] = "w9:p9"
        self.write_raw(json.dumps(raw))
        status = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "invalid")
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("trust binding record cannot be read", err)
        self.assertEqual(world.renames(), [])
        self.assertTrue(os.path.exists(self.binding_path()))

    def test_session_change_during_gate_keeps_zero_writes(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")

        def mutate(*_a, **_k):
            target["agent"]["agent_session"] = {
                "source": "herdr:claude", "agent": "claude",
                "kind": "id", "value": "sess-changed-during-gate"}
            return None

        gate = mock.Mock(side_effect=mutate)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        gate.assert_called_once()
        self.assertEqual(world.renames(), [])
        self.assertFalse(os.path.exists(self.binding_path()))

    def test_session_disappearing_at_readback_writes_no_binding(self):
        world = self.world()
        target = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")

        def after_hook(w, call, machine):
            if call[:2] == ["pane", "rename"]:
                target["agent"]["agent_session"] = None

        world.after_hooks.append(after_hook)
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        self.assertEqual(target["pane"]["label"],
                         "hao-raven-analyst-#trusted")
        self.assertFalse(os.path.exists(self.binding_path()))
        self.assertIn("post-marker verification failed", err)
        self.assertIn("--untrusted", err)
        self.assertNotIn('"ok": true', out)

    def test_in_lock_regrant_same_session_changes_grant_id(self):
        with self.patched_lock_root():
            world, a, b = self.setup_delegating_world()
            led = self.ledger()
            ready = threading.Event()
            trigger = threading.Event()
            errors = []
            new_grant = "b" * 32

            def holder():
                try:
                    with hao._trust_mutation_lock():
                        ready.set()
                        if not trigger.wait(5):
                            errors.append("trigger timeout")
                            return
                        table = led.load_trust_bindings()
                        table["bindings"]["local|w1:p1"]["grant_id"] = \
                            new_grant
                        led.write_trust_bindings(table)
                except BaseException as exc:
                    errors.append(exc)

            thread = threading.Thread(target=holder, daemon=True)
            thread.start()
            try:
                self.assertTrue(ready.wait(5))
                seen = {"n": 0}

                def hook(w, call, machine):
                    if (call[:2] == ["pane", "process-info"]
                            and "w1:p1" in call):
                        seen["n"] += 1
                        if seen["n"] == 1:
                            trigger.set()

                world.after_hooks.append(hook)
                world.calls = []
                rc, out, err = self.delegate(
                    world, caller_pane="w1:p1", target_pane="w2:p9",
                    name="birch")
            finally:
                trigger.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("not the one trust was granted to", err)
            self.assertEqual(world.renames(), [])
            self.assertEqual(b["pane"]["label"], "")
            self.assertEqual(b["agent"]["name"], "alder")
            self.assertEqual(
                led.load_trust_bindings()["bindings"]["local|w1:p1"][
                    "grant_id"], new_grant)

    def test_id_session_survives_process_restart_with_new_chain(self):
        world, a, b = self.setup_delegating_world()
        original = dict(a["agent"]["agent_session"])
        new_shell = world.alloc_pid()
        new_agent = world.alloc_pid()
        world.add_process(new_shell, a["herdr_pid"], "2026-12-23 09:00:00",
                          300, "-zsh")
        world.add_process(new_agent, new_shell, "2026-12-23 09:00:01",
                          299, "claude")
        world.process_info["w1:p1"] = {
            "pane_id": "w1:p1",
            "shell_pid": new_shell,
            "foreground_process_group_id": new_agent,
            "tty": None,
            "foreground_processes": [
                {"pid": new_agent, "name": "claude", "argv0": "claude"}],
        }
        a["agent"]["terminal_id"] = "term-restored-new"
        a["agent"]["agent_session"] = dict(original)
        world.connect_caller(new_agent)
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="birch")
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(data["granted_by"], "agent:raven")
        self.assertEqual(b["pane"]["label"], "hao-birch-analyst-#trusted")

    def test_revoke_does_not_verify_binding(self):
        world, a, b = self.setup_delegating_world()
        a["agent"]["agent_session"]["value"] = "sess-revoked-later"
        a["agent"]["terminal_id"] = "term-new"
        rc, out, err, gate = self.revoke_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(a["pane"]["label"], "hao-raven-analyst")
        self.assertFalse(os.path.exists(self.binding_path()))

    def test_remote_restore_uses_canonical_machine_key(self):
        world = self.world()
        target = world.add_pane("w2:p1", label="", workspace="w2",
                               kind="claude", name="alder")
        world.widths[("m1", "w2:p1")] = 112
        rc, out, err, gate = self.grant_human(
            world, pane="w2:p1", name="raven", role="analyst",
            extra=("--machine", "lab"))
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(list(self.load_bindings()["bindings"]),
                         ["machine:m1|w2:p1"])
        rc, out, err = self.run_full(
            world, ["restore", "w2", "--machine", "m1", "--json"])
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(target["pane"]["label"], "hao-raven-analyst")
        self.assertFalse(os.path.exists(self.binding_path()))


class TestReviewRegressionsStep2(BindingCase):
    def test_session_agent_must_match_agent_kind_on_grant_and_verify(self):
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2", kind="claude",
                       name="alder", agent_fields={
                           "agent_session": {
                               "source": "herdr:claude", "agent": "codex",
                               "kind": "id", "value": "sess-w2_p9"}})
        gate = mock.Mock(side_effect=AssertionError("gate must not run"))
        rc, out, err = self.run_full(
            world, ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"], patch_gate=gate)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_BINDING")
        gate.assert_not_called()
        self.assertFalse(os.path.exists(self.binding_path()))
        # verification rejects a stored session whose agent differs from
        # the recorded agent kind even when the live session matches it
        world = self.world()
        a = world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        table = self.load_bindings()
        rec = table["bindings"]["local|w2:p9"]
        rec["session"]["agent"] = "codex"
        self.ledger().write_trust_bindings(table)
        a["agent"]["agent_session"]["agent"] = "codex"
        status = hao._verify_trust_binding(
            None, "w2:p9", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "changed")

    def test_grant_rejects_agent_coordinate_mismatch(self):
        cases = (("pane_id", "w2:pX"), ("workspace_id", "w9"))
        for key, value in cases:
            with self.subTest(stage="initial", key=key):
                self.reset_state()
                world = self.world()
                target = world.add_pane("w2:p9", label="", workspace="w2",
                                        kind="claude", name="alder")
                target["agent"][key] = value
                gate = mock.Mock(
                    side_effect=AssertionError("gate must not run"))
                rc, out, err = self.run_full(
                    world, ["name", "w2:p9", "raven", "--role", "analyst",
                            "--trusted", "--json"], patch_gate=gate)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_BINDING")
                gate.assert_not_called()
                self.assertEqual(world.renames(), [])
            with self.subTest(stage="lock", key=key):
                self.reset_state()
                world = self.world()
                target = world.add_pane("w2:p9", label="", workspace="w2",
                                        kind="claude", name="alder")

                def mutate(*_a, _t=target, _k=key, _v=value, **_k2):
                    _t["agent"][_k] = _v
                    return None

                gate = mock.Mock(side_effect=mutate)
                rc, out, err = self.run_full(
                    world, ["name", "w2:p9", "raven", "--role", "analyst",
                            "--trusted", "--json"], patch_gate=gate)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_BINDING")
                gate.assert_called_once()
                self.assertEqual(world.renames(), [])
                self.assertFalse(os.path.exists(self.binding_path()))

    def test_binding_storage_directory_safety(self):
        with self.subTest(case="mode_0000"):
            world = self.world()
            a = world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            os.chmod(self.trust_dir(), 0)
            try:
                with self.assertRaises(self.ledger().TrustBindingError):
                    self.load_bindings()
                status = hao._verify_trust_binding(
                    None, "w2:p9", a["pane"], a["agent"], hao._roles())
                self.assertEqual(status, "invalid")
            finally:
                os.chmod(self.trust_dir(), 0o700)
        with self.subTest(case="regular_file_state"):
            self.reset_state()
            os.makedirs(os.path.dirname(self.trust_dir()), mode=0o700,
                        exist_ok=True)
            os.chmod(os.path.dirname(self.trust_dir()), 0o700)
            with open(self.trust_dir(), "w", encoding="utf-8") as fh:
                fh.write("not a directory")
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            with self.assertRaises(self.ledger().TrustBindingError):
                self.load_bindings()
            gate = mock.Mock(side_effect=AssertionError("gate must not run"))
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "raven", "--role", "analyst",
                        "--trusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            gate.assert_not_called()
            self.assertEqual(world.renames(), [])
        with self.subTest(case="unreadable_parent"):
            self.reset_state()
            blocked = os.path.join(self.tmp.name, "blocked")
            os.makedirs(blocked, mode=0o700)
            base = os.path.join(blocked, "trust-root")
            os.chmod(blocked, 0)
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            gate = mock.Mock(side_effect=AssertionError("gate must not run"))
            try:
                rc, out, err = self.run_full(
                    world, ["name", "w2:p9", "raven", "--role", "analyst",
                            "--trusted", "--json"], env={
                                "HAO_TRUST_DIR": base}, patch_gate=gate)
            finally:
                os.chmod(blocked, 0o700)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            gate.assert_not_called()
            self.assertEqual(world.renames(), [])
        with self.subTest(case="symlink_state_dir"):
            self.reset_state()
            real = os.path.join(self.tmp.name, "real-state-a")
            os.makedirs(real, mode=0o700)
            os.makedirs(self.trust_root, mode=0o700, exist_ok=True)
            os.chmod(self.trust_root, 0o700)
            os.symlink(real, self.trust_dir())
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            gate = mock.Mock(side_effect=AssertionError("gate must not run"))
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "raven", "--role", "analyst",
                        "--trusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            gate.assert_not_called()
            self.assertEqual(world.renames(), [])
            self.assertEqual(os.listdir(real), [])
            self.assertEqual(stat.S_IMODE(os.lstat(real).st_mode), 0o700)
            # revocation with residue reports failure and leaves the link
            # target untouched
            self.reset_state()
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            real = os.path.join(self.tmp.name, "real-state-b")
            os.rename(self.trust_dir(), real)
            os.symlink(real, self.trust_dir())
            with open(os.path.join(real, BINDING_NAME),
                      encoding="utf-8") as fh:
                before = fh.read()
            rc, out, err, gate = self.revoke_human(world, name="raven")
            self.assertEqual(rc, 8, (out, err))
            gate.assert_called_once()
            self.assertIn("session binding record could not be cleared", err)
            self.assertEqual(world._pane("w2:p9")["label"],
                             "hao-raven-analyst")
            with open(os.path.join(real, BINDING_NAME),
                      encoding="utf-8") as fh:
                after = fh.read()
            self.assertEqual(before, after)
            self.assertTrue(os.path.islink(self.trust_dir()))
        with self.subTest(case="wrong_owner"):
            self.reset_state()
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            world.calls = []
            real_lstat = os.lstat
            state_path = self.trust_dir()

            def fake_lstat(path, *args, **kwargs):
                st = real_lstat(path, *args, **kwargs)
                if os.fspath(path) == state_path:
                    return mock.Mock(st_mode=st.st_mode,
                                     st_uid=os.geteuid() + 1)
                return st

            with mock.patch.object(self.ledger().os, "lstat",
                                   side_effect=fake_lstat):
                with self.assertRaises(self.ledger().TrustBindingError):
                    self.load_bindings()
                gate = mock.Mock(
                    side_effect=AssertionError("gate must not run"))
                rc, out, err = self.run_full(
                    world, ["name", "w2:p9", "birch", "--role", "analyst",
                            "--trusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            gate.assert_not_called()
            self.assertEqual(world.renames(), [])

    def test_machine_list_failure_uses_fixed_text_and_structured_code(self):
        secret = "term-LEAK-secret sess-LEAK-secret /var/LEAK/path"
        for raw, expected_rc in (
                (f"backend dump {secret}", 8),
                ('{"error":{"code":"timeout","message":"%s"}}' % secret, 4)):
            with self.subTest(raw=raw[:16]):
                self.reset_state()
                world = self.world()
                world.add_pane("w2:p9", label="", workspace="w2",
                               kind="claude", name="alder")
                world.widths[("m1", "w2:p9")] = 112
                orig = world.fake

                def fake(args, machine=None, _orig=orig, _raw=raw):
                    if list(args)[:3] == ["machine", "list", "--json"]:
                        return 1, "", _raw
                    return _orig(args, machine)

                world.fake = fake
                gate = mock.Mock(
                    side_effect=AssertionError("gate must not run"))
                rc, out, err = self.run_full(
                    world, ["name", "w2:p9", "raven", "--role", "analyst",
                            "--trusted", "--machine", "lab", "--json"],
                    patch_gate=gate)
                self.assertEqual(rc, expected_rc, (out, err))
                self.assertIn("herdr trust read failed", err)
                self.assertNotIn("LEAK", out + err)
                gate.assert_not_called()
                self.assertEqual(world.renames(), [])

    def test_revoke_and_restore_read_failures_keep_fixed_text(self):
        secret = "term-LEAK-secret sess-LEAK-secret /var/LEAK/path"
        with self.subTest(case="revoke_marker_strip"):
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            orig = world.fake

            def fake(args, machine=None, _orig=orig):
                if list(args)[:2] == ["pane", "rename"]:
                    return 1, "", f"backend dump {secret}"
                return _orig(args, machine)

            world.fake = fake
            rc, out, err, gate = self.revoke_human(world, name="raven")
            self.assertEqual(rc, 8, (out, err))
            self.assertIn("herdr trust read failed", err)
            self.assertNotIn("LEAK", out + err)
        with self.subTest(case="restore_inventory"):
            self.reset_state()
            world = self.world()
            world.add_pane("w2:p1", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(
                world, pane="w2:p1", name="raven")
            self.assertEqual(rc, 0, (out, err))
            orig = world.fake

            def fake(args, machine=None, _orig=orig):
                if list(args)[:2] == ["agent", "list"]:
                    return 1, "", f"backend dump {secret}"
                return _orig(args, machine)

            world.fake = fake
            rc, out, err = self.run_full(
                world, ["restore", "w2", "--json"])
            self.assertEqual(rc, 8, (out, err))
            self.assertIn("herdr trust read failed", err)
            self.assertNotIn("LEAK", out + err)

    def test_cleanup_mode_rejects_unknown_or_recovered_label_state(self):
        with self.subTest(case="missing_label"):
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            world._pane("w2:p9").pop("label")
            world.calls = []
            gate = mock.Mock(side_effect=AssertionError("gate must not run"))
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "raven", "--role", "analyst",
                        "--untrusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertEqual(world.renames(), [])
            self.assertIn("local|w2:p9", self.load_bindings()["bindings"])
        with self.subTest(case="non_string_label"):
            self.reset_state()
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            world._pane("w2:p9")["label"] = 123
            world.calls = []
            gate = mock.Mock(side_effect=AssertionError("gate must not run"))
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "raven", "--role", "analyst",
                        "--untrusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertEqual(world.renames(), [])
            self.assertIn("local|w2:p9", self.load_bindings()["bindings"])
        with self.subTest(case="unreadable_then_recovered"):
            self.reset_state()
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            world._pane("w2:p9")["label"] = ""
            world.calls = []
            os.chmod(self.binding_path(), 0o644)

            def restore_mode(*_a, **_k):
                os.chmod(self.binding_path(), 0o600)
                return None

            gate = mock.Mock(side_effect=restore_mode)
            rc, out, err = self.run_full(
                world, ["name", "w2:p9", "raven", "--role", "analyst",
                        "--untrusted", "--json"], patch_gate=gate)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_BINDING")
            gate.assert_called_once()
            self.assertEqual(world.renames(), [])
            self.assertIn("local|w2:p9", self.load_bindings()["bindings"])


class TestTerminalInvalidationHardening(BindingCase):
    def _terminal_world(self, role="analyst"):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="codex", name="alder")
        a["agent"]["agent_session"] = None
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role=role)
        self.assertEqual(rc, 0, (out, err))
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        world.connect_caller(a["agent_pid"])
        return world, a

    def _appear(self, a, value="sess-brief"):
        session = {"source": "herdr:codex", "agent": "codex",
                   "kind": "id", "value": value}
        a["pane"]["agent_session"] = dict(session)
        a["agent"]["agent_session"] = dict(session)

    def test_terminal_invalidation_requires_confirmed_cleanup(self):
        with self.subTest(case="lock_busy"):
            self.reset_state()
            world, a = self._terminal_world()
            self._appear(a)
            with self.patched_lock_root():
                ready = threading.Event()
                release = threading.Event()

                def holder():
                    with hao._trust_mutation_lock():
                        ready.set()
                        release.wait(5)

                thread = threading.Thread(target=holder, daemon=True)
                thread.start()
                self.assertTrue(ready.wait(5))
                try:
                    with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                        status = hao._verify_trust_binding(
                            None, "w1:p1", a["pane"], a["agent"],
                            hao._roles())
                        world.calls = []
                        rc, out, err = self.delegate(
                            world, caller_pane="w1:p1",
                            target_pane="w2:p9", name="cedar")
                finally:
                    release.set()
                    thread.join(5)
                self.assertEqual(status, "cleanup")
                self.assertIn("local|w1:p1",
                              self.load_bindings()["bindings"])
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                self.assertIn("needs manual cleanup", err)
                self.assertEqual(world.renames(), [])
            # the next verification remains refused, never active
            status = hao._verify_trust_binding(
                None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "changed")
            table = self.load_bindings()
            self.assertTrue(
                table is None or "local|w1:p1" not in table["bindings"])
        with self.subTest(case="delete_failure"):
            self.reset_state()
            world, a = self._terminal_world()
            self._appear(a)
            with mock.patch.object(self.ledger(),
                                   "remove_trust_bindings_file",
                                   side_effect=OSError("disk full")):
                status = hao._verify_trust_binding(
                    None, "w1:p1", a["pane"], a["agent"], hao._roles())
                world.calls = []
                rc, out, err = self.delegate(
                    world, caller_pane="w1:p1", target_pane="w2:p9",
                    name="cedar")
            self.assertEqual(status, "cleanup")
            self.assertIn("local|w1:p1", self.load_bindings()["bindings"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("needs manual cleanup", err)
            self.assertEqual(world.renames(), [])
            status = hao._verify_trust_binding(
                None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "changed")
            table = self.load_bindings()
            self.assertTrue(
                table is None or "local|w1:p1" not in table["bindings"])
        with self.subTest(case="replace_failure_not_last"):
            self.reset_state()
            world, a = self._terminal_world()
            c = world.add_pane("w1:p3", label="", workspace="w1",
                               kind="codex", name="alder")
            c["agent"]["agent_session"] = None
            rc, out, err, _gate = self.grant_human(
                world, pane="w1:p3", name="clover", role="analyst")
            self.assertEqual(rc, 0, (out, err))
            self._appear(a)
            with mock.patch.object(self.ledger(), "write_trust_bindings",
                                   side_effect=OSError("disk full")):
                status = hao._verify_trust_binding(
                    None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "cleanup")
            self.assertEqual(
                sorted(self.load_bindings()["bindings"]),
                ["local|w1:p1", "local|w1:p3"])
            status = hao._verify_trust_binding(
                None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "changed")
            self.assertEqual(list(self.load_bindings()["bindings"]),
                             ["local|w1:p3"])

    def _clear_session(self, a):
        a["pane"]["agent_session"] = None
        a["agent"]["agent_session"] = None

    def _pending_terminal_seat(self, role="analyst"):
        world, a = self._terminal_world(role=role)
        self._appear(a)
        grant_id = self.load_bindings()["bindings"]["local|w1:p1"]["grant_id"]
        with self.patched_lock_root():
            release, thread = self._hold_lock_busy()
            try:
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    status = hao._verify_trust_binding(
                        None, "w1:p1", a["pane"], a["agent"], hao._roles())
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(status, "cleanup")
        self.assertTrue(os.path.isfile(self.marker_path(grant_id)))
        self._clear_session(a)
        status = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "cleanup")
        return world, a, grant_id

    def test_marker_lookup_recheck_refuses_revoked_terminal_seat(self):
        self.reset_state()
        world, a, grant_id = self._pending_terminal_seat(role="techlead")
        ledger = self.ledger().Ledger()
        ledger.write_running("333333333333", target="w2:p9",
                             status="running", protected=True)
        led = self.ledger()
        real_exists = led.trust_pending_marker_exists
        fired = []
        cancel = mock.Mock(
            side_effect=AssertionError("ledger cancel must not run"))

        def hook(marker_grant_id):
            if not fired:
                fired.append(marker_grant_id)
                self.assertTrue(
                    hao._trust_binding_remove("local", "w1:p1"))
            return real_exists(marker_grant_id)

        with mock.patch.object(led, "trust_pending_marker_exists", hook), \
                mock.patch.object(led.Ledger, "cancel", cancel):
            rc, out, err = self.run_full(
                world, ["cancel", "333333333333", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(fired, [grant_id])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        cancel.assert_not_called()
        self.assertEqual(ledger.get("333333333333")["status"], "running")
        self.assertIsNone(self.load_bindings())
        status = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "unbound")

    def test_marker_lookup_recheck_refuses_regranted_terminal_seat(self):
        self.reset_state()
        world, a, grant_id = self._pending_terminal_seat(role="techlead")
        ledger = self.ledger().Ledger()
        ledger.write_running("333333333333", target="w2:p9",
                             status="running", protected=True)
        led = self.ledger()
        real_exists = led.trust_pending_marker_exists
        fired = {"done": False}
        inner = {}

        def hook(marker_grant_id):
            if not fired["done"]:
                fired["done"] = True
                inner["revoke"] = self.revoke_human(
                    world, pane="w1:p1", name="raven", role="techlead")
                inner["grant"] = self.grant_human(
                    world, pane="w1:p1", name="raven", role="techlead")
            return real_exists(marker_grant_id)

        cancel = mock.Mock(
            side_effect=AssertionError("ledger cancel must not run"))
        with mock.patch.object(led, "trust_pending_marker_exists", hook), \
                mock.patch.object(led.Ledger, "cancel", cancel):
            rc, out, err = self.run_full(
                world, ["cancel", "333333333333", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertTrue(fired["done"])
        self.assertEqual(inner["revoke"][0], 0, inner["revoke"][1:])
        self.assertEqual(inner["grant"][0], 0, inner["grant"][1:])
        new_grant_id = self.load_bindings()["bindings"][
            "local|w1:p1"]["grant_id"]
        self.assertNotEqual(new_grant_id, grant_id)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        cancel.assert_not_called()
        self.assertEqual(ledger.get("333333333333")["status"], "running")
        rc, out, err = self.run_full(
            world, ["cancel", "333333333333", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(ledger.get("333333333333")["status"], "cancelled")

    def test_terminal_pending_cleanup_persists_across_verifications(self):
        with self.subTest(case="lock_busy"):
            self.reset_state()
            world, a = self._terminal_world()
            self._appear(a)
            with self.patched_lock_root():
                ready = threading.Event()
                release = threading.Event()

                def holder():
                    with hao._trust_mutation_lock():
                        ready.set()
                        release.wait(5)

                thread = threading.Thread(target=holder, daemon=True)
                thread.start()
                self.assertTrue(ready.wait(5))
                try:
                    with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                        status = hao._verify_trust_binding(
                            None, "w1:p1", a["pane"], a["agent"],
                            hao._roles())
                finally:
                    release.set()
                    thread.join(5)
                self.assertEqual(status, "cleanup")
            self._clear_session(a)
            status = hao._verify_trust_binding(
                None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "cleanup")
            world.calls = []
            rc, out, err = self.delegate(
                world, caller_pane="w1:p1", target_pane="w2:p9",
                name="cedar")
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("needs manual cleanup", err)
            self.assertEqual(world.renames(), [])
            rc, out, err, gate = self.revoke_human(
                world, pane="w1:p1", name="raven", role="analyst")
            self.assertEqual(rc, 0, (out, err))
            self.assertFalse(os.path.exists(self.binding_path()))
            rc, out, err, _gate = self.grant_human(
                world, pane="w1:p1", name="raven", role="analyst")
            self.assertEqual(rc, 0, (out, err))
            self.assertIn("local|w1:p1", self.load_bindings()["bindings"])
        with self.subTest(case="delete_failure"):
            self.reset_state()
            world, a = self._terminal_world()
            self._appear(a)
            with mock.patch.object(self.ledger(),
                                   "remove_trust_bindings_file",
                                   side_effect=OSError("disk full")):
                status = hao._verify_trust_binding(
                    None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "cleanup")
            self._clear_session(a)
            status = hao._verify_trust_binding(
                None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "cleanup")
            world.calls = []
            rc, out, err = self.delegate(
                world, caller_pane="w1:p1", target_pane="w2:p9",
                name="cedar")
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy_payload(out)["error_code"],
                             "E_TRUST_AUTHORITY")
            self.assertIn("needs manual cleanup", err)
            rc, out, err, gate = self.revoke_human(
                world, pane="w1:p1", name="raven", role="analyst")
            self.assertEqual(rc, 0, (out, err))
            self.assertFalse(os.path.exists(self.binding_path()))
            rc, out, err, _gate = self.grant_human(
                world, pane="w1:p1", name="raven", role="analyst")
            self.assertEqual(rc, 0, (out, err))
        with self.subTest(case="markerless_cleanup"):
            self.reset_state()
            world, a = self._terminal_world()
            self._appear(a)
            with mock.patch.object(self.ledger(),
                                   "remove_trust_bindings_file",
                                   side_effect=OSError("disk full")):
                status = hao._verify_trust_binding(
                    None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "cleanup")
            self._clear_session(a)
            a["pane"]["label"] = ""
            world.calls = []
            rc, out, err, gate = self.revoke_human(
                world, pane="w1:p1", name="raven", role="analyst")
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(world.renames(), [])
            self.assertFalse(os.path.exists(self.binding_path()))
            rc, out, err, _gate = self.grant_human(
                world, pane="w1:p1", name="raven", role="analyst")
            self.assertEqual(rc, 0, (out, err))

    def _hold_lock_busy(self):
        ready = threading.Event()
        release = threading.Event()

        def holder():
            with hao._trust_mutation_lock():
                ready.set()
                release.wait(5)

        thread = threading.Thread(target=holder, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(5))
        return release, thread

    def test_lock_busy_records_marker_and_stays_cleanup_when_hidden(self):
        self.reset_state()
        world, a = self._terminal_world()
        self._appear(a)
        grant_id = self.load_bindings()["bindings"]["local|w1:p1"]["grant_id"]
        marker = self.marker_path(grant_id)
        with self.patched_lock_root():
            release, thread = self._hold_lock_busy()
            try:
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    status = hao._verify_trust_binding(
                        None, "w1:p1", a["pane"], a["agent"], hao._roles())
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(status, "cleanup")
        self.assertTrue(os.path.isfile(marker))
        st = os.lstat(marker)
        self.assertTrue(stat.S_ISREG(st.st_mode))
        self.assertEqual(st.st_uid, os.geteuid())
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
        self._clear_session(a)
        status = hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], hao._roles())
        self.assertEqual(status, "cleanup")
        world.calls = []
        rc, out, err = self.delegate(
            world, caller_pane="w1:p1", target_pane="w2:p9", name="cedar")
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("needs manual cleanup", err)
        self.assertEqual(world.renames(), [])
        self.assertTrue(os.path.isfile(marker))

    def test_lock_busy_fallback_preserves_other_seat_commit(self):
        self.reset_state()
        world, a = self._terminal_world()
        self._appear(a)
        grant_id = self.load_bindings()["bindings"]["local|w1:p1"]["grant_id"]
        marker = self.marker_path(grant_id)
        other = self.valid_record(
            pane="w2:p9", name="cedar", role="analyst", kind="claude",
            anchor="terminal", terminal_digest="a" * 64, grant_id="b" * 32)
        with self.patched_lock_root():
            ready = threading.Event()
            fallback_done = threading.Event()
            committed = threading.Event()
            release = threading.Event()
            errors = []

            def holder():
                try:
                    with hao._trust_mutation_lock():
                        table = self.ledger().load_trust_bindings()
                        ready.set()
                        if not fallback_done.wait(5):
                            return
                        table["bindings"]["local|w2:p9"] = other
                        self.ledger().write_trust_bindings(table)
                        committed.set()
                        release.wait(5)
                except Exception as exc:
                    errors.append(exc)
                    ready.set()

            thread = threading.Thread(target=holder, daemon=True)
            thread.start()
            self.assertTrue(ready.wait(5))
            try:
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    status = hao._verify_trust_binding(
                        None, "w1:p1", a["pane"], a["agent"], hao._roles())
                self.assertEqual(status, "cleanup")
                self.assertTrue(os.path.isfile(marker))
                fallback_done.set()
                self.assertTrue(committed.wait(5))
            finally:
                fallback_done.set()
                release.set()
                thread.join(5)
            self.assertEqual(errors, [])
            table = self.load_bindings()
            self.assertIn("local|w2:p9", table["bindings"])
            self.assertIn("local|w1:p1", table["bindings"])
            self.assertTrue(os.path.isfile(marker))
            self._clear_session(a)
            status = hao._verify_trust_binding(
                None, "w1:p1", a["pane"], a["agent"], hao._roles())
            self.assertEqual(status, "cleanup")
            self.assertTrue(os.path.isfile(marker))

    def test_lock_busy_fallback_does_not_resurrect_revoked_record(self):
        self.reset_state()
        world, a = self._terminal_world()
        self._appear(a)
        led = self.ledger()
        grant_id = self.load_bindings()["bindings"]["local|w1:p1"]["grant_id"]
        stale = led.load_trust_bindings()
        self.assertTrue(hao._trust_binding_remove("local", "w1:p1"))
        self.assertIsNone(led.load_trust_bindings())
        real_load = led.load_trust_bindings
        calls = {"n": 0}

        def stale_once():
            calls["n"] += 1
            if calls["n"] == 1:
                return stale
            return real_load()

        with self.patched_lock_root():
            release, thread = self._hold_lock_busy()
            try:
                with mock.patch.object(led, "load_trust_bindings",
                                       side_effect=stale_once), \
                        mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    ok = hao._invalidate_terminal_grant(
                        "local", "w1:p1", grant_id, led, False)
            finally:
                release.set()
                thread.join(5)
        self.assertFalse(ok)
        self.assertIsNone(led.load_trust_bindings())
        self.assertEqual(self.pending_markers(), [])

    def test_lock_busy_fallback_never_writes_binding_table(self):
        self.reset_state()
        world, a = self._terminal_world()
        self._appear(a)
        grant_id = self.load_bindings()["bindings"]["local|w1:p1"]["grant_id"]
        led = self.ledger()
        writer = mock.Mock(
            side_effect=AssertionError("fallback must not write the table"))
        with self.patched_lock_root():
            release, thread = self._hold_lock_busy()
            try:
                with mock.patch.object(led, "write_trust_bindings", writer), \
                        mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    status = hao._verify_trust_binding(
                        None, "w1:p1", a["pane"], a["agent"], hao._roles())
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(status, "cleanup")
        writer.assert_not_called()
        self.assertTrue(os.path.isfile(self.marker_path(grant_id)))

    def test_revoke_removes_pending_marker_and_allows_new_grant(self):
        self.reset_state()
        world, a = self._terminal_world()
        self._appear(a)
        grant_id = self.load_bindings()["bindings"]["local|w1:p1"]["grant_id"]
        marker = self.marker_path(grant_id)
        with self.patched_lock_root():
            release, thread = self._hold_lock_busy()
            try:
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    status = hao._verify_trust_binding(
                        None, "w1:p1", a["pane"], a["agent"], hao._roles())
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(status, "cleanup")
        self.assertTrue(os.path.isfile(marker))
        rc, out, err, _gate = self.revoke_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(self.binding_path()))
        self.assertEqual(self.pending_markers(), [])
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        self.assertIn("local|w1:p1", self.load_bindings()["bindings"])

    def test_revoke_last_seats_leaves_no_markers_or_table(self):
        self.reset_state()
        world, a = self._terminal_world()
        c = world.add_pane("w1:p3", label="", workspace="w1",
                           kind="codex", name="alder")
        c["agent"]["agent_session"] = None
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p3", name="clover", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        self._appear(a)
        self._appear(c, value="sess-clover")
        table = self.load_bindings()
        ids = [table["bindings"][key]["grant_id"]
               for key in ("local|w1:p1", "local|w1:p3")]
        with self.patched_lock_root():
            release, thread = self._hold_lock_busy()
            try:
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    statuses = [
                        hao._verify_trust_binding(
                            None, pane, entry["pane"], entry["agent"],
                            hao._roles())
                        for pane, entry in (("w1:p1", a), ("w1:p3", c))
                    ]
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(statuses, ["cleanup", "cleanup"])
        self.assertEqual(len(self.pending_markers()), 2)
        for gid in ids:
            self.assertTrue(os.path.isfile(self.marker_path(gid)))
        for pane, name in (("w1:p1", "raven"), ("w1:p3", "clover")):
            rc, out, err, _gate = self.revoke_human(
                world, pane=pane, name=name, role="analyst")
            self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.pending_markers(), [])
        self.assertFalse(os.path.exists(self.binding_path()))

    def test_clean_keeps_marker_with_existing_grant(self):
        self.reset_state()
        world, a = self._terminal_world()
        self._appear(a)
        grant_id = self.load_bindings()["bindings"]["local|w1:p1"]["grant_id"]
        marker = self.marker_path(grant_id)
        with self.patched_lock_root():
            release, thread = self._hold_lock_busy()
            try:
                with mock.patch.object(hao, "_TRUST_LOCK_TIMEOUT", 0.2):
                    status = hao._verify_trust_binding(
                        None, "w1:p1", a["pane"], a["agent"], hao._roles())
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(status, "cleanup")
        self.assertTrue(os.path.isfile(marker))
        for argv in (["clean", "--json"], ["clean", "--all", "--json"]):
            with self.subTest(argv=argv):
                rc, out, err = self.run_full(world, argv)
                self.assertEqual(rc, 0, (out, err))
                self.assertTrue(os.path.isfile(marker))
                self.assertIn("local|w1:p1",
                              self.load_bindings()["bindings"])
        self.ledger().Ledger()._tidy()
        self.assertTrue(os.path.isfile(marker))
        self.assertIn("local|w1:p1", self.load_bindings()["bindings"])

    def test_shared_verification_rejects_agent_coordinate_conflicts(self):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        roles = hao._roles()
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", a["pane"], a["agent"], roles), "active")
        bad_pane = dict(a["agent"], pane_id="w9:p9")
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", a["pane"], bad_pane, roles), "invalid")
        bad_ws = dict(a["agent"], workspace_id="w9")
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", a["pane"], bad_ws, roles), "invalid")
        good = dict(a["agent"], pane_id="w1:p1", workspace_id="w1")
        self.assertEqual(hao._verify_trust_binding(
            None, "w1:p1", a["pane"], good, roles), "active")


class TestCommandStartCallerGeneration(BindingCase):
    """The caller grant generation is pinned when the command starts."""

    def delegating_world(self, target_label=""):
        world = self.world()
        a = world.add_pane("w1:p1", label="", workspace="w1",
                           kind="claude", name="alder")
        b = world.add_pane("w2:p9", label=target_label, workspace="w2",
                           kind="claude", name="alder")
        rc, out, err, _gate = self.grant_human(
            world, pane="w1:p1", name="raven", role="analyst")
        self.assertEqual(rc, 0, (out, err))
        world.connect_caller(a["agent_pid"])
        world.calls = []
        return world, a, b

    def mutate_caller_grant(self, new_grant="b" * 32):
        led = self.ledger()
        table = led.load_trust_bindings()
        table["bindings"]["local|w1:p1"]["grant_id"] = new_grant
        led.write_trust_bindings(table)

    def after_call(self, world, prefix, action, nth=1):
        state = {"n": 0, "fired": False}

        def hook(w, call, machine):
            if state["fired"]:
                return
            if list(call)[:len(prefix)] == prefix:
                state["n"] += 1
                if state["n"] == nth:
                    state["fired"] = True
                    action()

        world.after_hooks.append(hook)
        return state

    def assert_delegated_rejected(self, world, b, target_label, rc, out,
                                  err):
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_payload(out)["error_code"],
                         "E_TRUST_AUTHORITY")
        self.assertIn("not the one trust was granted to", err)
        self.assertEqual(world.renames(), [])
        self.assertEqual(b["pane"]["label"], target_label)
        self.assertEqual(b["agent"]["name"], "alder")
        self.assertNotIn("granted_by", out)

    def test_delegated_resolution_regrant_rejected_for_name_and_label(self):
        cases = (
            ("name", "alder", "", ["pane", "list"], "name"),
            ("name", "alder", "", ["agent", "list"], "name"),
            ("label", "hao-alder-developer", "hao-alder-developer",
             ["pane", "list"], "name"),
            ("label", "hao-alder-developer", "hao-alder-developer",
             ["agent", "list"], "name"),
            ("alias", "alder", "", ["pane", "list"], "n"),
        )
        for label, target, target_label, prefix, cmd in cases:
            with self.subTest(selector=label, query=prefix[0]):
                self.reset_state()
                world, _a, b = self.delegating_world(
                    target_label=target_label)
                seen = {}

                def mutate():
                    self.mutate_caller_grant("b" * 32)
                    seen["table"] = json.loads(json.dumps(
                        self.load_bindings()))

                fired = self.after_call(world, prefix, mutate, nth=1)
                argv = [cmd, target, "birch", "--role", "analyst",
                        "--trusted", "--json"]
                rc, out, err = self.run_full(
                    world, argv, env={"HERDR_PANE_ID": "w1:p1"})
                self.assertTrue(fired["fired"], (label, prefix))
                self.assert_delegated_rejected(
                    world, b, target_label, rc, out, err)
                self.assertEqual(self.load_bindings(), seen["table"])
                rc2, out2, err2 = self.run_full(
                    world, argv, env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc2, 0, (out2, err2))
                data = json.loads(out2.strip().splitlines()[-1])
                self.assertEqual(data["granted_by"], "agent:raven")
                self.assertEqual(b["pane"]["label"],
                                 "hao-birch-analyst-#trusted")
                self.assertEqual(b["agent"]["name"], "birch")

    def test_delegated_caller_self_query_regrant_rejected(self):
        for prefix in (["pane", "get", "w1:p1"],
                       ["agent", "get", "w1:p1"]):
            with self.subTest(query=prefix):
                self.reset_state()
                world, _a, b = self.delegating_world()
                fired = self.after_call(
                    world, prefix,
                    lambda: self.mutate_caller_grant("b" * 32), nth=1)
                rc, out, err = self.delegate(
                    world, caller_pane="w1:p1", target_pane="alder",
                    name="birch")
                self.assertTrue(fired["fired"], prefix)
                self.assert_delegated_rejected(world, b, "", rc, out, err)
                rc2, out2, err2 = self.delegate(
                    world, caller_pane="w1:p1", target_pane="alder",
                    name="birch")
                self.assertEqual(rc2, 0, (out2, err2))
                self.assertEqual(b["pane"]["label"],
                                 "hao-birch-analyst-#trusted")

    def test_delegated_entry_states_absent_and_invalid_rejected(self):
        for case in ("absent", "invalid", "new_generation"):
            with self.subTest(case=case):
                self.reset_state()
                world, _a, b = self.delegating_world()
                led = self.ledger()
                saved = json.loads(json.dumps(self.load_bindings()))
                binding_path = self.binding_path()
                if case == "absent":
                    led.remove_trust_bindings_file()

                    def restore():
                        led.write_trust_bindings(
                            json.loads(json.dumps(saved)))
                elif case == "invalid":
                    self.write_raw("{corrupt")
                    os.chmod(binding_path, 0o600)

                    def restore():
                        led.write_trust_bindings(
                            json.loads(json.dumps(saved)))
                else:
                    def restore():
                        self.mutate_caller_grant("b" * 32)

                fired = self.after_call(
                    world, ["pane", "list"], restore, nth=1)
                rc, out, err = self.delegate(
                    world, caller_pane="w1:p1", target_pane="alder",
                    name="birch")
                self.assertTrue(fired["fired"], case)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy_payload(out)["error_code"],
                                 "E_TRUST_AUTHORITY")
                if case == "absent":
                    self.assertIn("without a recorded session binding", err)
                elif case == "invalid":
                    self.assertIn("trust binding record cannot be read", err)
                else:
                    self.assertIn("not the one trust was granted to", err)
                self.assertEqual(world.renames(), [])
                self.assertEqual(b["pane"]["label"], "")
                self.assertEqual(b["agent"]["name"], "alder")
                self.assertNotIn("granted_by", out)
                current = self.load_bindings()
                if case == "new_generation":
                    expected = json.loads(json.dumps(saved))
                    expected["bindings"]["local|w1:p1"]["grant_id"] = \
                        "b" * 32
                    self.assertEqual(current, expected)
                else:
                    self.assertEqual(current, saved)
                rc2, out2, err2 = self.delegate(
                    world, caller_pane="w1:p1", target_pane="alder",
                    name="birch")
                self.assertEqual(rc2, 0, (out2, err2))
                self.assertEqual(b["pane"]["label"],
                                 "hao-birch-analyst-#trusted")
                self.assertEqual(b["agent"]["name"], "birch")

    def test_entry_capture_scope_and_lstat_shortcut(self):
        self.reset_state()
        fake_args = types.SimpleNamespace()
        old_pane = os.environ.get("HERDR_PANE_ID")
        try:
            os.environ["HERDR_PANE_ID"] = "w2:p9"
            with mock.patch.object(
                    self.ledger(), "load_trust_bindings",
                    side_effect=AssertionError("no read")), \
                    mock.patch.object(
                        hao, "run_herdr",
                        side_effect=AssertionError("no herdr call")):
                snap = hao._capture_trust_caller_entry("stop", fake_args)
                self.assertEqual(snap["status"], "absent")
                self.assertIsNone(snap["grant_id"])
                self.assertEqual(snap["pane"], "w2:p9")
                bask = hao._capture_trust_caller_entry(
                    "ask", types.SimpleNamespace(classification=None, card=None))
                self.assertEqual(bask["status"], "absent")
                bsay = hao._capture_trust_caller_entry(
                    "say", types.SimpleNamespace(classification=None))
                self.assertEqual(bsay["status"], "absent")
            world = self.world()
            world.add_pane("w2:p9", label="", workspace="w2",
                           kind="claude", name="alder")
            rc, out, err, _gate = self.grant_human(world, name="raven")
            self.assertEqual(rc, 0, (out, err))
            with mock.patch.object(
                    hao, "run_herdr",
                    side_effect=AssertionError("no herdr call")):
                snap = hao._capture_trust_caller_entry("stop", fake_args)
                self.assertEqual(snap["status"], "present")
                table = self.load_bindings()
                expected_grant = table["bindings"]["local|w2:p9"]["grant_id"]
                self.assertEqual(snap["grant_id"], expected_grant)
                self.assertEqual(
                    hao._capture_trust_caller_entry(
                        "name", types.SimpleNamespace(trusted=True))[
                        "status"], "present")
                self.assertEqual(
                    hao._capture_trust_caller_entry(
                        "ask", types.SimpleNamespace(
                            classification="sensitive", card=None))[
                        "status"], "present")
                self.assertIsNone(hao._capture_trust_caller_entry(
                    "name", types.SimpleNamespace(trusted=False)))
                bare_ask = hao._capture_trust_caller_entry(
                    "ask", types.SimpleNamespace(classification=None, card=None))
                self.assertEqual(bare_ask["status"], "present")
                self.assertEqual(bare_ask["grant_id"], expected_grant)
                bare_say = hao._capture_trust_caller_entry(
                    "say", types.SimpleNamespace(classification=None))
                self.assertEqual(bare_say["status"], "present")
                self.assertEqual(bare_say["grant_id"], expected_grant)
                self.assertEqual(
                    hao._capture_trust_caller_entry(
                        "status", types.SimpleNamespace(show_trust=False))[
                        "status"], "present")
                self.assertIsNone(hao._capture_trust_caller_entry(
                    "list", fake_args))
                self.assertIsNone(hao._capture_trust_caller_entry(
                    "doctor", fake_args))
            os.environ.pop("HERDR_PANE_ID", None)
            self.assertIsNone(hao._capture_trust_caller_entry(
                "stop", fake_args))
        finally:
            if old_pane is None:
                os.environ.pop("HERDR_PANE_ID", None)
            else:
                os.environ["HERDR_PANE_ID"] = old_pane


if __name__ == "__main__":
    unittest.main()
