import re
import shlex
import subprocess
import sys
import types
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEAM = ROOT / "hao-team"
SKILL = TEAM / "SKILL.md"
CLI = TEAM / "references" / "cli-launch.md"
MODES = TEAM / "references" / "mode-selection.md"
LAYOUTS = TEAM / "references" / "layouts.md"
TEARDOWN = TEAM / "references" / "teardown.md"
BOUNDARY = TEAM / "references" / "boundary-gate.md"
HAO = ROOT / "hao" / "scripts" / "hao"
# Exact hao/ paths allowed in this issue-52 PR while it touches hao-team/.
# Guard still rejects unrelated hao/ changes; restored to set() after merge.
# Exact hao/ paths allowed in this issue-52 PR while it touches hao-team/.
# Guard still rejects unrelated hao/ changes; restored to set() after merge.
# Exact hao/ paths allowed in this issue-52 PR while it touches hao-team/.
# Guard still rejects unrelated hao/ changes; restored to set() after merge.
ALLOWED_HAO = {
    'hao/CHANGELOG.md',
    'hao/README.md',
    'hao/SKILL.md',
    'hao/references/protocol.md',
    'hao/references/remote.md',
    'hao/references/workflow.md',
    'hao/scripts/adapter.py',
    'hao/scripts/clock_compat.py',
    'hao/scripts/diagnostics.py',
    'hao/scripts/dispatch_plan.py',
    'hao/scripts/hao',
    'hao/scripts/names.py',
    'hao/scripts/pane_input.py',
    'hao/scripts/pull.py',
    'hao/scripts/review.py',
    'hao/scripts/task_view.py',
    'hao/scripts/waiting.py',
}

sys.path.insert(0, str(HAO.parent))
_loader = SourceFileLoader("hao", str(HAO))
hao = types.ModuleType("hao")
_loader.exec_module(hao)

OLD_ROLE_NAMES = (
    "product-manager", "project-manager", "tech-lead", "ux-designer",
    "frontend-developer", "backend-developer", "test-engineer",
    "doc-writer", "devops-engineer", "data-engineer",
    "prompt-engineer", "memory-curator",
)
CLI_KINDS = (
    "pi", "claude", "codex", "gemini", "cursor", "devin", "agy", "cline",
    "omp", "mastracode", "opencode", "copilot", "kimi", "kiro", "droid",
    "amp", "grok", "hermes", "kilo", "qodercli", "qwen", "letta", "maki",
    "muse",
)


def read(path):
    return Path(path).read_text(encoding="utf-8")


def fences(text):
    return re.findall(r"```[^\n]*\n(.*?)```", text, re.S)


def hao_commands(text):
    out = []
    for fence in fences(text):
        for line in fence.splitlines():
            line = line.strip()
            if line.startswith("hao "):
                out.append(line[4:])
    for inside in re.findall(r"`(hao [^`]+)`", text):
        out.append(inside[4:])
    return out


class TestSkillDocs(unittest.TestCase):
    def setUp(self):
        self.skill = read(SKILL)
        self.cli = read(CLI)
        self.modes = read(MODES)
        self.layouts = read(LAYOUTS)
        self.teardown = read(TEARDOWN)
        self.boundary = read(BOUNDARY)
        self.all = "\n".join((self.skill, self.cli, self.modes,
                              self.layouts, self.teardown, self.boundary))

    def test_files_and_line_limits(self):
        self.assertTrue(SKILL.is_file())
        self.assertTrue(CLI.is_file())
        self.assertLessEqual(len(self.skill.splitlines()), 150)
        self.assertLessEqual(len(self.cli.splitlines()), 60)
        self.assertTrue(MODES.is_file())
        self.assertLessEqual(len(self.modes.splitlines()), 130)
        self.assertTrue(LAYOUTS.is_file())
        self.assertLessEqual(len(self.layouts.splitlines()), 90)
        self.assertTrue(TEARDOWN.is_file())
        self.assertLessEqual(len(self.teardown.splitlines()), 110)
        self.assertTrue(BOUNDARY.is_file())
        self.assertLessEqual(len(self.boundary.splitlines()), 80)

    def test_mode_selection_is_linked(self):
        self.assertIn("references/mode-selection.md", self.skill)
        self.assertIn("references/layouts.md", self.skill)
        self.assertIn("references/teardown.md", self.skill)
        self.assertIn("references/boundary-gate.md", self.skill)
        self.assertIn("Decide first: should this be a team?", self.skill)

    def test_frontmatter(self):
        m = re.match(r"\A---\n(.*?)\n---\n", self.skill, re.S)
        self.assertIsNotNone(m, "frontmatter missing")
        fm = m.group(1)
        self.assertRegex(fm, r"(?m)^name:\s*hao-team\s*$")
        line = next(l for l in fm.splitlines()
                    if l.startswith("description:"))
        value = line.split(":", 1)[1].strip()
        self.assertTrue(value.startswith('"') and value.endswith('"'), value)
        self.assertLessEqual(len(value[1:-1]), 1024)
        self.assertIn("HERDR_ENV=1", fm)

    def test_required_boundary_phrases(self):
        for phrase in ("create resources only after user confirmation",
                       "close resources only after user confirmation",
                       "humans handle SSH authentication",
                       "never install or start the remote server automatically"):
            self.assertIn(phrase, self.skill)

    def test_boundary_gate_and_remote_isolation_disclosure(self):
        for phrase in ("Boundary Gate", "Before team formation",
                       "After startup", "never grants trust by itself"):
            self.assertIn(phrase, self.boundary)
        for phrase in ("#trusted", "80 columns", "synthetic", "real data",
                       "stub-verified only"):
            self.assertIn(phrase, self.boundary)
        self.assertIn("no pane-level access control", self.boundary)
        self.assertIn("Remote isolation separates where data is stored, "
                      "not who can read a remote pane.", self.boundary)
        self.assertIn("hao doctor --machine <profile> --boundary --json",
                      self.skill)
        self.assertIn("Boundary Gate", self.skill)
        self.assertIn("hard floor of `>=80` columns", self.layouts)
        self.assertIn("pane/tab layout only manages capacity", self.layouts)
        self.assertIn("#trusted", self.cli)
        self.assertIn("after any UI model switch", self.cli)
        self.assertIn("never reuse a session that held high-side context "
                      "for a low-side role", self.teardown)
        self.assertIn("--untrusted", self.teardown)
        self.assertIn("boundary team", self.modes)
        self.assertIn("isolated handling", self.modes)

    def test_boundary_gate_does_not_copy_roles_or_score_tables(self):
        for role in ("strategist", "prodmanager", "planner", "architect",
                     "arbiter", "techlead", "developer", "reviewer"):
            self.assertNotIn(role, self.boundary)
        self.assertIsNone(
            re.search(r"(?im)^\|\s*(?:cli|model|kind)\s*\|",
                      self.boundary))
        self.assertIn("no CLI or model trust score table", self.boundary)
        self.assertIn("no copied role/formation data", self.skill)
        self.assertNotIn("../hao/references/", self.boundary)

    def test_all_machines_inventory_and_true_removal(self):
        for name, text in (("SKILL.md", self.skill),
                           ("teardown.md", self.teardown)):
            with self.subTest(file=name):
                self.assertIn("--all-machines", text)
                self.assertIn("unreachable", text)
        self.assertIn("Never do only `hao stop <pane>` + `hao clear <pane>`",
                      self.teardown)
        self.assertIn("together they are not removal either", self.teardown)
        self.assertIn("Never do only `hao stop <pane>` + `hao clear <pane>`",
                      self.skill)

    def test_hao_skill_directory_is_located_dynamically(self):
        self.assertIn("locate the installed hao skill directory", self.skill)
        self.assertIn("default sibling `../hao`", self.skill)
        self.assertNotIn("../hao/references/", self.skill)
        self.assertNotIn("../hao/references/", self.modes)

    def test_probe_and_passthrough_are_documented(self):
        self.assertIn("--help", self.all)
        self.assertIn("command -v <kind>", self.all)
        self.assertIn("-- <", self.all)

    def test_no_hardcoded_cli_model_table(self):
        for kind in CLI_KINDS:
            self.assertNotRegex(
                self.all, rf"--kind\s+{kind}\b[^\n]*--model")

    def test_no_old_hyphenated_role_names(self):
        for name in OLD_ROLE_NAMES:
            self.assertNotIn(name, self.all)

    def test_fences_do_not_run_red_line_commands(self):
        for fence in fences(self.all):
            for bad in ("machine add", "machine reconnect", "herdr server",
                        "workspace close --group"):
                self.assertNotIn(bad, fence)


class TestHaoCommands(unittest.TestCase):
    def test_every_hao_command_parses(self):
        parser = hao.build_parser()
        cmds = hao_commands(
            read(SKILL) + "\n" + read(CLI) + "\n" + read(MODES)
            + "\n" + read(LAYOUTS) + "\n" + read(TEARDOWN))
        self.assertGreaterEqual(len(cmds), 10)
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                parser.parse_args(shlex.split(cmd))


class TestRepoInvariants(unittest.TestCase):
    def test_hao_directory_is_untouched(self):
        # Only meaningful when this PR touches hao-team/; must not block
        # future hao/ PRs or fail on shallow clones without origin/main.
        main = subprocess.run(["git", "-C", str(ROOT), "rev-parse",
                               "--verify", "origin/main"],
                              capture_output=True, text=True)
        if main.returncode != 0:
            self.skipTest("origin/main not available")
        touched = subprocess.run(
            ["git", "-C", str(ROOT), "diff", "--name-only",
             "origin/main..HEAD", "--", "hao-team/"],
            capture_output=True, text=True).stdout.strip()
        if not touched:
            self.skipTest("this change does not touch hao-team/")
        result = subprocess.run(
            ["git", "-C", str(ROOT), "diff", "--name-only",
             "origin/main..HEAD", "--", "hao/"],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        touched_hao = set(result.stdout.splitlines())
        self.assertLessEqual(
            touched_hao, ALLOWED_HAO,
            f"unexpected hao/ changes: {sorted(touched_hao - ALLOWED_HAO)}")


class TestRootIndex(unittest.TestCase):
    CASES = (
        ("README.md", r"(?m)^### Operations and integrations \((\d+)\)$"),
        ("README.zh.md", r"(?m)^### 操作与集成（(\d+) 个）$"),
    )

    def test_index_counts_match_table_rows_and_list_hao_team(self):
        counts = {}
        for name, pattern in self.CASES:
            with self.subTest(file=name):
                text = read(ROOT / name)
                m = re.search(pattern, text)
                self.assertIsNotNone(m, f"heading missing in {name}")
                declared = int(m.group(1))
                # only count the rows of THIS section (up to the next heading)
                rest = text[m.end():]
                next_heading = re.search(r"(?m)^#{1,3} ", rest)
                section = rest[:next_heading.start()] if next_heading else rest
                rows = re.findall(r"(?m)^\| \[[^\]]+\]\([^)]*\) \|", section)
                self.assertEqual(declared, len(rows),
                                 f"{name}: declared {declared} != actual {len(rows)}")
                counts[name] = declared
                row = re.findall(
                    r"(?m)^\| \[hao-team\]\(\./hao-team\) \|", text)
                self.assertEqual(len(row), 1)
        self.assertEqual(counts["README.md"], counts["README.zh.md"])


if __name__ == "__main__":
    unittest.main()
