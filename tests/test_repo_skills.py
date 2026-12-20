"""Repo-wide static checks for the skills in this collection (stdlib only).

Covers: SKILL.md frontmatter validity, skill name/directory agreement,
description YAML-string rules and length, long-SKILL.md lint warnings,
relative resource links in current entry/index docs, bilingual README index
counts, and the upstream manifest coverage/exclusions/frozen state.
"""

import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCAFFOLD_DIRS = ("anthropics/template",)
ROOT_INDEX_DOCS = (
    "README.md",
    "README.zh.md",
    "INSTALL.md",
    "INSTALL.zh.md",
    "AGENTS.md",
    "AGENTS.zh.md",
    "CLAUDE.md",
    "CLAUDE.zh.md",
    "CHANGELOG.md",
)
HISTORICAL_DOCS_EXEMPT = ("docs/superpowers/",)

README_INDEX = {
    "README.md": (
        r"(?m)^## Skill index \((\d+) · by scenario\)$",
        r"(?m)^## ",
    ),
    "README.zh.md": (
        r"(?m)^## 技能索引（(\d+) 个 · 按场景）$",
        r"(?m)^## ",
    ),
}

MAX_DESCRIPTION = 1024
MANUAL_LINE_LINT = 500

ALLOWED_ORIGINS = {"vendored", "derived", "self", "frozen",
                   "upstream_unknown"}
ALLOWED_MERGE = {"overwrite", "diff_only", "skip"}

RECORD_KEYS = (
    "path", "origin", "source", "upstream_repo", "upstream_path",
    "release_tag", "pinned_commit", "upstream_head_at_review", "synced_at",
    "license", "merge_strategy", "local_adaptations",
    "verification_evidence",
)

_FM_RE = re.compile(r"\A---\n(.*?)\n---(?:\n|\Z)", re.S)
_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+):(?:[ \t]+(.*))?$")
_BLOCK_HEADER_RE = re.compile(r"^[|>][+-]?[1-9]?$")
_PLAIN_FORBIDDEN_START = set("-?:,[]{}#&*!|>'\"%@`")
_NESTED_ITEM_RE = re.compile(r"^([ ]+)(?:- (.*)|([A-Za-z0-9_-]+):(?:[ \t]+(.*))?)$")


class FrontmatterError(ValueError):
    pass


def skill_dirs():
    """Every skill directory, sorted, excluding the scaffold template."""
    out = []
    for skill_md in sorted(ROOT.rglob("SKILL.md")):
        if ".git" in skill_md.parts:
            continue
        rel = skill_md.parent.relative_to(ROOT).as_posix()
        if any(rel == ex or rel.startswith(ex + "/") for ex in SCAFFOLD_DIRS):
            continue
        out.append(skill_md.parent)
    return out


def _is_plain_scalar_ok(value):
    if not value:
        return False
    if value[0] in _PLAIN_FORBIDDEN_START:
        return False
    if "\t" in value:
        return False
    if ": " in value or value.endswith(":"):
        return False
    if " #" in value:
        return False
    return True


def _parse_quoted(raw):
    quote = raw[0]
    if len(raw) < 2 or raw[-1] != quote:
        raise FrontmatterError(f"unterminated {quote} string: {raw!r}")
    inner = raw[1:-1]
    if quote == '"':
        out = []
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\":
                if i + 1 >= len(inner):
                    raise FrontmatterError(f"dangling escape in {raw!r}")
                nxt = inner[i + 1]
                if nxt not in ('"', "\\", "/", "n", "t", "r", "u"):
                    raise FrontmatterError(
                        f"unsupported escape \\{nxt} in {raw!r}")
                out.append(nxt if nxt in ('"', "\\", "/") else {
                    "n": "\n", "t": "\t", "r": "\r", "u": "u"}[nxt])
                i += 2
                continue
            if ch == '"':
                raise FrontmatterError(f"unescaped quote in {raw!r}")
            out.append(ch)
            i += 1
        return "".join(out)
    # Single-quoted YAML: a quote is escaped only by doubling it.
    i = 0
    out = []
    while i < len(inner):
        if inner[i] == "'":
            if i + 1 < len(inner) and inner[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            raise FrontmatterError(f"unescaped quote in {raw!r}")
        out.append(inner[i])
        i += 1
    return "".join(out)


def _fold_block(content_lines, style):
    if style.startswith("|"):
        return "\n".join(content_lines)
    out = []
    blank_run = 0
    for line in content_lines:
        if not line:
            blank_run += 1
            continue
        if out:
            out.append("\n" * blank_run if blank_run else " ")
        out.append(line)
        blank_run = 0
    return "".join(out)


def _parse_block_scalar(rest, lines, start):
    style = rest[0]
    content = []
    j = start
    while j < len(lines):
        line = lines[j]
        if line.strip() == "":
            content.append("")
            j += 1
            continue
        if line[0] not in (" ", "\t"):
            break
        if "\t" in line[:len(line) - len(line.lstrip())]:
            raise FrontmatterError("tab indentation in block scalar")
        content.append(line)
        j += 1
    non_empty = [line for line in content if line.strip()]
    indent = min(len(line) - len(line.lstrip(" ")) for line in non_empty) \
        if non_empty else 0
    stripped = [line[indent:] if len(line) >= indent else ""
                for line in content]
    while stripped and stripped[-1] == "":
        stripped.pop()
    return _fold_block(stripped, style), j


def _parse_nested(lines, start):
    nested = []
    j = start
    while j < len(lines):
        line = lines[j]
        if line.strip() == "":
            j += 1
            continue
        if line[0] not in (" ", "\t"):
            break
        if "\t" in line[:len(line) - len(line.lstrip())]:
            raise FrontmatterError("tab indentation in nested block")
        nested.append(line)
        j += 1
    if not nested:
        return None, j
    for line in nested:
        m = _NESTED_ITEM_RE.match(line)
        if not m:
            raise FrontmatterError(f"malformed nested line: {line!r}")
        value = m.group(2) if m.group(2) is not None else m.group(4)
        if value is None or value.strip() == "":
            continue
        value = value.strip()
        if value[0] in ('"', "'"):
            _parse_quoted(value)
        elif not _is_plain_scalar_ok(value):
            raise FrontmatterError(
                f"nested value needs quoting/block scalar: {value!r}")
    return nested, j


def parse_frontmatter(text, where="SKILL.md"):
    m = _FM_RE.match(text)
    if not m:
        raise FrontmatterError(f"{where}: missing YAML frontmatter")
    lines = m.group(1).split("\n")
    data = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "" or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[0] in (" ", "\t"):
            raise FrontmatterError(f"{where}: unexpected indented line {line!r}")
        key_match = _KEY_RE.match(line)
        if not key_match:
            raise FrontmatterError(f"{where}: malformed line {line!r}")
        key = key_match.group(1)
        if key in data:
            raise FrontmatterError(f"{where}: duplicate key {key!r}")
        rest = (key_match.group(2) or "").strip()
        if rest == "":
            nested, j = _parse_nested(lines, i + 1)
            data[key] = nested
            i = j
        elif _BLOCK_HEADER_RE.match(rest):
            value, j = _parse_block_scalar(rest, lines, i + 1)
            data[key] = value
            i = j
        else:
            if rest[0] in ('"', "'"):
                value = _parse_quoted(rest)
            else:
                if not _is_plain_scalar_ok(rest):
                    raise FrontmatterError(
                        f"{where}: {key} is not a valid plain YAML scalar")
                value = rest
            data[key] = value
            i += 1
    return data


def _lint_long_manuals():
    warnings = []
    for directory in skill_dirs():
        skill_md = directory / "SKILL.md"
        count = len(skill_md.read_text(encoding="utf-8").splitlines())
        if count > MANUAL_LINE_LINT:
            rel = skill_md.relative_to(ROOT).as_posix()
            warnings.append(
                f"LINT: {rel} has {count} lines (> {MANUAL_LINE_LINT})")
    return warnings


def _is_historical_exempt(rel_path):
    """Historical archive markdown is exempt; a SKILL.md is never exempt."""
    if rel_path.rsplit("/", 1)[-1] == "SKILL.md":
        return False
    return rel_path.startswith(HISTORICAL_DOCS_EXEMPT)


def link_scan_files():
    """Current entry docs and root index docs; historical archive exempt."""
    files = []
    for name in ROOT_INDEX_DOCS:
        path = ROOT / name
        if path.is_file():
            files.append(path)
    for directory in skill_dirs():
        files.append(directory / "SKILL.md")
    return [p for p in files
            if not _is_historical_exempt(p.relative_to(ROOT).as_posix())]


_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_INLINE_LINK_RE = re.compile(
    r"!?\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+[^)]*)?\)")
_REF_LINK_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(\S+)")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _link_targets(text):
    targets = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        clean = _INLINE_CODE_RE.sub("", line)
        for match in _INLINE_LINK_RE.finditer(clean):
            targets.append(match.group(1) or match.group(2))
        ref = _REF_LINK_RE.match(clean)
        if ref:
            targets.append(ref.group(1))
    return targets


def broken_relative_links():
    broken = []
    for path in link_scan_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(ROOT).as_posix()
        for target in _link_targets(text):
            target = target.strip()
            if not target or target.startswith("#"):
                continue
            if _SCHEME_RE.match(target) or target.startswith("//"):
                continue
            target = target.split("#", 1)[0].split("?", 1)[0]
            if not target or target.startswith("/"):
                continue
            if not (path.parent / target).resolve().exists():
                broken.append((rel, target))
    return broken


def parse_readme_index(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    total_re, next_section_re = README_INDEX[name]
    m = re.search(total_re, text)
    if not m:
        raise AssertionError(f"{name}: skill index heading not found")
    total = int(m.group(1))
    rest = text[m.end():]
    nxt = re.search(next_section_re, rest)
    if nxt:
        rest = rest[:nxt.start()]
    parts = re.split(r"(?m)^### ", rest)[1:]
    sections = []
    for part in parts:
        heading, _, body = part.partition("\n")
        num = re.search(r"[（(][^0-9]*(\d+)", heading)
        rows = re.findall(
            r"(?m)^\| \[[^\]]+\]\(\./([^)]+)\) \|", body)
        sections.append({
            "title": heading.strip(),
            "declared": int(num.group(1)) if num else None,
            "rows": rows,
        })
    return total, sections


def load_manifest():
    return json.loads(
        (ROOT / "docs" / "upstream-manifest.json").read_text(encoding="utf-8"))


class TestSkillFrontmatter(unittest.TestCase):
    def test_every_skill_has_valid_yaml_frontmatter_and_matching_name(self):
        dirs = skill_dirs()
        self.assertGreater(len(dirs), 0)
        for directory in dirs:
            rel = directory.relative_to(ROOT).as_posix()
            with self.subTest(skill=rel):
                text = (directory / "SKILL.md").read_text(encoding="utf-8")
                fm = parse_frontmatter(text, where=rel)
                name = fm.get("name")
                self.assertIsInstance(name, str, f"{rel}: name must be a string")
                self.assertEqual(name, directory.name,
                                 f"{rel}: name must equal directory name")
                self.assertRegex(name, r"^[a-z0-9][a-z0-9-]*$")
                self.assertLessEqual(len(name), 64)
                self.assertIn("description", fm,
                              f"{rel}: description is required")

    def test_descriptions_are_yaml_strings_within_limit(self):
        for directory in skill_dirs():
            rel = directory.relative_to(ROOT).as_posix()
            with self.subTest(skill=rel):
                text = (directory / "SKILL.md").read_text(encoding="utf-8")
                fm = parse_frontmatter(text, where=rel)
                desc = fm.get("description")
                self.assertIsInstance(desc, str, f"{rel}: description must be a string")
                self.assertTrue(desc.strip(), f"{rel}: description is empty")
                self.assertLessEqual(
                    len(desc), MAX_DESCRIPTION,
                    f"{rel}: description length {len(desc)} > {MAX_DESCRIPTION}")

    def test_long_manual_is_a_lint_warning_only(self):
        warnings = _lint_long_manuals()
        for warning in warnings:
            print(warning)
        # The validator never fails on length; it only reports warnings.
        self.assertIsInstance(warnings, list)
        self.assertTrue(
            all(w.startswith("LINT: ") for w in warnings))


class TestRelativeLinks(unittest.TestCase):
    def test_relative_links_in_current_docs_resolve(self):
        broken = broken_relative_links()
        self.assertEqual(broken, [], f"broken relative links: {broken}")

    def test_historical_docs_are_exempt_but_skill_md_is_never_exempt(self):
        self.assertTrue(
            _is_historical_exempt("docs/superpowers/plans/old-plan.md"))
        self.assertFalse(
            _is_historical_exempt("docs/superpowers/plans/SKILL.md"))
        self.assertFalse(_is_historical_exempt("hao/SKILL.md"))
        scanned = {p.relative_to(ROOT).as_posix() for p in link_scan_files()}
        for directory in skill_dirs():
            rel = (directory / "SKILL.md").relative_to(ROOT).as_posix()
            self.assertIn(rel, scanned)
        self.assertFalse(
            any(p.startswith(HISTORICAL_DOCS_EXEMPT) for p in scanned
                if not p.endswith("/SKILL.md")))


class TestReadmeIndex(unittest.TestCase):
    def test_bilingual_readme_categories_match_headings_and_rows(self):
        en_total, en_sections = parse_readme_index("README.md")
        zh_total, zh_sections = parse_readme_index("README.zh.md")
        self.assertEqual(len(en_sections), 6)
        self.assertEqual(len(zh_sections), 6)
        for lang, total, sections in (
                ("README.md", en_total, en_sections),
                ("README.zh.md", zh_total, zh_sections)):
            for section in sections:
                with self.subTest(lang=lang, title=section["title"]):
                    self.assertIsNotNone(section["declared"])
                    self.assertEqual(
                        section["declared"], len(section["rows"]),
                        f"{lang}: {section['title']!r} heading count "
                        f"{section['declared']} != {len(section['rows'])} rows")
            self.assertEqual(
                total, sum(s["declared"] for s in sections),
                f"{lang}: total {total} != category sum")
        self.assertEqual(
            [s["declared"] for s in en_sections],
            [s["declared"] for s in zh_sections],
            "README.md and README.zh.md category counts differ")

    def test_readme_index_covers_every_skill_exactly(self):
        expected = {d.relative_to(ROOT).as_posix() for d in skill_dirs()}
        for lang in ("README.md", "README.zh.md"):
            total, sections = parse_readme_index(lang)
            rows = [row for section in sections for row in section["rows"]]
            with self.subTest(lang=lang):
                self.assertEqual(len(rows), len(set(rows)),
                                 "duplicate skill rows")
                self.assertEqual(len(rows), total)
                self.assertEqual(set(rows), expected)


class TestUpstreamManifest(unittest.TestCase):
    def test_manifest_covers_every_skill_exactly(self):
        manifest = load_manifest()
        self.assertEqual(manifest.get("schema_version"), 1)
        self.assertIsInstance(manifest.get("sources"), dict)
        records = manifest.get("skills")
        self.assertIsInstance(records, list)
        paths = [r.get("path") for r in records]
        self.assertEqual(len(paths), len(set(paths)), "duplicate paths")
        expected = {d.relative_to(ROOT).as_posix() for d in skill_dirs()}
        self.assertEqual(set(paths), expected)
        for rec in records:
            with self.subTest(path=rec.get("path")):
                for key in RECORD_KEYS:
                    self.assertIn(key, rec)
                self.assertIn(rec["origin"], ALLOWED_ORIGINS)
                self.assertIn(rec["merge_strategy"], ALLOWED_MERGE)
                self.assertTrue((ROOT / rec["path"] / "SKILL.md").is_file())
                if rec.get("verification_evidence") is not None:
                    self.assertTrue(rec["verification_evidence"])
                if rec["source"] is not None:
                    self.assertIn(rec["source"], manifest["sources"])
                    self.assertEqual(
                        rec["upstream_repo"],
                        manifest["sources"][rec["source"]]["upstream_repo"])

    def test_manifest_excluded_paths_do_not_exist(self):
        manifest = load_manifest()
        for source_id, source in manifest["sources"].items():
            with self.subTest(source=source_id):
                self.assertIn("local_root", source)
                self.assertIn("excluded_paths", source)
                self.assertIsInstance(source["excluded_paths"], list)
                root = source["local_root"]
                for excluded in source["excluded_paths"]:
                    self.assertIsInstance(excluded, str)
                    self.assertTrue(
                        excluded == root or excluded.startswith(root + "/"),
                        f"{excluded} is outside {root}")
                    self.assertFalse(
                        (ROOT / excluded).exists(),
                        f"excluded path exists: {excluded}")

    def test_frozen_skills_are_skip_only_and_untouched_by_sync(self):
        manifest = load_manifest()
        frozen = [r for r in manifest["skills"]
                  if r["origin"] == "frozen"]
        self.assertGreater(len(frozen), 0)
        for rec in frozen:
            with self.subTest(path=rec["path"]):
                self.assertEqual(rec["merge_strategy"], "skip")
        main = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--verify", "origin/main"],
            capture_output=True, text=True)
        if main.returncode != 0:
            self.skipTest("origin/main not available")
        for rec in frozen:
            diff = subprocess.run(
                ["git", "-C", str(ROOT), "diff", "--name-only",
                 "origin/main...HEAD", "--", rec["path"]],
                capture_output=True, text=True)
            self.assertEqual(diff.returncode, 0, diff.stderr)
            self.assertEqual(diff.stdout.strip(), "",
                             f"frozen skill modified: {rec['path']}")


if __name__ == "__main__":
    unittest.main()
