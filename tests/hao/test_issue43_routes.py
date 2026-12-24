"""Pure route-matrix tests for issue #43 default vs enhanced modes."""
import importlib.machinery
import os
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader(
    "hao_boundary_i43_tests",
    os.path.join(HERE, "..", "..", "hao", "scripts", "boundary.py"))
boundary = types.ModuleType("hao_boundary_i43_tests")
_loader.exec_module(boundary)

ROLES = {"orchestrator", "techlead", "architect", "reviewer", "analyst",
         "developer", "strategist", "designer"}
UNTRUSTED = "hao-birch-developer"
COORD = "hao-cedar-techlead-#trusted"
HANDLER = "hao-raven-analyst-#trusted"
LOW2 = "hao-alder-developer"


def route(caller, target, cmd="ask", **kw):
    return boundary.check_route(caller, target, ROLES, cmd, **kw)


class TestIssue43DefaultMatrix(unittest.TestCase):
    def test_peer_four_pairings_plain_ask_allowed(self):
        for c in (COORD, HANDLER):
            for t in (COORD, HANDLER):
                for cls in (None, "ordinary"):
                    for wait in (False, True):
                        with self.subTest(c=c, t=t, cls=cls, wait=wait):
                            d = route(c, t, "ask", classification=cls, wait=wait)
                            self.assertTrue(d["allowed"], d)
                            self.assertEqual(d["route_class"], "trusted_to_trusted_free")

    def test_peer_four_pairings_plain_say_allowed(self):
        for c in (COORD, HANDLER):
            for t in (COORD, HANDLER):
                for cls in (None, "ordinary"):
                    with self.subTest(c=c, t=t, cls=cls):
                        d = route(c, t, "say", classification=cls)
                        self.assertTrue(d["allowed"], d)
                        self.assertEqual(d["route_class"], "trusted_to_trusted_say")

    def test_downlink_ordinary_ask_allowed_say_and_sensitive_denied(self):
        for c in (COORD, HANDLER):
            for cls in (None, "ordinary"):
                d = route(c, UNTRUSTED, "ask", classification=cls)
                self.assertTrue(d["allowed"], d)
                self.assertEqual(d["route_class"], "trusted_to_untrusted_default")
            self.assertEqual(route(c, UNTRUSTED, "ask", classification="sensitive")["error_code"],
                             "E_ROUTE_DENIED")
            for cls in (None, "ordinary"):
                self.assertEqual(route(c, UNTRUSTED, "say", classification=cls)["error_code"],
                                 "E_ROUTE_DENIED")
        self.assertEqual(route(HANDLER, UNTRUSTED, "ask", classification="ordinary", card="task")["error_code"],
                         "E_ROUTE_DENIED")

    def test_default_explicit_contract_entries_eligible_vs_ineligible(self):
        self.assertEqual(route(COORD, UNTRUSTED, "ask", classification="ordinary", card="task")["error_code"],
                         "E_CONTRACT_INVALID")
        self.assertEqual(route(COORD, UNTRUSTED, "release")["error_code"], "E_CONTRACT_INVALID")
        self.assertEqual(route(COORD, HANDLER, "ask", classification="sensitive")["error_code"],
                         "E_CONTRACT_INVALID")
        self.assertEqual(route(HANDLER, COORD, "ask", classification="sensitive")["error_code"],
                         "E_CONTRACT_INVALID")
        self.assertEqual(route(None, HANDLER, "ask", classification="sensitive",
                               as_human=True, wait=True, is_tty=True)["error_code"],
                         "E_CONTRACT_INVALID")
        self.assertEqual(route(HANDLER, HANDLER, "ask", classification="sensitive")["error_code"],
                         "E_ROUTE_DENIED")
        self.assertEqual(route(COORD, UNTRUSTED, "ask", classification="sensitive")["error_code"],
                         "E_ROUTE_DENIED")
        self.assertEqual(route(None, HANDLER, "ask", classification="sensitive",
                               as_human=True, wait=True, is_tty=False)["error_code"],
                         "E_CALLER_UNKNOWN")

    def test_low_to_high_denied_in_all_variants_and_both_modes(self):
        for enhanced in (False, True):
            for high in (COORD, HANDLER):
                for cmd in ("ask", "say"):
                    for cls in (None, "ordinary", "sensitive"):
                        for kw in ({}, {"wait": True}, {"as_human": True},
                                  {"as_human": True, "is_tty": True, "wait": True}):
                            with self.subTest(en=enhanced, cmd=cmd, cls=cls, kw=kw):
                                d = route(UNTRUSTED, high, cmd, classification=cls, enhanced=enhanced, **kw)
                                self.assertFalse(d["allowed"])
                                self.assertEqual(d["error_code"], "E_ROUTE_DENIED")
        for cmd in ("ask", "say"):
            self.assertTrue(route(UNTRUSTED, LOW2, cmd)["allowed"])

    def test_trusted_inactive_caller_not_treated_as_untrusted(self):
        d = boundary.check_route(COORD, HANDLER, ROLES, "ask", caller_presence="unadopted")
        self.assertFalse(d["allowed"])
        self.assertIn(d["error_code"], ("E_TRUST_AUTHORITY", "E_TRUST_BINDING"))
        d2 = route(COORD, HANDLER, target_presence="unadopted")
        self.assertFalse(d2["allowed"])
        self.assertEqual(d2["error_code"], "E_TRUST_BINDING")

    def test_wake_does_not_override_ask_route(self):
        # ask with wake=True on trusted->trusted_free must not become allowed or crash; caller layer pins self-wake later
        d = route(UNTRUSTED, LOW2, "ask", wake=True)
        self.assertTrue(d["allowed"])
        self.assertEqual(d["route_class"], "untrusted_to_untrusted")


class TestIssue43EnhancedMatrix(unittest.TestCase):
    def test_enhanced_preserves_star_and_contract_routes(self):
        self.assertTrue(route(COORD, HANDLER, "ask", classification="sensitive", enhanced=True)["allowed"])
        d = route(HANDLER, COORD, "ask", classification="sensitive", enhanced=True)
        self.assertTrue(d["allowed"])
        self.assertEqual(d["route_class"], "trusted_to_coord")
        self.assertEqual(route(HANDLER, HANDLER, "ask", classification="sensitive", enhanced=True)["error_code"],
                         "E_ROUTE_DENIED")
        self.assertEqual(route(COORD, HANDLER, "ask", enhanced=True)["error_code"], "E_CLASSIFICATION_REQUIRED")
        self.assertEqual(route(HANDLER, COORD, "ask", enhanced=True)["error_code"], "E_ROUTE_DENIED")
        for t in (COORD, HANDLER):
            self.assertEqual(route(COORD, t, "say", enhanced=True)["error_code"], "E_ROUTE_DENIED")
            self.assertEqual(route(HANDLER, t, "say", enhanced=True)["error_code"], "E_ROUTE_DENIED")
        self.assertEqual(route(COORD, UNTRUSTED, "ask", classification="ordinary", enhanced=True)["error_code"],
                         "E_CARD_REQUIRED")
        self.assertTrue(route(COORD, UNTRUSTED, "ask", classification="ordinary", card="task", enhanced=True)["allowed"])
        self.assertTrue(route(COORD, UNTRUSTED, "release", enhanced=True)["allowed"])
        self.assertTrue(route(None, HANDLER, "ask", classification="sensitive", as_human=True,
                              wait=True, is_tty=True, enhanced=True)["allowed"])
        self.assertTrue(route(None, UNTRUSTED, "ask", enhanced=True)["allowed"])


if __name__ == "__main__":
    unittest.main()
