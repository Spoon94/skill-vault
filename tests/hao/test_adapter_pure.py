"""Pure tests for adapter.py lifecycle helpers."""
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "hao", "scripts"))
import adapter  # noqa: E402


def _lease(**kw):
    now = time.time()
    d = {
        "version": 1, "run_id": "run-1", "lease": "0123456789abcdef",
        "created_by_grant_id": "grant-1", "caller_pane": "w1:p1",
        "caller_generation": "active", "domain_id": "d" * 32,
        "machine": "lab", "target_pane": "w9:p2",
        "resource_type": "loop_only", "pane_id": "w9:p8",
        "terminal_id": "term-helper", "foreground_pgid": 7000,
        "loop_pid": 7000, "remote_domain_id": "e" * 32,
        "created_at": now - 10, "last_used_at": now,
        "expires_at": now + 3600, "state": "active",
    }
    d.update(kw)
    return d


def _pane(**kw):
    d = {"pane_id": "w9:p8", "terminal_id": "term-helper", "label": "",
         "agent": None, "agent_session": None}
    d.update(kw)
    return d


class TestAdapterPure(unittest.TestCase):
    def test_parse_process_info_known_and_unknown(self):
        known = adapter.parse_process_info({"result": {"process_info": {
            "foreground_process_group_id": 7000, "shell_pid": 6900,
            "foreground_processes": [{"pid": 7000, "name": "python3"}]}}})
        self.assertEqual(known, {"known": True, "foreground_pgid": 7000,
                                 "shell_pid": 6900,
                                 "foreground_pids": [7000]})
        for bad in ({}, {"result": {}}, None, [], {"result": {
                "process_info": {"shell_pid": "bad"}}},
                "text"):
            with self.subTest(bad=bad):
                self.assertFalse(adapter.parse_process_info(bad)["known"])

    def test_validate_lease_closed_set_and_types(self):
        good = _lease()
        self.assertTrue(adapter.validate_lease(good))
        self.assertFalse(adapter.validate_lease(None))
        self.assertFalse(adapter.validate_lease(dict(good, extra=1)))
        missing = dict(good)
        missing.pop("lease")
        self.assertFalse(adapter.validate_lease(missing))
        for kw in ({"version": True}, {"version": 2},
                   {"resource_type": "other"}, {"state": "idle"},
                   {"created_at": True}, {"expires_at": float("nan")},
                   {"domain_id": "x"}, {"remote_domain_id": None},
                   {"foreground_pgid": True}, {"loop_pid": -1},
                   {"caller_generation": True}, {"machine": ""},
                   {"lease": 12}):
            with self.subTest(kw=kw):
                self.assertFalse(adapter.validate_lease(_lease(**kw)))

    def test_authorize_scope_expiry_and_grant(self):
        exp = time.time() + 60
        self.assertEqual(
            adapter.authorize("start", "run-1", "grant-1", "lab", "w9:p2",
                              ["start"], exp), (True, "ok"))
        self.assertEqual(
            adapter.authorize("start", "", "grant-1", "lab", "w9:p2",
                              ["start"], exp),
            (False, "authorization_required"))
        self.assertEqual(
            adapter.authorize("start", "run-1", None, "lab", "w9:p2",
                              ["start"], exp),
            (False, "authorization_required"))
        self.assertEqual(
            adapter.authorize("start", "run-1", "grant-1", "lab", "w9:p2",
                              ["release"], exp),
            (False, "authorization_required"))
        self.assertEqual(
            adapter.authorize("start", "run-1", "grant-1", "lab", "w9:p2",
                              ["start"], exp, now=exp + 1),
            (False, "authorization_required"))
        self.assertEqual(
            adapter.authorize("probe", "run-1", "grant-1", "lab", "w9:p2",
                              ["start"], exp),
            (False, "authorization_required"))
        plan = {"run_id": "run-1", "grant_id": "grant-1", "machine": "lab",
                "target_pane": "w9:p2", "scope": ["release"],
                "expires_at": exp}
        self.assertEqual(
            adapter.authorize("release", "run-1", plan, "lab", "w9:p2",
                              None, None), (True, "ok"))
        self.assertEqual(
            adapter.authorize("release", "other", plan, "lab", "w9:p2",
                              ["release"], exp),
            (False, "authorization_required"))

    def _eval(self, lease=None, **kw):
        args = {
            "lease": _lease() if lease is None else lease,
            "actor_pane": "w1:p1", "actor_grant_id": "grant-1",
            "pane_meta": _pane(),
            "proc_info": {"known": True, "foreground_pgid": 7000,
                          "shell_pid": 6900, "foreground_pids": [7000]},
            "ping_result": {"pending_count": 0, "loop_pid": 7000},
            "local_pending": False, "reviews_clear": True,
            "close_permitted": True,
        }
        args.update(kw)
        return adapter.evaluate_release(**args)

    def test_evaluate_release_all_guards_and_success(self):
        ok = self._eval()
        self.assertEqual(ok, {"allowed": True, "rc": 0,
                              "reason": "released", "next": "none"})
        self.assertEqual(self._eval(lease="bad"),
                         {"allowed": False, "rc": 6,
                          "reason": "borrowed", "next": "leave_untouched"})
        self.assertEqual(
            self._eval(actor_pane="w1:p2"),
            {"allowed": False, "rc": 11, "reason": "authorization_required",
             "next": "ask_admin"})
        self.assertEqual(
            self._eval(actor_grant_id="other"),
            {"allowed": False, "rc": 11, "reason": "authorization_required",
             "next": "ask_admin"})
        self.assertEqual(
            self._eval(close_permitted=False),
            {"allowed": False, "rc": 11, "reason": "authorization_required",
             "next": "ask_admin"})
        self.assertEqual(
            self._eval(pane_meta=_pane(terminal_id="other")),
            {"allowed": False, "rc": 11, "reason": "identity_changed",
             "next": "revalidate_route"})
        self.assertEqual(
            self._eval(ping_result=None),
            {"allowed": False, "rc": 8, "reason": "unknown",
             "next": "recheck_lease"})
        self.assertEqual(
            self._eval(ping_result={"pending_count": 0, "loop_pid": 7001}),
            {"allowed": False, "rc": 11, "reason": "identity_changed",
             "next": "revalidate_route"})
        self.assertEqual(
            self._eval(proc_info={"known": True, "foreground_pgid": 7002,
                                  "shell_pid": 6900,
                                  "foreground_pids": [7002]}),
            {"allowed": False, "rc": 11, "reason": "identity_changed",
             "next": "revalidate_route"})
        self.assertEqual(
            self._eval(local_pending=True),
            {"allowed": False, "rc": 6, "reason": "busy",
             "next": "reconcile_original"})
        self.assertEqual(
            self._eval(reviews_clear=False),
            {"allowed": False, "rc": 6, "reason": "busy",
             "next": "reconcile_original"})
        self.assertEqual(
            self._eval(ping_result={"pending_count": 1, "loop_pid": 7000}),
            {"allowed": False, "rc": 6, "reason": "busy",
             "next": "reconcile_original"})
        now = time.time()
        self.assertEqual(
            self._eval(lease=_lease(state="closing", expires_at=now - 1),
                       now=now),
            {"allowed": False, "rc": 8, "reason": "unknown",
             "next": "recheck_lease"})
        self.assertEqual(
            self._eval(lease=_lease(state="starting", expires_at=now - 1),
                       now=now),
            {"allowed": False, "rc": 8, "reason": "unknown",
             "next": "recheck_lease"})


if __name__ == "__main__":
    unittest.main()
