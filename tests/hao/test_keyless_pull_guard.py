"""Negative guard tests for the keyless Herdr pull transport."""
import base64
import json
import os
from pathlib import Path
import secrets
import time
import unittest
from unittest import mock

import test_remote_peer as RP
import test_task_pull as pull


class KeylessPullGuard(unittest.TestCase):
    def setUp(self):
        self.f = RP.RemotePeerCase("runTest")
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        pull.configure(self.f)
        self.events = Path(self.f.tmp.name) / "events"
        self.rec = dict(
            shortid="c123456789ab", receipt_ref="1" * 32,
            card_id="card-c123456789ab", target_pane=RP.R_PANE,
            target_label=RP.TARGET_LABEL, target_agent_name="raven",
            target_terminal_id="term-r-target",
            target_session_digest=RP._session_digest("sess-r-target"),
            expires_at=time.time() + 300, machine=RP.M, receipt_version=2)
        self.path = Path(self.f.r_registry_path(self.rec["shortid"]))

    def exchange(self, op, rc=0, **changes):
        data = json.dumps(dict(self.rec, **changes)).encode()
        p = pull.invoke(self.f, "o", ["@" + op], data)
        self.assertEqual(p.returncode, rc, p.stderr)
        self.assertEqual(p.stderr, b"")
        return json.loads(p.stdout)

    def stage(self, data=b"sample ok"):
        p = pull.invoke(self.f, "r",
                        ["@stage", self.rec["shortid"], "yes"], data)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, b"")
        return json.loads(p.stdout)

    def register_frame(self):
        payload = {k: v for k, v in self.rec.items() if k.startswith("target_")}
        payload.update(sid=self.rec["shortid"], card_id=self.rec["card_id"],
                       ref=self.rec["receipt_ref"],
                       expires_at=self.rec["expires_at"])
        request = dict(version=2, origin=RP.O_PEER, receiver=RP.R_PEER,
                       machine=RP.M, op="register",
                       nonce=secrets.token_hex(16),
                       deadline=int(time.time()) + 15, data=payload,
                       adapter=pull.ADAPTER, terminal="term-helper")
        raw = json.dumps(request, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
        return request, base64.urlsafe_b64encode(raw).decode("ascii")

    def send_frame(self, request, frame):
        proc = pull.invoke(self.f, "ctl", [frame])
        self.assertEqual(proc.returncode, 0, (proc.stdout, proc.stderr))
        self.assertEqual(proc.stderr, b"")
        prefix = ("HAO_PULL_V2:" + request["nonce"] + ":").encode()
        self.assertTrue(proc.stdout.startswith(prefix))
        raw = base64.urlsafe_b64decode(proc.stdout[len(prefix):].strip())
        return json.loads(raw.decode("utf-8"))

    def test_v1_keyless_source_and_reject_key_config(self):
        source = (Path(RP.SKILL_DIR) / "scripts" / "pull.py").read_text(
            encoding="utf-8")
        self.assertNotIn("import hmac", source)
        self.assertNotIn("hmac.", source)
        pull_module = RP.hao._load_module("hao_pull", "pull.py")
        with mock.patch.dict(os.environ, {
                "HAO_TRUST_DIR": self.f.o_root,
                "HAO_TRUST_DOMAIN": "local"}):
            self.assertIsInstance(pull_module._config(RP.hao), dict)
            origin_path = Path(self.f.o_domain) / "herdr-pull.json"
            cfg = json.loads(origin_path.read_bytes())
            cfg["remotes"][RP.M]["key"] = "a" * 64
            self.f.write_json_600(origin_path, cfg)
            with self.assertRaises(pull_module.PullError):
                pull_module._config(RP.hao)
        with mock.patch.dict(os.environ, {
                "HAO_TRUST_DIR": self.f.r_root,
                "HAO_TRUST_DOMAIN": "local"}):
            self.assertIsInstance(pull_module._config(RP.hao), dict)
            executor_path = Path(self.f.r_domain) / "herdr-pull.json"
            cfg = json.loads(executor_path.read_bytes())
            cfg["origins"][RP.O_PEER]["key"] = "b" * 64
            self.f.write_json_600(executor_path, cfg)
            with self.assertRaises(pull_module.PullError):
                pull_module._config(RP.hao)

    def test_v2_wrong_request_hash_is_rejected(self):
        self.exchange("register")
        self.stage()
        before = self.path.read_bytes()
        self.f.o_world["fault"] = "wrong_hash"
        self.f.save_worlds()
        result = self.exchange("fetch", 8)
        self.assertIs(result.get("unknown"), True)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.path.read_bytes(), before)

    def test_v3_reads_only_adapter_pane(self):
        self.exchange("register")
        self.stage()
        self.f.o_world["decoy_read"] = True
        self.f.o_world["decoy_screen"] = (
            "HAO_PULL_V2:" + "0" * 32 + ":AAAA\n")
        self.f.save_worlds()
        result = self.exchange("fetch")
        self.assertEqual(result.get("summary"), "sample ok")
        lines = self.events.read_text(encoding="utf-8").splitlines()
        self.assertIn("o read", lines)
        self.assertFalse(any("decoy-read" in line for line in lines), lines)
        self.assertFalse(any("blocked" in line for line in lines), lines)

    def test_v4_nonce_replay_is_rejected(self):
        request, frame = self.register_frame()
        first = self.send_frame(request, frame)
        self.assertIs(first["result"].get("ok"), True)
        second = self.send_frame(request, frame)
        self.assertIs(second["result"].get("ok"), False)
        self.assertEqual(second["result"].get("exit"), 11)

    def test_v5_wrong_receipt_ref_is_rejected_without_summary(self):
        self.exchange("register")
        self.stage()
        for op in ("status", "fetch", "ack", "cancel"):
            with self.subTest(op=op):
                result = self.exchange(op, 11, receipt_ref="2" * 32)
                self.assertNotIn("summary", json.dumps(result))

    def test_v6_noncanonical_response_is_rejected(self):
        self.exchange("register")
        self.stage()
        before = self.path.read_bytes()
        self.f.o_world["fault"] = "noncanonical"
        self.f.save_worlds()
        result = self.exchange("fetch", 8)
        self.assertIs(result.get("unknown"), True)
        self.assertNotIn("summary", json.dumps(result))
        self.assertEqual(self.path.read_bytes(), before)

    def test_v7_duplicate_truncated_tampered_frames_are_rejected(self):
        self.exchange("register")
        self.stage()
        before = self.path.read_bytes()
        for fault in ("duplicate", "truncated", "tamper"):
            with self.subTest(fault=fault):
                self.f.o_world["fault"] = fault
                self.f.save_worlds()
                result = self.exchange("fetch", 8)
                self.assertIs(result.get("unknown"), True)
                self.assertNotIn("summary", json.dumps(result))
                self.assertEqual(self.path.read_bytes(), before)
                self.f.o_world.pop("fault", None)
                self.f.save_worlds()

    def test_v8_protected_result_never_crosses_machine(self):
        spec = json.dumps({
            "objective": "Check synthetic rows",
            "constraints": ["Read only"], "scope": "A(1,1)",
            "deliverables": ["Differences"], "acceptance": ["Checked"]})
        rc, out, err = self.f.run_side(
            "o", ["ask", RP.R_PANE, spec, "--task", "--protect-result",
                  "--machine", RP.M, "--json"])
        self.assertEqual(rc, 11, (out, err))
        self.assertIn("E_CHANNEL_DENIED", out + err)
        self.assertEqual(self.f.r_files(), [])
        self.assertEqual(self.f.r_task_files(), [])
        self.assertEqual(self.f.o_task_files(), [])
        self.assertFalse(Path(self.f.o_log).exists())


if __name__ == "__main__":
    unittest.main()
