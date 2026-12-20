import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "tdd-playbook"
SKILL = SKILL_DIR / "SKILL.md"
REFS = SKILL_DIR / "references"
TEST_DIR = ROOT / "tests" / "tdd_playbook"
SOURCES = REFS / "sources.md"

WORKFLOW = (
    "SKILL.md",
    "references/discipline.md",
    "references/tasking.md",
    "references/test-design.md",
    "references/test-strategy.md",
    "references/test-honesty.md",
    "references/schools.md",
    "references/refactoring.md",
)
ALL_DOCS = WORKFLOW + ("references/sources.md",)
LIMITS = {
    "SKILL.md": 170,
    "references/discipline.md": 100,
    "references/tasking.md": 90,
    "references/test-design.md": 110,
    "references/test-strategy.md": 90,
    "references/test-honesty.md": 90,
    "references/schools.md": 110,
    "references/refactoring.md": 100,
    "references/sources.md": 80,
}

# Course identifiers are kept escaped; never restore them as plaintext here.
COURSE_IDENTIFIERS = [
    "\u5f90\u660a", "70\u8bb2", "\u6781\u5ba2\u65f6\u95f4",
    "\u6781\u5ba2\u90a6", "geektim\x65", "geekban\x67",
    "TDD\u9879\u76ee\u5b9e\u6218",
]
COURSE_PROJECTS = [
    "DI_Containe\x72", "di-containe\x72", "RESTful_AP\x49",
    "restful-ap\x69", "ContextConfi\x67", "InjectionProvide\x72",
    "ResourceRoute\x72",
]
STANDALONE_CLASS = "\x41rgs"
COURSE_TERMS = ["\u529f\u80fd\u4e0a\u4e0b\u6587", "\u9a71\u52a8\u6781\u9650"]

LANG_TAGS = {
    "python", "java", "typescript", "javascript", "js", "ts", "go",
    "rust", "csharp", "cpp", "ruby", "kotlin", "swift", "scala", "php",
    "bash", "sh", "zsh", "sql", "c",
}
TOOL_WORDS = (
    "junit", "mockito", "pytest", "jest", "vitest", "mocha", "rspec",
    "npm test", "mvn test", "gradle test", "cargo test", "pict", "pypict",
    "lcov", "aqe",
)
EXACT_TERMS = (
    "TDD 铁律", "验红", "验绿", "垂直切片", "最小实现", "反借口",
    "公共边界", "测试清单", "先拆解再驱动", "等价类划分", "边界值分析",
    "判定表", "状态迁移", "场景法", "基于性质的测试", "两两组合",
    "Example Mapping", "特征测试", "测试四阶段", "Arrange-Act-Assert",
    "状态验证", "活规格", "测试诚实性", "变更探测器", "变异自查",
    "测行为不测文本", "经典学派", "伦敦学派", "三角测量", "Dummy",
    "Stub", "Fake", "Spy", "Mock", "假时钟", "循环内微重构",
    "跨切片结构重构", "行为保持边界", "提取方法", "内联方法",
    "引入参数", "引入字段", "重构到模式", "大粒度测试拆小",
)


def read(path):
    return Path(path).read_text(encoding="utf-8")


def require(case, path, rule):
    rel = Path(path).relative_to(ROOT)
    case.assertTrue(Path(path).is_file(), f"{rule}: missing {rel}")
    return read(path)


def docs_in(directory):
    if not directory.is_dir():
        return []
    return [p for p in sorted(directory.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts]


def workflow_text(case, rule):
    require(case, SKILL, rule)
    parts = []
    for rel in WORKFLOW:
        parts.append(require(case, ROOT / "tdd-playbook" / rel, rule))
    return "\n".join(parts)


def frontmatter(case, rule):
    text = require(case, SKILL, rule)
    m = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    case.assertIsNotNone(m, f"{rule}: SKILL.md frontmatter is missing")
    return m.group(1)


class TestTDD1Structure(unittest.TestCase):
    def test_nine_files_exist(self):
        for rel in ALL_DOCS:
            path = ROOT / "tdd-playbook" / rel
            self.assertTrue(path.is_file(),
                            f"TDD-1: missing tdd-playbook/{rel}")

    def test_line_limits(self):
        for rel, limit in LIMITS.items():
            text = require(self, ROOT / "tdd-playbook" / rel, "TDD-1")
            lines = len(text.splitlines())
            self.assertLessEqual(
                lines, limit,
                f"TDD-1: tdd-playbook/{rel} has {lines} lines; limit {limit}")

    def test_frontmatter(self):
        fm = frontmatter(self, "TDD-1")
        self.assertRegex(fm, r"(?m)^name:\s*tdd-playbook\s*$",
                         "TDD-1: SKILL.md name must be tdd-playbook")
        m = re.search(r'(?m)^description:\s*"(.*)"\s*$', fm)
        self.assertIsNotNone(
            m, "TDD-1: SKILL.md description must be double-quoted")
        desc = m.group(1)
        self.assertLessEqual(len(desc), 1024,
                             "TDD-1: SKILL.md description exceeds 1024 chars")
        self.assertIsNone(
            re.search(r"[一-鿿]", desc),
            "TDD-1: SKILL.md description must not contain Chinese")
        self.assertRegex(fm, r"(?m)^compatibility:\s*\S",
                         "TDD-1: SKILL.md must declare compatibility")

    def test_workflow_bodies_are_mostly_chinese(self):
        for rel in WORKFLOW:
            text = require(self, ROOT / "tdd-playbook" / rel, "TDD-1")
            lines = [l for l in text.splitlines() if l.strip()]
            cn = [l for l in lines if re.search(r"[一-鿿]", l)]
            self.assertGreater(
                len(cn), len(lines) / 2,
                f"TDD-1: tdd-playbook/{rel} body is not mostly Chinese "
                f"({len(cn)}/{len(lines)} lines)")


class TestTDD2Sanitization(unittest.TestCase):
    def scan_files(self):
        self.assertTrue(SKILL_DIR.is_dir(),
                        "TDD-2: tdd-playbook/ does not exist")
        files = docs_in(SKILL_DIR) + docs_in(TEST_DIR)
        docs = ROOT / "docs" / "superpowers"
        if docs.is_dir():
            files += [p for p in sorted(docs.rglob("*"))
                      if p.is_file()
                      and ("tdd-skill" in p.name or "tdd-playbook" in p.name)]
        return files

    def assert_absent(self, files, terms, label, ignore_case=True,
                      ascii_bounds=False):
        for idx, term in enumerate(terms):
            pattern = re.escape(term)
            if ascii_bounds:
                pattern = (r"(?<![A-Za-z0-9_])" + pattern
                           + r"(?![A-Za-z0-9_])")
            flags = re.IGNORECASE if ignore_case else 0
            rx = re.compile(pattern, flags)
            for path in files:
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertIsNone(
                    rx.search(text),
                    f"TDD-2: {label}[{idx}] appears in "
                    f"{path.relative_to(ROOT)}")

    def test_no_forbidden_course_terms(self):
        files = self.scan_files()
        self.assert_absent(files, COURSE_IDENTIFIERS, "course identifier")
        self.assert_absent(files, COURSE_PROJECTS, "course project")
        self.assert_absent(files, [STANDALONE_CLASS], "standalone class",
                           ignore_case=False, ascii_bounds=True)
        self.assert_absent(files, COURSE_TERMS, "course term")

    def test_sources_has_at_least_ten_borrow_rows(self):
        text = require(self, SOURCES, "TDD-2")
        self.assertTrue(text.strip(), "TDD-2: references/sources.md is empty")
        rows, in_table = [], False
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped.startswith("|"):
                continue
            if re.match(r"^\|[\s:|-]+\|$", stripped):
                in_table = True
                continue
            if in_table:
                rows.append(stripped)
        borrow = [r for r in rows if "/" in r and r.count("|") >= 3]
        self.assertGreaterEqual(
            len(borrow), 10,
            "TDD-2: references/sources.md has only "
            f"{len(borrow)} repository+borrow table rows; need >= 10")


class TestTDD3LanguageAgnostic(unittest.TestCase):
    def test_no_language_tagged_fences(self):
        self.assertTrue(SKILL_DIR.is_dir(),
                        "TDD-3: tdd-playbook/ does not exist")
        for path in docs_in(SKILL_DIR):
            text = read(path)
            for m in re.finditer(r"(?m)^```([^\n`]*)$", text):
                info = m.group(1).strip().lower()
                if not info:
                    continue
                first = re.split(r"[\s{,]", info)[0]
                self.assertNotIn(
                    first, LANG_TAGS,
                    f"TDD-3: {path.relative_to(ROOT)} has a "
                    f"language-tagged fence ```{info}")

    def test_no_hardcoded_framework_or_tool_words(self):
        for rel in WORKFLOW:
            text = require(self, ROOT / "tdd-playbook" / rel, "TDD-3")
            for word in TOOL_WORDS:
                rx = re.compile(
                    r"(?<![A-Za-z0-9_])" + re.escape(word)
                    + r"(?![A-Za-z0-9_])", re.IGNORECASE)
                self.assertIsNone(
                    rx.search(text),
                    f"TDD-3: tdd-playbook/{rel} mentions a bound tool word "
                    f"({word!r})")

    def test_skill_has_probe_instruction_and_command_placeholder(self):
        text = require(self, SKILL, "TDD-3")
        self.assertIn("探测并遵循项目既有测试约定", text,
                      "TDD-3: SKILL.md missing the probe instruction")
        self.assertIn("<项目测试命令>", text,
                      "TDD-3: SKILL.md missing the command placeholder")


class TestTDD4Glossary(unittest.TestCase):
    def test_exact_terms_are_present(self):
        text = workflow_text(self, "TDD-4")
        for term in EXACT_TERMS:
            self.assertIn(term, text,
                          f"TDD-4: missing required term {term!r}")

    def test_public_boundary_and_seam(self):
        text = workflow_text(self, "TDD-4")
        self.assertIn("公共边界", text,
                      "TDD-4: missing required term '公共边界'")
        self.assertRegex(text, r"(?i)seam",
                         "TDD-4: missing required term 'seam'")

    def test_generic_phrase_distances(self):
        text = workflow_text(self, "TDD-4")
        self.assertRegex(
            text, r"复现[\s\S]{0,12}?失败测试",
            "TDD-4: '复现…失败测试' must be within 12 characters")
        self.assertRegex(
            text, r"全量[\s\S]{0,6}?(?:回归|套件)",
            "TDD-4: '全量…回归/套件' must be within 6 characters")

    def test_description_declares_standalone_and_self_contained(self):
        fm = frontmatter(self, "TDD-4")
        m = re.search(r'(?m)^description:\s*"(.*)"\s*$', fm)
        self.assertIsNotNone(
            m, "TDD-4: SKILL.md description must be double-quoted")
        desc = m.group(1)
        low = desc.lower()
        self.assertTrue(
            "standalone" in low or "self-contained" in low,
            "TDD-4: description must say standalone or self-contained")
        self.assertTrue(
            "language-agnostic" in low or "no specific language" in low,
            "TDD-4: description must say it is language-agnostic")
        self.assertNotIn(
            "superpowers/", desc,
            "TDD-4: description must not name a removed skill")


class TestTDD5RootDocs(unittest.TestCase):
    CASES = (
        ("README.md", r"(?m)^## Skill index \((\d+) · by scenario\)$",
         r"(?m)^### Development workflow \((\d+)\)$"),
        ("README.zh.md", r"(?m)^## 技能索引（(\d+) 个 · 按场景）$",
         r"(?m)^### 开发流程（(\d+) 个）$"),
    )

    def section(self, text, heading):
        m = re.search(heading, text, re.M)
        self.assertIsNotNone(m, f"TDD-5: heading not found: {heading}")
        body = text[m.end():]
        nxt = re.search(r"(?m)^## ", body)
        if nxt:
            body = body[:nxt.start()]
        return int(m.group(1)), body

    def category(self, text, heading):
        m = re.search(heading, text, re.M)
        self.assertIsNotNone(m, f"TDD-5: heading not found: {heading}")
        body = text[m.end():]
        nxt = re.search(r"(?m)^#{2,3} ", body)
        if nxt:
            body = body[:nxt.start()]
        return int(m.group(1)), body

    def rows(self, body):
        return re.findall(r"(?m)^\|\s*\[[^\]]+\]\([^)]+\)\s*\|", body)

    def test_readmes_list_tdd_playbook(self):
        for name, _total, category in self.CASES:
            text = require(self, ROOT / name, "TDD-5")
            _count, body = self.category(text, category)
            self.assertEqual(
                len(re.findall(
                    r"(?m)^\|\s*\[tdd-playbook\]\(\./tdd-playbook\)\s*\|",
                    body)), 1,
                f"TDD-5: {name} Development workflow must list "
                "tdd-playbook exactly once")

    def test_readme_counts_match_table_rows(self):
        for name, total_heading, category_heading in self.CASES:
            text = require(self, ROOT / name, "TDD-5")
            _count, body = self.category(text, category_heading)
            self.assertEqual(
                len(re.findall(
                    r"(?m)^\|\s*\[tdd-playbook\]\(\./tdd-playbook\)\s*\|",
                    body)), 1,
                f"TDD-5: {name} must list tdd-playbook before counting")
            total, index_body = self.section(text, total_heading)
            self.assertEqual(
                total, len(self.rows(index_body)),
                f"TDD-5: {name} index total {total} != "
                f"{len(self.rows(index_body))} table rows")
            count, category_body = self.category(text, category_heading)
            self.assertEqual(
                count, len(self.rows(category_body)),
                f"TDD-5: {name} category count {count} != "
                f"{len(self.rows(category_body))} table rows")

    def test_changelog_mentions_tdd_playbook(self):
        text = require(self, ROOT / "CHANGELOG.md", "TDD-5")
        self.assertIn("tdd-playbook", text,
                      "TDD-5: CHANGELOG.md must mention tdd-playbook")


if __name__ == "__main__":
    unittest.main()
