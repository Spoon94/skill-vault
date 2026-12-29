"""Pure parser and classifier tests for pane input state."""
import itertools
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


PI_BOX_P1 = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7m \x1b[0m                       \n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n'
PI_BOX_P3 = '\x1b[0m\x1b[38;2;255;85;85m───────────────────────\x1b[0m\n\x1b[0m\x1b[7m \x1b[0m                      \n\x1b[0m\x1b[38;2;255;85;85m───────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n'
PI_BOX_DRAFT = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7mdraft text\x1b[0m\n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n'
PI_BOX_PROMPT = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7m>\x1b[0m               \n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n'
PI_BOX_GREY = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;5;8mhidden gray\x1b[0m\n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n'
PI_BOX_MISSING_TOP = '\x1b[0m\x1b[7m \x1b[0m                       \n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n'
PI_BOX_MISSING_BOTTOM = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7m \x1b[0m                       \n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n'
PI_BOX_DOUBLE = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7m \x1b[0m                       \n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7m \x1b[0m                       \n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\n'
PI_BOX_BAD_TAIL = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7m \x1b[0m                       \n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\nWARNING: unknown overlay text\n'
PI_BOX_APPROVAL = '\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[7m \x1b[0m                       \n\x1b[0m\x1b[38;2;255;85;85m────────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mwG:t1:p1\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164mpi\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m49.9M/1.3M\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▄44%\x1b[0m|...\nDo you want to proceed?\n❯ 1. Yes\n  2. No\n'
AGY_PLACEHOLDER = '\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;5;12m>\x1b[0m \x1b[0m\x1b[38;5;8mAuto mode: edits...\x1b[0m\n\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164magy\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m3.1M/355K\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▂17%\x1b[0m \x1b[0m\x1b[38;2;80;250;123m⏱0\x1b[0m\n'
AGY_WHITE = '\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;5;12m>\x1b[0m \x1b[0m\x1b[38;5;15mAuto mode: edits...\x1b[0m\n\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164magy\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m3.1M/355K\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▂17%\x1b[0m \x1b[0m\x1b[38;2;80;250;123m⏱0\x1b[0m\n'
AGY_SUFFIX = '\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;5;12m>\x1b[0m \x1b[0m\x1b[38;5;8mAuto mode: edits... my draft\x1b[0m\n\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164magy\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m3.1M/355K\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▂17%\x1b[0m \x1b[0m\x1b[38;2;80;250;123m⏱0\x1b[0m\n'
AGY_OTHER = '\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;5;12m>\x1b[0m \x1b[0m\x1b[38;5;8msome other gray text\x1b[0m\n\x1b[0m\x1b[38;5;8m──────────────────────\x1b[0m\n\x1b[0m\x1b[38;2;98;114;164m…it\x1b[0m \x1b[0m\x1b[38;2;98;114;164m|\x1b[0m \x1b[0m\x1b[38;2;98;114;164magy\x1b[0m\n\x1b[0m\x1b[38;2;248;248;242m3.1M/355K\x1b[0m|\x1b[0m\x1b[38;2;80;250;123m▂17%\x1b[0m \x1b[0m\x1b[38;2;80;250;123m⏱0\x1b[0m\n'


PI_FULL_R4 = "…demo | main | section | pi"
PI_FULL_M4 = "↑1K ↓2K | 3K/1M | ▄4% | 10s"
PI_FULL_FOOTER = [PI_FULL_R4, PI_FULL_M4]
PI_BOX_WIDTHS = (24, 69, 80, 112)
PI_HEADER_SLOTS = {
    "R2": ["…demo", "pi"],
    "R3": ["…it", "wG:t1:p1", "pi"],
    "R4": ["…demo", "main", "section", "pi"],
}


def pi_join(slots, style):
    if style == "none":
        return "|".join(slots)
    if style == "space":
        return " | ".join(slots)
    if style == "nbsp":
        return "\xa0|\xa0".join(slots)
    raise AssertionError(style)


def pi_box_text(footer_lines, width=69, interior=None, sgr=False):
    if interior is None:
        interior = " " * width
    if sgr:
        border = "\x1b[0m\x1b[38;2;255;85;85m" + "─" * width + "\x1b[0m"
        if interior == " " * width:
            mid = "\x1b[0m\x1b[7m \x1b[0m" + " " * (width - 1)
        else:
            mid = interior
        footer = [
            ("\x1b[0m\x1b[38;2;98;114;164m" + line + "\x1b[0m")
            if line else line for line in footer_lines]
    else:
        border = "─" * width
        mid = interior
        footer = list(footer_lines)
    return "\n".join([border, mid, border] + footer) + "\n"


def pi_raw_box(interior, footer_lines, width=69):
    return "\n".join(["─" * width, interior, "─" * width]
                      + list(footer_lines)) + "\n"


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


class TestRealFrontendSamples(unittest.TestCase):
    def _check(self, text, **kw):
        return pane_input.classify_visible_ansi(text, **kw)

    def test_pi_empty_boxes_only_with_verified_pi_idle(self):
        for sample in (PI_BOX_P1, PI_BOX_P3):
            with self.subTest(sample=sample[:20]):
                got = self._check(sample, agent_status="idle",
                                  agent_kind="pi")
                self.assertEqual(got, {"kind": "empty", "safe_to_send": True,
                                       "reason": "prompt_empty"})
                for kw in ({"agent_status": "idle"},
                           {"agent_status": "idle", "agent_kind": "claude"},
                           {"agent_status": "working", "agent_kind": "pi"},
                           {"agent_kind": "pi"}):
                    with self.subTest(kw=kw):
                        bad = self._check(sample, **kw)
                        self.assertIs(bad["safe_to_send"], False, bad)
                        self.assertNotEqual(bad["kind"], "empty", bad)

    def test_pi_box_draft_prompt_grey_and_malformed_rejected(self):
        base = {"agent_status": "idle", "agent_kind": "pi"}
        for sample, expect_kind in (
                (PI_BOX_DRAFT, "draft"),
                (PI_BOX_PROMPT, "draft"),
                (PI_BOX_GREY, "unknown")):
            with self.subTest(sample=sample[:20]):
                got = self._check(sample, **base)
                self.assertEqual(got["kind"], expect_kind, got)
                self.assertIs(got["safe_to_send"], False, got)
        for sample in (PI_BOX_MISSING_TOP, PI_BOX_MISSING_BOTTOM,
                       PI_BOX_DOUBLE, PI_BOX_BAD_TAIL):
            with self.subTest(sample=sample[:20]):
                got = self._check(sample, **base)
                self.assertEqual(got["kind"], "unknown", got)
                self.assertIs(got["safe_to_send"], False, got)
        blocked = self._check(PI_BOX_P1, agent_status="blocked",
                              agent_kind="pi")
        self.assertEqual(blocked["kind"], "approval")
        self.assertIs(blocked["safe_to_send"], False)
        modal = self._check(PI_BOX_APPROVAL, **base)
        self.assertEqual(modal["kind"], "approval", modal)
        self.assertIs(modal["safe_to_send"], False)

    def test_agy_real_placeholder_styles_and_suffix_rejected(self):
        got = self._check(AGY_PLACEHOLDER, agent_status="idle",
                          agent_kind="agy")
        self.assertEqual(got, {"kind": "placeholder",
                               "safe_to_send": True,
                               "reason": "prompt_placeholder"})
        none_kind = self._check(AGY_PLACEHOLDER, agent_status="idle")
        self.assertIs(none_kind["safe_to_send"], False, none_kind)
        white = self._check(AGY_WHITE, agent_status="idle",
                            agent_kind="agy")
        self.assertEqual(white["kind"], "draft", white)
        self.assertIs(white["safe_to_send"], False)
        suffix = self._check(AGY_SUFFIX, agent_status="idle",
                             agent_kind="agy")
        self.assertEqual(suffix["kind"], "draft", suffix)
        self.assertIs(suffix["safe_to_send"], False)
        other = self._check(AGY_OTHER, agent_status="idle",
                            agent_kind="agy")
        self.assertIs(other["safe_to_send"], False, other)
        self.assertIn(other["kind"], ("unknown", "draft"))


class TestPiStatusBarMatrix(unittest.TestCase):
    def _check(self, text, **kw):
        return pane_input.classify_visible_ansi(text, **kw)

    def _empty(self, text, status="idle"):
        got = self._check(text, agent_kind="pi", agent_status=status)
        self.assertEqual(got, {"kind": "empty", "safe_to_send": True,
                               "reason": "prompt_empty"}, text[:120])

    def _unknown(self, text, **kw):
        kw.setdefault("agent_kind", "pi")
        kw.setdefault("agent_status", "idle")
        got = self._check(text, **kw)
        self.assertEqual(got, {"kind": "unknown", "safe_to_send": False,
                               "reason": "unverified_screen"}, text[:120])

    def test_positive_cartesian_1728(self):
        count = 0
        for style in ("none", "space", "nbsp"):
            headers = [("none", [])]
            for name, slots in PI_HEADER_SLOTS.items():
                headers.append((name, pi_join(slots, style)))
            metrics = [("none", "")]
            for has_f in (False, True):
                f_slots = ["↑1K ↓2K"] if has_f else []
                metrics.append((f"F{int(has_f)}-none",
                                pi_join(f_slots + ["3K/1M", "▄4%"],
                                        style)))
                metrics.append((f"F{int(has_f)}-clock",
                                pi_join(f_slots + ["3K/1M",
                                                   "▄4% ⏱1.5"],
                                        style)))
                metrics.append((f"F{int(has_f)}-sec",
                                pi_join(f_slots + ["3K/1M", "▄4%", "10s"],
                                        style)))
                metrics.append((f"F{int(has_f)}-dots",
                                pi_join(f_slots + ["3K/1M", "▄4%", "..."],
                                        style)))
            for width in PI_BOX_WIDTHS:
                for hname, hline in headers:
                    for mname, mline in metrics:
                        footer = ([hline] if hline else []) + (
                            [mline] if mline else [])
                        for sgr in (False, True):
                            text = pi_box_text(footer, width=width, sgr=sgr)
                            for status in ("idle", "done"):
                                count += 1
                                got = self._check(
                                    text, agent_kind="pi",
                                    agent_status=status)
                                self.assertEqual(
                                    got, {"kind": "empty",
                                          "safe_to_send": True,
                                          "reason": "prompt_empty"},
                                    (style, width, hname, mname, sgr,
                                     status))
        self.assertEqual(count, 1728)

    def test_positive_omissions_metrics_variants_and_padding(self):
        variants = [
            ["…demo | section | pi"],
            ["…demo | main | pi"],
            ["…it | pi"],
            ["3K/1M | ▄4% | 10s"],
            ["↑1K ↓2K | 3K/1M | ▄4%"],
            ["↑1K ↓2K | 3K/1M | ▄4% | ..."],
            ["…demo | pi", "3K/1M|▄4%|..."],
            ["…demo | pi", "49.9M/1.3M | ▄44% | ..."],
            ["…demo | pi", "3.1M/355K | ▂17% ⏱0"],
            ["  …demo  |  main  |  section  |  pi  ",
             "\xa0↑1K\xa0↓2K\xa0|\xa03K/1M\xa0|\xa0▄4%\xa0|\xa010s\xa0"],
        ]
        for line in "▁▂▃▄▅▆▇█":
            for pct in (0, 50, 100):
                variants.append(["…demo | pi", f"7.5M/1.5K | {line}{pct}%"])
        for footer in variants:
            for width in PI_BOX_WIDTHS:
                with self.subTest(footer=footer, width=width):
                    self._empty(pi_box_text(footer, width=width), "idle")
        for interior in ("", " " * 69, "\xa0" * 69):
            with self.subTest(interior=repr(interior[:8])):
                self._empty(pi_raw_box(interior, PI_FULL_FOOTER))

    def test_negative_footer_fields_geometry_and_metadata(self):
        bad_headers = [
            ["…demo | main | section | p"],
            ["…demo | main | section | pi..."],
            ["…demo | main | section | PI"],
            ["…demo | main | section | pi extra"],
            ["…demo | main | section |"],
            ["…demo | main | || pi"],
            ["…demo | main |  | pi"],
            ["…demo | main section | pi"],
            ["…demo | 名字 | pi"],
            ["… | pi"],
            ["...demo | pi"],
            ["demo | pi"],
            ["/abs/path/pull.py | pi"],
            ["… demo | pi"],
            ["…demo | main | section | pi | extra"],
            ["| …demo | pi"],
            ["…demo | main | section", "pi"],
        ]
        bad_metrics = [
            "↓2K ↑1K | 3K/1M | ▄4% | 10s",
            "↑1K | 3K/1M | ▄4% | 10s",
            "↓2K ↑1K | 3K/1M | ▄4%",
            "↑ 1K ↓2K | 3K/1M | ▄4%",
            "↑1K↓2K | 3K/1M | ▄4%",
            "↑1K ↓ 2K | 3K/1M | ▄4%",
            "↑1K ↓2K | 3K/ | ▄4%",
            "↑1K ↓2K | /1M | ▄4%",
            "↑1K ↓2K | 3K/1M/2 | ▄4%",
            "↑1K ↓2K | 3K /1M | ▄4%",
            "↑1K ↓2K | 3.K/1M | ▄4%",
            "↑1K ↓2K | .5K/1M | ▄4%",
            "↑1K ↓2K | 3K/1.M | ▄4%",
            "↑1K ↓2K | 3k/1m | ▄4%",
            "↑1K ↓2K | +3K/1M | ▄4%",
            "↑1K ↓2K | 3K/1M | ▄4",
            "↑1K ↓2K | 3K/1M | ▄101%",
            "↑1K ↓2K | 3K/1M | ▄-1%",
            "↑1K ↓2K | 3K/1M | ▄4.5%",
            "↑1K ↓2K | 3K/1M | ▄ 4%",
            "↑1K ↓2K | 3K/1M | 4%",
            "↑1K ↓2K | 3K/1M | ▄█4%",
            "↑1K ↓2K | 3K/1M | ▄4%x",
            "↑1K ↓2K | 3K/1M | ▄4% | 10ms",
            "↑1K ↓2K | 3K/1M | ▄4% | 10 s",
            "↑1K ↓2K | 3K/1M | ▄4% | 10.s",
            "↑1K ↓2K | 3K/1M | ▄4% | .5s",
            "↑1K ↓2K | 3K/1M | ▄4% | ⏱1.5",
            "↑1K ↓2K | 3K/1M | ▄4% ⏱",
            "↑1K ↓2K | 3K/1M | ▄4% ⏱.5",
            "↑1K ↓2K | 3K/1M | ▄4% | ...x",
            "↑1K ↓2K | 3K/1M | ... | ▄4%",
            "↑1K ↓2K | ... | 3K/1M | ▄4%",
            "3K/1M | ↑1K ↓2K | ▄4%",
            "↑1K ↓2K 3K/1M | ▄4%",
            "3K/1M ▄4%",
            "↑1K ↓2K | 3K/1M | ▄4% | 10s |",
            "| ↑1K ↓2K | 3K/1M | ▄4%",
            "↑1K ↓2K | 3K/1M | ▄4% | 10s extra",
            "↑1K ↓2K | 3K/1M | ▄4% | 10s | extra",
        ]
        for line in bad_headers:
            self._unknown(pi_box_text(line))
        for line in bad_metrics:
            self._unknown(pi_box_text([PI_FULL_R4, line]))
        bad_sequences = [
            [PI_FULL_R4, "esc to cancel"],
            [PI_FULL_R4, "DRAFT | esc to cancel"],
            [PI_FULL_R4, "Update available for the draft"],
            [PI_FULL_M4, PI_FULL_R4],
            ["…demo | pi", "…it | wG:t1:p1 | pi"],
            [PI_FULL_R4, PI_FULL_R4],
            [PI_FULL_M4, PI_FULL_M4],
            [PI_FULL_R4, PI_FULL_M4, "extra"],
            [PI_FULL_R4, "WARNING: unknown overlay text"],
            ["esc to cancel"],
            ["Update available for the draft"],
            [PI_FULL_R4, "|"],
            ["|"],
            ["↑1K ↓2K | 3K/1M", "| ▄4% | 10s"],
            [PI_FULL_R4, "\x1b[38;5;8mfree gray text\x1b[0m"],
        ]
        for footer in bad_sequences:
            self._unknown(pi_box_text(footer))
        self._unknown(pi_raw_box("\x1b[31;1Hbroken", PI_FULL_FOOTER))
        self._unknown("\n".join(["─" * 24, " " * 24, "─" * 23]
                                + PI_FULL_FOOTER) + "\n")
        self._unknown("\n".join(["─" * 69, " " * 69, "second line",
                                  "─" * 69] + PI_FULL_FOOTER) + "\n")
        self._unknown("\n".join(PI_FULL_FOOTER) + "\n")
        top_missing = "\n".join([" " * 69, "─" * 69] + PI_FULL_FOOTER)
        self._unknown(top_missing + "\n")
        bottom_missing = "\n".join(["─" * 69, " " * 69] + PI_FULL_FOOTER)
        self._unknown(bottom_missing + "\n")
        self._unknown(pi_box_text(PI_FULL_FOOTER) + pi_box_text(PI_FULL_FOOTER))
        full = pi_box_text(PI_FULL_FOOTER)
        for kind, status in ((None, "idle"), ("claude", "idle"),
                             ("codex", "idle"), ("agy", "idle"),
                             ("pi", None), ("pi", "unknown"),
                             ("pi", "working")):
            self._unknown(full, agent_kind=kind, agent_status=status)
        blocked = self._check(full, agent_kind="pi", agent_status="blocked")
        self.assertEqual(blocked["kind"], "approval")
        for extra in ("Do you want to proceed?", "[Y/n]", "Enter to confirm"):
            got = self._check(pi_box_text(PI_FULL_FOOTER + [extra]),
                              agent_kind="pi", agent_status="idle")
            self.assertEqual(got["kind"], "approval", (extra, got))

    def test_interior_content_states(self):
        base = PI_FULL_FOOTER
        for interior, want in (
                ("DRAFT", "draft"), (">", "draft"),
                ("…demo | pi", "draft"),
                ("\x1b[38;5;8mgray\x1b[0m \x1b[38;2;248;248;242mtext\x1b[0m",
                 "draft"),
                ("\x1b[38;5;8mplain gray\x1b[0m", "unknown")):
            got = self._check(pi_raw_box(interior, base),
                              agent_kind="pi", agent_status="idle")
            self.assertEqual(got["kind"], want, (interior, got))

    def test_pi_non_idle_cross_matrix_complete_dicts(self):
        empty = {"kind": "empty", "safe_to_send": True,
                 "reason": "prompt_empty"}
        draft = {"kind": "draft", "safe_to_send": False,
                 "reason": "unsent_text"}
        unknown = {"kind": "unknown", "safe_to_send": False,
                   "reason": "unverified_screen"}
        approval = {"kind": "approval", "safe_to_send": False,
                    "reason": "approval_modal"}
        forms = {
            "box_gt": pi_raw_box(">", PI_FULL_FOOTER),
            "box_gt2": pi_raw_box("❯", PI_FULL_FOOTER),
            "nobox_gt": ">\n",
            "box_empty": pi_raw_box(" " * 69, PI_FULL_FOOTER),
            "box_gt_draft": pi_raw_box("> draft text", PI_FULL_FOOTER),
            "box_text": pi_raw_box("plain text", PI_FULL_FOOTER),
        }
        for status in ("working", "unknown", None):
            expected = {
                "box_gt": unknown, "box_gt2": unknown,
                "nobox_gt": unknown, "box_empty": unknown,
                "box_gt_draft": draft, "box_text": unknown,
            }
            for form, text in forms.items():
                with self.subTest(status=status, form=form):
                    self.assertEqual(
                        self._check(text, agent_kind="pi",
                                    agent_status=status),
                        expected[form])
        for status in ("idle", "done"):
            expected = {
                "box_gt": draft, "box_gt2": draft,
                "nobox_gt": unknown, "box_empty": empty,
                "box_gt_draft": draft, "box_text": draft,
            }
            for form, text in forms.items():
                with self.subTest(status=status, form=form):
                    self.assertEqual(
                        self._check(text, agent_kind="pi",
                                    agent_status=status),
                        expected[form])
        for form in ("box_gt", "box_gt2", "box_empty", "box_text"):
            with self.subTest(status="blocked", form=form):
                self.assertEqual(
                    self._check(forms[form], agent_kind="pi",
                                agent_status="blocked"),
                    approval)

    def test_single_point_mutations_rejected(self):
        def line_join(slots, style):
            return pi_join(slots, style)
        base_headers = [line_join(v, "space")
                        for v in PI_HEADER_SLOTS.values()]
        base_metrics = [
            "3K/1M | ▄4%",
            "↑1K ↓2K | 3K/1M | ▄4%",
            "3K/1M | ▄4% | 10s",
            "3K/1M | ▄4% ⏱1.5",
            "↑1K ↓2K | 3K/1M | ▄4% | 10s",
            "↑1K ↓2K | 3K/1M | ▄4% | ...",
        ]
        for line in base_headers + base_metrics:
            with self.subTest(line=line, mutation="truncate"):
                self._unknown(pi_box_text([line[:-1]]))
            with self.subTest(line=line, mutation="suffix"):
                self._unknown(pi_box_text([line + " x"]))
            with self.subTest(line=line, mutation="empty-insert"):
                slots = line.split("|")
                self._unknown(pi_box_text([" | ".join(slots[:1] + [""]
                                                      + slots[1:])]))
            with self.subTest(line=line, mutation="trailing-pipe"):
                self._unknown(pi_box_text([line + " |"]))
        for slots in list(PI_HEADER_SLOTS.values()):
            line = " | ".join(slots)
            with self.subTest(line=line, mutation="bad-field"):
                bad = list(slots)
                bad[-1] = "p"
                self._unknown(pi_box_text([" | ".join(bad)]))
            with self.subTest(line=line, mutation="reverse"):
                self._unknown(pi_box_text([" | ".join(reversed(slots))]))
        for line in base_metrics:
            slots = [s.strip() for s in line.split("|")]
            for idx in range(len(slots)):
                with self.subTest(line=line, idx=idx, mutation="empty-field"):
                    bad = list(slots)
                    bad[idx] = ""
                    self._unknown(pi_box_text([" | ".join(bad)]))


class TestPiExtendedFooter(unittest.TestCase):
    EMPTY = {"kind": "empty", "safe_to_send": True,
             "reason": "prompt_empty"}
    DRAFT = {"kind": "draft", "safe_to_send": False,
             "reason": "unsent_text"}
    UNKNOWN = {"kind": "unknown", "safe_to_send": False,
               "reason": "unverified_screen"}
    APPROVAL = {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    H0 = ["…demo", "main", "section", "pi"]
    M0 = ["↑1K ↓2K", "3K/1M", "▄4%", "10s"]
    H1 = ["…demo", "main +2", "section", "pi · demo"]
    M1 = ["↑1K ↓2K", "R3.2M", "4.5%/100K", "Demo 1.0 test · X..."]

    def _box(self, footer, width=69, interior=None, sgr=False):
        lines = [" | ".join(f) if isinstance(f, list) else f
                 for f in footer]
        return pi_box_text(lines, width=width, interior=interior, sgr=sgr)

    def _check(self, footer, want, width=69, status="idle",
               interior=None, sgr=False):
        got = pane_input.classify_visible_ansi(
            self._box(footer, width=width, interior=interior, sgr=sgr),
            agent_kind="pi", agent_status=status)
        self.assertEqual(got, want, (footer, width, status))

    def _with(self, base, row, idx, value):
        out = [list(x) for x in base]
        out[row][idx] = value
        return out

    def test_positive_five_fields_subsets_and_widths(self):
        changes = [(0, 1, "main +2"), (0, 3, "pi · demo"),
                   (1, 1, "R3.2M"), (1, 2, "4.5%/100K"),
                   (1, 3, "Demo 1.0 test · X...")]
        for idx, (r, c, value) in enumerate(changes):
            self._check(self._with([self.H0, self.M0], r, c, value),
                        self.EMPTY)
        for mask in range(32):
            rows = [list(self.H0), list(self.M0)]
            for i, (r, c, value) in enumerate(changes):
                if mask & (1 << i):
                    rows[r][c] = value
            for width in PI_BOX_WIDTHS:
                for status in ("idle", "done"):
                    with self.subTest(mask=mask, width=width, status=status):
                        self._check(rows, self.EMPTY, width=width,
                                    status=status)

    def test_positive_field_variants_and_combinations(self):
        positives = [
            self._with([self.H0], 0, 1, "feat/x +12"),
            self._with([self.H0], 0, 1, "main +999999"),
            self._with([self.H0], 0, 1, "a" * 64 + " +1"),
            self._with([self.H0], 0, 3, "pi · a"),
            self._with([self.H0], 0, 3, "pi · Demo2"),
            self._with([self.H0], 0, 3, "pi · " + "a" * 24),
            self._with([self.H0, self.M0], 1, 1, "W1K"),
            self._with([self.H0, self.M0], 1, 1, "A0.25M"),
            self._with([self.H0, self.M0], 1, 1, "Z999999.99K"),
            self._with([self.H0, self.M0], 1, 2, "0%/1K"),
            self._with([self.H0, self.M0], 1, 2, "100%/1M"),
            self._with([self.H0, self.M0], 1, 2, "99.9%/2.5M"),
            self._with([self.H0, self.M0], 1, 3, "Demo 1.0 test · Xy"),
            self._with([self.H0, self.M0], 1, 3, "Demo2 12.3 beta · A7..."),
            self._with([self.H0, self.M0], 1, 3,
                       "a" * 16 + " 123.456 " + "b" * 16
                       + " · " + "c" * 16 + "..."),
            [self.H1],
            [self.M1],
            [self.H1, self.M0],
            [self.H0, self.M1],
            [["…it", "pi · demo"], ["R3.2M", "4.5%/100K"]],
            [["…demo", "pi · demo"], ["↑1K ↓2K", "3K/1M", "▄4%"]],
            [["…demo", "main +2", "pi · demo"], ["3K/1M", "▄4%"]],
            [self.H0, ["↑1.2K ↓340", "R3.2M", "4.5%/100K",
                       "Demo 1.0 test · X..."]],
            [self.H0, ["↑0 ↓0", "3K/1M", "▄4%", "10s"]],
        ]
        for idx, footer in enumerate(positives):
            with self.subTest(idx=idx, footer=footer):
                for width in (24, 69):
                    self._check(footer, self.EMPTY, width=width)
        self.assertEqual(
            pane_input.classify_visible_ansi(
                PI_BOX_P3, agent_kind="pi", agent_status="idle"),
            self.EMPTY)
        old24 = (["─" * 24, " " * 24, "─" * 24,
                  "…it | wG:t1:p1 | pi", "49.9M/1.3M|▄44%|..."])
        self.assertEqual(
            pane_input.classify_visible_ansi(
                "\n".join(old24) + "\n",
                agent_kind="pi", agent_status="idle"),
            self.EMPTY)
        for footer in (
                [["…demo", "section", "pi · demo"]],
                [["…demo", "main +2", "pi · demo"]],
                [self.M1[:3]],
                [self.M1[1:]],
        ):
            self._check(footer, self.EMPTY)

    def test_positive_separator_sgr_and_f_nbsp_variants(self):
        for style in ("none", "nbsp"):
            h = pi_join(self.H1, style)
            m = pi_join(self.M1, style)
            self.assertEqual(
                pane_input.classify_visible_ansi(
                    pi_box_text([h, m]), agent_kind="pi",
                    agent_status="idle"), self.EMPTY)
        nbsp_h = [self.H1[0], "main\xa0+2", self.H1[2],
                  "pi\xa0·\xa0demo"]
        nbsp_m = ["↑1K\xa0↓2K", self.M1[1], self.M1[2],
                  "Demo\xa01.0\xa0test\xa0·\xa0X..."]
        self._check([nbsp_h, nbsp_m], self.EMPTY)
        sgr_h = " | ".join("\x1b[0m" + x + "\x1b[0m" for x in self.H1)
        sgr_m = " | ".join("\x1b[0m" + x + "\x1b[0m" for x in self.M1)
        self.assertEqual(
            pane_input.classify_visible_ansi(
                pi_box_text([sgr_h, sgr_m]), agent_kind="pi",
                agent_status="idle"), self.EMPTY)

    def test_negative_header_metrics_and_e_rows(self):
        bad = []
        for value in ("main+2", "main + 2", "main +0", "main +02",
                      "feat/x +12 -3", "main  +2  -1", "main *",
                      "main! +2", "main +1234567", "a" * 65 + " +1"):
            bad.append(self._with([self.H0], 0, 1, value))
        bad.append(self._with([self.H0, self.M0], 0, 2, "section +2"))
        for value in ("PI · a", "pi ·demo", "pi· demo", "pi ·",
                      "pi · my_label", "pi · v1.2", "pi · a b",
                      "pi · demo · more", "pi · " + "a" * 25):
            bad.append(self._with([self.H0], 0, 3, value))
        for value in ("12K", "1.5G", "900", "3.2M", "r3K", "RR1K",
                      "R3", "R3.K", "R1K/2M", "R1.234K", "R1234567K"):
            bad.append(self._with([self.H0, self.M0], 1, 1, value))
        for value in ("4.5% / 100K", "4.5%/100K/200K", "▄4.5%",
                      "▄4%/1K", "4%", "4.5%/", "100.1%/1M", "-1%/1K",
                      "4.55%/1M"):
            bad.append(self._with([self.H0, self.M0], 1, 2, value))
        for value in ("Demo · X", "X...", "1m 20s", "⏱ 12s",
                      "Demo 1.0 test · ...", "Demo 1.0 test · X…",
                      "Demo 1.0 test · X... more", "a" * 17 + " 1.0 b · C",
                      "Demo 1 test · X", "Demo 1..0 test · X",
                      "Demo 1.0 test · X · Y", "Demo 1.0 test ·"):
            bad.append(self._with([self.H0, self.M0], 1, 3, value))
        for footer in bad:
            with self.subTest(footer=footer):
                self._check(footer, self.UNKNOWN)

    def test_negative_rows_tail_geometry_and_content(self):
        h0 = " | ".join(self.H0)
        h1 = " | ".join(self.H1)
        m0 = " | ".join(self.M0)
        m1 = " | ".join(self.M1)
        malformed = [
            ["..."], ["…"], ["… | pi"],
            [h0, "↑1K ↓2K | ▄4% | 10s"],
            [h0, "↑1K ↓2K | 3K/1M | 10s"],
            ["…demo |  | section | pi"],
            [h0 + " |"],
            [m1 + " |"],
            [h1, "↑1K ↓2K | R3.2M", "4.5%/100K | Demo"],
            [m1, h1], [h0, h1], [h1, h1], [m1, m1],
            [h1, m1, "extra"],
            [h1, "esc to cancel"],
            [h1, "DRAFT | esc to cancel"],
            [h1, "Update available for the draft"],
            [h1, "\x1b[38;5;8mfree gray\x1b[0m"],
            [h1, "↑1K ↓2K | R3.2M | 4.5%/100K | ordinary sentence"],
        ]
        for footer in malformed:
            with self.subTest(footer=footer):
                self.assertEqual(
                    pane_input.classify_visible_ansi(
                        pi_box_text(footer), agent_kind="pi",
                        agent_status="idle"),
                    self.UNKNOWN, footer)
        for interior in (">", "❯", "draft", "…demo | pi",
                         "\x1b[38;5;8mgray\x1b[0m \x1b[38;2;248;248;242mtext\x1b[0m"):
            self._check([self.H1, self.M1], self.DRAFT, interior=interior)
        self._check([self.H1, self.M1], self.UNKNOWN,
                    interior="\x1b[38;5;8mplain gray\x1b[0m")
        self._check([self.H1, self.M1], self.UNKNOWN,
                    interior="\x1b[31;1Hbroken")
        self._check([self.H1, self.M1], self.APPROVAL, status="blocked")
        for extra in ("Do you want to proceed?", "[Y/n]", "Enter to confirm"):
            self._check([self.H1, self.M1, extra], self.APPROVAL)
        h1 = " | ".join(self.H1)
        for text in (
                "\n".join(["─" * 24, " " * 24, "─" * 23, h1]) + "\n",
                "\n".join(["─" * 69, " " * 69, "second line", "─" * 69,
                            h1]) + "\n"):
            self.assertEqual(
                pane_input.classify_visible_ansi(
                    text, agent_kind="pi", agent_status="idle"),
                self.UNKNOWN)

    def test_positive_slot_breakage_and_trailing_pipe(self):
        lines = [self.H1, self.M1]
        base = [list(x) for x in lines]
        for row, slots in enumerate(base):
            for idx in range(len(slots)):
                bad = [list(x) for x in base]
                bad[row].insert(idx, "")
                self._check(bad, self.UNKNOWN)
            bad = [list(x) for x in base]
            bad[row].append("")
            self._check(bad, self.UNKNOWN)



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
