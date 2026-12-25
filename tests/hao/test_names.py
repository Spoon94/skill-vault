import hashlib
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "hao", "scripts"))
from names import NAMES, RESERVED, GRAY  # noqa: E402
import names  # noqa: E402

NAMES_MD = os.path.join(os.path.dirname(__file__), "..", "..",
                        "hao", "references", "names.md")


class TestNames(unittest.TestCase):
    def test_count(self):
        self.assertEqual(len(NAMES), 40)
        for g, info in NAMES.items():
            self.assertEqual(len(info["names"]), 50, g)
        total = [n for g in NAMES.values() for n in g["names"]]
        self.assertEqual(len(total), 2000)
        self.assertEqual(len(set(total)), 2000)

    def test_format(self):
        for g in NAMES.values():
            for n in g["names"]:
                self.assertRegex(n, r"^[a-z]{4,6}$")

    def test_no_reserved(self):
        for g in NAMES.values():
            for n in g["names"]:
                self.assertNotIn(n, RESERVED)
                self.assertNotIn(n, GRAY)
                self.assertNotIn(n, names.CLI_KIND_NAMES)
                self.assertFalse(names.is_blocked_name(n))

    def test_keywords_present(self):
        for g in NAMES.values():
            self.assertTrue(g["keywords_zh"])
            self.assertTrue(g["keywords_en"])

    def test_pool_excludes_hashed_denylist_and_role_names(self):
        role_names = set(names.ROLES)
        for g in NAMES.values():
            for n in g["names"]:
                self.assertNotIn(hashlib.sha256(n.encode("ascii")).hexdigest(),
                                 names.GRAY_DIGESTS)
                self.assertNotIn(n, role_names)
                self.assertFalse(names.is_blocked_name(n, RESERVED))

    def test_pool_lines_all_parse_and_have_real_glosses(self):
        with open(NAMES_MD, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("(codename)", text)
        rows = [l for l in text.splitlines() if l.startswith("- `")]
        self.assertEqual(len(rows), 2000)
        parsed = [n for g in NAMES.values() for n in g["names"]]
        self.assertEqual(len(parsed), len(rows))
        for line in rows:
            m = re.match(r"^- `([a-z]{4,6})` — (.+)$", line)
            self.assertIsNotNone(m, line)
            gloss = m.group(2)
            self.assertTrue(gloss.isascii(), gloss)
            self.assertTrue(2 <= len(gloss.split()) <= 6, gloss)
            self.assertNotIn("`", gloss)
            self.assertNotIn("|", gloss)

    def test_denylist_formats(self):
        for w in GRAY:
            self.assertRegex(w, r"^[a-z]{4,6}$")
        self.assertEqual(len(names.CLI_KIND_NAMES), 26)
        self.assertGreaterEqual(len(names.GRAY_DIGESTS), 200)
        for d in names.GRAY_DIGESTS:
            self.assertRegex(d, r"^[0-9a-f]{64}$")
        gray_hashes = {hashlib.sha256(w.encode("ascii")).hexdigest()
                       for w in GRAY}
        self.assertFalse(gray_hashes & names.GRAY_DIGESTS)

    def test_blocked_name_exact_match_and_benign_whitelist(self):
        self.assertTrue(names.is_blocked_name("wait"))
        self.assertTrue(names.is_blocked_name("wait", RESERVED))
        self.assertTrue(names.is_blocked_name("claude"))
        self.assertTrue(names.is_blocked_name("muse"))
        self.assertTrue(names.is_blocked_name("cor" + "set"))
        self.assertFalse(names.is_blocked_name("quux"))
        with mock.patch.object(
                names, "GRAY_DIGESTS",
                names.GRAY_DIGESTS | {hashlib.sha256(b"quux").hexdigest()}):
            self.assertTrue(names.is_gray("quux"))
            self.assertTrue(names.is_gray("QUUX"))
            self.assertTrue(names.is_blocked_name("quux"))
            self.assertTrue(names.is_blocked_name("QUUX"))
        for w in ("skill", "asset", "award", "title", "coupon", "couple", "cumin",
                  "swarm", "canary", "warm", "guard", "policy", "proxy", "accord",
                  "forum", "quorum", "sage", "moth", "hawk", "heron", "falcon",
                  "osprey", "wren", "alder", "birch", "cedar", "node", "bilbo"):
            self.assertFalse(names.is_blocked_name(w), w)
            self.assertFalse(names.is_blocked_name(w, RESERVED), w)
        self.assertFalse(names.is_blocked_name("中文"))
        self.assertFalse(names.is_gray(None))


if __name__ == "__main__":
    unittest.main()
