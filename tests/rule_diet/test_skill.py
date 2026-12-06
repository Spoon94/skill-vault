import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "rule-diet"
SKILL = SKILL_DIR / "SKILL.md"
REFS = SKILL_DIR / "references"
PLAN = ROOT / "docs" / "superpowers" / "plans" / "2026-12-06-rule-diet.md"

FILES = {
    "SKILL.md": (SKILL, 150),
    "references/fix-repeats.md": (REFS / "fix-repeats.md", 100),
    "references/lesson-filter.md": (REFS / "lesson-filter.md", 80),
    "references/ablation-and-metrics.md": (
        REFS / "ablation-and-metrics.md", 150,
    ),
    "references/sources.md": (REFS / "sources.md", 50),
}
WORKFLOW = (
    "SKILL.md",
    "references/fix-repeats.md",
    "references/lesson-filter.md",
    "references/ablation-and-metrics.md",
)
GUARDRAILS = (
    "默认干跑，不自动修改或删除任何文件",
    "删改前逐批经人确认",
    "修改仓库规则使用独立 worktree，修改全局配置前先做时间戳备份",
    "软链或共享目录只标 [shared/symlink]，不通过链接修改或删除源文件",
    "安全与运维红线在对应机械检查上线并验真前禁止删除散文",
)
# A private working directory name, kept split so the plaintext never lands in the repo.
PRIVATE_DIR = "agent-" + "context-audit"
BANNED_PATHS = (
    "/Users/",
    "~/Code/",
    PRIVATE_DIR,
    "poteto-mode",
    "plugins/cache",
    ".cursor/rules",
    ".mdc",
)


def read(path):
    return Path(path).read_text(encoding="utf-8")


def frontmatter(text):
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    return match.group(1) if match else None


class TestRuleDietSkill(unittest.TestCase):
    def require(self, path, rule):
        self.assertTrue(Path(path).is_file(), f"{rule}: missing {path}")
        return read(path)

    def test_all_files_exist(self):
        for rel, (path, _limit) in FILES.items():
            self.assertTrue(
                path.is_file(), f"RD-1: missing rule-diet/{rel}")

    def test_line_limits(self):
        for rel, (path, limit) in FILES.items():
            lines = len(self.require(path, "RD-1").splitlines())
            self.assertLessEqual(
                lines, limit,
                f"RD-1: rule-diet/{rel} has {lines} lines; limit {limit}")

    def test_frontmatter_required_fields(self):
        fm = frontmatter(self.require(SKILL, "RD-2"))
        self.assertIsNotNone(fm, "RD-2: SKILL.md frontmatter is missing")
        self.assertRegex(
            fm, r"(?m)^name:\s*rule-diet\s*$",
            "RD-2: name must be rule-diet")
        match = re.search(r'(?m)^description:\s*"(.*)"\s*$', fm)
        self.assertIsNotNone(
            match, "RD-2: description must be double-quoted")
        self.assertLessEqual(
            len(match.group(1)), 1024,
            "RD-2: description exceeds 1024 characters")
        self.assertRegex(
            fm, r"(?m)^disable-model-invocation:\s*true\s*$",
            "RD-2: disable-model-invocation must be true")
        self.assertRegex(
            fm, r"(?m)^compatibility:\s*\S",
            "RD-2: compatibility must be non-empty")
        self.assertRegex(
            fm, r"(?m)^license:\s*MIT\s*$",
            "RD-2: license must be MIT")

    def test_description_english_and_body_chinese(self):
        text = self.require(SKILL, "RD-3")
        fm = frontmatter(text)
        self.assertIsNotNone(fm, "RD-3: SKILL.md frontmatter is missing")
        match = re.search(r'(?m)^description:\s*"(.*)"\s*$', fm)
        self.assertIsNotNone(match, "RD-3: description is missing")
        self.assertIsNone(
            re.search(r"[一-鿿]", match.group(1)),
            "RD-3: description must not contain Chinese")

        body = text.split("---\n", 2)[2]
        for rel in WORKFLOW:
            if rel == "SKILL.md":
                chunk = body
            else:
                chunk = self.require(REFS / rel.split("/", 1)[1], "RD-3")
            lines = [line for line in chunk.splitlines() if line.strip()]
            chinese = [line for line in lines
                       if re.search(r"[一-鿿]", line)]
            self.assertGreater(
                len(chinese), len(lines) / 2,
                f"RD-3: rule-diet/{rel} body is not mostly Chinese "
                f"({len(chinese)}/{len(lines)} lines)")

    def test_five_guardrails_present(self):
        text = self.require(SKILL, "RD-4")
        for guardrail in GUARDRAILS:
            self.assertIn(
                guardrail, text,
                f"RD-4: missing guardrail {guardrail!r}")

    def test_routing_and_boundaries_present(self):
        text = self.require(SKILL, "RD-5")
        for path in (
            "references/fix-repeats.md",
            "references/lesson-filter.md",
            "references/ablation-and-metrics.md",
        ):
            self.assertIn(
                path, text, f"RD-5: missing routing path {path}")
        for name in ("clarify", "falsify", "tdd-playbook", "skill-creator"):
            self.assertIn(
                name, text, f"RD-5: missing boundary with {name}")

    def test_sources_attribution_complete(self):
        text = self.require(REFS / "sources.md", "RD-6")
        for term in (
            "backnotprop/pstack",
            "MIT",
            "no-prose",
            "correct",
            "reflect",
            "principle-explain-the-number",
            "benchmark-checklist",
            "@poteto",
            "https://x.com/poteto/status/2128595523787431957",
        ):
            self.assertIn(
                term, text, f"RD-6: sources.md missing {term!r}")

    def test_self_contained_no_external_paths(self):
        targets = [
            path for path in SKILL_DIR.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        ]
        targets.append(PLAN)
        for path in targets:
            text = read(path)
            for banned in BANNED_PATHS:
                self.assertNotIn(
                    banned, text,
                    f"RD-7: {path.relative_to(ROOT)} contains {banned!r}")

    def test_readmes_list_rule_diet(self):
        for name, _total, category in (
            ("README.md",
             r"(?m)^## Skill index \((\d+) · by scenario\)$",
             r"(?m)^### Development workflow \((\d+)\)$"),
            ("README.zh.md",
             r"(?m)^## 技能索引（(\d+) 个 · 按场景）$",
             r"(?m)^### 开发流程（(\d+) 个）$"),
        ):
            text = self.require(ROOT / name, "RD-8")
            _count, body = self.category(text, category)
            self.assertEqual(
                len(re.findall(
                    r"(?m)^\|\s*\[rule-diet\]\(\./rule-diet\)\s*\|", body)),
                1,
                f"RD-8: {name} must list rule-diet exactly once")

    def test_readme_counts_match_table_rows(self):
        cases = (
            ("README.md",
             r"(?m)^## Skill index \((\d+) · by scenario\)$",
             r"(?m)^### Development workflow \((\d+)\)$"),
            ("README.zh.md",
             r"(?m)^## 技能索引（(\d+) 个 · 按场景）$",
             r"(?m)^### 开发流程（(\d+) 个）$"),
        )
        for name, total_heading, category_heading in cases:
            text = self.require(ROOT / name, "RD-9")
            _count, category_body = self.category(text, category_heading)
            self.assertEqual(
                len(re.findall(
                    r"(?m)^\|\s*\[rule-diet\]\(\./rule-diet\)\s*\|",
                    category_body)),
                1,
                f"RD-9: {name} must list rule-diet before counting")
            total, index_body = self.section(text, total_heading)
            self.assertEqual(
                total, len(self.rows(index_body)),
                f"RD-9: {name} index total {total} != "
                f"{len(self.rows(index_body))} table rows")
            count, category_body = self.category(text, category_heading)
            self.assertEqual(
                count, len(self.rows(category_body)),
                f"RD-9: {name} category count {count} != "
                f"{len(self.rows(category_body))} table rows")

    def section(self, text, heading):
        match = re.search(heading, text, re.M)
        self.assertIsNotNone(match, f"RD-9: heading not found: {heading}")
        body = text[match.end():]
        nxt = re.search(r"(?m)^## ", body)
        if nxt:
            body = body[:nxt.start()]
        return int(match.group(1)), body

    def category(self, text, heading):
        match = re.search(heading, text, re.M)
        self.assertIsNotNone(match, f"RD-9: heading not found: {heading}")
        body = text[match.end():]
        nxt = re.search(r"(?m)^#{2,3} ", body)
        if nxt:
            body = body[:nxt.start()]
        return int(match.group(1)), body

    def rows(self, body):
        return re.findall(r"(?m)^\|\s*\[[^\]]+\]\([^)]+\)\s*\|", body)

    def test_changelog_mentions_rule_diet(self):
        text = self.require(ROOT / "CHANGELOG.md", "RD-10")
        self.assertRegex(
            text, r"(?m)^## \d{4}-\d{2}-\d{2} · (?:#\d+ )?rule-diet",
            "RD-10: CHANGELOG.md needs a dated rule-diet entry heading")

    def test_plan_doc_exists(self):
        text = self.require(PLAN, "RD-11")
        self.assertTrue(text.strip(), "RD-11: plan doc is empty")
        self.assertLessEqual(
            len(text.splitlines()), 80,
            "RD-11: plan doc exceeds 80 lines")


if __name__ == "__main__":
    unittest.main()
