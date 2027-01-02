"""Static checks for the decision-replay skill and its root documentation."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
import test_repo_skills as repo  # noqa: E402

SKILL_DIR = ROOT / "decision-replay"
SKILL = SKILL_DIR / "SKILL.md"
SCRIPT = SKILL_DIR / "scripts" / "compare.py"
MAP_EN = ROOT / "docs" / "images" / "skill-map.svg"
MAP_ZH = ROOT / "docs" / "images" / "skill-map.zh.svg"


def require(case, path):
    case.assertTrue(Path(path).is_file(), f"missing file: {path}")
    return Path(path).read_text(encoding="utf-8")


class TestDecisionReplaySkill(unittest.TestCase):
    def test_skill_frontmatter_and_unquoted_switch(self):
        text = require(self, SKILL)
        fm = repo.parse_frontmatter(text, where="decision-replay/SKILL.md")
        self.assertEqual(fm.get("name"), "decision-replay")
        self.assertEqual(fm.get("license"), "MIT")
        match = re.search(r'(?m)^description:\s*"(.*)"\s*$', text)
        self.assertIsNotNone(match, "description must be double-quoted")
        desc = match.group(1)
        self.assertTrue(desc.strip(), "description is empty")
        self.assertLessEqual(len(desc), 1024, "description too long")
        self.assertIsNone(re.search(r"[\u4e00-\u9fff]", desc),
                          "description must be English")
        self.assertRegex(
            text,
            r"(?m)^disable-model-invocation: true$",
            "disable-model-invocation must be unquoted true")
        self.assertIsNone(
            re.search(r'(?m)^disable-model-invocation:\s*["\']', text),
            "disable-model-invocation must not be quoted")
        body = text.split("---", 2)[2]
        lines = [lin for lin in body.splitlines() if lin.strip()]
        cn = [lin for lin in lines if re.search(r"[\u4e00-\u9fff]", lin)]
        self.assertGreater(len(cn), len(lines) / 2,
                           "skill body should be mostly Chinese")

    def test_skill_names_guardrails_and_boundaries(self):
        text = require(self, SKILL)
        for term in (
                "decision-replay", "点名", "一个决定",
                "沿用", "局部修订", "撤回", "待核",
                "唯一下一步", "恢复条件", "责任",
                "不执行", "不改文件", "不发送", "不派发",
                "不能", "授权", "rule-diet", "构思"):
            self.assertIn(term, text, f"SKILL.md missing boundary term {term!r}")
        self.assertNotIn("双方各给", text)
        self.assertNotIn("双样", text)

    def test_skill_files_are_self_contained_and_clean(self):
        self.assertTrue(SKILL_DIR.is_dir(), "missing decision-replay directory")
        self.assertTrue(SKILL.is_file(), "missing decision-replay/SKILL.md")
        self.assertTrue(SCRIPT.is_file(), "missing decision-replay/scripts/compare.py")
        files = sorted(p for p in SKILL_DIR.rglob("*")
                       if p.is_file() and "__pycache__" not in p.parts)
        rels = [p.relative_to(SKILL_DIR).as_posix() for p in files]
        self.assertEqual(rels, ["SKILL.md", "scripts/compare.py"])
        banned = (
            "/" + "Users/",
            "~/" + "Code/",
            "agent-" + "context-audit",
            "Clo" + "ses #",
            "Fix" + "es #",
            "\u8bc4\u5ba1" + "\u901a\u8fc7",
        )
        for path in files:
            text = path.read_text(encoding="utf-8")
            for token in banned:
                self.assertNotIn(token, text,
                                 f"{path.name} contains banned text")
        # The optional script imports only a small stdlib subset: no network,
        # subprocess, local config or third-party modules.
        script = require(self, SCRIPT)
        self.assertNotRegex(
            script,
            r"(?m)^\s*(?:import|from)\s+"
            r"(?:socket|subprocess|urllib|http|requests|shutil|tempfile)\b")
        self.assertNotIn("os.system", script)
        self.assertNotIn("os.popen", script)

    def test_readme_indexes_list_decision_replay_from_actual_dirs(self):
        dirs = repo.skill_dirs()
        rels = [d.relative_to(ROOT).as_posix() for d in dirs]
        self.assertIn("decision-replay", rels)
        actual = len(rels)
        self.assertEqual(actual, len(set(rels)))
        for name in ("README.md", "README.zh.md"):
            total, sections = repo.parse_readme_index(name)
            self.assertEqual(total, actual,
                             f"{name}: total must equal actual skill dirs")
            dev = [s for s in sections
                   if "Development workflow" in s["title"]
                   or "开发流程" in s["title"]]
            self.assertEqual(len(dev), 1, f"{name}: one workflow section")
            section = dev[0]
            self.assertIn("decision-replay", section["rows"],
                          f"{name}: missing decision-replay row")
            self.assertEqual(section["declared"], len(section["rows"]))
        for name in ("README.md", "README.zh.md"):
            text = require(self, ROOT / name)
            self.assertRegex(
                text, r"decision-replay",
                f"{name}: missing decision-replay reference")

    def test_skill_maps_title_counts_and_workflow_entry(self):
        dirs = repo.skill_dirs()
        actual = len(dirs)
        en = require(self, MAP_EN)
        zh = require(self, MAP_ZH)
        en_match = re.search(r"Skill map · (\d+) skills", en)
        zh_match = re.search(r"技能全景 · (\d+) 个", zh)
        self.assertIsNotNone(en_match, "English map title not found")
        self.assertIsNotNone(zh_match, "Chinese map title not found")
        self.assertEqual(int(en_match.group(1)), actual)
        self.assertEqual(int(zh_match.group(1)), actual)
        self.assertIn("decision-replay", en)
        self.assertIn("decision-replay", zh)

    def test_manifest_record_installs_and_changelog(self):
        manifest = repo.load_manifest()
        records = [r for r in manifest["skills"]
                   if r.get("path") == "decision-replay"]
        self.assertEqual(len(records), 1, "missing manifest record")
        rec = records[0]
        self.assertEqual(rec.get("origin"), "self")
        self.assertEqual(rec.get("merge_strategy"), "skip")
        self.assertEqual(rec.get("license"), "MIT")
        self.assertIsNone(rec.get("source"))
        self.assertIsNone(rec.get("upstream_repo"))
        self.assertIsNone(rec.get("upstream_path"))
        self.assertIsNone(rec.get("pinned_commit"))
        evidence = rec.get("verification_evidence") or ""
        self.assertTrue(evidence.strip(), "manifest evidence is empty")
        self.assertIn("https://", evidence)
        self.assertIn("6806285", evidence)
        self.assertIn("independently authored", evidence)
        for name in ("INSTALL.md", "INSTALL.zh.md"):
            text = require(self, ROOT / name)
            self.assertIn("decision-replay", text)
            self.assertIn("Python 3.9", text)
        changelog = require(self, ROOT / "CHANGELOG.md")
        self.assertRegex(changelog, r"(?m)^## .*decision-replay")


if __name__ == "__main__":
    unittest.main()
