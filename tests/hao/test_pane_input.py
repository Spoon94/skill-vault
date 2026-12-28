"""Pure parser and classifier tests for pane input state."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "hao", "scripts"))
import pane_input  # noqa: E402

CLAUDE_EMPTY = "\x1b[0m\x1b[38;2;168;168;168m❯\xa0\x1b[0m"
CLAUDE_DRAFT = CLAUDE_EMPTY + "\x1b[38;2;248;248;242mhello world\x1b[0m"
CODEX_PLACEHOLDER = (
    "\x1b[0m\x1b[1m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m›\x1b[0m"
    "\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m \x1b[0m"
    "\x1b[2m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
    "Ask Codex to do anything\x1b[0m...")
AGY_EMPTY = "\x1b[0m\x1b[38;5;12m>\x1b[0m"


class TestPaneInputParser(unittest.TestCase):
    def test_parse_claude_empty_line(self):
        ok, lines = pane_input.parse_ansi_lines(CLAUDE_EMPTY)
        self.assertTrue(ok)
        self.assertEqual(len(lines), 1)
        chars = lines[0]
        self.assertEqual("".join(c[0] for c in chars), "❯\xa0")
        self.assertEqual(chars[0][0], "❯")
        self.assertTrue(chars[0][2])
        self.assertFalse(chars[0][1])

    def test_parse_codex_placeholder_styles(self):
        ok, lines = pane_input.parse_ansi_lines(CODEX_PLACEHOLDER)
        self.assertTrue(ok)
        flat = [item for line in lines for item in line]
        text = "".join(item[0] for item in flat)
        self.assertIn("Ask Codex to do anything", text)
        for ch, dim, grey in flat:
            if ch in "AskCodex":
                self.assertTrue(dim)
                self.assertTrue(grey)

    def test_parse_plain_and_unknown_escapes(self):
        ok, lines = pane_input.parse_ansi_lines("❯ \n")
        self.assertTrue(ok)
        self.assertEqual("".join(c[0] for c in lines[0]), "❯ ")
        ok, lines = pane_input.parse_ansi_lines(AGY_EMPTY)
        self.assertTrue(ok)
        self.assertEqual("".join(c[0] for c in lines[0]), ">")
        for bad in (None, "", 123, "x" * 131073, "a\rb",
                    "\x1b[31;1Hhidden", "\x1b]0;title\x07", "\x1b("):
            with self.subTest(bad=repr(bad)[:40]):
                self.assertEqual(pane_input.parse_ansi_lines(bad),
                                 (False, None))

    def test_sgr_reset_and_grey_rgb(self):
        sample = ("\x1b[2mdim\x1b[22m plain "
                  "\x1b[38;2;100;100;100mgrey\x1b[0m")
        ok, lines = pane_input.parse_ansi_lines(sample)
        self.assertTrue(ok)
        by_char = {ch: (dim, grey) for ch, dim, grey in lines[0]}
        self.assertEqual(by_char["d"], (True, True))
        self.assertEqual(by_char["p"], (False, False))
        self.assertEqual(by_char["g"], (False, True))


class TestPaneInputHardening(unittest.TestCase):
    def _check(self, text, kind, safe, reason, **kwargs):
        got = pane_input.classify_visible_ansi(text, **kwargs)
        self.assertEqual(got, {"kind": kind, "safe_to_send": safe,
                               "reason": reason})

    def test_grey_same_prefix_draft_and_exact_placeholders(self):
        self._check("❯ \x1b[2mAsk my draft\x1b[0m\n",
                    "unknown", False, "unverified_screen")
        self._check("❯ \x1b[2mAsk draft tomorrow\x1b[0m\n",
                    "unknown", False, "unverified_screen")
        self._check("❯ \x1b[2mAsk anything\x1b[0m\n",
                    "placeholder", True, "prompt_placeholder")
        self._check("❯ \x1b[2mAsk Codex to do anything\x1b[0m...\n",
                    "placeholder", True, "prompt_placeholder")
        self._check("❯ \x1b[2mAsk anything.\x1b[0m\n",
                    "unknown", False, "unverified_screen")
        self._check("❯ \x1b[2mAsk anything\x1b[0m\x1b[2m extra\x1b[0m\n",
                    "unknown", False, "unverified_screen")
        self._check("❯ \x1b[2mhello.\x1b[0m\n",
                    "unknown", False, "unverified_screen")
        self._check("❯ hello.\n", "draft", False, "unsent_text")

    def test_cross_line_warning_boxes_and_multiple_candidates(self):
        for text in (
                "❯\xa0\nDRAFT\n",
                "❯ \nWARNING: terminal output\n",
                "❯ \nDRAFT\n❯ \n",
                "────────────\n❯ \nDRAFT\n────────────\n",
                "────────────\n❯ \x1b[2mAsk anything\x1b[0m\n"
                "DRAFT\n────────────\n",
                "│ ❯\n",
        ):
            with self.subTest(text=text):
                got = pane_input.classify_visible_ansi(text)
                self.assertIs(got["safe_to_send"], False, got)
                self.assertIn(got["kind"], ("draft", "unknown"), got)
        self._check("╭──────────╮\n│ ❯        │\n╰──────────╯\n",
                    "empty", True, "prompt_empty")
        self._check("╭──────────╮\n│ ❯ \x1b[2mAsk anything\x1b[0m │\n"
                    "╰──────────╯\n",
                    "placeholder", True, "prompt_placeholder")

    def test_sgr_background_groups_and_invalid_or_unsafe_sequences(self):
        ok, lines = pane_input.parse_ansi_lines(
            "\x1b[48;2;2;2;2mhi\x1b[0m")
        self.assertTrue(ok)
        for ch, dim, grey in lines[0]:
            self.assertFalse(dim, ch)
            self.assertFalse(grey, ch)
        ok2, lines2 = pane_input.parse_ansi_lines(
            "\x1b[48;5;2mhi\x1b[0m")
        self.assertTrue(ok2)
        for ch, dim, grey in lines2[0]:
            self.assertFalse(dim, ch)
            self.assertFalse(grey, ch)
        self._check("❯ \x1b[48;2;2;2;2mhello\x1b[0m\n",
                    "draft", False, "unsent_text")
        self._check("❯ \x1b[48;5;2mhello\x1b[0m\n",
                    "draft", False, "unsent_text")
        for bad in (
                "\x1b[38;5;999mhi",
                "\x1b[48;5;256mhi",
                "\x1b[38;2;1;2mhi",
                "\x1b[48;2;1;2mhi",
                "\x1b[38;5mhi",
                "\x1b[38mhi",
                "\x1b[38;2;999;0;0mhi",
                "❯\x1b[K\n",
                "❯\x1b[2K\n",
                "\x1b[?25l❯\n",
                "❯ \u200b\n",
        ):
            with self.subTest(bad=repr(bad)):
                self.assertEqual(pane_input.parse_ansi_lines(bad),
                                 (False, None))
        got = pane_input.classify_visible_ansi("❯ \u200b\n")
        self.assertIs(got["safe_to_send"], False, got)
        self.assertEqual(got["kind"], "unknown")

    def test_agent_status_kind_and_history_approval_word(self):
        self._check("❯\n", "approval", False, "approval_modal",
                    agent_status="blocked", agent_kind="codex")
        self._check("older approval status line\n\n❯\n",
                    "empty", True, "prompt_empty")
        self._check("❯\n", "empty", True, "prompt_empty",
                    agent_status="idle", agent_kind="claude")


if __name__ == "__main__":
    unittest.main()


class TestPaneInputClassifier(unittest.TestCase):
    def _check(self, text, kind, safe, reason, **kwargs):
        got = pane_input.classify_visible_ansi(text, **kwargs)
        self.assertEqual(got, {"kind": kind, "safe_to_send": safe,
                               "reason": reason})
        self.assertEqual(set(got), {"kind", "safe_to_send", "reason"})

    def test_required_real_ansi_samples(self):
        self._check(CLAUDE_EMPTY, "empty", True, "prompt_empty")
        self._check(CLAUDE_DRAFT, "draft", False, "unsent_text")
        self._check(CODEX_PLACEHOLDER, "placeholder", True,
                    "prompt_placeholder")
        self._check(AGY_EMPTY, "empty", True, "prompt_empty")
        self._check("❯\xa0 a\n", "draft", False, "unsent_text")
        self._check("❯ \x1b[2msecret note\x1b[0m\n",
                    "unknown", False, "unverified_screen")
        self._check("❯ \n", "empty", True, "prompt_empty")
        self._check("❯\n", "empty", True, "prompt_empty")

    def test_approval_modal_and_blocked_status(self):
        modal = ("Do you want to proceed?\n"
                 "❯ 1. Yes\n  2. No\n")
        self._check(modal, "approval", False, "approval_modal")
        self._check("❯\n", "approval", False, "approval_modal",
                    agent_status="blocked")
        for line in ("(y/n)", "[Y/n]", "Approve this action",
                     "1. yes\n2. no", "Enter to confirm"):
            with self.subTest(line=line):
                self._check(line + "\n❯\n", "approval", False,
                            "approval_modal")

    def test_real_status_lines_not_approval(self):
        status = ("⏵⏵ bypass permissions on (shift+tab to cycle)\n"
                  "· esc to interrupt\n❯\n")
        self._check(status, "empty", True, "prompt_empty")

    def test_empty_logs_and_invalid_shapes_unknown(self):
        for text in ("", "just logs\nno prompt here\n",
                     "text only\n", None):
            if text is None:
                self._check(text, "unknown", False, "unverified_screen")
            else:
                self._check(text, "unknown", False, "unverified_screen")

    def test_prompt_line_must_be_in_bottom_16_lines(self):
        text = "❯\n" + "\n".join(f"log line {i}" for i in range(17))
        self._check(text, "unknown", False, "unverified_screen")
