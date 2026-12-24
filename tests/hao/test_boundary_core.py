import copy
import datetime
import io
import json
import os
import stat
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

_loader = SourceFileLoader(
    "boundary_core_test",
    os.path.join(os.path.dirname(__file__), "..", "..", "hao", "scripts",
                 "boundary.py"))
boundary = types.ModuleType(_loader.name)
_loader.exec_module(boundary)

_MODULE_ENV_KEYS = ("HAO_STATE_DIR", "HERDR_PANE_ID", "HERDR_ENV",
                    "HERDR_WORKSPACE_ID", "HAO_EGRESS_CONFIG",
                    "HAO_ABORT_ALLOW")
_SAVED_MODULE_ENV = None


def setUpModule():
    global _SAVED_MODULE_ENV
    _SAVED_MODULE_ENV = {k: os.environ.get(k) for k in _MODULE_ENV_KEYS}
    for key in _MODULE_ENV_KEYS:
        os.environ.pop(key, None)


def tearDownModule():
    saved = _SAVED_MODULE_ENV or {}
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

ROLES = {"techlead", "orchestrator", "analyst", "developer", "architect",
         "auditor", "reviewer"}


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


def task_fields(**overrides):
    fields = {
        "scope": "checkout",
        "goal": "Add nil-guard when parsing optional billing profile in "
                "checkout handler.",
        "target_files": "src/checkout/profile.py,tests/test_profile.py",
        "constraints": "Keep public response schema unchanged;Cover null "
                       "profile with synthetic unit test",
        "fixture": "SYNTHETIC: {account: 'acct_demo', tier: 'standard', "
                   "profile: null}",
    }
    fields.update(overrides)
    return fields


def explain_fields(**overrides):
    fields = {
        "scope": "checkout",
        "symptom": "duplicate_write_on_retry",
        "root_cause_class": "missing_idempotency_key",
        "mechanism": "Retry from <CLIENT_A> enters worker before commit "
                     "completes. Second write skips dedupe when <FIELD_X> is "
                     "empty.",
        "expected_fix": "Require unique idempotency key before write and "
                        "return cached result on replay.",
    }
    fields.update(overrides)
    return fields


class TestParseLabel(unittest.TestCase):
    def test_old_labels_are_untrusted(self):
        for label in ("hao-birch", "hao-birch-developer",
                      "hao-birch-old-role"):
            with self.subTest(label=label):
                parsed = boundary.parse_label(label, ROLES)
                self.assertIsNone(parsed["trust_marker"])
                self.assertFalse(parsed["trusted"])
                self.assertEqual(parsed["trust_state"], "absent")
                self.assertEqual(parsed["name"], "birch")
        self.assertEqual(
            boundary.parse_label("hao-birch-old-role", ROLES)["role"],
            "old-role")

    def test_trusted_label_active(self):
        parsed = boundary.parse_label("hao-raven-analyst-#trusted", ROLES)
        self.assertEqual(parsed["name"], "raven")
        self.assertEqual(parsed["role"], "analyst")
        self.assertEqual(parsed["trust_marker"], "trusted")
        self.assertTrue(parsed["trusted"])
        self.assertEqual(parsed["trust_state"], "active")
        self.assertEqual(
            boundary.trust_fields("hao-raven-analyst-#trusted", ROLES),
            {"trust_marker": "trusted", "effective_trust": "trusted",
             "trust_state": "active"})

    def test_invalid_hash_labels(self):
        labels = (
            "hao-raven-#trusted",
            "hao-raven-analyst-#trusted-#trusted",
            "hao-raven-analyst-#TRUSTED",
            "hao-raven-analyst-extra-#trusted",
            "hao-raven-analyst-ish-#trusted",
            "hao-raven-developer-#trusted-x",
        )
        for label in labels:
            with self.subTest(label=label):
                parsed = boundary.parse_label(label, ROLES)
                self.assertIsNone(parsed["trust_marker"])
                self.assertFalse(parsed["trusted"])
                self.assertEqual(parsed["trust_state"], "invalid")
                self.assertIsNone(parsed["role"])

    def test_unknown_role_trusted_is_invalid(self):
        parsed = boundary.parse_label("hao-raven-custodian-#trusted", ROLES)
        self.assertEqual(parsed["trust_state"], "invalid")
        self.assertFalse(parsed["trusted"])

    def test_presence_degrades_trust(self):
        label = "hao-raven-analyst-#trusted"
        unadopted = boundary.parse_label(label, ROLES, "unadopted")
        self.assertFalse(unadopted["trusted"])
        self.assertIsNone(unadopted["trust_marker"])
        self.assertEqual(unadopted["trust_state"], "unadopted")
        self.assertEqual(unadopted["role"], "analyst")
        stale = boundary.parse_label(label, ROLES, "offline")
        self.assertFalse(stale["trusted"])
        self.assertEqual(stale["trust_state"], "stale")
        self.assertEqual(
            boundary.trust_fields(label, ROLES, "offline"),
            {"trust_marker": None, "effective_trust": "untrusted",
             "trust_state": "stale"})

    def test_coordinator_requires_active_trust(self):
        coord = boundary.parse_label("hao-cedar-techlead-#trusted", ROLES)
        self.assertTrue(boundary.is_coordinator(coord))
        handler = boundary.parse_label("hao-raven-analyst-#trusted", ROLES)
        self.assertFalse(boundary.is_coordinator(handler))
        untrusted = boundary.parse_label("hao-cedar-techlead", ROLES)
        self.assertFalse(boundary.is_coordinator(untrusted))
        orch = boundary.parse_label("hao-birch-orchestrator-#trusted", ROLES)
        self.assertTrue(boundary.is_coordinator(orch))

    def test_plain_label_has_no_identity(self):
        parsed = boundary.parse_label("plain", ROLES)
        self.assertIsNone(parsed["name"])
        self.assertIsNone(parsed["role"])
        self.assertEqual(parsed["trust_state"], "absent")


class TestRoutes(unittest.TestCase):
    UNTRUSTED = "hao-birch-developer"
    COORD = "hao-cedar-techlead-#trusted"
    HANDLER = "hao-raven-analyst-#trusted"

    def route(self, caller, target, cmd, **kw):
        return boundary.check_route(caller, target, ROLES, cmd, **kw)

    def test_untrusted_to_untrusted_ordinary(self):
        for cmd in ("ask", "say", "wait", "done", "result"):
            with self.subTest(cmd=cmd):
                d = self.route(self.UNTRUSTED, self.UNTRUSTED, cmd)
                self.assertTrue(d["allowed"])
        self.assertFalse(self.route(self.UNTRUSTED, self.UNTRUSTED, "ask",
                                    classification="sensitive")["allowed"])

    def test_untrusted_to_coordinator(self):
        for enhanced in (False, True):
            for cmd in ("ask", "say"):
                for cls in (None, "ordinary", "sensitive"):
                    d = self.route(self.UNTRUSTED, self.COORD, cmd,
                                   classification=cls, enhanced=enhanced)
                    self.assertFalse(d["allowed"])
                    self.assertEqual(d["error_code"], "E_ROUTE_DENIED")
            for kw in ({"wait": True}, {"as_human": True},
                       {"classification": "ordinary", "wait": True}):
                d = self.route(self.UNTRUSTED, self.COORD, "ask",
                               enhanced=enhanced, **kw)
                self.assertFalse(d["allowed"])
                self.assertEqual(d["error_code"], "E_ROUTE_DENIED")

    def test_untrusted_to_handler_always_denied(self):
        for cmd in ("ask", "say", "wait", "done", "result"):
            with self.subTest(cmd=cmd):
                d = self.route(self.UNTRUSTED, self.HANDLER, cmd,
                               classification="ordinary", as_human=True,
                               wait=True)
                self.assertFalse(d["allowed"])
                self.assertEqual(d["error_code"], "E_ROUTE_DENIED")

    def test_coordinator_to_untrusted_requires_card_or_release(self):
        d_def = self.route(self.COORD, self.UNTRUSTED, "ask", classification="ordinary")
        self.assertTrue(d_def["allowed"])
        self.assertEqual(d_def["route_class"], "trusted_to_untrusted_default")
        self.assertEqual(self.route(self.COORD, self.UNTRUSTED, "ask",
                                    classification="sensitive")["error_code"],
                         "E_ROUTE_DENIED")
        self.assertEqual(self.route(self.COORD, self.UNTRUSTED, "ask",
                                    classification="ordinary", card="task")["error_code"],
                         "E_CONTRACT_INVALID")
        self.assertEqual(self.route(self.COORD, self.UNTRUSTED, "release")["error_code"],
                         "E_CONTRACT_INVALID")
        self.assertEqual(self.route(self.COORD, self.UNTRUSTED, "say",
                                    classification="ordinary")["error_code"],
                         "E_ROUTE_DENIED")
        self.assertEqual(
            self.route(self.COORD, self.UNTRUSTED, "ask",
                       classification="ordinary", enhanced=True)["error_code"],
            "E_CARD_REQUIRED")
        card = self.route(self.COORD, self.UNTRUSTED, "ask",
                          classification="ordinary", card="task", enhanced=True)
        self.assertTrue(card["allowed"])
        self.assertEqual(card["route_class"], "coord_to_untrusted_card")
        self.assertTrue(self.route(self.COORD, self.UNTRUSTED, "release", enhanced=True)["allowed"])
        self.assertEqual(
            self.route(self.COORD, self.UNTRUSTED, "say",
                       classification="ordinary", enhanced=True)["error_code"],
            "E_ROUTE_DENIED")
        self.assertEqual(
            self.route(self.COORD, self.UNTRUSTED, "wake", enhanced=True)["error_code"],
            "E_ROUTE_DENIED")

    def test_coordinator_to_trusted_sensitive(self):
        for target in (self.COORD, self.HANDLER):
            with self.subTest(target=target):
                d = self.route(self.COORD, target, "ask",
                               classification="sensitive", enhanced=True)
                self.assertTrue(d["allowed"])
                self.assertTrue(self.route(self.COORD, target, "wait",
                                           enhanced=True)["allowed"])
                self.assertFalse(self.route(self.COORD, target, "say",
                                            classification="sensitive",
                                            enhanced=True)["allowed"])
        self.assertEqual(
            self.route(self.COORD, self.HANDLER, "ask", enhanced=True)["error_code"],
            "E_CLASSIFICATION_REQUIRED")
        self.assertEqual(
            self.route(self.COORD, self.HANDLER, "ask",
                       classification="sensitive")["error_code"],
            "E_CONTRACT_INVALID")
        self.assertTrue(self.route(self.COORD, self.HANDLER, "ask")["allowed"])

    def test_handler_star_topology(self):
        self.assertEqual(
            self.route(self.HANDLER, self.UNTRUSTED, "ask",
                       classification="sensitive", enhanced=True)["error_code"],
            "E_ROUTE_DENIED")
        self.assertEqual(
            self.route(self.HANDLER, self.HANDLER, "ask",
                       classification="sensitive", enhanced=True)["error_code"],
            "E_ROUTE_DENIED")
        d = self.route(self.HANDLER, self.COORD, "wait", enhanced=True)
        self.assertTrue(d["allowed"])
        self.assertEqual(d["route_class"], "trusted_to_coord")
        self.assertEqual(
            self.route(self.HANDLER, self.COORD, "say",
                       classification="sensitive", enhanced=True)["error_code"],
            "E_ROUTE_DENIED")
        self.assertTrue(self.route(self.HANDLER, self.UNTRUSTED, "ask",
                                   classification="ordinary")["allowed"])
        self.assertEqual(
            self.route(self.HANDLER, self.UNTRUSTED, "ask",
                       classification="sensitive")["error_code"],
            "E_ROUTE_DENIED")

    def test_human_terminal_rules(self):
        self.assertTrue(self.route(None, self.UNTRUSTED, "ask")["allowed"])
        self.assertTrue(self.route(None, self.COORD, "ask",
                                   classification="ordinary")["allowed"])
        self.assertEqual(
            self.route(None, self.HANDLER, "ask",
                       classification="ordinary")["error_code"],
            "E_CALLER_UNKNOWN")
        self.assertEqual(
            self.route(None, self.HANDLER, "ask",
                       classification="sensitive")["error_code"],
            "E_CALLER_UNKNOWN")
        self.assertEqual(
            self.route(None, self.HANDLER, "ask",
                       classification="sensitive", as_human=True,
                       wait=True, is_tty=False)["error_code"],
            "E_CALLER_UNKNOWN")
        d = self.route(None, self.HANDLER, "ask",
                       classification="sensitive", as_human=True, wait=True,
                       is_tty=True, enhanced=True)
        self.assertTrue(d["allowed"])
        self.assertEqual(d["route_class"], "human_to_trusted")
        self.assertEqual(
            self.route(None, self.HANDLER, "ask",
                       classification="sensitive", as_human=True, wait=True,
                       is_tty=True)["error_code"],
            "E_CONTRACT_INVALID")
        self.assertTrue(self.route(None, self.COORD, "ask",
                                   classification="sensitive", as_human=True,
                                   wait=True, is_tty=True, enhanced=True)["allowed"])
        self.assertEqual(
            self.route(None, self.COORD, "wait")["error_code"],
            "E_ROUTE_DENIED")

    def test_inactive_trusted_target_binding_error(self):
        for presence in ("unadopted", "offline"):
            with self.subTest(presence=presence):
                d = boundary.check_route(
                    self.COORD, self.HANDLER, ROLES, "ask",
                    classification="sensitive", target_presence=presence)
                self.assertFalse(d["allowed"])
                self.assertEqual(d["error_code"], "E_TRUST_BINDING")

    def test_management_route_helper(self):
        untrusted = boundary.classify_actor(self.UNTRUSTED, ROLES)
        coord = boundary.classify_actor(self.COORD, ROLES)
        handler = boundary.classify_actor(self.HANDLER, ROLES)
        self.assertTrue(boundary.check_management_route(
            coord, handler, "cancel")["allowed"])
        self.assertEqual(boundary.check_management_route(
            untrusted, handler, "cancel")["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(boundary.check_management_route(
            handler, untrusted, "stop")["error_code"], "E_ROUTE_DENIED")
        self.assertTrue(boundary.check_management_route(
            untrusted, untrusted, "status")["allowed"])

    def test_human_invocation_gate(self):
        self.assertEqual(
            boundary.validate_human_invocation(
                "ask", True, True, True, "hao-birch-developer"),
            "E_ROUTE_DENIED")
        self.assertEqual(
            boundary.validate_human_invocation("wait", True, True, True),
            "E_ROUTE_DENIED")
        self.assertEqual(
            boundary.validate_human_invocation("ask", True, False, True),
            "E_CALLER_UNKNOWN")
        self.assertEqual(
            boundary.validate_human_invocation("ask", True, True, False),
            "E_CALLER_UNKNOWN")
        self.assertIsNone(
            boundary.validate_human_invocation("ask", True, True, True, None))
        self.assertIsNone(boundary.validate_human_invocation(
            "ask", False, False, False))


class _FakeTTY(io.StringIO):
    def __init__(self, reply):
        super().__init__()
        self._reply = reply

    def readline(self, *args, **kwargs):
        return self._reply + "\n"


class _FakeStreams:
    def __init__(self, tty=False):
        self._tty = tty

    def isatty(self):
        return self._tty


class TestTrustGrantGate(unittest.TestCase):
    def gate(self, **kw):
        defaults = {
            "machine": "lab",
            "pane": "w2:p3",
            "name": "raven",
            "role": "analyst",
            "instance": "current",
            "environ": {},
            "stdin": _FakeStreams(True),
            "stderr": _FakeStreams(True),
            "tty": _FakeTTY("confirm trusted raven"),
        }
        defaults.update(kw)
        return boundary.authorize_trust_grant(**defaults)

    def test_managed_pane_rejected(self):
        self.assertEqual(
            self.gate(environ={"HERDR_PANE_ID": "w1:p1"}),
            "E_TRUST_AUTHORITY")

    def test_non_tty_rejected(self):
        for kwargs in ({"stdin": _FakeStreams(False)},
                       {"stderr": _FakeStreams(False)}):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.gate(**kwargs), "E_TRUST_AUTHORITY")

    def test_wrong_confirmation_rejected(self):
        for word in ("", "yes", "confirm trusted cedar"):
            with self.subTest(word=word):
                tty = _FakeTTY(word)
                self.assertEqual(self.gate(tty=tty), "E_TRUST_AUTHORITY")

    def test_correct_confirmation_allowed_and_prints_details(self):
        tty = _FakeTTY("confirm trusted raven")
        self.assertIsNone(self.gate(tty=tty))
        out = tty.getvalue()
        for needle in ("lab", "w2:p3", "raven", "analyst", "current"):
            self.assertIn(needle, out)

    def test_tty_open_failure_rejected(self):
        with mock.patch("builtins.open", side_effect=OSError("no tty")):
            self.assertEqual(
                boundary.authorize_trust_grant(
                    "local", "w1:p1", "raven", "analyst",
                    environ={}, stdin=_FakeStreams(True),
                    stderr=_FakeStreams(True), tty=None),
                "E_TRUST_AUTHORITY")

    def test_revoke_action_confirmation_and_gates(self):
        bad = _FakeTTY("confirm trusted raven")
        self.assertEqual(
            boundary.authorize_trust_revoke(
                "lab", "w2:p3", "raven", "analyst", instance="current",
                environ={}, stdin=_FakeStreams(True),
                stderr=_FakeStreams(True), tty=bad),
            "E_TRUST_AUTHORITY")
        tty = _FakeTTY("confirm untrusted raven")
        self.assertIsNone(
            boundary.authorize_trust_revoke(
                "lab", "w2:p3", "raven", "analyst", instance="current",
                environ={}, stdin=_FakeStreams(True),
                stderr=_FakeStreams(True), tty=tty))
        out = tty.getvalue()
        for needle in ("Revoke #trusted marker:", "lab", "w2:p3", "raven",
                       "analyst", "current", "confirm untrusted raven"):
            self.assertIn(needle, out)
        self.assertEqual(
            boundary.authorize_trust_revoke(
                "local", "w1:p1", "raven",
                environ={"HERDR_PANE_ID": "w1:p1"},
                stdin=_FakeStreams(True), stderr=_FakeStreams(True),
                tty=_FakeTTY("confirm untrusted raven")),
            "E_TRUST_AUTHORITY")
        self.assertEqual(
            boundary.authorize_trust_revoke(
                "local", "w1:p1", "raven", environ={},
                stdin=_FakeStreams(False), stderr=_FakeStreams(True),
                tty=_FakeTTY("confirm untrusted raven")),
            "E_TRUST_AUTHORITY")


class TestEgressConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.cfg = boundary.validate_egress_config(base_config())

    def tearDown(self):
        self.tmp.cleanup()

    def write_cfg(self, data, mode=0o600, dir_mode=0o700):
        d = tempfile.mkdtemp(dir=self.tmp.name)
        os.chmod(d, dir_mode)
        p = os.path.join(d, "egress.json")
        with open(p, "w", encoding="utf-8") as fh:
            if isinstance(data, str):
                fh.write(data)
            else:
                json.dump(data, fh)
        os.chmod(p, mode)
        return p

    def assert_error(self, code, fn, *args, **kwargs):
        with self.assertRaises(boundary.PolicyError) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.error_code, code)
        return ctx.exception

    def test_base_config_validates_and_freezes_copy(self):
        src = base_config()
        validated = boundary.validate_egress_config(src)
        self.assertEqual(validated, src)
        self.assertIsNot(validated, src)

    def test_load_config_and_permission_checks(self):
        p = self.write_cfg(base_config())
        loaded = boundary.load_egress_config(p)
        self.assertEqual(loaded["contract_id"], "c-20261221-v1")
        bad_mode = self.write_cfg(base_config(), mode=0o644)
        self.assert_error("E_CONTRACT_INVALID", boundary.load_egress_config,
                          bad_mode)
        bad_dir = self.write_cfg(base_config(), dir_mode=0o755)
        self.assert_error("E_CONTRACT_INVALID", boundary.load_egress_config,
                          bad_dir)
        self.assert_error("E_CONTRACT_INVALID", boundary.load_egress_config,
                          os.path.join(self.tmp.name, "missing.json"))

    def test_load_rejects_duplicate_keys_and_expiry(self):
        text = json.dumps(base_config())
        dup = text[:-1] + ', "revision": 2}'
        p = self.write_cfg(dup)
        self.assert_error("E_CONTRACT_INVALID", boundary.load_egress_config, p)
        expired = base_config()
        expired["expires_at"] = "2020-01-01T00:00:00Z"
        p = self.write_cfg(expired)
        self.assert_error("E_CONTRACT_INVALID", boundary.load_egress_config, p)
        self.assert_error("E_CONTRACT_INVALID", boundary.validate_egress_config,
                          base_config(), now=datetime.datetime(
                              2100, 1, 1, tzinfo=datetime.timezone.utc))

    def test_structural_config_errors(self):
        cases = []
        c = base_config(); c.pop("deny_terms")
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["extra"] = True
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["schema_version"] = 2
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["revision"] = True
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["allowed_recipients"] = ["birch", "birch"]
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["high_side_inputs"] = {}
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["slot_contract"]["recipient_scopes"] = {
            "cedar": ["checkout"]}
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["slot_contract"]["allowed_paths"] = ["/abs/"]
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["slot_contract"]["allow_number_whitelist"] = [
            "abc"]
        cases.append((c, "E_CONTRACT_INVALID"))
        c = base_config(); c["slot_contract"]["allowed_scopes"].append(
            "demoimport")
        cases.append((c, "E_CONTRACT_INVALID"))
        for cfg, code in cases:
            with self.subTest(cfg=cfg):
                self.assert_error(code, boundary.validate_egress_config, cfg)

    def test_ticket_policy_errors(self):
        def with_ticket(ticket):
            c = base_config()
            c["release_tickets"] = [ticket]
            return c

        base_ticket = base_config()["release_tickets"][0]
        cases = []
        t = copy.deepcopy(base_ticket); t["unknown"] = 1
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket); t["body"] = "Fixed body."
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["revise"] = t["branches"]["ready"]
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "\n".join(["line"] * 9)
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "Line with CR\r"
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "Non ASCII \u00e9"
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "Visit https://example.com now"
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "Read /etc/passwd now"
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "```\ncode\n```"
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "HAO_DONE hao-deadbeef"
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "x" * 769
        cases.append((t, "E_RELEASE_POLICY"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "Contact admin@example.com now"
        cases.append((t, "E_RELEASE_SCAN"))
        t = copy.deepcopy(base_ticket)
        t["branches"]["ready"] = "Use token=superlongsecretvalue"
        cases.append((t, "E_RELEASE_SCAN"))
        for ticket, code in cases:
            with self.subTest(ticket=ticket):
                self.assert_error(code, boundary.validate_egress_config,
                                  with_ticket(ticket))

    def test_ticket_slots_groups_and_guides(self):
        c = base_config()
        second = copy.deepcopy(c["release_tickets"][0])
        second["id"] = "guidecheck"
        second["slot"] = 3
        second["group"] = "demoimport"
        second.pop("branches", None)
        second["body"] = "Public guide body."
        second["guide_for"] = "formatcheck"
        c["release_tickets"].append(second)
        self.assert_error("E_RELEASE_POLICY",
                          boundary.validate_egress_config, c)
        c2 = base_config()
        ticket = c2["release_tickets"][0]
        other = copy.deepcopy(ticket)
        other["id"] = "othercheck"
        other["recipient"] = "alder"
        other["slot"] = 1
        other["group"] = "demoimport"
        c2["release_tickets"].append(other)
        self.assert_error("E_RELEASE_POLICY",
                          boundary.validate_egress_config, c2)

    def test_guide_for_valid_and_chain_invalid(self):
        c = base_config()
        base = c["release_tickets"][0]
        guide = copy.deepcopy(base)
        guide["id"] = "followguide"
        guide["slot"] = 2
        guide["group"] = base["group"]
        guide.pop("branches", None)
        guide["body"] = "Public guide body."
        guide["guide_for"] = "formatcheck"
        c["release_tickets"].append(guide)
        boundary.validate_egress_config(c)
        chain = copy.deepcopy(guide)
        chain["id"] = "chain2"
        chain["slot"] = 3
        chain["guide_for"] = "followguide"
        c["release_tickets"].append(chain)
        self.assert_error("E_RELEASE_POLICY",
                          boundary.validate_egress_config, c)

    def test_revision_freeze_rules(self):
        prev = self.cfg
        new = copy.deepcopy(base_config())
        new["revision"] = 2
        new["expires_at"] = "2099-01-01T00:00:00Z"
        boundary.validate_egress_revision(prev, new)
        bad = copy.deepcopy(new); bad["revision"] = 1
        self.assert_error("E_CONTRACT_INVALID",
                          boundary.validate_egress_revision, prev, bad)
        bad = copy.deepcopy(new); bad["expires_at"] = "2099-12-31T00:00:00Z"
        self.assert_error("E_CONTRACT_INVALID",
                          boundary.validate_egress_revision, prev, bad)
        bad = copy.deepcopy(new)
        bad["release_tickets"][0]["branches"]["ready"] = "Changed body."
        self.assert_error("E_RELEASE_POLICY",
                          boundary.validate_egress_revision, prev, bad)
        bad = copy.deepcopy(new)
        bad["release_tickets"].append(
            copy.deepcopy(bad["release_tickets"][0]))
        bad["release_tickets"][1]["id"] = "newcard"
        bad["release_tickets"][1]["slot"] = 2
        self.assert_error("E_RELEASE_POLICY",
                          boundary.validate_egress_revision, prev, bad)
        bad = copy.deepcopy(new); bad["contract_id"] = "c-other-v1"
        self.assert_error("E_CONTRACT_INVALID",
                          boundary.validate_egress_revision, prev, bad)

    def test_high_side_input_validation(self):
        res = boundary.validate_high_side_inputs(
            self.cfg, "inspect_failure", "ref://lab-readonly/demo-batch-07")
        self.assertEqual(res["intent"], "inspect_failure")
        self.assert_error("E_CONTRACT_SCOPE",
                          boundary.validate_high_side_inputs,
                          self.cfg, "unknown", "ref://lab-readonly/x")
        self.assert_error("E_CONTRACT_SCOPE",
                          boundary.validate_high_side_inputs,
                          self.cfg, "inspect_failure", "ref://other/x")
        self.assert_error("E_CONTRACT_SCOPE",
                          boundary.validate_high_side_inputs,
                          self.cfg, "inspect_failure", "/etc/passwd")
        self.assert_error("E_SECRET_REF_ONLY",
                          boundary.validate_high_side_inputs,
                          self.cfg, "inspect_failure",
                          "ref://lab-readonly/user:pass@item")
        self.assert_error("E_SECRET_REF_ONLY",
                          boundary.validate_high_side_inputs,
                          self.cfg, "inspect_failure",
                          "ref://lab-readonly/sk-" + "a" * 24)
        self.assert_error("E_CONTRACT_INVALID",
                          boundary.validate_high_side_inputs,
                          {"high_side_inputs": {}}, "x", "ref://lab/x")


class TestReleaseCards(unittest.TestCase):
    def setUp(self):
        self.cfg = boundary.validate_egress_config(base_config())

    def test_fixed_card_verbatim_and_choice_error(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["release_tickets"][0] = {
            "id": "fixedcard", "recipient": "birch", "group": "demoimport",
            "slot": 1, "body": "Fixed approved body.\nSecond line.",
        }
        out = boundary.render_release_card(cfg, "fixedcard")
        self.assertEqual(out["card_text"],
                         "Fixed approved body.\nSecond line.")
        self.assertIsNone(out["choice"])
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.render_release_card(cfg, "fixedcard", "extra")
        self.assertEqual(ctx.exception.error_code, "E_RELEASE_CHOICE")

    def test_branch_card_choices(self):
        ready = boundary.render_release_card(self.cfg, "formatcheck", "ready")
        revise = boundary.render_release_card(self.cfg, "formatcheck",
                                              "revise")
        self.assertIn("is ready", ready["card_text"])
        self.assertIn("needs revision", revise["card_text"])
        self.assertEqual(ready["group"], "demoimport")
        self.assertEqual(ready["recipient"], "birch")
        for choice in (None, "", "other"):
            with self.subTest(choice=choice):
                with self.assertRaises(boundary.PolicyError) as ctx:
                    boundary.render_release_card(self.cfg, "formatcheck",
                                                 choice)
                self.assertEqual(ctx.exception.error_code, "E_RELEASE_CHOICE")
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.render_release_card(self.cfg, "missing")
        self.assertEqual(ctx.exception.error_code, "E_RELEASE_POLICY")

    def test_render_rescans_payload(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["deny_terms"] = ["ready"]
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.render_release_card(cfg, "formatcheck", "ready")
        self.assertEqual(ctx.exception.error_code, "E_RELEASE_SCAN")
        cfg = copy.deepcopy(self.cfg)
        cfg["release_tickets"][0]["branches"]["ready"] = (
            "Use token=superlongsecretvalue")
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.render_release_card(cfg, "formatcheck", "ready")
        self.assertEqual(ctx.exception.error_code, "E_RELEASE_SCAN")


class TestSlotCards(unittest.TestCase):
    def setUp(self):
        self.cfg = boundary.validate_egress_config(base_config())

    def assert_error(self, code, fn, *args, **kwargs):
        with self.assertRaises(boundary.PolicyError) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.error_code, code)
        return ctx.exception

    def test_valid_task_card_canonical(self):
        out = boundary.validate_slot_card(
            "task", task_fields(), "birch", self.cfg, release_id="rel-02")
        text = out["card_text"]
        self.assertTrue(text.startswith(
            "[EGRESS CARD | type=task | scope=checkout | release=rel-02 | "
            "contract=c-20261221-v1 | followups_left=2]"))
        self.assertIn("Goal: Add nil-guard", text)
        self.assertIn(
            "Target files: src/checkout/profile.py, tests/test_profile.py",
            text)
        self.assertIn("- Keep public response schema unchanged\n"
                      "- Cover null profile with synthetic unit test", text)
        self.assertIn("Synthetic fixture: SYNTHETIC:", text)
        self.assertEqual(out["scope"], "checkout")
        self.assertEqual(out["fields"]["target_files"],
                         ["src/checkout/profile.py", "tests/test_profile.py"])
        spaced = task_fields(
            target_files=" src/checkout/profile.py , tests/test_profile.py ",
            constraints=" Keep public response schema unchanged ; Cover null "
                        "profile with synthetic unit test ")
        out2 = boundary.validate_slot_card(
            "task", spaced, "birch", self.cfg, release_id="rel-02")
        self.assertEqual(out2["card_text"], text)

    def test_valid_explain_card_canonical(self):
        out = boundary.validate_slot_card(
            "explain", explain_fields(), "birch", self.cfg,
            release_id="rel-03")
        text = out["card_text"]
        self.assertTrue(text.startswith(
            "[EGRESS CARD | type=explain | scope=checkout | release=rel-03 "
            "| contract=c-20261221-v1 | followups_left=2]"))
        self.assertIn("Root cause class: missing_idempotency_key", text)
        self.assertIn("- Retry from <CLIENT_A> enters worker before commit "
                      "completes.", text)
        self.assertIn("- Second write skips dedupe when <FIELD_X> is empty.",
                      text)
        self.assertEqual(len(out["fields"]["mechanism"]), 2)

    def test_schema_keys_and_templates(self):
        fields = task_fields()
        missing = dict(fields); missing.pop("goal")
        self.assert_error("E_CARD_SCHEMA", boundary.validate_slot_card,
                          "task", missing, "birch", self.cfg)
        unknown = dict(fields); unknown["extra"] = "value"
        self.assert_error("E_CARD_SCHEMA", boundary.validate_slot_card,
                          "task", unknown, "birch", self.cfg)
        dup = list(fields.items()) + [("goal", "another")]
        self.assert_error("E_CARD_SCHEMA", boundary.validate_slot_card,
                          "task", dup, "birch", self.cfg)
        self.assert_error("E_CARD_SCHEMA", boundary.validate_slot_card,
                          "decision", fields, "birch", self.cfg)
        self.assert_error("E_CARD_SCHEMA", boundary.validate_slot_card,
                          "explain", fields, "birch", self.cfg)
        cfg = copy.deepcopy(self.cfg)
        cfg["slot_contract"]["allow_templates"] = ["task"]
        self.assert_error("E_CARD_SCHEMA", boundary.validate_slot_card,
                          "explain", explain_fields(), "birch", cfg)

    def test_recipient_scope_combinations(self):
        self.assert_error("E_CONTRACT_SCOPE", boundary.validate_slot_card,
                          "task", task_fields(), "cedar", self.cfg)
        # Both recipient birch and scope auth_middleware are globally valid,
        # but the pair is not approved.
        self.assert_error("E_CONTRACT_SCOPE", boundary.validate_slot_card,
                          "task", task_fields(scope="auth_middleware"),
                          "birch", self.cfg)
        self.assert_error("E_CONTRACT_SCOPE", boundary.validate_slot_card,
                          "task", task_fields(scope="unknown"), "birch",
                          self.cfg)
        cfg = copy.deepcopy(self.cfg)
        cfg["slot_contract"]["allowed_scopes"].append("demoimport")
        self.assert_error("E_CONTRACT_SCOPE", boundary.validate_slot_card,
                          "task", task_fields(scope="demoimport"), "birch",
                          cfg)
        self.assert_error("E_CONTRACT_SCOPE", boundary.validate_slot_card,
                          "explain", explain_fields(root_cause_class="other"),
                          "birch", self.cfg)

    def test_paths_and_fixture_rules(self):
        for path in ("/abs/path.py", "../secret.py",
                     "src/checkout/../secret.py", "src/other/file.py",
                     "C:\\secret.py", "src\\checkout\\x.py"):
            with self.subTest(path=path):
                self.assert_error(
                    "E_CONTRACT_SCOPE", boundary.validate_slot_card,
                    "task", task_fields(target_files=path), "birch",
                    self.cfg)
        self.assert_error("E_CONTRACT_SCOPE", boundary.validate_slot_card,
                          "task", task_fields(fixture="REAL: data"), "birch",
                          self.cfg)

    def test_length_and_bad_chars(self):
        self.assert_error("E_CARD_LIMIT", boundary.validate_slot_card,
                          "task", task_fields(goal="x" * 161), "birch",
                          self.cfg)
        for bad in ("bad\x00char", "bad\x1bchar", "zero\u200bwidth",
                    "bidi\u202etext", "bidi\u2066text", "bom\ufeff"):
            with self.subTest(bad=repr(bad)):
                self.assert_error(
                    "E_BAD_CHARS", boundary.validate_slot_card,
                    "task", task_fields(goal=bad), "birch", self.cfg)
        self.assert_error("E_CARD_LIMIT", boundary.validate_slot_card,
                          "explain", explain_fields(
                              mechanism="One. Two. Three."), "birch",
                          self.cfg)
        self.assert_error("E_CARD_LIMIT", boundary.validate_slot_card,
                          "task", task_fields(
                              constraints="a;b;c;d"), "birch", self.cfg)
        cfg = copy.deepcopy(self.cfg)
        cfg["slot_contract"]["max_slot_chars"] = 80
        cfg["slot_contract"]["max_card_chars"] = 80
        self.assert_error("E_CARD_LIMIT", boundary.validate_slot_card,
                          "task", task_fields(), "birch", cfg)

    def test_raw_numbers_and_external_locators(self):
        cases = [
            ("goal", "Handle 123 requests", "E_RAW_VALUE_DENIED"),
            ("goal", "Raise amount 12.50 today", "E_RAW_VALUE_DENIED"),
            ("goal", "Reduce by 5% today", "E_RAW_VALUE_DENIED"),
            ("goal", "Due 2026-12-22 today", "E_RAW_VALUE_DENIED"),
            ("goal", "Meet at 10:30 today", "E_RAW_VALUE_DENIED"),
            ("goal", "ID 123e4567-e89b-12d3-a456-426614174000", 
             "E_RAW_VALUE_DENIED"),
            ("goal", "Hash abcdef1234567890", "E_RAW_VALUE_DENIED"),
            ("goal", "Fetch http://example.com/x", "E_RAW_VALUE_DENIED"),
            ("goal", "Contact user@example.com", "E_RAW_VALUE_DENIED"),
            ("goal", "Connect 192.168.1.20", "E_RAW_VALUE_DENIED"),
            ("goal", "Read corp.internal now", "E_RAW_VALUE_DENIED"),
            ("goal", "Read secrets/key.txt now", "E_RAW_VALUE_DENIED"),
        ]
        for field, value, code in cases:
            with self.subTest(value=value):
                self.assert_error(code, boundary.validate_slot_card,
                                  "task", task_fields(**{field: value}),
                                  "birch", self.cfg)
        out = boundary.validate_slot_card(
            "task", task_fields(goal="Return HTTP 403 for denied requests."),
            "birch", self.cfg)
        self.assertIn("HTTP 403", out["card_text"])

    def test_deny_terms_normalized_and_no_echo(self):
        for value in ("ProjectHelios data", "P r o j e c t H e l i o s data",
                      "project-helios data", "acme_prod data"):
            with self.subTest(value=value):
                err = self.assert_error(
                    "E_CONTRACT_DENY_TERM", boundary.validate_slot_card,
                    "task", task_fields(goal=value), "birch", self.cfg)
                payload = json.dumps(err.payload())
                self.assertNotIn("ProjectHelios", payload)
                self.assertNotIn("acme_prod", payload)
                self.assertNotIn(value, payload)
        err = self.assert_error(
            "E_CONTRACT_DENY_TERM", boundary.validate_slot_card,
            "task", task_fields(goal="Mention acme_prod data."), "birch",
            self.cfg)
        self.assertTrue((err.rule_id or "").startswith("deny_term#"))

    def test_final_payload_secret_and_pii(self):
        err = self.assert_error(
            "E_SECRET_REF_ONLY", boundary.validate_slot_card,
            "task", task_fields(goal="Use password=superlongsecretvalue"),
            "birch", self.cfg)
        self.assertNotIn("superlongsecretvalue",
                         json.dumps(err.payload()))
        cfg = copy.deepcopy(self.cfg)
        cfg["slot_contract"]["no_raw_numbers"] = False
        self.assert_error(
            "E_OUTPUT_LEAK", boundary.validate_slot_card,
            "task", task_fields(goal="Call 13800138000 today"), "birch", cfg)

    def test_budget_limits(self):
        self.assert_error("E_BUDGET_EXHAUSTED", boundary.validate_slot_card,
                          "task", task_fields(), "birch", self.cfg,
                          releases_used=3)
        self.assert_error("E_BUDGET_EXHAUSTED", boundary.validate_slot_card,
                          "task", task_fields(), "birch", self.cfg,
                          followups_used=2, is_followup=True)
        cfg = copy.deepcopy(self.cfg)
        cfg["slot_contract"]["max_followups"] = 0
        out = boundary.validate_slot_card(
            "task", task_fields(), "birch", cfg)
        self.assertEqual(out["followups_left"], 0)


class TestScanners(unittest.TestCase):
    def test_tier1_positive_patterns(self):
        samples = [
            "-----BEGIN PRIVATE KEY-----",
            "-----BEGIN RSA PRIVATE KEY-----",
            "sk-" + "a" * 24,
            "ghp_" + "a" * 36,
            "gho_" + "a" * 36,
            "github_pat_" + "a" * 24,
            "AKIA" + "A" * 16,
            "xoxb-" + "a" * 12,
            "AIza" + "a" * 35,
            "eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20,
            "postgres://admin:hunter2@db.local/app",
            "password=superlongsecret",
            "token: superlongsecret",
        ]
        for sample in samples:
            with self.subTest(sample=sample[:24]):
                self.assertTrue(boundary.tier1_hits(sample), sample)
                self.assertTrue(boundary.scan_root_secrets(sample))

    def test_tier1_negative_patterns(self):
        for sample in ("task-status is fine",
                       "sky-blue paint",
                       "password field is required",
                       "token handling is documented",
                       "the quick brown fox jumps"):
            with self.subTest(sample=sample):
                self.assertEqual(boundary.tier1_hits(sample), [])

    def test_tier2_hits(self):
        self.assertIn("email", boundary.tier2_hits("write to a@b.com"))
        self.assertIn("phone_cn", boundary.tier2_hits("call 13800138000"))
        self.assertIn("id_card_cn",
                      boundary.tier2_hits("id 110105199001011234"))
        self.assertIn("long_base64",
                      boundary.tier2_hits("data " + "A" * 40 + "=="))
        self.assertEqual(boundary.tier2_hits("plain English sentence."), [])

    def test_deny_term_views(self):
        terms = ["ProjectHelios", "acme_prod", "10.42."]
        self.assertEqual(boundary.deny_term_hits("nothing here", terms), [])
        self.assertEqual(boundary.deny_term_hits("projecthelios", terms), [1])
        self.assertEqual(boundary.deny_term_hits("P r o j e c t-H e l i o s",
                                                  terms), [1])
        self.assertEqual(boundary.deny_term_hits("A C M E___P R O D", terms),
                         [2])
        self.assertEqual(boundary.deny_term_hits("host 10.42.7.9", terms), [3])

    def test_final_payload_check_mapping_and_no_echo(self):
        self.assertTrue(boundary.check_final_egress_payload(
            "safe text", ["ProjectHelios"]))
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.check_final_egress_payload(
                "sk-" + "a" * 24, [], context="card")
        self.assertEqual(ctx.exception.error_code, "E_SECRET_REF_ONLY")
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.check_final_egress_payload(
                "mention acme_prod now", ["ProjectHelios", "acme_prod"])
        self.assertEqual(ctx.exception.error_code, "E_CONTRACT_DENY_TERM")
        self.assertEqual(ctx.exception.rule_id, "deny_term#2")
        self.assertNotIn("acme_prod", json.dumps(ctx.exception.payload()))
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.check_final_egress_payload("mail a@b.com", [])
        self.assertEqual(ctx.exception.error_code, "E_OUTPUT_LEAK")
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.check_final_egress_payload("mail a@b.com", [],
                                                context="release")
        self.assertEqual(ctx.exception.error_code, "E_RELEASE_SCAN")

    def test_policy_error_payload_fixed_shape(self):
        payload = boundary.policy_error_payload("E_ROUTE_DENIED", "goal",
                                                "rule#1")
        self.assertEqual(payload, {
            "ok": False, "error": "policy_blocked", "exit": 11,
            "error_code": "E_ROUTE_DENIED", "field": "goal",
            "rule_id": "rule#1"})
        self.assertEqual(boundary.redacted_error("UNKNOWN"),
                         boundary.policy_error_payload("E_CONTRACT_INVALID"))


class TestFrameExtractor(unittest.TestCase):
    SID = "9a4f2c18b301"
    TOKEN = "9a4f2c18b301abcd"
    HEADER = "<<<HAO-B 9a4f2c18b301 3 16 f659b546>>>"
    TAIL = "<<<HAO-E 9a4f2c18b301>>>"
    BODY = "alpha\nbeta\ngamma"

    def make_text(self, body=BODY, header=None, tail=None, sid=SID,
                  token=TOKEN, sentinel=None, echo=True, extra_before=""):
        hdr = header if header is not None else self.HEADER
        tl = tail if tail is not None else self.TAIL
        sent = sentinel if sentinel is not None else f"HAO_DONE hao-{token}"
        lines = []
        if echo:
            lines += [
                f"[TASK {sid}]",
                "[ROLE analyst | duty: Research; forbid: Never guess]",
                "--- TASK START ---",
                "Do the thing",
                "--- TASK END ---",
            ]
        if extra_before:
            lines.append(extra_before)
        lines += [hdr] + body.split("\n") + [tl, sent]
        return "\n".join(lines)

    def assert_frame_error(self, text, sid=None, token=None):
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.extract_remote_frame(text, sid or self.SID,
                                          token=token)
        self.assertEqual(ctx.exception.error_code, "E_REMOTE_FRAME")
        return ctx.exception

    def test_vector_constants_and_success(self):
        self.assertEqual(len(self.HEADER), 38)
        self.assertEqual(len(self.TAIL), 24)
        self.assertEqual(boundary.frame_digest(self.BODY),
                         {"lines": 3, "bytes": 16,
                          "crc32hex8": "f659b546"})
        out = boundary.extract_remote_frame(self.make_text(),
                                            self.SID, token=self.TOKEN)
        self.assertEqual(out["body"], self.BODY)
        self.assertEqual(out["lines"], 3)
        self.assertEqual(out["bytes"], 16)
        self.assertEqual(out["sentinel"],
                         f"HAO_DONE hao-{self.TOKEN}")

    def test_shortid_token_prefix_and_placeholder_echo(self):
        text = self.make_text(
            extra_before="<<<HAO-B <sid12> <lines> <bytes> <crc32hex8>>>")
        out = boundary.extract_remote_frame(text, self.SID, token=self.SID)
        self.assertEqual(out["body"], self.BODY)

    def test_missing_middle_line_rejected(self):
        body = "alpha\ngamma"
        err = self.assert_frame_error(self.make_text(body=body))
        self.assertNotIn("alpha", json.dumps(err.payload()))

    def test_same_length_content_change_rejected(self):
        body = "alpha\nbetx\ngamma"
        self.assert_frame_error(self.make_text(body=body))

    def test_wrong_sid_and_malformed_marker(self):
        text = self.make_text(
            header="<<<HAO-B 000000000000 3 16 f659b546>>>")
        self.assert_frame_error(text)
        text = self.make_text(header=self.HEADER[:-3] + ">>>>")
        self.assert_frame_error(text)
        text = self.make_text(tail="<<<HAO-E 000000000000>>>")
        self.assert_frame_error(text)

    def test_multi_frame_rejected(self):
        one = "\n".join([
            f"[TASK {self.SID}]", "--- TASK START ---", "x",
            "--- TASK END ---", self.HEADER, self.BODY, self.TAIL,
            f"HAO_DONE hao-{self.TOKEN}",
        ])
        two = one + "\n" + "\n".join([
            self.HEADER, self.BODY, self.TAIL,
            f"HAO_DONE hao-{self.TOKEN}"])
        self.assert_frame_error(two)

    def test_missing_frame_parts_and_echo(self):
        self.assert_frame_error(self.make_text(header="<<<HAO-B"))
        self.assert_frame_error(self.make_text(tail="<<<HAO-E"))
        self.assert_frame_error(self.make_text(sentinel="HAO_DONE"))
        self.assert_frame_error(self.make_text(echo=False))
        out = boundary.extract_remote_frame(
            "\n".join([self.HEADER, self.BODY, self.TAIL,
                       f"HAO_DONE hao-{self.TOKEN}"]),
            self.SID, require_echo=False)
        self.assertEqual(out["body"], self.BODY)

    def test_trailing_lf_and_bytes_limit(self):
        body = "alpha\nbeta\n"
        digest = boundary.frame_digest("alpha\nbeta")
        header = (f"<<<HAO-B {self.SID} 2 {len(body.encode())} "
                  f"{digest['crc32hex8']}>>>")
        self.assert_frame_error(self.make_text(body="alpha\nbeta\n",
                                               header=header))
        header = f"<<<HAO-B {self.SID} 1 20000 f659b546>>>"
        self.assert_frame_error(self.make_text(body="x", header=header))

    def test_tui_single_layer_borders_accepted(self):
        right_lines = [
            f"[TASK {self.SID}]",
            "--- TASK END ---",
            self.HEADER + "  │",
            "alpha │",
            "beta │ ",
            "gamma│  ",
            self.TAIL + " │ ",
            f"HAO_DONE hao-{self.TOKEN}" + "  │",
        ]
        out = boundary.extract_remote_frame(
            "\n".join(right_lines), self.SID, token=self.TOKEN)
        self.assertEqual(out["body"], self.BODY)
        self.assertEqual(out["lines"], 3)
        self.assertEqual(out["bytes"], 16)
        self.assertEqual(out["crc32hex8"], "f659b546")
        left_lines = ["│ " + line + " │" for line in [
            f"[TASK {self.SID}]",
            "--- TASK END ---",
            self.HEADER,
            "alpha",
            "beta",
            "gamma",
            self.TAIL,
            f"HAO_DONE hao-{self.TOKEN}",
        ]]
        out = boundary.extract_remote_frame(
            "\n".join(left_lines), self.SID, token=self.TOKEN)
        self.assertEqual(out["body"], self.BODY)
        self.assertEqual(out["sentinel"], f"HAO_DONE hao-{self.TOKEN}")

    def test_tui_protocol_trailing_junk_rejected(self):
        self.assert_frame_error(self.make_text(header=self.HEADER + " trailing"))
        self.assert_frame_error(self.make_text(header=self.HEADER + " │ junk"))
        self.assert_frame_error(self.make_text(header=self.HEADER + " ││"))
        self.assert_frame_error(self.make_text(tail=self.TAIL + " !"))
        self.assert_frame_error(self.make_text(
            sentinel=f"HAO_DONE hao-{self.TOKEN} extra"))

    def test_tui_strip_preserves_real_trailing_box_content(self):
        body = "alpha\nbeta\ngamma│"
        digest = boundary.frame_digest(body)
        header = (f"<<<HAO-B {self.SID} {digest['lines']} "
                  f"{digest['bytes']} {digest['crc32hex8']}>>>")
        text = "\n".join([
            f"[TASK {self.SID}]",
            "--- TASK END ---",
            header,
            "alpha │",
            "beta │",
            "gamma│",
            self.TAIL,
            f"HAO_DONE hao-{self.TOKEN}",
        ])
        self.assert_frame_error(text)

    def test_tui_strip_still_rejects_missing_or_changed_body(self):
        for body in ("alpha\ngamma", "alpha\nbetx\ngamma"):
            with self.subTest(body=body):
                lines = [
                    f"[TASK {self.SID}]",
                    "--- TASK END ---",
                    self.HEADER + " │",
                ]
                lines += [ln + " │" for ln in body.split("\n")]
                lines += [self.TAIL + " │",
                          f"HAO_DONE hao-{self.TOKEN} │"]
                self.assert_frame_error("\n".join(lines))

    def pad_frame(self, lines, width=120, border=True, gutter=" "):
        rendered = []
        for line in lines:
            left = gutter + line
            fill = width - len(left) - (1 if border else 0)
            self.assertGreaterEqual(fill, 0, line)
            rendered.append(left + " " * fill + ("│" if border else ""))
        return rendered

    def test_pi_padded_fill_line_accepted(self):
        body = "No source access."
        digest = boundary.frame_digest(body)
        self.assertEqual(
            digest, {"lines": 1, "bytes": 17, "crc32hex8": "6523e4eb"})
        header = (f"<<<HAO-B {self.SID} {digest['lines']} "
                  f"{digest['bytes']} {digest['crc32hex8']}>>>")
        lines = self.pad_frame([
            f"[TASK {self.SID}]", "--- TASK END ---", header, body,
            self.TAIL, f"HAO_DONE hao-{self.TOKEN}",
        ], width=120, border=True)
        self.assertTrue(all(len(line) == 120 for line in lines))
        out = boundary.extract_remote_frame(
            "\n".join(lines), self.SID, token=self.TOKEN)
        self.assertEqual(out["body"], body)
        self.assertEqual(out["sentinel"], f"HAO_DONE hao-{self.TOKEN}")

    def test_pi_padded_indentation_preserved_with_and_without_border(self):
        body = "alpha\n  indented\ngamma"
        digest = boundary.frame_digest(body)
        header = (f"<<<HAO-B {self.SID} {digest['lines']} "
                  f"{digest['bytes']} {digest['crc32hex8']}>>>")
        for border in (True, False):
            with self.subTest(border=border):
                lines = self.pad_frame([
                    f"[TASK {self.SID}]", "--- TASK END ---", header,
                ] + body.split("\n") + [
                    self.TAIL, f"HAO_DONE hao-{self.TOKEN}",
                ], width=120, border=border)
                if not border:
                    self.assertTrue(all(not line.endswith("│")
                                        for line in lines))
                out = boundary.extract_remote_frame(
                    "\n".join(lines), self.SID, token=self.TOKEN)
                self.assertEqual(out["body"], body)

    def test_pi_padded_gutter_mismatch_rejected(self):
        for bad_index in (4, 6, 7):
            with self.subTest(bad_index=bad_index):
                rows = self.pad_frame([
                    f"[TASK {self.SID}]", "--- TASK END ---",
                    self.HEADER, "alpha", "beta", "gamma", self.TAIL,
                    f"HAO_DONE hao-{self.TOKEN}",
                ])
                self.assertTrue(rows[bad_index].startswith(" "))
                rows[bad_index] = rows[bad_index][1:]
                self.assert_frame_error("\n".join(rows))

    def test_pi_padded_extra_indent_not_stripped(self):
        for border in (True, False):
            with self.subTest(border=border):
                lines = self.pad_frame([
                    f"[TASK {self.SID}]", "--- TASK END ---",
                    self.HEADER, "alpha", "  beta", "gamma", self.TAIL,
                    f"HAO_DONE hao-{self.TOKEN}",
                ], border=border)
                self.assert_frame_error("\n".join(lines))

    def test_pi_padded_missing_or_changed_line_rejected(self):
        cases = {
            "missing": ["alpha", "gamma"],
            "changed": ["alpha", "betx", "gamma"],
        }
        for name, body_lines in cases.items():
            for border in (True, False):
                with self.subTest(name=name, border=border):
                    lines = self.pad_frame([
                        f"[TASK {self.SID}]", "--- TASK END ---",
                        self.HEADER,
                    ] + body_lines + [
                        self.TAIL, f"HAO_DONE hao-{self.TOKEN}",
                    ], border=border)
                    self.assert_frame_error("\n".join(lines))

    def test_token_and_sentinel_matching(self):
        self.assert_frame_error(self.make_text(), token="0000000000000000")
        self.assert_frame_error(self.make_text(
            sentinel="HAO_DONE hao-000000000000abcd"))
        self.assert_frame_error(self.make_text(
            sentinel=f"HAO_DONE hao-{self.TOKEN}"), token="short")

    def test_root_secret_in_body_blocks_without_echo(self):
        secret = "sk-" + "a" * 24
        body = "alpha\n" + secret + "\ngamma"
        digest = boundary.frame_digest(body)
        header = (f"<<<HAO-B {self.SID} {digest['lines']} "
                  f"{digest['bytes']} {digest['crc32hex8']}>>>")
        with self.assertRaises(boundary.PolicyError) as ctx:
            boundary.extract_remote_frame(
                self.make_text(body=body, header=header), self.SID,
                token=self.TOKEN)
        self.assertEqual(ctx.exception.error_code, "E_OUTPUT_LEAK")
        self.assertNotIn(secret, json.dumps(ctx.exception.payload()))


class TestSessionAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chmod(self.tmp.name, 0o700)
        self.state = os.path.join(self.tmp.name, "tasks")

    def tearDown(self):
        self.tmp.cleanup()

    def test_append_permissions_and_six_fields(self):
        audit = boundary.SessionAudit(state_dir=self.state)
        audit.write_intent("c-20261221-v1", "human_to_trusted", "dispatch",
                           "ok")
        audit.write_result("sent", "c-20261221-v1", "human_to_trusted",
                           "dispatch", "ok")
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o700)
        path = audit.path
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(lines), 2)
        for rec in lines:
            self.assertEqual(tuple(rec.keys()), boundary.AUDIT_FIELDS)
            self.assertEqual(set(rec), set(boundary.AUDIT_FIELDS))
            self.assertRegex(rec["ts"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(lines[0]["decision"], "intent")
        self.assertEqual(lines[1]["decision"], "sent")
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        self.assertNotIn("event_id", raw)

    def test_invalid_fields_rejected_before_write(self):
        audit = boundary.SessionAudit(state_dir=self.state)
        with self.assertRaises(boundary.PolicyError) as ctx:
            audit.record("bogus", "c-1", "route", "action")
        self.assertEqual(ctx.exception.error_code, "E_AUDIT_UNAVAILABLE")
        with self.assertRaises(boundary.PolicyError):
            audit.write_intent("c-1", "route", "action\nraw content")
        with self.assertRaises(boundary.PolicyError):
            audit.write_result("intent", "c-1", "route", "action")
        self.assertFalse(os.path.exists(audit.path))

    def test_directory_and_file_permission_checks(self):
        bad_dir = os.path.join(self.tmp.name, "bad")
        os.makedirs(bad_dir, mode=0o755)
        os.chmod(bad_dir, 0o755)
        audit = boundary.SessionAudit(state_dir=bad_dir)
        with self.assertRaises(boundary.PolicyError) as ctx:
            audit.write_intent("c-1", "route", "action")
        self.assertEqual(ctx.exception.error_code, "E_AUDIT_UNAVAILABLE")
        os.makedirs(self.state, mode=0o700)
        path = os.path.join(self.state, "boundary-audit.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("")
        os.chmod(path, 0o644)
        audit = boundary.SessionAudit(state_dir=self.state)
        with self.assertRaises(boundary.PolicyError) as ctx:
            audit.write_intent("c-1", "route", "action")
        self.assertEqual(ctx.exception.error_code, "E_AUDIT_UNAVAILABLE")

    def test_post_write_failure_keeps_intent(self):
        audit = boundary.SessionAudit(state_dir=self.state)
        audit.write_intent("c-1", "human_to_trusted", "dispatch")
        with mock.patch("os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(boundary.PolicyError) as ctx:
                audit.write_result("sent", "c-1", "human_to_trusted",
                                   "dispatch")
        self.assertEqual(ctx.exception.error_code, "E_AUDIT_UNAVAILABLE")
        with open(audit.path, encoding="utf-8") as fh:
            recs = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["decision"], "intent")

    def test_default_audit_path(self):
        with mock.patch.dict(os.environ, {"HAO_STATE_DIR": "/tmp/state-x"}):
            p = boundary.default_audit_path()
        self.assertEqual(p, "/tmp/state-x/boundary-audit.jsonl")
        self.assertTrue(p.endswith("boundary-audit.jsonl"))


class TestDelegatedGrantAuthorization(unittest.TestCase):
    def actor(self, **kw):
        data = {
            "name": "raven", "role": "analyst", "trusted": True,
            "trust_state": "active", "trust_marker": "trusted",
            "status": "idle", "pane_id": "w1:p1",
        }
        data.update(kw)
        return data

    def binding(self, **kw):
        data = {
            "agent_pid": 101, "agent_start": "t1",
            "shell_pid": 100, "shell_start": "t0", "herdr_pid": 50,
            "endpoint": {"service_id": "local", "pane_id": "w1:p1"},
            "pane_id": "w1:p1", "service_id": "local",
        }
        data.update(kw)
        return data

    def target(self, **kw):
        data = {"service_id": "local", "pane_id": "w2:p9"}
        data.update(kw)
        return data

    def test_valid_actor_binding_and_endpoint_allow(self):
        for actor, binding, target in (
            (self.actor(), self.binding(), self.target()),
            (self.actor(status="blocked"),
             (101, "t1", 100, "t0", 50), self.target()),
        ):
            with self.subTest(binding=type(binding).__name__):
                self.assertEqual(
                    boundary.authorize_delegated_grant(
                        actor, binding, target, ROLES),
                    (None, "agent:raven"))

    def test_actor_requirements(self):
        cases = [
            self.actor(trusted=False),
            self.actor(trust_state="absent"),
            self.actor(trust_marker=None),
            self.actor(trust_state="unadopted"),
            self.actor(role="unknownrole"),
            self.actor(role=""),
            self.actor(name=""),
            self.actor(name=None),
            self.actor(status=""),
            self.actor(status=None),
            self.actor(status=123),
            self.actor(status="unknown"),
            self.actor(status="exited"),
            self.actor(status="closed"),
            self.actor(status="future_state"),
        ]
        for actor in cases:
            with self.subTest(actor=actor):
                self.assertEqual(
                    boundary.authorize_delegated_grant(
                        actor, self.binding(), self.target(), ROLES),
                    ("E_TRUST_AUTHORITY", None))
        self.assertEqual(
            boundary.authorize_delegated_grant(
                self.actor(), self.binding(), self.target(), set()),
            ("E_TRUST_AUTHORITY", None))

    def test_binding_anchor_requirements(self):
        bad_bindings = [
            {},
            self.binding(agent_pid=None),
            self.binding(agent_pid=0),
            self.binding(agent_pid=-1),
            self.binding(agent_pid=True),
            self.binding(shell_pid=None),
            self.binding(shell_pid=0),
            self.binding(herdr_pid=1),
            self.binding(herdr_pid=0),
            self.binding(agent_pid=100),
            self.binding(shell_pid=50),
            self.binding(agent_start=""),
            self.binding(agent_start=None),
            self.binding(shell_start=""),
            self.binding(agent_start=True),
            self.binding(conflict_pane="w1:p2"),
            self.binding(env_conflict=True),
            self.binding(conflict=True),
            (101, "", 100, "t0", 50),
            (101, "t1", 100, None, 50),
            (101, "t1", 100, "t0", 1),
        ]
        for binding in bad_bindings:
            with self.subTest(binding=binding):
                self.assertEqual(
                    boundary.authorize_delegated_grant(
                        self.actor(), binding, self.target(), ROLES),
                    ("E_TRUST_AUTHORITY", None))

    def test_endpoint_identity_and_self_grant(self):
        cases = [
            (self.binding(), self.target(pane_id="w1:p1"),
             ("E_TRUST_AUTHORITY", None)),
            (self.binding(), self.target(service_id="", pane_id="w1:p1"),
             ("E_TRUST_AUTHORITY", None)),
            (self.binding(), self.target(service_id="unknown",
                                         pane_id="w1:p1"),
             ("E_TRUST_AUTHORITY", None)),
            (self.binding(endpoint={"service_id": "local",
                                    "pane_id": "w1:p1"}),
             self.target(service_id="machine:lab", pane_id="w1:p1"),
             (None, "agent:raven")),
            (self.binding(), self.target(service_id="local",
                                         pane_id="w2:p9"),
             (None, "agent:raven")),
            (self.binding(), self.target(pane_id=""),
             ("E_TRUST_AUTHORITY", None)),
            (self.binding(), None, ("E_TRUST_AUTHORITY", None)),
        ]
        for binding, target, expected in cases:
            with self.subTest(binding=binding, target=target):
                self.assertEqual(
                    boundary.authorize_delegated_grant(
                        self.actor(), binding, target, ROLES),
                    expected)


if __name__ == "__main__":
    unittest.main()
