import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HAO = ROOT / "hao"
REFS = HAO / "references"
PLAN = ROOT / "docs" / "superpowers" / "plans" / "2026-12-06-hao-pstack-references.md"

FILES = {
    "evidence-review.md": (REFS / "evidence-review.md", 85,
                           ("blast-radius", "interrogate")),
    "decision-log.md": (REFS / "decision-log.md", 75,
                        ("show-me-your-work",)),
    "handoff-brief.md": (REFS / "handoff-brief.md", 55,
                         ("ketchup", "recall")),
    "architect-principles.md": (
        REFS / "architect-principles.md", 65,
        (
            "architect",
            "principle-boundary-discipline",
            "principle-make-operations-idempotent",
            "principle-separate-before-serializing-shared-state",
            "principle-model-the-domain",
            "principle-type-system-discipline",
            "principle-minimize-reader-load",
        ),
    ),
}
# A private working directory name, kept split so the plaintext never lands in the repo.
PRIVATE_DIR = "agent-" + "context-audit"
BANNED = (
    "/Users/",
    "~/Code/",
    PRIVATE_DIR,
    "poteto-mode",
    ".cursor/",
    ".mdc",
    "plugins/cache",
    'environment: "cloud"',
)


def read(path):
    return Path(path).read_text(encoding="utf-8")


class TestPstackReferences(unittest.TestCase):
    def require(self, path, rule):
        self.assertTrue(Path(path).is_file(), f"{rule}: missing {path}")
        return read(path)

    def test_references_exist_and_fit_limits(self):
        for name, (path, limit, _skills) in FILES.items():
            text = self.require(path, "HAO-P1")
            self.assertLessEqual(
                len(text.splitlines()), limit,
                f"HAO-P1: {name} exceeds {limit} lines")
        self.assertTrue(PLAN.is_file(), "HAO-P1: implementation plan missing")
        self.assertTrue(read(PLAN).strip(), "HAO-P1: implementation plan empty")
        self.assertLessEqual(
            len(read(PLAN).splitlines()), 80,
            "HAO-P1: implementation plan exceeds 80 lines")

    def test_attribution_complete(self):
        for name, (path, _limit, skills) in FILES.items():
            text = self.require(path, "HAO-P2")
            for term in ("backnotprop/pstack", "MIT", *skills):
                self.assertIn(
                    term, text,
                    f"HAO-P2: {name} missing upstream term {term!r}")

    def test_no_external_paths(self):
        for name, (path, _limit, _skills) in FILES.items():
            text = self.require(path, "HAO-P3")
            for banned in BANNED:
                self.assertNotIn(
                    banned, text,
                    f"HAO-P3: {name} contains {banned!r}")
        plan = self.require(PLAN, "HAO-P3")
        for banned in BANNED:
            self.assertNotIn(
                banned, plan,
                f"HAO-P3: implementation plan contains {banned!r}")

    def test_pointers_present(self):
        skill = self.require(HAO / "SKILL.md", "HAO-P4")
        for name in FILES:
            self.assertIn(
                f"references/{name}", skill,
                f"HAO-P4: SKILL.md missing pointer to {name}")

        workflow = self.require(REFS / "workflow.md", "HAO-P4")
        for name in ("evidence-review.md", "decision-log.md",
                     "handoff-brief.md"):
            self.assertIn(
                f"references/{name}", workflow,
                f"HAO-P4: workflow.md missing pointer to {name}")

        roles = self.require(REFS / "roles.md", "HAO-P4")
        self.assertIn("references/architect-principles.md", roles,
                      "HAO-P4: roles.md missing architect pointer")

        readme = self.require(HAO / "README.md", "HAO-P4")
        for name in FILES:
            self.assertIn(
                name, readme,
                f"HAO-P4: hao/README.md missing {name}")

    def test_workflow_has_b1_boundary(self):
        text = self.require(REFS / "workflow.md", "HAO-P5")
        for term in ("\u4eba\u5728\u73af", "\u81ea\u4e3b\u6a21\u5f0f", "\u53ef\u9006\u5bf9\u5916\u52a8\u4f5c", "\u4e0d\u53ef\u9006\u52a8\u4f5c",
                     "\u4e0d\u63a8\u5230 main"):
            self.assertIn(term, text, f"HAO-P5: workflow.md missing {term!r}")
        self.assertTrue(
            "\u5408\u5e76 PR \u53ea\u7531\u4eba" in text or "\u901a\u8fc7\u5408\u5e76 PR \u5b8c\u6210" in text,
            "HAO-P5: workflow.md missing the human-only merge boundary")


if __name__ == "__main__":
    unittest.main()
