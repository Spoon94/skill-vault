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
            ["…demo | main | section | pi extra"],
            ["…demo | main | section |"],
            ["…demo | main | || pi"],
            ["…demo | main |  | pi"],
            ["…demo | main section | pi"],
            ["… | pi"],
            ["...demo | pi"],
            ["demo | pi"],
            ["… demo | pi"],
            ["| …demo | pi"],
            ["…demo | main | section", "pi"],
        ]
        bad_metrics = [
            "↑1K ↓2K | 3K/ | ▄4%",
            "3K/1M ▄4%",
            "↑1K ↓2K | 3K/1M | ▄4% | ...x",
            "↑1K ↓2K | 3K/1M | ... | ▄4%",
            "↑1K ↓2K | ... | 3K/1M | ▄4%",
            "↑1K ↓2K | 3K/1M | ▄4% | 10s |",
            "| ↑1K ↓2K | 3K/1M | ▄4%",
        ]
        for line in bad_headers:
            self._unknown(pi_box_text(line))
        for line in bad_metrics:
            self._unknown(pi_box_text([PI_FULL_R4, line]))
        bad_sequences = [
            [PI_FULL_R4, "esc to cancel"],
            [PI_FULL_R4, "DRAFT | esc to cancel"],
            [PI_FULL_R4, "Update available for the draft"],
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

    def test_migrated_display_footer_values_accepted(self):
        accepted_headers = [
            ["…demo | main | section | p"],
            ["…demo | main | section | pi..."],
            ["…demo | main | section | PI"],
            ["…demo | 名字 | pi"],
            ["/abs/path/pull.py | pi"],
            ["…demo | main | section | pi | extra"],
        ]
        accepted_metrics = [
            "↓2K ↑1K | 3K/1M | ▄4% | 10s",
            "↑1K | 3K/1M | ▄4% | 10s",
            "↓2K ↑1K | 3K/1M | ▄4%",
            "↑ 1K ↓2K | 3K/1M | ▄4%",
            "↑1K↓2K | 3K/1M | ▄4%",
            "↑1K ↓ 2K | 3K/1M | ▄4%",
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
            "3K/1M | ↑1K ↓2K | ▄4%",
            "↑1K ↓2K 3K/1M | ▄4%",
            "↑1K ↓2K | 3K/1M | ▄4% | 10s extra",
            "↑1K ↓2K | 3K/1M | ▄4% | 10s | extra",
        ]
        accepted_sequences = [
            [PI_FULL_M4, PI_FULL_R4],
            ["…demo | pi", "…it | wG:t1:p1 | pi"],
        ]
        for line in accepted_headers:
            with self.subTest(line=line):
                self._empty(pi_box_text(line))
        for line in accepted_metrics:
            with self.subTest(line=line):
                self._empty(pi_box_text([PI_FULL_R4, line]))
        for footer in accepted_sequences:
            with self.subTest(footer=footer):
                self._empty(pi_box_text(footer))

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
        for line in [base_metrics[-1]]:
            with self.subTest(line=line, mutation="truncate"):
                self._unknown(pi_box_text([line[:-1]]))
        for line in base_headers + [base_metrics[-1]]:
            with self.subTest(line=line, mutation="suffix"):
                self._unknown(pi_box_text([line + " x"]))
        for line in base_headers + base_metrics:
            with self.subTest(line=line, mutation="empty-insert"):
                slots = line.split("|")
                self._unknown(pi_box_text([" | ".join(slots[:1] + [""]
                                                      + slots[1:])]))
            with self.subTest(line=line, mutation="trailing-pipe"):
                self._unknown(pi_box_text([line + " |"]))
        for line in base_metrics:
            slots = [s.strip() for s in line.split("|")]
            for idx in range(len(slots)):
                with self.subTest(line=line, idx=idx, mutation="empty-field"):
                    bad = list(slots)
                    bad[idx] = ""
                    self._unknown(pi_box_text([" | ".join(bad)]))

    def test_migrated_display_single_point_variants_accepted(self):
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
        ]
        for line in base_headers + base_metrics:
            with self.subTest(line=line, mutation="truncate"):
                self._empty(pi_box_text([line[:-1]]))
        for line in base_metrics:
            with self.subTest(line=line, mutation="suffix"):
                self._empty(pi_box_text([line + " x"]))
        for slots in list(PI_HEADER_SLOTS.values()):
            line = " | ".join(slots)
            with self.subTest(line=line, mutation="bad-field"):
                bad = list(slots)
                bad[-1] = "p"
                self._empty(pi_box_text([" | ".join(bad)]))
            with self.subTest(line=line, mutation="reverse"):
                self._empty(pi_box_text([" | ".join(reversed(slots))]))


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
        for value in ("main + 2", "main *", "main! +2"):
            bad.append(self._with([self.H0], 0, 1, value))
        for value in ("PI · a", "pi ·", "pi · a b"):
            bad.append(self._with([self.H0], 0, 3, value))
        for value in ("4.5% / 100K", "4.5%/"):
            bad.append(self._with([self.H0, self.M0], 1, 2, value))
        for value in ("Demo · X", "Demo 1.0 test · X... more",
                      "Demo 1.0 test ·"):
            bad.append(self._with([self.H0, self.M0], 1, 3, value))
        for footer in bad:
            with self.subTest(footer=footer):
                self._check(footer, self.UNKNOWN)

    def test_migrated_display_extended_footer_accepted(self):
        accepted = []
        for value in ("main+2", "main +0", "main +02",
                      "feat/x +12 -3", "main  +2  -1", "main +1234567",
                      "a" * 65 + " +1"):
            accepted.append(self._with([self.H0], 0, 1, value))
        accepted.append(self._with([self.H0, self.M0], 0, 2, "section +2"))
        for value in ("pi ·demo", "pi· demo", "pi · my_label",
                      "pi · v1.2", "pi · demo · more", "pi · " + "a" * 25):
            accepted.append(self._with([self.H0], 0, 3, value))
        for value in ("12K", "1.5G", "900", "3.2M", "r3K", "RR1K",
                      "R3", "R3.K", "R1K/2M", "R1.234K", "R1234567K"):
            accepted.append(self._with([self.H0, self.M0], 1, 1, value))
        for value in ("4.5%/100K/200K", "▄4.5%", "▄4%/1K", "4%",
                      "100.1%/1M", "-1%/1K", "4.55%/1M"):
            accepted.append(self._with([self.H0, self.M0], 1, 2, value))
        for value in ("X...", "1m 20s", "⏱ 12s",
                      "Demo 1.0 test · ...", "Demo 1.0 test · X…",
                      "a" * 17 + " 1.0 b · C", "Demo 1 test · X",
                      "Demo 1..0 test · X", "Demo 1.0 test · X · Y"):
            accepted.append(self._with([self.H0, self.M0], 1, 3, value))
        for footer in accepted:
            with self.subTest(footer=footer):
                self._check(footer, self.EMPTY)

    def test_negative_rows_tail_geometry_and_content(self):
        h0 = " | ".join(self.H0)
        h1 = " | ".join(self.H1)
        m0 = " | ".join(self.M0)
        m1 = " | ".join(self.M1)
        malformed = [
            ["..."], ["…"], ["… | pi"],
            ["…demo |  | section | pi"],
            [h0 + " |"],
            [m1 + " |"],
            [h1, h1], [m1, m1],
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

    def test_migrated_display_tail_layouts_accepted(self):
        h0 = " | ".join(self.H0)
        h1 = " | ".join(self.H1)
        m1 = " | ".join(self.M1)
        accepted = [
            [h0, "↑1K ↓2K | ▄4% | 10s"],
            [h0, "↑1K ↓2K | 3K/1M | 10s"],
            [h1, "↑1K ↓2K | R3.2M", "4.5%/100K | Demo"],
            [m1, h1], [h0, h1],
        ]
        for footer in accepted:
            with self.subTest(footer=footer):
                self._check(footer, self.EMPTY)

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



class TestPiRefinedFooter(unittest.TestCase):
    EMPTY = {"kind": "empty", "safe_to_send": True,
             "reason": "prompt_empty"}
    DRAFT = {"kind": "draft", "safe_to_send": False,
             "reason": "unsent_text"}
    UNKNOWN = {"kind": "unknown", "safe_to_send": False,
               "reason": "unverified_screen"}
    APPROVAL = {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    H0 = "…demo | main +2 | section | pi · demo"
    M0 = ("↑1.2M ↓30K | R12.3M | 12.3%/100K | "
          "Demo 1.0 test · X...")
    H1 = "…demo | main +2 | section | pi · 12h34m"
    M1 = ("↑1.2M ↓30K | R12.3M | 12.34%/100K | "
          "Examples V1.2 Alpha 1234 · Abc...")
    M2 = ("↑1.2M ↓30K | R12.3M | 12.34%/1.2M | "
          "Demo V1.2 Alpha · beta · abc")
    MW = (24, 69, 80, 112)

    def _check(self, lines, want, width=69, status="idle", interior=None,
               sgr=False):
        got = pane_input.classify_visible_ansi(
            pi_box_text(lines, width=width, interior=interior, sgr=sgr),
            agent_kind="pi", agent_status=status)
        self.assertEqual(got, want, (lines, width, status))

    def _replace(self, line, idx, value):
        slots = line.split(" | ")
        slots[idx] = value
        return " | ".join(slots)

    def _metric_with(self, metric, e=None, p=None, u=None):
        out = metric
        if u is not None:
            out = self._replace(out, 1, u)
        if p is not None:
            out = self._replace(out, 2, p)
        if e is not None:
            out = self._replace(out, 3, e)
        return out

    def test_fixed_screens_and_old_samples(self):
        for lines, width, status in (
                ([self.H0, self.M0], 69, "idle"),
                ([self.H1, self.M1], 69, "idle"),
                ([self.H1, self.M2], 69, "done"),
                ([self.H1], 69, "idle"),
                ([self.M1], 69, "done"),
                ([self.M2], 69, "idle"),
                (["…it | pi"], 23, "idle"),
                (["…demo | main | section | pi",
                  "↑1K ↓2K | 3K/1M | ▄4% | 10s"], 69, "done"),
                (["…demo | main +2 | section | pi · demo",
                  "↑1K ↓2K | R3.2M | 4.5%/100K | Demo 1.0 test · X..."],
                 69, "idle"),
        ):
            with self.subTest(lines=lines, width=width, status=status):
                self._check(lines, self.EMPTY, width=width, status=status)

    def test_masks_for_both_refined_metrics(self):
        for metric in (self.M1, self.M2):
            for mask in range(8):
                h = self._replace(self.H1, 3, "pi") if not mask & 4 else self.H1
                p = "12.34%" if mask & 2 else "12.3%"
                m = self._replace(metric, 2,
                                  metric.split(" | ")[2].replace("12.34%", p))
                if not mask & 1:
                    m = self._replace(m, 3, "10s")
                for width in self.MW:
                    for status in ("idle", "done"):
                        with self.subTest(metric=metric[:20], mask=mask,
                                          width=width, status=status):
                            self._check([h, m], self.EMPTY, width=width,
                                        status=status)

    def test_T_field_variants_and_duration_layers(self):
        for label in ("demo12", "a1b2", "v2", "12h34m", "1h2m", "34m",
                      "12h", "5m30s", "2d3h", "12h34m56s", "123h0m",
                      "00h00m", "7s", "90m", "999d23h59m59s"):
            t = "pi · " + label
            if label in ("7s", "90m", "999d23h59m59s"):
                t = "pi\xa0·\xa0" + label
            with self.subTest(label=label):
                self._check([self._replace(self.H1, 3, t), self.M1],
                            self.EMPTY)
        units = "dhms"
        seqs = [units[i:j] for i in range(4) for j in range(i + 1, 5)]
        self.assertEqual(len(seqs), 10)
        for seq in seqs:
            def build(values):
                return "".join(str(v) + u for v, u in zip(values, seq))
            min_vals = ["0"] + ["00"] * (len(seq) - 1)
            max_vals = ["999"] + [("23" if u == "h" else "59")
                                  for u in seq[1:]]
            for label in (build(min_vals), build(max_vals),
                          build(["1"] + ["2"] * (len(seq) - 1))):
                if seq != "d" and label == build(
                        ["1"] + ["2"] * (len(seq) - 1)):
                    # overflow subsequent segment instead of valid layer
                    continue
                with self.subTest(seq=seq, label=label):
                    self._check([self._replace(self.H1, 3,
                                               "pi · " + label), self.M1],
                                self.EMPTY)

    def test_migrated_display_duration_variants_accepted(self):
        for label in ("1h 2m", "12", "12h34m extra", "000h", "1000h",
                      "1d24h", "1h60m", "1m60s", "1h2s", "2m1h",
                      "1h1h", "2w", "1H", "+1h", "1.5h"):
            with self.subTest(label=label):
                self._check([self._replace(self.H1, 3, "pi · " + label),
                             self.M1], self.EMPTY)
        units = "dhms"
        seqs = [units[i:j] for i in range(4) for j in range(i + 1, 5)]
        for seq in seqs:
            def build(values):
                return "".join(str(v) + u for v, u in zip(values, seq))
            max_vals = ["999"] + [("23" if u == "h" else "59")
                                  for u in seq[1:]]
            label = "1000" + seq[0] + build(max_vals[1:])
            with self.subTest(seq=seq, label=label):
                self._check([self._replace(self.H1, 3,
                                           "pi · " + label), self.M1],
                            self.EMPTY)
            if len(seq) > 1:
                overflow = "0" + seq[0] + ("24" if seq[1] == "h"
                                           else "60") + seq[1]
                with self.subTest(seq=seq, label=overflow):
                    self._check([self._replace(self.H1, 3,
                                               "pi · " + overflow),
                                 self.M1], self.EMPTY)
                rev = "2" + seq[1] + "1" + seq[0]
                with self.subTest(seq=seq, label=rev):
                    self._check([self._replace(self.H1, 3,
                                               "pi · " + rev), self.M1],
                                self.EMPTY)

    def test_P_field_variants_and_precision_layers(self):
        for p in ("12.34%/100K", "0.05%/1K", "100.00%/1M",
                  "99.99%/999.99K", "12.34%/1M", "12.3%/100K",
                  "12%/100K", "3.5%/2.5M", "0.00%/1M", "100.0%/2K",
                  "100.00%/999999.99M"):
            with self.subTest(p=p):
                self._check([self.H1, self._metric_with(self.M1, p=p)],
                            self.EMPTY)
        self._check([self.H1, self._metric_with(self.M1, u="W1K",
                                                p="4.55%/1M")], self.EMPTY)
        for uname, u, prefixed in (("old", "3K/1M", False),
                                   ("prefixed", "R12.3M", True)):
            for dec in range(4):
                for intval in (0, 99, 100, 101):
                    for unit in ("K", "M", None):
                        frac = ("0" if intval == 100 else "5") * dec
                        pct = str(intval) + (("." + frac) if dec else "")
                        q = ("1" + unit) if unit else "1"
                        p = pct + "%/" + q
                        ok = (intval in (0, 99, 100)
                              and (dec <= 1 or (dec == 2 and prefixed))
                              and unit is not None)
                        if not ok:
                            continue
                        with self.subTest(u=uname, dec=dec, intval=intval,
                                          unit=unit):
                            self._check(
                                [self.H1, self._metric_with(self.M1, u=u, p=p)],
                                self.EMPTY)

    def test_migrated_display_percentage_variants_accepted(self):
        for p in ("1.234%/1K", "12.34%/100", "01.23%/1K",
                  "100.01%/1M", "101%/1M", ".34%/1M", "1.%/1K",
                  "12.34%/1G", "▄12.34%/1M", "12.34% /1M",
                  "12.34%/1M/2K"):
            with self.subTest(p=p):
                self._check([self.H1, self._metric_with(self.M1, p=p)],
                            self.EMPTY)
        self._check([self.H1, self._metric_with(self.M1, u="3K/1M",
                                                p="4.55%/1M")], self.EMPTY)
        for uname, u, prefixed in (("old", "3K/1M", False),
                                   ("prefixed", "R12.3M", True)):
            for dec in range(4):
                for intval in (0, 99, 100, 101):
                    for unit in ("K", "M", None):
                        frac = ("0" if intval == 100 else "5") * dec
                        pct = str(intval) + (("." + frac) if dec else "")
                        q = ("1" + unit) if unit else "1"
                        p = pct + "%/" + q
                        ok = (intval in (0, 99, 100)
                              and (dec <= 1 or (dec == 2 and prefixed))
                              and unit is not None)
                        if ok:
                            continue
                        with self.subTest(u=uname, dec=dec, intval=intval,
                                          unit=unit):
                            self._check(
                                [self.H1, self._metric_with(self.M1, u=u, p=p)],
                                self.EMPTY)

    def test_E_field_variants_and_versioned_layers(self):
        positives = [
            "Examples V1.2 Alpha 1234 · Abc...",
            "Demo V1.2 Alpha · beta · abc",
            "Demo V1.2 Alpha 1234 · beta",
            "Demo V1.2 · abc",
            "Examples V1.2 Alpha 1234 · Abc",
            "Demo V1.2.3 Alpha · beta · abc",
            "Demo V10.20.30 Alpha · beta · abc",
            "Demo v1.2 Alpha · beta · abc",
            "Demo V1.2 Alpha · beta · abc...",
            "Demo V1.2 Alpha · abc...",
            "Demo V1.2 Alpha · a",
            "A1 v2.0 42 · B2",
            "App V3.12.1 007 Fast RC2 · foo · bar...",
            "A V0.1 · X",
        ]
        for e in positives:
            with self.subTest(e=e):
                self._check([self.H1, self._metric_with(self.M1, e=e)],
                            self.EMPTY)
        for e in ("Demo V1.2 Alpha 1234 Beta · abc",
                  "Demo V1.2 Alpha 1234 · a b c · abc",
                  "this is a plain sentence", "Demo · X",
                  "A V1.2 B C D · e", "A V1.2 · beta... · abc",
                  "A V1.2 · b....", "A V1.2 · b... draft",
                  "A V1.2 · b c", "A V1.2 ·",
                  "A V1.2 · b extra"):
            with self.subTest(e=e):
                self._check([self.H1, self._metric_with(self.M1, e=e)],
                            self.UNKNOWN)
        e63 = "a" * 16 + " V123.456.789 " + "b" * 16 + " · " + "c" * 11 + "..."
        self.assertEqual(len(e63), 63)
        self._check([self.H1, self._metric_with(self.M1, e=e63)],
                    self.EMPTY)
        W = ("Alpha", "Beta")
        for prefix in ("V", "v"):
            for segs in (2, 3):
                version = prefix + ".".join(str(i + 1) for i in range(segs))
                for wc in range(3):
                    for has_num in (False, True):
                        positions = range(wc + 1) if has_num else [None]
                        for pos in positions:
                            extras = list(W[:wc])
                            if has_num:
                                extras.insert(pos, "123")
                            left = " ".join(["Demo", version] + extras)
                            for rcount in (1, 2):
                                rights = ["x", "y"][:rcount]
                                for suffix in ("", "..."):
                                    e = (left + " · " + " · ".join(rights)
                                         + suffix)
                                    want = (self.UNKNOWN if wc >= 2
                                            else self.EMPTY)
                                    with self.subTest(e=e):
                                        self._check(
                                            [self.H1, self._metric_with(
                                                self.M1, e=e)], want)

    def test_migrated_display_versioned_values_accepted(self):
        for e in ("Demo V1 Alpha · beta · abc",
                  "Demo V1.2 Alpha 1234 · beta · gamma · abc",
                  "a" * 17 + " V1.2 Alpha · abc",
                  "Demo V1.2 Alpha · " + "b" * 17,
                  "Demo 1.0 test · X · Y",
                  "Demo V1.2.3.4 · a", "Demo V1234.2 · a",
                  "A V1.2 1 2 · b", "A V1.2 1234567 · b",
                  "A V1.2 · b…",
                  "A V1.2 · 123", "A V1.2·b"):
            with self.subTest(e=e):
                self._check([self.H1, self._metric_with(self.M1, e=e)],
                            self.EMPTY)
        e64 = "a" * 16 + " V123.456.789 " + "b" * 16 + " · " + "c" * 12 + "..."
        self.assertEqual(len(e64), 64)
        self._check([self.H1, self._metric_with(self.M1, e=e64)],
                    self.EMPTY)

    def test_spacing_sgr_negative_rows_and_states(self):
        h1_slots = self.H1.split(" | ")
        m1_slots = self.M1.split(" | ")
        h1_nbsp = h1_slots[:3] + ["pi\xa0·\xa012h34m"]
        m1_nbsp = ["↑1.2M\xa0↓30K", "R12.3M", "12.34%/100K",
                   "Examples\xa0V1.2\xa0Alpha\xa01234\xa0·\xa0Abc..."]
        for h, m in ((self.H1, self.M1), (pi_join(h1_slots, "none"),
                                         pi_join(m1_slots, "none")),
                     (pi_join(h1_nbsp, "nbsp"), pi_join(m1_nbsp, "nbsp"))):
            self._check([h, m], self.EMPTY)
        sgr = "\x1b[0m"
        sh = " | ".join(sgr + x + sgr for x in h1_slots)
        sm = " | ".join(sgr + x + sgr for x in m1_slots)
        self._check([sh, sm], self.EMPTY)
        bad_lines = [
            [self.H1, self.M1 + " |"],
            [self.H1, self.H1],
            [self.H1, self.M1, "extra"],
            [self.H1, self.M1, "esc to cancel"],
            [self.H1, self.M1, "DRAFT | esc to cancel"],
        ]
        for lines in bad_lines:
            with self.subTest(lines=lines):
                self.assertEqual(
                    pane_input.classify_visible_ansi(
                        pi_box_text(lines), agent_kind="pi",
                        agent_status="idle"),
                    self.UNKNOWN, lines)
        for interior in (">", "❯", "draft", "…demo | pi",
                         "\x1b[38;5;8mgray\x1b[0m \x1b[38;2;248;248;242mtext\x1b[0m"):
            self.assertEqual(
                pane_input.classify_visible_ansi(
                    pi_raw_box(interior, [self.H1, self.M1]),
                    agent_kind="pi", agent_status="idle"),
                self.DRAFT)
        for status in ("working", "unknown", None):
            self.assertEqual(
                pane_input.classify_visible_ansi(
                    pi_box_text([self.H1, self.M1]),
                    agent_kind="pi", agent_status=status),
                self.UNKNOWN)
        for kind in (None, "claude"):
            self.assertEqual(
                pane_input.classify_visible_ansi(
                    pi_box_text([self.H1, self.M1]),
                    agent_kind=kind, agent_status="idle"),
                self.UNKNOWN)
        self.assertEqual(
            pane_input.classify_visible_ansi(
                pi_box_text([self.H1, self.M1]),
                agent_kind="pi", agent_status="blocked"),
            self.APPROVAL)
        for extra in ("Do you want to proceed?", "[Y/n]"):
            self.assertEqual(
                pane_input.classify_visible_ansi(
                    pi_box_text([self.H1, self.M1, extra]),
                    agent_kind="pi", agent_status="idle"),
                self.APPROVAL)



    def test_migrated_display_row_layouts_accepted(self):
        accepted = [
            [self.H1, self._replace(self.M1, 1, "12.34%/100K")],
            [self.H1, self._replace(self.M1, 2, "Examples V1.2 Alpha · Abc...")],
            [self.H1, self._replace(self.M1, 2, "▄4% ⏱1.5"),
             "Examples V1.2 Alpha · Abc..."],
            [self.H1, "↑1.2M ↓30K | R12.3M",
             "12.34%/100K | Examples V1.2 Alpha · Abc..."],
            [self.M1, self.H1],
        ]
        for lines in accepted:
            with self.subTest(lines=lines):
                self._check(lines, self.EMPTY)


class TestPiPrefixRevision(unittest.TestCase):
    EMPTY = {"kind": "empty", "safe_to_send": True,
             "reason": "prompt_empty"}
    UNKNOWN = {"kind": "unknown", "safe_to_send": False,
               "reason": "unverified_screen"}

    def _classify(self, tag, version_word, suffix=" · 12h34m",
                  state="done"):
        header = f"…demo | main +2 | section | {tag}{suffix}"
        metrics = ("↑1.2M ↓30K | R12.3M | 12.34%/1.2M | "
                   f"Demo {version_word} Alpha · beta · abc")
        text = "\n".join(["─" * 69, " " * 69, "─" * 69,
                            header, metrics]) + "\n"
        return pane_input.classify_visible_ansi(
            text, agent_kind="pi", agent_status=state)

    def _check_prefix(self, tag, prefix, suffix=" · 12h34m", state="done"):
        return self._classify(tag, prefix + "1.2", suffix, state)

    def test_three_architect_calls_with_full_dict(self):
        self.assertEqual(self._check_prefix("pi", "V"), self.EMPTY)
        self.assertEqual(self._check_prefix("pi", "Q"), self.EMPTY)
        self.assertEqual(self._check_prefix("ab", "V"), self.UNKNOWN)

    def test_version_prefix_uppercase_and_lowercase_matrix(self):
        uppercase = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        for state in ("idle", "done"):
            for prefix in uppercase:
                with self.subTest(state=state, prefix=prefix):
                    self.assertEqual(
                        self._check_prefix("pi", prefix, state=state),
                        self.EMPTY)
            with self.subTest(state=state, prefix="v"):
                self.assertEqual(self._check_prefix("pi", "v", state=state),
                                 self.EMPTY)

    def test_migrated_display_prefix_renderings_accepted(self):
        lowercase = "abcdefghijklmnopqrstuvwxyz"
        for state in ("idle", "done"):
            for prefix in list(lowercase.replace("v", "")) + [
                    "VV", "Qq", "Vv", "1", "", "Ｑ"]:
                with self.subTest(state=state, bad_prefix=prefix):
                    self.assertEqual(
                        self._check_prefix("pi", prefix, state=state),
                        self.EMPTY)

    def test_version_word_variants(self):
        for word in ("R001.02.3", "Z1.2", "v1.2"):
            for state in ("idle", "done"):
                with self.subTest(word=word, state=state):
                    self.assertEqual(
                        self._classify("pi", word, state=state), self.EMPTY)
        for word in ("Q 1.2",):
            for state in ("idle", "done"):
                with self.subTest(word=word, state=state):
                    self.assertEqual(
                        self._classify("pi", word, state=state), self.UNKNOWN)

    def test_migrated_display_version_word_renderings_accepted(self):
        for word in ("Q1", "Q1..2", "Q1.2.3.4", "Q1234.2"):
            for state in ("idle", "done"):
                with self.subTest(word=word, state=state):
                    self.assertEqual(
                        self._classify("pi", word, state=state), self.EMPTY)

    def test_title_prefix_shared_check_matrix(self):
        retained_by_suffix = {
            "": ["??", "p i", "pi x"],
            " · demo": ["ab", "PI", "pI", "Pi", "??", "正文", "xi",
                        "pxi", "p", "pix", "p i", "pi x", "pii", "xx"],
            " · 12h34m": ["ab", "PI", "pI", "Pi", "??", "正文", "xi",
                          "pxi", "p", "pix", "p i", "pi x", "pii", "xx"],
        }
        for state in ("idle", "done"):
            for suffix in ("", " · demo", " · 12h34m"):
                with self.subTest(state=state, tag="pi", suffix=suffix):
                    self.assertEqual(
                        self._classify("pi", "V1.2", suffix, state),
                        self.EMPTY)
                for tag in retained_by_suffix[suffix]:
                    with self.subTest(state=state, tag=tag, suffix=suffix):
                        self.assertEqual(
                            self._classify(tag, "V1.2", suffix, state),
                            self.UNKNOWN)

    def test_migrated_display_title_tag_renderings_accepted(self):
        accepted_by_suffix = {
            "": ["ab", "PI", "pI", "Pi", "00", "正文", "xi",
                 "pxi", "p", "pix", "pii", "xx"],
            " · demo": ["00"],
            " · 12h34m": ["00"],
        }
        for state in ("idle", "done"):
            for suffix in ("", " · demo", " · 12h34m"):
                for tag in accepted_by_suffix[suffix]:
                    with self.subTest(state=state, tag=tag, suffix=suffix):
                        self.assertEqual(
                            self._classify(tag, "V1.2", suffix, state),
                            self.EMPTY)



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


class TestClaudeGhostAndCodexBox(unittest.TestCase):
    EMPTY = {"kind": "empty", "safe_to_send": True,
             "reason": "prompt_empty"}
    DRAFT = {"kind": "draft", "safe_to_send": False,
             "reason": "unsent_text"}
    UNKNOWN = {"kind": "unknown", "safe_to_send": False,
               "reason": "unverified_screen"}
    PLACEHOLDER = {"kind": "placeholder", "safe_to_send": True,
                   "reason": "prompt_placeholder"}
    APPROVAL = {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    DIM = "\x1b[0m\x1b[2m"
    RESET = "\x1b[0m"

    def _dim(self, text):
        return self.DIM + text + self.RESET

    def _cc_top(self, label, width=49):
        if label is None:
            return "─" * width
        return "─" * (width - len(label) - 3) + " " + label + " ─"

    def _cc(self, ghost, label="agent", width=49, space="\xa0"):
        return (self._cc_top(label, width) + "\n❯" + space + ghost + "\n"
                + "─" * width + "\n")

    def _codex(self, inner, bg_sgr="48;2;65;67;78", footer=None,
               history=None, width=49):
        if footer is None:
            footer = ("  ~/repo | codex…",
                      "  ← for agents          ⚠ 1 warning · f2 to view")
        if history is None:
            history = ("› [TASK 112233445566] [ROLE worker]",)
        sgr = (self.RESET + "\x1b[38;2;248;248;242m\x1b[" + bg_sgr + "m")
        pad = sgr + " " * width + self.RESET + "\n"
        return "".join(
            list(history) + [pad, sgr + inner + self.RESET + "\n", pad]
            + [line + "\n" for line in footer])

    def _check(self, text, want, agent_kind, status="idle"):
        got = pane_input.classify_visible_ansi(
            text, agent_kind=agent_kind, agent_status=status)
        self.assertEqual(got, want, (agent_kind, status, text[:80]))

    def test_claude_ghost_positive_matrix(self):
        zh = self._cc(self._dim("运行 test_pane_input 确认结果…"),
                      label="agent")
        for status in ("idle", "done"):
            self._check(zh, self.PLACEHOLDER, "claude", status)
        en = self._cc(self._dim("Run the input tests and report back…"),
                      label=None)
        for status in ("idle", "done"):
            self._check(en, self.PLACEHOLDER, "claude", status)
        for length in (1, 20, 80, 160):
            self._check(self._cc(self._dim("x" * length)),
                        self.PLACEHOLDER, "claude")
        for label in ("agent", "work-1", "a_b.c:1/2#3", "W" * 32):
            self._check(self._cc(self._dim("继续修复并提交…"), label=label),
                        self.PLACEHOLDER, "claude")
        for width in (40, 60, 80):
            self._check(self._cc(self._dim("检查代码…"), width=width),
                        self.PLACEHOLDER, "claude")
        self._check(self._cc(self._dim("Ask anything…")),
                    self.PLACEHOLDER, "claude")
        empty = ("─" * 49 + "\n❯\xa0\n" + "─" * 49 + "\n")
        self._check(empty, self.EMPTY, "claude")

    def test_claude_ghost_rejections(self):
        good = self._cc(self._dim("hello…"))
        self._check(good, self.UNKNOWN, None)
        for kind in ("agy", "codex", "pi"):
            self._check(good, self.UNKNOWN, kind)
        self._check(good, self.UNKNOWN, "claude", "working")
        self._check(good, self.UNKNOWN, "claude", None)
        self._check(good, self.APPROVAL, "claude", "blocked")
        self._check(self._cc(self._dim("some ghost…"), space=" "),
                    self.UNKNOWN, "claude")
        self._check(self._cc("\x1b[0mhi\x1b[2m ghost\x1b[0m"),
                    self.DRAFT, "claude")
        self._check(self._cc("\x1b[38;2;120;120;120mhello\x1b[0m"),
                    self.UNKNOWN, "claude")
        self._check(self._cc("\x1b[2mfoo\x1b[0m \x1b[2mbar\x1b[0m"),
                    self.UNKNOWN, "claude")
        self._check(self._cc(self._dim("x" * 161)), self.UNKNOWN, "claude")
        ghost = self._dim("hello…")
        self._check("❯\xa0" + ghost + "\n" + "─" * 49 + "\n",
                    self.UNKNOWN, "claude")
        self._check("─" * 49 + "\n❯\xa0" + ghost + "\n",
                    self.UNKNOWN, "claude")
        self._check("─" * 30 + " agent ─\n❯\xa0" + ghost + "\n"
                    + "─" * 49 + "\n", self.UNKNOWN, "claude")
        self._check("─" * 38 + " my agent ─\n❯\xa0" + ghost + "\n"
                    + "─" * 49 + "\n", self.UNKNOWN, "claude")
        self._check("─" * 14 + " " + "a" * 33 + " ─\n❯\xa0" + ghost
                    + "\n" + "─" * 49 + "\n", self.UNKNOWN, "claude")
        approve_top = self._cc_top("approve", 49)
        self._check(approve_top + "\n❯\xa0" + ghost + "\n"
                    + "─" * 49 + "\n", self.APPROVAL, "claude")
        multiline = ("─" * 49 + "\n❯\xa0" + ghost + "\n"
                     + self._dim("more dim") + "\n" + "─" * 49 + "\n")
        self._check(multiline, self.UNKNOWN, "claude")
        multiline_draft = ("─" * 49 + "\n❯\xa0" + ghost + "\n"
                           + "more draft\n" + "─" * 49 + "\n")
        self._check(multiline_draft, self.DRAFT, "claude")
        self._check(self._cc(self._dim("Do you want to proceed? [y/N]")),
                    self.APPROVAL, "claude")
        self._check("❯\xa0history\n" + good, self.UNKNOWN, "claude")
        self._check(self._cc(self._dim("Ask anything extra")),
                    self.UNKNOWN, "claude")
        self._check(self._cc("写一段草稿"), self.DRAFT, "claude")

    def test_codex_box_positive_matrix(self):
        for status in ("idle", "done"):
            self._check(
                self._codex("› \x1b[2mAsk Codex to do anything\x1b[0m"),
                self.PLACEHOLDER, "codex", status)
        for inner in ("› ", "›   ", "› " + " " * 5):
            self._check(self._codex(inner), self.EMPTY, "codex")
        for suffix in ("…", "..."):
            self._check(
                self._codex("› \x1b[2mAsk Codex to do anything" + suffix
                            + "\x1b[0m"), self.PLACEHOLDER, "codex")
        self._check(self._codex("› \x1b[2mAsk Codex to do anything\x1b[0m",
                                footer=()), self.PLACEHOLDER, "codex")
        four = ("  ~repo | main", "  ? for shortcuts",
                "  ▆58% ⏱1.2s|model", "  Update available")
        self._check(self._codex(
            "› \x1b[2mAsk Codex to do anything\x1b[0m", footer=four),
            self.PLACEHOLDER, "codex")
        history = ("› [TASK 111111] a", "plain history text",
                   "› second history row")
        self._check(self._codex(
            "› \x1b[2mAsk Codex to do anything\x1b[0m", history=history),
            self.PLACEHOLDER, "codex")
        for sgr in ("48;2;30;40;50", "48;5;236", "47"):
            self._check(self._codex(
                "› \x1b[2mAsk Codex to do anything\x1b[0m", bg_sgr=sgr),
                self.PLACEHOLDER, "codex")
        tilde = ("  ~repo | codex…", "  ← for agents          ⚠ 1 warning · f2 to view")
        self._check(self._codex("› ", footer=tilde), self.EMPTY, "codex")
        ell = ("  ~repo | main…", "  ? for shortcuts…",
               "  ▆58% ⏱1.2s|model…")
        self._check(self._codex("› ", footer=ell), self.EMPTY, "codex")

    def test_codex_box_rejections(self):
        bg = "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
        pad = bg + " " * 23 + "\x1b[0m\n"
        wrapped = (pad + bg + "› first line of long draft\x1b[0m\n"
                   + bg + "  wrapped second line\x1b[0m\n" + pad)
        self._check(wrapped, self.DRAFT, "codex")
        indented = (pad + bg + "› first line\x1b[0m\n"
                    + bg + "    second line\x1b[0m\n" + pad)
        self._check(indented, self.DRAFT, "codex")
        self._check("› \n~repo | codex\n", self.DRAFT, "codex")
        self._check(self._codex("› hello draft"), self.DRAFT, "codex")
        self._check(self._codex("› Ask Codex to do anything"),
                    self.DRAFT, "codex")
        self._check(
            self._codex("› \x1b[2mAsk Codex to do anything extra\x1b[0m"),
            self.DRAFT, "codex")
        self._check(self._codex("› \x1b[2msome ghost\x1b[0m"),
                    self.UNKNOWN, "codex")
        missing_top = (bg + "› \x1b[2mAsk Codex to do anything\x1b[0m"
                       + "\x1b[0m\n" + pad)
        self._check(missing_top, self.UNKNOWN, "codex")
        missing_bottom = (pad + bg + "› \x1b[2mAsk Codex to do anything"
                          + "\x1b[0m\x1b[0m\n")
        self._check(missing_bottom, self.UNKNOWN, "codex")
        two = self._codex("› ") + "\n" + self._codex("› ")
        self._check(two, self.UNKNOWN, "codex")
        for bad in ("  DRAFT", "  hello draft…", "  中文草稿",
                    "  some user typed text"):
            self._check(self._codex("› ", footer=(bad,)),
                        self.DRAFT, "codex")
        for bad in ("  · esc to cancel", "  [y/N]",
                    "  Do you want to proceed?", "  approve this"):
            self._check(self._codex("› ", footer=(bad,)),
                        self.UNKNOWN, "codex")
        five = tuple("  ~repo | codex" for _ in range(5))
        self._check(self._codex("› ", footer=five), self.UNKNOWN, "codex")
        self._check(self._codex("› ", footer=("  ~/repo | codex……",)),
                    self.UNKNOWN, "codex")
        self._check(self._codex("› "), self.UNKNOWN, "codex", "working")
        self._check(self._codex("› "), self.APPROVAL, "codex", "blocked")
        for kind in (None, "claude"):
            self._check(
                self._codex("› \x1b[2mAsk Codex to do anything\x1b[0m"),
                self.UNKNOWN, kind)

    def _bubble(self, text, bg_sgr="48;2;74;76;86", width=49):
        sgr = (self.RESET + "\x1b[1m\x1b[2m\x1b[38;2;248;248;242m"
               + "\x1b[" + bg_sgr + "m")
        return sgr + text.ljust(width)[:width] + self.RESET + "\n"

    def test_codex_shaded_history_bubble_positive(self):
        bubble = self._bubble("› [TASK 223344556677] [ROLE agent]")
        inner = "› \x1b[2mAsk Codex to do anything\x1b[0m"
        for status in ("idle", "done"):
            self._check(
                bubble + "\n" + self._codex(inner, history=()),
                self.PLACEHOLDER, "codex", status)
            self._check(
                bubble + self._codex(inner, history=()),
                self.PLACEHOLDER, "codex", status)
        self._check(bubble + "\n" + self._codex("› ", history=()),
                    self.EMPTY, "codex")
        self._check(bubble + self._codex("› ", history=()),
                    self.EMPTY, "codex")
        truncated = self._bubble(
            "› [TASK 223344556677] [ROLE agent | duty: work item 12")
        self._check(truncated + self._codex(inner, history=()),
                    self.PLACEHOLDER, "codex")

    def test_codex_shaded_history_bubble_rejections(self):
        bubble = self._bubble("› [TASK 223344556677] [ROLE agent]")
        two = (self._codex("› ", history=())
               + self._codex("› ", history=()))
        self._check(two, self.UNKNOWN, "codex")
        footer_bubble = self._codex(
            "› \x1b[2mAsk Codex to do anything\x1b[0m",
            history=()) + bubble
        self._check(footer_bubble, self.UNKNOWN, "codex")
        bg = "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
        pad = bg + " " * 23 + "\x1b[0m\n"
        wrapped = (pad + bg + "› first line of long draft\x1b[0m\n"
                   + bg + "  wrapped second line\x1b[0m\n" + pad)
        self._check(bubble + wrapped, self.DRAFT, "codex")
        narrow = pad + bg + "› \x1b[2mAsk Codex to do anyt\x1b[0m\n" + pad
        self._check(narrow, self.UNKNOWN, "codex")

    def test_claude_below_box_approval_and_top_border_history(self):
        top = self._cc_top("agent", 49)
        bot = "─" * 49
        ghost = self._dim("运行测试确认结果…")
        base = top + "\n❯\xa0" + ghost + "\n" + bot + "\n"
        cases = (
            ("direct", base + "Do you want to proceed? [y/N]\n",
             self.APPROVAL, "idle"),
            ("two_line",
             base + "Do you want to proceed?\n1. Yes  2. No\n",
             self.APPROVAL, "idle"),
            ("blank_then_confirm", base + "\nEnter to confirm\n",
             self.APPROVAL, "idle"),
            ("status_and_yn",
             base + "  ~/repo | main | cc\n  [y/N]\n",
             self.APPROVAL, "idle"),
            ("status_only", base + "  ~/repo | main | cc\n",
             self.PLACEHOLDER, "idle"),
            ("two_blank_isolation",
             base + "\n\nDo you want to proceed? [y/N]\n",
             self.PLACEHOLDER, "idle"),
            ("done", base + "Do you want to proceed? [y/N]\n",
             self.APPROVAL, "done"),
            ("blocked", base, self.APPROVAL, "blocked"),
        )
        for name, text, want, status in cases:
            with self.subTest(name=name):
                self._check(text, want, "claude", status)
        self._check(base, self.PLACEHOLDER, "claude")
        history = "Do you want to proceed? [y/N]\n✓ 1. Yes\n"
        self._check(history + base, self.PLACEHOLDER, "claude")
        pure = "─" * 49 + "\n❯\xa0" + ghost + "\n" + bot + "\n"
        self._check(history + pure, self.PLACEHOLDER, "claude")

    def test_codex_incomplete_shaded_box_rejected(self):
        bg = "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
        pad = bg + " " * 40 + "\x1b[0m\n"
        empty_mid = pad + "› \n" + pad
        placeholder_mid = (pad + "› \x1b[2mAsk Codex to do anything"
                           "\x1b[0m\n" + pad)
        self._check(empty_mid, self.UNKNOWN, "codex")
        self._check(placeholder_mid, self.UNKNOWN, "codex")
        self._check(pad + "› \n", self.UNKNOWN, "codex")
        self._check("› \n" + pad, self.UNKNOWN, "codex")
        for sgr in ("48;2;30;40;50", "48;5;236", "47"):
            colored = ("\x1b[0m\x1b[38;2;248;248;242m\x1b[" + sgr
                       + "m" + " " * 40 + "\x1b[0m\n")
            self._check(colored + "› \n" + colored,
                        self.UNKNOWN, "codex")
        full = self._codex(
            "› \x1b[2mAsk Codex to do anything\x1b[0m", history=())
        self._check(full, self.PLACEHOLDER, "codex")
        self._check(self._codex("› ", history=()), self.EMPTY, "codex")
        bubble = self._bubble("› [TASK 223344556677] [ROLE agent]")
        self._check(
            bubble + self._codex(
                "› \x1b[2mAsk Codex to do anything\x1b[0m", history=()),
            self.PLACEHOLDER, "codex")
        self._check("› \x1b[2mAsk Codex to do anything\x1b[0m...\n",
                    self.PLACEHOLDER, "codex")
        self._check("› \n", self.EMPTY, "codex")
        self._check(empty_mid, self.UNKNOWN, "codex", "working")
        self._check(empty_mid, self.UNKNOWN, "claude")

    def test_claude_box_finality_states(self):
        self._check(self._cc(self._dim("Ask") + " " + self._dim("anything")),
                    self.UNKNOWN, "claude")
        self._check(self._cc(self._dim("Ask anything…")),
                    self.PLACEHOLDER, "claude")
        self._check(self._cc(""), self.EMPTY, "claude")
        self._check(self._cc("\x1b[0mhello\x1b[0m"),
                    self.DRAFT, "claude")
        self._check(self._cc("\x1b[0mhi\x1b[2m ghost\x1b[0m"),
                    self.DRAFT, "claude")
        self._check(
            self._cc("\x1b[38;2;140;140;140mAsk anything\x1b[0m"),
            self.UNKNOWN, "claude")
        self._check(self._cc(self._dim("Ask anything extra")),
                    self.UNKNOWN, "claude")
        self._check("❯\n", self.EMPTY, "claude")
        self._check("❯ \x1b[2mAsk anything\x1b[0m\n",
                    self.PLACEHOLDER, None)

    def test_claude_paired_side_border_rest(self):
        top = self._cc_top("agent", 49)
        bot = "─" * 49

        def box(line):
            return top + "\n" + line + "\n" + bot + "\n"

        for bar in ("│", "┃", "║"):
            with self.subTest(bar=bar):
                self._check(box("❯\xa0" + bar), self.DRAFT, "claude")
        self._check(box("❯\xa0" + self._dim("运行测试…") + "│"),
                    self.DRAFT, "claude")
        self._check(box("│ ❯\xa0║"), self.DRAFT, "claude")
        self._check(box("│ ❯\xa0│ │"), self.DRAFT, "claude")
        self._check(box("│ ❯\xa0 │"), self.EMPTY, "claude")
        self._check(box("│ ❯\xa0" + self._dim("继续修复…") + " │"),
                    self.PLACEHOLDER, "claude")
        self._check(box("❯\xa0"), self.EMPTY, "claude")
        self._check("╭──────────╮\n│ ❯ \x1b[2mAsk anything\x1b[0m │\n"
                    "╰──────────╯\n", self.PLACEHOLDER, None)

    def test_codex_partial_middle_background_rejected(self):
        bg = "\x1b[0m\x1b[38;2;248;248;242m\x1b[48;2;65;67;78m"
        pad = bg + " " * 40 + "\x1b[0m\n"
        partial = (
            bg + "›\x1b[0m ",
            bg + "›\x1b[0m " + self._dim("Ask Codex to do anything"),
            bg + "› \x1b[0m" + self._dim("Ask Codex to do anything"),
            bg + "› \x1b[2mAsk\x1b[0m \x1b[2mCodex to do anything\x1b[0m",
            bg + "› \x1b[0m   ",
        )
        for mid in partial:
            with self.subTest(mid=mid[-20:]):
                self._check(pad + mid + "\n" + pad,
                            self.UNKNOWN, "codex")
        self._check(self._codex("› ", history=()), self.EMPTY, "codex")
        self._check(self._codex(
            "› \x1b[2mAsk Codex to do anything\x1b[0m", history=()),
            self.PLACEHOLDER, "codex")
        bubble = self._bubble("› [TASK 223344556677] [ROLE agent]")
        self._check(
            bubble + self._codex(
                "› \x1b[2mAsk Codex to do anything\x1b[0m", history=()),
            self.PLACEHOLDER, "codex")
        self._check("› \n", self.EMPTY, "codex")
        self._check("› \x1b[2mAsk Codex to do anything\x1b[0m...\n",
                    self.PLACEHOLDER, "codex")
        self._check(CODEX_PLACEHOLDER, self.PLACEHOLDER, None)

    def test_codex_shaded_placeholder_scope(self):
        known = "Ask Codex to do anything"
        self._check(self._codex("› \x1b[2mAsk anything\x1b[0m",
                                history=()), self.UNKNOWN, "codex")
        self._check(self._codex("› \x1b[2mAsk anything…\x1b[0m",
                                history=()), self.UNKNOWN, "codex")
        self._check(self._codex("› Ask anything", history=()),
                    self.DRAFT, "codex")
        self._check(self._codex("› \x1b[2m" + known + "\x1b[0m",
                                history=()), self.PLACEHOLDER, "codex")
        self._check(self._codex("› \x1b[2m" + known + "…\x1b[0m",
                                history=()), self.PLACEHOLDER, "codex")
        self._check(self._codex("› \x1b[2m" + known + " extra\x1b[0m",
                                history=()), self.DRAFT, "codex")
        self._check(self._codex("› \x1b[2msome ghost\x1b[0m",
                                history=()), self.UNKNOWN, "codex")
        self._check("❯ \x1b[2mAsk anything\x1b[0m\n",
                    self.PLACEHOLDER, None)

    def _extended_codex_box(self):
        bg, reset = "\x1b[48;5;239m", "\x1b[0m"
        pad = bg + " " * 69 + reset + "\n"
        mid = (bg + "› \x1b[2mAsk Codex to do anything\x1b[22m"
               + " " * 43 + reset + "\n")
        return pad + mid + pad

    def test_codex_extended_path_footer(self):
        box = self._extended_codex_box()
        path = ("~/workspace/" + "x" * 24
                + " | sample +2 | x1A | codex ·…")
        usage = ("↑123K ↓45K | AB12.34% | 1.23%/100K | TIME 1.2s"
                 " | ABC-1.2 Alpha ·…")
        keys = "← for agents · ? for shortcuts"
        for footer in ([], [path], [usage], [path, usage, keys]):
            with self.subTest(footer=len(footer)):
                self._check(box + "\n".join(footer) + "\n",
                            self.PLACEHOLDER, "codex")
        positives = (
            "~/workspace/a | sample | codex",
            "~/workspace/a | feat/a-b_1 | ab12 | codex…",
            "~/workspace/a | sample +0 | w2:p9 | codex",
            "~/workspace/a | main +12 | ab12 | codex …",
        )
        for line in positives:
            with self.subTest(line=line):
                self._check(box + line + "\n",
                            self.PLACEHOLDER, "codex")
        negatives = (
            "~/workspace/a | sample -1 | x1A | codex",
            "~/workspace/a | sample +2 | draft | codex",
            "~/workspace/a | sample | x1A | codex extra",
            "~/workspace/a | sample | x1A",
            "~/workspace/a | sample | x1A | codex | extra",
        )
        for line in negatives:
            with self.subTest(line=line):
                self._check(box + line + "\n", self.DRAFT, "codex")
        bg, reset = "\x1b[48;5;239m", "\x1b[0m"
        self._check(box + "\n" + bg + path + reset + "\n",
                    self.UNKNOWN, "codex")
        self._check(box + path + "\nfree text draft\n",
                    self.DRAFT, "codex")
        self._check(box + path + "\nDo you want to proceed? [y/N]\n",
                    self.UNKNOWN, "codex")

    def test_codex_extended_usage_footer(self):
        box = self._extended_codex_box()
        positives = (
            "↑123K ↓45K | AB12.34% | 1.23%/100K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑123K ↓45.67K | AB12.34% | 1.23%/100K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑1.2K ↓300 | A1.2% | 5.5%/1.5M | T 0.5s | A1.2 B",
            "↑123.45M ↓45.67K | ABC99.99% | 12.5%/999K | TIME 12.34s"
            " | XYZ-12.34 Beta Q2 ·…",
            "↑500 ↓1200 | ABCD100% | 100%/100K | T 0s | ABC-1.2.3",
        )
        for line in positives:
            with self.subTest(line=line):
                self._check(box + line + "\n",
                            self.PLACEHOLDER, "codex")
        negatives = (
            "↑123K ↓45K | AB101% | 1.23%/100K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑123K ↓45K | AB100.01% | 1.23%/100K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑123K ↓45K | AB12% | 100.01%/100K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑123K ↓45K | AB12.345% | 1.23%/100K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑123K ↓45K | AB12% | 1.234%/100K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑123K ↓45K | AB12% | 1.2%/0K | TIME 1.2s"
            " | ABC-1.2 Alpha ·…",
            "↑123K ↓45K | AB12% | 1.2%/10K | TIME 1.2s"
            " | plain free words",
            "↑123K ↓45K | AB12% | 1.2%/10K | TIME 1.2s"
            " | A1.2 B C D E",
            "↑123K ↓45K | AB12% | 1.2%/10K | TIME 1.2s",
            "↑123K ↓45K | AB12% | 1.2%/10K | TIME 1.2s | A1.2 B | extra",
            "↑123K ↓45K | AB12% | 1.2%/10K | TIME 90000s | ABC-1.2",
        )
        for line in negatives:
            with self.subTest(line=line):
                self._check(box + line + "\n", self.DRAFT, "codex")


class TestPiEditorFooterDecoupling(unittest.TestCase):
    EMPTY = {"kind": "empty", "safe_to_send": True,
             "reason": "prompt_empty"}
    DRAFT = {"kind": "draft", "safe_to_send": False,
             "reason": "unsent_text"}
    UNKNOWN = {"kind": "unknown", "safe_to_send": False,
               "reason": "unverified_screen"}
    APPROVAL = {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    LITERALS = (
        "λ=warm │ ◇7 │ dev",
        "Δ9 · ◌2 · 缓存",
        "mode=quiet    q=3",
        "✦7 | sync=off | ⌁42",
        "栈=轻量  风向=北",
    )

    def _classify(self, text, status="idle"):
        return pane_input.classify_visible_ansi(
            text, agent_kind="pi", agent_status=status)

    def _box(self, footer=(), width=64, interior=None, sgr=False):
        return pi_box_text(list(footer), width=width, interior=interior,
                           sgr=sgr)

    def _assert_kind(self, text, want, status="idle"):
        got = self._classify(text, status)
        self.assertEqual(got, want, (status, text[:160]))

    def test_pi_footer_invariance(self):
        footers = (
            (),
            ("…it | wG:t1:p1 | pi",),
            ("…demo | pi", "3K/1M | ▄4% | ..."),
            ("…demo | main | section | pi",
             "↑1K ↓2K | 3K/1M | ▄4% | 10s"),
            ("…demo | main +2 | section | pi · demo",
             "↑1K ↓2K | R3.2M | 4.5%/100K | Demo 1.0 test · X..."),
            ("…demo | main +2 | section | pi · 12h34m",
             "↑1.2M ↓30K | R12.3M | 12.34%/100K"
             " | Examples V1.2 Alpha 1234 · Abc..."),
            ("~/demo",),
            ("~/demo | dev",),
            ("~/demo | dev", "feat/…demo"),
            (self.LITERALS[0],),
            (self.LITERALS[1],),
            (self.LITERALS[2],),
            (self.LITERALS[3],),
            (self.LITERALS[4],),
            (self.LITERALS[0], self.LITERALS[1]),
            (self.LITERALS[0], self.LITERALS[1], self.LITERALS[2]),
            (self.LITERALS[0], self.LITERALS[1], self.LITERALS[2],
             self.LITERALS[3]),
            (self.LITERALS[4], self.LITERALS[3], self.LITERALS[2],
             self.LITERALS[1]),
            ("⏣ custom-widget v2 | ▪ 73", "zeta | eta | 0x2F"),
            ("⏣ nebula-7 | ▣ ▣ 88% | ⚡λ·φ | Ω-9",),
            ("⟨α⟩ β-γ · δ_ε (42) ⟨/⟩",),
            ("▒░▓ 17/99 | Δt=3.4 | Σ-Ω ·12",),
            ("main | ↑1↓2 +3 ~1 ✱2",),
            ("R3K | CH75.00% | CP1",),
            ("…demo | main +2 | section | pi · 12h34m",
             "↑1.2M ↓30K | R12.3M | 12.34%/1.2M | Demo V1.2 Alpha · beta",
             "status | 0x2F | extra4"),
        )
        for width in (23, 24, 25, 26, 64, 112):
            for status in ("idle", "done"):
                for interior in (None, "", " ", " " * width,
                                 "\xa0" * width):
                    for footer in footers:
                        with self.subTest(width=width, status=status,
                                          interior=repr(interior)[:8],
                                          footer=footer):
                            text = pi_box_text(list(footer), width=width,
                                               interior=interior)
                            self._assert_kind(text, self.EMPTY, status)
        for width in (24, 64, 112):
            for status in ("idle", "done"):
                for footer in (footers[0], footers[3], footers[10],
                               footers[16]):
                    with self.subTest(width=width, status=status,
                                      sgr=footer):
                        text = pi_box_text(list(footer), width=width,
                                           sgr=True)
                        self._assert_kind(text, self.EMPTY, status)

    def test_pi_editor_draft_grey_and_priority(self):
        footer = ("…demo | main | demo | pi",)
        drafts = (
            "x", "hello world", "中文草稿", "no side borders",
            "│", "┃", "║", ">", "❯", "…demo | pi",
            "\x1b[38;5;8mgray\x1b[0m \x1b[38;2;248;248;242mtext\x1b[0m",
        )
        for interior in drafts:
            for status in ("idle", "done"):
                with self.subTest(interior=interior, status=status):
                    text = pi_raw_box(interior, list(footer), width=64)
                    self._assert_kind(text, self.DRAFT, status)
        for interior in ("\x1b[38;5;8mplain gray\x1b[0m",
                         "\x1b[2mdim text\x1b[0m"):
            with self.subTest(interior=interior):
                text = pi_raw_box(interior, list(footer), width=64)
                self._assert_kind(text, self.UNKNOWN)
        bad_tail = "Select an option: Press 1 to continue"
        with self.subTest(priority="draft_over_tail"):
            text = pi_raw_box("draft", [bad_tail], width=64)
            self._assert_kind(text, self.DRAFT)
        with self.subTest(priority="draft_over_prose_tail"):
            text = pi_raw_box("draft",
                              ["some trailing terminal output text"],
                              width=64)
            self._assert_kind(text, self.DRAFT)
        with self.subTest(priority="approval_over_draft"):
            text = pi_raw_box("Do you want to proceed? [y/N]",
                              [bad_tail], width=64)
            self._assert_kind(text, self.APPROVAL)
        conflict = "─" * 64
        with self.subTest(priority="border_conflict_over_draft"):
            text = pi_raw_box("draft", [conflict], width=64)
            self._assert_kind(text, self.UNKNOWN)
        with self.subTest(priority="approval_over_border_conflict"):
            text = pi_raw_box(" ", [conflict,
                                    "Do you want to proceed? [y/N]"],
                              width=64)
            self._assert_kind(text, self.APPROVAL)

    def test_pi_approval_regions(self):
        box = pi_box_text(["…demo | main | demo | pi",
                           "20K/10K | ▄30%"], width=64)
        approval_cases = (
            box + "Do you want to proceed? [y/N]\n",
            box + "Do you want to proceed?\n❯ 1. Yes\n  2. No\n",
            box + "\nDo you want to proceed? [y/N]\n",
            box + "status | Do you want to proceed? [y/N] | info\n",
            box + "> old prompt\nDo you want to proceed? [y/N]\n",
            box + "是否允许\n",
            box + "是否批准\n",
            box + "按回车确认\n",
            box + "Confirm Y / N\n",
            box + "a1 | b2\nc3 | d4\ne5 | f6\ng7 | h8\n"
                  "Do you want to proceed? [y/N]\n",
            "Do you want to proceed?\n❯ 1. Yes\n  2. No\n" + box,
            "❯ 1. Yes\n  2. No\n" + box,
            "Do you want to proceed?\n❯ 1. Yes\n" + box,
            "Do you want to proceed?\n❯ 1. Yes\n  2. No\n\n" + box,
            "Do you want to proceed? [y/N]\n" + " " * 64 + "\n"
            + "─" * 64 + "\n…demo | main | demo | pi\n",
            pi_raw_box("Do you want to proceed? [y/N]",
                       ["…demo | main | demo | pi"], width=64),
        )
        for idx, text in enumerate(approval_cases):
            with self.subTest(idx=idx):
                self._assert_kind(text, self.APPROVAL)
        history_cases = (
            "Do you want to proceed? [y/N]\n✓ 1. Yes\n" + box,
            "Do you want to proceed? [y/N]\n✓ 1. Yes\n✓ 2. No\n" + box,
            "Do you want to proceed? [y/N]\n✓ 1. Yes\n\n" + box,
            "Do you want to proceed?\n❯ 1. Yes\n  2. No\n"
            "some output\n" + box,
            "Do you want to proceed?\n❯ 1. Yes\n  2. No\n\n\n" + box,
            "Do you want to proceed? [y/N]\n" + box,
            "quoted: Do you want to proceed? [y/N]\n" + box,
        )
        for idx, text in enumerate(history_cases):
            with self.subTest(history=idx):
                self._assert_kind(text, self.EMPTY)
        for status in ("blocked",):
            with self.subTest(status=status):
                self._assert_kind(box, self.APPROVAL, status)

    def test_pi_tail_interaction_rejections(self):
        bad_lines = (
            "Select an option: Press 1 to continue",
            "some trailing terminal output text",
            "> ",
            "Are you sure you want to continue?",
            "esc to cancel",
            "  1. Start server",
            "$ ls",
            "[ ] checkbox",
            "Ctrl+C",
        )
        footers = (
            (),
            ("…demo | main | demo | pi", "20K/10K | ▄30%"),
            (self.LITERALS[0],),
        )
        for bad in bad_lines:
            grey = "\x1b[38;5;8m" + bad + "\x1b[0m"
            for line in (bad, grey):
                for footer in footers:
                    variants = (
                        list(footer) + [line],
                        [line],
                        list(footer) + [line, "20K/10K | ▄30%"],
                        ["…demo | main | demo | pi", line,
                         "20K/10K | ▄30%"],
                        ["…demo | " + line + " | pi"],
                    )
                    for rows in variants:
                        with self.subTest(bad=bad, line_kind=line is grey,
                                          footer=footer, rows=rows):
                            text = pi_box_text(rows, width=64)
                            self._assert_kind(text, self.UNKNOWN)

    def test_pi_geometry_conflicts_and_tail_bounds(self):
        box = pi_box_text(["…demo | main | demo | pi"], width=64)
        bad = (
            box + "─" * 64 + "\n",
            pi_box_text([], width=64) + pi_box_text([], width=64),
            "─" * 60 + "\n \n" + "─" * 64 + "\n…demo | main | demo | pi\n",
            "─" * 64 + "\n \n" + " " + "─" * 64
            + "\n…demo | main | demo | pi\n",
            "─" * 64 + "\n \n \n" + "─" * 64
            + "\n…demo | main | demo | pi\n",
            "─" * 64 + "\n \n…demo | main | demo | pi\n",
            " \n" + "─" * 64 + "\n…demo | main | demo | pi\n",
            pi_box_text(["a1 | b2", "c3 | d4", "e5 | f6", "g7 | h8",
                         "i9 | j0"], width=64),
            pi_box_text(["a | | b"], width=64),
            pi_box_text(["…demo | main +2 |"], width=64),
            box + "\n" * 10,
            pi_box_text([], width=64) + "\x1b[31;1Hbroken\n",
            pi_box_text(["…demo | main +2 | section | PI · 12h34m"],
                        width=64),
            pi_box_text(["…demo | main +2 | section | ab · 12h34m"],
                        width=64),
        )
        for idx, text in enumerate(bad):
            with self.subTest(idx=idx):
                self._assert_kind(text, self.UNKNOWN)
        with self.subTest(kind=None):
            got = pane_input.classify_visible_ansi(
                pi_box_text([], width=64), agent_kind=None,
                agent_status="idle")
            self.assertEqual(got, self.UNKNOWN)
        for status in ("working", "unknown", None):
            with self.subTest(non_ready=status):
                self._assert_kind(pi_box_text([], width=64),
                                  self.UNKNOWN, status)


class TestPiG3ApprovalAndPassiveTail(unittest.TestCase):
    EMPTY = {"kind": "empty", "safe_to_send": True,
             "reason": "prompt_empty"}
    UNKNOWN = {"kind": "unknown", "safe_to_send": False,
               "reason": "unverified_screen"}
    APPROVAL = {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}

    def _classify(self, text, status="idle"):
        return pane_input.classify_visible_ansi(
            text, agent_kind="pi", agent_status=status)

    def _box(self, pre=(), tail=(), width=64):
        return "\n".join([*pre, "─" * width, " ", "─" * width,
                          *tail]) + "\n"

    def _assert_kind(self, text, want, status="idle"):
        got = self._classify(text, status)
        self.assertEqual(got, want, (status, text[:160]))

    def test_approval_overlay_suffix_and_history_boundary(self):
        menu = ["Do you want to proceed?", "❯ 1. Yes", "  2. No"]
        for marker in ("Last output", "✓ Done"):
            for gap in ([], [" "]):
                with self.subTest(marker=marker, gap=len(gap)):
                    self._assert_kind(
                        self._box(pre=[marker] + menu + gap),
                        self.APPROVAL)
                    self._assert_kind(
                        self._box(pre=menu + [marker] + gap),
                        self.EMPTY)
        self._assert_kind(self._box(pre=menu + [" ", " "]), self.EMPTY)
        self._assert_kind(
            self._box(pre=["Do you want to proceed?"]), self.EMPTY)
        self._assert_kind(
            self._box(pre=["  1. Yes", "❯ 2. No"]), self.APPROVAL)
        self._assert_kind(
            self._box(pre=["Do you want to proceed?", "  1. Yes",
                           "❯ 2. No"]), self.APPROVAL)
        self._assert_kind(
            self._box(pre=["Do you want to proceed?", "❯ 1. Yes"]),
            self.APPROVAL)
        for history in (
                "Do you want to proceed? [y/N]\n✓ 1. Yes\n✓ 2. No\n",
                "Do you want to proceed?\n❯ 1. Yes\n  2. No\n"
                "some output\n"):
            self._assert_kind(history + self._box(), self.EMPTY)

    def test_soft_wrap_approval_views_and_non_joins(self):
        positive = (
            (["q=1 | state=idle | appro", "val | y=2"], 24),
            (["Do you wa", "nt to proceed?"], 64),
            (["ap", "pro", "val"], 64),
            (["appro", "val"], 64),
            (["approv", "al"], 64),
            (["Enter to con", "firm"], 64),
            (["permission t", "o"], 64),
            (["1. ye", "s 2. no"], 64),
        )
        for tail, width in positive:
            with self.subTest(tail=tail, width=width):
                self._assert_kind(self._box(tail=tail, width=width),
                                  self.APPROVAL)
        controls = (
            ["q=1 | user", "input | y=2"],
            ["q=1 | state=idle | appro ", "val | y=2"],
            ["q=1 | state=idle | appro", " val | y=2"],
            ["q=1 | state=idle | appro", "", "val | y=2"],
        )
        for tail in controls:
            with self.subTest(control=tail):
                self._assert_kind(self._box(tail=tail), self.EMPTY)
        non_joins = (
            ["appro", "valx"],
            ["appro", "vals"],
            ["approvals", "x"],
            ["xappro", "val"],
            ["state", "val"],
            ["Do you wa ", "nt to proceed?"],
            ["Do you wa", "", "nt to proceed?"],
        )
        for tail in non_joins:
            with self.subTest(non_join=tail):
                self._assert_kind(self._box(tail=tail), self.UNKNOWN)

    def test_blocked_pi_priority_before_ansi_parse(self):
        bad = "\x1b[1;1H"
        self.assertEqual(self._classify(bad, status="blocked"),
                         self.APPROVAL)
        self.assertEqual(
            pane_input.classify_visible_ansi(bad, agent_kind="pi",
                                             agent_status="blocked"),
            self.APPROVAL)
        for kind in (None, "claude", "codex", "agy"):
            got = pane_input.classify_visible_ansi(
                bad, agent_kind=kind, agent_status="blocked")
            self.assertEqual(got, self.UNKNOWN, kind)
        self.assertEqual(self._classify(self._box(), status="blocked"),
                         self.APPROVAL)

    def test_cell_and_subgroup_interaction_and_pure_word_limits(self):
        header = "…demo | main | section | pi"
        bad_rows = (
            "mode=on · 1. Start",
            "mode=on · $ 3",
            "mode=on · # 3",
            "mode=on · 1.",
            "mode=on · $",
            "mode=on · #",
            "mode=on | 1. Start",
            "mode=on | $ 3",
            "mode=on | # 3",
            "mode=ok | a · 1. Start",
            "mode=ok | a · $ 3",
            "mode=ok | a · # 3",
            "device=4 | user input 2x · other",
            "mode=on | main section",
            "mode=on | a b 1",
            "mode=on | a 1 b 2 c",
            "mode=on | Demo V1.2 Alpha 1234 Beta",
        )
        for row in bad_rows:
            with self.subTest(row=row):
                self._assert_kind(pi_box_text([header, row]), self.UNKNOWN)
        good_rows = (
            "mode=on | main +2 | pi",
            "mode=on | a 1 b 2",
            "mode=on | Demo V1.2 Alpha 1234 · beta",
            "mode=on · a=1 · b:2",
        )
        for row in good_rows:
            with self.subTest(row=row):
                self._assert_kind(pi_box_text([header, row]), self.EMPTY)

    def test_single_column_grammar_boundaries(self):
        positives = (
            "~/demo",
            "/a/b",
            "feat/…demo",
            "a/b",
            "a._b/c-d",
            "…/demo",
            "~/demo (dev)",
            "a/b (x1)",
            "feat/…demo (a.b-c_1/…)",
            "phase=calm",
            "q:7 unit=秒",
            "a=b c=d e=f g=h i=j k=l m=n o=p",
            "~",
        )
        for row in positives:
            with self.subTest(row=row):
                self._assert_kind(pi_box_text([row]), self.EMPTY)
        negatives = (
            "Build 2",
            "Step 1",
            "v2",
            "/quit",
            "3K/1M ▄4%",
            "main ↑1↓2 +3 ~1 ✱2",
            "R3K CH75.00% CP1",
            "⏣ custom-widget v2 ▪ 73",
            "~/",
            "/",
            "a/",
            "/a",
            "//a/b",
            "a//b",
            "a/./b",
            "a/../b",
            "a/.",
            "a/..",
            "a/ b",
            "a/b c/d",
            "~/demo (dev) extra",
            "~/demo (dev",
            "~/demo dev)",
            "~/demo ()",
            "~/demo (a b)",
            "~/demo (" + "a" * 33 + ")",
            "~/demo (...)",
            "a=b=c",
            "a=b:c",
            "a==",
            "a=",
            "=a",
            "a= b",
            "a =b",
            "a=b c",
            "a=b c=d e=f g=h i=j k=l m=n o=p q=r",
        )
        for row in negatives:
            with self.subTest(row=row):
                self._assert_kind(pi_box_text([row]), self.UNKNOWN)
        for row in ("⏣ custom-widget v2 ▪ 73",
                    "main ↑1↓2 +3 ~1 ✱2",
                    "R3K CH75.00% CP1"):
            with self.subTest(bad_single=row[:20]):
                self._assert_kind(
                    pi_box_text(["…demo | main | section | pi", row]),
                    self.UNKNOWN)

    def test_approval_not_truncated_by_checkmark_cells(self):
        tails = {
            "a": (["q=1 | state=idle | appro", "val | y=2 | ✓"],
                  "val | y=2 | ✓"),
            "b": (["✓ | state=idle22 | appro", "val | y=2"],
                  "✓ | state=idle22 | appro"),
        }
        for name, (tail, marked) in tails.items():
            with self.subTest(variant=name):
                self.assertEqual(len(tail[0]), 24)
                self.assertTrue(tail[0].endswith("appro"))
                self.assertEqual(tail[1][0], "v")
                self.assertIn("✓", marked)
                if name == "b":
                    cells = [c.strip() for c in tail[0].split("|")]
                    self.assertEqual(cells[0], "✓")
                else:
                    cells = [c.strip() for c in tail[1].split("|")]
                    self.assertEqual(cells[-1], "✓")
                self._assert_kind(self._box(tail=tail, width=24),
                                  self.APPROVAL)
        self._assert_kind(
            self._box(tail=["q=1 | state=idle | appro", "val | y=2"],
                      width=24), self.APPROVAL)

    def test_approval_checkmark_dispatch_refusals(self):
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import test_input_dispatch_guard as _dispatch
        good = pi_box_text([], width=24)
        tails = {
            "a": ["q=1 | state=idle | appro", "val | y=2 | ✓"],
            "b": ["✓ | state=idle22 | appro", "val | y=2"],
        }
        for name, tail in tails.items():
            bad = pi_box_text(tail, width=24)
            for phase, initial, final, want_final in (
                    ("first", bad, good, 0),
                    ("final", good, bad, 1),
                    ("both", bad, bad, 0)):
                with self.subTest(variant=name, phase=phase):
                    host = _dispatch.FrontendInputGuardTests("runTest")
                    self.addCleanup(host.doCleanups)
                    case, rc, out, err, state = \
                        host._run_ask_final_variant(initial, final)
                    self.assertEqual(rc, 5, (out, err))
                    self.assertEqual(len(case.prompts), 0)
                    self.assertEqual(state["final_reads"], want_final)
                    for call in case.calls:
                        self.assertNotIn("send-keys", call[0])
                        self.assertNotIn("send-text", call[0])
                    self.assertEqual(case._running_records(), [])

    def test_approval_checkmark_controls_stay_stable(self):
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import test_input_dispatch_guard as _dispatch

        def run(initial, final):
            host = _dispatch.FrontendInputGuardTests("runTest")
            self.addCleanup(host.doCleanups)
            return host._run_ask_final_variant(initial, final)

        footer = ["…/demo | main | demo | pi", "20K/10K | ▄30%"]
        history_box = "\n".join(
            ["✓ Done", "─" * 64, " ", "─" * 64, *footer]) + "\n"
        self._assert_kind(history_box, self.EMPTY)
        case, rc, out, err, _state = run(history_box, history_box)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(case.prompts), 1)
        menu = ["Do you want to proceed?", "❯ 1. Yes", "  2. No"]
        for marker in ("Last output", "✓ Done"):
            for gap in ([], [" "]):
                with self.subTest(active_marker=marker, gap=len(gap)):
                    active = "\n".join(
                        [marker] + menu + gap
                        + ["─" * 64, " ", "─" * 64]) + "\n"
                    self._assert_kind(active, self.APPROVAL)
                    c2, rc2, out2, err2, _st2 = run(active, active)
                    self.assertEqual(rc2, 5, (out2, err2))
                    self.assertEqual(len(c2.prompts), 0)
                with self.subTest(history_marker=marker, gap=len(gap)):
                    hist = "\n".join(
                        menu + [marker] + gap
                        + ["─" * 64, " ", "─" * 64]) + "\n"
                    self._assert_kind(hist, self.EMPTY)
        for tail in (
                ["q=1 | state=idle | appro ", "val | y=2"],
                ["q=1 | state=idle | appro", " val | y=2"],
                ["q=1 | state=idle | appro", "", "val | y=2"],
                ["q=1 | state=idle | appro ", "val | y=2 | ✓"],
                ["q=1 | state=idle | appro", " val | y=2 | ✓"],
                ["q=1 | state=idle | appro", "", "val | y=2 | ✓"]):
            with self.subTest(h_tail=tail):
                self._assert_kind(self._box(tail=tail, width=24),
                                  self.EMPTY)
        h_box = self._box(
            tail=["q=1 | state=idle | appro ", "val | y=2 | ✓"], width=24)
        c3, rc3, out3, err3, _st3 = run(h_box, h_box)
        self.assertEqual(rc3, 0, (out3, err3))
        self.assertEqual(len(c3.prompts), 1)
        for row in ("✓ | y=2", "✓ | sync=1 | ok"):
            with self.subTest(icon_row=row):
                icon_box = self._box(tail=[row], width=24)
                self._assert_kind(icon_box, self.EMPTY)
                c4, rc4, out4, err4, _st4 = run(icon_box, icon_box)
                self.assertEqual(rc4, 0, (out4, err4))
                self.assertEqual(len(c4.prompts), 1)

    def test_pi_home_tail_position(self):
        draft = {"kind": "draft", "safe_to_send": False,
                 "reason": "unsent_text"}
        valid_rows = (
            "…/demo | main | demo | pi",
            "↑20K ↓5K | R3K | 23%/128K",
            "~/demo",
            "phase=calm",
        )
        good_footers = (
            ["~"],
            ["  ~  "],
            ["\xa0~\xa0"],
            ["~", valid_rows[0]],
            ["~", valid_rows[0], valid_rows[1]],
            ["~", valid_rows[0], valid_rows[1], valid_rows[2]],
            ["~", "", valid_rows[2]],
            ["~/demo"],
            [],
        )
        for width in (56, 69, 106):
            for status in ("idle", "done"):
                for interior in (" ", " " * width):
                    for footer in good_footers:
                        with self.subTest(width=width, status=status,
                                          interior=len(interior),
                                          footer=footer):
                            text = pi_box_text(list(footer), width=width,
                                               interior=interior)
                            self._assert_kind(text, self.EMPTY, status)
                with self.subTest(width=width, status=status,
                                  sgr="dim"):
                    text = pi_box_text(
                        ["~"], width=width,
                        interior="\x1b[2m" + " " * width + "\x1b[0m")
                    self._assert_kind(text, self.EMPTY, status)
        bad_footers = (
            ["~/demo", "~"],
            [valid_rows[0], "~"],
            ["~", "~"],
            ["~", valid_rows[2], "~"],
            ["~", "~ name"],
            ["~", "name"],
            ["~ name"],
            ["~ extra"],
            ["~/"],
            ["~", "Build 2"],
            ["~", "some unassigned text"],
            ["~", "plain", "text"],
            ["", "", "~"],
            ["~", "", "", valid_rows[2]],
            ["~", valid_rows[2], "feat/…demo", "phase=calm",
             "~/dev"],
            ["~", "", valid_rows[2], "", "feat/…demo", "",
             "phase=calm", "", "~/dev"],
            ["~", valid_rows[2], valid_rows[2]],
            ["~", "~/"],
        )
        for width in (56, 69, 106):
            for status in ("idle", "done"):
                for footer in bad_footers:
                    with self.subTest(width=width, status=status,
                                      bad_footer=footer):
                        text = pi_box_text(list(footer), width=width)
                        self._assert_kind(text, self.UNKNOWN, status)
        for width in (56, 69, 106):
            for status in ("idle", "done"):
                with self.subTest(width=width, status=status,
                                  interior="bright_tilde"):
                    text = pi_box_text([], width=width, interior="~")
                    self._assert_kind(text, draft, status)
                with self.subTest(width=width, status=status,
                                  interior="bright_tilde_footer"):
                    text = pi_box_text(["~/demo"], width=width,
                                       interior="~")
                    self._assert_kind(text, draft, status)

    def test_pi_bounded_multiword_group(self):
        word16 = "A" + "b" * 15
        positives = (
            "Stream A7 · Blue Sky · lite | rx=2 | 3/5",
            "rx=2 | Stream A7 · Blue Sky · lite | 3/5",
            "rx=2 | 3/5 | Stream A7 · Blue Sky · lite",
            "Stream A7 · Blue Sky Soft · lite | rx=2 | 3/5",
            "Stream A7 · Ab " + word16 + " · lite | rx=2 | 3/5",
            "Stream A7 Mode 2027 · Blue Sky Soft · lite | rx=2 | 3/5",
            "Stream A7 · Blue Sky · lite | rx=2 | 3/5 | mode=on",
        )
        for row in positives:
            with self.subTest(row=row):
                self._assert_kind(pi_box_text([row]), self.EMPTY)
        negatives = (
            "Stream A7 · Blue · lite low | rx=2 | 3/5",
            "Stream A7 · Blue Sky Soft North · lite | rx=2 | 3/5",
            "Stream A7 · A Blue · lite | rx=2 | 3/5",
            "Stream A7 · " + "A" + "b" * 16
            + " Blue · lite | rx=2 | 3/5",
            "Stream A7 Mode x=1 2027 · Blue Sky Soft · lite"
            " | rx=2 | 3/5",
            "Stream A7 · Blue Sky · lite | a | b",
            "Stream A7 · Blue Sky · lite | rx=2 | plain",
            "Stream A7 · Blue Sky · lite | rx=2 | a b c",
            "Stream A7 · blue sky · lite | rx=2 | 3/5",
            "Stream A7 · Blue Sky? · lite | rx=2 | 3/5",
            "Stream A7 · Blue Sky. · lite | rx=2 | 3/5",
            "Stream A7 · Type Yes · lite | rx=2 | 3/5",
            "Stream A7 · Run Now · lite | rx=2 | 3/5",
            "Stream A7 · Prompt Mode · lite | rx=2 | 3/5",
            "Stream A7 · $ Run · lite | rx=2 | 3/5",
            "Stream · Blue Sky · lite | rx=2 | 3/5",
            "Mode +2 · Blue Sky · lite | rx=2 | 3/5",
            "Stream A7 · Blue Sky · lite | Stream A7 · Blue Sky"
            " · lite | rx=2",
            "Stream A7 · " + word16 + " " + word16 + " " + word16
            + " · lite | rx=2 | 3/5",
            "mode=on | main section",
            "device=4 | user input 2x · other",
            "A V1.2 · b c",
        )
        for row in negatives:
            with self.subTest(row=row):
                self._assert_kind(pi_box_text([row]), self.UNKNOWN)

    def test_pi_abbreviation_group_bounds(self):
        row1 = "…/demo | main | demo | pi"
        row_tmpl = ("↑20K ↓5K | R3K | 23%/128K | Example V1.2 Mode"
                    " 2027 · {mid} · low")
        draft = {"kind": "draft", "safe_to_send": False,
                 "reason": "unsent_text"}

        def make_box(mid=None, row=None, **kwargs):
            line = row if row is not None else row_tmpl.format(mid=mid)
            return pi_box_text([row1, line], width=69, **kwargs)

        empty_mids = (
            "Red Ab North",
            "Red Go North",
            "Red AB North",
            "AB Red North",
            "Red North AB",
            "USB Hub Mode",
            "CPU Fan Speed",
            "XY Lake",
            "Lake XYZ",
        )
        unknown_mids = (
            "Red NO North",
            "NO Red North",
            "Red YES North",
            "Red ok North",
            "Red OK North",
            "Red ON Net",
            "Type AB C",
            "Type AB North",
            "UP Red North",
            "Red A North",
            "Red ABCD North",
            "Red aB North",
            "Red ＡＢ North",
            "AB CD North",
            "RED AB SKY",
            "red ab north",
        )
        closed_upper = (
            "Red STOP North",
            "Red GO North",
            "Red END Net",
            "Red GET Net",
        )
        structural = (
            ("free_prose", make_box(
                row="Example V1.2 Mode 2027 Red AB North low")),
            ("one_compact_sibling", make_box(
                row="Example V1.2 Mode 2027 · Red AB North · low"
                " | rx=2 | plain")),
            ("two_relaxed_cells", make_box(
                row="Example V1.2 Mode 2027 · Red AB North · low"
                " | Example V1.2 Mode 2027 · AB Red North · low"
                " | rx=2")),
            ("last_group_two_words", make_box(
                row="Example V1.2 Mode 2027 · Red AB North · low extra"
                " | rx=2 | 3/5")),
            ("border_conflict",
             "─" * 60 + "\n \n" + "─" * 69 + "\n" + row1 + "\n"
             + row_tmpl.format(mid="Red AB North") + "\n"),
            ("double_box",
             make_box("Red AB North") + make_box("Red AB North")),
        )
        for status in ("idle", "done"):
            for mid in empty_mids:
                with self.subTest(status=status, mid=mid):
                    self._assert_kind(make_box(mid), self.EMPTY, status)
            for mid in unknown_mids + closed_upper:
                with self.subTest(status=status, mid=mid):
                    self._assert_kind(make_box(mid), self.UNKNOWN, status)
            for row in (
                "rx=2 | 3/5 | " + row_tmpl.format(mid="Red AB North"),
                "rx=2 | 3/5 | " + row_tmpl.format(mid="AB Red North"),
                row_tmpl.format(mid="Red AB North") + " | rx=2 | 3/5",
                row_tmpl.format(mid="AB Red North") + " | rx=2 | 3/5",
            ):
                with self.subTest(status=status, row=row[:48]):
                    self._assert_kind(make_box(row=row), self.EMPTY, status)
            for label, text in structural:
                with self.subTest(status=status, structural=label):
                    self._assert_kind(text, self.UNKNOWN, status)
            good = make_box("Red AB North")
            self._assert_kind(good + "Do you want to proceed? [y/N]\n",
                              self.APPROVAL, status)
            self._assert_kind(
                good + "Do you want to proceed?\n❯ 1. Yes\n  2. No\n",
                self.APPROVAL, status)
            self._assert_kind(
                make_box("Red AB North", interior="draft text"),
                draft, status)
