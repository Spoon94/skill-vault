"""Instance pinning tests for the human and delegated trust entries."""

import contextlib
import errno
import io
import json
import os
import select
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_trust_marker import (  # noqa: E402
    FullWorld, World, TrustCase, hao, run_cli,
)
import test_trust_pty as pty_mod  # noqa: E402

PANE = "w2:p9"
WARNING = (
    "hao name: warning: the target process generation cannot be observed; "
    "this grant verifies terminal and session identity only"
)


def _session(value="sess-alpha", kind="id", source="herdr:claude",
             agent="claude"):
    return {"source": source, "agent": agent, "kind": kind, "value": value}


def _effect(fn):
    def call(*_args, **_kwargs):
        return fn()
    return call


class RealAgentWorld(World):
    """World stub returning full herdr v0.9.5 agent objects."""

    def fake(self, args, machine=None):
        a = list(args)
        if a[:2] == ["agent", "get"]:
            self.calls.append((machine, tuple(a)))
            agent = self._agent(a[2])
            if agent is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            return 0, json.dumps({"result": {"agent": agent}}), ""
        return super().fake(args, machine)


def make_metadata_world(kind, terminal_id="term-alpha", session=None,
                        pane_has=True, agent_has=True, workspace="w2"):
    """Build a target world with real-shaped pane and agent metadata."""
    session = _session() if session is None else session
    if kind == "full":
        world = FullWorld()
        target = world.add_pane(
            PANE, label="", workspace=workspace, kind="claude", name="alder")
        pane_obj, agent_obj = target["pane"], target["agent"]
    else:
        pane_obj = {"pane_id": PANE, "workspace_id": workspace, "label": "",
                    "agent": "claude", "cwd": "repo"}
        agent_obj = {"pane_id": PANE, "workspace_id": workspace,
                     "name": "alder", "agent": "claude",
                     "agent_status": "idle"}
    for obj in (pane_obj, agent_obj):
        obj.pop("terminal_id", None)
        obj.pop("agent_session", None)
    if pane_has:
        pane_obj["terminal_id"] = terminal_id
        pane_obj["agent_session"] = dict(session)
    if agent_has:
        agent_obj["terminal_id"] = terminal_id
        agent_obj["agent_session"] = dict(session)
    if kind != "full":
        world = RealAgentWorld(panes=[pane_obj], agents=[agent_obj])
        pane_obj = world._pane(PANE)
        agent_obj = world._agent(PANE)
    return world, pane_obj, agent_obj


class TestTrustInstanceSnapshot(unittest.TestCase):
    def test_snapshot_identity_values_and_sources(self):
        pane = {
            "terminal_id": "term-pane",
            "agent_session": {"b": 2, "a": {"y": 1, "x": 0}},
            "agent": "claude",
            "id": {"nested": True},
            "pid": True,
            "revision": 3,
            "state_change_seq": 7,
            "agent_status": "idle",
        }
        agent = {
            "terminal_id": "term-agent",
            "agent_session": {},
            "agent": "claude",
            "id": "aid-id",
            "agent_id": "aid",
            "pid": 123,
            "revision": 4,
            "state_change_seq": 9,
            "agent_status": "working",
        }
        snap = hao._trust_instance_snapshot(pane, agent)
        self.assertEqual(snap[("pane", "terminal_id")], "term-pane")
        self.assertEqual(snap[("pane", "agent_session")],
                         '{"a":{"x":0,"y":1},"b":2}')
        self.assertEqual(snap[("pane", "agent")], "claude")
        self.assertEqual(snap[("agent", "terminal_id")], "term-agent")
        self.assertEqual(snap[("agent", "agent")], "claude")
        self.assertEqual(snap[("agent", "id")], "aid-id")
        self.assertEqual(snap[("agent", "agent_id")], "aid")
        self.assertEqual(snap[("agent", "pid")], 123)
        self.assertNotIn(("agent", "agent_session"), snap)
        self.assertNotIn(("pane", "id"), snap)
        self.assertNotIn(("pane", "pid"), snap)
        for key in ("revision", "state_change_seq", "agent_status"):
            self.assertNotIn(("pane", key), snap)
            self.assertNotIn(("agent", key), snap)

        for value in (None, "", {}):
            empty = hao._trust_instance_snapshot(
                {"terminal_id": value, "agent_session": value}, {})
            self.assertEqual(empty, {})

        for value in (False, [], ["x"], 0):
            kept = hao._trust_instance_snapshot(
                {"terminal_id": value}, {"agent_session": value})
            self.assertEqual(kept[("pane", "terminal_id")], value)
            self.assertEqual(kept[("agent", "agent_session")], value)

        raw = hao._trust_instance_snapshot(
            {"terminal_id": "  "}, {"agent_session": "raw-session"})
        self.assertEqual(raw[("pane", "terminal_id")], "  ")
        self.assertEqual(raw[("agent", "agent_session")], "raw-session")


class TestTrustInstancePinning(TrustCase):
    def run_full(self, world, argv, env=None, patch_gate=None):
        e = dict(self.base_env)
        if env:
            e.update(env)
        gate = patch_gate
        if gate is None:
            gate = mock.Mock(side_effect=AssertionError(
                "human gate must not run"))
        with mock.patch.object(hao, "run_herdr", side_effect=world.fake), \
                mock.patch.object(hao, "_os_process_info",
                                  side_effect=world.os_info), \
                mock.patch.object(hao, "_os_direct_children",
                                  side_effect=world.os_children), \
                mock.patch.object(hao, "_os_process_pane_env_values",
                                  side_effect=world.os_env_values), \
                mock.patch.object(hao, "_trust_gate", gate):
            return run_cli(argv, e)

    def run_instance(self, world, argv, env=None, patch_gate=None):
        if isinstance(world, FullWorld):
            return self.run_full(world, argv, env=env,
                                 patch_gate=patch_gate)
        return self.run_world(world, argv, env=env, patch_gate=patch_gate)

    def grant_args(self, name="birch", extra=()):
        return ["name", PANE, name, "--role", "analyst", "--trusted",
                *extra, "--json"]

    def assert_policy(self, rc, out, code):
        self.assertEqual(rc, 11, out)
        self.assertEqual(self.policy_payload(out)["error_code"], code)

    def assert_untouched(self, world):
        self.assertEqual(world.renames(), [])
        self.assertEqual(world._agent(PANE)["name"], "alder")
        self.assertEqual(world._pane(PANE)["label"], "")

    def test_human_local_process_restart_with_same_metadata_rejected(self):
        world = FullWorld()
        target = world.add_pane(
            PANE, label="", workspace="w2", kind="claude", name="alder")

        def restart(*_a, **_k):
            world.processes.pop(target["agent_pid"])
            new_pid = world.alloc_pid()
            world.add_process(new_pid, target["shell_pid"],
                              "2026-12-22 11:11:11", 1, "claude")
            info = world.process_info[PANE]
            info["foreground_process_group_id"] = new_pid
            info["foreground_processes"] = [
                {"pid": new_pid, "name": "claude", "argv0": "claude"}]

        gate = mock.Mock(side_effect=restart)
        rc, out, err = self.run_full(
            world, self.grant_args(), patch_gate=gate)
        self.assert_policy(rc, out, "E_TRUST_BINDING")
        gate.assert_called_once()
        self.assertNotIn("granted_by", out)
        self.assert_untouched(world)
        self.assertEqual(target["agent"]["terminal_id"], "term-w2_p9")
        self.assertEqual(target["agent"]["agent_session"]["value"],
                         "sess-w2_p9")
        self.assertNotIn(WARNING, err)

    def test_human_target_terminal_and_session_changes_rejected(self):
        for world_kind in ("full", "world"):
            for source in ("pane", "agent"):
                with self.subTest(world=world_kind, source=source,
                                  key="terminal_id"):
                    world, pane_obj, agent_obj = make_metadata_world(
                        world_kind)
                    target_obj = pane_obj if source == "pane" else agent_obj

                    def change_terminal():
                        target_obj["terminal_id"] = "term-rotated"

                    gate = mock.Mock(side_effect=_effect(change_terminal))
                    rc, out, err = self.run_instance(
                        world, self.grant_args(), patch_gate=gate)
                    self.assert_policy(rc, out, "E_TRUST_BINDING")
                    gate.assert_called_once()
                    self.assert_untouched(world)
                for field in ("value", "kind", "source", "agent"):
                    with self.subTest(world=world_kind, source=source,
                                      key="agent_session." + field):
                        world, pane_obj, agent_obj = make_metadata_world(
                            world_kind)
                        target_obj = (pane_obj if source == "pane"
                                      else agent_obj)

                        def change_session():
                            updated = dict(target_obj["agent_session"])
                            updated[field] = (
                                str(updated.get(field)) + "-rot")
                            target_obj["agent_session"] = updated

                        gate = mock.Mock(side_effect=_effect(change_session))
                        rc, out, err = self.run_instance(
                            world, self.grant_args(), patch_gate=gate)
                        self.assert_policy(rc, out, "E_TRUST_BINDING")
                        gate.assert_called_once()
                        self.assert_untouched(world)

    def test_human_target_identity_presence_changes_rejected(self):
        for world_kind in ("full", "world"):
            for source in ("pane", "agent"):
                for key in ("terminal_id", "agent_session"):
                    with self.subTest(world=world_kind, source=source,
                                      key=key, case="present_to_absent"):
                        world, pane_obj, agent_obj = make_metadata_world(
                            world_kind)
                        target_obj = (pane_obj if source == "pane"
                                      else agent_obj)

                        def remove():
                            target_obj.pop(key, None)

                        gate = mock.Mock(side_effect=_effect(remove))
                        rc, out, err = self.run_instance(
                            world, self.grant_args(), patch_gate=gate)
                        self.assert_policy(rc, out, "E_TRUST_BINDING")
                        gate.assert_called_once()
                        self.assert_untouched(world)
                    with self.subTest(world=world_kind, source=source,
                                      key=key, case="absent_to_present"):
                        world, pane_obj, agent_obj = make_metadata_world(
                            world_kind, pane_has=False, agent_has=False)
                        target_obj = (pane_obj if source == "pane"
                                      else agent_obj)

                        def add():
                            if key == "terminal_id":
                                target_obj[key] = "term-new"
                            else:
                                target_obj[key] = _session(value="sess-new")

                        gate = mock.Mock(side_effect=_effect(add))
                        rc, out, err = self.run_instance(
                            world, self.grant_args(), patch_gate=gate)
                        self.assert_policy(rc, out, "E_TRUST_BINDING")
                        gate.assert_called_once()
                        self.assert_untouched(world)

    def test_remote_human_target_terminal_and_session_changes_rejected(self):
        for world_kind in ("full", "world"):
            for source in ("pane", "agent"):
                for key in ("terminal_id", "agent_session"):
                    with self.subTest(world=world_kind, source=source,
                                      key=key):
                        world, pane_obj, agent_obj = make_metadata_world(
                            world_kind)
                        world.widths[("lab", PANE)] = 112
                        target_obj = (pane_obj if source == "pane"
                                      else agent_obj)

                        def change():
                            if key == "terminal_id":
                                target_obj[key] = "term-remote-rotated"
                            else:
                                target_obj[key] = _session(
                                    value="sess-remote-rotated")

                        gate = mock.Mock(side_effect=_effect(change))
                        rc, out, err = self.run_instance(
                            world,
                            self.grant_args(extra=("--machine", "lab")),
                            patch_gate=gate)
                        self.assert_policy(rc, out, "E_TRUST_BINDING")
                        gate.assert_called_once()
                        self.assert_untouched(world)
                        self.assertNotIn(WARNING, err)
                        calls = [call for _machine, call in world.calls]
                        self.assertFalse(any(
                            call[:2] == ["pane", "process-info"]
                            for call in calls))
                        if world_kind == "full":
                            self.assertEqual(world.os_probe_calls, [])

    def test_conflicting_pane_and_agent_identity_rejected_before_gate(self):
        for world_kind in ("full", "world"):
            for key in ("terminal_id", "agent_session"):
                with self.subTest(world=world_kind, key=key):
                    world, pane_obj, agent_obj = make_metadata_world(
                        world_kind)
                    if key == "terminal_id":
                        pane_obj["terminal_id"] = "term-pane-conflict"
                        agent_obj["terminal_id"] = "term-agent-conflict"
                    else:
                        pane_obj["agent_session"] = _session(
                            value="pane-session-conflict")
                        agent_obj["agent_session"] = _session(
                            value="agent-session-conflict")
                    gate = mock.Mock(
                        side_effect=AssertionError("gate must not run"))
                    rc, out, err = self.run_instance(
                        world, self.grant_args(), patch_gate=gate)
                    self.assert_policy(rc, out, "E_TRUST_BINDING")
                    gate.assert_not_called()
                    self.assert_untouched(world)
                    calls = [call for _machine, call in world.calls]
                    self.assertFalse(any(
                        call[:2] == ["pane", "process-info"]
                        for call in calls))
                    if world_kind == "full":
                        self.assertEqual(world.os_probe_calls, [])

    def test_human_grant_tolerates_agent_status_and_revision_changes(self):
        for world_kind in ("full", "world"):
            for start, end in (("idle", "working"), ("working", "idle")):
                with self.subTest(world=world_kind, start=start, end=end):
                    world, _pane_obj, agent_obj = make_metadata_world(
                        world_kind)
                    agent_obj["agent_status"] = start
                    agent_obj["revision"] = 10
                    agent_obj["state_change_seq"] = 100

                    def flip():
                        agent_obj["agent_status"] = end
                        agent_obj["revision"] = (
                            agent_obj.get("revision", 0) + 1)
                        agent_obj["state_change_seq"] = (
                            agent_obj.get("state_change_seq", 0) + 1)

                    gate = mock.Mock(side_effect=_effect(flip))
                    rc, out, err = self.run_instance(
                        world, self.grant_args(), patch_gate=gate)
                    self.assertEqual(rc, 0, (out, err))
                    data = json.loads(out.strip().splitlines()[-1])
                    self.assertTrue(data["ok"])
                    self.assertEqual(data["granted_by"], "human")
                    self.assertEqual(world._agent(PANE)["name"], "birch")
                    self.assertEqual(world._pane(PANE)["label"],
                                     "hao-birch-analyst-#trusted")
                    self.assertEqual(
                        len(world.renames(("agent", "rename"))), 1)
                    self.assertEqual(
                        len(world.renames(("pane", "rename"))), 1)
                    if world_kind == "full":
                        self.assertNotIn(WARNING, err)
                    else:
                        self.assertIn(WARNING, err)

    def test_human_local_unobservable_generation_warns_and_grants(self):
        world, _pane_obj, _agent_obj = make_metadata_world("world")
        gate = mock.Mock(return_value=None)
        rc, out, err = self.run_instance(
            world, self.grant_args(), patch_gate=gate)
        self.assertEqual(rc, 0, (out, err))
        lines = out.splitlines()
        self.assertEqual(len(lines), 1, out)
        data = json.loads(lines[0])
        self.assertTrue(data["ok"])
        self.assertEqual(data["granted_by"], "human")
        self.assertEqual(data["label"], "hao-birch-analyst-#trusted")
        self.assertEqual(err.strip().splitlines(), [WARNING])
        gate.assert_called_once()
        self.assertEqual(world._agent(PANE)["name"], "birch")
        self.assertEqual(world._pane(PANE)["label"],
                         "hao-birch-analyst-#trusted")

    def test_native_session_and_terminal_id_never_echoed(self):
        secret_term = "term-visible-one"
        secret_value = "sess-visible-two"
        secret_source = "herdr:claude-visible-source"
        secrets = (secret_term, secret_value, secret_source)
        session = _session(value=secret_value, source=secret_source)
        rotated_term = "term-SECRET-rotated-2j3k4l"
        rotated_value = "sess-SECRET-rotated-5m6n7o"
        for world_kind in ("full", "world"):
            with self.subTest(world=world_kind, case="success"):
                world, _pane_obj, _agent_obj = make_metadata_world(
                    world_kind, terminal_id=secret_term, session=session)
                gate = mock.Mock(return_value=None)
                rc, out, err = self.run_instance(
                    world, self.grant_args(), patch_gate=gate)
                self.assertEqual(rc, 0, (out, err))
                for secret in secrets:
                    self.assertNotIn(secret, out)
                    self.assertNotIn(secret, err)
            with self.subTest(world=world_kind, case="refusal"):
                world, _pane_obj, agent_obj = make_metadata_world(
                    world_kind, terminal_id=secret_term, session=session)

                def rotate():
                    agent_obj["terminal_id"] = rotated_term
                    agent_obj["agent_session"] = _session(
                        value=rotated_value, source=secret_source)

                gate = mock.Mock(side_effect=_effect(rotate))
                rc, out, err = self.run_instance(
                    world, self.grant_args(), patch_gate=gate)
                self.assert_policy(rc, out, "E_TRUST_BINDING")
                for secret in (*secrets, rotated_term, rotated_value):
                    self.assertNotIn(secret, out)
                    self.assertNotIn(secret, err)

    def test_managed_grant_requires_target_process_binding(self):
        for world_kind in ("full", "world"):
            with self.subTest(world=world_kind):
                if world_kind == "full":
                    world = FullWorld()
                    world.add_pane(
                        PANE, label="", workspace="w2", kind="claude",
                        name="alder")
                    world.process_info.pop(PANE, None)
                else:
                    world, _pane_obj, _agent_obj = make_metadata_world(
                        "world")
                gate = mock.Mock(side_effect=AssertionError(
                    "delegated grant must not call the human gate"))
                rc, out, err = self.run_instance(
                    world, self.grant_args(),
                    env={"HERDR_PANE_ID": "w1:p1"}, patch_gate=gate)
                self.assert_policy(rc, out, "E_TRUST_AUTHORITY")
                gate.assert_not_called()
                self.assert_untouched(world)
                self.assertNotIn(WARNING, err)


PTY_TERM_INITIAL = "term-PTY-SECRET-a1"
PTY_TERM_ROTATED = "term-PTY-ROTATED-a2"
PTY_SESS_INITIAL = {
    "source": "herdr:claude-pty-src-SECRET-b1",
    "agent": "claude",
    "kind": "id",
    "value": "sess-PTY-value-SECRET-b2",
}
PTY_SESS_ROTATED = {
    "source": "herdr:claude-pty-src-ROTATED-c1",
    "agent": "claude",
    "kind": "id",
    "value": "sess-PTY-value-ROTATED-c2",
}
PTY_SECRETS = (
    PTY_TERM_INITIAL, PTY_TERM_ROTATED,
    PTY_SESS_INITIAL["source"], PTY_SESS_INITIAL["value"],
    PTY_SESS_ROTATED["source"], PTY_SESS_ROTATED["value"],
)


def _pty_child(state_dir, trigger):
    def child():
        pty_mod._clean_trust_env()
        os.environ["HAO_STATE_DIR"] = state_dir
        panes = [{"pane_id": PANE, "workspace_id": "w2", "label": "",
                  "agent": "claude", "cwd": "repo"}]
        agents = [{"pane_id": PANE, "workspace_id": "w2",
                   "name": "alder", "agent": "claude",
                   "agent_status": "idle",
                   "terminal_id": PTY_TERM_INITIAL,
                   "agent_session": dict(PTY_SESS_INITIAL)}]
        rotated = [False]
        renames = []

        def fake(args, machine=None):
            a = list(args)
            if not rotated[0] and os.path.exists(trigger):
                agents[0]["terminal_id"] = PTY_TERM_ROTATED
                agents[0]["agent_session"] = dict(PTY_SESS_ROTATED)
                rotated[0] = True
            if a[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": agents}}), ""
            if a[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {"panes": panes}}), ""
            if a[:2] == ["pane", "get"]:
                for pane in panes:
                    if pane["pane_id"] == a[2]:
                        return 0, json.dumps({"result": {"pane": pane}}), ""
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            if a[:2] == ["agent", "get"]:
                for agent in agents:
                    if agent["pane_id"] == a[2]:
                        return 0, json.dumps(
                            {"result": {"agent": agent}}), ""
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            if a[:2] == ["agent", "rename"]:
                renames.append(["agent", a[2], a[3]])
                for agent in agents:
                    if agent["pane_id"] == a[2]:
                        agent["name"] = a[3]
                        return 0, "", ""
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            if a[:2] == ["pane", "rename"]:
                renames.append(["pane", a[2], a[3]])
                for pane in panes:
                    if pane["pane_id"] == a[2]:
                        pane["label"] = a[3]
                        return 0, "", ""
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            if a[:2] == ["pane", "layout"]:
                pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
                return 0, json.dumps({"result": {"layout": {"panes": [
                    {"pane_id": pane_id,
                     "rect": {"width": 120}}]}}}), ""
            return 0, "{}", ""

        hao_pty = pty_mod.hao
        hao_pty.run_herdr = fake
        hao_pty._POLICY_ERROR = None
        hao_pty._ERROR_DETAIL = None
        hao_pty._JSON_OUTPUT = False
        hao_pty._JSON_HANDLED = False
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hao_pty.main(["name", PANE, "raven", "--role", "analyst",
                               "--trusted", "--json"])
        return json.dumps({
            "rc": rc, "out": out.getvalue(),
            "label": panes[0]["label"], "name": agents[0]["name"],
            "renames": renames, "rotated": rotated[0],
        })
    return child


def _run_pty_gated(child_fn, prompt_marker, between, answer, timeout=8.0):
    """Run child_fn in a real PTY; call between() after reading the prompt."""
    result_r, result_w = os.pipe()
    pid, master = pty_mod._pty.fork()
    if pid == 0:
        os.close(result_r)
        try:
            os.close(master)
        except OSError:
            pass
        try:
            payload = child_fn()
            if not isinstance(payload, bytes):
                payload = str(payload).encode("utf-8")
        except BaseException as exc:  # pragma: no cover - child diagnostics
            payload = f"EXCEPTION:{exc!r}".encode("utf-8", "replace")
        try:
            pty_mod._write_all(result_w, payload)
        finally:
            try:
                os.close(result_w)
            except OSError:
                pass
        os._exit(0)
    os.close(result_w)
    deadline = time.monotonic() + timeout
    output = b""
    payload = b""
    reaped = None
    result_open = True
    master_open = True
    try:
        output = pty_mod._read_until(master, prompt_marker, deadline)
        if prompt_marker not in output:
            raise AssertionError(
                f"expected prompt {prompt_marker!r}, got {output!r}")
        between()
        pty_mod._write_all(master, answer)
        while time.monotonic() < deadline:
            watch = []
            if master_open:
                watch.append(master)
            if result_open:
                watch.append(result_r)
            if watch:
                ready, _, _ = select.select(watch, [], [], 0.05)
                for fd in ready:
                    try:
                        chunk = os.read(fd, 4096)
                    except OSError as exc:
                        if exc.errno in (errno.EIO, errno.EBADF):
                            chunk = b""
                        else:
                            raise
                    if fd == master:
                        if not chunk:
                            master_open = False
                        else:
                            output += chunk
                    else:
                        if not chunk:
                            result_open = False
                        else:
                            payload += chunk
            else:
                time.sleep(0.01)
            done, _status = os.waitpid(pid, os.WNOHANG)
            if done == pid:
                reaped = _status
                break
        if reaped is None:
            raise AssertionError("PTY child did not exit before the timeout")
        while result_open:
            ready, _, _ = select.select([result_r], [], [], 0)
            if not ready:
                break
            try:
                chunk = os.read(result_r, 4096)
            except OSError as exc:
                if exc.errno in (errno.EIO, errno.EBADF):
                    break
                raise
            if not chunk:
                break
            payload += chunk
        if master_open:
            output += pty_mod._drain(master)
        return output, payload
    finally:
        try:
            os.close(master)
        except OSError:
            pass
        try:
            os.close(result_r)
        except OSError:
            pass
        if reaped is None:
            pty_mod._kill_and_reap(pid)


@unittest.skipIf(pty_mod.PTY_SKIP_REASON, pty_mod.PTY_SKIP_REASON or "")
class TestTrustInstancePTY(unittest.TestCase):
    def test_pty_target_rotation_after_full_prompt_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o700)
            state = os.path.join(tmp, "tasks")
            trigger = os.path.join(tmp, "rotate")
            marker = b"Type 'confirm trusted raven' to continue: "

            def rotate():
                with open(trigger, "w", encoding="utf-8") as fh:
                    fh.write("rotate")

            output, payload = _run_pty_gated(
                _pty_child(state, trigger), marker, rotate,
                b"confirm trusted raven\n")
            self.assertIn(b"Grant #trusted marker:", output)
            self.assertIn(b"pane: w2:p9", output)
            result = json.loads(payload.decode("utf-8"))
            self.assertTrue(result["rotated"], result)
            self.assertEqual(result["rc"], 11, result)
            data = json.loads(result["out"].strip().splitlines()[-1])
            self.assertFalse(data["ok"])
            self.assertEqual(data["error_code"], "E_TRUST_BINDING")
            self.assertEqual(result["label"], "")
            self.assertEqual(result["name"], "alder")
            self.assertEqual(result["renames"], [])
            self.assertNotIn("granted_by", result["out"])
            text = output.decode("utf-8", "replace") + result["out"]
            for secret in PTY_SECRETS:
                self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
