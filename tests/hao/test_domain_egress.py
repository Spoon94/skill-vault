"""Issue #48 Wave 2: enhanced egress policy, quota, audit and L1 lock in D."""

import contextlib
import json
import os
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_egress as E

hao = E.hao
Ledger = E.Ledger
boundary = E.boundary

AUDIT_CONTROL_NAMES = ("boundary-audit.jsonl", ".boundary-egress",
                       ".boundary.lock")


class DomainEgressCase(unittest.TestCase):
    setUp = E.EgressCase.setUp
    tearDown = E.EgressCase.tearDown
    write_config = E.EgressCase.write_config
    reset_state = E.EgressCase.reset_state
    run_world = E.EgressCase.run_world
    coord_env = E.EgressCase.coord_env
    policy = E.EgressCase.policy
    all_records = E.EgressCase.all_records
    card_argv = E.EgressCase.card_argv
    finish_task = E.EgressCase.finish_task

    def control_dir(self):
        return os.path.join(
            self.trust_root,
            self.base_env.get("HAO_TRUST_DOMAIN", "local"))

    def control_path(self, name):
        return os.path.join(self.control_dir(), name)

    def state2_path(self):
        return os.path.join(self.tmp.name, "t2", "hao", "tasks")

    def task_json_names(self, state):
        if not os.path.isdir(state):
            return []
        return sorted(fn for fn in os.listdir(state) if fn.endswith(".json"))

    def egress_state(self):
        path = self.control_path(".boundary-egress")
        if not os.path.exists(path):
            return {}
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def audit_records(self):
        path = self.control_path("boundary-audit.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(ln) for ln in fh if ln.strip()]

    @contextlib.contextmanager
    def mode_env(self, state, trust_root=None, domain="local", egress=None):
        keys = ("HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
                "HAO_EGRESS_CONFIG", "HERDR_PANE_ID")
        saved = {k: os.environ.get(k) for k in keys}
        try:
            os.environ["HAO_STATE_DIR"] = state
            os.environ["HAO_TRUST_DIR"] = trust_root or self.trust_root
            os.environ["HAO_TRUST_DOMAIN"] = domain
            os.environ.pop("HERDR_PANE_ID", None)
            if egress is None:
                os.environ.pop("HAO_EGRESS_CONFIG", None)
            else:
                os.environ["HAO_EGRESS_CONFIG"] = egress
            yield
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def sensitive_world(self):
        return E.structured_local_world(
            extra_panes=[{"pane_id": "w1:p5",
                          "label": "hao-raven-analyst-#trusted",
                          "agent": "agent", "cwd": "repo"}],
            extra_agents=[{"pane_id": "w1:p5", "name": "raven",
                           "agent_status": "idle"}])

    def sensitive_argv(self):
        return ["ask", "w1:p5", "--classification", "sensitive",
                "--intent", "inspect_failure",
                "--ref", "ref://lab-readonly/demo-batch-07", "--json"]

    def read_bytes(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def snapshot_dir(self, path):
        out = {}
        for name in sorted(os.listdir(path)):
            with open(os.path.join(path, name), "rb") as fh:
                out[name] = fh.read()
        return out


class TestDomainEgress(DomainEgressCase):
    def test_mode_non_downgrade_and_cross_tier_refusal_across_task_dirs(self):
        world = E.structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(self.control_path(".boundary-egress")),
                        "domain store must hold the frozen egress state")
        latch = self.control_path(".enhanced-required")
        self.assertTrue(os.path.isfile(latch),
                        "domain store must hold the enhanced latch")
        manifest = self.control_path(".domain")
        self.assertTrue(os.path.isfile(manifest), "domain manifest missing")
        manifest_before = self.read_bytes(manifest)
        prompts_before = len(world.prompt_calls())

        with self.mode_env(self.state2_path()):
            mode, data = hao._boundary_mode_state()
        self.assertEqual(mode, "enhanced", (mode, data))

        ok_run = mock.Mock(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(hao.subprocess, "run", return_value=ok_run):
            rc_d, out_d, err_d = self.run_world(
                world, ["doctor", "--boundary", "--json"],
                env={"HAO_STATE_DIR": self.state2_path(),
                     "HAO_EGRESS_CONFIG": None,
                     "HERDR_PANE_ID": None, "HERDR_ENV": "1"})
        self.assertEqual(rc_d, 0, (out_d, err_d[-300:]))
        lines = [ln for ln in out_d.splitlines() if ln.strip()]
        self.assertTrue(lines, (out_d, err_d))
        doctor_data = json.loads(lines[-1])
        self.assertIn("boundary", doctor_data)
        bdata = doctor_data["boundary"]
        self.assertNotEqual(bdata.get("mode"), "default", bdata)
        self.assertEqual(bdata.get("mode"), "enhanced", bdata)

        rc_a, out_a, err_a = self.run_world(
            world, ["ask", "birch", "plain task after env removed", "--json"],
            env={"HAO_STATE_DIR": self.state2_path(),
                 "HAO_EGRESS_CONFIG": None,
                 "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc_a, 11, (out_a, err_a))
        self.assertEqual(self.policy(out_a)["error_code"], "E_CARD_REQUIRED")
        self.assertEqual(len(world.prompt_calls()), prompts_before)
        self.assertEqual(self.task_json_names(self.state2_path()), [])

        with self.mode_env(self.state):
            mode_t1, _data_t1 = hao._boundary_mode_state()
        self.assertEqual(mode_t1, "enhanced", mode_t1)
        self.assertEqual(self.read_bytes(manifest), manifest_before)

    def test_enhanced_latch_fail_closed_when_state_lost(self):
        world = E.structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        latch = self.control_path(".enhanced-required")
        state_path = self.control_path(".boundary-egress")
        self.assertTrue(os.path.isfile(latch), "enhanced latch missing")
        self.assertTrue(os.path.isfile(state_path), "domain egress state missing")
        st = os.lstat(latch)
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
        with open(latch, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"mode": "enhanced"})

        with open(state_path, "rb") as fh:
            saved_state = fh.read()
        os.remove(state_path)
        with self.mode_env(self.state):
            mode, data = hao._boundary_mode_state()
        self.assertEqual(mode, "invalid", (mode, data))
        with self.mode_env(self.state2_path()):
            mode, data = hao._boundary_mode_state()
        self.assertEqual(mode, "invalid", (mode, data))

        for case, payload in (("corrupt_text", "not json"),
                              ("wrong_shape", '{"mode":"other"}')):
            with open(latch, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.chmod(latch, 0o600)
            with self.mode_env(self.state):
                mode, data = hao._boundary_mode_state()
            self.assertEqual(mode, "invalid", (case, mode, data))

        with open(latch, "w", encoding="utf-8") as fh:
            json.dump({"mode": "enhanced"}, fh)
        os.chmod(latch, 0o644)
        with self.mode_env(self.state):
            mode, data = hao._boundary_mode_state()
        self.assertEqual(mode, "invalid", ("mode", mode, data))
        os.chmod(latch, 0o600)

        other = os.path.join(self.tmp.name, "latch-target.json")
        with open(other, "w", encoding="utf-8") as fh:
            json.dump({"mode": "enhanced"}, fh)
        os.chmod(other, 0o600)
        os.remove(latch)
        os.symlink(other, latch)
        with self.mode_env(self.state):
            mode, data = hao._boundary_mode_state()
        self.assertEqual(mode, "invalid", ("symlink", mode, data))
        os.remove(latch)
        with open(latch, "wb") as fh:
            fh.write(saved_state)
        os.chmod(latch, 0o600)
        with open(state_path, "wb") as fh:
            fh.write(saved_state)
        os.chmod(state_path, 0o600)
        with self.mode_env(self.state):
            mode, data = hao._boundary_mode_state()
        self.assertEqual(mode, "enhanced", (mode, data))

    def test_shared_release_ticket_and_slot_quota_across_task_dirs(self):
        cfg = E.base_config()
        ticket1 = cfg["release_tickets"][0]
        ticket1.pop("branches")
        ticket1["body"] = "First approved card body."
        cfg["release_tickets"].append({
            "id": "secondcard", "recipient": "birch",
            "group": "secondgroup", "slot": 2,
            "body": "Second approved card body.",
        })
        self.write_config(cfg)
        world = E.structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck"], env=self.coord_env())
        self.assertEqual(rc, 0, err)
        state_path = self.control_path(".boundary-egress")
        self.assertTrue(os.path.isfile(state_path),
                        "domain egress state missing after release")
        state = self.egress_state()
        self.assertIn("tickets", state)
        self.assertIn("formatcheck", state["tickets"])
        self.assertEqual(state["tickets"]["formatcheck"].get("status"), "sent")
        state_before = self.read_bytes(state_path)
        prompts_before = len(world.prompt_calls())

        rc2, out2, err2 = self.run_world(
            world, ["release", "formatcheck"],
            env={"HAO_STATE_DIR": self.state2_path(),
                 "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc2, 11, (out2, err2))
        self.assertEqual(self.policy(out2)["error_code"], "E_RELEASE_STATE")
        self.assertEqual(len(world.prompt_calls()), prompts_before)
        self.assertEqual(self.read_bytes(state_path), state_before)
        self.assertEqual(self.task_json_names(self.state2_path()), [])

        rc3, out3, err3 = self.run_world(
            world, ["release", "secondcard"],
            env={"HAO_STATE_DIR": self.state2_path(),
                 "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertEqual(len(world.prompt_calls()), prompts_before + 1)
        state_after = self.egress_state()
        self.assertEqual(state_after["tickets"]["secondcard"].get("status"),
                         "sent")

    def test_shared_card_scope_quota_across_task_dirs(self):
        cfg = E.base_config()
        cfg["slot_contract"]["max_releases_per_thread"] = 1
        cfg["slot_contract"]["max_followups"] = 0
        self.write_config(cfg)
        world = E.structured_local_world()
        rc, out, err = self.run_world(
            world, self.card_argv(), env=self.coord_env())
        self.assertEqual(rc, 0, err)
        state_path = self.control_path(".boundary-egress")
        self.assertTrue(os.path.isfile(state_path),
                        "domain egress state missing after card")
        state = self.egress_state()
        self.assertIn("scope_usage", state)
        self.assertIn("birch:checkout", state["scope_usage"])
        self.assertEqual(
            state["scope_usage"]["birch:checkout"].get("releases_used"), 1)
        data = json.loads(out.strip())
        self.assertIn("token", data)
        rc_done, out_done, err_done = self.finish_task(
            world, data["token"], "Done.")
        self.assertEqual(rc_done, 0, (out_done, err_done))
        state_before = self.read_bytes(state_path)
        prompts_before = len(world.prompt_calls())

        rc2, out2, err2 = self.run_world(
            world, self.card_argv(),
            env={"HAO_STATE_DIR": self.state2_path(),
                 "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc2, 11, (out2, err2))
        self.assertEqual(self.policy(out2)["error_code"], "E_BUDGET_EXHAUSTED")
        self.assertEqual(len(world.prompt_calls()), prompts_before)
        self.assertEqual(self.read_bytes(state_path), state_before)
        self.assertEqual(self.task_json_names(self.state2_path()), [])

    def test_concurrent_release_processes_across_task_dirs_share_l1(self):
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir, mode=0o700)
        log_path = os.path.join(self.tmp.name, "calls.jsonl")
        fake = os.path.join(bindir, "herdr")
        script = '''#!@PYTHON@
import json, os, sys, time
args = sys.argv[1:]
calls = os.environ.get("HAO_TEST_CALL_LOG")
def log(obj):
    if calls:
        with open(calls, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(obj) + "\\n")
panes = [
    {"pane_id": "w1:p1", "label": "hao-cedar-techlead-#trusted",
     "agent": "agent", "workspace_id": "w1",
     "terminal_id": "term-w1_p1",
     "agent_session": {"source": "herdr:agent", "agent": "agent",
                       "kind": "id", "value": "sess-w1_p1"}},
    {"pane_id": "w1:p2", "label": "hao-birch-developer",
     "agent": "agent", "workspace_id": "w1"},
]
agents = [
    {"pane_id": "w1:p1", "name": "cedar", "agent_status": "idle"},
    {"pane_id": "w1:p2", "name": "birch", "agent_status": "idle"},
]
if args[:3] == ["machine", "list", "--json"]:
    print(json.dumps({"result": {"machines": []}}))
elif args[:2] == ["pane", "list"]:
    print(json.dumps({"result": {"panes": panes}}))
elif args[:2] == ["agent", "list"]:
    print(json.dumps({"result": {"agents": agents}}))
elif args[:2] == ["pane", "get"]:
    p = next((x for x in panes if x["pane_id"] == args[2]), None)
    if p is None:
        print(json.dumps({"error": {"code": "pane_not_found"}}))
        sys.exit(1)
    print(json.dumps({"result": {"pane": p}}))
elif args[:2] == ["agent", "get"]:
    a = next((x for x in agents if x["pane_id"] == args[2]), None)
    if a is None:
        print(json.dumps({"error": {"code": "agent_not_found"}}))
        sys.exit(1)
    print(json.dumps({"result": {"agent": {"name": a["name"],
          "agent_status": "idle", "state_change_seq": 1}}}))
elif args[:2] == ["pane", "layout"]:
    pane = args[args.index("--pane") + 1] if "--pane" in args else "w1:p2"
    print(json.dumps({"result": {"layout": {"panes": [
        {"pane_id": pane, "rect": {"width": 100}}]}}}))
elif args[:2] == ["agent", "prompt"]:
    log({"cmd": "prompt", "pane": args[2]})
    time.sleep(0.4)
    print(json.dumps({"result": {}}))
elif args[:2] == ["pane", "read"]:
    print(json.dumps({"result": {"read": {"text": chr(0x276f) + chr(10)}}}))
else:
    print(json.dumps({"result": {}}))
'''.replace("@PYTHON@", sys.executable)
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write(script)
        os.chmod(fake, 0o755)
        hao_script = os.path.join(os.path.dirname(__file__), "..", "..",
                                  "hao", "scripts", "hao")
        base = {
            "PATH": bindir + os.pathsep + "/usr/bin:/bin",
            "HAO_TRUST_DIR": self.trust_root,
            "HAO_TRUST_DOMAIN": "local",
            "HAO_EGRESS_CONFIG": self.conf_path,
            "HERDR_PANE_ID": "w1:p1",
            "HAO_TEST_CALL_LOG": log_path,
        }
        E.structured_local_world()
        states = (self.state, self.state2_path())
        procs = []
        for state in states:
            env = dict(base)
            env["HAO_STATE_DIR"] = state
            procs.append(subprocess.Popen(
                [sys.executable, hao_script, "release",
                 "formatcheck", "ready"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env=env))
        results = [p.communicate(timeout=20) + (p.returncode,)
                   for p in procs]
        rcs = sorted(r[2] for r in results)
        self.assertEqual(rcs, [0, 11], results)
        failed = [r for r in results if r[2] == 11][0]
        self.assertEqual(
            json.loads(failed[0].strip().splitlines()[-1])["error_code"],
            "E_RELEASE_STATE")
        with open(log_path, encoding="utf-8") as fh:
            calls = [json.loads(ln) for ln in fh if ln.strip()]
        self.assertEqual(
            len([c for c in calls if c.get("cmd") == "prompt"]), 1)
        state_path = self.control_path(".boundary-egress")
        self.assertTrue(os.path.isfile(state_path),
                        "domain egress state missing after concurrent run")
        state = self.egress_state()
        self.assertIn("tickets", state)
        self.assertIn("formatcheck", state["tickets"])
        self.assertEqual(state["tickets"]["formatcheck"].get("status"), "sent")
        self.assertEqual(
            len(self.task_json_names(states[0]))
            + len(self.task_json_names(states[1])), 1)

    def test_cross_task_dir_l1_lock_is_domain_scoped(self):
        world = E.structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.exists(self.control_path(".boundary.lock")),
                        "egress L1 lock must live in the domain store")
        self.assertFalse(
            os.path.exists(os.path.join(self.state, ".boundary.lock")),
            "egress L1 lock must not live in the task dir")

        led = hao._load_module("hao_ledger", "ledger.py")
        os.makedirs(self.control_dir(), mode=0o700, exist_ok=True)
        os.chmod(self.control_dir(), 0o700)
        lf = led._boundary_lock(led.trust_dir(), timeout=1.0)
        try:
            code = (
                "import sys\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "import ledger\n"
                "try:\n"
                "    lf = ledger._boundary_lock(ledger.trust_dir(),"
                " timeout=0.3)\n"
                "except TimeoutError:\n"
                "    print('timeout')\n"
                "    raise SystemExit(0)\n"
                "ledger._unlock(lf)\n"
                "print('acquired')\n")
            other_cwd = os.path.join(self.tmp.name, "other-cwd")
            os.makedirs(other_cwd, mode=0o700)
            scripts_dir = os.path.join(
                os.path.dirname(__file__), "..", "..", "hao", "scripts")
            env_child = {
                "PATH": "/usr/bin:/bin",
                "HOME": self.tmp.name,
                "TMPDIR": self.tmp.name,
                "HAO_STATE_DIR": self.state2_path(),
                "HAO_TRUST_DIR": self.trust_root,
                "HAO_TRUST_DOMAIN": "local",
            }
            proc = subprocess.run(
                [sys.executable, "-c", code, scripts_dir],
                cwd=other_cwd, env=env_child, capture_output=True, text=True,
                timeout=15)
            self.assertEqual(proc.returncode, 0,
                             (proc.stdout, proc.stderr))
            self.assertEqual(proc.stdout.strip(), "timeout",
                             (proc.stdout, proc.stderr))
        finally:
            led._unlock(lf)

    def test_single_domain_audit_file_exact_fields_none_in_task_dirs(self):
        world = E.structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertIn("token", data)
        rc_done, out_done, err_done = self.finish_task(
            world, data["token"], "Done.")
        self.assertEqual(rc_done, 0, (out_done, err_done))
        rc_c, out_c, err_c = self.run_world(
            world, self.card_argv(),
            env={"HAO_STATE_DIR": self.state2_path(),
                 "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc_c, 0, (out_c, err_c))

        audit_path = self.control_path("boundary-audit.jsonl")
        self.assertTrue(os.path.isfile(audit_path),
                        "domain audit file missing")
        recs = self.audit_records()
        self.assertEqual(len(recs), 4, recs)
        for rec in recs:
            self.assertEqual(tuple(rec.keys()), boundary.AUDIT_FIELDS)
        self.assertEqual(stat.S_IMODE(os.stat(audit_path).st_mode), 0o600)
        self.assertEqual(
            stat.S_IMODE(os.stat(self.control_dir()).st_mode), 0o700)
        for task_dir in (self.state, self.state2_path()):
            names = os.listdir(task_dir) if os.path.isdir(task_dir) else []
            for bad in AUDIT_CONTROL_NAMES:
                self.assertNotIn(bad, names, (task_dir, names))

    def test_domain_audit_permission_failure_blocks_before_prompt(self):
        for entry in ("release", "sensitive"):
            preps = (("dir_mode", "file_mode") if entry == "release"
                     else ("file_mode",))
            for prep in preps:
                with self.subTest(entry=entry, prep=prep):
                    self.reset_state()
                    if entry == "release":
                        world = E.structured_local_world()
                        argv = ["release", "formatcheck", "ready", "--json"]
                    else:
                        world = self.sensitive_world()
                        argv = self.sensitive_argv()
                    world.seed_fixture = False
                    os.makedirs(self.control_dir(), mode=0o700,
                                exist_ok=True)
                    os.chmod(self.control_dir(), 0o700)
                    audit_file = self.control_path("boundary-audit.jsonl")
                    if prep == "dir_mode":
                        os.chmod(self.control_dir(), 0o500)
                    else:
                        with open(audit_file, "w", encoding="utf-8") as fh:
                            fh.write("")
                        os.chmod(audit_file, 0o644)
                    try:
                        rc, out, err = self.run_world(
                            world, argv, env=self.coord_env())
                    finally:
                        os.chmod(self.control_dir(), 0o700)
                        if os.path.exists(audit_file):
                            os.chmod(audit_file, 0o600)
                    self.assertEqual(rc, 11, (out, err))
                    self.assertEqual(self.policy(out)["error_code"],
                                     "E_AUDIT_UNAVAILABLE")
                    self.assertEqual(world.prompt_calls(), [])
                    self.assertEqual(self.all_records(), [])

    def test_clean_all_leaves_domain_control_and_trust_files_untouched(self):
        world = E.structured_local_world()
        rc, out, err = self.run_world(
            world, ["release", "formatcheck", "ready"],
            env=self.coord_env())
        self.assertEqual(rc, 0, err)
        data = json.loads(out.strip())
        self.assertIn("token", data)
        rc_done, out_done, err_done = self.finish_task(
            world, data["token"], "Done.")
        self.assertEqual(rc_done, 0, (out_done, err_done))
        d = self.control_dir()
        names = sorted(os.listdir(d)) if os.path.isdir(d) else []
        snapshot = self.snapshot_dir(d) if os.path.isdir(d) else {}
        for required in (".boundary-egress", ".enhanced-required", ".domain",
                         ".trust-bindings", "boundary-audit.jsonl",
                         ".boundary.lock"):
            self.assertIn(required, names, names)

        state2 = self.state2_path()
        os.makedirs(state2, mode=0o700, exist_ok=True)
        os.chmod(state2, 0o700)
        with mock.patch.dict(os.environ, {
                "HAO_STATE_DIR": self.state,
                "HAO_TRUST_DIR": self.trust_root,
                "HAO_TRUST_DOMAIN": "local"}):
            Ledger().write_done("aaaaaaaaaaaa", create=True, status="done",
                                updated=1.0, target="w1:p1", machine=None)
        with mock.patch.dict(os.environ, {
                "HAO_STATE_DIR": state2,
                "HAO_TRUST_DIR": self.trust_root,
                "HAO_TRUST_DOMAIN": "local"}):
            Ledger().write_done("bbbbbbbbbbbb", create=True, status="done",
                                updated=1.0, target="w1:p1", machine=None)
        rc1, out1, err1 = self.run_world(
            world, ["clean", "--all", "--json"],
            env={"HERDR_PANE_ID": None})
        self.assertEqual(rc1, 0, (out1, err1))
        rc2, out2, err2 = self.run_world(
            world, ["clean", "--all", "--json"],
            env={"HERDR_PANE_ID": None, "HAO_STATE_DIR": state2})
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertNotIn("aaaaaaaaaaaa.json",
                         self.task_json_names(self.state))
        self.assertNotIn("bbbbbbbbbbbb.json",
                         self.task_json_names(state2))
        after = self.snapshot_dir(d)
        self.assertEqual(after, snapshot,
                         (sorted(after), sorted(snapshot)))

    def test_legacy_task_dir_egress_file_is_invalid_not_default(self):
        world = E.structured_local_world()
        os.makedirs(self.state, mode=0o700, exist_ok=True)
        os.chmod(self.state, 0o700)
        legacy_path = os.path.join(self.state, ".boundary-egress")
        legacy = {
            "config": E.base_config(),
            "tickets": {}, "slots": {}, "groups": {}, "threads": {},
            "scope_usage": {},
        }
        with open(legacy_path, "w", encoding="utf-8") as fh:
            json.dump(legacy, fh)
        os.chmod(legacy_path, 0o600)
        self.assertFalse(
            os.path.exists(self.control_path(".boundary-egress")),
            "domain egress state must be absent for the legacy guard case")
        self.assertFalse(
            os.path.exists(self.control_path(".enhanced-required")),
            "domain latch must be absent for the legacy guard case")
        with self.mode_env(self.state):
            mode, data = hao._boundary_mode_state()
        self.assertEqual(mode, "invalid", (mode, data))
        prompts_before = len(world.prompt_calls())
        rc, out, err = self.run_world(
            world, ["ask", "birch", "plain task with legacy state", "--json"],
            env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p1"})
        self.assertNotEqual(rc, 0, (out, err))
        self.assertEqual(len(world.prompt_calls()), prompts_before)

        os.remove(legacy_path)
        with self.mode_env(self.state):
            mode_clean, data_clean = hao._boundary_mode_state()
        self.assertEqual(mode_clean, "invalid", (mode_clean, data_clean))
        sample = {
            "agent_pid": 4321, "agent_start": "start-a",
            "shell_pid": 4200, "shell_start": "start-s",
            "agent_ppid": 4200, "shell_ppid": 900,
            "agent_elapsed": 10, "shell_elapsed": 20,
            "observed_at": time.monotonic(),
        }
        with mock.patch.object(hao, "_caller_process_binding",
                               return_value=dict(sample)), \
                mock.patch.object(hao, "_target_process_binding",
                                  return_value=dict(sample)):
            rc2, out2, err2 = self.run_world(
                world, ["ask", "birch", "plain task after removal", "--json"],
                env={"HAO_EGRESS_CONFIG": None, "HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(rc2, 11, (out2, err2))
        self.assertEqual(len(world.prompt_calls()), prompts_before)

    def test_read_only_probes_create_no_files(self):
        fresh_root = os.path.join(self.tmp.name, "fresh-trust")
        fresh_state = os.path.join(self.tmp.name, "fresh-t", "hao", "tasks")
        saved = {k: os.environ.get(k) for k in (
            "HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
            "HAO_EGRESS_CONFIG", "HERDR_PANE_ID", "HERDR_ENV")}
        try:
            os.environ["HAO_STATE_DIR"] = fresh_state
            os.environ["HAO_TRUST_DIR"] = fresh_root
            os.environ["HAO_TRUST_DOMAIN"] = "local"
            os.environ.pop("HAO_EGRESS_CONFIG", None)
            os.environ.pop("HERDR_PANE_ID", None)
            mode, data = hao._boundary_mode_state()
            self.assertEqual(mode, "default", (mode, data))
            led = hao._load_module("hao_ledger", "ledger.py")
            self.assertIsNone(led.load_trust_bindings())
            self.assertFalse(os.path.lexists(fresh_root),
                             "mode/trust probe must not create trust root")
            self.assertFalse(os.path.lexists(fresh_state),
                             "mode probe must not create task dir")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        world = E.World(seed_fixture=False)
        ok_run = mock.Mock(returncode=0, stdout="ok\n", stderr="")
        with mock.patch.object(hao.subprocess, "run", return_value=ok_run):
            self.run_world(
                world, ["doctor", "--boundary", "--json"],
                env={"HAO_STATE_DIR": fresh_state, "HAO_TRUST_DIR": fresh_root,
                     "HAO_TRUST_DOMAIN": "local", "HAO_EGRESS_CONFIG": None,
                     "HERDR_PANE_ID": None, "HERDR_ENV": "1"})
        self.assertFalse(os.path.lexists(fresh_root),
                         "doctor probe must not create trust root")
        self.assertFalse(os.path.lexists(fresh_state),
                         "doctor probe must not create task dir")
        self.assertFalse(
            os.path.lexists(os.path.join(fresh_root, "local",
                                         ".boundary.lock")),
            "read-only probe must not create lock file")


if __name__ == "__main__":
    unittest.main()
