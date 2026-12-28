"""K2: pull ping frame and pull.probe tests against the real pull subprocess."""
import base64
import hashlib
import json
import os
import secrets
import time
import unittest
from pathlib import Path

import test_remote_peer as RP
import test_task_pull as TP

PING_KEYS = {
    "ok", "op", "receiver", "domain_id", "adapter", "terminal",
    "target_allowed", "executor_only", "loop_pid", "pending_count",
}


class TestPullPingProbe(unittest.TestCase):
    def setUp(self):
        f = self.f = RP.RemotePeerCase("runTest")
        f.setUp()
        self.addCleanup(f.tearDown)
        TP.configure(f)
        self.r_receipts = Path(f.r_receipts)
        self.r_domain = Path(f.r_domain)

    def _frame(self, op="ping", data=None, **over):
        request = {
            "version": 2, "origin": RP.O_PEER, "receiver": RP.R_PEER,
            "machine": RP.M, "op": op, "nonce": secrets.token_hex(16),
            "deadline": int(time.time()) + 15,
            "data": {"target_pane": RP.R_PANE} if data is None else data,
            "adapter": TP.ADAPTER, "terminal": "term-helper",
        }
        request.update(over)
        raw = json.dumps(request, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
        frame = base64.urlsafe_b64encode(raw).decode("ascii")
        return frame, request

    def _send_frame(self, frame, request=None):
        proc = TP.invoke(self.f, "ctl", [frame])
        if proc.returncode != 0:
            return proc.returncode, (proc.stdout or b"").decode("utf-8", "replace"), None
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(proc.stdout.count(b"\n"), 1)
        prefix = ("HAO_PULL_V2:" + request["nonce"] + ":").encode()
        self.assertTrue(proc.stdout.startswith(prefix), proc.stdout[:80])
        raw = base64.urlsafe_b64decode(proc.stdout[len(prefix):].strip())
        obj = json.loads(raw.decode("utf-8"))
        self.assertEqual(obj["request_hash"],
                         hashlib.sha256(frame.encode()).hexdigest())
        return 0, "", obj["result"]

    def _snapshot(self, root):
        root = Path(root)
        if not root.exists():
            return None
        out = []
        for base, dirs, files in os.walk(root):
            dirs.sort()
            for name in sorted(files):
                path = Path(base) / name
                out.append((str(path.relative_to(root)), path.read_bytes()))
        return out

    def test_ping_success_closed_set_and_zero_files(self):
        frame, req = self._frame()
        rc, _out, result = self._send_frame(frame, req)
        self.assertEqual(rc, 0)
        self.assertEqual(set(result), PING_KEYS, result)
        self.assertIs(result["ok"], True)
        self.assertEqual(result["op"], "ping")
        self.assertEqual(result["receiver"], RP.R_PEER)
        self.assertEqual(result["adapter"], TP.ADAPTER)
        self.assertEqual(result["terminal"], "term-helper")
        self.assertIs(result["target_allowed"], True)
        self.assertIs(result["executor_only"], True)
        self.assertRegex(result["domain_id"], r"^[0-9a-f]{32}$")
        self.assertIs(type(result["loop_pid"]), int)
        self.assertGreater(result["loop_pid"], 0)
        self.assertIs(type(result["pending_count"]), int)
        self.assertEqual(result["pending_count"], 0)
        self.assertFalse(self.r_receipts.exists())
        self.assertEqual(list(self.r_domain.glob(".pull*")), [])

    def test_ping_rejects_extra_or_unknown_fields_and_ops(self):
        for data in (
                {"target_pane": RP.R_PANE, "ref": "1" * 32},
                {"target_pane": RP.R_PANE, "sid": "c" + "1" * 11},
                {"target_pane": RP.R_PANE, "extra": True},
                {"target_pane": "w9:p99"},
                {},
        ):
            with self.subTest(data=data):
                frame, req = self._frame(data=data)
                rc, _out, result = self._send_frame(frame, req)
                self.assertEqual(result, {"ok": False, "exit": 11})
        frame, req = self._frame(op="unknown-op")
        rc, out, result = self._send_frame(frame, req)
        self.assertEqual(rc, 11)
        self.assertIsNone(result)
        self.assertFalse(self.r_receipts.exists())
        self.assertEqual(list(self.r_domain.glob(".pull*")), [])

    def test_ping_pending_count_and_read_only_scan(self):
        self.r_receipts.mkdir(mode=0o700)
        path = self.r_receipts / "c123456789ab.json"
        path.write_text(json.dumps({"status": "registered"}), encoding="utf-8")
        os.chmod(path, 0o600)
        before = self._snapshot(self.r_receipts)
        frame, req = self._frame()
        rc, _out, result = self._send_frame(frame, req)
        self.assertEqual(rc, 0)
        self.assertEqual(result.get("pending_count"), 1)
        self.assertIs(type(result.get("pending_count")), int)
        self.assertEqual(self._snapshot(self.r_receipts), before)
        self.assertFalse((self.r_receipts / ".pull-nonces").exists())
        for status, expected in (("ready", 1), ("acked", 0),
                                 ("cancelled", 0)):
            path.write_text(json.dumps({"status": status}),
                            encoding="utf-8")
            os.chmod(path, 0o600)
            before = self._snapshot(self.r_receipts)
            frame, req = self._frame()
            rc, _out, result = self._send_frame(frame, req)
            self.assertEqual(result.get("pending_count"), expected, status)
            self.assertEqual(self._snapshot(self.r_receipts), before)
        path.write_text("{corrupt", encoding="utf-8")
        os.chmod(path, 0o600)
        before = self._snapshot(self.r_receipts)
        frame, req = self._frame()
        rc, _out, result = self._send_frame(frame, req)
        self.assertEqual(result, {"ok": False, "exit": 11})
        self.assertEqual(self._snapshot(self.r_receipts), before)
        self.assertFalse((self.r_receipts / ".pull-nonces").exists())

    def test_pull_probe_and_static_doctor_stay_separate(self):
        events = Path(self.f.tmp.name) / "events"
        proc = TP.invoke(self.f, "o", [
            "doctor", "--task-pull", "--machine", RP.M,
            "--target", RP.R_PANE, "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(set(doc), {"ok", "task_pull", "items"})
        self.assertEqual(len(doc["items"]), 10)
        self.assertEqual(doc["task_pull"]["end_to_end"], "unverified")
        self.assertFalse(events.exists() and
                         "o run" in events.read_text(encoding="utf-8"))
        proc2 = TP.invoke(self.f, "o", ["@probe"])
        self.assertEqual(proc2.returncode, 0, (proc2.stdout, proc2.stderr))
        result = json.loads(proc2.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(set(result), PING_KEYS)
        self.assertIs(result["ok"], True)
        self.assertEqual(result["op"], "ping")
        self.assertIs(type(result["pending_count"]), int)


if __name__ == "__main__":
    unittest.main()
