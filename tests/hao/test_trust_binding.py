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

    def binding_path(self):
        return os.path.join(self.state, BINDING_NAME)

    def reset_state(self):
        shutil.rmtree(self.state, ignore_errors=True)
        parent = os.path.dirname(self.state)
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)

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
        st = os.lstat(self.state)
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



    def test_path_anchor_normalization_and_validation(self):
        for label, value in (
                ("relative", "session.json"),
                ("dotdot", "/tmp/../session.json"),
                ("control", "/tmp/sess\n.json"),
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
                                   "value": "/home//u/./session.json"}})
        rc, out, err, gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        raw = self.raw_bindings_text()
        self.assertNotIn("/home/u", raw)
        self.assertNotIn("session.json", raw)
        table = json.loads(raw)
        rec = table["bindings"]["local|w2:p9"]
        self.assertEqual(rec["anchor_kind"], "session")
        self.assertEqual(rec["session"]["kind"], "path")
        expected = hashlib.sha256((
            table["salt"] + "\0" + "hao-trust-binding\0" + "v1" + "\0" +
            "local|w2:p9" + "\0" + "session.value.path" + "\0" +
            "/home/u/session.json").encode("utf-8")).hexdigest()
        self.assertEqual(rec["session"]["value"], expected)
        # path anchor without terminal id is rejected on first grant
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2", kind="pi",
                       name="alder", agent_fields={
                           "terminal_id": None,
                           "agent_session": {
                               "source": "herdr:pi", "agent": "pi",
                               "kind": "path",
                               "value": "/home/u/session.json"}})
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
            os.chmod(self.state, 0o755)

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
            text = self.raw_bindings_text()
            key = '"local|w2:p9":'
            pos = text.index(key) + len(key)
            self.write_raw(text[:pos] + '{' + text[pos:])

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
                               "value": "/home/u/session.json"}})
        rc, out, err, _gate = self.grant_human(world, name="raven")
        self.assertEqual(rc, 0, (out, err))
        table = self.load_bindings()
        rec = table["bindings"]["local|w2:p9"]
        value_digest = rec["session"]["value"]
        # same raw value with kind id must not produce the same digest
        other = hashlib.sha256((
            table["salt"] + "\0" + "hao-trust-binding\0" + "v1" + "\0" +
            "local|w2:p9" + "\0" + "session.value.id" + "\0" +
            "/home/u/session.json").encode("utf-8")).hexdigest()
        self.assertNotEqual(value_digest, other)

    def test_remote_binding_key_uses_canonical_machine_id(self):
        world = self.world()
        world.add_pane("w2:p9", label="", workspace="w2",
                       kind="claude", name="alder")
        world.widths[("lab", "w2:p9")] = 112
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
        remote.widths[("lab", "w2:p9")] = 112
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
        secret_path = "/tmp/LEAK-path/session.json"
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


if __name__ == "__main__":
    unittest.main()
