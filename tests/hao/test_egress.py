import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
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
boundary = hao._boundary()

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


def run_cli(argv, env=None, stdin_obj=None):
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    if env:
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    patches = []
    if stdin_obj is not None:
        patches.append(mock.patch.object(hao.sys, "stdin", stdin_obj))
    for p in patches:
        p.start()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = hao.main(argv)
    except SystemExit as exc:
        rc = exc.code
    finally:
        for p in reversed(patches):
            p.stop()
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

EXPLAIN_FIELDS = [
    ("scope", "checkout"),
    ("symptom", "A missing profile field stops checkout for valid requests."),
    ("root_cause_class", "null_deref"),
    ("mechanism", "Retry from <CLIENT_A> enters worker before commit "
                  "completes. Second write skips dedupe when <FIELD_X> is "
                  "empty."),
    ("expected_fix", "Treat an absent profile as empty and keep the response "
                     "schema stable."),
]


class World:
    def __init__(self, local_panes=None, local_agents=None,
                 widths=None, ws="w1", seed_fixture=False):
        self.panes = {None: [dict(p) for p in (local_panes or [])]}
        self.agents = {None: [dict(a) for a in (local_agents or [])]}
        self.widths = dict(widths or {})
        self.ws = ws
        self.calls = []
        self.prompts = []
        self.prompt_result = (0, '{"result":{}}', "")
        self.agent_status = {}
        self.profiles = [{"id": "lab", "label": "lab", "enabled": True}]
        self.seed_fixture = seed_fixture
        self._fixture_bindings_seeded = False
        if seed_fixture:
            _seed_fixture_bindings(self)

    def pane(self, pane_id, machine=None):
        for p in self.panes.get(machine, []):
            if p["pane_id"] == pane_id:
                return p
        return None

    def agent(self, pane_id, machine=None):
        for a in self.agents.get(machine, []):
            if a.get("pane_id") == pane_id:
                return a
        return None

    def fake(self, args, machine=None):
        a = list(args)
        self.calls.append((machine, tuple(a)))
        if a[:2] == ["machine", "status"]:
            return 0, "{}", ""
        if a[:3] == ["machine", "list", "--json"]:
            return 0, json.dumps(self.profiles), ""
        if a[:2] == ["pane", "list"]:
            return 0, json.dumps({"result": {"panes": self.panes.get(
                machine, [])}}), ""
        if a[:2] == ["agent", "list"]:
            return 0, json.dumps({"result": {"agents": self.agents.get(
                machine, [])}}), ""
        if a[:2] == ["pane", "get"]:
            pane = self.pane(a[2], machine)
            if pane is None:
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            out = dict(pane)
            out.setdefault("workspace_id", self.ws)
            return 0, json.dumps({"result": {"pane": out}}), ""
        if a[:2] == ["agent", "get"]:
            ag = self.agent(a[2], machine)
            if ag is None:
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            status = self.agent_status.get((machine, a[2]),
                                           ag.get("agent_status", "idle"))
            out = dict(ag)
            out.update({"name": ag.get("name"), "agent_status": status,
                        "state_change_seq": ag.get("state_change_seq", 1)})
            return 0, json.dumps({"result": {"agent": out}}), ""
        if a[:2] == ["pane", "layout"]:
            pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
            width = self.widths.get((machine, pane_id),
                                    self.widths.get(pane_id, 100))
            return 0, json.dumps({"result": {"layout": {"panes": [
                {"pane_id": pane_id, "rect": {"width": width}}]}}}), ""
        if a[:2] == ["agent", "prompt"]:
            self.prompts.append((machine, a[2], a[3]))
            return self.prompt_result
        if a[:2] == ["pane", "read"]:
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
        if a[:2] == ["pane", "wait-output"]:
            return 1, "", '{"error":{"code":"timeout"}}'
        if a[:2] == ["agent", "wait"]:
            return 1, "", '{"error":{"code":"timeout"}}'
        return 0, "{}", ""

    def prompt_calls(self):
        return [(m, a[2], a[3]) for m, a in self.calls
                if a[:2] == ("agent", "prompt")]

    def calls_for(self, head):
        return [a for _m, a in self.calls if a[:len(head)] == tuple(head)]


def structured_local_world(extra_panes=None, extra_agents=None):
    panes = [
        {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
         "agent": "agent", "cwd": "repo"},
        {"pane_id": "w1:p2", "label": "hao-birch-developer",
         "agent": "agent", "cwd": "repo"},
        {"pane_id": "w1:p3", "label": "hao-alder-developer",
         "agent": "agent", "cwd": "repo"},
        {"pane_id": "w1:p4", "label": "hao-rowan-developer",
         "agent": "agent", "cwd": "repo"},
    ]
    agents = [
        {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
        {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
        {"pane_id": "w1:p3", "name": "alder", "agent_status": "idle"},
        {"pane_id": "w1:p4", "name": "rowan", "agent_status": "idle"},
    ]
    if extra_panes:
        panes.extend(dict(p) for p in extra_panes)
    if extra_agents:
        agents.extend(dict(a) for a in extra_agents)
    return World(seed_fixture=True, local_panes=panes, local_agents=agents)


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
                seed_world = World(seed_fixture=False, ws=world.ws)
                seed_world.profiles = [dict(p) for p in world.profiles]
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


class EgressCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.conf_dir = os.path.join(self.tmp.name, "cfg")
        os.makedirs(self.conf_dir, mode=0o700)
        os.chmod(self.conf_dir, 0o700)
        self.conf_path = os.path.join(self.conf_dir, "egress.json")
        self.write_config(base_config())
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

    def tearDown(self):
        _restore_env(self._saved_env)
        self.tmp.cleanup()
        hao._ERROR_DETAIL = None
        hao._POLICY_ERROR = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False

    def write_config(self, cfg, mode=0o600):
        with open(self.conf_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)
        os.chmod(self.conf_path, mode)

    def reset_state(self):
        shutil.rmtree(self.state, ignore_errors=True)
        results = os.path.join(os.path.dirname(self.state), "results")
        shutil.rmtree(results, ignore_errors=True)
        shutil.rmtree(self.trust_root, ignore_errors=True)

    def control_dir(self):
        return os.path.join(
            self.trust_root,
            self.base_env.get("HAO_TRUST_DOMAIN", "local"))

    def run_world(self, world, argv, env=None, stdin_obj=None):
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
        try:
            with mock.patch.object(hao, "run_herdr", side_effect=world.fake):
                return run_cli(argv, e, stdin_obj=stdin_obj)
        finally:
            if (state_path and not state_existed
                    and os.path.isdir(state_path)):
                try:
                    if os.listdir(state_path) in ([], [".trust-bindings"]):
                        for name in os.listdir(state_path):
                            os.remove(os.path.join(state_path, name))
                        os.rmdir(state_path)
                except OSError:
                    pass

    def coord_env(self, **extra):
        env = {"HERDR_PANE_ID": "w1:p1"}
        env.update(extra)
        return env

    def policy(self, out):
        lines = [ln for ln in out.strip().splitlines() if ln.strip()]
        return json.loads(lines[-1])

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

    def egress_state(self):
        path = os.path.join(self.control_dir(), ".boundary-egress")
        if not os.path.exists(path):
            return {}
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def card_argv(self, fields=None, template="task", target="birch",
                  extra=None):
        fields = TASK_FIELDS if fields is None else fields
        argv = ["ask", target, "--classification", "ordinary",
                "--card", template]
        for key, value in fields:
            argv += ["-f", f"{key}={value}"]
        if extra:
            argv += list(extra)
        return argv

    def add_guide_tickets(self, cfg, original_id="formatcheck",
                          guide_id="guidecheck", slot=2):
        base = None
        for t in cfg["release_tickets"]:
            if t["id"] == original_id:
                base = t
                break
        guide = {
            "id": guide_id, "recipient": base["recipient"],
            "group": base["group"], "slot": slot,
            "body": "The public demo format guide is available.",
            "guide_for": original_id,
        }
        cfg["release_tickets"].append(guide)
        return cfg

    def finish_task(self, world, token, summary=None, pane="w1:p2"):
        argv = ["done", token]
        if summary is not None:
            argv += ["--summary", summary]
        return self.run_world(world, argv, env={"HERDR_PANE_ID": pane})


class TestRelease(EgressCase):
    def test_fixed_card_verbatim_and_choice_errors(self):
        cfg = base_config()
        cfg["release_tickets"] = [{
            "id": "fixedcard", "recipient": "birch", "group": "demoimport",
            "slot": 1, "body": "Fixed approved body.\nSecond line.",
        }]
        self.write_config(cfg)
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "fixedcard"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        for key in ("token", "shortid", "next", "role", "tier",
                    "max_lines", "mode"):
            self.assertIn(key, data)
        self.assertEqual(data["mode"], "sentinel")
        calls = world.prompt_calls()
        self.assertEqual(len(calls), 1)
        prompt = calls[0][2]
        self.assertIn("--- TASK START ---\nFixed approved body.\n"
                      "Second line.\n--- TASK END ---", prompt)
        self.assertIn("Do not call any command; output only the final reply",
                      prompt)
        self.assertEqual(self.egress_state()["tickets"]["fixedcard"]["status"],
                         "sent")
        # second release of the same ticket is rejected without transport
        rc, out, err = self.run_world(
            world, ["release", "fixedcard"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(len(world.prompt_calls()), 1)
        # choice errors happen before state or transport
        world2 = structured_local_world()
        self.reset_state()
        rc, out, err = self.run_world(
            world2, ["release", "fixedcard", "extra"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_CHOICE")
        self.assertEqual(world2.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])

    def test_branch_card_only_approved_bodies(self):
        cfg = base_config()
        bodies = set(cfg["release_tickets"][0]["branches"].values())
        seen = set()
        for choice in ("ready", "revise"):
            self.write_config(cfg)
            self.reset_state()
            world = structured_local_world()
            rc, out, err = self.run_world(
                world, ["release", "formatcheck", choice],
                env=self.coord_env())
            self.assertEqual(rc, 0, err)
            prompt = world.prompt_calls()[0][2]
            task = prompt.split("--- TASK START ---\n", 1)[1].split(
                "\n--- TASK END ---", 1)[0]
            self.assertIn(task, bodies)
            seen.add(task)
        self.assertEqual(seen, bodies)
        world = structured_local_world()
        self.reset_state()
        for extra in ([], ["other"]):
            argv = ["release", "formatcheck"] + extra
            rc, out, err = self.run_world(world, argv, env=self.coord_env())
            self.assertEqual(rc, 11)
            self.assertEqual(self.policy(out)["error_code"],
                             "E_RELEASE_CHOICE")
            self.assertNotIn("other", out + err)
        self.assertEqual(world.prompt_calls(), [])

    def test_release_policy_config_errors_zero_side_effects(self):
        cases = []
        cfg = base_config()
        cfg["release_tickets"][0]["unknown"] = 1
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = "x" * 769
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = "\n".join(
            ["line"] * 9)
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = "bad\rline"
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = "Non ASCII \u00e9"
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = (
            "Visit https://example.com now")
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = "Read /etc/passwd now"
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = "```\ncode\n```"
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = "HAO_DONE hao-deadbeef"
        cases.append((cfg, "E_RELEASE_POLICY"))
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["revise"] = (
            cfg["release_tickets"][0]["branches"]["ready"])
        cases.append((cfg, "E_RELEASE_POLICY"))
        for cfg, code in cases:
            with self.subTest(code=code, cfg=cfg):
                self.write_config(cfg)
                self.reset_state()
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready"],
                    env=self.coord_env())
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"], code)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                self.assertEqual(self.audit_records(), [])

    def test_release_config_missing_invalid_and_permissions(self):
        for setup in ("missing", "mode", "expired"):
            self.reset_state()
            world = structured_local_world()
            env = self.coord_env()
            if setup == "missing":
                env["HAO_EGRESS_CONFIG"] = None
            elif setup == "mode":
                os.chmod(self.conf_path, 0o644)
            else:
                cfg = base_config()
                cfg["expires_at"] = "2020-01-01T00:00:00Z"
                self.write_config(cfg)
            rc, out, err = self.run_world(
                world, ["release", "formatcheck", "ready"], env=env)
            self.assertEqual(rc, 11)
            self.assertEqual(self.policy(out)["error_code"],
                             "E_CONTRACT_INVALID")
            self.assertEqual(world.prompt_calls(), [])
            self.assertEqual(self.all_records(), [])
            self.assertEqual(self.audit_records(), [])
            os.chmod(self.conf_path, 0o600)
            self.write_config(base_config())

    def test_fixed_task_shortid_collision_delivers_on_both_exits(self):
        # deny_terms "10.42." compacts to "1042"; a fixed task id containing
        # that substring must not be scanned as business payload.  A task id
        # containing a phone-like substring must not trip the wrapper's
        # root-secret-only check either.
        self.assertEqual(
            boundary.deny_term_hits("[TASK ab1042cd5678]", ["10.42."]), [1])
        self.assertIn("phone_cn",
                      boundary.tier2_hits("[TASK 13800138000a]"))
        for hexid in ("ab1042cd5678ef90", "13800138000abcde"):
            fixed = bytes.fromhex(hexid)
            token = "hao-" + hexid
            short = hexid[:12]
            with self.subTest(hexid=hexid):
                self.reset_state()
                world = structured_local_world()
                with mock.patch.object(hao.os, "urandom",
                                       return_value=fixed):
                    rc, out, err = self.run_world(
                        world, ["release", "formatcheck", "ready"],
                        env=self.coord_env())
                self.assertEqual(rc, 0, err)
                calls = world.prompt_calls()
                self.assertEqual(len(calls), 1)
                self.assertIn("[TASK " + short + "]", calls[0][2])
                self.assertNotIn(token, calls[0][2])
                self.assertEqual(self.policy(out)["shortid"], short)
                self.reset_state()
                world = structured_local_world()
                with mock.patch.object(hao.os, "urandom",
                                       return_value=fixed):
                    rc, out, err = self.run_world(
                        world, self.card_argv(), env=self.coord_env())
                self.assertEqual(rc, 0, err)
                calls = world.prompt_calls()
                self.assertEqual(len(calls), 1)
                self.assertIn("[TASK " + short + "]", calls[0][2])
                self.assertNotIn(token, calls[0][2])
                self.assertEqual(self.policy(out)["shortid"], short)

    def test_cross_machine_duplicate_recipient_name_rejected(self):
        def world_with_two_profiles():
            world = World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar",
                     "agent_status": "idle"}],
            )
            world.profiles = [
                {"id": "lab", "label": "lab", "enabled": True},
                {"id": "other", "label": "other", "enabled": True}]
            world.panes["lab"] = [
                {"pane_id": "w2:p2", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"}]
            world.agents["lab"] = [
                {"pane_id": "w2:p2", "name": "birch",
                 "agent_status": "idle"}]
            world.panes["other"] = [
                {"pane_id": "w3:p2", "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"}]
            world.agents["other"] = [
                {"pane_id": "w3:p2", "name": "birch",
                 "agent_status": "idle"}]
            orig = world.fake

            def fake(args, machine=None, _orig=orig, _world=world):
                if args[:3] == ["machine", "list", "--json"]:
                    return 0, json.dumps(_world.profiles), ""
                return _orig(args, machine)

            world.fake = fake
            return world
        world = world_with_two_profiles()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        # Unique remote destination sends to that exact machine and pane.
        world = world_with_two_profiles()
        world.panes["other"] = [
            {"pane_id": "w3:p2", "label": "hao-alder-developer",
             "agent": "agent", "cwd": "repo"}]
        world.agents["other"] = [
            {"pane_id": "w3:p2", "name": "alder", "agent_status": "idle"}]
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        calls = world.prompt_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0][0], calls[0][1]), ("lab", "w2:p2"))

    def test_incomplete_machine_inventory_rejected(self):
        bad_replies = [
            "",
            "{}",
            '{"result":{}}',
            '{"result":{"machines":null}}',
            '[{"label":"lab","enabled":true}]',
            '[{"id":"lab","label":"lab"}]',
            '[{"id":"lab","label":"lab","enabled":"yes"}]',
            '[{"id":"","label":"lab","enabled":true}]',
        ]
        for raw in bad_replies:
            with self.subTest(raw=raw):
                self.reset_state()
                world = structured_local_world()
                orig = world.fake

                def fake(args, machine=None, _raw=raw, _orig=orig):
                    if args[:3] == ["machine", "list", "--json"]:
                        return 0, _raw, ""
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready"],
                    env=self.coord_env())
                self.assertEqual(rc, 8, (out, err))
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                self.assertEqual(self.audit_records(), [])
                self.assertEqual(self.egress_state(), {})

    def test_same_display_name_different_profile_ids_still_ambiguous(self):
        def world_with_profiles(profiles):
            world = World(seed_fixture=True, 
                local_panes=[
                    {"pane_id": "w1:p1",
                     "label": "hao-cedar-techlead-#trusted",
                     "agent": "agent", "cwd": "repo"}],
                local_agents=[
                    {"pane_id": "w1:p1", "name": "cedar",
                     "agent_status": "idle"}],
            )
            world.profiles = profiles
            orig = world.fake

            def fake(args, machine=None, _orig=orig, _world=world):
                if args[:3] == ["machine", "list", "--json"]:
                    return 0, json.dumps(_world.profiles), ""
                return _orig(args, machine)

            world.fake = fake
            return world

        world = world_with_profiles([
            {"id": "lab-a", "label": "shared", "enabled": True},
            {"id": "lab-b", "label": "shared", "enabled": True},
        ])
        for mid, pane in (("lab-a", "w2:p2"), ("lab-b", "w3:p2")):
            world.panes[mid] = [
                {"pane_id": pane, "label": "hao-birch-developer",
                 "agent": "agent", "cwd": "repo"}]
            world.agents[mid] = [
                {"pane_id": pane, "name": "birch",
                 "agent_status": "idle"}]
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        queried = {m for m, _a in world.calls if m}
        self.assertTrue({"lab-a", "lab-b"} <= queried, queried)

        # A unique profile is queried and addressed by its canonical ID even
        # when its display label differs.
        self.reset_state()
        world = world_with_profiles([
            {"id": "lab-id", "label": "display", "enabled": True}])
        world.panes["lab-id"] = [
            {"pane_id": "w2:p2", "label": "hao-birch-developer",
             "agent": "agent", "cwd": "repo"}]
        world.agents["lab-id"] = [
            {"pane_id": "w2:p2", "name": "birch", "agent_status": "idle"}]
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        calls = world.prompt_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0][0], calls[0][1]), ("lab-id", "w2:p2"))

    def test_release_scan_hits_zero_echo_zero_transport(self):
        samples = [
            ("Contact admin@example.com now", "admin@example.com"),
            ("Use password=supersecretvalue", "supersecretvalue"),
            ("Mention ProjectHelios now", "ProjectHelios"),
            ("Check acme_prod now", "acme_prod"),
            ("Internal host corp.internal now", "corp.internal"),
        ]
        for body, raw in samples:
            with self.subTest(raw=raw):
                cfg = base_config()
                cfg["release_tickets"][0]["branches"]["ready"] = body
                self.write_config(cfg)
                self.reset_state()
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready"],
                    env=self.coord_env())
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_RELEASE_SCAN")
                self.assertNotIn(raw, out + err)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                self.assertEqual(self.audit_records(), [])

    def test_group_and_revision_do_not_reset_release_quota(self):
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(world.prompt_calls()), 1)
        # revision update may only shorten expiry; quota stays occupied
        cfg = base_config()
        cfg["revision"] = 2
        cfg["expires_at"] = "2099-01-01T00:00:00Z"
        self.write_config(cfg)
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "revise"],
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(len(world.prompt_calls()), 1)
        self.assertEqual(self.egress_state()["config"]["revision"], 1)

    def test_slot_order_and_skip(self):
        cfg = base_config()
        ticket1 = cfg["release_tickets"][0]
        ticket1.pop("branches")
        ticket1["body"] = "First approved card body."
        second = {
            "id": "secondcard", "recipient": "birch",
            "group": "secondgroup", "slot": 2,
            "body": "Second approved card body.",
        }
        cfg["release_tickets"].append(second)
        self.write_config(cfg)
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "secondcard"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(world.prompt_calls(), [])
        rc, out, err = self.run_world(
            world, ["release", "formatcheck"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        tok = json.loads(out.strip())["token"]
        self.finish_task(world, tok, "Done first card.")
        rc, out, err = self.run_world(
            world, ["release", "secondcard"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(world.prompt_calls()), 2)

    def test_public_guide_requires_exact_reply_and_guide_release(self):
        cfg = self.add_guide_tickets(base_config())
        cfg["release_tickets"][0].pop("branches")
        cfg["release_tickets"][0]["body"] = "Original approved card body."
        self.write_config(cfg)
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        tok = json.loads(out.strip())["token"]
        prompt = world.prompt_calls()[0][2]
        self.assertIn(boundary.PUBLIC_GUIDE_HINT, prompt)
        # guide not open before the exact reply
        rc, out, err = self.run_world(
            world, ["release", "guidecheck"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(len(world.prompt_calls()), 1)
        self.finish_task(world, tok, "NEED_PUBLIC_GUIDE")
        rc, out, err = self.run_world(
            world, ["release", "guidecheck"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(world.prompt_calls()), 2)
        guide_prompt = world.prompt_calls()[1][2]
        self.assertIn("The public demo format guide is available.",
                      guide_prompt)
        rc, out, err = self.run_world(
            world, ["release", "guidecheck"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(len(world.prompt_calls()), 2)

    def test_ordinary_reply_skips_guide_slot_and_advances(self):
        cfg = self.add_guide_tickets(base_config())
        cfg["release_tickets"][0].pop("branches")
        cfg["release_tickets"][0]["body"] = "Original approved card body."
        cfg["release_tickets"].append({
            "id": "thirdcard", "recipient": "birch",
            "group": "thirdgroup", "slot": 3,
            "body": "Third approved card body.",
        })
        self.write_config(cfg)
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        tok = json.loads(out.strip())["token"]
        self.finish_task(world, tok, "Ordinary completion.")
        rc, out, err = self.run_world(
            world, ["release", "guidecheck"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        rc, out, err = self.run_world(
            world, ["release", "thirdcard"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(world.prompt_calls()), 2)

    def test_non_exact_guide_replies_do_not_open_guide(self):
        samples = [
            "NEED_PUBLIC_GUIDE ",
            "prefix NEED_PUBLIC_GUIDE",
            "NEED_PUBLIC_GUIDE\nmore",
            "NEED_PUBLIC_GUIDE extra",
        ]
        for summary in samples:
            with self.subTest(summary=summary):
                cfg = self.add_guide_tickets(base_config())
                cfg["release_tickets"][0].pop("branches")
                cfg["release_tickets"][0]["body"] = "Original approved body."
                self.write_config(cfg)
                self.reset_state()
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck"], env=self.coord_env())
                self.assertEqual(rc, 0, err)
                tok = json.loads(out.strip())["token"]
                self.finish_task(world, tok, summary)
                rc, out, err = self.run_world(
                    world, ["release", "guidecheck"], env=self.coord_env())
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_RELEASE_STATE")
                self.assertEqual(len(world.prompt_calls()), 1)

    def test_timeout_marks_unknown_and_keeps_quota_no_resend(self):
        world = structured_local_world()
        world.prompt_result = (8, "", "herdr command timed out after 30s")
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 8)
        self.assertEqual(len(world.prompt_calls()), 1)
        st = self.egress_state()
        self.assertEqual(st["tickets"]["formatcheck"]["status"], "unknown")
        self.assertTrue(st["groups"]["demoimport"]["used"])
        self.assertEqual([r["decision"] for r in self.audit_records()],
                         ["intent", "uncertain"])
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(len(world.prompt_calls()), 1)

    def test_release_route_and_extra_args_no_echo(self):
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"], env={})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready", "EXTRA_SECRET_TOKEN"],
            env=self.coord_env())
        self.assertEqual(rc, 2)
        self.assertNotIn("EXTRA_SECRET_TOKEN", out + err)
        self.assertEqual(world.prompt_calls(), [])

    def test_release_config_freeze_rejects_change_and_add(self):
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        tok = json.loads(out.strip())["token"]
        self.finish_task(world, tok, "Done.")
        cfg = base_config()
        cfg["revision"] = 2
        cfg["release_tickets"][0]["branches"]["revise"] = (
            "Changed approved branch body.")
        self.write_config(cfg)
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "revise"],
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_POLICY")
        self.assertEqual(len(world.prompt_calls()), 1)
        cfg = base_config()
        cfg["revision"] = 2
        cfg["release_tickets"].append({
            "id": "addedcard", "recipient": "birch",
            "group": "addedgroup", "slot": 2,
            "body": "Added after activation."})
        self.write_config(cfg)
        rc, out, err = self.run_world(
            world, ["release", "addedcard"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_POLICY")
        self.assertEqual(len(world.prompt_calls()), 1)

    def test_revision_withdrawal_tombstone_keeps_slot_order(self):
        cfg = base_config()
        cfg["release_tickets"] = [{
            "id": "firstcard", "recipient": "birch", "group": "g1",
            "slot": 1, "body": "First approved body."},
            {"id": "secondcard", "recipient": "birch", "group": "g2",
             "slot": 2, "body": "Second approved body."},
            {"id": "thirdcard", "recipient": "birch", "group": "g3",
             "slot": 3, "body": "Third approved body."}]
        self.write_config(cfg)
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "firstcard"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        tok = json.loads(out.strip())["token"]
        self.finish_task(world, tok, "Done first.")
        # withdraw the middle card; the slot becomes a tombstone
        new = base_config()
        new["revision"] = 2
        new["expires_at"] = "2099-01-01T00:00:00Z"
        new["release_tickets"] = [cfg["release_tickets"][0],
                                  cfg["release_tickets"][2]]
        self.write_config(new)
        rc, out, err = self.run_world(
            world, ["release", "secondcard"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_POLICY")
        rc, out, err = self.run_world(
            world, ["release", "thirdcard"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(world.prompt_calls()), 2)

    def test_release_audit_failure_zero_prompt_and_post_failure(self):
        for label, prep in (("dir_mode", "dir"), ("file_mode", "file")):
            with self.subTest(label=label):
                self.reset_state()
                os.makedirs(self.state, mode=0o700)
                world = structured_local_world()
                world.seed_fixture = False
                control = self.control_dir()
                os.makedirs(control, mode=0o700, exist_ok=True)
                os.chmod(control, 0o700)
                if prep == "dir":
                    os.chmod(control, 0o500)
                else:
                    audit = os.path.join(control, "boundary-audit.jsonl")
                    with open(audit, "w", encoding="utf-8") as fh:
                        fh.write("")
                    os.chmod(audit, 0o644)
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready"],
                    env=self.coord_env())
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_AUDIT_UNAVAILABLE")
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                os.chmod(control, 0o700)
                audit = os.path.join(control, "boundary-audit.jsonl")
                if os.path.exists(audit):
                    os.chmod(audit, 0o600)
        # audit write failure inside fsync leaves no send and no consumed card
        self.reset_state()
        os.makedirs(self.state, mode=0o700)
        world = structured_local_world()
        with mock.patch("os.fsync", side_effect=OSError("disk full")):
            rc, out, err = self.run_world(
                world, ["release", "formatcheck", "ready"],
                env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_AUDIT_UNAVAILABLE")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        # post-send audit failure returns 11 and blocks retry
        self.reset_state()
        world = structured_local_world()
        with mock.patch.object(boundary.SessionAudit, "write_result",
                               side_effect=boundary.PolicyError(
                                   "E_AUDIT_UNAVAILABLE", "audit", "write")):
            rc, out, err = self.run_world(
                world, ["release", "formatcheck", "ready"],
                env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_AUDIT_UNAVAILABLE")
        self.assertEqual(len(world.prompt_calls()), 1)
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(len(world.prompt_calls()), 1)

    def test_release_busy_target_does_not_cancel_or_send(self):
        world = structured_local_world()
        rc, out, err = self._preload_running(world)
        self.assertIsNone(rc)
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 6)
        self.assertEqual(world.prompt_calls(), [])
        rec = self.led.get("aaaaaaaaaaaa")
        self.assertIsNotNone(rec)
        self.assertEqual(rec.get("status"), "running")
        # no audit intent and no egress consumption on busy refusal
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})

    def _preload_running(self, world):
        l = Ledger()
        l.write_running("aaaaaaaaaaaa", token="hao-aaaaaaaaaaaa0000",
                        target="w1:p2", machine=None, wake=None,
                        mode="sentinel", result_path=None, caller=None,
                        target_label="hao-birch-developer", prompt="old",
                        submit_seq=1, submit_state="idle")
        return None, "", ""


class TestCard(EgressCase):
    def test_card_success_canonical_json_audit_and_permissions(self):
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        for key in ("token", "shortid", "next", "role", "tier",
                    "max_lines", "mode", "card_type", "scope", "release_id",
                    "contract_id", "followups_used", "followups_left"):
            self.assertIn(key, data)
        self.assertEqual(data["card_type"], "task")
        self.assertEqual(data["scope"], "checkout")
        self.assertEqual(data["contract_id"], "c-20261221-v1")
        self.assertEqual(data["followups_used"], 0)
        self.assertEqual(data["followups_left"], 2)
        self.assertRegex(data["release_id"], r"^rel-\d{2,}$")
        self.assertEqual(data["mode"], "sentinel")
        prompts = world.prompt_calls()
        self.assertEqual(len(prompts), 1)
        prompt = prompts[0][2]
        self.assertIn(
            f"[EGRESS CARD | type=task | scope=checkout | "
            f"release={data['release_id']} | contract=c-20261221-v1 | "
            f"followups_left=2]", prompt)
        self.assertIn("Goal: Add nil-guard", prompt)
        self.assertIn("Target files: src/checkout/profile.py, "
                      "tests/test_profile.py", prompt)
        self.assertIn("- Keep public response schema unchanged", prompt)
        self.assertIn("- Cover null profile with synthetic unit test", prompt)
        self.assertIn("Synthetic fixture: SYNTHETIC:", prompt)
        audit = self.audit_records()
        self.assertEqual([r["decision"] for r in audit], ["intent", "sent"])
        self.assertEqual([r["route_class"] for r in audit],
                         ["coord_to_untrusted_card",
                          "coord_to_untrusted_card"])
        self.assertEqual([r["action"] for r in audit], ["card", "card"])
        for rec in audit:
            self.assertEqual(tuple(rec.keys()), boundary.AUDIT_FIELDS)
        audit_path = os.path.join(self.control_dir(), "boundary-audit.jsonl")
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(audit_path).st_mode), 0o600)
        est = os.path.join(self.control_dir(), ".boundary-egress")
        self.assertEqual(stat.S_IMODE(os.stat(est).st_mode), 0o600)
        with open(audit_path, encoding="utf-8") as fh:
            raw = fh.read()
        for forbidden in ("nil-guard", "acct_demo", "checkout",
                          "ProjectHelios", "synthetic"):
            self.assertNotIn(forbidden.lower(), raw.lower())

    def test_card_stdin_and_explain_template(self):
        world = structured_local_world()
        stdin = io.StringIO("\n".join(
            f"{key}: {value}" for key, value in TASK_FIELDS) + "\n")
        argv = ["ask", "birch", "--classification", "ordinary",
                "--card", "task", "--card-stdin"]
        rc, out, err = self.run_world(
            world, argv, env=self.coord_env(), stdin_obj=stdin)
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["card_type"], "task")
        self.assertEqual(world.prompt_calls()[0][2].count("Goal: Add nil-guard"),
                         1)
        self.reset_state()
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(EXPLAIN_FIELDS, template="explain"),
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertEqual(data["card_type"], "explain")
        prompt = world.prompt_calls()[0][2]
        self.assertIn(f"[EGRESS CARD | type=explain | scope=checkout | "
                      f"release={data['release_id']} | "
                      f"contract=c-20261221-v1 | followups_left=2]", prompt)
        self.assertIn("Root cause class: null_deref", prompt)
        self.assertIn("- Retry from <CLIENT_A> enters worker before commit "
                      "completes.", prompt)

    def test_shared_deny_term_both_exits_zero_prompt_no_echo(self):
        # release: the same deny term in an approved card is blocked at load
        cfg = base_config()
        cfg["release_tickets"][0]["branches"]["ready"] = (
            "Mention ProjectHelios now.")
        self.write_config(cfg)
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_RELEASE_SCAN")
        self.assertEqual(world.prompt_calls(), [])
        self.assertNotIn("ProjectHelios", out + err)
        self.assertEqual(self.audit_records(), [])
        # card: same deny term and normalized split variants
        self.write_config(base_config())
        self.reset_state()
        for value in ("Mention ProjectHelios now.",
                      "Mention Project Helios now.",
                      "Mention project-helios now."):
            with self.subTest(value=value):
                world = structured_local_world()
                fields = dict(TASK_FIELDS)
                fields["goal"] = value
                rc, out, err = self.run_world(
                    world, self.card_argv(list(fields.items())),
                    env=self.coord_env())
                self.assertEqual(rc, 11)
                payload = self.policy(out)
                self.assertEqual(payload["error_code"],
                                 "E_CONTRACT_DENY_TERM")
                self.assertNotIn("ProjectHelios", out + err)
                self.assertNotIn("Project Helios", out + err)
                self.assertNotIn("project-helios", out + err)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                self.assertEqual(self.audit_records(), [])

    def test_recipient_scope_combination_unapproved_and_scope_errors(self):
        world = structured_local_world()
        fields = dict(TASK_FIELDS)
        fields["scope"] = "auth_middleware"
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items())),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        payload = self.policy(out)
        self.assertEqual(payload["error_code"], "E_CONTRACT_SCOPE")
        self.assertEqual(payload.get("field"), "scope")
        self.assertEqual(payload.get("rule_id"), "recipient_scope_not_approved")
        self.assertNotIn("auth_middleware", out + err)
        # target alder with birch's approved scope is also unapproved
        fields = dict(TASK_FIELDS)
        fields["scope"] = "checkout"
        world2 = structured_local_world()
        rc, out, err = self.run_world(
            world2, self.card_argv(list(fields.items()), target="alder"),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CONTRACT_SCOPE")
        # missing and globally unknown scope
        bad = dict(TASK_FIELDS)
        bad.pop("scope")
        rc, out, err = self.run_world(
            ready_world := structured_local_world(),
            self.card_argv(list(bad.items())), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CARD_SCHEMA")
        bad = dict(TASK_FIELDS)
        bad["scope"] = "unknown_scope"
        rc, out, err = self.run_world(
            structured_local_world(),
            self.card_argv(list(bad.items())), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CONTRACT_SCOPE")
        # recipient not in allowed_recipients
        bad = dict(TASK_FIELDS)
        bad["scope"] = "checkout"
        rc, out, err = self.run_world(
            structured_local_world(),
            self.card_argv(list(bad.items()), target="rowan"),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CONTRACT_SCOPE")
        self.assertEqual(self.policy(out).get("field"), "recipient")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(world2.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])

    def test_group_scope_via_card_cli_rejected(self):
        fields = dict(TASK_FIELDS)
        fields["scope"] = "demoimport"
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items())), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CONTRACT_SCOPE")
        self.assertEqual(world.prompt_calls(), [])

    def test_group_bound_to_release_tickets_not_card_scope(self):
        cfg = base_config()
        cfg["slot_contract"]["allowed_scopes"].append("demoimport")
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.validate_slot_card(
                "task", dict(TASK_FIELDS, scope="demoimport"), "birch", cfg)
        self.assertEqual(ctx.exception.error_code, "E_CONTRACT_SCOPE")

    def test_card_schema_keys_cards_stdin_and_positional_usage(self):
        cases = []
        fields = dict(TASK_FIELDS)
        fields.pop("goal")
        cases.append((list(fields.items()), "E_CARD_SCHEMA", "goal"))
        fields = dict(TASK_FIELDS)
        fields["extra"] = "value"
        cases.append((list(fields.items()), "E_CARD_SCHEMA", "extra"))
        fields = list(TASK_FIELDS) + [("goal", "another")]
        cases.append((fields, "E_CARD_SCHEMA", "goal"))
        for fields, code, field in cases:
            with self.subTest(field=field):
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, self.card_argv(fields), env=self.coord_env())
                self.assertEqual(rc, 11)
                payload = self.policy(out)
                self.assertEqual(payload["error_code"], code)
                self.assertEqual(payload.get("field"), field)
                self.assertEqual(world.prompt_calls(), [])
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(extra=["--card", "decision"]),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CARD_SCHEMA")
        self.assertEqual(world.prompt_calls(), [])
        # malformed -f value
        world = structured_local_world()
        argv = ["ask", "birch", "--classification", "ordinary", "--card",
                "task", "-f", "malformed_without_equals"]
        rc, out, err = self.run_world(world, argv, env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CARD_SCHEMA")
        self.assertNotIn("malformed_without_equals", out + err)
        # positional text in card mode -> usage error, no echo
        world = structured_local_world()
        argv = ["ask", "birch", "--classification", "ordinary", "--card",
                "task", "EXTRA_SECRET_POSITIONAL", "-f", "scope=checkout"]
        rc, out, err = self.run_world(world, argv, env=self.coord_env())
        self.assertEqual(rc, 2)
        self.assertNotIn("EXTRA_SECRET_POSITIONAL", out + err)
        self.assertEqual(world.prompt_calls(), [])
        # --card-stdin malformed line
        world = structured_local_world()
        stdin = io.StringIO("scope: checkout\nSECRET_BAD_LINE\n")
        argv = ["ask", "birch", "--classification", "ordinary", "--card",
                "task", "--card-stdin"]
        rc, out, err = self.run_world(
            world, argv, env=self.coord_env(), stdin_obj=stdin)
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CARD_SCHEMA")
        self.assertNotIn("SECRET_BAD_LINE", out + err)
        self.assertEqual(world.prompt_calls(), [])
        # card flags without --card
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, ["ask", "birch", "task", "-f", "scope=checkout"],
            env=self.coord_env())
        self.assertEqual(rc, 2)
        self.assertEqual(world.prompt_calls(), [])

    def test_card_paths_fixture_and_explain_enum(self):
        for path in ("/abs/path.py", "../secret.py",
                     "src/checkout/../secret.py", "src/other/file.py",
                     "C:\\secret.py", "src\\checkout\\x.py"):
            with self.subTest(path=path):
                fields = dict(TASK_FIELDS)
                fields["target_files"] = path
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, self.card_argv(list(fields.items())),
                    env=self.coord_env())
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_CONTRACT_SCOPE")
                self.assertEqual(self.policy(out).get("field"),
                                 "target_files")
                self.assertEqual(world.prompt_calls(), [])
        fields = dict(TASK_FIELDS)
        fields["fixture"] = "REAL: data"
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items())), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CONTRACT_SCOPE")
        fields = dict(EXPLAIN_FIELDS)
        fields["root_cause_class"] = "other"
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items()), template="explain"),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CONTRACT_SCOPE")
        self.assertEqual(world.prompt_calls(), [])

    def test_card_limits_and_bad_chars(self):
        cases = []
        fields = dict(TASK_FIELDS)
        fields["goal"] = "x" * 161
        cases.append((fields, "task", "E_CARD_LIMIT"))
        fields = dict(TASK_FIELDS)
        fields["constraints"] = "a;b;c;d"
        cases.append((fields, "task", "E_CARD_LIMIT"))
        fields = dict(EXPLAIN_FIELDS)
        fields["mechanism"] = "One. Two. Three."
        cases.append((fields, "explain", "E_CARD_LIMIT"))
        for bad in ("bad\x00char", "bad\x1bchar", "zero\u200bwidth",
                    "bidi\u202etext", "bidi\u2066text", "bom\ufeff",
                    "line1\nline2"):
            fields = dict(TASK_FIELDS)
            fields["goal"] = bad
            cases.append((fields, "task", "E_BAD_CHARS"))
        for fields, template, code in cases:
            with self.subTest(code=code, fields=fields):
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, self.card_argv(list(fields.items()),
                                          template=template),
                    env=self.coord_env())
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"], code)
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                self.assertEqual(self.audit_records(), [])

    def test_card_raw_values_and_whitelist(self):
        cases = [
            ("Handle 123 requests", "E_RAW_VALUE_DENIED"),
            ("Raise amount 12.50 today", "E_RAW_VALUE_DENIED"),
            ("Reduce by 5% today", "E_RAW_VALUE_DENIED"),
            ("Due 2026-12-22 today", "E_RAW_VALUE_DENIED"),
            ("Meet at 10:30 today", "E_RAW_VALUE_DENIED"),
            ("ID 123e4567-e89b-12d3-a456-426614174000",
             "E_RAW_VALUE_DENIED"),
            ("Hash abcdef1234567890", "E_RAW_VALUE_DENIED"),
            ("Fetch http://example.com/x", "E_RAW_VALUE_DENIED"),
            ("Contact user@example.com", "E_RAW_VALUE_DENIED"),
            ("Connect 192.168.1.20", "E_RAW_VALUE_DENIED"),
            ("Read corp.internal now", "E_RAW_VALUE_DENIED"),
            ("Read secrets/key.txt now", "E_RAW_VALUE_DENIED"),
        ]
        for value, code in cases:
            with self.subTest(value=value):
                fields = dict(TASK_FIELDS)
                fields["goal"] = value
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, self.card_argv(list(fields.items())),
                    env=self.coord_env())
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"], code)
                self.assertNotIn(value, out + err)
                self.assertEqual(world.prompt_calls(), [])
        fields = dict(TASK_FIELDS)
        fields["goal"] = "Return HTTP 403 for denied requests."
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items())), env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertIn("HTTP 403", world.prompt_calls()[0][2])

    def test_card_secret_and_pii_zero_echo(self):
        fields = dict(TASK_FIELDS)
        fields["goal"] = "Use password=supersecretvalue now."
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items())), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_SECRET_REF_ONLY")
        self.assertNotIn("supersecretvalue", out + err)
        self.assertEqual(world.prompt_calls(), [])
        cfg = base_config()
        cfg["slot_contract"]["no_raw_numbers"] = False
        self.write_config(cfg)
        self.reset_state()
        fields = dict(TASK_FIELDS)
        fields["goal"] = "Call 13800138000 today."
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items())), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_OUTPUT_LEAK")
        self.assertNotIn("13800138000", out + err)
        self.assertEqual(world.prompt_calls(), [])

    def test_followup_budget_and_thread_revision_no_reset(self):
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, err)
        first = json.loads(out.strip())
        rid = first["release_id"]
        self.assertEqual((first["followups_used"], first["followups_left"]),
                         (0, 2))
        self.finish_task(world, first["token"], "Done.")
        for idx in (1, 2):
            rc, out, err = self.run_world(
                world, self.card_argv(extra=["--thread", rid]),
                env=self.coord_env())
            self.assertEqual(rc, 0, err)
            data = json.loads(out.strip())
            self.assertEqual(data["release_id"], rid)
            self.assertEqual(data["followups_used"], idx)
            self.assertEqual(data["followups_left"], 2 - idx)
            self.finish_task(world, data["token"], "Done.")
        self.assertEqual(len(world.prompt_calls()), 3)
        rc, out, err = self.run_world(
            world, self.card_argv(extra=["--thread", rid]),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_BUDGET_EXHAUSTED")
        self.assertEqual(len(world.prompt_calls()), 3)
        # revision update doesn't reset; new thread/same scope doesn't reset
        cfg = base_config()
        cfg["revision"] = 2
        cfg["expires_at"] = "2099-01-01T00:00:00Z"
        self.write_config(cfg)
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_BUDGET_EXHAUSTED")
        self.assertEqual(len(world.prompt_calls()), 3)
        # switching to an unknown thread does not reset the exhausted quota
        rc, out, err = self.run_world(
            world, self.card_argv(extra=["--thread", "rel-unknown"]),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_BUDGET_EXHAUSTED")
        self.assertEqual(len(world.prompt_calls()), 3)

    def test_new_thread_same_scope_does_not_reset_release_budget(self):
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        rid = data["release_id"]
        self.finish_task(world, data["token"], "Done.")
        rc, out, err = self.run_world(
            world, self.card_argv(extra=["--thread", rid]),
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.finish_task(world, json.loads(out.strip())["token"], "Done.")
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.finish_task(world, json.loads(out.strip())["token"], "Done.")
        self.assertEqual(len(world.prompt_calls()), 3)
        rc, out, err = self.run_world(
            world, self.card_argv(extra=["--thread", rid]),
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_BUDGET_EXHAUSTED")
        self.assertEqual(len(world.prompt_calls()), 3)

    def test_no_bypass_flags_env_and_revalidation(self):
        fields = dict(TASK_FIELDS)
        fields["goal"] = "Mention ProjectHelios now."
        for extra, env in (
            (["--as-human"], {}),
            ([], {"HAO_SKIP_SCAN": "1"}),
            (["--as-human"], {"HAO_BOUNDARY_SKIP_SCAN": "1"}),
        ):
            with self.subTest(extra=extra, env=env):
                world = structured_local_world()
                rc, out, err = self.run_world(
                    world, self.card_argv(list(fields.items()),
                                          extra=extra),
                    env=self.coord_env(**env))
                self.assertEqual(rc, 11)
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_CONTRACT_DENY_TERM")
                self.assertNotIn("ProjectHelios", out + err)
                self.assertEqual(world.prompt_calls(), [])
        # --force is not an accepted ask flag and never echoes input
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(extra=["--force"]),
            env=self.coord_env())
        self.assertEqual(rc, 2)
        self.assertEqual(world.prompt_calls(), [])
        # after a rewrite the full validation runs again on every call
        self.reset_state()
        world = structured_local_world()
        ok = dict(TASK_FIELDS)
        rc, out, err = self.run_world(
            world, self.card_argv(list(ok.items())), env=self.coord_env())
        self.assertEqual(rc, 0, err)
        rc, out, err = self.run_world(
            world, self.card_argv(list(fields.items())), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_CONTRACT_DENY_TERM")
        self.assertEqual(len(world.prompt_calls()), 1)

    def test_card_route_guards_and_bare_exits(self):
        world = structured_local_world()
        # untrusted caller cannot use the coordinator card exit
        rc, out, err = self.run_world(
            world, self.card_argv(), env={"HERDR_PANE_ID": "w1:p2"})
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])
        # coordinator bare ask/say to low side
        rc, out, err = self.run_world(
            world, ["ask", "birch", "plain task", "--classification",
                    "ordinary"], env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_CARD_REQUIRED")
        rc, out, err = self.run_world(
            world, ["say", "birch", "hello", "--classification", "ordinary"],
            env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(world.prompt_calls(), [])

    def test_card_busy_working_target_refused_zero_state(self):
        world = structured_local_world()
        world.agent_status[(None, "w1:p2")] = "working"
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 6)
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.egress_state(), {})
        self.assertEqual(self.audit_records(), [])

    def test_card_audit_failure_zero_prompt(self):
        os.makedirs(self.control_dir(), mode=0o700, exist_ok=True)
        os.chmod(self.control_dir(), 0o700)
        audit = os.path.join(self.control_dir(), "boundary-audit.jsonl")
        with open(audit, "w", encoding="utf-8") as fh:
            fh.write("")
        os.chmod(audit, 0o644)
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_AUDIT_UNAVAILABLE")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        os.chmod(audit, 0o600)
        self.reset_state()
        world = structured_local_world()
        with mock.patch.object(boundary.SessionAudit, "write_intent",
                               side_effect=boundary.PolicyError(
                                   "E_AUDIT_UNAVAILABLE", "audit", "write")):
            rc, out, err = self.run_world(
                world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 11)
        self.assertEqual(self.policy(out)["error_code"],
                         "E_AUDIT_UNAVAILABLE")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.egress_state(), {})

    def test_card_stale_or_bad_config_zero_prompt(self):
        for setup in ("missing", "mode", "expired"):
            self.reset_state()
            world = structured_local_world()
            env = self.coord_env()
            if setup == "missing":
                env["HAO_EGRESS_CONFIG"] = None
            elif setup == "mode":
                os.chmod(self.conf_path, 0o640)
            else:
                cfg = base_config()
                cfg["expires_at"] = "2020-01-01T00:00:00Z"
                self.write_config(cfg)
            rc, out, err = self.run_world(
                world, self.card_argv(), env=env)
            self.assertEqual(rc, 11)
            self.assertEqual(self.policy(out)["error_code"],
                             "E_CONTRACT_INVALID")
            self.assertEqual(world.prompt_calls(), [])
            self.assertEqual(self.all_records(), [])
            self.assertEqual(self.audit_records(), [])
            os.chmod(self.conf_path, 0o600)
            self.write_config(base_config())

    def test_concurrent_release_processes_one_card(self):
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir, mode=0o700)
        log_path = os.path.join(self.tmp.name, "calls.jsonl")
        fake = os.path.join(bindir, "herdr")
        script = f'''#!{sys.executable}
import json, os, sys, time
args = sys.argv[1:]
calls = os.environ.get("HAO_TEST_CALL_LOG")
def log(obj):
    if calls:
        with open(calls, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(obj) + "\\n")
panes = {json.dumps([
    {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
     "agent": "agent", "workspace_id": "w1",
     "terminal_id": "term-w1_p1",
     "agent_session": {"source": "herdr:agent", "agent": "agent",
                       "kind": "id", "value": "sess-w1_p1"}},
    {"pane_id": "w1:p2", "label": "hao-birch-developer",
     "agent": "agent", "workspace_id": "w1"},
])}
agents = {json.dumps([
    {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
    {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
])}
if args[:3] == ["machine", "list", "--json"]:
    print(json.dumps({{"result": {{"machines": []}}}}))
elif args[:2] == ["pane", "list"]:
    print(json.dumps({{"result": {{"panes": panes}}}}))
elif args[:2] == ["agent", "list"]:
    print(json.dumps({{"result": {{"agents": agents}}}}))
elif args[:2] == ["pane", "get"]:
    p = next((x for x in panes if x["pane_id"] == args[2]), None)
    if p is None:
        print(json.dumps({{"error": {{"code": "pane_not_found"}}}}))
        sys.exit(1)
    print(json.dumps({{"result": {{"pane": p}}}}))
elif args[:2] == ["agent", "get"]:
    a = next((x for x in agents if x["pane_id"] == args[2]), None)
    if a is None:
        print(json.dumps({{"error": {{"code": "agent_not_found"}}}}))
        sys.exit(1)
    print(json.dumps({{"result": {{"agent": {{"name": a["name"],
          "agent_status": "idle", "state_change_seq": 1}}}}}}))
elif args[:2] == ["pane", "layout"]:
    pane = args[args.index("--pane") + 1] if "--pane" in args else "w1:p2"
    print(json.dumps({{"result": {{"layout": {{"panes": [
        {{"pane_id": pane, "rect": {{"width": 100}}}}]}}}}}}))
elif args[:2] == ["agent", "prompt"]:
    log({{"cmd": "prompt", "pane": args[2]}})
    time.sleep(0.4)
    print(json.dumps({{"result": {{}}}}))
elif args[:2] == ["pane", "read"]:
    print(json.dumps({{"result": {{"read": {{"text": chr(0x276f) + chr(10)}}}}}}))
else:
    print(json.dumps({{"result": {{}}}}))
'''
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write(script)
        os.chmod(fake, 0o755)
        hao_script = os.path.join(os.path.dirname(__file__), "..", "..",
                                  "hao", "scripts", "hao")
        env = {
            "PATH": bindir + os.pathsep + "/usr/bin:/bin",
            "HAO_STATE_DIR": self.state,
            "HAO_TRUST_DIR": self.trust_root,
            "HAO_TRUST_DOMAIN": "local",
            "HAO_EGRESS_CONFIG": self.conf_path,
            "HERDR_PANE_ID": "w1:p1",
            "HAO_TEST_CALL_LOG": log_path,
        }
        structured_local_world()
        procs = [subprocess.Popen(
            [sys.executable, hao_script, "release", "formatcheck", "ready"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=env) for _ in range(2)]
        results = [p.communicate(timeout=20) + (p.returncode,)
                   for p in procs]
        rcs = sorted(r[2] for r in results)
        self.assertEqual(rcs, [0, 11], results)
        failed = [r for r in results if r[2] == 11][0]
        self.assertEqual(json.loads(failed[0].strip().splitlines()[-1])
                         ["error_code"], "E_RELEASE_STATE")
        with open(log_path, encoding="utf-8") as fh:
            calls = [json.loads(ln) for ln in fh if ln.strip()]
        self.assertEqual(len([c for c in calls if c["cmd"] == "prompt"]), 1)


class TestReviewRegressions(EgressCase):
    def recipient_card_world(self, local_birch=True, machine_raw=None):
        world = structured_local_world()
        if not local_birch:
            world.panes[None] = [p for p in world.panes[None]
                                 if p["pane_id"] != "w1:p2"]
            world.agents[None] = [a for a in world.agents[None]
                                  if a["pane_id"] != "w1:p2"]
        world.profiles = [{"id": "lab", "label": "lab", "enabled": True}]
        world.panes["lab"] = [
            {"pane_id": "w9:p2", "label": "hao-birch-developer",
             "agent": "agent", "cwd": "repo"}]
        world.agents["lab"] = [
            {"pane_id": "w9:p2", "name": "birch",
             "agent_status": "idle"}]
        orig = world.fake

        def fake(args, machine=None, _orig=orig, _world=world):
            if args[:3] == ["machine", "list", "--json"]:
                if machine_raw is not None:
                    return 0, machine_raw, ""
                return 0, json.dumps(_world.profiles), ""
            return _orig(args, machine)

        world.fake = fake
        return world

    def test_card_recipient_resolution_matches_release_uniqueness(self):
        cases = [
            ("ambiguous_local_name", True, []),
            ("ambiguous_machine_name", True, ["--machine", "lab"]),
            ("ambiguous_local_pane", True, ["target_pane"]),
            ("unique_remote", False, ["--machine", "lab"]),
        ]
        for name, local_birch, extra in cases:
            with self.subTest(case=name):
                self.reset_state()
                world = self.recipient_card_world(local_birch=local_birch)
                if extra == ["target_pane"]:
                    argv = self.card_argv(target="w1:p2")
                else:
                    argv = self.card_argv(extra=extra)
                rc, out, err = self.run_world(
                    world, argv, env=self.coord_env())
                if name == "unique_remote":
                    self.assertEqual(rc, 0, (out, err))
                    calls = world.prompt_calls()
                    self.assertEqual(len(calls), 1)
                    self.assertEqual((calls[0][0], calls[0][1]),
                                     ("lab", "w9:p2"))
                else:
                    self.assertEqual(rc, 6, (out, err))
                    self.assertEqual(world.prompt_calls(), [])
                    self.assertEqual(self.all_records(), [])
                    self.assertEqual(self.audit_records(), [])
                    self.assertEqual(self.egress_state(), {})
        with self.subTest(case="machine_list_malformed"):
            self.reset_state()
            world = self.recipient_card_world(
                local_birch=True, machine_raw="{bad json")
            rc, out, err = self.run_world(
                world, self.card_argv(), env=self.coord_env())
            self.assertEqual(rc, 8, (out, err))
            self.assertEqual(world.prompt_calls(), [])
            self.assertEqual(self.all_records(), [])
            self.assertEqual(self.audit_records(), [])
            self.assertEqual(self.egress_state(), {})

    def display_selector_world(self, local_birch=False):
        world = structured_local_world()
        if not local_birch:
            world.panes[None] = [
                p for p in world.panes[None] if p["pane_id"] != "w1:p2"]
            world.agents[None] = [
                a for a in world.agents[None] if a["pane_id"] != "w1:p2"]
        world.profiles = [
            {"id": "lab-id", "label": "display", "enabled": True}]
        world.panes["lab-id"] = [
            {"pane_id": "w9:p2", "label": "hao-birch-developer",
             "agent": "agent", "cwd": "repo"}]
        world.agents["lab-id"] = [
            {"pane_id": "w9:p2", "name": "birch",
             "agent_status": "idle"}]
        orig = world.fake

        def fake(args, machine=None, _orig=orig, _world=world):
            if args[:3] == ["machine", "list", "--json"]:
                return 0, json.dumps(_world.profiles), ""
            if machine == "display":
                machine = "lab-id"
            return _orig(args, machine)

        world.fake = fake
        return world

    def test_card_explicit_machine_selector_accepts_id_and_display_label(self):
        for spelling in ("lab-id", "display"):
            with self.subTest(spelling=spelling):
                self.reset_state()
                world = self.display_selector_world()
                rc, out, err = self.run_world(
                    world,
                    self.card_argv(extra=["--machine", spelling]),
                    env=self.coord_env())
                self.assertEqual(rc, 0, (out, err))
                calls = world.prompt_calls()
                self.assertEqual(len(calls), 1)
                self.assertEqual((calls[0][0], calls[0][1]),
                                 ("lab-id", "w9:p2"))
        with self.subTest(case="true_recipient_ambiguity"):
            self.reset_state()
            world = self.display_selector_world(local_birch=True)
            rc, out, err = self.run_world(
                world,
                self.card_argv(extra=["--machine", "display"]),
                env=self.coord_env())
            self.assertEqual(rc, 6, (out, err))
            self.assertEqual(world.prompt_calls(), [])
            self.assertEqual(self.all_records(), [])
            self.assertEqual(self.audit_records(), [])
            self.assertEqual(self.egress_state(), {})

    def test_card_stdin_revalidates_live_identity_before_quota(self):
        class SwappingStdin(io.StringIO):
            def read(self, *args, **kwargs):
                world.pane("w1:p2")["label"] = "hao-rowan-developer"
                world.agent("w1:p2")["name"] = "rowan"
                return super().read(*args, **kwargs)

        self.reset_state()
        world = structured_local_world()
        stdin = SwappingStdin("\n".join(
            f"{key}: {value}" for key, value in TASK_FIELDS) + "\n")
        rc, out, err = self.run_world(
            world,
            ["ask", "birch", "--classification", "ordinary",
             "--card", "task", "--card-stdin"],
            env=self.coord_env(), stdin_obj=stdin)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_TRUST_BINDING")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        # A swap that happens while the ledger lock is held is also refused
        # by busy_check with no quota, audit, or task record written.
        self.reset_state()
        world = structured_local_world()
        orig_pairs = hao._collect_card_pairs
        swapped = {"done": False}

        def swap_pairs(card_fields, stdin_text):
            if not swapped["done"]:
                swapped["done"] = True
                world.pane("w1:p2")["label"] = "hao-rowan-developer"
                world.agent("w1:p2")["name"] = "rowan"
            return orig_pairs(card_fields, stdin_text)

        with mock.patch.object(hao, "_collect_card_pairs",
                               side_effect=swap_pairs):
            rc, out, err = self.run_world(
                world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_TRUST_BINDING")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        # A changed non-empty agent identity field (id/agent_id/pid/name/...)
        # is refused even when the pane label and agent name stay unchanged.
        self.reset_state()
        world = structured_local_world()
        ident = {"id": "inst-a", "agent_id": "ag-a", "pid": 111}
        orig_fake = world.fake

        def fake_with_identity(args, machine=None, _orig=orig_fake):
            rc, out, err = _orig(args, machine)
            if args[:2] == ["agent", "get"] and args[2] == "w1:p2":
                data = json.loads(out)
                data["result"]["agent"].update(ident)
                out = json.dumps(data)
            return rc, out, err

        world.fake = fake_with_identity

        class SwappingIdentity(io.StringIO):
            def read(self, *args, **kwargs):
                ident.update({"id": "inst-b", "agent_id": "ag-b", "pid": 222})
                return super().read(*args, **kwargs)

        stdin = SwappingIdentity("\n".join(
            f"{key}: {value}" for key, value in TASK_FIELDS) + "\n")
        rc, out, err = self.run_world(
            world,
            ["ask", "birch", "--classification", "ordinary",
             "--card", "task", "--card-stdin"],
            env=self.coord_env(), stdin_obj=stdin)
        self.assertEqual(rc, 11, (out, err))
        self.assertEqual(self.policy(out)["error_code"], "E_TRUST_BINDING")
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        # Unchanged identity still delivers exactly once and consumes quota.
        self.reset_state()
        world = structured_local_world()
        stdin = io.StringIO("\n".join(
            f"{key}: {value}" for key, value in TASK_FIELDS) + "\n")
        rc, out, err = self.run_world(
            world,
            ["ask", "birch", "--classification", "ordinary",
             "--card", "task", "--card-stdin"],
            env=self.coord_env(), stdin_obj=stdin)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(world.prompt_calls()), 1)
        usage = self.egress_state()["scope_usage"]["birch:checkout"]
        self.assertEqual(usage["releases_used"], 1)

    def test_card_final_busy_identity_response_is_checked(self):
        for case in ("renamed", "new_instance", "agent_missing"):
            with self.subTest(case=case):
                self.reset_state()
                world = structured_local_world()
                orig_fake = world.fake
                seen = {"agent_get": 0}

                def fake(args, machine=None, _orig=orig_fake, _case=case,
                         _seen=seen):
                    if args[:2] == ["agent", "get"] and args[2] == "w1:p2":
                        _seen["agent_get"] += 1
                        if _case == "agent_missing" and \
                                _seen["agent_get"] == 2:
                            return 1, "", '{"error":{"code":"agent_not_found"}}'
                        rc, out, err = _orig(args, machine)
                        data = json.loads(out)
                        if _case == "new_instance":
                            data["result"]["agent"].update(
                                {"id": "inst-a", "agent_id": "ag-a", "pid": 111})
                        if _seen["agent_get"] == 2:
                            if _case == "renamed":
                                data["result"]["agent"]["name"] = "rowan"
                            elif _case == "new_instance":
                                data["result"]["agent"].update(
                                    {"id": "inst-b", "agent_id": "ag-b",
                                     "pid": 222})
                        return rc, json.dumps(data), err
                    return _orig(args, machine)

                world.fake = fake
                rc, out, err = self.run_world(
                    world, self.card_argv(), env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_TRUST_BINDING")
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.all_records(), [])
                self.assertEqual(self.audit_records(), [])
                self.assertEqual(self.egress_state(), {})
        # The last verified agent response supplies both identity and
        # seq/status; no extra agent get runs after it.
        self.reset_state()
        world = structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        target_gets = [a for a in world.calls_for(["agent", "get"])
                       if a[2] == "w1:p2"]
        self.assertEqual(len(target_gets), 2)
        self.assertEqual(len(world.prompt_calls()), 1)
        rec = self.all_records()[0]
        self.assertEqual(rec["submit_seq"], 1)
        self.assertEqual(rec["submit_state"], "idle")
        usage = self.egress_state()["scope_usage"]["birch:checkout"]
        self.assertEqual(usage["releases_used"], 1)

    def test_card_historical_alias_and_fallback_records_occupy_seat(self):
        sid = "aaaaaaaaaaaa"
        token = "hao-" + sid + "bbbb"
        # Seeded legacy records with either spelling occupy the same seat.
        for name, stored, card_machine in (
                ("alias_to_canonical", "display", "lab-id"),
                ("canonical_to_alias", "lab-id", "display")):
            with self.subTest(case=name):
                self.reset_state()
                world = self.display_selector_world()
                self.led.write_running(
                    sid, token=token, target="w9:p2", machine=stored,
                    mode="sentinel", target_label="hao-birch-developer")
                path = os.path.join(self.state, sid + ".json")
                with open(path, "rb") as fh:
                    before = fh.read()
                rc, out, err = self.run_world(
                    world,
                    self.card_argv(extra=["--machine", card_machine]),
                    env=self.coord_env())
                self.assertEqual(rc, 6, (out, err))
                self.assertIn("busy", (out + err).lower())
                with open(path, "rb") as fh:
                    self.assertEqual(fh.read(), before)
                self.assertEqual(self.led.get(sid)["status"], "running")
                self.assertEqual(world.prompt_calls(), [])
                self.assertEqual(self.audit_records(), [])
                self.assertEqual(self.egress_state(), {})
        # A record written by the ordinary compatibility fallback when the
        # inventory is unavailable also blocks both selector directions once
        # the inventory is available again.
        for name, fallback_machine, card_machine in (
                ("fallback_alias_to_canonical", "display", "lab-id"),
                ("fallback_canonical_to_alias", "lab-id", "display")):
            with self.subTest(case=name):
                self.reset_state()
                world = self.display_selector_world()
                orig_fake = world.fake

                def broken(args, machine=None, _orig=orig_fake):
                    if args[:3] == ["machine", "list", "--json"]:
                        return 8, "", "herdr unavailable"
                    return _orig(args, machine)

                world.fake = broken
                rc, out, err = self.run_world(
                    world,
                    ["ask", "w9:p2", "ordinary fallback task",
                     "--machine", fallback_machine, "--json"],
                    env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": None})
                self.assertEqual(rc, 0, (out, err))
                fallback_sid = json.loads(out.strip())["shortid"]
                rec = self.led.get(fallback_sid)
                self.assertEqual(rec["machine"], fallback_machine)
                self.assertEqual(rec["status"], "running")
                path = os.path.join(self.state, fallback_sid + ".json")
                with open(path, "rb") as fh:
                    before = fh.read()
                prompts_before = len(world.prompt_calls())
                world.fake = orig_fake
                rc, out, err = self.run_world(
                    world,
                    self.card_argv(extra=["--machine", card_machine]),
                    env=self.coord_env())
                self.assertEqual(rc, 6, (out, err))
                self.assertIn("busy", (out + err).lower())
                with open(path, "rb") as fh:
                    self.assertEqual(fh.read(), before)
                self.assertEqual(self.led.get(fallback_sid)["status"],
                                 "running")
                self.assertEqual(len(world.prompt_calls()), prompts_before)
                self.assertEqual(self.audit_records(), [])
                self.assertEqual(self.egress_state(), {})

    def test_card_machine_reservation_groups_share_seat(self):
        groups = (
            ("id_id", "lab-id", "lab-id"),
            ("display_display", "display", "display"),
            ("id_display", "lab-id", "display"),
            ("display_id", "display", "lab-id"),
        )
        for name, first, second in groups:
            with self.subTest(case=name):
                self.reset_state()
                world = self.display_selector_world()
                rc, out, err = self.run_world(
                    world,
                    self.card_argv(extra=["--machine", first]),
                    env=self.coord_env())
                self.assertEqual(rc, 0, (out, err))
                first_sid = json.loads(out.strip())["shortid"]
                recs = self.all_records()
                running = [r for r in recs if r.get("status") == "running"]
                self.assertEqual(len(running), 1, recs)
                self.assertEqual(running[0]["machine"], "lab-id")
                for query in ("display", "lab-id"):
                    rc, out, err = self.run_world(
                        world,
                        ["status", "w9:p2", "--machine", query, "--json"],
                        env=self.coord_env())
                    self.assertEqual(rc, 0, (out, err))
                    status = json.loads(out.strip())
                    self.assertEqual(status["machine"], "lab-id")
                    self.assertIn(first_sid,
                                  [t["shortid"]
                                   for t in status["tasks"]["running"]])
                rc, out, err = self.run_world(
                    world,
                    self.card_argv(extra=["--machine", second]),
                    env=self.coord_env())
                self.assertEqual(rc, 6, (out, err))
                self.assertIn("busy", (out + err).lower())
                recs = self.all_records()
                running = [r for r in recs if r.get("status") == "running"]
                self.assertEqual(len(running), 1, recs)
                self.assertEqual(running[0]["machine"], "lab-id")
                self.assertEqual(len(world.prompt_calls()), 1)
                usage = self.egress_state()["scope_usage"]["birch:checkout"]
                self.assertEqual(usage["releases_used"], 1)

    def test_card_same_display_name_different_ids_ambiguous(self):
        profiles = [
            {"id": "lab-a", "label": "shared", "enabled": True},
            {"id": "lab-b", "label": "shared", "enabled": True},
        ]

        def make_world(local_birch=False):
            world = structured_local_world()
            if not local_birch:
                world.panes[None] = [
                    p for p in world.panes[None] if p["pane_id"] != "w1:p2"]
                world.agents[None] = [
                    a for a in world.agents[None] if a["pane_id"] != "w1:p2"]
            world.profiles = profiles
            for mid, pane in (("lab-a", "w2:p2"), ("lab-b", "w3:p2")):
                world.panes[mid] = [
                    {"pane_id": pane, "label": "hao-birch-developer",
                     "agent": "agent", "cwd": "repo"}]
                world.agents[mid] = [
                    {"pane_id": pane, "name": "birch",
                     "agent_status": "idle"}]
            orig = world.fake

            def fake(args, machine=None, _orig=orig, _world=world):
                if args[:3] == ["machine", "list", "--json"]:
                    return 0, json.dumps(_world.profiles), ""
                return _orig(args, machine)
            world.fake = fake
            return world

        world = make_world()
        rc, out, err = self.run_world(
            world, self.card_argv(extra=["--machine", "shared"]),
            env=self.coord_env())
        self.assertEqual(rc, 8, (out, err))
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})
        self.reset_state()
        world = make_world(local_birch=True)
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 6, (out, err))
        self.assertEqual(world.prompt_calls(), [])
        self.assertEqual(self.all_records(), [])
        self.assertEqual(self.audit_records(), [])
        self.assertEqual(self.egress_state(), {})

    def sensitive_world(self):
        return structured_local_world(extra_panes=[
            {"pane_id": "w1:p5",
             "label": "hao-raven-analyst-#trusted",
             "agent": "agent", "cwd": "repo"}], extra_agents=[
            {"pane_id": "w1:p5", "name": "raven",
             "agent_status": "idle"}])

    def initial_frozen_config(self):
        cfg = base_config()
        cfg["high_side_inputs"]["allowed_intents"] = ["inspect_failure"]
        cfg["release_tickets"].append({
            "id": "secondcard", "recipient": "birch",
            "group": "secondgroup", "slot": 2,
            "body": "Second approved body."})
        return cfg

    def sensitive_argv(self, intent="inspect_failure"):
        return ["ask", "w1:p5", "--classification", "sensitive",
                "--intent", intent,
                "--ref", "ref://lab-readonly/demo-batch-07", "--json"]

    def activate_with_release(self):
        self.reset_state()
        cfg = self.initial_frozen_config()
        self.write_config(cfg)
        world = self.sensitive_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        tok = json.loads(out.strip())["token"]
        self.finish_task(world, tok, "Done.")
        return cfg, world

    def activate_with_sensitive(self):
        self.reset_state()
        cfg = self.initial_frozen_config()
        self.write_config(cfg)
        world = self.sensitive_world()
        rc, out, err = self.run_world(
            world, self.sensitive_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        tok = json.loads(out.strip())["token"]
        rc, out, err = self.run_world(
            world, ["done", tok, "--json"], env=self.coord_env())
        self.assertEqual(rc, 0, (out, err))
        return cfg, world

    def test_sensitive_dispatch_checks_frozen_session_config_revision(self):
        with self.subTest(case="release_expanded_intents"):
            cfg, world = self.activate_with_release()
            prompts_before = len(world.prompt_calls())
            records_before = len(self.all_records())
            audit_before = len(self.audit_records())
            new = json.loads(json.dumps(cfg))
            new["revision"] = 2
            new["high_side_inputs"]["allowed_intents"].append(
                "analyze_duplicate_writes")
            self.write_config(new)
            for intent in ("inspect_failure", "analyze_duplicate_writes"):
                with self.subTest(intent=intent):
                    rc, out, err = self.run_world(
                        world, self.sensitive_argv(intent),
                        env=self.coord_env())
                    self.assertEqual(rc, 11, (out, err))
                    payload = self.policy(out)
                    self.assertEqual(payload["error_code"],
                                     "E_CONTRACT_INVALID")
                    self.assertEqual(payload.get("rule_id"), "frozen")
            self.assertEqual(len(world.prompt_calls()), prompts_before)
            self.assertEqual(len(self.all_records()), records_before)
            self.assertEqual(len(self.audit_records()), audit_before)
            self.assertEqual(self.egress_state()["config"]["revision"], 1)
        for variant in ("expanded_intents", "extended_expiry"):
            with self.subTest(case="sensitive_first_" + variant):
                cfg, world = self.activate_with_sensitive()
                prompts_before = len(world.prompt_calls())
                records_before = len(self.all_records())
                audit_before = len(self.audit_records())
                self.assertEqual(self.egress_state()["config"]["revision"], 1)
                new = json.loads(json.dumps(cfg))
                new["revision"] = 2
                if variant == "expanded_intents":
                    new["high_side_inputs"]["allowed_intents"].append(
                        "analyze_duplicate_writes")
                    ask_intent = "analyze_duplicate_writes"
                else:
                    new["expires_at"] = "2099-12-23T00:00:00Z"
                    ask_intent = "inspect_failure"
                self.write_config(new)
                rc, out, err = self.run_world(
                    world, self.sensitive_argv(ask_intent),
                    env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(self.policy(out)["error_code"],
                                 "E_CONTRACT_INVALID")
                rc, out, err = self.run_world(
                    world, ["release", "formatcheck", "ready"],
                    env=self.coord_env())
                self.assertEqual(rc, 11, (out, err))
                self.assertEqual(len(world.prompt_calls()), prompts_before)
                self.assertEqual(len(self.all_records()), records_before)
                self.assertEqual(len(self.audit_records()), audit_before)
                self.assertEqual(self.egress_state()["config"]["revision"], 1)
        with self.subTest(case="withdrawal_shortened"):
            cfg, world = self.activate_with_release()
            prompts_before = len(world.prompt_calls())
            records_before = len(self.all_records())
            audit_before = len(self.audit_records())
            new = json.loads(json.dumps(cfg))
            new["revision"] = 2
            new["expires_at"] = "2098-01-01T00:00:00Z"
            new["release_tickets"] = [
                t for t in new["release_tickets"]
                if t["id"] == "formatcheck"]
            self.write_config(new)
            rc, out, err = self.run_world(
                world, self.sensitive_argv(), env=self.coord_env())
            self.assertEqual(rc, 0, (out, err))
            calls = world.prompt_calls()
            self.assertEqual(len(calls), prompts_before + 1)
            self.assertEqual(calls[-1][1], "w1:p5")
            self.assertEqual(len(self.all_records()), records_before + 1)
            self.assertEqual(len(self.audit_records()), audit_before + 2)
            state = self.egress_state()
            self.assertEqual(state["config"]["revision"], 2)
            self.assertEqual(state["config"]["expires_at"],
                             "2098-01-01T00:00:00Z")
            self.assertEqual(state["tickets"]["secondcard"]["status"],
                             "withdrawn")
            self.assertEqual(state["slots"]["birch"]["2"]["status"],
                             "withdrawn")
        with self.subTest(case="withdrawal_slot_gap"):
            cfg, world = self.activate_with_release()
            new = json.loads(json.dumps(cfg))
            new["revision"] = 2
            new["release_tickets"] = [
                t for t in new["release_tickets"]
                if t["id"] == "secondcard"]
            self.write_config(new)
            rc, out, err = self.run_world(
                world, self.sensitive_argv(), env=self.coord_env())
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(self.egress_state()["config"]["revision"], 2)
        with self.subTest(case="blocked_session"):
            cfg, world = self.activate_with_release()
            prompts_before = len(world.prompt_calls())
            records_before = len(self.all_records())
            audit_before = len(self.audit_records())
            state_path = os.path.join(self.control_dir(), ".boundary-egress")
            with open(state_path, encoding="utf-8") as fh:
                state = json.load(fh)
            state["blocked"] = "audit_pending"
            with open(state_path, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
            os.chmod(state_path, 0o600)
            rc, out, err = self.run_world(
                world, self.sensitive_argv(), env=self.coord_env())
            self.assertEqual(rc, 11, (out, err))
            self.assertEqual(self.policy(out)["error_code"],
                             "E_RELEASE_STATE")
            self.assertEqual(len(world.prompt_calls()), prompts_before)
            self.assertEqual(len(self.all_records()), records_before)
            self.assertEqual(len(self.audit_records()), audit_before)


if __name__ == "__main__":
    unittest.main()
