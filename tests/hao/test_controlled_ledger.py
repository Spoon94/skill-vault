"""Unit tests for controlled ledger atomic transitions and boundary mode state."""
import hashlib
import json
import os
import tempfile
import threading
import time
import types
import importlib.machinery
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys_path_added = os.path.join(HERE, "..", "..", "hao", "scripts")
import sys
if sys_path_added not in sys.path:
    sys.path.insert(0, sys_path_added)

import ledger as ledger_mod  # noqa: E402

_loader = importlib.machinery.SourceFileLoader(
    "hao_ctl_ledger_tests", os.path.join(HERE, "..", "..", "hao", "scripts", "hao"))
hao = types.ModuleType("hao_ctl_ledger_tests")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

TOK = "hao-" + "0123456789abcdef"
TOK2 = "hao-" + "fedcba9876543210"
G_CALLER = "a" * 32
G_TARGET = "b" * 32


def make_rec(kind="cross_tier_downlink", **over):
    now = time.time()
    rec = {
        "record_kind": kind,
        "boundary_mode": "default",
        "route_class": ("trusted_to_untrusted_default" if kind == "cross_tier_downlink"
                        else "trusted_to_trusted_free"),
        "shortid": None,
        "token": TOK,
        "caller": "w1:p1",
        "caller_pane": "w1:p1",
        "caller_grant_id": G_CALLER,
        "target": "w1:p2",
        "target_pane": "w1:p2",
        "machine": None,
        "target_machine": None,
        "target_label": "hao-birch-developer",
        "target_grant_id": G_TARGET if kind == "trusted_peer" else None,
        "status": "running",
        "delivery": "sent",
        "created": now - 5.0,
        "updated": now - 5.0,
        "expires_at": now + 600.0,
        "summary": None,
        "done_at": None,
        "reply_version": None,
    }
    rec.update(over)
    return rec


class ControlledLedgerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.state = os.path.join(self.tmp.name, "tasks")
        os.makedirs(self.state, mode=0o700)
        os.chmod(self.state, 0o700)
        self._patches = [
            mock.patch.dict(os.environ, {"HAO_STATE_DIR": self.state}),
            mock.patch.dict(os.environ, {"HAO_EGRESS_CONFIG": ""}, clear=False),
        ]
        self._patches[0].start()
        # do not set HAO_EGRESS_CONFIG unless test asks; ensure removed
        os.environ.pop("HAO_EGRESS_CONFIG", None)

    def tearDown(self):
        os.environ.pop("HAO_STATE_DIR", None)
        os.environ.pop("HAO_EGRESS_CONFIG", None)
        self.tmp.cleanup()

    def l(self):
        return ledger_mod.Ledger()

    def write_rec(self, rec, sid="c" + "1" * 11):
        rec = dict(rec)
        rec["shortid"] = sid
        path = os.path.join(self.state, sid + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(rec, fh)
        os.chmod(path, 0o600)
        return sid

    def read_bytes(self, sid):
        with open(os.path.join(self.state, sid + ".json"), "rb") as fh:
            return fh.read()

    def snap(self, rec):
        return {k: rec[k] for k in ("caller_pane", "target_pane", "created",
                                    "expires_at", "target_label")}

    def complete_kwargs(self, rec, summary="result-body-1"):
        return dict(
            expected_kind=rec["record_kind"], expected_token=rec["token"],
            expected_caller_grant_id=rec["caller_grant_id"],
            expected_target_grant_id=rec.get("target_grant_id"),
            expected_snapshot=self.snap(rec), summary=summary,
        )

    def claim_kwargs(self, rec, version=1):
        return dict(
            expected_kind=rec["record_kind"], expected_token=rec["token"],
            expected_caller_grant_id=rec["caller_grant_id"],
            expected_target_grant_id=rec.get("target_grant_id"),
            expected_snapshot=self.snap(rec), expected_reply_version=version,
        )

    def cancel_kwargs(self, rec):
        return dict(
            expected_kind=rec["record_kind"], expected_token=rec["token"],
            expected_caller_grant_id=rec["caller_grant_id"],
            expected_target_grant_id=rec.get("target_grant_id"),
        )

    def assertRaisesExit(self, exit_code, fn, *a, **kw):
        with self.assertRaises(Exception) as cm:
            fn(*a, **kw)
        exc = cm.exception
        self.assertEqual(getattr(exc, "exit_code", None), exit_code,
                         (type(exc), getattr(exc, "code", None),
                          getattr(exc, "exit_code", None), exc))
        return exc

    def test_is_controlled_rec_and_legacy_predicate_unchanged(self):
        for kind in ("trusted_peer", "cross_tier_downlink"):
            r = {"record_kind": kind}
            self.assertTrue(ledger_mod._is_controlled_rec(r))
            self.assertFalse(ledger_mod._is_protected_rec(r))
        self.assertFalse(ledger_mod._is_controlled_rec({}))
        self.assertFalse(ledger_mod._is_controlled_rec(None))


    def test_complete_once_and_claim_once_tombstone_no_body(self):
        rec = make_rec()
        sid = self.write_rec(rec)
        l = self.l()
        l.complete_controlled_once(sid, **self.complete_kwargs(rec, "first-body"))
        after_done = json.loads(self.read_bytes(sid))
        self.assertEqual(after_done["status"], "done")
        self.assertEqual(after_done["summary"], "first-body")
        self.assertEqual(after_done["reply_version"], 1)

        # second complete refused with exit 11 and bytes unchanged
        before = self.read_bytes(sid)
        self.assertRaisesExit(11, l.complete_controlled_once, sid,
                              **self.complete_kwargs(rec, "second-body"))
        self.assertEqual(self.read_bytes(sid), before)

        # claim returns summary, leaves consumed tombstone without summary/token
        out = l.claim_and_consume_controlled(sid, **self.claim_kwargs(rec, 1))
        self.assertEqual(out.get("summary"), "first-body")
        tomb = json.loads(self.read_bytes(sid))
        self.assertEqual(tomb.get("status"), "consumed")
        self.assertEqual(tomb.get("record_kind"), rec["record_kind"])
        self.assertNotIn("summary", tomb)
        self.assertNotIn("token", tomb)

        # late complete or claim after consumed -> exit 3, file unchanged
        before_t = self.read_bytes(sid)
        self.assertRaisesExit(3, l.complete_controlled_once, sid,
                              **self.complete_kwargs(rec, "late-body"))
        self.assertEqual(self.read_bytes(sid), before_t)
        self.assertRaisesExit(3, l.claim_and_consume_controlled, sid,
                              **self.claim_kwargs(rec, 1))

    def test_complete_rejects_token_shortid_mismatch_expired_and_delivery_pending(self):
        rec = make_rec()
        sid = self.write_rec(rec)
        before = self.read_bytes(sid)
        l = self.l()
        # wrong token value
        kw = self.complete_kwargs(rec, "x")
        kw["expected_token"] = TOK2
        self.assertRaisesExit(11, l.complete_controlled_once, sid, **kw)
        # expired record (now >= expires_at)
        past = make_rec(expires_at=time.time() - 10)
        sid2 = self.write_rec(past, "c" + "2" * 11)
        b2 = self.read_bytes(sid2)
        self.assertRaisesExit(11, l.complete_controlled_once, sid2,
                              **self.complete_kwargs(past, "x"))
        self.assertEqual(self.read_bytes(sid2), b2)
        # delivery not sent yet
        pend = make_rec(delivery="pending")
        sid3 = self.write_rec(pend, "c" + "3" * 11)
        self.assertRaisesExit(11, l.complete_controlled_once, sid3,
                              **self.complete_kwargs(pend, "x"))
        # missing record -> exit 3
        self.assertRaisesExit(3, l.complete_controlled_once,
                              "c" + "9" * 11, **kw)
        self.assertEqual(self.read_bytes(sid), before)
        self.assertFalse(os.path.exists(os.path.join(self.state, "c" + "9" * 11 + ".json")))

    def test_concurrent_double_complete_only_one_wins(self):
        rec = make_rec()
        sid = self.write_rec(rec)
        barrier = threading.Barrier(2)
        outcomes = []

        def worker(body):
            inst = ledger_mod.Ledger()
            barrier.wait(timeout=5)
            try:
                inst.complete_controlled_once(sid, **self.complete_kwargs(rec, body))
                outcomes.append(("ok", body))
            except Exception as exc:
                outcomes.append(("err", getattr(exc, "exit_code", None)))

        t1 = threading.Thread(target=worker, args=("body-A",))
        t2 = threading.Thread(target=worker, args=("body-B",))
        t1.start(); t2.start(); t1.join(10); t2.join(10)
        oks = [b for k, b in outcomes if k == "ok"]
        errs = [c for k, c in outcomes if k == "err"]
        self.assertEqual(len(oks), 1, outcomes)
        self.assertEqual(errs, [11], outcomes)
        self.assertEqual(json.loads(self.read_bytes(sid))["summary"], oks[0])

    def test_concurrent_double_claim_only_one_gets_body(self):
        rec = make_rec(status="done", summary="secret-body",
                       done_at=time.time(), reply_version=1)
        sid = self.write_rec(rec)
        barrier = threading.Barrier(2)
        outcomes = []

        def worker():
            inst = ledger_mod.Ledger()
            barrier.wait(timeout=5)
            try:
                out = inst.claim_and_consume_controlled(sid, **self.claim_kwargs(rec, 1))
                outcomes.append(("ok", out.get("summary")))
            except Exception as exc:
                outcomes.append(("err", getattr(exc, "exit_code", None)))

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start(); t2.start(); t1.join(10); t2.join(10)
        oks = [s for k, s in outcomes if k == "ok"]
        errs = [c for k, c in outcomes if k == "err"]
        self.assertEqual(oks, ["secret-body"], outcomes)
        self.assertEqual(errs, [3], outcomes)

    def test_cancel_semantics_and_corrupt_json_exit_8_no_overwrite(self):
        rec = make_rec()
        sid = self.write_rec(rec)
        l = self.l()
        r1 = l.cancel_controlled_running(sid, **self.cancel_kwargs(rec))
        self.assertTrue(r1.get("changed") if isinstance(r1, dict) else True)
        self.assertEqual(json.loads(self.read_bytes(sid))["status"], "cancelled")
        b1 = self.read_bytes(sid)
        # idempotent second cancel: no write, file bytes unchanged
        r2 = l.cancel_controlled_running(sid, **self.cancel_kwargs(rec))
        self.assertIsNotNone(r2)
        self.assertEqual(self.read_bytes(sid), b1)

        # cancel on done -> exit 6, file unchanged
        done_rec = make_rec(status="done", summary="done-body", done_at=time.time(), reply_version=1)
        sid2 = self.write_rec(done_rec, "c" + "4" * 11)
        b2 = self.read_bytes(sid2)
        self.assertRaisesExit(6, l.cancel_controlled_running, sid2,
                              **self.cancel_kwargs(done_rec))
        self.assertEqual(self.read_bytes(sid2), b2)

        # corrupt JSON -> exit 8 and bytes untouched
        bad_sid = "c" + "5" * 11
        with open(os.path.join(self.state, bad_sid + ".json"), "wb") as fh:
            fh.write(b"{broken json")
        bb = self.read_bytes(bad_sid)
        self.assertRaisesExit(8, l.complete_controlled_once, bad_sid,
                              **self.complete_kwargs(rec, "x"))
        self.assertEqual(self.read_bytes(bad_sid), bb)


class BoundaryModeStateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.state = os.path.join(self.tmp.name, "tasks")
        self.trust_root = os.path.join(self.tmp.name, "trust-root")
        self._old = {k: os.environ.get(k) for k in (
            "HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
            "HAO_EGRESS_CONFIG")}
        os.environ.pop("HAO_EGRESS_CONFIG", None)
        os.environ["HAO_STATE_DIR"] = self.state
        os.environ["HAO_TRUST_DIR"] = self.trust_root
        os.environ["HAO_TRUST_DOMAIN"] = "local"

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def control_dir(self):
        return os.path.join(self.trust_root, "local")

    def mode(self):
        with mock.patch.object(hao, "_trust_lock_root",
                               return_value=os.path.join(self.tmp.name, "locks")):
            return hao._boundary_mode_state()[0]

    def valid_egress_dict(self):
        cfg = {
            "schema_version": 1, "revision": 1,
            "contract_id": "c-test-v1", "expires_at": "2099-12-22T00:00:00Z",
            "allowed_recipients": ["birch"], "deny_terms": [],
            "release_tickets": [],
        }
        return {
            "mode": "enhanced", "config": cfg, "tickets": {}, "slots": {},
            "groups": {}, "threads": {}, "scope_usage": {},
        }

    def write_egress(self, data, mode=0o600):
        os.makedirs(self.control_dir(), mode=0o700, exist_ok=True)
        os.chmod(self.control_dir(), 0o700)
        p = os.path.join(self.control_dir(), ".boundary-egress")
        with open(p, "w", encoding="utf-8") as fh:
            if isinstance(data, (bytes, str)):
                fh.write(data)
            else:
                json.dump(data, fh)
        os.chmod(p, mode)
        return p

    def test_missing_state_dir_is_default_and_read_only(self):
        m = self.mode()
        self.assertEqual(m, "default")
        self.assertFalse(os.path.exists(self.state), "mode probe must not create state dir")

    def test_env_key_present_even_empty_string_is_enhanced(self):
        os.environ["HAO_EGRESS_CONFIG"] = ""
        self.assertEqual(self.mode(), "enhanced")
        os.environ["HAO_EGRESS_CONFIG"] = "/nonexistent/path.json"
        self.assertEqual(self.mode(), "enhanced")

    def test_valid_persisted_state_enhanced_even_without_env_and_without_mode_key(self):
        d = self.valid_egress_dict()
        self.write_egress(d)
        self.assertEqual(self.mode(), "enhanced")
        # legacy state without mode key is accepted
        d2 = self.valid_egress_dict()
        d2.pop("mode")
        self.write_egress(d2)
        self.assertEqual(self.mode(), "enhanced")

    def test_corrupt_state_invalid_even_with_env_set(self):
        self.write_egress("{not json")
        self.assertEqual(self.mode(), "invalid")
        self.write_egress(self.valid_egress_dict(), mode=0o644)
        self.assertEqual(self.mode(), "invalid")
        bad = self.valid_egress_dict()
        bad["mode"] = "unknown"
        self.write_egress(bad)
        self.assertEqual(self.mode(), "invalid")
        # missing one of required quota dicts
        bad2 = self.valid_egress_dict()
        bad2.pop("slots")
        self.write_egress(bad2)
        self.assertEqual(self.mode(), "invalid")
        # env set cannot rescue corrupt persisted state
        os.environ["HAO_EGRESS_CONFIG"] = "/tmp/whatever.json"
        self.assertEqual(self.mode(), "invalid")


if __name__ == "__main__":
    unittest.main()
