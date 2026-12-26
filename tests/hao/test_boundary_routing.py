import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

_loader = SourceFileLoader(
    "hao", os.path.join(os.path.dirname(__file__), "..", "..", "hao",
                        "scripts", "hao"))
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)
Ledger = hao._load_module("hao_ledger", "ledger.py").Ledger


def base_config():
    return {
        "schema_version": 1,
        "revision": 1,
        "contract_id": "c-20261221-v1",
        "expires_at": "2099-12-22T00:00:00Z",
        "allowed_recipients": ["birch", "alder"],
        "deny_terms": ["ProjectHelios", "acme_prod", "10.42.", "corp.internal"],
        "high_side_inputs": {
            "allowed_intents": ["analyze_duplicate_writes", "inspect_failure"],
            "allowed_ref_domains": ["ref://lab-readonly/",
                                     "ref://local-readonly/"],
        },
        "release_tickets": [
            {
                "id": "formatcheck",
                "recipient": "birch",
                "group": "demoimport",
                "slot": 1,
                "branches": {
                    "ready": (
                        "The demo import format is ready.\n"
                        "Use the public example {\"item\":\"demo\"} as the "
                        "target format.\n"
                        "Return one valid example and one test that rejects "
                        "an object missing item."
                    ),
                    "revise": (
                        "The demo import format needs revision.\n"
                        "Use the public example {\"item\":\"demo\"} as the "
                        "target format.\n"
                        "Return one valid example and one test that rejects "
                        "an object missing item."
                    ),
                },
            }
        ],
        "slot_contract": {
            "allow_templates": ["task", "explain"],
            "allowed_scopes": ["auth_middleware", "checkout", "billing_api"],
            "recipient_scopes": {
                "birch": ["checkout"],
                "alder": ["auth_middleware"],
            },
            "allowed_paths": ["src/checkout/", "src/auth/", "tests/"],
            "allowed_root_causes": [
                "null_deref", "missing_idempotency_key", "race_condition",
                "schema_mismatch",
            ],
            "no_raw_numbers": True,
            "allow_number_whitelist": ["403", "404", "409", "500"],
            "max_slot_chars": 160,
            "max_card_chars": 600,
            "max_releases_per_thread": 3,
            "max_followups": 2,
        },
    }


class FakeTTY:
    def __init__(self, flag=True, reply=""):
        self.flag = flag
        self.reply = reply

    def isatty(self):
        return self.flag

    def readline(self, *args, **kwargs):
        return self.reply + "\n"


_ENV_KEYS = ("HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
             "HERDR_PANE_ID", "HERDR_ENV",
             "HERDR_WORKSPACE_ID", "HAO_EGRESS_CONFIG", "HAO_ABORT_ALLOW")


def _scrub_env():
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    for key in _ENV_KEYS:
        os.environ.pop(key, None)
    return saved


def _restore_env(saved):
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def run_cli(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    if env:
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = hao.main(argv)
    except SystemExit as exc:
        rc = exc.code
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        hao._LEDGER_WARNED = False
        hao._WAIT_DIAG = None
        hao._WAIT_MISSING_DONE = False
    return rc, out.getvalue(), err.getvalue()


class World:
    """Offline multi-machine herdr stub with frame/read controls."""

    def __init__(self, local_panes=None, local_agents=None,
                 remote_panes=None, remote_agents=None,
                 profiles=None, widths=None, ws="w2", seed_fixture=False):
        self.panes = {None: [dict(p) for p in (local_panes or [])],
                      "lab": [dict(p) for p in (remote_panes or [])]}
        self.agents = {None: [dict(a) for a in (local_agents or [])],
                       "lab": [dict(a) for a in (remote_agents or [])]}
        self.profiles = profiles or [{"id": "lab", "label": "lab",
                                      "enabled": True}]
        self.widths = dict(widths or {})
        self.ws = ws
        self.calls = []
        self.prompts = []
        self.read_responses = {}
        self.read_defaults = {}
        self.read_fn = None
        self.on_prompt = None
        self.prompt_result = (0, '{"result":{}}', "")
        self.machine_status = {}
        self.agent_status_sequence = {}
        self.seed_fixture = seed_fixture
        self._fixture_bindings_seeded = False
        if seed_fixture:
            _seed_fixture_bindings(self)

    def pane(self, pane_id, machine=None):
        m = machine if machine in self.panes else None
        for p in self.panes.get(m, []):
            if p["pane_id"] == pane_id:
                return p
        return None

    def agent(self, pane_id, machine=None):
        m = machine if machine in self.agents else None
        for a in self.agents.get(m, []):
            if a.get("pane_id") == pane_id:
                return a
        return None

    def _width(self, machine, pane_id):
        key = (machine, pane_id)
        val = self.widths.get(key, self.widths.get(pane_id))
        if callable(val):
            return val(self, machine, pane_id)
        if isinstance(val, list):
            if not val:
                return None
            if len(val) == 1:
                return val[0]
            return val.pop(0)
        return val

    def fake(self, args, machine=None):
        a = list(args)
        self.calls.append((machine, tuple(a)))
        if a[:2] == ["machine", "status"]:
            name = a[2] if len(a) > 2 else machine
            return self.machine_status.get(name, (0, "{}", ""))
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps(self.profiles), ""
        if a[:2] == ["workspace", "list"]:
            return 0, json.dumps({"result": {"workspaces": [
                {"workspace_id": self.ws, "label": "project"}]}}), ""
        if a[:2] == ["pane", "list"]:
            if "--workspace" in a:
                panes = self.panes.get(machine, [])
            else:
                panes = self.panes.get(machine, [])
            return 0, json.dumps({"result": {"panes": panes}}), ""
        if a[:2] == ["agent", "list"]:
            return 0, json.dumps({
                "result": {"agents": self.agents.get(machine, [])}}), ""
        if a[:2] == ["pane", "get"]:
            pane = self.pane(a[2], machine)
            if pane is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            out = dict(pane)
            out.setdefault("workspace_id", self.ws)
            return 0, json.dumps({"result": {"pane": out}}), ""
        if a[:2] == ["agent", "get"]:
            key = (machine, a[2])
            seq = self.agent_status_sequence.get(key)
            status = None
            if seq:
                if len(seq) > 1:
                    status = seq.pop(0)
                else:
                    status = seq[0]
            ag = self.agent(a[2], machine)
            if ag is None:
                if status is not None:
                    return 0, json.dumps({"result": {"agent": {
                        "pane_id": a[2], "agent_status": status}}}), ""
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            out = dict(ag)
            out.update({"name": ag.get("name"),
                        "agent_status": status or ag.get("agent_status",
                                                         "idle"),
                        "state_change_seq": ag.get("state_change_seq", 1)})
            return 0, json.dumps({"result": {"agent": out}}), ""
        if a[:2] == ["pane", "layout"]:
            pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
            width = self._width(machine, pane_id)
            if width is None:
                return 0, "{}", ""
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane_id, "rect": {"width": width}}]}}}), ""
        if a[:2] == ["agent", "prompt"]:
            self.prompts.append((machine, a[2], a[3]))
            if callable(self.on_prompt):
                self.on_prompt(a[2], a[3], machine)
            return self.prompt_result
        if a[:2] == ["pane", "read"]:
            lines = 200
            if "--lines" in a:
                lines = int(a[a.index("--lines") + 1])
            source = "recent-unwrapped"
            if "--source" in a:
                source = a[a.index("--source") + 1]
            key = (machine, a[2], lines)
            if self.read_fn is not None:
                res = self.read_fn(self, machine, a[2], lines, source)
                if isinstance(res, str):
                    return 0, res, ""
                if isinstance(res, tuple):
                    return res
            if key in self.read_responses:
                val = self.read_responses[key]
                if callable(val):
                    val = val(self, machine, a[2], lines, source)
                if isinstance(val, str):
                    return 0, val, ""
                return val
            val = self.read_defaults.get((machine, a[2]))
            if val is None:
                val = self.read_defaults.get(a[2])
            if callable(val):
                val = val(self, machine, a[2], lines, source)
            if isinstance(val, str):
                return 0, val, ""
            if isinstance(val, tuple):
                return val
            return 0, "", ""
        if a[:2] == ["pane", "rename"]:
            pane = self.pane(a[2], machine)
            if pane is not None:
                pane["label"] = a[3]
            return 0, "", ""
        if a[:2] == ["agent", "rename"]:
            ag = self.agent(a[2], machine)
            if ag is not None:
                ag["name"] = a[3]
            return 0, "", ""
        if a[:2] == ["agent", "send-keys"]:
            return 0, "", ""
        if a[:2] == ["pane", "wait-output"]:
            return 1, "", '{"error":{"code":"timeout","message":"no match"}}'
        if a[:2] == ["agent", "wait"]:
            return 1, "", '{"error":{"code":"timeout"}}'
        return 0, "{}", ""

    def calls_for(self, head):
        return [a for _m, a in self.calls if a[:len(head)] == tuple(head)]

    def prompt_calls(self):
        return [(m, a[2], a[3]) for m, a in self.calls
                if a[:2] == ("agent", "prompt")]

    def read_calls(self):
        return [c for c in self.calls if c[1][:2] == ("pane", "read")]

    def reset_calls(self):
        self.calls = []
        self.prompts = []


def _ensure_fixture_identities(world):
    for machine, panes in world.panes.items():
        agents = world.agents.setdefault(machine, [])
        pane_by_id = {p.get("pane_id"): p for p in panes
                      if isinstance(p, dict)}
        agent_by_id = {a.get("pane_id"): a for a in agents
                       if isinstance(a, dict)}
        for pid, pane in pane_by_id.items():
            if not isinstance(pid, str) or not pid:
                continue
            agent = agent_by_id.get(pid)
            pane_kind = (pane.get("agent")
                         if isinstance(pane.get("agent"), str)
                         and pane.get("agent") else None)
            agent_kind = (agent.get("agent")
                          if isinstance(agent, dict)
                          and isinstance(agent.get("agent"), str)
                          and agent.get("agent") else None)
            kind = pane_kind or agent_kind or "claude"
            term = "term-" + pid.replace(":", "_")
            sess = {"source": "herdr:" + kind, "agent": kind, "kind": "id",
                    "value": "sess-" + pid.replace(":", "_")}
            pane_term = pane.get("terminal_id")
            agent_term = (agent.get("terminal_id")
                          if isinstance(agent, dict) else None)
            term_val = (pane_term if isinstance(pane_term, str) and pane_term
                        else agent_term if isinstance(agent_term, str)
                        and agent_term else term)
            pane_sess = pane.get("agent_session")
            agent_sess = (agent.get("agent_session")
                          if isinstance(agent, dict) else None)
            sess_val = (pane_sess if isinstance(pane_sess, dict) and pane_sess
                        else agent_sess if isinstance(agent_sess, dict)
                        and agent_sess else sess)
            if "terminal_id" not in pane:
                pane["terminal_id"] = term_val
            if "agent_session" not in pane:
                pane["agent_session"] = dict(sess_val)
            if isinstance(agent, dict):
                if "agent" not in agent:
                    agent["agent"] = kind
                if "terminal_id" not in agent:
                    agent["terminal_id"] = term_val
                if "agent_session" not in agent:
                    agent["agent_session"] = dict(sess_val)


def _fixture_state_writable():
    state = os.environ.get("HAO_STATE_DIR")
    if not state:
        return True
    if not os.path.lexists(state):
        return True
    try:
        st = os.lstat(state)
    except OSError:
        return False
    return (stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode)
            and stat.S_IMODE(st.st_mode) == 0o700
            and os.access(state, os.R_OK | os.W_OK | os.X_OK))


def _seed_fixture_bindings(world):
    if not getattr(world, "seed_fixture", False):
        return
    _ensure_fixture_identities(world)
    if not _fixture_state_writable():
        return
    saved_calls = world.calls
    world.calls = []
    saved_globals = (hao._JSON_OUTPUT, hao._JSON_HANDLED, hao._ERROR_DETAIL,
                     hao._POLICY_ERROR)
    try:
        for machine_key, panes in list(world.panes.items()):
            agents = world.agents.get(machine_key, [])
            for pane in panes:
                if not isinstance(pane, dict):
                    continue
                label = pane.get("label")
                if not isinstance(label, str) or "#" not in label:
                    continue
                parsed = hao._boundary().parse_label(label, hao._roles())
                if parsed.get("trust_marker") != "trusted":
                    continue
                name = parsed.get("name")
                role = parsed.get("role")
                pid = pane.get("pane_id")
                if not name or not role or not isinstance(pid, str):
                    continue
                agent = next((a for a in agents
                              if isinstance(a, dict)
                              and a.get("pane_id") == pid), {})
                with mock.patch.object(hao, "run_herdr",
                                       side_effect=world.fake):
                    record_machine, scope_rc = hao._trust_binding_scope(
                        machine_key)
                if scope_rc:
                    raise AssertionError(f"seed scope failed: {machine_key}")
                if hao._trust_binding_lookup(record_machine, pid) == "present":
                    continue
                canonical = hao._trust_canonical_machine(record_machine)
                seed_pane = dict(pane)
                seed_pane["label"] = ""
                seed_agent = dict(agent)
                seed_world = World(seed_fixture=False,
                                   profiles=[dict(p) for p in world.profiles],
                                   ws=world.ws)
                key = canonical
                seed_world.panes = {key: [seed_pane]}
                seed_world.agents = {key: [seed_agent]}
                seed_orig = seed_world.fake

                def seed_fake(args, machine=None, _orig=seed_orig):
                    if list(args)[:2] == ["pane", "layout"]:
                        pane_id = (args[args.index("--pane") + 1]
                                   if "--pane" in args else None)
                        return 0, json.dumps({"result": {"layout": {
                            "panes": [{"pane_id": pane_id,
                                       "rect": {"width": 112}}]}}}), ""
                    return _orig(args, machine)

                with tempfile.TemporaryDirectory() as lock_root:
                    os.chmod(lock_root, 0o700)
                    seed_out, seed_err = io.StringIO(), io.StringIO()
                    with mock.patch.object(hao, "run_herdr",
                                           side_effect=seed_fake), \
                            mock.patch.object(
                                hao, "_trust_gate",
                                mock.Mock(return_value=None)), \
                            mock.patch.object(
                                hao, "_trust_lock_root",
                                return_value=lock_root), \
                            contextlib.redirect_stdout(seed_out), \
                            contextlib.redirect_stderr(seed_err):
                        rc = hao._cmd_name_trusted(
                            pid, name, role, False, False, False, canonical)
                if rc != 0:
                    raise AssertionError(
                        f"seed binding failed for {machine_key} {pid}: {rc} "
                        f"detail={hao._ERROR_DETAIL!r} "
                        f"policy={hao._POLICY_ERROR!r} "
                        f"out={seed_out.getvalue()!r} "
                        f"err={seed_err.getvalue()!r}")
    finally:
        world.calls = saved_calls
        (hao._JSON_OUTPUT, hao._JSON_HANDLED, hao._ERROR_DETAIL,
         hao._POLICY_ERROR) = saved_globals


def plain_read(text):
    """herdr v0.9.5 pane read returns plain text to non-TTY callers."""
    return text


def frame_text(sid, token_hex, body="alpha\nbeta\ngamma",
               header_body=None, header_lines=None, header_bytes=None,
               header_crc=None, tail_sid=None, sentinel_token=None,
               prefix_echo=True, extra_before="", extra_after=""):
    import zlib
    raw = body.encode("utf-8")
    lines = body.count("\n") + 1 if body else 0
    crc = f"{zlib.crc32(raw) & 0xFFFFFFFF:08x}"
    header = ("<<<HAO-B {} {} {} {}>>>".format(
        sid,
        header_lines if header_lines is not None else lines,
        header_bytes if header_bytes is not None else len(raw),
        header_crc if header_crc is not None else crc))
    tail = "<<<HAO-E {}>>>".format(tail_sid or sid)
    sent_hex = sentinel_token if sentinel_token is not None else token_hex
    parts = []
    if prefix_echo:
        parts += [f"[TASK {sid}]", "--- TASK START ---", "task",
                  "--- TASK END ---"]
    if extra_before:
        parts.append(extra_before)
    parts += [header] + body.split("\n") + [tail,
              f"HAO_DONE hao-{sent_hex}"]
    if extra_after:
        parts.append(extra_after)
    return "\n".join(parts)


class BoundaryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.conf_dir = os.path.join(self.tmp.name, "cfg")
        os.makedirs(self.conf_dir, mode=0o700)
        os.chmod(self.conf_dir, 0o700)
        self.conf_path = os.path.join(self.conf_dir, "egress.json")
        with open(self.conf_path, "w", encoding="utf-8") as fh:
            json.dump(base_config(), fh)
        os.chmod(self.conf_path, 0o600)
        self.state = os.path.join(self.tmp.name, "hao", "tasks")
        self.trust_root = os.path.join(self.tmp.name, "trust-root")
        self.base_env = {
            "HAO_STATE_DIR": self.state,
            "HAO_TRUST_DIR": self.trust_root,
            "HAO_TRUST_DOMAIN": "local",
            "HERDR_PANE_ID": None,
            "HERDR_ENV": None,
            "HERDR_WORKSPACE_ID": None,
            "HAO_EGRESS_CONFIG": self.conf_path,
            "HAO_ABORT_ALLOW": None,
        }
        self._saved_env = _scrub_env()
        os.environ["HAO_STATE_DIR"] = self.state
        os.environ["HAO_TRUST_DIR"] = self.trust_root
        os.environ["HAO_TRUST_DOMAIN"] = "local"
        self.led = Ledger()
        self.config = base_config()

    def control_dir(self):
        return os.path.join(self.trust_root, "local")

    def tearDown(self):
        _restore_env(self._saved_env)
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False

    def run_world(self, world, argv, env=None, stdin_tty=None):
        e = dict(self.base_env)
        if env:
            e.update(env)
        saved_state = os.environ.get("HAO_STATE_DIR")
        saved_trust_dir = os.environ.get("HAO_TRUST_DIR")
        saved_trust_domain = os.environ.get("HAO_TRUST_DOMAIN")
        saved_pane = os.environ.get("HERDR_PANE_ID")
        state_path = e.get("HAO_STATE_DIR")
        state_existed = bool(state_path) and os.path.isdir(state_path)
        trust_dir = e.get("HAO_TRUST_DIR")
        trust_domain = e.get("HAO_TRUST_DOMAIN")
        try:
            if state_path is not None:
                os.environ["HAO_STATE_DIR"] = state_path
            if trust_dir is not None:
                os.environ["HAO_TRUST_DIR"] = trust_dir
            else:
                os.environ.pop("HAO_TRUST_DIR", None)
            if trust_domain is not None:
                os.environ["HAO_TRUST_DOMAIN"] = trust_domain
            else:
                os.environ.pop("HAO_TRUST_DOMAIN", None)
            os.environ.pop("HERDR_PANE_ID", None)
            _seed_fixture_bindings(world)
        finally:
            if saved_state is None:
                os.environ.pop("HAO_STATE_DIR", None)
            else:
                os.environ["HAO_STATE_DIR"] = saved_state
            if saved_trust_dir is None:
                os.environ.pop("HAO_TRUST_DIR", None)
            else:
                os.environ["HAO_TRUST_DIR"] = saved_trust_dir
            if saved_trust_domain is None:
                os.environ.pop("HAO_TRUST_DOMAIN", None)
            else:
                os.environ["HAO_TRUST_DOMAIN"] = saved_trust_domain
            if saved_pane is not None:
                os.environ["HERDR_PANE_ID"] = saved_pane
        patches = [mock.patch.object(hao, "run_herdr",
                                     side_effect=world.fake)]
        if stdin_tty is not None:
            patches.append(mock.patch.object(hao.sys, "stdin",
                                             FakeTTY(stdin_tty)))
        for p in patches:
            p.start()
        try:
            return run_cli(argv, e)
        finally:
            for p in reversed(patches):
                p.stop()
            if (state_path and not state_existed
                    and os.path.isdir(state_path)):
                try:
                    if os.listdir(state_path) in ([], [".trust-bindings"]):
                        for name in os.listdir(state_path):
                            os.remove(os.path.join(state_path, name))
                        os.rmdir(state_path)
                except OSError:
                    pass

    def policy(self, out):
        lines = [ln for ln in out.strip().splitlines() if ln.strip()]
        return json.loads(lines[-1])

    def policy_done(self, out, err):
        for text in (err, out):
            lines = [ln for ln in text.strip().splitlines() if ln.strip()]
            for ln in reversed(lines):
                try:
                    return json.loads(ln)
                except Exception:
                    continue
        raise AssertionError("no policy json")

    def audit_records(self):
        path = os.path.join(self.control_dir(), "boundary-audit.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(ln) for ln in fh if ln.strip()]

    def all_records(self):
        out = []
        if not os.path.isdir(self.state):
            return out
        for fn in sorted(os.listdir(self.state)):
            if fn.endswith(".json"):
                with open(os.path.join(self.state, fn), encoding="utf-8") as fh:
                    rec = json.load(fh)
                rec = dict(rec)
                rec["_shortid"] = fn[:-5]
                out.append(rec)
        return out

    def world_with(self, **kw):
        local_panes = kw.pop("local_panes", [])
        local_agents = kw.pop("local_agents", [])
        return World(seed_fixture=True, local_panes=local_panes, local_agents=local_agents, **kw)


class TestSensitiveDispatch(BoundaryCase):
    def remote_world(self):
        return World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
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
            remote_panes=[
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            remote_agents=[
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={("lab", "w2:p3"): 112},
        )

    def test_sensitive_dispatch_minimal_inputs_audit_and_ledger(self):
        world = self.remote_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--machine", "lab",
             "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo-batch-07",
             "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertRegex(data["token"], r"^hao-[0-9a-f]{16}$")
        self.assertEqual(data["mode"], "sentinel")
        prompts = world.prompt_calls()
        self.assertEqual(len(prompts), 1)
        machine, pane, prompt = prompts[0]
        self.assertEqual((machine, pane), ("lab", "w2:p3"))
        self.assertIn("[BOUNDARY | trusted | peer=coordinator_plaintext_ok | "
                      "no_root_secrets | no_direct_untrusted]", prompt)
        self.assertIn("inspect_failure", prompt)
        self.assertIn("ref://lab-readonly/demo-batch-07", prompt)
        self.assertIn(f"[TASK {data['shortid']}]", prompt)
        self.assertIn("<<<HAO-B", prompt)
        self.assertNotIn(data["token"], prompt)
        self.assertNotIn("sk-", prompt)
        rec = self.led.get(data["shortid"])
        self.assertIsNotNone(rec)
        for key in ("boundary_version", "classification", "caller_pane",
                    "target_machine", "target_pane", "target_label",
                    "expires_at", "submit_seq", "submit_state",
                    "echo_start", "echo_end"):
            self.assertIn(key, rec)
        self.assertEqual(rec["classification"], "sensitive")
        self.assertEqual(rec["caller_pane"], "w1:p1")
        self.assertEqual(rec["target_machine"], "lab")
        self.assertEqual(rec["target_pane"], "w2:p3")
        self.assertEqual(rec["target_label"], "hao-raven-analyst-#trusted")
        self.assertEqual(rec["echo_start"], f"[TASK {data['shortid']}]")
        self.assertEqual(rec["echo_end"], "--- TASK END ---")
        for forbidden in ("prompt", "summary", "result_path", "screen",
                          "tail", "crc32hex8", "lines", "bytes"):
            self.assertNotIn(forbidden, rec)
        audit_path = os.path.join(self.control_dir(), "boundary-audit.jsonl")
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(audit_path).st_mode), 0o600)
        recs = self.audit_records()
        self.assertEqual(len(recs), 2)
        audit_fields = hao._boundary().AUDIT_FIELDS
        for r in recs:
            self.assertEqual(tuple(r.keys()), audit_fields)
        self.assertEqual([r["decision"] for r in recs], ["intent", "sent"])
        self.assertEqual(recs[0]["route_class"], "coord_to_trusted")
        self.assertEqual(recs[0]["policy_version"], "c-20261221-v1")
        with open(audit_path, encoding="utf-8") as fh:
            raw = fh.read()
        for forbidden in ("crc", "f659b546", "alpha", "beta",
                          "inspect_failure", "ref://"):
            self.assertNotIn(forbidden, raw)

    def test_sensitive_prompt_allows_stdin_helper_and_forbids_commands(self):
        world = self.remote_world()
        token_hex = "9a4f2c18b301abcd"
        with mock.patch.object(hao.os, "urandom",
                               return_value=bytes.fromhex(token_hex)):
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--machine", "lab",
                 "--classification", "sensitive",
                 "--intent", "inspect_failure",
                 "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        prompt = world.prompt_calls()[0][2]
        self.assertNotIn("Do not call any command", prompt)
        self.assertIn("Do not call hao done or any herdr command", prompt)
        self.assertIn("sys.stdin.read()", prompt)
        self.assertIn("zlib.crc32", prompt)
        self.assertIn("never pass body text in command arguments or temp "
                      "files", prompt)
        full_token = "hao-" + token_hex
        self.assertNotIn(full_token, prompt)
        helper = next(ln for ln in prompt.splitlines()
                      if ln.startswith("python3 -c '"))
        self.assertTrue(helper.endswith("<<'EOF'"))
        code = helper[len("python3 -c '"):-len("' <<'EOF'")]
        for body, expected in (
                ("alpha\nbeta\ngamma", "3 16 f659b546"),
                ("No source access.", "1 17 6523e4eb")):
            with self.subTest(body=body):
                proc = subprocess.run(
                    [sys.executable, "-c", code],
                    input=body.encode("utf-8"),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.decode("utf-8").strip(),
                                 expected)
        sid = token_hex[:12]
        text = "\n".join([
            f"[TASK {sid}]", "--- TASK START ---", "task",
            "--- TASK END ---",
            "3 16 f659b546",
            f"<<<HAO-B {sid} 3 16 f659b546>>>",
            "alpha", "beta", "gamma",
            f"<<<HAO-E {sid}>>>",
            f"HAO_DONE {full_token}",
        ])
        frame = hao._boundary().extract_remote_frame(
            text, sid, token=full_token, require_echo=True)
        self.assertEqual(frame["body"], "alpha\nbeta\ngamma")

    def test_high_side_input_policy_refusals_zero_send(self):
        cases = [
            ({"HAO_EGRESS_CONFIG": None}, "E_CONTRACT_INVALID"),
            ({"HAO_EGRESS_CONFIG": os.path.join(self.tmp.name, "missing")},
             "E_CONTRACT_INVALID"),
        ]
        for env_extra, code in cases:
            world = self.remote_world()
            env = {"HERDR_PANE_ID": "w1:p1"}
            env.update(env_extra)
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--machine", "lab",
                 "--classification", "sensitive",
                 "--intent", "inspect_failure",
                 "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
                env=env)
            self.assertEqual(rc, 11, (env_extra, err))
            self.assertEqual(self.policy(out)["error_code"], code)
            self.assertEqual(world.prompt_calls(), [])
            self.assertEqual(self.all_records(), [])
        bad = [
            (["--intent", "unknown_intent",
              "--ref", "ref://lab-readonly/demo-batch-07"],
             "E_CONTRACT_SCOPE"),
            (["--intent", "inspect_failure",
              "--ref", "ref://other-domain/demo"],
             "E_CONTRACT_SCOPE"),
            (["--intent", "inspect_failure",
              "--ref", "ref://lab-readonly/user:pass@item"],
             "E_SECRET_REF_ONLY"),
            (["--intent", "inspect_failure",
              "--ref", "ref://lab-readonly/sk-" + "a" * 24],
             "E_SECRET_REF_ONLY"),
            (["--intent", "inspect_failure",
              "--ref", "/abs/local/path"], "E_CONTRACT_SCOPE"),
        ]
        for extra, code in bad:
            with self.subTest(extra=extra):
                world = self.remote_world()
                rc, out, err = self.run_world(
                    world,
                    ["ask", "raven", "--machine", "lab",
                     "--classification", "sensitive", *extra, "--json"],
                    env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 11)
                payload = self.policy(out)
                self.assertEqual(payload["error_code"], code)
                for raw in ("sk-", "user:pass", "/abs/local/path",
                            "other-domain"):
                    self.assertNotIn(raw, out)
                    self.assertNotIn(raw, err)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                self.assertEqual(self.audit_records(), [])

    def test_missing_high_side_inputs_section_invalid(self):
        cfg = base_config()
        cfg["high_side_inputs"] = {}
        # write via valid? empty high_side_inputs is rejected by config load
        with open(self.conf_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        world = self.remote_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--machine", "lab",
             "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CONTRACT_INVALID")
        self.assertEqual(world.prompt_calls(), [])

    def test_high_side_mode_rejects_positional_text_and_missing_text(self):
        world = self.remote_world()
        secret_text = "POSITIONAL-SENSITIVE-TEXT"
        for argv, expect_rc in (
                (["ask", "raven", "--machine", "lab",
                  "--classification", "sensitive", "--as-human",
                  "--wait", secret_text,
                  "--intent", "inspect_failure",
                  "--ref", "ref://lab-readonly/demo-batch-07", "--json"], 2),
                (["ask", "raven", secret_text,
                  "--intent", "inspect_failure",
                  "--ref", "ref://lab-readonly/demo-batch-07", "--json"], 2),
                (["ask", "w2:p9", "--json"], 2)):
            with self.subTest(argv=argv):
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, expect_rc)
                self.assertNotIn(secret_text, out)
                self.assertNotIn(secret_text, err)
                self.assertEqual(world.prompt_calls(), [])

    def test_remote_width_gate_38_79_unknown_zero_send(self):
        for width in (38, 79, None):
            with self.subTest(width=width):
                world = self.remote_world()
                world.widths = {("lab", "w2:p3"): width}
                rc, out, err = self.run_world(
                    world,
                    ["ask", "raven", "--machine", "lab",
                     "--classification", "sensitive",
                     "--intent", "inspect_failure",
                     "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
                    env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_CHANNEL_DENIED")
                self.assertEqual(world.prompt_calls(), [])
                # never falls back to file mode or creates a result file
                self.assertFalse(any("file" in c[0] for c in world.calls
                                     if c[1][:2] == ("agent", "prompt")))
                results = os.path.join(self.tmp.name, "hao", "results")
                self.assertFalse(os.path.exists(results))
                self.assertEqual(self.all_records(), [])

    def test_remote_machine_unavailable_keeps_exit7_no_local_fallback(self):
        world = self.remote_world()
        world.machine_status = {
            "lab": (1, "", '{"error":{"code":"unknown_machine"}}')}
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--machine", "lab",
             "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 7)
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])

    def test_audit_intent_fsync_failure_blocks_send(self):
        world = self.remote_world()
        with mock.patch("os.fsync", side_effect=OSError("disk full")):
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--machine", "lab",
                 "--classification", "sensitive",
                 "--intent", "inspect_failure",
                 "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_AUDIT_UNAVAILABLE")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])

    def test_audit_post_send_failure_keeps_intent_and_no_resend(self):
        world = self.remote_world()
        fsync_calls = {"n": 0}

        def fsync_fail_post_send(fd):
            fsync_calls["n"] += 1
            if fsync_calls["n"] == 6:
                raise OSError("disk full")
            return None

        with mock.patch("os.fsync", side_effect=fsync_fail_post_send):
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--machine", "lab",
                 "--classification", "sensitive",
                 "--intent", "inspect_failure",
                 "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_AUDIT_UNAVAILABLE")
        self.assertEqual(len(world.prompt_calls()), 1)
        recs = self.audit_records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["decision"], "intent")
        live = self.all_records()
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]["delivery"], "uncertain")
        # a retry is refused and never re-sends the prompt
        rc2, out2, err2 = self.run_world(
            world,
            ["ask", "raven", "--machine", "lab",
             "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc2, 11)
        self.assertEqual(self.policy(out2)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(len(world.prompt_calls()), 1)



class TestHumanDirectDispatch(BoundaryCase):
    def make_world(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p9",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p10",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w2:p9", "name": "raven",
                 "agent_status": "idle"},
                {"pane_id": "w2:p10", "name": "cedar",
                 "agent_status": "idle"},
            ],
            widths={"w2:p9": 112, "w2:p10": 112},
        )

        def on_prompt(pane, prompt, machine):
            import re
            sid = re.search(r"\[TASK ([0-9a-f]{12})\]", prompt)
            halves = re.search(
                r"first half ([0-9a-f]{8}), second half ([0-9a-f]{8})",
                prompt)
            if not sid or not halves:
                return
            sid = sid.group(1)
            token = halves.group(1) + halves.group(2)
            body = "alpha\nbeta\ngamma"
            text = prompt + "\n" + frame_text(sid, token, body=body,
                                               prefix_echo=False)
            world.read_defaults[pane] = lambda *a: plain_read(text)
        world.on_prompt = on_prompt
        return world

    def test_human_direct_positive_both_trusted_targets(self):
        for target, label in (("raven", "analyst"),
                              ("cedar", "techlead")):
            with self.subTest(target=target):
                world = self.make_world()
                rc, out, err = self.run_world(
                    world,
                    ["ask", target, "--classification", "sensitive",
                     "--as-human", "--wait",
                     "--intent", "inspect_failure",
                     "--ref", "ref://local-readonly/demo-batch-07",
                     "--timeout", "5", "--json"],
                    env={"HERDR_PANE_ID": None}, stdin_tty=True)
                self.assertEqual(rc, 0, err)
                data = json.loads(out.strip())
                self.assertEqual(data["status"], "done")
                self.assertEqual(data["tail"], "alpha\nbeta\ngamma")
                self.assertEqual(data["last_line"], "gamma")
                self.assertEqual(len(world.prompt_calls()), 1)
                self.assertTrue(any(
                    r["route_class"] == "human_to_trusted"
                    for r in self.audit_records()))
                self.assertEqual(self.all_records(), [])

    def test_human_direct_positive_with_mocked_cmd_wait(self):
        world = self.make_world()
        world.on_prompt = None
        with mock.patch.object(hao, "cmd_wait",
                               return_value={"status": "done",
                                             "tail": "stub-body"}) as mw:
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--classification", "sensitive",
                 "--as-human", "--wait",
                 "--intent", "inspect_failure",
                 "--ref", "ref://local-readonly/demo-batch-07",
                 "--json"],
                env={"HERDR_PANE_ID": None}, stdin_tty=True)
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["tail"], "stub-body")
        self.assertEqual(len(world.prompt_calls()), 1)
        self.assertTrue(mw.called)
        self.assertEqual(len(self.audit_records()), 2)

    def test_human_direct_positive_remote_target(self):
        world = World(seed_fixture=True, 
            local_panes=[{"pane_id": "w1:p1", "label": "",
                          "agent": "agent", "cwd": "repo"}],
            remote_panes=[
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            remote_agents=[
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"}],
            widths={("lab", "w2:p3"): 100},
        )

        def on_prompt(pane, prompt, machine):
            import re
            sid = re.search(r"\[TASK ([0-9a-f]{12})\]", prompt).group(1)
            halves = re.search(
                r"first half ([0-9a-f]{8}), second half ([0-9a-f]{8})",
                prompt)
            token = halves.group(1) + halves.group(2)
            text = prompt + "\n" + frame_text(
                sid, token, prefix_echo=False)
            world.read_defaults[pane] = lambda *a: plain_read(text)
        world.on_prompt = on_prompt
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--machine", "lab",
             "--classification", "sensitive", "--as-human", "--wait",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo-batch-07",
             "--timeout", "5", "--json"],
            env={"HERDR_PANE_ID": None}, stdin_tty=True)
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["tail"], "alpha\nbeta\ngamma")
        self.assertEqual(len(world.prompt_calls()), 1)
        self.assertEqual(world.prompt_calls()[0][0], "lab")

    def test_low_side_agent_cannot_use_as_human(self):
        for target in ("w2:p9", "w2:p10"):
            with self.subTest(target=target):
                world = self.make_world()
                world.panes[None].append(
                    {"pane_id": "w1:p9", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"})
                world.agents[None].append(
                    {"pane_id": "w1:p9", "name": "birch",
                     "agent_status": "idle"})
                old_sid = "111122223333"
                old_tok = "hao-" + old_sid + "4444"
                self.led.write_running(old_sid, token=old_tok,
                                       target=target, machine=None)
                rc, out, err = self.run_world(
                    world,
                    ["ask", target, "--classification", "sensitive",
                     "--as-human", "--wait",
                     "--intent", "inspect_failure",
                     "--ref", "ref://local-readonly/demo-batch-07",
                     "--json"],
                    env={"HERDR_PANE_ID": "w1:p9"}, stdin_tty=True)
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(world.read_calls(), [])
                rec = self.led.get(old_sid)
                self.assertEqual(rec["status"], "running")
                self.assertNotIn("superseded_by", rec)
                self.assertEqual(self.audit_records(), [])
                self.assertEqual(
                    [r for r in self.all_records()
                     if r["_shortid"] != old_sid], [])

    def test_human_missing_flags_non_tty_and_unverified_rejected(self):
        cases = [
            (["ask", "raven", "--classification", "sensitive",
              "--wait", "--intent", "inspect_failure",
              "--ref", "ref://local-readonly/demo-batch-07", "--json"],
             True, "E_CALLER_UNKNOWN"),
            (["ask", "raven", "--classification", "sensitive",
              "--as-human", "--intent", "inspect_failure",
              "--ref", "ref://local-readonly/demo-batch-07", "--json"],
             True, "E_CALLER_UNKNOWN"),
            (["ask", "raven", "--classification", "sensitive",
              "--as-human", "--wait", "--intent", "inspect_failure",
              "--ref", "ref://local-readonly/demo-batch-07", "--json"],
             False, "E_CALLER_UNKNOWN"),
            (["ask", "w2:p9", "--classification", "sensitive",
              "--as-human", "--wait", "--intent", "inspect_failure",
              "--ref", "ref://local-readonly/demo-batch-07", "--json"],
             True, None),
        ]
        for argv, tty, code in cases:
            with self.subTest(argv=argv, tty=tty):
                world = self.make_world()
                if code is None:
                    # target becomes unverifiable (offline)
                    world.agents[None] = [
                        a for a in world.agents[None]
                        if a["pane_id"] != "w2:p9"]
                    world.pane("w2:p9")["agent"] = "agent"
                    # make pane get fail
                    orig = world.fake
                    def fake(args, machine=None, _orig=orig):
                        if args[:2] == ["pane", "get"] and args[2] == "w2:p9":
                            return 1, "", '{"error":{"code":"pane_not_found"}}'
                        return _orig(args, machine)
                    world.fake = fake
                old_sid = "111122223333"
                old_tok = "hao-" + old_sid + "4444"
                self.led.write_running(old_sid, token=old_tok,
                                       target="w2:p9", machine=None)
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": None},
                    stdin_tty=tty)
                self.assertEqual(rc, 11, err)
                payload = self.policy(out)
                self.assertTrue(payload["ok"] is False)
                if code is not None:
                    self.assertEqual(payload["error_code"], code)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(world.read_calls(), [])
                rec = self.led.get(old_sid)
                self.assertEqual(rec["status"], "running")
                self.assertEqual(
                    [r for r in self.all_records()
                     if r["_shortid"] != old_sid], [])
                self.assertNotIn("inspect_failure", out + err)

    def test_human_direct_root_secret_no_exemption_zero_send(self):
        world = self.make_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--classification", "sensitive",
             "--as-human", "--wait", "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/sk-" + "b" * 24,
             "--json"],
            env={"HERDR_PANE_ID": None}, stdin_tty=True)
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_SECRET_REF_ONLY")
        self.assertEqual(world.prompt_calls(), [])
        self.assertNotIn("sk-", out)
        self.assertNotIn("sk-", err)

    def test_human_direct_width_and_audit_failure_zero_send(self):
        world = self.make_world()
        world.widths["w2:p9"] = 38
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--classification", "sensitive",
             "--as-human", "--wait", "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": None}, stdin_tty=True)
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_CHANNEL_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        world = self.make_world()
        world.seed_fixture = False
        os.makedirs(self.control_dir(), mode=0o700, exist_ok=True)
        os.chmod(self.control_dir(), 0o700)
        audit = os.path.join(self.control_dir(), "boundary-audit.jsonl")
        with open(audit, "w", encoding="utf-8") as fh:
            fh.write("")
        os.chmod(audit, 0o644)
        try:
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--classification", "sensitive",
                 "--as-human", "--wait", "--intent", "inspect_failure",
                 "--ref", "ref://local-readonly/demo-batch-07", "--json"],
                env={"HERDR_PANE_ID": None}, stdin_tty=True)
        finally:
            os.chmod(audit, 0o600)
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_AUDIT_UNAVAILABLE")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])


    def test_ordinary_request_to_coordinator_rejects_wait(self):
        def records_in(path):
            if not os.path.isdir(path):
                return []
            return [fn for fn in os.listdir(path) if fn.endswith(".json")]

        for i, extra in enumerate(([], ["--as-human"])):
            with self.subTest(extra=extra):
                state = os.path.join(self.tmp.name, f"m4-reject-{i}")
                world = self.make_world()
                argv = ["ask", "cedar", "ordinary request",
                        "--classification", "ordinary", "--wait"]
                argv += extra
                argv += ["--json"]
                rc, out, err = self.run_world(
                    world, argv,
                    env={"HERDR_PANE_ID": None, "HAO_STATE_DIR": state},
                    stdin_tty=True)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(records_in(state), [])
                self.assertFalse(os.path.exists(
                    os.path.join(state, "boundary-audit.jsonl")))
        # Legal one-way ordinary request without --wait still dispatches.
        state = os.path.join(self.tmp.name, "m4-one-way")
        world = self.make_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "cedar", "ordinary request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None, "HAO_STATE_DIR": state})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["delivery"], "one_way")
        self.assertEqual(data["mode"], "one_way")
        self.assertEqual(len(world.prompt_calls()), 1)
        self.assertEqual(len(records_in(state)), 1)
        # Legal human wait path stays on sensitive --as-human --wait.
        state = os.path.join(self.tmp.name, "m4-human-wait")
        world = self.make_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--classification", "sensitive",
             "--as-human", "--wait", "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/demo-batch-07",
             "--timeout", "5", "--json"],
            env={"HERDR_PANE_ID": None, "HAO_STATE_DIR": state},
            stdin_tty=True)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["status"], "done")
        self.assertEqual(len(world.prompt_calls()), 1)
        self.assertEqual(records_in(state), [])

    def test_done_json_wake_policy_rejection_outputs_one_json(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "rowan",
                 "agent_status": "idle"},
            ])
        env = {"HERDR_PANE_ID": "w1:p1", "HAO_EGRESS_CONFIG": None}
        rc, out, err = self.run_world(
            world,
            ["ask", "w1:p2", "ordinary request",
             "--wake", "w1:p1", "--json"],
            env=env)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        token, sid = data["token"], data["shortid"]
        world.pane("w1:p1")["label"] = "hao-birch-developer-#trusted"
        world.reset_calls()
        rc, out, err = self.run_world(
            world,
            ["done", token, "--summary", "ordinary done", "--json"],
            env={"HERDR_PANE_ID": "w1:p2", "HAO_EGRESS_CONFIG": None})
        self.assertEqual(rc, 11, (out, err))
        objects = []
        for line in err.splitlines():
            line = line.strip()
            if line.startswith("{"):
                objects.append(json.loads(line))
        self.assertEqual(len(objects), 1, err)
        self.assertFalse(objects[0]["ok"])
        self.assertEqual(objects[0]["error_code"], "E_ROUTE_DENIED")
        self.assertIn("HAO_DONE " + token, out)
        self.assertIn("ordinary done", out)
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "done")
        self.assertEqual(rec["summary"], "ordinary done")
        self.assertEqual(world.prompt_calls(), [])


class TestRouteGuards(BoundaryCase):
    def low_world(self):
        return World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p9",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p10",
                 "label": "hao-hawk-reviewer-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p9", "name": "raven",
                 "agent_status": "idle"},
                {"pane_id": "w2:p10", "name": "hawk",
                 "agent_status": "idle"},
            ],
            remote_panes=[
                {"pane_id": "w2:p1",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            remote_agents=[
                {"pane_id": "w2:p1", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={("lab", "w2:p1"): 112, "w2:p9": 112, "w2:p10": 112},
        )

    def test_low_side_ask_say_to_noncoordinator_trusted_denied(self):
        variants = [
            ("raven", None),
            ("hao-raven-analyst-#trusted", None),
            ("w2:p9", None),
            ("w2:p1", "lab"),
        ]
        for target, machine in variants:
            for cmd in ("ask", "say"):
                with self.subTest(target=target, machine=machine, cmd=cmd):
                    world = self.low_world()
                    old_sid = "aaaaaaaaaaaa"
                    old_tok = "hao-" + old_sid + "bbbb"
                    if machine is None:
                        tgt_pane = "w2:p9"
                    else:
                        tgt_pane = "w2:p1"
                    self.led.write_running(old_sid, token=old_tok,
                                           target=tgt_pane, machine=machine)
                    secret_text = "HIDDEN-REQUEST-TEXT"
                    argv = [cmd, target, secret_text, "--json"]
                    if machine:
                        argv += ["--machine", machine]
                    if cmd == "say":
                        argv = [cmd, target, secret_text, "--machine",
                                machine] if machine else argv
                    if cmd == "ask" and machine is None:
                        # ordinary request toward a trusted handler
                        argv = ["ask", target, secret_text,
                                "--classification", "ordinary", "--json"]
                    if cmd == "say" and machine is None:
                        argv = ["say", target, secret_text,
                                "--classification", "ordinary", "--json"]
                    rc, out, err = self.run_world(
                        world, argv, env={"HERDR_PANE_ID": "w1:p1"})
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_ROUTE_DENIED")
                    self.assertNotIn(secret_text, out + err)
                    self.assertEqual(world.prompt_calls(), [])
                    self.assertEqual(world.read_calls(), [])
                    rec = self.led.get(old_sid)
                    self.assertEqual(rec["status"], "running")
                    self.assertNotIn("superseded_by", rec)
                    self.assertEqual(self.audit_records(), [])

    def test_low_side_ask_say_without_classification_to_handler_denied(self):
        for cmd in ("ask", "say"):
            with self.subTest(cmd=cmd):
                world = self.low_world()
                argv = [cmd, "raven", "REQUEST", "--json"]
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])

    def test_low_side_ask_to_coordinator_ordinary_denied(self):
        world = World(seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p5",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p5", "name": "cedar",
                 "agent_status": "idle"},
            ])
        for cls in ("ordinary", None):
            argv = ["ask", "w2:p5", "ordinary request", "--json"]
            if cls is not None:
                argv += ["--classification", cls]
            rc, out, err = self.run_world(
                world, argv, env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
            self.assertEqual(len(world.prompt_calls()), 0)

    def test_extra_positional_text_not_echoed_for_sensitive_mode(self):
        world = self.low_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "EXTRA-ONE", "EXTRA-TWO", "--machine", "lab",
             "--classification", "sensitive", "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 2)
        self.assertNotIn("EXTRA-ONE", out + err)
        self.assertNotIn("EXTRA-TWO", out + err)
        self.assertEqual(world.prompt_calls(), [])

    def test_trusted_handler_reverse_and_interconnect_denied(self):
        world = self.low_world()
        world.panes[None].append(
            {"pane_id": "w1:p5",
             "label": "hao-alder-developer-#trusted",
             "agent": "agent", "cwd": "repo"})
        world.agents[None].append(
            {"pane_id": "w1:p5", "name": "alder",
             "agent_status": "idle"})
        cases = [
            ["ask", "w1:p1", "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo", "--json"],
            ["say", "w1:p1", "task", "--classification", "ordinary",
             "--json"],
            ["ask", "w2:p10", "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo", "--json"],
            ["say", "w2:p10", "task", "--classification", "ordinary",
             "--json"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                world.reset_calls()
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": "w1:p5"})
                self.assertEqual(rc, 11, err)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])

    def test_bare_trusted_dispatch_to_untrusted_denied_zero_send(self):
        def bare_world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p2", "label": "hao-alder-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w2:p9",
                     "label": "hao-raven-analyst-#trusted",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w2:p5",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p2", "name": "alder",
                     "agent_status": "idle"},
                    {"pane_id": "w2:p9", "name": "raven",
                     "agent_status": "idle"},
                    {"pane_id": "w2:p5", "name": "cedar",
                     "agent_status": "idle"},
                ],
                widths={"w1:p1": 120, "w1:p2": 120},
            )
        cases = [
            ("w2:p9", "ask", None, "E_ROUTE_DENIED"),
            ("w2:p9", "say", None, "E_ROUTE_DENIED"),
            ("w2:p5", "ask", None, "E_CARD_REQUIRED"),
            ("w2:p5", "say", None, "E_ROUTE_DENIED"),
        ]
        for target_form in ("birch", "w1:p1"):
            for caller_pane, cmd, classification, want in cases:
                with self.subTest(target_form=target_form,
                                  caller_pane=caller_pane, cmd=cmd):
                    world = bare_world()
                    old_sid = "aaaaaaaaaaaa"
                    old_tok = "hao-" + old_sid + "bbbb"
                    self.led.write_running(old_sid, token=old_tok,
                                           target="w1:p1", machine=None)
                    argv = [cmd, target_form, "plain text", "--json"]
                    if classification:
                        argv += ["--classification", classification]
                    rc, out, err = self.run_world(
                        world, argv, env={"HERDR_PANE_ID": caller_pane})
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"], want)
                    self.assertNotIn("plain text", out + err)
                    self.assertEqual(world.prompt_calls(), [])
                    rec = self.led.get(old_sid)
                    self.assertEqual(rec["status"], "running")
                    self.assertNotIn("superseded_by", rec)
                    self.assertEqual(
                        [r for r in self.all_records()
                         if r["_shortid"] != old_sid], [])
                    results = os.path.join(os.path.dirname(self.state),
                                           "results")
                    self.assertFalse(os.path.isdir(results) and os.listdir(
                        results))

    def test_caller_or_target_metadata_unavailable_fail_closed(self):
        def meta_world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p9", "label": "hao-alder-developer",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p9", "name": "alder",
                     "agent_status": "idle"},
                ],
                widths={"w1:p1": 120, "w1:p9": 120},
            )
        for cmd in ("ask", "say"):
            for broken in ("caller", "target", "malformed"):
                with self.subTest(cmd=cmd, broken=broken):
                    world = meta_world()
                    orig = world.fake

                    def fake(args, machine=None, _broken=broken, _orig=orig):
                        if args[:2] == ["pane", "get"]:
                            if _broken == "caller" and args[2] == "w1:p9":
                                return 1, "", "offline"
                            if _broken == "target" and args[2] == "w1:p1":
                                return 1, "", "offline"
                            if _broken == "malformed" and args[2] == "w1:p9":
                                return 0, "{}", ""
                        return _orig(args, machine)

                    world.fake = fake
                    rc, out, err = self.run_world(
                        world, [cmd, "w1:p1", "plain text", "--json"],
                        env={"HERDR_PANE_ID": "w1:p9"})
                    self.assertEqual(rc, 11, (out, err))
                    payload = self.policy(out)
                    self.assertFalse(payload["ok"])
                    self.assertIn(payload["error_code"],
                                  ("E_CALLER_UNKNOWN", "E_TRUST_BINDING"))
                    self.assertEqual(world.prompt_calls(), [])
                    self.assertEqual(world.read_calls(), [])

    def test_boundary_session_direct_trusted_target_zero_delivery(self):
        def world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w2:p9",
                     "label": "hao-raven-analyst-#trusted",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w2:p10",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w2:p9", "name": "raven",
                     "agent_status": "idle"},
                    {"pane_id": "w2:p10", "name": "cedar",
                     "agent_status": "idle"},
                ],
                widths={"w2:p9": 120, "w2:p10": 120})
        cases = [
            (["say", "w2:p9", "plain text", "--json"],
             "E_CALLER_UNKNOWN"),
            (["say", "w2:p10", "plain text", "--json"],
             "E_CALLER_UNKNOWN"),
            (["ask", "w2:p9", "plain text", "--json"],
             "E_CLASSIFICATION_REQUIRED"),
            (["ask", "w2:p10", "plain text", "--json"],
             "E_CLASSIFICATION_REQUIRED"),
            (["ask", "w2:p9", "plain text", "--classification",
              "ordinary", "--json"], "E_CALLER_UNKNOWN"),
            (["ask", "w2:p10", "--classification", "sensitive",
              "--intent", "inspect_failure",
              "--ref", "ref://local-readonly/demo-batch-07", "--json"],
             "E_CALLER_UNKNOWN"),
        ]
        for activation in ("config", "protected"):
            for argv, want in cases:
                with self.subTest(activation=activation, argv=argv):
                    w = world()
                    old_sid = "aaaaaaaaaaaa"
                    old_tok = "hao-" + old_sid + "bbbb"
                    env = {"HERDR_PANE_ID": None}
                    fields = {"target": "w2:p9", "machine": None}
                    if activation == "protected":
                        env["HAO_EGRESS_CONFIG"] = None
                        fields.update({"boundary_version": 1,
                                       "classification": "sensitive"})
                    self.led.write_running(old_sid, token=old_tok, **fields)
                    rc, out, err = self.run_world(w, argv, env=env)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"], want)
                    self.assertNotIn("plain text", out + err)
                    self.assertEqual(w.prompt_calls(), [])
                    self.assertEqual(w.read_calls(), [])
                    target = argv[1]
                    pane_gets = [a for _m, a in w.calls
                                 if a[:3] == ("pane", "get", target)]
                    self.assertEqual(len(pane_gets), 1, argv)
                    rec = self.led.get(old_sid)
                    self.assertEqual(rec["status"], "running")
                    self.assertNotIn("superseded_by", rec)
                    self.assertEqual(
                        [r for r in self.all_records()
                         if r["_shortid"] != old_sid], [])
                    results = os.path.join(os.path.dirname(self.state),
                                           "results")
                    self.assertFalse(os.path.isdir(results) and os.listdir(
                        results))

    def test_unset_caller_pane_bare_say_trusted_denied(self):
        for activation in ("config", "protected"):
            for target in ("w2:p9", "w2:p10"):
                with self.subTest(activation=activation, target=target):
                    world = World(seed_fixture=True, 
                        local_panes=[
                            {"pane_id": "w2:p9",
                             "label": "hao-raven-analyst-#trusted",
                             "agent": "agent", "cwd": "repo"},
                            {"pane_id": "w2:p10",
                             "label": "hao-cedar-techlead-#trusted",
                             "agent": "agent", "cwd": "repo"},
                        ],
                        local_agents=[
                            {"pane_id": "w2:p9", "name": "raven",
                             "agent_status": "idle"},
                            {"pane_id": "w2:p10", "name": "cedar",
                             "agent_status": "idle"},
                        ])
                    env = {"HERDR_PANE_ID": None}
                    if activation == "protected":
                        env["HAO_EGRESS_CONFIG"] = None
                        self.led.write_running(
                            "aaaaaaaaaaaa", token="hao-aaaaaaaaaaaabbbb",
                            target="w2:p9", machine=None,
                            boundary_version=1,
                            classification="sensitive")
                    rc, out, err = self.run_world(
                        world, ["say", target, "plain text", "--json"],
                        env=env)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_CALLER_UNKNOWN")
                    self.assertEqual(world.prompt_calls(), [])
                    self.assertEqual(world.read_calls(), [])
                    self.assertEqual(
                        len(world.calls_for(["pane", "get", target])), 1)
                    if activation == "config":
                        self.assertEqual(self.all_records(), [])
                    else:
                        rec = self.led.get("aaaaaaaaaaaa")
                        self.assertEqual(rec["status"], "running")
        # Ordinary session (no config, no protected ledger): the documented
        # honest limit keeps baseline compatibility with one prompt call.
        ordinary = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w2:p9",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p10",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w2:p9", "name": "raven", "agent_status": "idle"},
                {"pane_id": "w2:p10", "name": "cedar",
                 "agent_status": "idle"},
            ])
        with tempfile.TemporaryDirectory() as td:
            clean_state = os.path.join(td, "tasks")
            for target in ("w2:p9", "w2:p10"):
                with self.subTest(ordinary=target):
                    ordinary.reset_calls()
                    rc, out, err = self.run_world(
                        ordinary, ["say", target, "plain text", "--json"],
                        env={"HERDR_PANE_ID": None,
                             "HAO_EGRESS_CONFIG": None,
                             "HAO_STATE_DIR": clean_state})
                    self.assertEqual(rc, 0, (out, err))
                    self.assertEqual(len(ordinary.prompt_calls()), 1)
                    self.assertEqual(ordinary.calls_for(["pane", "get"]), [])
        # Ordinary malformed endpoint metadata keeps legacy handling.
        fallback = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p9", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w1:p9", "name": "alder",
                 "agent_status": "idle"},
            ],
            widths={"w1:p1": 120})
        orig = fallback.fake
        fallback.fake = lambda args, machine=None, _o=orig: (
            (0, "{}", "") if args[:2] == ["pane", "get"]
            and args[2] == "w1:p1" else _o(args, machine))
        with tempfile.TemporaryDirectory() as td:
            clean_state = os.path.join(td, "tasks")
            for cmd in ("ask", "say"):
                with self.subTest(fallback=cmd):
                    fallback.reset_calls()
                    rc, out, err = self.run_world(
                        fallback, [cmd, "w1:p1", "plain text", "--json"],
                        env={"HERDR_PANE_ID": "w1:p9",
                             "HAO_EGRESS_CONFIG": None,
                             "HAO_STATE_DIR": clean_state})
                    self.assertEqual(rc, 0, (out, err))
                    self.assertEqual(len(fallback.prompt_calls()), 1)

    def test_malformed_metadata_in_boundary_session_rejected(self):
        def world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p9", "label": "hao-alder-developer",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p9", "name": "alder",
                     "agent_status": "idle"},
                ],
                widths={"w1:p1": 120})
        for activation in ("config", "protected"):
            for cmd in ("ask", "say"):
                for broken, want in (
                        ("target_empty", "E_TRUST_BINDING"),
                        ("target_no_label", "E_TRUST_BINDING"),
                        ("caller_empty", "E_CALLER_UNKNOWN"),
                        ("caller_no_label", "E_CALLER_UNKNOWN")):
                    with self.subTest(activation=activation, cmd=cmd,
                                      broken=broken):
                        w = world()
                        orig = w.fake

                        def fake(args, machine=None, _broken=broken,
                                 _orig=orig):
                            if args[:2] == ["pane", "get"]:
                                if (_broken == "target_empty"
                                        and args[2] == "w1:p1"):
                                    return 0, "{}", ""
                                if (_broken == "target_no_label"
                                        and args[2] == "w1:p1"):
                                    return 0, json.dumps({"result": {"pane": {
                                        "pane_id": "w1:p1"}}}), ""
                                if (_broken == "caller_empty"
                                        and args[2] == "w1:p9"):
                                    return 0, "{}", ""
                                if (_broken == "caller_no_label"
                                        and args[2] == "w1:p9"):
                                    return 0, json.dumps({"result": {"pane": {
                                        "pane_id": "w1:p9"}}}), ""
                            return _orig(args, machine)

                        w.fake = fake
                        env = {"HERDR_PANE_ID": "w1:p9"}
                        if activation == "protected":
                            env["HAO_EGRESS_CONFIG"] = None
                            self.led.write_running(
                                "aaaaaaaaaaaa",
                                token="hao-aaaaaaaaaaaabbbb",
                                target="w1:p1", machine=None,
                                boundary_version=1,
                                classification="sensitive")
                        rc, out, err = self.run_world(
                            w, [cmd, "w1:p1", "plain text", "--json"],
                            env=env)
                        self.assertEqual(rc, 11, (out, err))
                        self.assertEqual(self.policy(out)["error_code"], want)
                        self.assertNotIn("plain text", out + err)
                        self.assertEqual(w.prompt_calls(), [])
                        self.assertEqual(w.read_calls(), [])
                        if activation == "config":
                            self.assertEqual(self.all_records(), [])
                        else:
                            rec = self.led.get("aaaaaaaaaaaa")
                            self.assertEqual(rec["status"], "running")
        # Remote --machine endpoints use the same strict checks in a
        # boundary session.
        def remote_world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p9", "label": "hao-alder-developer",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w1:p9", "name": "alder",
                     "agent_status": "idle"}],
                remote_panes=[
                    {"pane_id": "w2:p1",
                     "label": "hao-raven-analyst-#trusted",
                     "agent": "agent", "cwd": "repo"}],
                remote_agents=[
                    {"pane_id": "w2:p1", "name": "raven",
                     "agent_status": "idle"}],
                widths={("lab", "w2:p1"): 112})
        for activation in ("config", "protected"):
            for cmd in ("ask", "say"):
                for broken, want in (
                        ("target", "E_TRUST_BINDING"),
                        ("caller", "E_CALLER_UNKNOWN")):
                    with self.subTest(remote=activation, cmd=cmd,
                                      broken=broken):
                        w = remote_world()
                        orig = w.fake

                        def fake(args, machine=None, _broken=broken,
                                 _orig=orig):
                            if args[:2] == ["pane", "get"]:
                                if (_broken == "target" and machine == "lab"
                                        and args[2] == "w2:p1"):
                                    return 0, "{}", ""
                                if (_broken == "caller" and machine is None
                                        and args[2] == "w1:p9"):
                                    return 0, "{}", ""
                            return _orig(args, machine)

                        w.fake = fake
                        env = {"HERDR_PANE_ID": "w1:p9"}
                        if activation == "protected":
                            env["HAO_EGRESS_CONFIG"] = None
                            self.led.write_running(
                                "aaaaaaaaaaaa",
                                token="hao-aaaaaaaaaaaabbbb",
                                target="w2:p1", machine="lab",
                                boundary_version=1,
                                classification="sensitive")
                        argv = [cmd, "w2:p1", "plain text", "--machine",
                                "lab", "--json"]
                        rc, out, err = self.run_world(w, argv, env=env)
                        self.assertEqual(rc, 11, (out, err))
                        self.assertEqual(self.policy(out)["error_code"], want)
                        self.assertNotIn("plain text", out + err)
                        self.assertEqual(w.prompt_calls(), [])
                        self.assertEqual(w.read_calls(), [])

    def test_boundary_name_without_authoritative_label_zero_delivery(self):
        def world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p9", "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p9", "name": "hao-ghost",
                     "agent_status": "idle"},
                ],
                widths={"w1:p9": 120})
        for activation in ("config", "protected"):
            with self.subTest(activation=activation):
                w = world()
                env = {"HERDR_PANE_ID": None}
                if activation == "protected":
                    env["HAO_EGRESS_CONFIG"] = None
                    self.led.write_running(
                        "aaaaaaaaaaaa", token="hao-aaaaaaaaaaaabbbb",
                        target="w1:p1", machine=None,
                        boundary_version=1, classification="sensitive")
                rc, out, err = self.run_world(
                    w, ["say", "hao-ghost", "plain text", "--json"], env=env)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertNotIn("plain text", out + err)
                self.assertEqual(w.prompt_calls(), [])
                self.assertEqual(w.read_calls(), [])
                self.assertEqual(w.calls_for(["pane", "get"]),
                                 [("pane", "get", "w1:p9")])
                if activation == "config":
                    self.assertEqual(self.all_records(), [])
                else:
                    rec = self.led.get("aaaaaaaaaaaa")
                    self.assertEqual(rec["status"], "running")
                    self.assertEqual(len(self.all_records()), 1)
                results = os.path.join(os.path.dirname(self.state), "results")
                self.assertFalse(
                    os.path.isdir(results) and os.listdir(results))

    def test_corrupt_or_unreadable_record_activates_strict_branch(self):
        def world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w2:p9",
                     "label": "hao-raven-analyst-#trusted",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w2:p9", "name": "raven",
                     "agent_status": "idle"},
                ],
                widths={"w2:p9": 120})
        for broken in ("malformed", "unreadable"):
            with tempfile.TemporaryDirectory() as td:
                state = os.path.join(td, "tasks")
                os.makedirs(state, mode=0o700)
                os.chmod(state, 0o700)
                bad = os.path.join(state, "aaaaaaaaaaaa.json")
                with open(bad, "w", encoding="utf-8") as fh:
                    fh.write("not json" if broken == "malformed" else "{}")
                if broken == "unreadable":
                    os.chmod(bad, 0)
                    try:
                        with open(bad, encoding="utf-8") as fh:
                            fh.read(1)
                    except OSError:
                        pass
                    else:
                        os.chmod(bad, 0o600)
                        self.skipTest("chmod 000 is not enforced")
                with self.subTest(broken=broken):
                    w = world()
                    try:
                        rc, out, err = self.run_world(
                            w, ["say", "w2:p9", "plain text", "--json"],
                            env={"HAO_EGRESS_CONFIG": None,
                                 "HERDR_PANE_ID": None,
                                 "HAO_STATE_DIR": state})
                        self.assertEqual(rc, 11, (out, err))
                        self.assertEqual(self.policy(out)["error_code"],
                                         "E_CALLER_UNKNOWN")
                        self.assertNotIn("plain text", out + err)
                        self.assertEqual(w.prompt_calls(), [])
                        self.assertEqual(w.read_calls(), [])
                        results = os.path.join(td, "results")
                        self.assertFalse(
                            os.path.isdir(results) and os.listdir(results))
                    finally:
                        if broken == "unreadable":
                            os.chmod(bad, 0o600)

    def test_low_side_say_to_coordinator_ordinary_denied(self):
        world = World(seed_fixture=True,
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p1", "name": "cedar",
                 "agent_status": "idle"},
            ])
        for cls in ("ordinary", None):
            argv = ["say", "w2:p1", "ordinary request", "--json"]
            if cls is not None:
                argv += ["--classification", cls]
            rc, out, err = self.run_world(
                world, argv, env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(len(world.prompt_calls()), 0)

        # Ordinary commands called from a labeled low-side pane keep their
        # baseline behavior and never probe the caller pane.
        ordinary = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p9", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p9", "name": "alder",
                 "agent_status": "idle"},
            ],
            widths={"w2:p9": 120})
        low_env = {"HERDR_PANE_ID": "w1:p1"}
        for argv, expect_rc in (
                (["cancel", "deadbeef0000", "--json"], 3),
                (["abort", "deadbeef0000", "--json"], 3),
                (["result", "deadbeef0000"], 3),
                (["done", "deadbeef0000", "--json"], 3),
                (["clean", "--all", "--json"], 0)):
            with self.subTest(ordinary=argv):
                ordinary.reset_calls()
                rc, out, err = self.run_world(ordinary, argv, env=low_env)
                self.assertEqual(rc, expect_rc, (argv, out, err))
                self.assertEqual(ordinary.calls, [], argv)
        ordinary.reset_calls()
        rc, out, err = self.run_world(
            ordinary, ["say", "alder", "hi", "--json"], env=low_env)
        self.assertEqual(rc, 0, err)
        calls = [a for _m, a in ordinary.calls]
        self.assertTrue(all(_m is None for _m, _a in ordinary.calls))
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[:2], [("pane", "list"), ("agent", "list")])
        self.assertEqual(len(calls[2]), 4)
        self.assertEqual(calls[2][:3], ("agent", "prompt", "w2:p9"))
        lines = calls[2][3].splitlines()
        self.assertEqual(lines[0], "--- HAO CARD START ---")
        self.assertEqual(lines[-1], "--- HAO CARD END ---")
        fields = {}
        for line in lines[1:-1]:
            key, value = line.split(": ", 1)
            self.assertNotIn(key, fields)
            fields[key] = json.loads(value)
        self.assertEqual(
            set(fields),
            {"type", "card_id", "created_at", "from", "to", "body"})
        self.assertEqual(fields["type"], "message")
        self.assertEqual(fields["body"], "hi")
        self.assertEqual(fields["from"], "birch")
        self.assertEqual(fields["to"], "alder")
        self.assertRegex(fields["card_id"], r"^msg-[0-9a-f]{12}$")
        self.assertTrue(fields["created_at"])
        say_json = json.loads(out.strip())
        self.assertEqual(say_json.get("ok"), True)
        self.assertEqual(say_json.get("pane_id"), "w2:p9")
        self.assertEqual(say_json.get("card_id"), fields["card_id"])
        ordinary.reset_calls()
        rc, out, err = self.run_world(
            ordinary, ["ask", "w2:p9", "hello", "--json"], env=low_env)
        self.assertEqual(rc, 0, err)
        asked = json.loads(out.strip())
        # A direct pane id has no pane-list result, so the single allowed
        # caller metadata probe identifies the untrusted caller.
        self.assertFalse(any(
            a[:3] == ("agent", "get", "w1:p1")
            for _m, a in ordinary.calls))
        self.assertEqual(
            [a for _m, a in ordinary.calls if a[:2] != ("agent", "prompt")],
            [("pane", "get", "w2:p9"),
             ("pane", "get", "w1:p1"),
             ("pane", "layout", "--pane", "w2:p9"),
             ("agent", "get", "w2:p9")])
        ordinary.reset_calls()
        rc, out, err = self.run_world(
            ordinary, ["status", "w2:p9", "--json"], env=low_env)
        self.assertEqual(rc, 0, err)
        self.assertEqual([a for _m, a in ordinary.calls],
                         [("agent", "get", "w2:p9"),
                          ("pane", "get", "w2:p9")])
        ordinary.reset_calls()
        rc, out, err = self.run_world(
            ordinary, ["list", "w2", "--json"], env=low_env)
        self.assertEqual(rc, 0, err)
        self.assertEqual([a for _m, a in ordinary.calls],
                         [("pane", "list", "--workspace", "w2")])
        ordinary.reset_calls()
        rc, out, err = self.run_world(
            ordinary, ["done", asked["token"], "--json"], env=low_env)
        self.assertEqual(rc, 0, err)
        self.assertEqual(ordinary.calls, [])


class TestOrdinaryOutputRootSecret(BoundaryCase):
    secret = "sk-" + "e" * 24

    def test_result_file_root_secret_rejected_before_output(self):
        sid = "aaaaaaaaaaaa"
        token = "hao-" + sid + "bbbb"
        task_dir = os.path.join(self.state, sid)
        os.makedirs(task_dir, mode=0o700)
        result_path = os.path.join(task_dir, "result.md")
        with open(result_path, "w", encoding="utf-8") as fh:
            fh.write("HEAD\n" + self.secret + "\nTAIL")
        self.led.write_running(sid, token=token, target="w2:p9",
                               machine=None, result_path=result_path)
        self.led.write_done(sid, result_path=result_path)
        world = World(seed_fixture=True, local_panes=[
            {"pane_id": "w2:p9", "label": "hao-alder-developer",
             "agent": "agent", "cwd": "repo"}])
        for argv in (["result", sid, "--json"],
                     ["result", sid, "--file", result_path, "--json"]):
            with self.subTest(argv=argv):
                rc, out, err = self.run_world(world, argv)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_OUTPUT_LEAK")
                self.assertNotIn(self.secret, out + err)
                self.assertNotIn("HEAD", out + err)
                rec = self.led.get(sid)
                self.assertIsNotNone(rec)
                self.assertEqual(rec["status"], "done")

    def test_legacy_ledger_summary_root_secret_rejected(self):
        sid = "bbbbbbbbbbbb"
        token = "hao-" + sid + "cccc"
        self.led.write_running(sid, token=token, target="w2:p9",
                               machine=None)
        self.led.write_done(sid, summary="HISTORY\n" + self.secret)
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w2:p9", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w2:p9", "name": "alder",
                 "agent_status": "idle"}])
        rc, out, err = self.run_world(
            world, ["wait", "w2:p9", "--token", token, "--timeout", "2",
                    "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_OUTPUT_LEAK")
        self.assertNotIn(self.secret, out + err)
        self.assertNotIn("HISTORY", out + err)
        self.assertIsNotNone(self.led.get(sid))

    def test_legacy_matched_line_root_secret_rejected_without_consume(self):
        sid = "dddddddddddd"
        token = "hao-" + sid + "eeee"
        self.led.write_running(sid, token=token, target="w2:p9",
                               machine=None)
        self.led.write_done(sid, matched_line="HISTORY\n" + self.secret)
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w2:p9", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w2:p9", "name": "alder",
                 "agent_status": "idle"}])
        rc, out, err = self.run_world(
            world, ["wait", "w2:p9", "--token", token, "--timeout", "2",
                    "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_OUTPUT_LEAK")
        self.assertNotIn(self.secret, out + err)
        self.assertNotIn("HISTORY", out + err)
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "done")
        self.assertIn("matched_line", rec)

    def test_finish_done_matched_line_root_secret_not_written(self):
        sid = "eeeeeeeeeeee"
        token = "hao-" + sid + "ffff"
        self.led.write_running(sid, token=token, target="w2:p9",
                               machine=None)
        rc = hao._finish_done(self.led, sid,
                              "HISTORY\n" + self.secret, tail="ok")
        self.assertEqual(rc, 11)
        self.assertEqual(hao._POLICY_ERROR["error_code"], "E_OUTPUT_LEAK")
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "running")
        self.assertNotIn("matched_line", rec)

    def test_screen_tail_root_secret_rejected_before_output(self):
        sid = "cccccccccccc"
        token = "hao-" + sid + "dddd"
        self.led.write_running(sid, token=token, target="w2:p9",
                               machine=None, mode="sentinel", prompt="")
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w2:p9", "label": "hao-alder-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w2:p9", "name": "alder",
                 "agent_status": "idle"}],
            widths={"w2:p9": 120})
        text = "BASE\n" + self.secret + "\nHAO_DONE " + token
        world.read_defaults["w2:p9"] = lambda *a: plain_read(text)
        with mock.patch.object(hao.time, "sleep", return_value=None):
            rc, out, err = self.run_world(
                world, ["wait", "w2:p9", "--token", token, "--timeout", "2",
                        "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_OUTPUT_LEAK")
        self.assertNotIn(self.secret, out + err)
        self.assertNotIn("BASE", out + err)
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "running")


class TestProtectedTokenAndManagement(BoundaryCase):
    def dispatched(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={"w2:p3": 112})
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p3", "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        world.reset_calls()
        return world, data["token"], data["shortid"]

    def test_low_side_token_wait_result_done_denied_before_read(self):
        world, token, sid = self.dispatched()
        secret_file = os.path.join(self.tmp.name, "secret.txt")
        with open(secret_file, "w", encoding="utf-8") as fh:
            fh.write("FILE-SECRET-BODY")
        cases = [
            ["wait", "w2:p3", "--token", token, "--timeout", "1",
             "--no-agent", "--accept-unknown", "--json"],
            ["wait", "w2:p3", "--token", token, "--as-human", "--json"],
            ["result", sid, "--file", secret_file, "--allow-any-path",
             "--json"],
            ["done", token, "--summary", "RAW-SUMMARY-LEAK", "--json"],
            ["done", token, "--final", "--json"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": "w1:p2"})
                self.assertEqual(rc, 11, (argv, out, err))
                payload = (self.policy_done(out, err) if argv[0] == "done"
                           else self.policy(out))
                self.assertEqual(payload["error_code"], "E_ROUTE_DENIED")
                self.assertNotIn("RAW-SUMMARY-LEAK", out + err)
                self.assertNotIn("FILE-SECRET-BODY", out + err)
                self.assertEqual(world.read_calls(), [])
                self.assertEqual(world.prompt_calls(), [])
                rec = self.led.get(sid)
                self.assertIsNotNone(rec)
                self.assertEqual(rec["status"], "running")
                self.assertNotIn("summary", rec)

    def test_standalone_wait_as_human_denied(self):
        world, token, sid = self.dispatched()
        rc, out, err = self.run_world(
            world,
            ["wait", "w2:p3", "--token", token, "--as-human", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.read_calls(), [])
        self.assertEqual(world.prompt_calls(), [])

    def test_ask_wake_denied_for_trusted_boundary(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={"w2:p3": 112})
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p3", "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/demo-batch-07",
             "--wake", "w1:p1", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])

    def test_cmd_done_injected_old_wake_blocks_send(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={"w2:p3": 112})
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p3", "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://local-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        token = json.loads(out)["token"]
        sid = json.loads(out)["shortid"]
        rec = self.led.get(sid)
        rec["wake"] = "w1:p2"
        with open(os.path.join(self.state, sid + ".json"), "w",
                  encoding="utf-8") as fh:
            json.dump(rec, fh)
        world.reset_calls()
        rc, out, err = self.run_world(
            world,
            ["done", token, "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        self.assertEqual(world.prompt_calls(), [])
        self.assertIn("HAO_DONE " + token, out)

    def test_low_side_management_commands_denied(self):
        world, token, sid = self.dispatched()
        cases = [
            ["cancel", sid, "--json"],
            ["abort", sid, "--interrupt", "--json"],
            ["stop", "w2:p3", "--json"],
            ["clean", "--all", "--json"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": "w1:p2"})
                self.assertEqual(rc, 11, (argv, out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertFalse(any(
                    c[1][:2] in (("agent", "send-keys"), ("agent", "prompt"))
                    for c in world.calls))
                rec = self.led.get(sid)
                self.assertIsNotNone(rec)
                self.assertEqual(rec["status"], "running")

    def test_coordinator_clean_keeps_protected_record(self):
        world, token, sid = self.dispatched()
        rc, out, err = self.run_world(
            world, ["clean", "--all", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "running")
        self.assertEqual(json.loads(out)["kept_protected"], 1)

    def test_low_side_implicit_done_with_protected_session_denied(self):
        world, token, sid = self.dispatched()
        rc, out, err = self.run_world(
            world, ["done", "--json"], env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 11)
        payload = self.policy_done(out, err)
        self.assertEqual(payload["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.led.get(sid)["status"], "running")

    def test_old_ordinary_record_cannot_access_trusted_target(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p2", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p2", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"},
            ])
        sid = "aaaaaaaaaaaa"
        token = "hao-" + sid + "bbbb"
        self.led.write_running(sid, token=token, target="w2:p3")
        for argv in (
                ["wait", "w2:p3", "--token", token, "--timeout", "1",
                 "--json"],
                ["result", sid, "--json"],
                ["done", token, "--json"]):
            with self.subTest(argv=argv):
                rc, out, err = self.run_world(
                    world, argv, env={"HERDR_PANE_ID": "w1:p2"})
                self.assertEqual(rc, 11)
                payload = (self.policy_done(out, err)
                           if argv[0] == "done" else self.policy(out))
                self.assertEqual(payload["error_code"], "E_ROUTE_DENIED")
                self.assertEqual(world.read_calls(), [])
                self.assertEqual(world.prompt_calls(), [])

    def test_low_side_status_hides_protected_details(self):
        world, token, sid = self.dispatched()
        # inject a running ordinary task as well on the same trusted pane
        rc, out, err = self.run_world(
            world, ["status", "w2:p3", "--json"],
            env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["tasks"], {"running": [], "done": 0,
                                         "cancelled": 0})
        self.assertNotIn("next", data)
        self.assertEqual(data["processes"], {"count": 0, "items": []})
        self.assertEqual(data["waiters"], [])
        self.assertNotIn(sid, out)
        self.assertNotIn(self.state, out)
        rc2, out2, err2 = self.run_world(
            world, ["list", "w2", "--status", "--json"],
            env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc2, 0, err2)
        self.assertNotIn(sid, out2)
        self.assertNotIn(self.state, out2)


class TestRemoteFrame(BoundaryCase):
    def setup_world(self, width=112):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
            ],
            remote_panes=[
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            remote_agents=[
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={("lab", "w2:p3"): width},
        )
        return world

    def dispatch(self, world, token_hex="9a4f2c18b301abcd"):
        with mock.patch.object(hao.os, "urandom",
                               return_value=bytes.fromhex(token_hex)):
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--machine", "lab",
                 "--classification", "sensitive",
                 "--intent", "inspect_failure",
                 "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        return data["token"], data["shortid"]

    def read_reply(self, world, token_hex, body="alpha\nbeta\ngamma",
                   **kw):
        sid = token_hex[:12]
        text = frame_text(sid, token_hex, body=body, **kw)
        world.read_fn = lambda w, m, p, lines, source: plain_read(text)
        return text

    def wait(self, world, token, extra=None):
        argv = ["wait", "raven", "--machine", "lab", "--token", token,
                "--timeout", "2", "--json"]
        if extra:
            argv += extra
        return self.run_world(world, argv, env={"HERDR_PANE_ID": "w1:p1"})

    def assert_bad_frame(self, world, rc, out, err, code="E_REMOTE_FRAME",
                         forbidden=("alpha", "beta", "gamma")):
        self.assertEqual(rc, 11, (out, err))
        payload = self.policy(out)
        self.assertEqual(payload["error_code"], code)
        self.assertFalse(payload["ok"])
        self.assertNotIn("tail", payload)
        self.assertNotIn("last_line", payload)
        for needle in forbidden:
            self.assertNotIn(needle, out + err)
        self.assertEqual(len(world.prompt_calls()), 1)

    def test_plain_text_pane_read_accepts_frame(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        text = frame_text(sid, "9a4f2c18b301abcd") + "\n"
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.wait(world, token)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["tail"], "alpha\nbeta\ngamma")

    def test_padded_tui_pane_read_accepted(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        body = "No source access."
        raw = frame_text(sid, "9a4f2c18b301abcd", body=body)
        padded = []
        for line in raw.split("\n"):
            left = " " + line
            fill = 120 - len(left) - 1
            self.assertGreaterEqual(fill, 0, line)
            padded.append(left + " " * fill + "│")
        world.read_fn = lambda w, m, p, l, s: plain_read("\n".join(padded))
        rc, out, err = self.wait(world, token)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["tail"], body)

    def test_success_vector_and_audit_no_digest(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        self.assertEqual(token, "hao-9a4f2c18b301abcd")
        self.read_reply(world, "9a4f2c18b301abcd")
        rc, out, err = self.wait(world, token)
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["tail"], "alpha\nbeta\ngamma")
        self.assertEqual(data["last_line"], "gamma")
        reads = [c[1] for c in world.read_calls()]
        self.assertEqual(len(reads), 1)
        self.assertIn("--source", reads[0])
        self.assertIn("recent-unwrapped", reads[0])
        self.assertIn("--lines", reads[0])
        self.assertEqual(reads[0][reads[0].index("--lines") + 1], "200")
        self.assertIsNone(self.led.get(sid))
        with open(os.path.join(self.control_dir(), "boundary-audit.jsonl"),
                  encoding="utf-8") as fh:
            raw_audit = fh.read()
        for needle in ("f659b546", "alpha", "beta", "gamma",
                       "9a4f2c18b301", "\"lines\"", "\"bytes\""):
            self.assertNotIn(needle, raw_audit)

    def test_truncated_200_expands_once_to_400(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        text = frame_text(sid, "9a4f2c18b301abcd")
        calls = []

        def read_fn(w, machine, pane, lines, source):
            calls.append(lines)
            if lines == 200:
                return plain_read("\n".join(["pad"] * 200))
            return plain_read(text)
        world.read_fn = read_fn
        rc, out, err = self.wait(world, token)
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls, [200, 400])
        self.assertEqual(json.loads(out)["tail"], "alpha\nbeta\ngamma")

    def test_truncated_at_400_rejected(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        calls = []

        def read_fn(w, machine, pane, lines, source):
            calls.append(lines)
            return plain_read("\n".join(["pad"] * lines))
        world.read_fn = read_fn
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err)
        self.assertEqual(calls, [200, 400])
        self.assertIsNotNone(self.led.get(sid))

    def test_expansion_rechecks_width_and_target(self):
        for case in ("width", "label"):
            with self.subTest(case=case):
                world = self.setup_world()
                token, sid = self.dispatch(world)
                if case == "width":
                    world.widths[("lab", "w2:p3")] = [112, 38]

                def read_fn(w, machine, pane, lines, source, _case=case):
                    if _case == "label" and lines == 200:
                        w.pane(pane, machine)["label"] = (
                            "hao-raven-analyst")
                    return plain_read("\n".join(["pad"] * 200))
                world.read_fn = read_fn
                rc, out, err = self.wait(world, token)
                code = ("E_CHANNEL_DENIED" if case == "width"
                        else "E_TRUST_BINDING")
                self.assert_bad_frame(world, rc, out, err, code=code)
                self.assertEqual(
                    [c[1][c[1].index("--lines") + 1]
                     for c in world.read_calls()],
                    ["200"])

    def test_pane_read_empty_or_error_json_rejected(self):
        variants = {
            "empty": "",
            "whitespace_only": " \n\t",
            "error_json": '{"error":{"code":"internal"}}',
            "error_json_leading_ws": ' \n {"error":"boom"}',
        }
        for name, text in variants.items():
            with self.subTest(name=name):
                world = self.setup_world()
                token, sid = self.dispatch(world)
                world.read_fn = lambda w, m, p, l, s, _t=text: plain_read(_t)
                rc, out, err = self.wait(world, token)
                self.assert_bad_frame(
                    world, rc, out, err,
                    forbidden=("alpha", "beta", "gamma", "internal",
                               "boom"))
                self.assertIsNotNone(self.led.get(sid))

    def test_pane_get_coordinate_mismatch_binding_error(self):
        for case in ("missing_workspace", "pane_id_mismatch",
                     "workspace_mismatch", "not_json"):
            with self.subTest(case=case):
                world = self.setup_world()
                token, sid = self.dispatch(world)
                self.read_reply(world, "9a4f2c18b301abcd")
                base = dict(world.pane("w2:p3", "lab"))
                base.setdefault("workspace_id", world.ws)
                orig = world.fake

                def fake(args, machine=None, _case=case, _base=base,
                         _orig=orig):
                    if args[:2] == ["pane", "get"] and machine == "lab":
                        pane_obj = dict(_base)
                        if _case == "missing_workspace":
                            pane_obj.pop("workspace_id", None)
                        elif _case == "pane_id_mismatch":
                            pane_obj["pane_id"] = "w2:p9"
                        elif _case == "workspace_mismatch":
                            pane_obj["workspace_id"] = "w9"
                        elif _case == "not_json":
                            return 0, "NOT-JSON", ""
                        return 0, json.dumps(
                            {"result": {"pane": pane_obj}}), ""
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.wait(world, token)
                self.assert_bad_frame(
                    world, rc, out, err, code="E_TRUST_BINDING",
                    forbidden=("alpha", "beta", "gamma", "NOT-JSON"))
                self.assertEqual(world.read_calls(), [])
                self.assertIsNotNone(self.led.get(sid))

    def test_true_red_a_missing_middle_line(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        text = frame_text(sid, "9a4f2c18b301abcd",
                          body="alpha\ngamma",
                          header_lines=3, header_bytes=16,
                          header_crc="f659b546")
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err)
        self.assertIsNotNone(self.led.get(sid))
        self.assertEqual(self.led.get(sid)["status"], "running")
        self.assertEqual(
            [c[1][c[1].index("--lines") + 1]
             for c in world.read_calls()],
            ["200"])

    def test_true_red_b_same_length_content_change(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        text = frame_text(sid, "9a4f2c18b301abcd",
                          body="alpha\nbetx\ngamma",
                          header_lines=3, header_bytes=16,
                          header_crc="f659b546")
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err,
                              forbidden=("alpha", "betx", "gamma"))

    def test_replay_c_width_wide_narrow_wide(self):
        world = self.setup_world(width=112)
        token, sid = self.dispatch(world)
        world.widths[("lab", "w2:p3")] = 38
        world.agent_status_sequence[("lab", "w2:p3")] = ["working", "idle"]
        orig_fake = world.fake

        def fake(args, machine=None):
            if args[:2] == ["agent", "get"] and machine == "lab":
                res = orig_fake(args, machine)
                if len(world.agent_status_sequence.get(("lab", "w2:p3"), [])) == 1:
                    world.widths[("lab", "w2:p3")] = 112
                return res
            return orig_fake(args, machine)
        world.fake = fake
        text = frame_text(sid, "9a4f2c18b301abcd")
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        with mock.patch.object(hao.time, "sleep", return_value=None):
            rc, out, err = self.wait(world, token)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["tail"], "alpha\nbeta\ngamma")

    def test_width_drop_at_receipt_rejected(self):
        world = self.setup_world(width=112)
        token, sid = self.dispatch(world)
        world.widths[("lab", "w2:p3")] = 38
        text = frame_text(sid, "9a4f2c18b301abcd")
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err,
                              code="E_CHANNEL_DENIED")

    def test_replay_d_echo_and_output_indistinguishable(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        prompt = world.prompt_calls()[0][1][2]
        # echo contains the integrity instruction placeholders and a
        # sentinel-like line, but no concrete valid frame.
        text = (prompt + "\nHAO_DONE hao-9a4f2c18b301abcd")
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err)

    def test_prompt_example_pseudo_frame_not_accepted(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        # only placeholder examples after the echo, no concrete frame
        text = "\n".join([
            f"[TASK {sid}]", "--- TASK START ---", "x",
            "--- TASK END ---",
            f"<<<HAO-B {sid} <lines> <bytes> <crc32hex8>>>",
            "alpha", "beta", "gamma",
            f"<<<HAO-E {sid}>>>",
            "HAO_DONE hao-9a4f2c18b301abcd",
        ])
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err)

    def test_bad_frame_flavors_reject_without_echo(self):
        variants = {
            "dialog_cover": lambda w, m, p, l, s, sid: (
                "approval dialog covers screen"),
            "missing_header": lambda w, m, p, l, s, sid: "\n".join([
                f"[TASK {sid}]", "--- TASK END ---",
                "alpha", "<<<HAO-E " + sid + ">>>",
                "HAO_DONE hao-9a4f2c18b301abcd"]),
            "multi_frame": lambda w, m, p, l, s, sid: (
                frame_text(sid, "9a4f2c18b301abcd") + "\n" +
                frame_text(sid, "9a4f2c18b301abcd", prefix_echo=False)),
            "wrong_sid": lambda w, m, p, l, s, sid: frame_text(
                "000000000000", "9a4f2c18b301abcd"),
        }
        for name, build in variants.items():
            with self.subTest(name=name):
                world = self.setup_world()
                token, sid = self.dispatch(world)
                world.read_fn = lambda w, m, p, l, s, _b=build, _sid=sid: \
                    plain_read(_b(w, m, p, l, s, sid))
                rc, out, err = self.wait(world, token)
                forbidden = ["alpha", "beta", "gamma",
                             "approval dialog covers screen"]
                self.assert_bad_frame(world, rc, out, err, forbidden=forbidden)
                self.assertIsNotNone(self.led.get(sid))

    def test_root_secret_in_frame_body_blocks(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        secret = "sk-" + "c" * 24
        body = "alpha\n" + secret + "\ngamma"
        text = frame_text(sid, "9a4f2c18b301abcd", body=body)
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err, code="E_OUTPUT_LEAK",
                              forbidden=("alpha", secret, "gamma"))
        self.assertIsNotNone(self.led.get(sid))

    def test_tag_revoked_or_unadopted_at_receipt_binding_error(self):
        for mutation in ("revoked", "unadopted"):
            with self.subTest(mutation=mutation):
                world = self.setup_world()
                token, sid = self.dispatch(world)
                text = frame_text(sid, "9a4f2c18b301abcd")
                world.read_fn = lambda w, m, p, l, s: plain_read(text)
                if mutation == "revoked":
                    world.pane("w2:p3", "lab")["label"] = \
                        "hao-raven-analyst"
                else:
                    world.agent("w2:p3", "lab")["name"] = "alder"
                rc, out, err = self.wait(world, token)
                self.assert_bad_frame(world, rc, out, err,
                                      code="E_TRUST_BINDING")
                self.assertEqual(world.read_calls(), [])

    def _mutate_rec(self, sid, **fields):
        path = os.path.join(self.state, sid + ".json")
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
        rec.update(fields)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)

    def test_second_coordinator_seat_cannot_claim(self):
        world = self.setup_world()
        world.panes[None].append(
            {"pane_id": "w1:p2",
             "label": "hao-alder-techlead-#trusted",
             "agent": "agent", "cwd": "repo"})
        world.agents[None].append(
            {"pane_id": "w1:p2", "name": "alder", "agent_status": "idle"})
        token, sid = self.dispatch(world)
        self.read_reply(world, "9a4f2c18b301abcd")
        rc, out, err = self.run_world(
            world,
            ["wait", "raven", "--machine", "lab", "--token", token,
             "--timeout", "2", "--json"],
            env={"HERDR_PANE_ID": "w1:p2"})
        self.assert_bad_frame(world, rc, out, err, code="E_ROUTE_DENIED")
        self.assertEqual(world.read_calls(), [])

    def test_caller_or_target_marker_removed_during_wait_rejected(self):
        for mutation in ("caller", "target"):
            with self.subTest(mutation=mutation):
                world = self.setup_world()
                token, sid = self.dispatch(world)
                text = frame_text(sid, "9a4f2c18b301abcd")
                world.read_fn = lambda w, m, p, l, s: plain_read(text)
                world.agent_status_sequence[("lab", "w2:p3")] = [
                    "working", "idle"]

                def sleep_side_effect(_s):
                    if mutation == "caller":
                        world.pane("w1:p1")["label"] = "hao-cedar-techlead"
                    else:
                        world.pane("w2:p3", "lab")["label"] = (
                            "hao-raven-analyst")

                with mock.patch.object(hao.time, "sleep",
                                       side_effect=sleep_side_effect):
                    rc, out, err = self.wait(world, token)
                want = ("E_ROUTE_DENIED" if mutation == "caller"
                        else "E_TRUST_BINDING")
                self.assert_bad_frame(world, rc, out, err, code=want)
                self.assertEqual(world.read_calls(), [])
                self.assertEqual(self.led.get(sid)["status"], "running")

    def test_expired_protected_task_rejected_before_read(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        self.read_reply(world, "9a4f2c18b301abcd")
        self._mutate_rec(sid, expires_at=time.time() - 1)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err, code="E_ROUTE_DENIED")
        self.assertEqual(world.read_calls(), [])

    def test_target_missing_agent_name_rejected(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        self.read_reply(world, "9a4f2c18b301abcd")
        world.agent("w2:p3", "lab").pop("name", None)
        rc, out, err = self.wait(world, token)
        self.assert_bad_frame(world, rc, out, err, code="E_TRUST_BINDING")
        self.assertEqual(world.read_calls(), [])

    def test_blocked_or_unknown_target_never_delivers_candidate(self):
        for status, want_rc in (("blocked", 5), ("unknown", 9)):
            with self.subTest(status=status):
                world = self.setup_world()
                token, sid = self.dispatch(world)
                # A valid-looking frame is already on the screen, but the
                # target is not settled; it must not be delivered.
                self.read_reply(world, "9a4f2c18b301abcd")
                world.agent_status_sequence[("lab", "w2:p3")] = [status]
                rc, out, err = self.wait(world, token)
                self.assertEqual(rc, want_rc, (out, err))
                for needle in ("alpha", "beta", "gamma"):
                    self.assertNotIn(needle, out + err)
                self.assertEqual(world.read_calls(), [])
                self.assertEqual(self.led.get(sid)["status"], "running")

    def test_concurrent_dispatch_rejects_implicit_supersede(self):
        world = self.setup_world()
        token, sid = self.dispatch(world)
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--machine", "lab",
             "--classification", "sensitive",
             "--intent", "analyze_duplicate_writes",
             "--ref", "ref://lab-readonly/demo-batch-08", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(len(world.prompt_calls()), 1)
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "running")
        self.assertNotIn("superseded_by", rec)
        self.assertEqual(len(self.audit_records()), 2)

    def test_same_workspace_pane_id_local_vs_remote_not_confused(self):
        world = self.setup_world()
        world.panes[None].append(
            {"pane_id": "w2:p3", "label": "hao-alder-developer",
             "agent": "agent", "cwd": "repo"})
        world.agents[None].append(
            {"pane_id": "w2:p3", "name": "alder", "agent_status": "idle"})
        token, sid = self.dispatch(world)
        prompts = world.prompt_calls()
        self.assertEqual(prompts[-1][0], "lab")
        self.assertEqual(prompts[-1][1], "w2:p3")
        self.read_reply(world, "9a4f2c18b301abcd")
        rc, out, err = self.wait(world, token)
        self.assertEqual(rc, 0, err)
        self.assertTrue(all(
            c[0] == "lab" for c in world.read_calls()[1:]))


class TestReviewRegressions(BoundaryCase):
    def remote_world(self, width=112):
        return World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"},
            ],
            remote_panes=[
                {"pane_id": "w2:p3",
                 "label": "hao-raven-analyst-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            remote_agents=[
                {"pane_id": "w2:p3", "name": "raven",
                 "agent_status": "idle"},
            ],
            widths={("lab", "w2:p3"): width},
        )

    def dispatch_raven(self, world):
        rc, out, err = self.run_world(
            world,
            ["ask", "raven", "--machine", "lab",
             "--classification", "sensitive",
             "--intent", "inspect_failure",
             "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        return data["token"], data["shortid"]

    def wait_raven(self, world, token):
        return self.run_world(
            world,
            ["wait", "raven", "--machine", "lab", "--token", token,
             "--timeout", "2", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})

    def test_repeat_claim_on_trusted_target_rejected_before_read(self):
        for revoked in (False, True):
            with self.subTest(revoked=revoked):
                world = self.remote_world()
                token, sid = self.dispatch_raven(world)
                token_hex = token[4:]
                body = "alpha\nbeta\ngamma"
                text = frame_text(sid, token_hex, body=body)
                world.read_fn = lambda w, m, p, l, s: plain_read(text)
                rc, out, err = self.wait_raven(world, token)
                self.assertEqual(rc, 0, err)
                self.assertEqual(json.loads(out)["tail"], body)
                self.assertIsNone(self.led.get(sid))
                if revoked:
                    world.pane("w1:p1")["label"] = "hao-cedar-techlead"
                world.reset_calls()
                rc, out, err = self.wait_raven(world, token)
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.read_calls(), [])
                self.assertEqual(world.calls_for(["pane", "wait-output"]),
                                 [])
                self.assertEqual(world.calls_for(["agent", "wait"]), [])
                for line in body.splitlines():
                    self.assertNotIn(line, out + err)
        with self.subTest(case="human_terminal_no_record"):
            world = self.remote_world()
            rc, out, err = self.run_world(
                world,
                ["wait", "w2:p3", "--machine", "lab",
                 "--token", "hao-" + "a" * 16, "--timeout", "1",
                 "--json"],
                env={"HERDR_PANE_ID": None})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_ROUTE_DENIED")
            self.assertEqual(world.read_calls(), [])
        with self.subTest(case="boundary_malformed_pane_get"):
            world = self.remote_world()
            orig = world.fake

            def fake(args, machine=None, _orig=orig):
                if args[:2] == ["pane", "get"] and machine == "lab":
                    return 0, json.dumps(
                        {"result": {"pane": {"pane_id": "w2:p3"}}}), ""
                return _orig(args, machine)
            world.fake = fake
            rc, out, err = self.run_world(
                world,
                ["wait", "w2:p3", "--machine", "lab",
                 "--token", "hao-" + "b" * 16, "--timeout", "1",
                 "--json"],
                env={"HERDR_PANE_ID": None})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_TRUST_BINDING")
            self.assertEqual(world.read_calls(), [])

    def test_protected_reply_skips_result_file_fallback(self):
        world = self.remote_world()
        token, sid = self.dispatch_raven(world)
        token_hex = token[4:]
        body = "alpha\nbeta\ngamma"
        text = frame_text(sid, token_hex, body=body)
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        sid_dir = os.path.join(self.state, sid)
        os.makedirs(sid_dir, mode=0o700, exist_ok=True)
        result_path = os.path.join(sid_dir, "result.md")
        with open(result_path, "w", encoding="utf-8") as fh:
            fh.write("FILE-REPLACEMENT-BODY")
        rc, out, err = self.wait_raven(world, token)
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["tail"], body)
        self.assertEqual(data["last_line"], "gamma")
        self.assertEqual(data["via"], "frame")
        self.assertNotIn("FILE-REPLACEMENT-BODY", out + err)
        self.assertNotIn("result_path", data)
        self.assertNotIn("result_consumed", data)
        self.assertIsNone(self.led.get(sid))
        self.assertFalse(os.path.exists(sid_dir))

    def test_wake_rechecks_live_recipient_trust_and_keeps_done(self):
        for wake in ("w1:p1", "birch"):
            with self.subTest(wake=wake, case="upgraded_during_task"):
                world = World(seed_fixture=True, 
                    local_panes=[
                        {"pane_id": "w1:p1",
                         "label": "hao-birch-developer",
                         "agent": "agent", "cwd": "repo"},
                        {"pane_id": "w1:p2",
                         "label": "hao-rowan-developer",
                         "agent": "agent", "cwd": "repo"},
                    ],
                    local_agents=[
                        {"pane_id": "w1:p1", "name": "birch",
                         "agent_status": "idle"},
                        {"pane_id": "w1:p2", "name": "rowan",
                         "agent_status": "idle"},
                    ])
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w1:p2", "ordinary request",
                     "--wake", wake, "--json"],
                    env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                token, sid = data["token"], data["shortid"]
                world.pane("w1:p1")["label"] = (
                    "hao-birch-developer-#trusted")
                world.reset_calls()
                rc, out, err = self.run_world(
                    world,
                    ["done", token, "--summary", "ordinary done",
                     "--json"],
                    env={"HERDR_PANE_ID": "w1:p2"})
                self.assertEqual(rc, 11, (out, err))
                payload = self.policy_done(out, err)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error_code"], "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])
                rec = self.led.get(sid)
                self.assertIsNotNone(rec)
                self.assertEqual(rec["status"], "done")
                self.assertEqual(rec["summary"], "ordinary done")
                self.assertIn("HAO_DONE " + token, out)
        with self.subTest(case="ask_rejects_trusted_wake"):
            world = World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p2",
                     "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w2:p3",
                     "label": "hao-rowan-developer",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p2", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w2:p3", "name": "rowan",
                     "agent_status": "idle"},
                ])
            records_before = len(self.all_records())
            rc, out, err = self.run_world(
                world,
                ["ask", "w2:p3", "ordinary request",
                 "--wake", "w1:p1", "--json"],
                env={"HERDR_PANE_ID": "w1:p2"})
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_ROUTE_DENIED")
            self.assertEqual(world.prompt_calls(), [])
            self.assertEqual(len(self.all_records()), records_before)
        with self.subTest(case="ordinary_wake_still_sent"):
            world = World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1",
                     "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p2",
                     "label": "hao-rowan-developer",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p2", "name": "rowan",
                     "agent_status": "idle"},
                ])
            rc, out, err = self.run_world(
                world,
                ["ask", "w1:p2", "ordinary request",
                 "--wake", "w1:p1", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip())
            world.reset_calls()
            rc, out, err = self.run_world(
                world,
                ["done", data["token"], "--summary", "ordinary done",
                 "--json"],
                env={"HERDR_PANE_ID": "w1:p2"})
            self.assertEqual(rc, 0, (out, err))
            calls = world.prompt_calls()
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], "w1:p1")
            self.assertIn("[HAO_WAKE]", calls[0][2])

    def test_low_side_ordinary_request_to_coordinator_completes_twice(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p5",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p5", "name": "cedar",
                 "agent_status": "idle"},
            ])
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "first request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        token, sid = data["token"], data["shortid"]
        self.assertNotIn("next", data)
        self.assertEqual(data["delivery"], "one_way")
        self.assertEqual(data["mode"], "one_way")
        prompt = world.prompt_calls()[-1][2]
        self.assertNotIn("--summary", prompt)
        self.assertIn(f"done --token {sid}", prompt)
        rc, out, err = self.run_world(
            world,
            ["wait", "w2:p5", "--token", token,
             "--timeout", "1", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.read_calls(), [])
        rc, out, err = self.run_world(
            world,
            ["done", token, "--summary", "leak", "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy_done(out, err)["error_code"],
                         "E_ROUTE_DENIED")
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "running")
        self.assertNotIn("summary", rec)
        rc, out, err = self.run_world(
            world, ["done", token, "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 0, (out, err))
        self.assertIsNone(self.led.get(sid))
        self.assertEqual(self.all_records(), [])
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "second request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        data2 = json.loads(out.strip())
        self.assertEqual(data2["delivery"], "one_way")
        prompt2 = world.prompt_calls()[-1][2]
        self.assertNotIn("--summary", prompt2)
        self.assertIn(f"done --token {data2['shortid']}", prompt2)
        rc, out, err = self.run_world(
            world, ["done", "--token", data2["token"], "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.all_records(), [])
        self.assertEqual(len(world.prompt_calls()), 2)

    def test_wait_unreadable_ledger_live_check_failure_rejects_before_read(self):
        if os.geteuid() == 0:
            self.skipTest("chmod 000 is not enforced for root")
        body = "PROTECTED-BODY-MUST-NOT-LEAK"

        def make_world(case):
            world = World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w2:p5",
                     "label": "hao-rowan-developer",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w2:p5", "name": "rowan",
                     "agent_status": "idle"}])
            orig = world.fake
            world.read_fn = lambda w, m, p, l, s: (
                "answer line\nHAO_DONE " + token)

            def fake(args, machine=None, _orig=orig, _case=case):
                if args[:2] == ["pane", "get"]:
                    if _case == "transport":
                        return 1, "", "herdr connection failed"
                    if _case == "malformed":
                        return 0, "not-json", ""
                    if _case == "empty_json":
                        return 0, "{}", ""
                    if _case == "revision_only":
                        return 0, json.dumps({"result": {"pane": {
                            "revision": 100}}}), ""
                    return 0, json.dumps({"result": {"pane": {
                        "pane_id": "w2:p5"}}}), ""
                if args[:2] == ["pane", "read"]:
                    return 0, body, ""
                return _orig(args, machine)
            world.fake = fake
            return world

        def assert_rejected(world, out, err, code):
            self.assertEqual(self.policy(out)["error_code"], code)
            self.assertEqual(world.read_calls(), [])
            self.assertEqual(world.calls_for(["pane", "wait-output"]), [])
            self.assertEqual(world.calls_for(["agent", "wait"]), [])
            self.assertNotIn(body, out + err)

        cases = ("transport", "malformed", "empty_json", "no_label",
                 "revision_only")
        # 1) Config active: the unreadable directory stays a strict boundary
        # session and the live pane check rejects before any read.
        for case in cases:
            with self.subTest(session="config_unreadable_dir", case=case):
                state = os.path.join(
                    tempfile.mkdtemp(dir=self.tmp.name), "tasks")
                os.makedirs(state, mode=0o700)
                os.chmod(state, 0)
                try:
                    token = "hao-" + "a" * 16
                    world = make_world(case)
                    rc, out, err = self.run_world(
                        world,
                        ["wait", "w2:p5", "--token", token,
                         "--timeout", "1", "--json"],
                        env={"HAO_STATE_DIR": state,
                             "HAO_EGRESS_CONFIG": self.conf_path,
                             "HERDR_PANE_ID": None})
                    self.assertEqual(rc, 11, (out, err))
                    assert_rejected(world, out, err, "E_TRUST_BINDING")
                finally:
                    os.chmod(state, 0o700)
        # 2) No config: an unreadable or corrupt task record activates the
        # strict branch even though a mere unreadable directory does not.
        for broken in ("corrupt", "unreadable"):
            with self.subTest(session="bad_record", broken=broken):
                state = os.path.join(
                    tempfile.mkdtemp(dir=self.tmp.name), "tasks")
                os.makedirs(state, mode=0o700)
                bad = os.path.join(state, "aaaaaaaaaaaa.json")
                with open(bad, "w", encoding="utf-8") as fh:
                    fh.write("not json" if broken == "corrupt" else "{}")
                if broken == "unreadable":
                    os.chmod(bad, 0)
                try:
                    token = "hao-" + "a" * 16
                    world = make_world("revision_only")
                    rc, out, err = self.run_world(
                        world,
                        ["wait", "w2:p5", "--token", token,
                         "--timeout", "1", "--json"],
                        env={"HAO_STATE_DIR": state,
                             "HAO_EGRESS_CONFIG": None,
                             "HERDR_PANE_ID": None})
                    self.assertEqual(rc, 11, (out, err))
                    assert_rejected(world, out, err, "E_TRUST_BINDING")
                finally:
                    if broken == "unreadable":
                        os.chmod(bad, 0o600)
        # 3) No config, unreadable directory, but the target is really
        # trusted: reject as a trusted target without reading the screen.
        with self.subTest(session="unreadable_dir_trusted_target"):
            state = os.path.join(
                tempfile.mkdtemp(dir=self.tmp.name), "tasks")
            os.makedirs(state, mode=0o700)
            os.chmod(state, 0)
            try:
                token = "hao-" + "a" * 16
                world = World(seed_fixture=True, 
                    local_panes=[
                        {"pane_id": "w2:p5",
                         "label": "hao-raven-analyst-#trusted",
                         "agent": "agent", "cwd": "repo"}],
                    local_agents=[
                        {"pane_id": "w2:p5", "name": "raven",
                         "agent_status": "idle"}])
                world.read_fn = lambda w, m, p, l, s: body
                rc, out, err = self.run_world(
                    world,
                    ["wait", "w2:p5", "--token", token,
                     "--timeout", "1", "--json"],
                    env={"HAO_STATE_DIR": state,
                         "HAO_EGRESS_CONFIG": None,
                         "HERDR_PANE_ID": None})
                self.assertEqual(rc, 11, (out, err))
                assert_rejected(world, out, err, "E_ROUTE_DENIED")
            finally:
                os.chmod(state, 0o700)
        # 4) A listable directory carrying boundary state files is still a
        # boundary session.
        for marker in (".boundary-egress", "boundary-audit.jsonl"):
            with self.subTest(session="boundary_marker", marker=marker):
                state = os.path.join(
                    tempfile.mkdtemp(dir=self.tmp.name), "tasks")
                os.makedirs(state, mode=0o700)
                root = tempfile.mkdtemp(dir=self.tmp.name)
                os.chmod(root, 0o700)
                domain = os.path.join(root, "local")
                os.makedirs(domain, mode=0o700)
                os.chmod(domain, 0o700)
                marker_path = os.path.join(domain, marker)
                with open(marker_path, "w", encoding="utf-8") as fh:
                    fh.write("{}")
                os.chmod(marker_path, 0o600)
                token = "hao-" + "a" * 16
                world = make_world("revision_only")
                rc, out, err = self.run_world(
                    world,
                    ["wait", "w2:p5", "--token", token,
                     "--timeout", "1", "--json"],
                    env={"HAO_STATE_DIR": state,
                         "HAO_TRUST_DIR": root,
                         "HAO_EGRESS_CONFIG": None,
                         "HERDR_PANE_ID": None})
                self.assertEqual(rc, 11, (out, err))
                assert_rejected(world, out, err, "E_TRUST_BINDING")

    def test_wait_target_upgrade_during_wait_rejected_before_read(self):
        token = "hao-" + "cc" * 8
        sid = token[4:16]
        self.led.write_running(sid, token=token, target="w1:p2",
                               target_label="hao-rowan-developer",
                               mode="sentinel", prompt="task body")
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p2", "name": "rowan",
                 "agent_status": "idle"}])
        orig = world.fake
        upgraded = {"done": False}
        body = "PROTECTED-BODY-MUST-NOT-LEAK"
        world.read_fn = lambda w, m, p, l, s: body

        def fake(args, machine=None, _orig=orig, _w=world, _up=upgraded):
            res = _orig(args, machine)
            if not _up["done"] and args[:2] == ["agent", "get"]:
                _up["done"] = True
                _w.pane("w1:p2")["label"] = (
                    "hao-rowan-developer-#trusted")
            return res
        world.fake = fake
        rc, out, err = self.run_world(
            world,
            ["wait", "w1:p2", "--token", token, "--timeout", "1",
             "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.read_calls(), [])
        self.assertEqual(world.calls_for(["pane", "wait-output"]), [])
        self.assertEqual(world.calls_for(["agent", "wait"]), [])
        self.assertNotIn(body, out + err)

    def test_wait_file_grace_target_upgrade_returns_policy_not_crash(self):
        token = "hao-" + "ee" * 8
        sid = token[4:16]
        rp = os.path.join(self.state, sid, "result.md")
        self.led.write_running(sid, token=token, target="w1:p2",
                               target_label="hao-rowan-developer",
                               mode="file", result_path=rp,
                               prompt="task body")
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p2", "name": "rowan",
                 "agent_status": "idle"}])
        body = "PROTECTED-BODY-MUST-NOT-LEAK"
        world.read_fn = lambda w, m, p, l, s: (
            body + "\nHAO_DONE " + token)
        orig_confirm = hao._confirm_sentinel

        def confirm_then_upgrade(*args, **kwargs):
            conf = orig_confirm(*args, **kwargs)
            world.pane("w1:p2")["label"] = (
                "hao-rowan-developer-#trusted")
            return conf
        with mock.patch.object(
                hao, "_confirm_sentinel",
                side_effect=confirm_then_upgrade), \
                mock.patch.object(hao, "FILE_GRACE_SECONDS", 0), \
                mock.patch.object(hao.time, "sleep", return_value=None):
            rc, out, err = self.run_world(
                world,
                ["wait", "w1:p2", "--token", token, "--timeout", "2",
                 "--json"],
                env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertNotIn(body, out + err)
        self.assertNotIn("HAO_DONE", out)

    def test_ordinary_completed_wait_zero_transport_calls(self):
        token = "hao-" + "dd" * 8
        sid = token[4:16]
        self.led.write_running(sid, token=token, target="w1:p2",
                               target_label="hao-rowan-developer",
                               mode="sentinel", prompt="task body")
        self.led.write_done(sid, summary="ordinary summary")
        world = World(seed_fixture=True, )
        rc, out, err = self.run_world(
            world,
            ["wait", "w1:p2", "--token", token, "--timeout", "1",
             "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["summary"], "ordinary summary")
        self.assertEqual(world.calls, [])
        self.assertIsNone(self.led.get(sid))

    def test_ask_wake_resolution_errors_propagate_zero_dispatch(self):
        for case in ("name_inventory", "pane_get"):
            with self.subTest(case=case):
                world = World(seed_fixture=True, 
                    local_panes=[
                        {"pane_id": "w1:p1", "label": "hao-birch-developer",
                         "agent": "agent", "cwd": "repo"},
                        {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                         "agent": "agent", "cwd": "repo"},
                    ],
                    local_agents=[
                        {"pane_id": "w1:p1", "name": "birch",
                         "agent_status": "idle"},
                        {"pane_id": "w1:p2", "name": "rowan",
                         "agent_status": "idle"},
                    ])
                orig = world.fake

                def fake(args, machine=None, _orig=orig, _case=case):
                    if (_case == "name_inventory"
                            and args[:2] == ["agent", "list"]):
                        return 1, "", "herdr connection failed"
                    if _case == "pane_get" and args[:2] == ["pane", "get"]:
                        return 1, "", "herdr connection failed"
                    return _orig(args, machine)
                world.fake = fake
                state = os.path.join(
                    tempfile.mkdtemp(dir=self.tmp.name), "tasks")
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w1:p2", "ordinary request",
                     "--wake", "birch" if case == "name_inventory"
                     else "w1:p1", "--json"],
                    env={"HAO_EGRESS_CONFIG": None,
                         "HAO_STATE_DIR": state,
                         "HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 8, (out, err))
                self.assertEqual(world.prompt_calls(), [])
                self.assertFalse(os.path.isdir(state))

    def test_wake_minimal_stub_still_notifies(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "rowan",
                 "agent_status": "idle"},
            ])
        rc, out, err = self.run_world(
            world,
            ["ask", "w1:p2", "ordinary request", "--wake", "w1:p1",
             "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        token = json.loads(out.strip())["token"]
        orig = world.fake

        def fake(args, machine=None, _orig=orig):
            if args[:3] == ["pane", "get", "w1:p1"]:
                return 0, json.dumps(
                    {"result": {"pane": {"pane_id": "w1:p1"}}}), ""
            return _orig(args, machine)
        world.fake = fake
        world.reset_calls()
        rc, out, err = self.run_world(
            world,
            ["done", token, "--summary", "ordinary done", "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 0, (out, err))
        calls = world.prompt_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "w1:p1")
        self.assertIn("[HAO_WAKE]", calls[0][2])
        self.assertIn("HAO_DONE " + token, out)

    def test_wake_transport_failure_keeps_done(self):
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w1:p2", "name": "rowan",
                 "agent_status": "idle"},
            ])
        rc, out, err = self.run_world(
            world,
            ["ask", "w1:p2", "ordinary request", "--wake", "w1:p1",
             "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        token, sid = data["token"], data["shortid"]
        orig = world.fake

        def fake(args, machine=None, _orig=orig):
            if args[:3] == ["pane", "get", "w1:p1"]:
                return 1, "", "herdr connection failed"
            return _orig(args, machine)
        world.fake = fake
        world.reset_calls()
        rc, out, err = self.run_world(
            world,
            ["done", token, "--summary", "ordinary done", "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(world.prompt_calls(), [])
        self.assertIn("HAO_DONE " + token, out)
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "done")
        self.assertEqual(rec["summary"], "ordinary done")
        payload = json.loads(
            [ln for ln in err.strip().splitlines()
             if ln.startswith("{")][-1])
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["exit"], 8)
        self.assertEqual(payload["token"], token)

    def test_wake_broken_lookup_rejected_zero_notify_keeps_done(self):
        for case, response in (
                ("non_json", (0, "not-json", "")),
                ("error_object", (0, json.dumps(
                    {"error": {"code": "pane_not_found"}}), "")),
                ("bad_label_type", (0, json.dumps(
                    {"result": {"pane": {"pane_id": "w1:p1",
                                         "label": 123}}}), "")),
                ("missing_pane", (0, json.dumps(
                    {"result": {}}), ""))):
            with self.subTest(case=case):
                world = World(seed_fixture=True, 
                    local_panes=[
                        {"pane_id": "w1:p1", "label": "hao-birch-developer",
                         "agent": "agent", "cwd": "repo"},
                        {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                         "agent": "agent", "cwd": "repo"},
                    ],
                    local_agents=[
                        {"pane_id": "w1:p1", "name": "birch",
                         "agent_status": "idle"},
                        {"pane_id": "w1:p2", "name": "rowan",
                         "agent_status": "idle"},
                    ])
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w1:p2", "ordinary request",
                     "--wake", "w1:p1", "--json"],
                    env={"HAO_EGRESS_CONFIG": None,
                         "HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                token, sid = data["token"], data["shortid"]
                orig = world.fake

                def fake(args, machine=None, _orig=orig, _resp=response):
                    if args[:3] == ["pane", "get", "w1:p1"]:
                        return _resp
                    return _orig(args, machine)
                world.fake = fake
                world.reset_calls()
                rc, out, err = self.run_world(
                    world,
                    ["done", token, "--summary", "ordinary done",
                     "--json"],
                    env={"HAO_EGRESS_CONFIG": None,
                         "HERDR_PANE_ID": "w1:p2"})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(world.prompt_calls(), [])
                self.assertIn("HAO_DONE " + token, out)
                rec = self.led.get(sid)
                self.assertIsNotNone(rec)
                self.assertEqual(rec["status"], "done")
                self.assertEqual(rec["summary"], "ordinary done")
                payload = self.policy_done(out, err)
                self.assertEqual(payload["error_code"], "E_TRUST_BINDING")

    def test_wake_coordinate_mismatch_rejected_missing_coordinate_notifies(
            self):
        def make_world():
            return World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"},
                    {"pane_id": "w1:p2", "label": "hao-rowan-developer",
                     "agent": "agent", "cwd": "repo"},
                ],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"},
                    {"pane_id": "w1:p2", "name": "rowan",
                     "agent_status": "idle"},
                ])

        for case, pane_obj in (
                ("wrong_pane_id", {"pane_id": "w9:p9",
                                   "label": "hao-birch-developer"}),
                ("bad_pane_id_type", {"pane_id": 7,
                                      "label": "hao-birch-developer"})):
            with self.subTest(case=case):
                world = make_world()
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w1:p2", "ordinary request",
                     "--wake", "w1:p1", "--json"],
                    env={"HAO_EGRESS_CONFIG": None,
                         "HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                token, sid = data["token"], data["shortid"]
                orig = world.fake

                def fake(args, machine=None, _orig=orig, _pane=pane_obj):
                    if args[:3] == ["pane", "get", "w1:p1"]:
                        return 0, json.dumps(
                            {"result": {"pane": _pane}}), ""
                    return _orig(args, machine)
                world.fake = fake
                world.reset_calls()
                rc, out, err = self.run_world(
                    world,
                    ["done", token, "--summary", "ordinary done",
                     "--json"],
                    env={"HAO_EGRESS_CONFIG": None,
                         "HERDR_PANE_ID": "w1:p2"})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(world.prompt_calls(), [])
                self.assertIn("HAO_DONE " + token, out)
                rec = self.led.get(sid)
                self.assertIsNotNone(rec)
                self.assertEqual(rec["status"], "done")
                self.assertEqual(rec["summary"], "ordinary done")
                payload = self.policy_done(out, err)
                self.assertEqual(payload["error_code"], "E_TRUST_BINDING")
        with self.subTest(case="missing_coordinate_still_notifies"):
            world = make_world()
            rc, out, err = self.run_world(
                world,
                ["ask", "w1:p2", "ordinary request",
                 "--wake", "w1:p1", "--json"],
                env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p1"})
            self.assertEqual(rc, 0, (out, err))
            data = json.loads(out.strip())
            token = data["token"]
            orig = world.fake

            def fake(args, machine=None, _orig=orig):
                if args[:3] == ["pane", "get", "w1:p1"]:
                    return 0, json.dumps({"result": {"pane": {
                        "label": "hao-birch-developer"}}}), ""
                return _orig(args, machine)
            world.fake = fake
            world.reset_calls()
            rc, out, err = self.run_world(
                world,
                ["done", token, "--summary", "ordinary done", "--json"],
                env={"HAO_EGRESS_CONFIG": None,
                     "HERDR_PANE_ID": "w1:p2"})
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(len(world.prompt_calls()), 1)
            self.assertIn("[HAO_WAKE]", world.prompt_calls()[0][2])

    def test_machine_display_normalization_sensitive_ask_and_wait(self):
        token_hex = "a1b2c3d4e5f6a7b8"
        world = World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"}],
            local_agents=[
                {"pane_id": "w1:p1", "name": "cedar",
                 "agent_status": "idle"}],
            profiles=[{"id": "lab-id", "label": "display",
                       "enabled": True}],
            widths={("lab-id", "w2:p3"): 112})
        world.panes["lab-id"] = [
            {"pane_id": "w2:p3", "label": "hao-raven-analyst-#trusted",
             "agent": "agent", "cwd": "repo"}]
        world.agents["lab-id"] = [
            {"pane_id": "w2:p3", "name": "raven", "agent_status": "idle"}]
        with mock.patch.object(
                hao.os, "urandom", return_value=bytes.fromhex(token_hex)):
            rc, out, err = self.run_world(
                world,
                ["ask", "raven", "--machine", "display",
                 "--classification", "sensitive",
                 "--intent", "inspect_failure",
                 "--ref", "ref://lab-readonly/demo-batch-07", "--json"],
                env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        token, sid = data["token"], data["shortid"]
        rec = self.led.get(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["machine"], "lab-id")
        self.assertEqual(world.prompt_calls()[0][0], "lab-id")
        self.assertIn("--machine lab-id", data["next"])
        text = frame_text(sid, token_hex)
        world.read_fn = lambda w, m, p, l, s: plain_read(text)
        rc, out, err = self.run_world(
            world,
            ["wait", "raven", "--machine", "display",
             "--token", token, "--timeout", "2", "--json"],
            env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(json.loads(out)["tail"], "alpha\nbeta\ngamma")
        self.assertIsNone(self.led.get(sid))

    def test_protected_historical_alias_claim_releases_seat(self):
        token1_hex = "a1b2" + "c3d4" + "e5f6" + "0718"
        token2_hex = "b2c3" + "d4e5" + "f607" + "1829"
        body = "alpha\nbeta\ngamma"
        for stored, query in (("display", "lab-id"),
                              ("lab-id", "display")):
            with self.subTest(stored=stored, query=query):
                if os.path.isdir(self.state):
                    shutil.rmtree(self.state)
                world = World(seed_fixture=True, 
                    local_panes=[
                        {"pane_id": "w1:p1",
                         "label": "hao-cedar-techlead-#trusted",
                         "agent": "agent", "cwd": "repo"}],
                    local_agents=[
                        {"pane_id": "w1:p1", "name": "cedar",
                         "agent_status": "idle"}],
                    profiles=[
                        {"id": "lab-id", "label": "display",
                         "enabled": True},
                        {"id": "other-id", "label": "other",
                         "enabled": True}],
                    widths={("lab-id", "w2:p3"): 112})
                for machine in ("lab-id", "other-id"):
                    world.panes[machine] = [
                        {"pane_id": "w2:p3",
                         "label": "hao-raven-analyst-#trusted",
                         "agent": "agent", "cwd": "repo"}]
                    world.agents[machine] = [
                        {"pane_id": "w2:p3", "name": "raven",
                         "agent_status": "idle"}]
                with mock.patch.object(
                        hao.os, "urandom",
                        return_value=bytes.fromhex(token1_hex)):
                    rc, out, err = self.run_world(
                        world,
                        ["ask", "raven", "--machine", "lab-id",
                         "--classification", "sensitive",
                         "--intent", "inspect_failure",
                         "--ref", "ref://lab-readonly/demo-batch-07",
                         "--json"],
                        env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                token, sid = data["token"], data["shortid"]
                rec = self.led.get(sid)
                self.assertIsNotNone(rec)
                self.assertEqual(rec["machine"], "lab-id")
                path = os.path.join(self.state, sid + ".json")
                if stored != "lab-id":
                    with open(path, encoding="utf-8") as fh:
                        rec = json.load(fh)
                    rec["machine"] = stored
                    rec.pop("target_machine", None)
                    with open(path, "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
                with open(path, "rb") as fh:
                    before = fh.read()
                world.reset_calls()
                text = frame_text(sid, token1_hex)
                world.read_fn = lambda w, m, p, l, s: plain_read(text)
                rc, out, err = self.run_world(
                    world,
                    ["wait", "raven", "--machine", "other",
                     "--token", token, "--timeout", "2", "--json"],
                    env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.read_calls(), [])
                with open(path, "rb") as fh:
                    self.assertEqual(fh.read(), before)
                self.assertIsNotNone(self.led.get(sid))
                world.reset_calls()
                rc, out, err = self.run_world(
                    world,
                    ["wait", "raven", "--machine", query,
                     "--token", token, "--timeout", "2", "--json"],
                    env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 0, (out, err))
                self.assertEqual(json.loads(out)["tail"], body)
                self.assertIsNone(self.led.get(sid))
                self.assertFalse(os.path.exists(path))
                world.reset_calls()
                world.read_fn = None
                with mock.patch.object(
                        hao.os, "urandom",
                        return_value=bytes.fromhex(token2_hex)):
                    rc, out, err = self.run_world(
                        world,
                        ["ask", "raven", "--machine", query,
                         "--classification", "sensitive",
                         "--intent", "inspect_failure",
                         "--ref", "ref://lab-readonly/demo-batch-07",
                         "--json"],
                        env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 0, (out, err))
                second = json.loads(out.strip())
                rec2 = self.led.get(second["shortid"])
                self.assertIsNotNone(rec2)
                self.assertEqual(rec2["status"], "running")
                self.assertEqual(rec2["machine"], "lab-id")
                self.assertEqual(world.prompt_calls()[0][0], "lab-id")

    def test_sensitive_reservation_occupancy_resolves_legacy_alias(self):
        token_hex = "a1b2" + "c3d4" + "e5f6" + "0718"
        old_sid = "aaaaaaaaaaaa"
        old_token = "hao-" + old_sid + "bbbb"
        sid = old_sid
        token = old_token
        for stored, query in (("display", "lab-id"),
                              ("lab-id", "display")):
            with self.subTest(stored=stored, query=query):
                if os.path.isdir(self.state):
                    shutil.rmtree(self.state)
                world = World(seed_fixture=True, 
                    local_panes=[
                        {"pane_id": "w1:p1",
                         "label": "hao-cedar-techlead-#trusted",
                         "agent": "agent", "cwd": "repo"}],
                    local_agents=[
                        {"pane_id": "w1:p1", "name": "cedar",
                         "agent_status": "idle"}],
                    profiles=[{"id": "lab-id", "label": "display",
                               "enabled": True}],
                    widths={("lab-id", "w2:p3"): 112})
                world.panes["lab-id"] = [
                    {"pane_id": "w2:p3",
                     "label": "hao-raven-analyst-#trusted",
                     "agent": "agent", "cwd": "repo"}]
                world.agents["lab-id"] = [
                    {"pane_id": "w2:p3", "name": "raven",
                     "agent_status": "idle"}]
                self.led.write_running(
                    sid, token=token, target="w2:p3", machine=stored,
                    mode="sentinel", target_label="hao-raven-analyst-#trusted")
                path = os.path.join(self.state, sid + ".json")
                with open(path, "rb") as fh:
                    before = fh.read()
                with mock.patch.object(
                        hao.os, "urandom",
                        return_value=bytes.fromhex(token_hex)):
                    rc, out, err = self.run_world(
                        world,
                        ["ask", "raven", "--machine", query,
                         "--classification", "sensitive",
                         "--intent", "inspect_failure",
                         "--ref", "ref://lab-readonly/demo-batch-07",
                         "--json"],
                        env={"HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                with open(path, "rb") as fh:
                    self.assertEqual(fh.read(), before)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.audit_records(), [])
                self.assertFalse(os.path.exists(
                    os.path.join(self.state, ".boundary-egress")))

    def test_machine_display_normalization_ordinary_ask_and_stop(self):
        world = World(seed_fixture=True, 
            profiles=[{"id": "lab-id", "label": "display",
                       "enabled": True}],
            widths={("lab-id", "w2:p5"): 112})
        world.panes["lab-id"] = [
            {"pane_id": "w2:p5", "label": "hao-rowan-developer",
             "agent": "agent", "cwd": "repo"}]
        world.agents["lab-id"] = [
            {"pane_id": "w2:p5", "name": "rowan", "agent_status": "idle"}]
        env = {"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None}
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "ordinary task", "--machine", "display",
             "--json"],
            env=env)
        self.assertEqual(rc, 0, (out, err))
        data = json.loads(out.strip())
        rec = self.led.get(data["shortid"])
        self.assertIsNotNone(rec)
        self.assertEqual(rec["machine"], "lab-id")
        self.assertEqual(world.prompt_calls()[0][0], "lab-id")
        self.assertIn("--machine lab-id", data["next"])
        for query in ("display", "lab-id"):
            rc, out, err = self.run_world(
                world,
                ["status", "w2:p5", "--machine", query, "--json"],
                env=env)
            self.assertEqual(rc, 0, (out, err))
            status = json.loads(out.strip())
            self.assertEqual(status["machine"], "lab-id")
            self.assertIn(data["shortid"],
                          [t["shortid"]
                           for t in status["tasks"]["running"]])
        rc, out, err = self.run_world(
            world,
            ["stop", "w2:p5", "--machine", "display", "--waits",
             "--json"],
            env=env)
        self.assertEqual(rc, 0, (out, err))
        rec = self.led.get(data["shortid"])
        self.assertEqual(rec["status"], "cancelled")

    def one_way_coord_world(self):
        return World(seed_fixture=True, 
            local_panes=[
                {"pane_id": "w1:p1", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"},
                {"pane_id": "w2:p5",
                 "label": "hao-cedar-techlead-#trusted",
                 "agent": "agent", "cwd": "repo"},
            ],
            local_agents=[
                {"pane_id": "w1:p1", "name": "birch",
                 "agent_status": "idle"},
                {"pane_id": "w2:p5", "name": "cedar",
                 "agent_status": "idle"},
            ])

    def test_one_way_text_only_and_remote_do_not_hold_coordinator(self):
        with self.subTest(case="text_only_local"):
            world = self.one_way_coord_world()
            for idx in range(2):
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w2:p5", f"text-only request {idx}",
                     "--classification", "ordinary", "--text-only",
                     "--json"],
                    env={"HERDR_PANE_ID": None})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                self.assertNotIn("next", data)
                self.assertEqual(data["delivery"], "one_way")
                self.assertEqual(data["mode"], "one_way")
                self.assertEqual(self.all_records(), [])
            prompts = world.prompt_calls()
            self.assertEqual(len(prompts), 2)
            for _m, pane, prompt in prompts:
                self.assertEqual(pane, "w2:p5")
                self.assertNotIn("--summary", prompt)
                self.assertNotIn("done --token", prompt)
        with self.subTest(case="remote_target"):
            world = World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1", "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "birch",
                     "agent_status": "idle"}],
                remote_panes=[
                    {"pane_id": "w2:p1",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"}],
                remote_agents=[
                    {"pane_id": "w2:p1", "name": "cedar",
                     "agent_status": "idle"}],
                widths={("lab", "w2:p1"): 112})
            for idx in range(2):
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w2:p1", f"remote request {idx}",
                     "--machine", "lab",
                     "--classification", "ordinary", "--json"],
                    env={"HERDR_PANE_ID": None})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                self.assertNotIn("next", data)
                self.assertEqual(data["delivery"], "one_way")
                self.assertEqual(self.all_records(), [])
            prompts = world.prompt_calls()
            self.assertEqual(len(prompts), 2)
            for machine, pane, prompt in prompts:
                self.assertEqual((machine, pane), ("lab", "w2:p1"))
                self.assertNotIn("--summary", prompt)
                self.assertNotIn("done --token", prompt)
    def test_one_way_replacement_requires_completion_evidence(self):
        world = self.one_way_coord_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "first request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        first = json.loads(out.strip())
        first_sid = first["shortid"]
        self.assertIsNotNone(self.led.get(first_sid))
        prompt = world.prompt_calls()[-1][2]
        self.assertIn(f"done --token {first_sid}", prompt)
        self.assertNotIn("done --summary", prompt)
        world.reset_calls()
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "second request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        rec = self.led.get(first_sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "running")
        self.assertTrue(rec.get("one_way"))
        rc, out, err = self.run_world(
            world,
            ["done", first["token"], "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 0, (out, err))
        self.assertIsNone(self.led.get(first_sid))
        world.reset_calls()
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "second request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        second = json.loads(out.strip())
        self.assertEqual(len(world.prompt_calls()), 1)
        self.assertIsNotNone(self.led.get(second["shortid"]))
        rc, out, err = self.run_world(
            world,
            ["done", first["token"], "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 3, (out, err))
        self.assertEqual(self.led.get(second["shortid"])["status"], "running")
        rc, out, err = self.run_world(
            world,
            ["done", second["token"], "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.all_records(), [])
        self.assertEqual(len(world.prompt_calls()), 1)

    def test_one_way_release_failure_not_reported_released(self):
        for case in ("write_done", "consume"):
            with self.subTest(case=case):
                state = os.path.join(
                    tempfile.mkdtemp(dir=self.tmp.name), "tasks")
                world = self.one_way_coord_world()
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w2:p5", "first request",
                     "--classification", "ordinary", "--json"],
                    env={"HERDR_PANE_ID": None,
                         "HAO_STATE_DIR": state})
                self.assertEqual(rc, 0, (out, err))
                token = json.loads(out.strip())["token"]
                sid = token[4:16]
                target = ("write_done" if case == "write_done"
                          else "consume")
                patch = mock.patch.object(
                    Ledger, target, side_effect=OSError("ledger failure"))
                with patch:
                    rc, out, err = self.run_world(
                        world,
                        ["done", token, "--json"],
                        env={"HERDR_PANE_ID": "w2:p5",
                             "HAO_STATE_DIR": state})
                self.assertEqual(rc, 8, (out, err))
                self.assertIn("HAO_DONE " + token, out)
                payload = json.loads(
                    [ln for ln in err.strip().splitlines()
                     if ln.startswith("{")][-1])
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"], "one-way release failed")
                rec = self.led.get(sid) if not os.path.isdir(state) else None
                if rec is None:
                    path = os.path.join(state, sid + ".json")
                    self.assertTrue(os.path.isfile(path))
                    with open(path, encoding="utf-8") as fh:
                        rec = json.load(fh)
                self.assertEqual(rec["status"], "running")
                self.assertTrue(rec.get("release_failed"))
                world.reset_calls()
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w2:p5", "second request",
                     "--classification", "ordinary", "--json"],
                    env={"HERDR_PANE_ID": None,
                         "HAO_STATE_DIR": state})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])

    def test_one_way_release_false_delete_not_reported_released(self):
        for case in ("returns_false", "claims_true_left_record"):
            with self.subTest(case=case):
                state = os.path.join(
                    tempfile.mkdtemp(dir=self.tmp.name), "tasks")
                world = self.one_way_coord_world()
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w2:p5", "first request",
                     "--classification", "ordinary", "--json"],
                    env={"HERDR_PANE_ID": None,
                         "HAO_STATE_DIR": state})
                self.assertEqual(rc, 0, (out, err))
                token = json.loads(out.strip())["token"]
                sid = token[4:16]
                if case == "returns_false":
                    patch = mock.patch.object(
                        Ledger, "consume", return_value=False)
                else:
                    def fake_consume(self, shortid, keep_result=False):
                        return True
                    patch = mock.patch.object(
                        Ledger, "consume", fake_consume)
                with patch:
                    rc, out, err = self.run_world(
                        world,
                        ["done", token, "--json"],
                        env={"HERDR_PANE_ID": "w2:p5",
                             "HAO_STATE_DIR": state})
                self.assertEqual(rc, 8, (out, err))
                self.assertIn("HAO_DONE " + token, out)
                payload = json.loads(
                    [ln for ln in err.strip().splitlines()
                     if ln.startswith("{")][-1])
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"], "one-way release failed")
                path = os.path.join(state, sid + ".json")
                self.assertTrue(os.path.isfile(path))
                with open(path, encoding="utf-8") as fh:
                    rec = json.load(fh)
                self.assertEqual(rec["status"], "running")
                self.assertTrue(rec.get("release_failed"))
                world.reset_calls()
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w2:p5", "second request",
                     "--classification", "ordinary", "--json"],
                    env={"HERDR_PANE_ID": None,
                         "HAO_STATE_DIR": state})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])

    def test_one_way_release_window_blocks_new_dispatch(self):
        state = os.path.join(tempfile.mkdtemp(dir=self.tmp.name), "tasks")
        world = self.one_way_coord_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "first request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None, "HAO_STATE_DIR": state})
        self.assertEqual(rc, 0, (out, err))
        token = json.loads(out.strip())["token"]
        sid = token[4:16]
        world.reset_calls()
        attempt = {}
        globals_to_restore = (
            "_ERROR_DETAIL", "_POLICY_ERROR", "_JSON_OUTPUT",
            "_JSON_HANDLED", "_LEDGER_WARNED", "_WAIT_DIAG",
            "_WAIT_MISSING_DONE")

        def fake_consume(ledger_self, shortid, keep_result=False):
            with open(os.path.join(state, shortid + ".json"),
                      encoding="utf-8") as fh:
                window_rec = json.load(fh)
            attempt["window_status"] = window_rec.get("status")
            attempt["release_pending"] = window_rec.get("release_pending")
            saved = {k: getattr(hao, k) for k in globals_to_restore}
            try:
                rc2, out2, err2 = run_cli(
                    ["ask", "w2:p5", "second request",
                     "--classification", "ordinary", "--json"],
                    {"HAO_STATE_DIR": state, "HERDR_PANE_ID": None,
                     "HAO_EGRESS_CONFIG": None, "HERDR_ENV": None,
                     "HERDR_WORKSPACE_ID": None, "HAO_ABORT_ALLOW": None})
                attempt.update(rc=rc2, out=out2, err=err2)
            finally:
                for key, value in saved.items():
                    setattr(hao, key, value)
            return False

        with mock.patch.object(Ledger, "consume", fake_consume):
            rc, out, err = self.run_world(
                world,
                ["done", token, "--json"],
                env={"HERDR_PANE_ID": "w2:p5", "HAO_STATE_DIR": state})
        self.assertEqual(rc, 8, (out, err))
        self.assertIn("HAO_DONE " + token, out)
        payload = json.loads(
            [ln for ln in err.strip().splitlines()
             if ln.startswith("{")][-1])
        self.assertEqual(payload["error"], "one-way release failed")
        self.assertEqual(attempt["window_status"], "done")
        self.assertTrue(attempt["release_pending"])
        self.assertEqual(attempt["rc"], 11,
                         (attempt.get("out"), attempt.get("err")))
        inner = self.policy_done(attempt["out"], attempt["err"])
        self.assertEqual(inner.get("error_code"), "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        path = os.path.join(state, sid + ".json")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
        self.assertEqual(rec["status"], "running")
        self.assertTrue(rec.get("release_failed"))
        json_records = [fn for fn in os.listdir(state)
                        if fn.endswith(".json")]
        self.assertEqual(json_records, [sid + ".json"])

    def test_one_way_tokenless_done_rejected_new_task_running(self):
        world = self.one_way_coord_world()
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "first request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        first = json.loads(out.strip())
        rc, out, err = self.run_world(
            world,
            ["done", first["token"], "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 0, (out, err))
        self.assertIsNone(self.led.get(first["shortid"]))
        rc, out, err = self.run_world(
            world,
            ["ask", "w2:p5", "second request",
             "--classification", "ordinary", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc, 0, (out, err))
        second = json.loads(out.strip())
        self.assertIsNotNone(self.led.get(second["shortid"]))
        world.reset_calls()
        rc, out, err = self.run_world(
            world,
            ["done", "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 11, (out, err))
        payload = self.policy_done(out, err)
        self.assertEqual(payload["error_code"], "E_ROUTE_DENIED")
        self.assertNotIn("HAO_DONE", out)
        self.assertEqual(world.prompt_calls(), [])
        rec = self.led.get(second["shortid"])
        self.assertIsNotNone(rec)
        self.assertEqual(rec["status"], "running")
        rc, out, err = self.run_world(
            world,
            ["done", second["token"], "--json"],
            env={"HERDR_PANE_ID": "w2:p5"})
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.all_records(), [])

    def test_one_way_ledger_less_honors_seat_lock(self):
        def seed(state, sid, **fields):
            with mock.patch.dict(os.environ, {"HAO_STATE_DIR": state}):
                Ledger().write_running(sid, **fields)

        cases = (
            ("release_failed_text_only", "local", "release_failed"),
            ("sensitive_text_only", "local", "sensitive"),
            ("sensitive_remote", "remote", "sensitive"),
        )
        for name, target_kind, lock_kind in cases:
            with self.subTest(case=name):
                state = os.path.join(
                    tempfile.mkdtemp(dir=self.tmp.name), "tasks")
                sid = "aa11bb22cc33"
                token = "hao-" + sid + "abcd"
                if target_kind == "local":
                    world = self.one_way_coord_world()
                    fields = {
                        "token": token, "target": "w2:p5",
                        "target_label": "hao-cedar-techlead-#trusted",
                        "boundary_version": 1,
                    }
                    argv = ["ask", "w2:p5", "ledger-less request",
                            "--classification", "ordinary",
                            "--text-only", "--json"]
                else:
                    world = World(seed_fixture=True, 
                        local_panes=[
                            {"pane_id": "w1:p1",
                             "label": "hao-birch-developer",
                             "agent": "agent", "cwd": "repo"}],
                        local_agents=[
                            {"pane_id": "w1:p1", "name": "birch",
                             "agent_status": "idle"}],
                        remote_panes=[
                            {"pane_id": "w2:p1",
                             "label": "hao-cedar-techlead-#trusted",
                             "agent": "agent", "cwd": "repo"}],
                        remote_agents=[
                            {"pane_id": "w2:p1", "name": "cedar",
                             "agent_status": "idle"}],
                        widths={("lab", "w2:p1"): 112})
                    fields = {
                        "token": token, "target": "w2:p1",
                        "machine": "lab",
                        "target_label": "hao-cedar-techlead-#trusted",
                        "boundary_version": 1,
                    }
                    argv = ["ask", "w2:p1", "remote ledger-less request",
                            "--machine", "lab",
                            "--classification", "ordinary", "--json"]
                if lock_kind == "release_failed":
                    fields.update({"classification": "ordinary",
                                   "one_way": True,
                                   "release_failed": True})
                else:
                    fields["classification"] = "sensitive"
                seed(state, sid, **fields)
                rc, out, err = self.run_world(
                    world, argv,
                    env={"HERDR_PANE_ID": None,
                         "HAO_STATE_DIR": state})
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_ROUTE_DENIED")
                self.assertEqual(world.prompt_calls(), [])
                path = os.path.join(state, sid + ".json")
                self.assertTrue(os.path.isfile(path))
        with self.subTest(case="unreadable_ledger"):
            state = os.path.join(
                tempfile.mkdtemp(dir=self.tmp.name), "tasks")
            world = self.one_way_coord_world()
            orig = world.fake
            with mock.patch.object(
                    Ledger, "running_for",
                    side_effect=OSError("ledger failure")):
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w2:p5", "ledger-less request",
                     "--classification", "ordinary", "--text-only",
                     "--json"],
                    env={"HERDR_PANE_ID": None,
                         "HAO_STATE_DIR": state})
            self.assertEqual(rc, 8, (out, err))
            self.assertEqual(world.prompt_calls(), [])

    def test_sensitive_dispatch_phone_like_shortid_not_pii_hit(self):
        token_hexes = [
            ("13812345678a" + "9900", "13812345678a"),
            ("a13812345678" + "9900", "a13812345678"),
        ]
        for idx, (token_hex, shortid) in enumerate(token_hexes):
            with self.subTest(shortid=shortid):
                state = os.path.join(self.tmp.name, f"state-{idx}")
                world = self.remote_world()
                with mock.patch.object(
                        hao.os, "urandom",
                        return_value=bytes.fromhex(token_hex)):
                    rc, out, err = self.run_world(
                        world,
                        ["ask", "raven", "--machine", "lab",
                         "--classification", "sensitive",
                         "--intent", "inspect_failure",
                         "--ref", "ref://lab-readonly/demo-batch-07",
                         "--json"],
                        env={"HERDR_PANE_ID": "w1:p1",
                             "HAO_STATE_DIR": state})
                self.assertEqual(rc, 0, (out, err))
                data = json.loads(out.strip())
                self.assertEqual(data["shortid"], shortid)
                self.assertEqual(data["token"], "hao-" + token_hex)
                prompts = world.prompt_calls()
                self.assertEqual(len(prompts), 1)
                self.assertEqual(prompts[0][0], "lab")
                self.assertIn(shortid, prompts[0][2])
                self.assertTrue(os.path.isfile(
                    os.path.join(state, shortid + ".json")))
        with self.subTest(case="ref_pii_rejected"):
            state = os.path.join(self.tmp.name, "state-pii")
            world = self.remote_world()
            token_hex = "13812345678a" + "9900"
            with mock.patch.object(
                    hao.os, "urandom",
                    return_value=bytes.fromhex(token_hex)):
                rc, out, err = self.run_world(
                    world,
                    ["ask", "raven", "--machine", "lab",
                     "--classification", "sensitive",
                     "--intent", "inspect_failure",
                     "--ref", "ref://lab-readonly/13812345678",
                     "--json"],
                    env={"HERDR_PANE_ID": "w1:p1",
                         "HAO_STATE_DIR": state})
            self.assertEqual(rc, 11, (out, err))
            payload = self.policy(out)
            self.assertEqual(payload["error_code"], "E_OUTPUT_LEAK")
            self.assertEqual(payload.get("field"), "ref")
            self.assertEqual(world.prompt_calls(), [])
            self.assertFalse(os.path.isdir(state))
        with self.subTest(case="prompt_root_secret_rejected"):
            state = os.path.join(self.tmp.name, "state-secret")
            world = self.remote_world()
            orig_build = hao.build_prompt

            def build_with_secret(*args, **kwargs):
                return orig_build(*args, **kwargs) + "\nsk-" + "s" * 24

            with mock.patch.object(hao, "build_prompt",
                                   side_effect=build_with_secret):
                rc, out, err = self.run_world(
                    world,
                    ["ask", "raven", "--machine", "lab",
                     "--classification", "sensitive",
                     "--intent", "inspect_failure",
                     "--ref", "ref://lab-readonly/demo-batch-07",
                     "--json"],
                    env={"HERDR_PANE_ID": "w1:p1",
                         "HAO_STATE_DIR": state})
            self.assertEqual(rc, 11, (out, err))
            self.assertIn(self.policy(out)["error_code"],
                          ("E_SECRET_REF_ONLY", "E_OUTPUT_LEAK"))
            self.assertEqual(world.prompt_calls(), [])
            self.assertFalse(os.path.isdir(state))


if __name__ == "__main__":
    unittest.main()
