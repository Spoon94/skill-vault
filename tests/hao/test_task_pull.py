"""Offline Herdr pull tests. Only the pane transport and process samples are fake."""
import base64
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest

import test_remote_peer as RP

ADAPTER = "w9:p8"
SCRIPT = "/opt/hao/scripts/pull.py"
ENTRY = "from test_task_pull import child; child()"


def configure(f):
    """Add a pre-paired pull adapter to an existing RemotePeerCase world."""
    root = Path(f.tmp.name)
    for name in ("o-home", "r-home", "empty-bin"):
        (root / name).mkdir(mode=0o700, exist_ok=True)
    adapter = dict(adapter_pane=ADAPTER, adapter_terminal_id="term-helper")
    for world, machine in ((f.o_world, RP.M), (f.r_world, "local")):
        world["panes"][machine][ADAPTER] = {
            "pane_id": ADAPTER, "terminal_id": "term-helper", "label": ""}
        world["widths"][machine][ADAPTER] = 120
    f.save_worlds()
    f.write_json_600(Path(f.o_domain) / "herdr-pull.json", {
        "version": 2, "self_peer": RP.O_PEER, "executor_only": False,
        "remotes": {RP.M: dict(adapter, peer=RP.R_PEER, script=SCRIPT)}})
    f.write_json_600(Path(f.r_domain) / "herdr-pull.json", {
        "version": 2, "self_peer": RP.R_PEER, "executor_only": True,
        "origins": {RP.O_PEER: dict(adapter, machine=RP.M, targets=[RP.R_PANE])}})


def invoke(f, side, argv, data=b""):
    root = Path(f.tmp.name)
    home = str(root / ("o-home" if side == "o" else "r-home"))
    env = dict(HOME=home, TMPDIR=home, XDG_STATE_HOME=home,
               PATH=str(root / "empty-bin"), PYTHONUTF8="1")
    return subprocess.run(
        [sys.executable, "-B", "-c", ENTRY, str(root), side, *argv],
        cwd=RP.HERE, env=env, input=data, capture_output=True,
        timeout=10 if side == "ctl" else 25)


def child():
    root, role, *argv = sys.argv[1:]
    side = "o" if role == "o" else "r"
    f = RP.RemotePeerCase("runTest")
    f.tmp = SimpleNamespace(name=root)
    w = json.loads((Path(root) / (side + "_world.json")).read_bytes())
    setattr(f, side + "_world", w)
    setattr(f, side + "_log", str(Path(root) / (side + "_prompts.jsonl")))
    os.environ.update(w["env"])
    os.environ["HERDR_PANE_ID"] = w.get("pane_override") or {
        "o": RP.O_PANE, "r": RP.R_PANE, "ctl": ADAPTER}[role]
    h = RP.hao
    screen = ""
    slow_counts = {}

    def slow_hit(kind):
        if role != "o":
            return
        slow = w.get("slow")
        if not isinstance(slow, dict) or slow.get("op") != kind:
            return
        nth = slow.get("nth")
        if nth is not None:
            if type(nth) is not int or nth < 1:
                return
            slow_counts[kind] = slow_counts.get(kind, 0) + 1
            if slow_counts[kind] != nth:
                return
        if slow.get("once"):
            w.pop("slow", None)
        delay = slow.get("delay")
        if (isinstance(delay, (int, float)) and not isinstance(delay, bool)
                and delay > 0):
            time.sleep(delay)

    def event(name):
        line = role + " " + name
        if w.get("trace_times"):
            line += " %.6f" % time.clock_gettime(time.CLOCK_MONOTONIC)
        with open(Path(root) / "events", "ab") as log:
            log.write((line + "\n").encode())
        if name == "blocked":
            raise RuntimeError("unexpected call")

    def audit(name, args):
        if name == "subprocess.Popen":
            cmd = args[1]
            if (role == "o" and isinstance(cmd, list) and cmd[:-1] ==
                    [sys.executable, "-B", "-c", ENTRY, root, "ctl"]):
                return event("spawn")
            event("blocked")
        if name.startswith("socket.") or name in ("os.exec", "os.posix_spawn", "os.system"):
            event("blocked")

    def wire(args, machine=None):
        nonlocal screen
        a = list(args)
        op = tuple(a[:2])
        if machine is None or (role == "o" and machine == RP.M):
            if op in {("pane", "get"), ("agent", "get"), ("pane", "layout"),
                      ("pane", "process-info")} or (
                    role == "o" and op in {("machine", "list"), ("machine", "status"),
                                            ("agent", "list"), ("pane", "list")}):
                if (role == "o" and op == ("pane", "get")
                        and len(a) > 2 and a[2] == ADAPTER):
                    slow_hit("metadata")
                if (role == "o" and op == ("pane", "get")
                        and len(a) > 2 and a[2] == RP.R_PANE):
                    slow_hit("auth")
                if role == "o" and op == ("pane", "layout"):
                    pane_arg = (a[a.index("--pane") + 1]
                                if "--pane" in a else None)
                    if pane_arg == ADAPTER:
                        slow_hit("layout")
                if role == "o" and op == ("pane", "process-info"):
                    pane_arg = (a[a.index("--pane") + 1]
                                if "--pane" in a and len(a) > a.index("--pane") + 1
                                else None)
                    if pane_arg == ADAPTER:
                        pid = os.getpid()
                        shell = os.getppid()
                        return 0, json.dumps({"result": {"process_info": {
                            "foreground_process_group_id": pid,
                            "shell_pid": shell,
                            "foreground_processes": [{
                                "pid": pid, "name": "python3",
                                "argv": [
                                    "python3",
                                    "/opt/hao-admin/restricted_pull_loop.py",
                                    SCRIPT, ADAPTER]}]}}}), ""
                return f._fake(side, a, machine)
        if role == "o" and machine == RP.M:
            if a[:3] == ["agent", "prompt", RP.R_PANE]:
                event("prompt")
                return f._fake(side, a, machine)
            if a[:-1] == ["pane", "run", ADAPTER]:
                prefix = "python3 " + SCRIPT + " "
                if not a[-1].startswith(prefix):
                    event("blocked")
                frame = a[-1][len(prefix):]
                if not re.fullmatch(r"[A-Za-z0-9_=-]{1,65536}", frame):
                    event("blocked")
                event("run")
                if w.get("trace_ops"):
                    try:
                        padded = frame + "=" * (-len(frame) % 4)
                        req_obj = json.loads(
                            base64.urlsafe_b64decode(padded).decode("utf-8"))
                        op_name = req_obj.get("op")
                    except Exception:
                        op_name = "?"
                    event("op " + str(op_name))
                if w.get("fault") == "bad_request":
                    frame = frame[:-4] + "AAAA"
                p = invoke(f, "ctl", [frame])
                if p.returncode or p.stderr or not 0 < len(p.stdout) <= 65536:
                    event("rejected")
                    return 8, "", "adapter rejected"
                reply = p.stdout.decode("ascii")
                fault = w.get("fault")
                if fault in ("wrong_hash", "noncanonical"):
                    head, nonce_part, frame_part = reply.strip().split(":", 2)
                    raw = base64.b64decode(frame_part, altchars=b"-_")
                    obj = json.loads(raw.decode("utf-8"))
                    if fault == "wrong_hash":
                        obj["request_hash"] = "0" * 64
                        raw = json.dumps(
                            obj, sort_keys=True, ensure_ascii=False,
                            allow_nan=False, separators=(",", ":")).encode(
                                "utf-8")
                    else:
                        raw = json.dumps(
                            obj, sort_keys=False, ensure_ascii=False,
                            allow_nan=False, separators=(", ", ": ")).encode(
                                "utf-8")
                    reply = (head + ":" + nonce_part + ":"
                             + base64.urlsafe_b64encode(raw).decode("ascii")
                             + "\n")
                if fault == "lost":
                    return 8, "", "unverified"
                if fault == "duplicate":
                    reply += reply
                if fault == "truncated":
                    reply = reply[:-10]
                if fault == "tamper":
                    reply = reply[:-6] + "AAAA\n"
                screen = a[-1] + "\n" + reply
                return 0, "{}", ""
            if (a[:2] == ["pane", "read"] and len(a) > 2
                    and a[2] != ADAPTER and "--source" in a
                    and a[a.index("--source") + 1] == "visible"):
                return 0, "\u276f\n", ""
            if a[:5] == ["pane", "read", ADAPTER, "--source", "recent-unwrapped"]:
                slow_hit("readback")
                event("read")
                if w.get("hang_readback"):
                    return 0, "", ""
                return 0, screen, ""
            if a[:2] == ["pane", "read"] and w.get("decoy_read"):
                event("decoy-read")
                return 0, w.get("decoy_screen", ""), ""
        event("blocked")

    sys.addaudithook(audit)
    f.receipt_mod().rpc_call = lambda *a, **kw: event("blocked")
    h.run_herdr = wire
    h._target_process_binding = lambda pane, kind=None: f._proc_for(side, pane, kind)
    h._caller_process_binding = lambda pane, kind=None: (
        f._proc_for(side, pane, kind) if pane == os.environ["HERDR_PANE_ID"] else None)
    pull = h._load_module("hao_pull", "pull.py")
    if role == "ctl":
        raise SystemExit(pull.main(argv, h))
    if argv[0] == "@tty-done":
        class TtyInput:
            def isatty(self):
                return True

        sys.stdin = TtyInput()
        raise SystemExit(h.main(["done", *argv[1:]]))
    if not argv[0].startswith("@"):
        if role == "o" and w.get("trace_times"):
            event("main-start")
        raise SystemExit(h.main(argv))
    try:
        if argv[0] == "@forbidden":
            class Unreadable:
                def isatty(self):
                    return False

                def read(self, limit):
                    event("blocked")

            os.environ["HERDR_PANE_ID"] = RP.R_LOW
            result = pull.stage(vars(h), argv[1], Unreadable(), share=True)
        elif argv[0] == "@stage":
            result = pull.stage(h, argv[1], sys.stdin.buffer, share=argv[2] == "yes")
        elif argv[0] == "@probe":
            result = pull.probe(vars(h), RP.M, RP.R_PANE, timeout_s=2)
        else:
            result = pull.exchange(vars(h), RP.M, argv[0][1:], json.load(sys.stdin),
                                   timeout_s=2)
    except pull.PullError as exc:
        print(json.dumps(dict(code=exc.code, unknown=exc.unknown)))
        raise SystemExit(exc.exit_code)
    print(json.dumps(result))


class TestPull(unittest.TestCase):
    def setUp(self):
        f = self.f = RP.RemotePeerCase("runTest")
        f.setUp()
        self.addCleanup(f.tearDown)
        configure(f)
        self.events = Path(f.tmp.name) / "events"
        self.rec = dict(shortid="c123456789ab", receipt_ref="1" * 32,
                        card_id="card-c123456789ab", target_pane=RP.R_PANE,
                        target_label=RP.TARGET_LABEL, target_agent_name="raven",
                        target_terminal_id="term-r-target",
                        target_session_digest=RP._session_digest("sess-r-target"),
                        expires_at=time.time() + 300, machine=RP.M, receipt_version=2)
        self.path = Path(f.r_registry_path(self.rec["shortid"]))

    def tearDown(self):
        if self.events.exists():
            events = self.events.read_text().splitlines()
            self.assertFalse(any("blocked" in e for e in events))
            self.assertEqual(events.count("o spawn"), events.count("o run"))
            self.assertFalse(any(e.startswith(("r ", "ctl ")) for e in events))

    def exchange(self, op, rc=0, **changes):
        data = json.dumps(dict(self.rec, **changes)).encode()
        p = invoke(self.f, "o", ["@" + op], data)
        self.assertEqual(p.returncode, rc, p.stderr)
        self.assertEqual(p.stderr, b"")
        return json.loads(p.stdout)

    def stage(self, data=b"sample ok", rc=0, share="yes"):
        p = invoke(self.f, "r", ["@stage", self.rec["shortid"], share], data)
        self.assertEqual(p.returncode, rc, p.stderr)
        self.assertEqual(p.stderr, b"")
        if data.strip():
            self.assertNotIn(data, p.stdout)
        return json.loads(p.stdout)

    def test_pull_once(self):
        prep = self.exchange("register")
        self.assertEqual(prep["target_process"]["agent_pid"], 5200)
        self.rec["target_anchor"] = {"process": prep["target_process"]}
        before = self.path.read_bytes()
        self.assertEqual(self.exchange("register"), prep)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.stage()["status"], "ready")
        ready = self.path.read_bytes()
        self.stage(b"overwrite", 11)
        self.assertEqual(ready, self.path.read_bytes())
        self.assertNotIn("summary", self.exchange("status"))
        got = self.exchange("fetch")
        self.assertEqual(got["summary"], "sample ok")
        self.assertEqual(got, self.exchange("fetch"))
        self.assertEqual(self.exchange("ack")["status"], "acked")
        self.assertNotIn(b"sample ok", self.path.read_bytes())
        self.assertEqual(self.exchange("ack")["status"], "acked")
        self.exchange("fetch", 11)
        self.assertEqual(self.f.r_task_files(), [])
        self.assertEqual(self.f.o_task_files(), [])
        self.assertGreater(self.events.read_text().count("o run"), 0)


    def test_registration_collision_and_cancel(self):
        self.exchange("register")
        before = self.path.read_bytes()
        self.exchange("register", 11, receipt_ref="2" * 32)
        self.exchange("register", 11, card_id="other")
        self.exchange("register", 6, shortid="c11111111111")
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(self.exchange("cancel")["status"], "cancelled")
        self.assertEqual(self.exchange("cancel")["status"], "cancelled")
        self.stage(rc=11)
        self.exchange("register", shortid="c11111111111")
        self.exchange("ack", 11)
        self.assertEqual(self.exchange("status", shortid="c11111111111")["status"],
                         "registered")

    def test_lost_register_fetch_ack_no_resend(self):
        for op in ("register", "fetch", "ack"):
            self.f.o_world["fault"] = "lost"
            self.f.save_worlds()
            self.assertTrue(self.exchange(op, 8)["unknown"])
            self.f.o_world.pop("fault")
            self.f.save_worlds()
            if op == "register":
                self.assertEqual(self.exchange("status")["status"], "registered")
                self.stage()
            elif op == "fetch":
                self.assertEqual(self.exchange("fetch")["summary"], "sample ok")
            else:
                self.assertEqual(self.exchange("ack")["status"], "acked")
        self.assertFalse(Path(self.f.o_log).exists())
        self.assertEqual(len(list(self.path.parent.glob("c*.json"))), 1)

    def test_tamper_and_duplicate_frames(self):
        self.f.o_world["fault"] = "bad_request"
        self.f.save_worlds()
        self.exchange("register", 8)
        self.assertFalse(self.path.exists())
        self.f.o_world.pop("fault")
        self.f.save_worlds()
        self.exchange("register")
        self.stage()
        before = self.path.read_bytes()
        for fault in ("duplicate", "truncated", "tamper"):
            with self.subTest(fault=fault):
                self.f.o_world["fault"] = fault
                self.f.save_worlds()
                self.assertTrue(self.exchange("fetch", 8)["unknown"])
                self.assertEqual(before, self.path.read_bytes())

    def test_unauthorized_data_never_staged(self):
        self.exchange("register", 11, result_policy="private")
        self.exchange("register", 11, classification="sensitive")
        self.assertFalse(self.events.exists())
        self.exchange("register")
        before = self.path.read_bytes()
        self.stage(b"non-shareable sample", 11, "no")
        for bad in (b" ", b"\xff", b"x" * 4001, b"HAO_DONE", b"1" * 32,
                    b"\x1b[31msample", b"sample@example.com"):
            with self.subTest(size=len(bad)):
                self.stage(bad, 11)
                self.assertEqual(self.path.read_bytes(), before)
        self.exchange("fetch", 11)
        self.assertNotIn("summary", self.exchange("status"))
        self.assertFalse(Path(self.f.r_log).exists())

    def test_generation_change_and_wrong_caller(self):
        self.exchange("register")
        p = invoke(self.f, "r", ["@forbidden", self.rec["shortid"]])
        self.assertEqual(p.returncode, 11, p.stderr)
        w = self.f.r_world
        proc = w["processes"][RP.R_PANE]
        proc["agent_start"] = "changed"
        self.f.save_worlds()
        self.stage(rc=11)
        proc["agent_start"] = "start-r"
        self.f.save_worlds()
        self.stage()
        self.exchange("fetch", 11, target_anchor={"process": dict(proc, agent_pid=33)})
        proc["agent_start"] = "replaced"
        self.f.save_worlds()
        self.exchange("fetch", 11)
        self.assertEqual(json.loads(self.path.read_bytes())["status"], "ready")

    def test_origin_only_and_grant_checks_before_transport(self):
        self.exchange("register", 11, caller_pane=RP.O_LOW)
        self.exchange("register", 11, caller_grant_id="a" * 31 + "0")
        self.exchange("register", 11, domain_id=RP.R_DOMAIN_ID)
        self.exchange("register", 11, target_binding_key="machine:other|" + RP.R_PANE,
                      target_grant_id=RP.O_TARGET_GRANT)
        self.assertFalse(self.events.exists())
        self.assertFalse(self.path.exists())

    def test_private_config_adapter_identity_and_legacy_key_rejected(self):
        path = Path(self.f.o_domain) / "herdr-pull.json"
        cfg = json.loads(path.read_bytes())
        path.chmod(0o644)
        self.exchange("register", 11)
        path.chmod(0o600)
        original = cfg["remotes"][RP.M]
        for fields in ({"command": "bad"}, {"key": secrets.token_hex(32)}, {"script": "/tmp/bad"},
                       {"adapter_pane": RP.R_PANE}, {"adapter_terminal_id": "other"}):
            cfg["remotes"][RP.M] = dict(original, **fields)
            self.f.write_json_600(path, cfg)
            self.exchange("register", 11)
        self.assertFalse(self.events.exists())
        cfg["remotes"][RP.M] = dict(original, peer="other-target-peer")
        self.f.write_json_600(path, cfg)
        self.exchange("register", 8)
        self.assertFalse(self.path.exists())

    def test_expiry_wrong_generation_and_ready_seat_reuse(self):
        self.exchange("register", 11, expires_at=time.time() - 1)
        self.exchange("register")
        self.stage()
        self.exchange("cancel", 11)
        self.exchange("register", shortid="ca2222222222", receipt_ref="3" * 32)
        self.exchange("ack", 11, receipt_ref="3" * 32)
        self.exchange("ack")
        self.assertEqual(self.exchange("status", shortid="ca2222222222",
                                       receipt_ref="3" * 32)["status"], "registered")


    def _frame_register(self, peer, sid):
        payload = {k: v for k, v in self.rec.items() if k.startswith("target_")}
        payload.update(sid=sid, card_id=self.rec["card_id"], ref=self.rec["receipt_ref"],
                       expires_at=self.rec["expires_at"])
        request = dict(version=2, origin=peer, receiver=RP.R_PEER, machine=RP.M,
                       op="register", nonce=secrets.token_hex(16),
                       deadline=int(time.time()) + 15, data=payload,
                       adapter=ADAPTER, terminal="term-helper")
        raw = json.dumps(request, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
        frame = base64.urlsafe_b64encode(raw).decode("ascii")

        def send():
            proc = invoke(self.f, "ctl", [frame])
            if proc.returncode != 0:
                return {"ok": False, "exit": proc.returncode}
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, b"")
            self.assertEqual(proc.stdout.count(b"\n"), 1)
            prefix = ("HAO_PULL_V2:" + request["nonce"] + ":").encode()
            self.assertTrue(proc.stdout.startswith(prefix))
            reply = base64.urlsafe_b64decode(proc.stdout[len(prefix):].strip())
            data = json.loads(reply.decode("utf-8"))
            self.assertEqual(data["request_hash"], hashlib.sha256(frame.encode()).hexdigest())
            return data["result"]

        return send

    def test_concurrent_origins_one_seat_and_nonce_replay(self):
        path = Path(self.f.r_domain) / "herdr-pull.json"
        cfg = json.loads(path.read_bytes())
        entry = cfg["origins"][RP.O_PEER]
        second = dict(entry)
        cfg["origins"]["origin-b"] = second
        self.f.write_json_600(path, cfg)
        sends = [self._frame_register(RP.O_PEER, self.rec["shortid"]),
                 self._frame_register("origin-b", "caaaaaaaaaaa")]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(send) for send in sends]
            results = [future.result() for future in futures]
        self.assertEqual(sorted(r.get("exit", 0) for r in results), [0, 6])
        winner = next(i for i, r in enumerate(results) if r["ok"])
        self.assertEqual(sends[winner](), {"ok": False, "exit": 11})
        self.assertEqual(len(list(self.path.parent.glob("c*.json"))), 1)

    def test_domain_replacement_after_registration(self):
        self.exchange("register")
        path = Path(self.f.r_domain) / ".domain"
        cfg = json.loads(path.read_bytes())
        cfg["domain_id"] = "e" * 32
        self.f.write_json_600(path, cfg)
        before = self.path.read_bytes()
        self.stage(rc=11)
        self.exchange("status", 11)
        self.assertEqual(self.path.read_bytes(), before)
