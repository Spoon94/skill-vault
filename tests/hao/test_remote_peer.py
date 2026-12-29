"""Wave 3: paired cross-machine high-trust ask/done/wait over stdio receipts."""
import contextlib
import hashlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.join(HERE, "..", "..", "hao")
SCRIPTS_DIR = os.path.join(SKILL_DIR, "scripts")
HAO_PATH = os.path.join(SCRIPTS_DIR, "hao")
RECEIPT_PATH = os.path.join(SCRIPTS_DIR, "receipt.py")

_loader = SourceFileLoader("hao", HAO_PATH)
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

M = "lab-id"
M_LABEL = "lab"
CHANNEL = "lab-pair"
O_PEER = "origin-a"
R_PEER = "target-r"
O_PANE = "w1:p1"
R_PANE = "w9:p2"
O_LOW = "w1:p2"
R_LOW = "w9:p3"
CALLER_LABEL = "hao-cedar-techlead-#trusted"
TARGET_LABEL = "hao-raven-analyst-#trusted"
SALT = "1" * 64
O_DOMAIN_ID = "0" * 31 + "1"
R_DOMAIN_ID = "0" * 31 + "2"
O_CALLER_GRANT = "a" * 32
O_TARGET_GRANT = "b" * 32

ENV_KEYS = ("HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
            "HERDR_PANE_ID", "HERDR_ENV", "HERDR_WORKSPACE_ID",
            "HAO_EGRESS_CONFIG", "HAO_ABORT_ALLOW")

BOOTSTRAP = r'''
import json, os, sys, types
from importlib.machinery import SourceFileLoader
world_path, prompt_log, hao_path, receipt_path, peer, machine_arg = sys.argv[1:7]
with open(world_path, encoding="utf-8") as fh:
    w = json.load(fh)
for k, v in (w.get("env") or {}).items():
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[str(k)] = str(v)
loader = SourceFileLoader("hao_child", hao_path)
h = types.ModuleType(loader.name)
loader.exec_module(h)

def _lookup(table, pane, machine):
    key = machine if machine else "local"
    ent = table.get(key) or table.get("local") or {}
    return ent.get(pane)

def fake_herdr(args, machine=None):
    a = list(args)
    key = machine if machine else "local"
    if a[:2] == ["machine", "status"]:
        return 0, "{}", ""
    if a[:3] == ["machine", "list", "--json"]:
        return 0, json.dumps({"result": {"machines": w.get("profiles", [])}}), ""
    if a[:2] == ["pane", "list"]:
        return 0, json.dumps({"result": {"panes": list((w.get("panes", {}).get(key) or w.get("panes", {}).get("local") or {}).values())}}), ""
    if a[:2] == ["agent", "list"]:
        return 0, json.dumps({"result": {"agents": list((w.get("agents", {}).get(key) or w.get("agents", {}).get("local") or {}).values())}}), ""
    if a[:2] == ["pane", "get"]:
        p = _lookup(w.get("panes", {}), a[2], machine)
        if p is None:
            return 1, "", '{"error":{"code":"pane_not_found"}}'
        return 0, json.dumps({"result": {"pane": p}}), ""
    if a[:2] == ["agent", "get"]:
        ag = _lookup(w.get("agents", {}), a[2], machine)
        if ag is None:
            return 1, "", '{"error":{"code":"agent_not_found"}}'
        return 0, json.dumps({"result": {"agent": ag}}), ""
    if a[:2] == ["pane", "layout"]:
        pane = a[a.index("--pane") + 1] if "--pane" in a else None
        widths = w.get("widths") or {}
        wm = widths.get(key)
        width = wm.get(pane, 120) if isinstance(wm, dict) else widths.get(pane, 120)
        return 0, json.dumps({"result": {"layout": {"panes": [
            {"pane_id": pane, "rect": {"width": int(width)}}]}}}), ""
    if (a[:2] == ["pane", "read"] and "--source" in a
            and a[a.index("--source") + 1] == "visible"):
        return 0, "\u276f\n", ""
    if a[:2] == ["agent", "prompt"]:
        try:
            with open(prompt_log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"pane": a[2], "machine": machine,
                                     "prompt": a[3] if len(a) > 3 else ""}) + "\n")
        except OSError:
            pass
        rc = w.get("prompt_rc", 0)
        rc_i = int(rc) if isinstance(rc, int) else 0
        if rc_i != 0:
            return rc_i, "", json.dumps(
                {"error": {"code": "agent_pane_not_found"}})
        return rc_i, json.dumps({"result": {}}), ""
    return 0, json.dumps({"result": {}}), ""

h.run_herdr = fake_herdr

def _proc(pane, kind=None):
    p = (w.get("processes") or {}).get(pane)
    return dict(p) if isinstance(p, dict) else None

h._caller_process_binding = _proc
h._target_process_binding = _proc
rloader = SourceFileLoader("receipt_child", receipt_path)
r = types.ModuleType(rloader.name)
rloader.exec_module(r)
machine = None if machine_arg in ("-", "", None) else machine_arg
sys.exit(r.serve_loop(sys.stdin, sys.stdout, hao_mod=h,
                      expected_peer=peer, expected_machine=machine))
'''

PROXY = r'''
import json, subprocess, sys
mode = sys.argv[1]
cmd = sys.argv[2:]
data = sys.stdin.buffer.read()
res = subprocess.run(cmd, input=data, capture_output=True)
if mode == "exit":
    sys.exit(1)
if mode == "bad_req_id":
    try:
        obj = json.loads(res.stdout.decode("utf-8"))
        obj["req_id"] = "0" * 32
        sys.stdout.write(json.dumps(obj))
        sys.stdout.flush()
        sys.exit(0)
    except Exception:
        sys.exit(1)
sys.exit(1)
'''

FAKE_SERVER = r'''
import json, sys
mode = sys.argv[1]
raw = sys.stdin.buffer.read()
try:
    req = json.loads(raw.decode("utf-8"))
except Exception:
    req = {}
req_id = req.get("req_id")
base = {"version": 1, "type": "receipt_response", "req_id": req_id,
        "ok": True, "still_same": True}
if mode == "duplicate":
    sys.stdout.write('{"version":1,"version":2}\n')
elif mode == "bad_json":
    sys.stdout.write("not json\n")
elif mode == "extra_text":
    sys.stdout.write(json.dumps(base) + "\nextra\n")
elif mode == "wrong_req_id":
    base["req_id"] = "0" * 32
    sys.stdout.write(json.dumps(base) + "\n")
elif mode == "too_large":
    base["blob"] = "x" * 70000
    sys.stdout.write(json.dumps(base) + "\n")
elif mode == "nonzero":
    sys.stdout.write(json.dumps(base) + "\n")
    sys.exit(1)
elif mode == "list":
    sys.stdout.write(json.dumps([1, 2, 3]) + "\n")
elif mode == "bad_type":
    base["type"] = "receipt_request"
    sys.stdout.write(json.dumps(base) + "\n")
elif mode == "bad_version":
    base["version"] = 2
    sys.stdout.write(json.dumps(base) + "\n")
else:
    sys.stdout.write(json.dumps(base) + "\n")
sys.stdout.flush()
sys.exit(0)
'''

SLEEPER = r'''
import os, sys, time
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
time.sleep(30)
'''


def _digest(salt, key, field, value):
    raw = (salt + "\0" + "hao-trust-binding\0" + "v1" + "\0" + key
           + "\0" + field + "\0" + value)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _session_digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _pane(pane, label, workspace, term, sess):
    return {"pane_id": pane, "label": label, "agent": "claude",
            "cwd": "repo", "workspace_id": workspace,
            "terminal_id": term,
            "agent_session": {"source": "herdr:agent", "agent": "claude",
                              "kind": "id", "value": sess}}


def _agent(pane, name, workspace, term, sess):
    return {"pane_id": pane, "name": name, "agent": "claude",
            "agent_status": "idle", "workspace_id": workspace,
            "terminal_id": term,
            "agent_session": {"source": "herdr:agent", "agent": "claude",
                              "kind": "id", "value": sess}}


def _proc(pane, pid, start):
    return {"pane_id": pane, "agent_pid": pid, "agent_start": start,
            "shell_pid": pid + 1, "shell_start": start + "-s",
            "agent_ppid": pid + 1, "shell_ppid": 900,
            "agent_elapsed": 10.0, "shell_elapsed": 20.0,
            "observed_at": 1.0}


class RemotePeerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        root = self.tmp.name
        self.o_root = os.path.join(root, "o-trust")
        self.r_root = os.path.join(root, "r-trust")
        self.o_domain = os.path.join(self.o_root, "local")
        self.r_domain = os.path.join(self.r_root, "local")
        self.o_state = os.path.join(root, "o-tasks")
        self.r_state = os.path.join(root, "r-tasks")
        self.o_receipts = os.path.join(self.o_domain, "receipts")
        self.r_receipts = os.path.join(self.r_domain, "receipts")
        for path in (self.o_root, self.o_domain, self.r_root, self.r_domain,
                     self.o_state, self.r_state):
            os.makedirs(path, mode=0o700, exist_ok=True)
            os.chmod(path, 0o700)
        self.o_log = os.path.join(root, "o_prompts.jsonl")
        self.r_log = os.path.join(root, "r_prompts.jsonl")
        self.bootstrap_path = os.path.join(root, "bootstrap.py")
        with open(self.bootstrap_path, "w", encoding="utf-8") as fh:
            fh.write(BOOTSTRAP)
        self.proxy_path = os.path.join(root, "proxy.py")
        with open(self.proxy_path, "w", encoding="utf-8") as fh:
            fh.write(PROXY)
        self.fake_server = os.path.join(root, "fake_server.py")
        with open(self.fake_server, "w", encoding="utf-8") as fh:
            fh.write(FAKE_SERVER)
        self.o_env = {
            "HAO_TRUST_DIR": self.o_root, "HAO_TRUST_DOMAIN": "local",
            "HAO_STATE_DIR": self.o_state, "HERDR_PANE_ID": O_PANE,
            "HERDR_ENV": None, "HERDR_WORKSPACE_ID": None,
            "HAO_EGRESS_CONFIG": None, "HAO_ABORT_ALLOW": None,
        }
        self.r_env = {
            "HAO_TRUST_DIR": self.r_root, "HAO_TRUST_DOMAIN": "local",
            "HAO_STATE_DIR": self.r_state, "HERDR_PANE_ID": R_PANE,
            "HERDR_ENV": None, "HERDR_WORKSPACE_ID": None,
            "HAO_EGRESS_CONFIG": None, "HAO_ABORT_ALLOW": None,
        }
        self._seed_trust()
        self.o_world = self._o_world()
        self.r_world = self._r_world()
        self.o_world_path = os.path.join(root, "o_world.json")
        self.r_world_path = os.path.join(root, "r_world.json")
        self.save_worlds()
        self.o_pairings_cfg = {
            "version": 1, "self_peer": O_PEER,
            "remotes": {M: {"peer": CHANNEL,
                            "command": [sys.executable, self.bootstrap_path,
                                        self.r_world_path, self.r_log,
                                        HAO_PATH, RECEIPT_PATH, CHANNEL, "-"],
                            "timeout_s": 5}},
            "origins": {},
        }
        self.r_pairings_cfg = {
            "version": 1, "self_peer": R_PEER, "remotes": {},
            "origins": {O_PEER: {"peer": CHANNEL,
                                 "command": [sys.executable,
                                             self.bootstrap_path,
                                             self.o_world_path, self.o_log,
                                             HAO_PATH, RECEIPT_PATH,
                                             CHANNEL, M],
                                 "timeout_s": 5}},
        }
        self.write_pairings("o", self.o_pairings_cfg)
        self.write_pairings("r", self.r_pairings_cfg)
        self._saved_env = {k: os.environ.get(k) for k in ENV_KEYS}

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for root, dirs, files in os.walk(self.tmp.name):
            try:
                os.chmod(root, 0o700)
            except OSError:
                pass
            for name in files:
                try:
                    os.chmod(os.path.join(root, name), 0o600)
                except OSError:
                    pass
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._LEDGER_WARNED = False
        hao._WAIT_DIAG = None
        hao._WAIT_MISSING_DONE = False

    def _seed_trust(self):
        def write_domain(domain_dir, domain_id):
            with open(os.path.join(domain_dir, ".domain"), "w",
                      encoding="utf-8") as fh:
                json.dump({"version": 1, "domain_id": domain_id,
                           "name": "local"}, fh)
            os.chmod(os.path.join(domain_dir, ".domain"), 0o600)

        write_domain(self.o_domain, O_DOMAIN_ID)
        write_domain(self.r_domain, R_DOMAIN_ID)
        okey = "local|" + O_PANE
        tkey = "machine:" + M + "|" + R_PANE
        table = {
            "schema_version": 1, "salt": SALT,
            "bindings": {
                okey: {
                    "grant_id": O_CALLER_GRANT, "machine": "local",
                    "pane_id": O_PANE, "name": "cedar", "role": "techlead",
                    "agent_kind": "claude", "anchor_kind": "session",
                    "session": {
                        "agent": "claude", "kind": "id",
                        "source": "herdr:agent",
                        "value": _digest(SALT, okey, "session.value.id",
                                         "sess-o-caller"),
                    },
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z",
                },
                tkey: {
                    "grant_id": O_TARGET_GRANT, "machine": "machine:" + M,
                    "pane_id": R_PANE, "name": "raven", "role": "analyst",
                    "agent_kind": "claude", "anchor_kind": "session",
                    "session": {
                        "agent": "claude", "kind": "id",
                        "source": "herdr:agent",
                        "value": _digest(SALT, tkey, "session.value.id",
                                         "sess-r-target"),
                    },
                    "terminal": None, "granted_by": "human",
                    "granted_at": "2026-12-25T00:00:00Z",
                },
            },
        }
        led = hao._load_module("hao_ledger", "ledger.py")
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        try:
            os.environ["HAO_TRUST_DIR"] = self.o_root
            os.environ["HAO_TRUST_DOMAIN"] = "local"
            led.write_trust_bindings(table)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def _o_world(self):
        return {
            "env": {"HAO_TRUST_DIR": self.o_root,
                    "HAO_TRUST_DOMAIN": "local",
                    "HAO_STATE_DIR": self.o_state},
            "profiles": [{"id": M, "label": M_LABEL, "enabled": True}],
            "panes": {
                "local": {
                    O_PANE: _pane(O_PANE, CALLER_LABEL, "w1",
                                  "term-o-caller", "sess-o-caller"),
                    O_LOW: _pane(O_LOW, "hao-birch-developer", "w1",
                                 "term-o-low", "sess-o-low"),
                },
                M: {
                    R_PANE: _pane(R_PANE, TARGET_LABEL, "w9",
                                  "term-r-target", "sess-r-target"),
                    R_LOW: _pane(R_LOW, "hao-birch-developer", "w9",
                                 "term-r-low", "sess-r-low"),
                },
            },
            "agents": {
                "local": {
                    O_PANE: _agent(O_PANE, "cedar", "w1", "term-o-caller",
                                   "sess-o-caller"),
                    O_LOW: _agent(O_LOW, "birch", "w1", "term-o-low",
                                  "sess-o-low"),
                },
                M: {
                    R_PANE: _agent(R_PANE, "raven", "w9", "term-r-target",
                                   "sess-r-target"),
                    R_LOW: _agent(R_LOW, "birch", "w9", "term-r-low",
                                  "sess-r-low"),
                },
            },
            "processes": {O_PANE: _proc(O_PANE, 4100, "start-o")},
            "widths": {M: {R_PANE: 120, R_LOW: 120}, "local": {O_PANE: 120}},
        }

    def _r_world(self):
        return {
            "env": {"HAO_TRUST_DIR": self.r_root,
                    "HAO_TRUST_DOMAIN": "local",
                    "HAO_STATE_DIR": self.r_state},
            "profiles": [],
            "panes": {
                "local": {
                    R_PANE: _pane(R_PANE, TARGET_LABEL, "w9",
                                  "term-r-target", "sess-r-target"),
                },
            },
            "agents": {
                "local": {
                    R_PANE: _agent(R_PANE, "raven", "w9", "term-r-target",
                                   "sess-r-target"),
                },
            },
            "processes": {R_PANE: _proc(R_PANE, 5200, "start-r")},
            "widths": {"local": {R_PANE: 120}},
        }

    def save_worlds(self):
        for path, world in ((self.o_world_path, self.o_world),
                            (self.r_world_path, self.r_world)):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(world, fh)
            os.chmod(path, 0o600)

    def write_pairings(self, side, cfg):
        base = self.o_domain if side == "o" else self.r_domain
        path = os.path.join(base, "receipt-pairings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        os.chmod(path, 0o600)
        return path

    def _lookup(self, world, table_name, pane, machine):
        key = machine if machine else "local"
        table = world.get(table_name) or {}
        ent = table.get(key) or table.get("local") or {}
        return ent.get(pane)

    def _fake(self, which, args, machine=None):
        world = self.o_world if which == "o" else self.r_world
        log_path = self.o_log if which == "o" else self.r_log
        a = list(args)
        key = machine if machine else "local"
        if a[:2] == ["machine", "status"]:
            return 0, "{}", ""
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps({"result": {
                "machines": world.get("profiles", [])}}), ""
        if a[:2] == ["pane", "list"]:
            table = world.get("panes") or {}
            ent = table.get(key) or table.get("local") or {}
            return 0, json.dumps({"result": {
                "panes": list(ent.values())}}), ""
        if a[:2] == ["agent", "list"]:
            table = world.get("agents") or {}
            ent = table.get(key) or table.get("local") or {}
            return 0, json.dumps({"result": {
                "agents": list(ent.values())}}), ""
        if a[:2] == ["pane", "get"]:
            p = self._lookup(world, "panes", a[2], machine)
            if p is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            return 0, json.dumps({"result": {"pane": p}}), ""
        if a[:2] == ["agent", "get"]:
            ag = self._lookup(world, "agents", a[2], machine)
            if ag is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            return 0, json.dumps({"result": {"agent": ag}}), ""
        if a[:2] == ["pane", "layout"]:
            pane = a[a.index("--pane") + 1] if "--pane" in a else None
            widths = world.get("widths") or {}
            wm = widths.get(key)
            width = (wm.get(pane, 120) if isinstance(wm, dict)
                     else widths.get(pane, 120))
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane, "rect": {"width": int(width)}}]}}}), ""
        if a[:2] == ["pane", "process-info"]:
            pane = (a[a.index("--pane") + 1]
                    if "--pane" in a and len(a) > a.index("--pane") + 1
                    else None)
            info = (world.get("process_info") or {}).get(pane)
            if isinstance(info, dict):
                return 0, json.dumps({"result": {
                    "process_info": info}}), ""
            return 0, json.dumps({"result": {}}), ""
        if (a[:2] == ["pane", "read"] and "--source" in a
                and a[a.index("--source") + 1] == "visible"):
            return 0, "\u276f\n", ""
        if a[:2] == ["agent", "prompt"]:
            try:
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({
                        "pane": a[2], "machine": machine,
                        "prompt": a[3] if len(a) > 3 else ""}) + "\n")
            except OSError:
                pass
            rc = world.get("prompt_rc", 0)
            rc_i = int(rc) if isinstance(rc, int) else 0
            if rc_i != 0:
                return rc_i, "", json.dumps(
                    {"error": {"code": "agent_pane_not_found"}})
            return rc_i, json.dumps({"result": {}}), ""
        return 0, json.dumps({"result": {}}), ""

    def _proc_for(self, which, pane, kind=None):
        world = self.o_world if which == "o" else self.r_world
        p = (world.get("processes") or {}).get(pane)
        return dict(p) if isinstance(p, dict) else None

    def run_side(self, which, argv, extra_env=None):
        side_env = self.o_env if which == "o" else self.r_env
        env = dict(side_env)
        if extra_env:
            env.update(extra_env)
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            v = env.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        out, err = io.StringIO(), io.StringIO()
        try:
            with mock.patch.object(
                    hao, "run_herdr",
                    side_effect=lambda args, machine=None: self._fake(
                        which, args, machine)), \
                    mock.patch.object(
                        hao, "_caller_process_binding",
                        side_effect=lambda pane, kind=None: self._proc_for(
                            which, pane, kind)), \
                    mock.patch.object(
                        hao, "_target_process_binding",
                        side_effect=lambda pane, kind=None: self._proc_for(
                            which, pane, kind)):
                try:
                    with contextlib.redirect_stdout(out), \
                            contextlib.redirect_stderr(err):
                        rc = hao.main(argv)
                except SystemExit as exc:
                    rc = exc.code
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            hao._ERROR_DETAIL = None
            hao._POLICY_ERROR = None
            hao._JSON_OUTPUT = False
            hao._JSON_HANDLED = False
            hao._LEDGER_WARNED = False
            hao._WAIT_DIAG = None
            hao._WAIT_MISSING_DONE = False
        return rc, out.getvalue(), err.getvalue()

    def side_env(self, which, extra=None):
        e = dict(self.o_env if which == "o" else self.r_env)
        if extra:
            e.update(extra)
        return e

    def receipt_mod(self):
        try:
            return hao._load_module("hao_receipt", "receipt.py")
        except Exception as exc:
            self.fail(f"receipt module unavailable: {exc!r}")

    def last_json(self, out, err=""):
        lines = [ln for ln in (out or "").strip().splitlines() if ln.strip()]
        if not lines:
            lines = [ln for ln in (err or "").strip().splitlines()
                     if ln.strip()]
        self.assertTrue(lines, (out, err))
        try:
            return json.loads(lines[-1])
        except Exception as exc:
            self.fail(f"no JSON payload: {exc!r} out={out!r} err={err!r}")

    def o_record_path(self, sid):
        return os.path.join(self.o_state, sid + ".json")

    def o_record(self, sid):
        path = self.o_record_path(sid)
        self.assertTrue(os.path.isfile(path), f"missing O record {path}")
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def r_registry_path(self, sid):
        return os.path.join(self.r_receipts, sid + ".json")

    def r_files(self):
        if not os.path.isdir(self.r_receipts):
            return []
        return sorted(fn for fn in os.listdir(self.r_receipts)
                      if fn.endswith(".json") or fn.endswith(".lock"))

    def o_task_files(self):
        if not os.path.isdir(self.o_state):
            return []
        return sorted(fn for fn in os.listdir(self.o_state)
                      if fn.endswith(".json"))

    def r_task_files(self):
        if not os.path.isdir(self.r_state):
            return []
        return sorted(fn for fn in os.listdir(self.r_state)
                      if fn.endswith(".json"))

    def dispatch(self, text="remote task body", argv_extra=None, extra_env=None):
        argv = ["ask", R_PANE, text, "--machine", M]
        if argv_extra:
            argv.extend(argv_extra)
        argv.append("--json")
        rc, out, err = self.run_side("o", argv, extra_env)
        self.assertEqual(rc, 0, (out, err))
        data = self.last_json(out, err)
        self.assertIn("shortid", data)
        return data

    def r_done(self, sid, summary, extra_env=None):
        argv = ["done", sid, "--summary", summary, "--json"]
        return self.run_side("r", argv, extra_env)

    def o_wait(self, sid, timeout=5, extra_env=None):
        argv = ["wait", R_PANE, "--token", sid, "--machine", M,
                "--timeout", str(timeout), "--json"]
        return self.run_side("o", argv, extra_env)

    def write_json_600(self, path, data):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.chmod(path, 0o600)

    def read_o_env(self, sid):
        return self.o_record(sid)

    def build_valid_done(self, sid, data, summary="Remote conclusion body."):
        rc, out, err = self.r_done(sid, summary)
        self.assertEqual(rc, 0, (out, err))

    def marker_script(self, marker):
        path = os.path.join(self.tmp.name, "marker.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(
                "import sys\n"
                "open(sys.argv[1], 'a').write('called\\n')\n"
                "sys.exit(1)\n")
        return [sys.executable, path, marker]

    def test_pairing_missing_and_invalid_config_fail_closed(self):
        path = os.path.join(self.o_domain, "receipt-pairings.json")
        os.remove(path)
        rc, out, err = self.run_side(
            "o", ["ask", R_PANE, "needs channel", "--machine", M, "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_CHANNEL_DENIED")
        self.assertEqual(self.o_task_files(), [])
        self.assertEqual(self.r_files(), [])
        self.assertFalse(os.path.exists(self.o_log))

        bad_cases = [
            ("corrupt", b"{not json", 0o600),
            ("mode", None, 0o644),
            ("unknown_top", {"version": 1, "self_peer": O_PEER,
                             "remotes": {}, "origins": {},
                             "unexpected": True}, 0o600),
            ("bad_entry", {"version": 1, "self_peer": O_PEER,
                           "remotes": {M: {"peer": CHANNEL,
                                           "command": [sys.executable],
                                           "extra": 1}},
                           "origins": {}}, 0o600),
        ]
        for name, payload, mode in bad_cases:
            with self.subTest(case=name):
                if os.path.lexists(path):
                    os.remove(path)
                if isinstance(payload, bytes):
                    with open(path, "wb") as fh:
                        fh.write(payload)
                else:
                    with open(path, "w", encoding="utf-8") as fh:
                        json.dump(payload, fh)
                os.chmod(path, mode)
                rc, out, err = self.run_side(
                    "o", ["ask", R_PANE, "needs channel", "--machine", M,
                          "--json"])
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.o_task_files(), [])
                self.assertEqual(self.r_files(), [])
        os.remove(path)
        target = os.path.join(self.tmp.name, "pair-target.json")
        self.write_json_600(target, self.o_pairings_cfg)
        os.symlink(target, path)
        rc, out, err = self.run_side(
            "o", ["ask", R_PANE, "symlink pairing", "--machine", M, "--json"])
        self.assertEqual(rc, 11, (out, err))
        os.remove(path)
        os.symlink(target, path)
        """symlink case above; restore valid config for later tests"""
        os.remove(path)
        self.write_pairings("o", self.o_pairings_cfg)

        rcpt = self.receipt_mod()
        missing_root = os.path.join(self.tmp.name, "empty-root")
        os.makedirs(missing_root, mode=0o700)
        self.assertEqual(rcpt.load_pairings(missing_root),
                         {"version": 1, "self_peer": None,
                          "remotes": {}, "origins": {}})

    def test_pairing_validation_and_request_injection_rejected(self):
        rcpt = self.receipt_mod()
        path = os.path.join(self.o_domain, "receipt-pairings.json")
        for bad in (
                {"version": 1, "self_peer": O_PEER, "remotes": {}, "origins": {},
                 "version2": 1},
                {"version": 1, "self_peer": "bad peer", "remotes": {},
                 "origins": {}},
                {"version": 1, "self_peer": O_PEER,
                 "remotes": {M: {"peer": CHANNEL,
                                 "command": [sys.executable], "x": 1}},
                 "origins": {}},
                {"version": 1, "self_peer": O_PEER,
                 "remotes": {M: {"peer": CHANNEL, "command": []}},
                 "origins": {}},
                {"version": 1, "self_peer": O_PEER,
                 "remotes": {M: {"peer": CHANNEL, "command": ["a\nb"]}},
                 "origins": {}},
                {"version": 1, "self_peer": O_PEER,
                 "remotes": {M: {"peer": CHANNEL, "command": [sys.executable],
                                 "timeout_s": 30}},
                 "origins": {}}):
            with self.subTest(case=repr(sorted(bad))):
                self.write_pairings("o", bad)
                try:
                    with self.assertRaises(rcpt.ReceiptError):
                        rcpt.load_pairings(self.o_domain)
                except AssertionError:
                    raise
        self.write_pairings("o", self.o_pairings_cfg)
        base_req = {
            "version": 1, "type": "receipt_request", "req_id": "a" * 32,
            "peer": CHANNEL, "op": "close", "sid": "c" * 12,
            "ref": "b" * 32,
        }
        for extra in ({"command": [sys.executable]},
                      {"reply_command": [sys.executable]},
                      {"script": "x"}):
            req = dict(base_req)
            req.update(extra)
            with self.subTest(injected=sorted(extra)):
                with self.assertRaises(rcpt.ReceiptError):
                    rcpt._validate_request(req)
        ok_req = dict(base_req)
        rcpt._validate_request(ok_req)
        rc, out, err = self.run_side(
            "o", ["ask", R_PANE, "bad text only", "--machine", M,
                  "--text-only", "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.o_task_files(), [])
        self.assertEqual(self.r_files(), [])

    def test_happy_path_explicit_ask_r_done_o_wait_end_to_end(self):
        data = self.dispatch()
        sid = data["shortid"]
        self.assertNotIn("token", data)
        self.assertIn("receipt_ref", data) if False else None
        ctoken = self.o_record(sid).get("token")
        self.assertEqual(data.get("machine"), M)
        self.assertIn("card_id", data)
        self.assertIn("next", data)
        self.assertIn("--machine " + M, data["next"])
        self.assertNotIn("HAO_STATE_DIR", data["next"])
        self.assertNotIn("receipt_ref", data["next"])
        self.assertRegex(sid, r"^[0-9a-f]{12}$")
        self.assertTrue(ctoken.startswith("hao-" + sid))
        o_rec = self.o_record(sid)
        ref = o_rec.get("receipt_ref")
        self.assertRegex(ref or "", r"^[0-9a-f]{32}$")
        self.assertEqual(o_rec.get("receipt_version"), 1)
        self.assertEqual(o_rec.get("target_machine"), M)
        self.assertEqual(o_rec.get("domain_id"), O_DOMAIN_ID)
        self.assertEqual(o_rec.get("delivery"), "sent")
        self.assertEqual(o_rec.get("target_binding_key"), "machine:" + M + "|" + R_PANE)
        with open(self.o_log, encoding="utf-8") as fh:
            prompts = [json.loads(ln) for ln in fh if ln.strip()]
        self.assertEqual(len(prompts), 1)
        prompt = prompts[0].get("prompt", "")
        self.assertEqual(prompts[0].get("machine"), M)
        self.assertIn("--- HAO CARD START ---", prompt)
        self.assertIn("done " + sid, prompt)
        self.assertNotIn(ref, prompt)
        self.assertNotIn(ctoken, prompt)
        self.assertNotIn(self.o_state, prompt)
        self.assertIn("card_id", data)
        self.assertNotIn("receipt_ref", data)

        r_before = None
        rc, out, err = self.r_done(sid, "Remote conclusion body.")
        self.assertEqual(rc, 0, (out, err))
        self.assertNotIn("HAO_DONE", out)
        redata = self.last_json(out, err)
        self.assertNotIn("token", redata)
        self.assertNotIn("receipt_ref", redata)
        self.assertEqual(redata.get("card_id"), "res-" + sid)
        self.assertEqual(redata.get("reply_to"), o_rec.get("card_id"))
        self.assertEqual(self.r_task_files(), [])
        reg_path = self.r_registry_path(sid)
        self.assertTrue(os.path.isfile(reg_path), "R registry missing")
        with open(reg_path, encoding="utf-8") as fh:
            reg = json.load(fh)
        self.assertNotIn("summary", reg)
        self.assertEqual(reg.get("status"), "submitted")
        self.assertEqual(reg.get("ref"), ref)
        o_after = self.o_record(sid)
        self.assertEqual(o_after.get("status"), "done")
        self.assertEqual(o_after.get("summary"), "Remote conclusion body.")
        done_at = o_after.get("done_at")
        self.assertIsNotNone(done_at)

        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        wdata = self.last_json(out, err)
        self.assertEqual(wdata.get("status"), "done")
        self.assertEqual(wdata.get("type"), "result")
        self.assertEqual(wdata.get("summary"), "Remote conclusion body.")
        self.assertEqual(wdata.get("reply_trust"), "trusted")
        self.assertEqual(wdata.get("reply_to"), o_rec.get("card_id"))
        self.assertEqual(wdata.get("card_id"), "res-" + sid)
        self.assertEqual(wdata.get("via"), "ledger")
        self.assertEqual(wdata.get("mode"), "ledger")
        self.assertTrue(wdata.get("created_at"))
        for forbidden in ("token", "receipt_ref", "ref"):
            self.assertNotIn(forbidden, wdata)
        self.assertNotIn(ref, out)
        self.assertFalse(os.path.exists(reg_path),
                         "R registry must be removed by close")
        self.assertEqual(self.r_files(), [])
        consumed = self.o_record(sid)
        self.assertEqual(consumed.get("status"), "consumed")
        self.assertEqual(consumed.get("target_pane"), R_PANE)

        rc2, out2, err2 = self.o_wait(sid, timeout=2)
        self.assertEqual(rc2, 3, (out2, err2))
        self.assertNotIn("Remote conclusion body.", out2)
        rc_res, out_res, err_res = self.run_side(
            "o", ["result", sid, "--json"])
        self.assertNotEqual(rc_res, 0, (out_res, err_res))

        led = hao._load_module("hao_ledger", "ledger.py")
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        try:
            for k, v in self.o_env.items():
                if v is not None:
                    os.environ[k] = v
            with self.assertRaises(led.ControlledTransitionError) as ctx:
                led.Ledger().claim_and_consume_controlled(
                    sid, expected_kind="trusted_peer", expected_token=ctoken,
                    expected_caller_grant_id=O_CALLER_GRANT,
                    expected_target_grant_id=O_TARGET_GRANT,
                    expected_snapshot={"receipt_version": 1},
                    expected_reply_version=1)
            self.assertEqual(ctx.exception.exit_code, 3)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_happy_path_inline_ask_wait_with_background_submit_rpc(self):
        rcpt = self.receipt_mod()
        errors = []

        def submit_worker():
            try:
                sid = ref = None
                for _ in range(100):
                    if os.path.isdir(self.o_state):
                        files = [fn for fn in os.listdir(self.o_state)
                                 if fn.endswith(".json")]
                        if files:
                            with open(os.path.join(self.o_state, files[0]),
                                      encoding="utf-8") as fh:
                                rec = json.load(fh)
                            sid = rec.get("shortid")
                            ref = rec.get("receipt_ref")
                            if sid and ref:
                                break
                    time.sleep(0.05)
                if not sid or not ref:
                    errors.append("no O record appeared")
                    return
                route = self.r_pairings_cfg["origins"][O_PEER]
                resp = rcpt.rpc_call(
                    route["command"],
                    {"peer": route["peer"], "origin_peer": R_PEER,
                     "op": "submit", "sid": sid, "ref": ref,
                     "summary": "Inline remote conclusion."},
                    timeout_s=5.0)
                if not resp.get("ok") or not (resp.get("committed")
                                              or resp.get("already")):
                    errors.append(f"bad submit response: {resp!r}")
            except Exception as exc:
                errors.append(repr(exc))

        t = threading.Thread(target=submit_worker, daemon=True)
        t.start()
        rc, out, err = self.run_side(
            "o", ["ask", R_PANE, "inline wait task", "--machine", M,
                  "--wait", "--timeout", "8", "--json"])
        t.join(15)
        self.assertEqual(errors, [])
        self.assertEqual(rc, 0, (out, err))
        data = self.last_json(out, err)
        self.assertEqual(data.get("status"), "done")
        self.assertEqual(data.get("summary"), "Inline remote conclusion.")
        self.assertEqual(data.get("reply_trust"), "trusted")
        self.assertEqual(len(self.o_task_files()), 1)
        sid = self.o_task_files()[0][:-5]
        self.assertEqual(self.o_record(sid).get("status"), "consumed")
        self.assertFalse(os.path.exists(self.r_registry_path(sid)))
        self.assertEqual(self.r_files(), [])

    def test_missing_channel_and_bad_send_command_zero_side_effects(self):
        cfg = json.loads(json.dumps(self.o_pairings_cfg))
        cfg["remotes"] = {}
        self.write_pairings("o", cfg)
        rc, out, err = self.run_side(
            "o", ["ask", R_PANE, "no remote", "--machine", M, "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_CHANNEL_DENIED")
        self.assertEqual(self.o_task_files(), [])
        self.assertEqual(self.r_files(), [])
        self.assertFalse(os.path.exists(self.o_log))

        cfg = json.loads(json.dumps(self.o_pairings_cfg))
        cfg["self_peer"] = None
        self.write_pairings("o", cfg)
        rc, out, err = self.run_side(
            "o", ["ask", R_PANE, "no self peer", "--machine", M, "--json"])
        self.assertEqual(rc, 11, (out, err))

        for label, cmd in (
                ("exit1", [sys.executable, "-c", "raise SystemExit(1)"]),
                ("non_json", [sys.executable, "-c", "print('hello')"]),
                ("sleepy", [sys.executable, "-c", "raise SystemExit(2)"])):
            with self.subTest(cmd=label):
                cfg = json.loads(json.dumps(self.o_pairings_cfg))
                cfg["remotes"][M]["command"] = cmd
                self.write_pairings("o", cfg)
                rc, out, err = self.run_side(
                    "o", ["ask", R_PANE, "bad channel", "--machine", M,
                          "--json"])
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.o_task_files(), [])
                self.assertEqual(self.r_files(), [])
                self.assertFalse(os.path.exists(self.o_log))
        self.write_pairings("o", self.o_pairings_cfg)

    def test_security_routes_refused_cross_machine(self):
        rc, out, err = self.run_side(
            "o", ["ask", R_PANE, "low to high", "--machine", M, "--json"],
            extra_env={"HERDR_PANE_ID": O_LOW})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.o_task_files(), [])
        self.assertFalse(os.path.exists(self.o_log))

        rc, out, err = self.run_side(
            "o", ["ask", R_LOW, "cross tier downlink", "--machine", M,
                  "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.last_json(out, err).get("error_code"),
                         "E_ROUTE_DENIED")
        self.assertEqual(self.o_task_files(), [])
        self.assertFalse(os.path.exists(self.o_log))

        latch = os.path.join(self.o_domain, ".enhanced-required")
        self.write_json_600(latch, {"mode": "enhanced"})
        try:
            rc, out, err = self.run_side(
                "o", ["ask", R_PANE, "enhanced remote", "--machine", M,
                      "--json"])
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_task_files(), [])
            self.assertFalse(os.path.exists(self.o_log))
        finally:
            os.remove(latch)

        for extra in (["--text-only"], ["--wake", O_PANE],
                      ["--feedback", "res-" + "0" * 12]):
            with self.subTest(extra=extra):
                rc, out, err = self.run_side(
                    "o", ["ask", R_PANE, "refused remote", "--machine", M]
                    + extra + ["--json"])
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.o_task_files(), [])
                self.assertFalse(os.path.exists(self.o_log))
                self.assertEqual(self.r_files(), [])

    def test_r_done_identity_mode_and_summary_refusals_then_recovers(self):
        data = self.dispatch()
        sid = data["shortid"]
        o_rec = self.o_record(sid)
        ref = o_rec["receipt_ref"]
        summary = "Valid remote reply."

        rc, out, err = self.r_done(sid, summary, extra_env={
            "HERDR_PANE_ID": "w9:p99"})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "running")

        self.r_world["processes"][R_PANE]["agent_pid"] += 1
        self.save_worlds()
        try:
            rc, out, err = self.r_done(sid, summary)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_record(sid).get("status"), "running")
        finally:
            self.r_world["processes"][R_PANE]["agent_pid"] -= 1
            self.save_worlds()

        saved_sess = self.r_world["panes"]["local"][R_PANE]["agent_session"]["value"]
        self.r_world["panes"]["local"][R_PANE]["agent_session"]["value"] = "sess-changed"
        self.save_worlds()
        try:
            rc, out, err = self.r_done(sid, summary)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_record(sid).get("status"), "running")
        finally:
            self.r_world["panes"]["local"][R_PANE]["agent_session"]["value"] = saved_sess
            self.save_worlds()

        latch = os.path.join(self.r_domain, ".enhanced-required")
        self.write_json_600(latch, {"mode": "enhanced"})
        try:
            rc, out, err = self.r_done(sid, summary)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_record(sid).get("status"), "running")
        finally:
            os.remove(latch)

        for bad_summary in ("leaks " + ref, "   ", "x" * 4001,
                            "has HAO_DONE inside"):
            with self.subTest(summary=bad_summary[:20]):
                rc, out, err = self.r_done(sid, bad_summary)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.o_record(sid).get("status"), "running")
                self.assertIsNone(self.o_record(sid).get("summary"))

        self.r_world["processes"][R_PANE]["agent_pid"] += 1
        self.o_world["panes"][M][R_PANE]["agent_session"]["value"] = "sess-view-changed"
        self.save_worlds()
        try:
            rc, out, err = self.r_done(sid, summary)
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.o_record(sid).get("status"), "running")
        finally:
            self.r_world["processes"][R_PANE]["agent_pid"] -= 1
            self.o_world["panes"][M][R_PANE]["agent_session"]["value"] = "sess-r-target"
            self.save_worlds()

        rc, out, err = self.r_done(sid, summary)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "done")
        self.assertEqual(self.o_record(sid).get("summary"), summary)

    def test_r_done_never_touches_r_local_tasks(self):
        led = hao._load_module("hao_ledger", "ledger.py")
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        try:
            for k, v in self.r_env.items():
                if v is not None:
                    os.environ[k] = v
            led.Ledger().write_running(
                "aaaaaaaaaaaa", token="hao-" + "a" * 12 + "0000",
                target=R_PANE, machine=None, mode="sentinel",
                target_label=TARGET_LABEL)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        local_path = os.path.join(self.r_state, "aaaaaaaaaaaa.json")
        with open(local_path, "rb") as fh:
            before = fh.read()
        data = self.dispatch()
        sid = data["shortid"]
        rc, out, err = self.r_done(sid, "R local untouched.")
        self.assertEqual(rc, 0, (out, err))
        with open(local_path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertNotIn(sid + ".json", self.r_task_files())
        self.assertEqual(self.r_task_files(), ["aaaaaaaaaaaa.json"])
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertNotIn(sid + ".json", self.r_task_files())

    def test_o_local_done_on_remote_task_refused_then_r_done_works(self):
        data = self.dispatch()
        sid = data["shortid"]
        rc, out, err = self.run_side(
            "o", ["done", sid, "--summary", "local done attempt", "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "running")
        self.assertIsNone(self.o_record(sid).get("summary"))
        rc, out, err = self.r_done(sid, "Recovered remote conclusion.")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "done")
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"),
                         "Recovered remote conclusion.")

    def test_lost_ack_idempotent_recovery_and_different_summary_refused(self):
        data = self.dispatch()
        sid = data["shortid"]
        o_rec = self.o_record(sid)
        ref = o_rec["receipt_ref"]
        route = self.r_pairings_cfg["origins"][O_PEER]
        real_cmd = list(route["command"])
        proxy_cmd = [sys.executable, self.proxy_path, "exit"] + real_cmd
        self.r_pairings_cfg["origins"][O_PEER]["command"] = proxy_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        summary = "Lost ACK conclusion."
        rc, out, err = self.r_done(sid, summary)
        self.assertNotEqual(rc, 0, (out, err))
        o_done = self.o_record(sid)
        self.assertEqual(o_done.get("status"), "done")
        self.assertEqual(o_done.get("summary"), summary)
        with open(self.r_registry_path(sid), encoding="utf-8") as fh:
            reg = json.load(fh)
        self.assertEqual(reg.get("status"), "registered")
        self.r_pairings_cfg["origins"][O_PEER]["command"] = real_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        rc, out, err = self.r_done(sid, summary)
        self.assertEqual(rc, 0, (out, err))
        o_after = self.o_record(sid)
        self.assertEqual(o_after.get("summary"), summary)
        self.assertEqual(o_after.get("done_at"), o_done.get("done_at"))
        self.assertEqual(o_after.get("status"), "done")
        with open(self.r_registry_path(sid), encoding="utf-8") as fh:
            reg = json.load(fh)
        self.assertEqual(reg.get("status"), "submitted")
        reg["status"] = "registered"
        self.write_json_600(self.r_registry_path(sid), reg)
        rc, out, err = self.r_done(sid, "Different summary.")
        self.assertNotEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("summary"), summary)
        self.assertEqual(self.o_record(sid).get("done_at"),
                         o_done.get("done_at"))
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"), summary)
        self.assertEqual(self.o_record(sid).get("status"), "consumed")

    def test_lost_ack_bad_req_id_variant_recovers(self):
        data = self.dispatch()
        sid = data["shortid"]
        route = self.r_pairings_cfg["origins"][O_PEER]
        real_cmd = list(route["command"])
        self.r_pairings_cfg["origins"][O_PEER]["command"] = [
            sys.executable, self.proxy_path, "bad_req_id"] + real_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        rc, out, err = self.r_done(sid, "Bad ack conclusion.")
        self.assertNotEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "done")
        self.r_pairings_cfg["origins"][O_PEER]["command"] = real_cmd
        self.write_pairings("r", self.r_pairings_cfg)
        rc, out, err = self.r_done(sid, "Bad ack conclusion.")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))

    def test_o_revoke_between_dispatch_and_done_refuses(self):
        data = self.dispatch()
        sid = data["shortid"]
        led = hao._load_module("hao_ledger", "ledger.py")
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        try:
            for k, v in self.o_env.items():
                if v is not None:
                    os.environ[k] = v
            led.record_revoked_grant(O_TARGET_GRANT)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        rc, out, err = self.r_done(sid, "Revoked target conclusion.")
        self.assertNotEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "running")
        self.assertIsNone(self.o_record(sid).get("summary"))

    def test_o_domain_switch_refused_before_submit_and_wait_then_recovers(self):
        data = self.dispatch()
        sid = data["shortid"]
        saved_domain = self.o_world["env"]["HAO_TRUST_DOMAIN"]
        other = os.path.join(self.o_root, "other")
        os.makedirs(other, mode=0o700, exist_ok=True)
        os.chmod(other, 0o700)
        self.o_world["env"]["HAO_TRUST_DOMAIN"] = "other"
        self.save_worlds()
        try:
            rc, out, err = self.r_done(sid, "Other domain conclusion.")
            self.assertNotEqual(rc, 0, (out, err))
            self.assertEqual(self.o_record(sid).get("status"), "running")
        finally:
            self.o_world["env"]["HAO_TRUST_DOMAIN"] = saved_domain
            self.save_worlds()
        rc, out, err = self.r_done(sid, "Recovered domain conclusion.")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err = self.o_wait(
            sid, timeout=5, extra_env={"HAO_TRUST_DOMAIN": "other"})
        self.assertEqual(rc, 11, (out, err))
        self.assertNotIn("Recovered domain conclusion.", out + err)
        self.assertEqual(self.o_record(sid).get("status"), "done")
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "consumed")

    def test_o_revoke_between_done_and_wait_refuses_without_summary(self):
        data = self.dispatch()
        sid = data["shortid"]
        rc, out, err = self.r_done(sid, "Revoked after done conclusion.")
        self.assertEqual(rc, 0, (out, err))
        led = hao._load_module("hao_ledger", "ledger.py")
        saved = {k: os.environ.get(k) for k in ENV_KEYS}
        try:
            for k, v in self.o_env.items():
                if v is not None:
                    os.environ[k] = v
            led.record_revoked_grant(O_TARGET_GRANT)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 11, (out, err))
        self.assertNotIn("Revoked after done conclusion.", out + err)
        self.assertEqual(self.o_record(sid).get("status"), "done")

    def test_post_done_identity_drift_before_wait_refuses_then_recovers(self):
        data = self.dispatch()
        sid = data["shortid"]
        summary = "Drift safe conclusion."
        rc, out, err = self.r_done(sid, summary)
        self.assertEqual(rc, 0, (out, err))
        saved_pid = self.r_world["processes"][R_PANE]["agent_pid"]
        self.r_world["processes"][R_PANE]["agent_pid"] = saved_pid + 99
        self.save_worlds()
        try:
            rc, out, err = self.o_wait(sid, timeout=5)
            self.assertEqual(rc, 11, (out, err))
            self.assertNotIn(summary, out + err)
            rec = self.o_record(sid)
            self.assertEqual(rec.get("status"), "done")
            self.assertEqual(rec.get("summary"), summary)
        finally:
            self.r_world["processes"][R_PANE]["agent_pid"] = saved_pid
            self.save_worlds()
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"), summary)
        self.assertEqual(self.o_record(sid).get("status"), "consumed")

    def test_done_before_wait_timeout_keeps_running_then_done_and_wait(self):
        data = self.dispatch()
        sid = data["shortid"]
        rc, out, err = self.o_wait(sid, timeout=1)
        self.assertEqual(rc, 4, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "running")
        self.assertIsNone(self.o_record(sid).get("summary"))
        rc, out, err = self.r_done(sid, "After timeout conclusion.")
        self.assertEqual(rc, 0, (out, err))
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.last_json(out, err).get("summary"),
                         "After timeout conclusion.")
        self.assertEqual(self.o_record(sid).get("status"), "consumed")

    def test_expired_r_registry_and_expired_o_task_refused(self):
        data = self.dispatch()
        sid = data["shortid"]
        reg_path = self.r_registry_path(sid)
        with open(reg_path, encoding="utf-8") as fh:
            saved_reg = json.load(fh)
        exp = dict(saved_reg)
        exp["expires_at"] = time.time() - 5.0
        self.write_json_600(reg_path, exp)
        marker = os.path.join(self.tmp.name, "submit_called.marker")
        saved_cmd = list(self.r_pairings_cfg["origins"][O_PEER]["command"])
        self.r_pairings_cfg["origins"][O_PEER]["command"] = self.marker_script(marker)
        self.write_pairings("r", self.r_pairings_cfg)
        try:
            rc, out, err = self.r_done(sid, "Expired registry conclusion.")
            self.assertEqual(rc, 11, (out, err))
            self.assertFalse(os.path.exists(marker))
            self.assertEqual(self.o_record(sid).get("status"), "running")
        finally:
            self.r_pairings_cfg["origins"][O_PEER]["command"] = saved_cmd
            self.write_pairings("r", self.r_pairings_cfg)
        self.write_json_600(reg_path, saved_reg)
        rc, out, err = self.r_done(sid, "Fresh registry conclusion.")
        self.assertEqual(rc, 0, (out, err))
        o_path = self.o_record_path(sid)
        with open(o_path, encoding="utf-8") as fh:
            saved_o = json.load(fh)
        expired_o = dict(saved_o)
        expired_o["expires_at"] = time.time() - 5.0
        self.write_json_600(o_path, expired_o)
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 11, (out, err))
        self.assertNotIn("Fresh registry conclusion.", out + err)
        self.assertEqual(self.o_record(sid).get("status"), "done")
        self.write_json_600(o_path, saved_o)
        rc, out, err = self.o_wait(sid, timeout=5)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "consumed")

    def test_corrupt_or_unsafe_r_registry_refuses_and_never_falls_through(self):
        data = self.dispatch()
        sid = data["shortid"]
        reg_path = self.r_registry_path(sid)
        with open(reg_path, "rb") as fh:
            saved_bytes = fh.read()
        for name, mutate in (
                ("corrupt_json", lambda p: open(p, "wb").write(b"{bad")),
                ("mode_644", lambda p: os.chmod(p, 0o644)),
                ("symlink", None),
        ):
            with self.subTest(case=name):
                if name == "corrupt_json":
                    with open(reg_path, "wb") as fh:
                        fh.write(b"{bad")
                elif name == "mode_644":
                    os.chmod(reg_path, 0o644)
                else:
                    os.remove(reg_path)
                    target = os.path.join(self.tmp.name, "reg-target.json")
                    with open(target, "wb") as fh:
                        fh.write(saved_bytes)
                    os.chmod(target, 0o600)
                    os.symlink(target, reg_path)
                try:
                    rc, out, err = self.r_done(sid, "Must refuse corrupt.")
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.o_record(sid).get("status"), "running")
                finally:
                    if os.path.lexists(reg_path):
                        os.remove(reg_path)
                    with open(reg_path, "wb") as fh:
                        fh.write(saved_bytes)
                    os.chmod(reg_path, 0o600)
        rcpt = self.receipt_mod()
        with open(reg_path, "wb") as fh:
            fh.write(b"{not json")
        try:
            with self.assertRaises(rcpt.ReceiptError):
                rcpt.read_registry(self.r_domain, sid)
        finally:
            with open(reg_path, "wb") as fh:
                fh.write(saved_bytes)
            os.chmod(reg_path, 0o600)
        rc, out, err = self.r_done(sid, "Recovered after corrupt.")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.o_record(sid).get("status"), "done")

    def test_close_rpc_removes_r_registry_files(self):
        rcpt = self.receipt_mod()
        data = self.dispatch()
        sid = data["shortid"]
        o_rec = self.o_record(sid)
        ref = o_rec["receipt_ref"]
        self.assertTrue(os.path.isfile(self.r_registry_path(sid)))
        route = self.o_pairings_cfg["remotes"][M]
        resp = rcpt.rpc_call(
            route["command"],
            {"peer": route["peer"], "op": "close", "sid": sid, "ref": ref},
            timeout_s=5.0)
        self.assertTrue(resp.get("ok"))
        self.assertFalse(os.path.exists(self.r_registry_path(sid)))
        self.assertEqual(self.r_files(), [])
        self.assertEqual(self.o_record(sid).get("status"), "running")

    def test_rpc_call_timeout_kills_process_group_and_reaps(self):
        rcpt = self.receipt_mod()
        script = os.path.join(self.tmp.name, "sleeper.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(SLEEPER)
        pidfile = os.path.join(self.tmp.name, "sleeper.pid")
        cmd = [sys.executable, script, pidfile]
        start = time.time()
        with self.assertRaises(rcpt.ReceiptError) as ctx:
            rcpt.rpc_call(
                cmd,
                {"peer": CHANNEL, "op": "close", "sid": "c" * 12,
                 "ref": "a" * 32},
                timeout_s=0.5)
        elapsed = time.time() - start
        self.assertEqual(getattr(ctx.exception, "reason", None), "timeout")
        self.assertLess(elapsed, 5.0)
        self.assertTrue(os.path.isfile(pidfile), "sleeper did not start")
        with open(pidfile, encoding="utf-8") as fh:
            pid = int(fh.read().strip())
        deadline = time.time() + 2.0
        gone = False
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                gone = True
                break
            except OSError:
                gone = True
                break
            time.sleep(0.02)
        self.assertTrue(gone, "sleeper child survived timeout")

    def test_rpc_call_protocol_validation_cases(self):
        rcpt = self.receipt_mod()
        payload = {"peer": CHANNEL, "op": "close", "sid": "c" * 12,
                   "ref": "a" * 32}
        for mode in ("duplicate", "bad_json", "extra_text", "wrong_req_id",
                     "too_large", "nonzero", "list", "bad_type",
                     "bad_version"):
            with self.subTest(mode=mode):
                cmd = [sys.executable, self.fake_server, mode]
                try:
                    rcpt.rpc_call(cmd, payload, timeout_s=2.0)
                except rcpt.ReceiptError as exc:
                    self.assertIsNotNone(exc.reason)
                else:
                    self.fail(f"protocol mode {mode} accepted")

    def test_serve_loop_rejects_injected_fields_and_wrong_peer(self):
        rcpt = self.receipt_mod()
        env = dict(os.environ)
        env.update({"HAO_TRUST_DIR": self.r_root,
                    "HAO_TRUST_DOMAIN": "local",
                    "HAO_STATE_DIR": self.r_state})
        base = {
            "version": 1, "type": "receipt_request", "req_id": "d" * 32,
            "peer": CHANNEL, "op": "prepare", "origin_peer": O_PEER,
            "sid": "c" * 12, "ref": "e" * 32, "expires_in": 60,
            "card_id": "card-1234567890ab", "target_pane": R_PANE,
            "target_label": TARGET_LABEL, "target_name": "raven",
            "expected_session_digest": _session_digest("sess-r-target"),
            "expected_terminal_id": "term-r-target",
        }
        for extra in ({"command": [sys.executable]},
                      {"reply_command": [sys.executable]}):
            with self.subTest(extra=sorted(extra)):
                req = dict(base)
                req.update(extra)
                line = json.dumps(req) + "\n"
                res = subprocess.run(
                    [sys.executable, RECEIPT_PATH, "serve",
                     "--trust-dir", self.r_root, "--state-dir", self.r_state,
                     "--peer", CHANNEL],
                    input=line.encode("utf-8"), capture_output=True,
                    env=env, timeout=5)
                self.assertNotEqual(res.returncode, 0, res.stderr)
                self.assertFalse(os.path.exists(self.r_receipts)
                                 and os.listdir(self.r_receipts))
        req = dict(base)
        req["peer"] = "wrong-peer"
        res = subprocess.run(
            [sys.executable, RECEIPT_PATH, "serve",
             "--trust-dir", self.r_root, "--state-dir", self.r_state,
             "--peer", CHANNEL],
            input=(json.dumps(req) + "\n").encode("utf-8"),
            capture_output=True, env=env, timeout=5)
        self.assertEqual(res.returncode, 0, res.stderr)
        resp = json.loads(res.stdout.decode("utf-8").strip())
        self.assertFalse(resp.get("ok"))
        self.assertEqual(resp.get("error_code"), "E_CHANNEL_DENIED")
        self.assertEqual(resp.get("exit"), 11)
        self.assertFalse(os.path.exists(self.r_receipts)
                         and os.listdir(self.r_receipts))

        dup = ('{"version":1,"version":2,"type":"receipt_request"}').encode()
        res = subprocess.run(
            [sys.executable, RECEIPT_PATH, "serve",
             "--trust-dir", self.r_root, "--state-dir", self.r_state,
             "--peer", CHANNEL],
            input=dup + b"\n", capture_output=True, env=env, timeout=5)
        self.assertNotEqual(res.returncode, 0, res.stdout)
        big = b'{"x":"' + b"a" * 70000 + b'"}'
        res = subprocess.run(
            [sys.executable, RECEIPT_PATH, "serve",
             "--trust-dir", self.r_root, "--state-dir", self.r_state,
             "--peer", CHANNEL],
            input=big + b"\n", capture_output=True, env=env, timeout=5)
        self.assertNotEqual(res.returncode, 0, res.stdout)


if __name__ == "__main__":
    unittest.main()
