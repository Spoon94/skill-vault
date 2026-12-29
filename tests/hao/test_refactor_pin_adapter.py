"""PR1-R pin: adapter CLI external contract and backend call shape before split."""
import contextlib
import io
import json
import os
import sys
import types
import unittest
from unittest import mock

import test_adapter_lifecycle as AL

GOLDEN = {
    'probe_active': '{"rc": 0, "payload": {"ok": true, "action": "probe", "state": "active", "ownership": "none", "probe": "passed", "end_to_end": "observed", "reason": "ready", "next": "none"}, "out": "{\\"ok\\": true, \\"action\\": \\"probe\\", \\"state\\": \\"active\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"ready\\", \\"next\\": \\"none\\"}\\n", "err": "", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 5]]}',
    'probe_active_text': '{"rc": 0, "payload": {"ok": true, "action": "probe", "state": "active", "ownership": "none", "probe": "passed", "end_to_end": "observed", "reason": "ready", "next": "none"}, "out": "{\\"ok\\": true, \\"action\\": \\"probe\\", \\"state\\": \\"active\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"ready\\", \\"next\\": \\"none\\"}\\n", "err": "", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 5]]}',
    'probe_inactive': '{"rc": 6, "payload": {"ok": false, "action": "probe", "state": "inactive", "ownership": "none", "probe": "failed", "end_to_end": "unverified", "reason": "authorization_required", "next": "ask_admin"}, "out": "{\\"ok\\": false, \\"action\\": \\"probe\\", \\"state\\": \\"inactive\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"failed\\", \\"end_to_end\\": \\"unverified\\", \\"reason\\": \\"authorization_required\\", \\"next\\": \\"ask_admin\\"}\\n", "err": "hao adapter: authorization_required (exit 6)\\n", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": []}',
    'probe_unreachable': '{"rc": 7, "payload": {"ok": false, "action": "probe", "state": "unknown", "ownership": "none", "probe": "unverified", "end_to_end": "unverified", "reason": "unreachable", "next": "check_profile"}, "out": "{\\"ok\\": false, \\"action\\": \\"probe\\", \\"state\\": \\"unknown\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"unverified\\", \\"end_to_end\\": \\"unverified\\", \\"reason\\": \\"unreachable\\", \\"next\\": \\"check_profile\\"}\\n", "err": "hao adapter: unreachable (exit 7)\\n", "calls": [[["pane", "get", "w9:p8"], "lab"]], "probe": []}',
    'probe_exception': '{"rc": 11, "payload": {"ok": false, "action": "probe", "state": "blocked", "ownership": "none", "probe": "failed", "end_to_end": "unverified", "reason": "identity_changed", "next": "revalidate_route"}, "out": "{\\"ok\\": false, \\"action\\": \\"probe\\", \\"state\\": \\"blocked\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"failed\\", \\"end_to_end\\": \\"unverified\\", \\"reason\\": \\"identity_changed\\", \\"next\\": \\"revalidate_route\\"}\\n", "err": "hao adapter: policy_blocked (exit 11)\\n", "calls": [[["pane", "get", "w9:p8"], "lab"]], "probe": []}',
    'start_created': '{"rc": 0, "payload": {"ok": true, "action": "start", "state": "active", "ownership": "created", "probe": "passed", "end_to_end": "observed", "reason": "ready", "next": "none", "lease": "<LEASE>"}, "out": "{\\"ok\\": true, \\"action\\": \\"start\\", \\"state\\": \\"active\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"ready\\", \\"next\\": \\"none\\", \\"lease\\": \\"<LEASE>\\"}\\n", "err": "Allow adapter start for lab w9:p2? [y/N] \\n", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "run", "w9:p8", "python3 /opt/hao-admin/restricted_pull_loop.py /opt/hao/scripts/pull.py w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2]], "files": ["lab-w9_p2.json"]}',
    'start_created_text': '{"rc": 0, "payload": {"ok": true, "action": "start", "state": "active", "ownership": "created", "probe": "passed", "end_to_end": "observed", "reason": "ready", "next": "none", "lease": "<LEASE>"}, "out": "{\\"ok\\": true, \\"action\\": \\"start\\", \\"state\\": \\"active\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"ready\\", \\"next\\": \\"none\\", \\"lease\\": \\"<LEASE>\\"}\\n", "err": "Allow adapter start for lab w9:p2? [y/N] \\n", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "run", "w9:p8", "python3 /opt/hao-admin/restricted_pull_loop.py /opt/hao/scripts/pull.py w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2]], "files": ["lab-w9_p2.json"]}',
    'start_borrowed': '{"rc": 0, "payload": {"ok": true, "action": "start", "state": "active", "ownership": "borrowed", "probe": "passed", "end_to_end": "observed", "reason": "reused", "next": "none"}, "out": "{\\"ok\\": true, \\"action\\": \\"start\\", \\"state\\": \\"active\\", \\"ownership\\": \\"borrowed\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"reused\\", \\"next\\": \\"none\\"}\\n", "err": "", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 5]], "files": []}',
    'start_reconcile': '{"rc": 0, "payload": {"ok": true, "action": "start", "state": "active", "ownership": "created", "probe": "passed", "end_to_end": "observed", "reason": "ready", "next": "none", "lease": "<LEASE>"}, "out": "{\\"ok\\": true, \\"action\\": \\"start\\", \\"state\\": \\"active\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"ready\\", \\"next\\": \\"none\\", \\"lease\\": \\"<LEASE>\\"}\\n", "err": "", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2], ["lab", "w9:p2", 5]], "files": ["lab-w9_p2.json"]}',
    'start_recovery': '{"rc": 0, "payload": {"ok": true, "action": "start", "state": "active", "ownership": "created", "probe": "passed", "end_to_end": "observed", "reason": "ready", "next": "none", "lease": "<LEASE>"}, "out": "{\\"ok\\": true, \\"action\\": \\"start\\", \\"state\\": \\"active\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"ready\\", \\"next\\": \\"none\\", \\"lease\\": \\"<LEASE>\\"}\\n", "err": "", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2], ["lab", "w9:p2", 2], ["lab", "w9:p2", 2], ["lab", "w9:p2", 5]], "files": ["lab-w9_p2.json"]}',
    'start_closing_reject': '{"rc": 6, "payload": {"ok": false, "action": "start", "state": "unknown", "ownership": "created", "probe": "unverified", "end_to_end": "unverified", "reason": "busy", "next": "reconcile_original", "lease": "<LEASE>"}, "out": "{\\"ok\\": false, \\"action\\": \\"start\\", \\"state\\": \\"unknown\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"unverified\\", \\"end_to_end\\": \\"unverified\\", \\"reason\\": \\"busy\\", \\"next\\": \\"reconcile_original\\", \\"lease\\": \\"<LEASE>\\"}\\n", "err": "hao adapter: busy (exit 6)\\n", "calls": [], "probe": [["lab", "w9:p2", 2]], "files": ["lab-w9_p2.json"]}',
    'start_conflict_reject': '{"rc": 8, "payload": {"ok": false, "action": "start", "state": "unknown", "ownership": "none", "probe": "unverified", "end_to_end": "unverified", "reason": "unknown", "next": "recheck_lease", "lease": "<LEASE>"}, "out": "{\\"ok\\": false, \\"action\\": \\"start\\", \\"state\\": \\"unknown\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"unverified\\", \\"end_to_end\\": \\"unverified\\", \\"reason\\": \\"unknown\\", \\"next\\": \\"recheck_lease\\", \\"lease\\": \\"<LEASE>\\"}\\n", "err": "hao adapter: unknown (exit 8)\\n", "calls": [[["pane", "get", "w9:p8"], "lab"], [["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2], ["lab", "w9:p2", 5]], "files": ["lab-w9_p2.json", "lab-w9_p9.json"]}',
    'release_allowed': '{"rc": 0, "payload": {"ok": true, "action": "release", "state": "released", "ownership": "created", "probe": "passed", "end_to_end": "observed", "reason": "released", "next": "none"}, "out": "{\\"ok\\": true, \\"action\\": \\"release\\", \\"state\\": \\"released\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"released\\", \\"next\\": \\"none\\"}\\n", "err": "Allow adapter release for lab w9:p2? [y/N] \\n", "calls": [[["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "send-keys", "w9:p8", "ctrl+c"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2], ["lab", "w9:p2", 5]], "files": []}',
    'release_allowed_text': '{"rc": 0, "payload": {"ok": true, "action": "release", "state": "released", "ownership": "created", "probe": "passed", "end_to_end": "observed", "reason": "released", "next": "none"}, "out": "{\\"ok\\": true, \\"action\\": \\"release\\", \\"state\\": \\"released\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"released\\", \\"next\\": \\"none\\"}\\n", "err": "Allow adapter release for lab w9:p2? [y/N] \\n", "calls": [[["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"], [["pane", "send-keys", "w9:p8", "ctrl+c"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2], ["lab", "w9:p2", 5]], "files": []}',
    'release_busy': '{"rc": 6, "payload": {"ok": false, "action": "release", "state": "active", "ownership": "created", "probe": "passed", "end_to_end": "observed", "reason": "busy", "next": "reconcile_original"}, "out": "{\\"ok\\": false, \\"action\\": \\"release\\", \\"state\\": \\"active\\", \\"ownership\\": \\"created\\", \\"probe\\": \\"passed\\", \\"end_to_end\\": \\"observed\\", \\"reason\\": \\"busy\\", \\"next\\": \\"reconcile_original\\"}\\n", "err": "Allow adapter release for lab w9:p2? [y/N] \\nhao adapter: busy (exit 6)\\n", "calls": [[["pane", "get", "w9:p2"], "lab"], [["agent", "get", "w9:p2"], "lab"], [["pane", "get", "w9:p8"], "lab"], [["pane", "process-info", "--pane", "w9:p8"], "lab"]], "probe": [["lab", "w9:p2", 2], ["lab", "w9:p2", 5]], "files": ["lab-w9_p2.json"]}',
    'release_bad_lease': '{"rc": 6, "payload": {"ok": false, "action": "release", "state": "unknown", "ownership": "none", "probe": "unverified", "end_to_end": "unverified", "reason": "borrowed", "next": "leave_untouched"}, "out": "{\\"ok\\": false, \\"action\\": \\"release\\", \\"state\\": \\"unknown\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"unverified\\", \\"end_to_end\\": \\"unverified\\", \\"reason\\": \\"borrowed\\", \\"next\\": \\"leave_untouched\\"}\\n", "err": "hao adapter: borrowed (exit 6)\\n", "calls": [], "probe": [["lab", "w9:p2", 2]], "files": ["lab-w9_p2.json"]}',
    'release_borrowed': '{"rc": 6, "payload": {"ok": false, "action": "release", "state": "unknown", "ownership": "none", "probe": "unverified", "end_to_end": "unverified", "reason": "borrowed", "next": "leave_untouched"}, "out": "{\\"ok\\": false, \\"action\\": \\"release\\", \\"state\\": \\"unknown\\", \\"ownership\\": \\"none\\", \\"probe\\": \\"unverified\\", \\"end_to_end\\": \\"unverified\\", \\"reason\\": \\"borrowed\\", \\"next\\": \\"leave_untouched\\"}\\n", "err": "hao adapter: borrowed (exit 6)\\n", "calls": [], "probe": [], "files": []}',
}

LEASE_NORM = "<LEASE>"


def _no_lease(obj):
    if isinstance(obj, dict):
        return {k: (LEASE_NORM if k == "lease" and isinstance(v, str)
                    and len(v) == 16 else _no_lease(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [_no_lease(v) for v in obj]
    return obj


class PinAdapterTests(AL.AdapterUnitCase):
    def _run_pin(self, argv, fake_pull, stdin=None, json_mode=True,
                 herdr=None, record=None):
        if record is None:
            record = {"calls": []}
        if herdr is None:
            base = self.remote

            def herdr_call(args, machine=None):
                record["calls"].append((list(args), machine))
                return base(args, machine)
        else:
            base_herdr = herdr

            def herdr_call(args, machine=None):
                record["calls"].append((list(args), machine))
                return base_herdr(args, machine)

        actor = {"kind": "trusted_coordinator", "binding": "active",
                 "grant_id": "grant-1", "pane": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted"}
        orig_load = AL.hao._load_module

        def fake_load(name, filename):
            if name == "hao_pull":
                return fake_pull
            if name == "hao_ledger":
                return self.ledger
            return orig_load(name, filename)
        env = {"HAO_TRUST_DIR": os.path.join(self.root, "trust"),
               "HAO_TRUST_DOMAIN": "local", "HAO_STATE_DIR": self.state,
               "HERDR_PANE_ID": "w1:p1", "HERDR_ENV": "1",
               "HAO_EGRESS_CONFIG": None}
        saved = {k: os.environ.get(k) for k in env}
        for k, v in env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        out, err = io.StringIO(), io.StringIO()
        try:
            patches = [
                mock.patch.object(AL.hao, "_load_module",
                                  side_effect=fake_load),
                mock.patch.object(AL.hao, "_caller_actor",
                                  return_value=actor),
                mock.patch.object(AL.hao, "run_herdr",
                                  side_effect=herdr_call),
            ]
            if stdin is not None:
                patches.append(mock.patch.object(sys, "stdin", stdin))
            with contextlib.ExitStack() as stack:
                for p in patches:
                    stack.enter_context(p)
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    try:
                        rc = AL.hao.main(list(argv) + (["--json"] if json_mode else []))
                    except SystemExit as exc:
                        rc = exc.code
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            AL.hao._ERROR_DETAIL = None
            AL.hao._POLICY_ERROR = None
            AL.hao._JSON_OUTPUT = False
            AL.hao._JSON_HANDLED = False
            AL.hao._LEDGER_WARNED = False
        text = out.getvalue()
        err_text = err.getvalue()
        payload = {}
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if lines:
            try:
                payload = json.loads(lines[-1])
            except Exception:
                payload = {}
        lease = payload.get("lease")
        if isinstance(lease, str) and len(lease) == 16:
            text = text.replace(lease, LEASE_NORM)
            err_text = err_text.replace(lease, LEASE_NORM)
        calls = []
        for args, machine in record["calls"]:
            calls.append([args, machine])
        result = {
            "rc": rc,
            "payload": _no_lease(payload),
            "out": text,
            "err": err_text,
            "calls": calls,
            "probe": [list(x) for x in list(getattr(fake_pull, "probe_calls", []))],
        }
        return result, payload.get("lease")

    def _pull(self, mode="inactive"):
        state = {"lost": True}

        def eff(machine, target, timeout_s=5):
            if self.remote.state != "running":
                raise AL._PullError(11, unsent=True)
            if mode == "lost" and state["lost"]:
                raise AL._PullError(8, unsent=True)
            return dict(AL.PING, pending_count=self.remote.pending)
        pull = AL._FakePull(probe_effect=eff)
        pull.state = state
        return pull

    def _start(self, pull, target="w9:p2", lease=None, json_mode=True,
               record=None, stdin=AL._TTY("y\n")):
        argv = ["adapter", "start", "--machine", "lab", "--target", target]
        if lease is not None:
            argv += ["--lease", lease]
        return self._run_pin(argv, pull, stdin=stdin, json_mode=json_mode,
                             record=record)

    def _write_lease(self, target, obj):
        d = os.path.join(self.ledger.trust_dir(), ".managed-adapters")
        os.makedirs(d, mode=0o700, exist_ok=True)
        path = os.path.join(d, "lab-" + target.replace(":", "_") + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh)
        os.chmod(path, 0o600)
        return path

    def _scenario(self, name):
        text = name.endswith("_text")
        if name == "probe_active" or name == "probe_active_text":
            self.remote.state = "running"
            pull = self._pull()
            res, _ = self._run_pin(
                ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
                pull, json_mode=not text)
            return res
        if name == "probe_inactive":
            self.remote.state = "shell"
            pull = self._pull()
            res, _ = self._run_pin(
                ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
                pull)
            return res
        if name == "probe_unreachable":
            self.remote.state = "running"
            pull = self._pull()

            def herdr(args, machine=None):
                a = list(args)
                if a[:2] == ["pane", "get"]:
                    return 1, "", '{"error":{"code":"unknown_machine"}}'
                return self.remote(a, machine)
            res, _ = self._run_pin(
                ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
                pull, herdr=herdr)
            return res
        if name == "probe_exception":
            self.remote.state = "running"
            pull = self._pull()

            def herdr(args, machine=None):
                if list(args)[:2] == ["pane", "get"]:
                    raise OSError("backend down")
                return self.remote(args, machine)
            res, _ = self._run_pin(
                ["adapter", "probe", "--machine", "lab", "--target", "w9:p2"],
                pull, herdr=herdr)
            return res
        if name == "start_created" or name == "start_created_text":
            pull = self._pull()
            res, _ = self._start(pull, json_mode=not text)
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        if name == "start_borrowed":
            self.remote.state = "running"
            pull = self._pull()
            res, _ = self._start(pull, stdin=None)
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        if name == "start_reconcile":
            pull = self._pull()
            _res0, lease = self._start(pull)
            rec = {"calls": []}
            res, _ = self._start(pull, lease=lease, record=rec, stdin=None)
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        if name == "start_recovery":
            pull = self._pull(mode="lost")
            _res0, lease = self._start(pull)
            self.assertEqual(_res0["rc"], 8)
            pull.state["lost"] = False
            self.remote.state = "running"
            rec = {"calls": []}
            res, _ = self._start(pull, lease=lease, record=rec, stdin=None)
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        if name == "start_closing_reject":
            pull = self._pull()
            _res0, lease = self._start(pull)
            path = self._lease_files()[0]
            obj = json.loads(open(path, encoding="utf-8").read())
            obj["state"] = "closing"
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(obj, fh)
            os.chmod(path, 0o600)
            rec = {"calls": []}
            res, _ = self._start(pull, lease=lease, record=rec, stdin=None)
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        if name == "start_conflict_reject":
            pull = self._pull()
            _res0, lease = self._start(pull)
            other = {
                "version": 1, "run_id": "run-b", "lease": "b" * 16,
                "created_by_grant_id": "grant-1", "caller_pane": "w1:p1",
                "caller_generation": "active", "domain_id": "d" * 32,
                "machine": "lab", "target_pane": "w9:p9",
                "resource_type": "loop_only", "pane_id": "w9:p8",
                "terminal_id": "term-helper", "foreground_pgid": 7000,
                "loop_pid": 7000, "remote_domain_id": "e" * 32,
                "created_at": 1.0, "last_used_at": 1.0, "expires_at": 9999999999.0,
                "state": "active",
            }
            self._write_lease("w9:p9", other)
            rec = {"calls": []}
            res, _ = self._start(pull, lease=lease, record=rec, stdin=None)
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        if name in ("release_allowed", "release_allowed_text",
                    "release_busy", "release_bad_lease"):
            pull = self._pull()
            _res0, lease = self._start(pull)
            if name == "release_busy":
                path = os.path.join(self.state, "c123456789ab.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"status": "running", "machine": "lab",
                               "shortid": "c123456789ab"}, fh)
                os.chmod(path, 0o600)
            rec = {"calls": []}
            rid = lease if name != "release_bad_lease" else "0" * 16
            res, _ = self._run_pin(
                ["adapter", "release", "--machine", "lab",
                 "--target", "w9:p2", "--lease", rid],
                pull, stdin=AL._TTY("y\n"),
                json_mode=not name.endswith("_text"), record=rec)
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        if name == "release_borrowed":
            self.remote.state = "running"
            pull = self._pull()
            res, _ = self._run_pin(
                ["adapter", "release", "--machine", "lab",
                 "--target", "w9:p2", "--lease", "0" * 16],
                pull, stdin=AL._TTY("y\n"))
            res["files"] = [os.path.basename(x)
                            for x in self._lease_files()]
            return res
        raise AssertionError(name)

    def _fresh_scenario(self, name):
        case = PinAdapterTests("runTest")
        case.setUp()
        try:
            return case._scenario(name)
        finally:
            case.doCleanups()
            case.tearDown()

    def test_probe_and_start_branches_match_golden(self):
        names = ["probe_active", "probe_active_text", "probe_inactive",
                 "probe_unreachable", "probe_exception", "start_created",
                 "start_created_text", "start_borrowed", "start_reconcile",
                 "start_recovery", "start_closing_reject",
                 "start_conflict_reject"]
        for name in names:
            with self.subTest(name=name):
                got = self._fresh_scenario(name)
                self.assertEqual(json.dumps(got, ensure_ascii=False),
                                 GOLDEN[name], name)
                self.assertEqual(list(got["payload"].keys())[:8],
                                 ["ok", "action", "state", "ownership",
                                  "probe", "end_to_end", "reason", "next"])

    def test_release_branches_match_golden(self):
        for name in ("release_allowed", "release_allowed_text",
                     "release_busy", "release_bad_lease", "release_borrowed"):
            with self.subTest(name=name):
                got = self._fresh_scenario(name)
                self.assertEqual(json.dumps(got, ensure_ascii=False),
                                 GOLDEN[name], name)
                self.assertIn(got["rc"], (0, 6, 7, 8, 11))


if __name__ == "__main__":
    unittest.main()
