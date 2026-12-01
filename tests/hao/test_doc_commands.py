import os
import shlex
import sys
import types
import unittest
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(__file__)
SKILL = os.path.join(HERE, "..", "..", "hao")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
_loader = SourceFileLoader("hao", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

DOCS = [os.path.join(SKILL, "README.md"),
        os.path.join(SKILL, "SKILL.md"),
        os.path.join(SKILL, "references", "workflow.md")]


def extract_hao_commands(text):
    """Extract runnable hao commands from Markdown code fences.

    Both `python3 scripts/hao ...` and the README shorthand `hao ...` are
    accepted. Lines that use shell composition (`$(…)`, pipes, `&&`, `;`)
    are skipped: the parser guard checks hao's own argument surface, not a
    shell script. Trailing `#` comments are removed.
    """
    out = []
    in_fence = False
    active = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            if not in_fence:
                lang = line.strip()[3:].strip().lower()
                active = lang not in ("text", "markdown")
                in_fence = True
            else:
                in_fence = False
                active = False
            continue
        if not active:
            continue
        cmd = line.strip()
        if not cmd or cmd.startswith("#"):
            continue
        if " #" in cmd:
            cmd = cmd.split(" #", 1)[0].strip()
        if not (cmd.startswith("python3 scripts/hao ")
                or cmd.startswith("hao ")):
            continue
        if any(token in cmd for token in ("$(", "|", "&&", ";")):
            continue
        out.append(cmd)
    return out


def command_args(cmd):
    parts = shlex.split(cmd)
    if cmd.startswith("python3 scripts/hao"):
        return parts[2:]
    return parts[1:]


class TestDocCommands(unittest.TestCase):
    def test_readme_workflow_skill_commands_parse(self):
        parser = hao.build_parser()
        commands = []
        for path in DOCS:
            with open(path, encoding="utf-8") as f:
                commands.extend(extract_hao_commands(f.read()))
        self.assertGreaterEqual(len(commands), 15, commands)
        for cmd in commands:
            with self.subTest(cmd=cmd):
                parser.parse_args(command_args(cmd))

    def test_extractor_skips_shell_composition_and_comments(self):
        text = ("```bash\n"
                "python3 scripts/hao list --json  # ok\n"
                "python3 scripts/hao wait w2:p9 --token x | cat\n"
                "hao status $(pwd)\n"
                "```\n")
        self.assertEqual(extract_hao_commands(text),
                         ["python3 scripts/hao list --json"])


if __name__ == "__main__":
    unittest.main()
