"""Structure, schema, hygiene, and runnable-example guards for task card templates and docs."""
import json
import os
import re
import shlex
import sys
import types
import unittest
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
HAO = os.path.join(ROOT, "hao")
REFS = os.path.join(HAO, "references")
TEMPLATES_PATH = os.path.join(REFS, "task-templates.json")
TASK_CARDS_DOC = os.path.join(REFS, "task-cards.md")

sys.path.insert(0, os.path.join(HAO, "scripts"))
_hao_loader = SourceFileLoader("hao", os.path.join(HAO, "scripts", "hao"))
hao = types.ModuleType("hao")
_hao_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

import boundary  # noqa: E402
import review  # noqa: E402
import taskcard  # noqa: E402

EXPECTED_TEMPLATE_IDS = (
    "engineering",
    "sre",
    "payment",
    "agent",
    "product",
    "editorial",
    "admin",
)

PRIVATE_DIR = "agent-" + "context-audit"
BANNED_SUBSTRINGS = (
    "/" + "Users/",
    "~/" + "Code/",
    PRIVATE_DIR,
    ".cursor/",
    ".mdc",
    "plugins/cache",
)
# Split agent/model words so literal strings stay out of test source.
BANNED_WORDS = (
    "qu" + "ill",
    "ori" + "on",
    "pri" + "sm",
    "ver" + "se",
    "gem" + "ini",
    "cod" + "ex",
)
TEMPLATE_FORBIDDEN_SUBSTRINGS = (
    "1020",
    "390",
    "389",
    "810",
    "812",
    "grant_id",
    "hao_done",
    "card-",
    "res-",
    "receipt_ref",
    "session_id",
)


def _strict_json_loads(raw):
    def _pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError(f"duplicate key: {k}")
            out[k] = v
        return out

    def _bad_const(val):
        raise ValueError(f"invalid constant: {val}")

    return json.loads(raw, object_pairs_hook=_pairs, parse_constant=_bad_const)


def _extract_bash_examples(md_text):
    """Return list of (command_line, heredoc_body_or_None) from bash fences."""
    examples = []
    lines = md_text.splitlines()
    in_bash = False
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("```"):
            if not in_bash:
                lang = stripped[3:].strip().lower()
                in_bash = lang in ("bash", "sh")
            else:
                in_bash = False
            i += 1
            continue
        if not in_bash:
            i += 1
            continue
        if stripped.startswith('python3 "$CLAUDE_SKILL_DIR/scripts/hao" '):
            cmd_line = stripped
            body = None
            if "<<'EOF'" in cmd_line:
                cmd_part = cmd_line.split("<<'EOF'", 1)[0].strip()
                buf = []
                i += 1
                while i < len(lines) and lines[i].strip() != "EOF":
                    buf.append(lines[i])
                    i += 1
                body = "\n".join(buf)
                examples.append((cmd_part, body))
            else:
                if " #" in cmd_line:
                    cmd_line = cmd_line.split(" #", 1)[0].strip()
                examples.append((cmd_line, None))
        i += 1
    return examples


class TestTaskTemplates(unittest.TestCase):
    def test_templates_file_exists_and_matches_schema(self):
        self.assertTrue(
            os.path.isfile(TEMPLATES_PATH),
            f"missing {TEMPLATES_PATH}",
        )
        with open(TEMPLATES_PATH, encoding="utf-8") as fh:
            raw = fh.read()
        self.assertTrue(all(ord(c) < 128 for c in raw), "templates must be ASCII")
        data = _strict_json_loads(raw)
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("version"), 1)
        self.assertIsInstance(data.get("non_inheritance"), str)
        self.assertTrue(data["non_inheritance"].strip())

        templates = data.get("templates")
        self.assertIsInstance(templates, list)
        ids = tuple(t.get("id") for t in templates if isinstance(t, dict))
        self.assertEqual(ids, EXPECTED_TEMPLATE_IDS)

        by_id = {}
        for tmpl in templates:
            tid = tmpl["id"]
            by_id[tid] = tmpl
            with self.subTest(template=tid):
                self.assertIsInstance(tmpl.get("scenario"), str)
                self.assertTrue(tmpl["scenario"].strip())
                fields = tmpl.get("fields")
                self.assertIsInstance(fields, dict)
                self.assertEqual(
                    set(fields.keys()),
                    set(taskcard.TASK_FIELDS),
                )
                parsed = taskcard.parse_task_spec(fields, allow_legacy_type=False)
                self.assertEqual(parsed.as_dict(), fields)
                self.assertIsInstance(tmpl.get("requires_human"), bool)
                self.assertIsInstance(tmpl.get("human_gate_hint"), str)
                self.assertTrue(tmpl["human_gate_hint"].strip())
                focus = tmpl.get("review_focus")
                self.assertIsInstance(focus, list)
                self.assertGreaterEqual(len(focus), 2)
                for item in focus:
                    self.assertIsInstance(item, str)
                    self.assertTrue(item.strip())

        # Payment reconciliation allows direct coordinator acceptance after
        # local recomputation; editorial announcement requires designated human opinion.
        self.assertIs(by_id["payment"]["requires_human"], False)
        self.assertIs(by_id["editorial"]["requires_human"], True)

    def test_templates_have_no_historical_samples_grants_or_banned_terms(self):
        self.assertTrue(os.path.isfile(TEMPLATES_PATH))
        with open(TEMPLATES_PATH, encoding="utf-8") as fh:
            raw = fh.read()
        lower = raw.lower()
        for token in TEMPLATE_FORBIDDEN_SUBSTRINGS:
            self.assertNotIn(token, lower, f"template must not contain {token!r}")
        for banned in BANNED_SUBSTRINGS:
            self.assertNotIn(banned, raw, f"template must not contain {banned!r}")
        for word in BANNED_WORDS:
            self.assertIsNone(
                re.search(rf"\b{word}\b", lower),
                f"template must not contain banned word {word!r}",
            )
        self.assertFalse(boundary.scan_root_secrets(raw))

    def test_task_cards_doc_exists_and_covers_core_rules(self):
        self.assertTrue(
            os.path.isfile(TASK_CARDS_DOC),
            f"missing {TASK_CARDS_DOC}",
        )
        with open(TASK_CARDS_DOC, encoding="utf-8") as fh:
            text = fh.read()
        self.assertTrue(all(ord(c) < 128 for c in text), "task-cards.md must be ASCII")
        lower = text.lower()
        for banned in BANNED_SUBSTRINGS:
            self.assertNotIn(banned, text, f"doc must not contain {banned!r}")
        for word in BANNED_WORDS:
            self.assertIsNone(
                re.search(rf"\b{word}\b", lower),
                f"doc must not contain banned word {word!r}",
            )
        self.assertFalse(boundary.scan_root_secrets(text))

        required_phrases = (
            "references/task-templates.json",
            "hao-team",
            "objective",
            "deliverables",
            "acceptance",
            "scope",
            "constraints",
            "pending_review",
            "requires_reply",
            "opinion_ref",
            "stub-verified only",
            "A(1020,1020)",
            "B(390,389)",
            "C(810,812)",
            "UTC+08:00",
        )
        for phrase in required_phrases:
            self.assertIn(phrase, text, f"missing phrase: {phrase}")
        for tid in EXPECTED_TEMPLATE_IDS:
            self.assertIn(f"`{tid}`", text, f"missing template id `{tid}` in doc")

    def test_task_cards_doc_cli_commands_and_json_examples_validate(self):
        self.assertTrue(os.path.isfile(TASK_CARDS_DOC))
        with open(TASK_CARDS_DOC, encoding="utf-8") as fh:
            text = fh.read()

        examples = _extract_bash_examples(text)
        self.assertGreaterEqual(len(examples), 6, examples)

        parser = hao.build_parser()
        last_task_spec = None
        ask_count = 0
        review_actions = []

        for cmd_line, body in examples:
            with self.subTest(cmd=cmd_line):
                self.assertNotRegex(
                    cmd_line,
                    r"<[a-zA-Z0-9_-]+>",
                    f"use shell variables instead of angle placeholders: {cmd_line}",
                )
                parts = shlex.split(cmd_line)
                self.assertEqual(parts[0], "python3")
                self.assertEqual(parts[1], "$CLAUDE_SKILL_DIR/scripts/hao")
                # Substitute shell variable references with safe synthetic values for parser check.
                argv = [
                    "w2:p12" if p == "$TARGET"
                    else ("c0123456789a" if p in ("$SID", "$CHILD_SID") else p)
                    for p in parts[2:]
                ]
                ns = parser.parse_args(argv)

                if body is not None:
                    obj = _strict_json_loads(body)
                    if ns.cmd == "ask":
                        spec = taskcard.parse_task_spec(
                            obj, allow_legacy_type=False
                        ).as_dict()
                        last_task_spec = spec
                        ask_count += 1
                    elif ns.cmd == "review":
                        self.assertIsNotNone(last_task_spec)
                        norm = review.parse_review_input(
                            obj, last_task_spec, ns.action
                        )
                        self.assertIn("checks", norm)
                        review_actions.append(ns.action)

        self.assertGreaterEqual(ask_count, 2)
        self.assertIn("hold", review_actions)
        self.assertIn("rework", review_actions)
        self.assertIn("accept", review_actions)


if __name__ == "__main__":
    unittest.main()
