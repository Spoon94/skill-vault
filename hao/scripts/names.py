"""hao — tiered agent collaboration CLI: name pool parser.

Parses references/names.md into NAMES: {group: {theme, keywords_zh, keywords_en, names}.
Also exports RESERVED (hao/herdr reserved words) and GRAY (sensitive words).
"""
import os
import re

_RESERVED_STR = (
    "wait done list read test agent name ask clear doctor suggest status export import "
    "restore pane idle working blocked unknown hat hao herdr task token scope label role "
    "machine session tab workspace terminal send prompt focus split close attach config "
    "input layout move resize server start swap update open report view watch cancel abort say result"
)
RESERVED = set(_RESERVED_STR.split())

_GRAY_STR = (
    "corona coven chapel censer bless karma creed faith oath angel spirit grace mercy "
    "pardon lamb dove revere saint fairy genie magic spell combat bruise attack harm hurt "
    "abuse evil vice cull clash claw crack cringe crook crush diet beard brawn greek roman "
    "latin kanji hanzi pinyin hangul kana hira hebrew arabic cyril thai hindi urdu farsi "
    "tamil telugu zulu maori"
)
GRAY = set(_GRAY_STR.split())


def _load(path=None):
    if path is None:
        try:
            here = os.path.dirname(os.path.abspath(__file__))
        except NameError:
            here = os.path.dirname(os.path.abspath(_load.__code__.co_filename))
        for cand in (os.path.join(here, "..", "references", "names.md"),
                     os.path.join(os.getcwd(), "references", "names.md")):
            if os.path.exists(cand):
                path = cand
                break
    names = {}
    group = theme = kw_zh = kw_en = None
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    for line in lines:
        line = line.rstrip("\n")
        if line.startswith("## "):
            group = line[3:].strip()
            names[group] = {"names": [], "keywords_zh": [], "keywords_en": [], "theme": ""}
        elif line.startswith("Theme:"):
            names[group]["theme"] = line[len("Theme:"):].strip()
        elif line.startswith("Keywords (zh):"):
            names[group]["keywords_zh"] = [k.strip() for k in line[len("Keywords (zh):"):].split("/") if k.strip()]
        elif line.startswith("Keywords (en):"):
            names[group]["keywords_en"] = [k.strip() for k in line[len("Keywords (en):"):].split("/") if k.strip()]
        elif line.startswith("- `"):
            m = re.match(r"- `([a-z]{4,6})`", line)
            if m:
                names[group]["names"].append(m.group(1))
    return names


NAMES = _load()


ROLE_RE = re.compile(r"^[a-z]{7,20}$")
TIERS = ("top", "mid", "low")
_ROLE_ROW = re.compile(
    r"^\|\s*`([^`]+)`\s*\|\s*(top|mid|low)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*"
    r"(?:\|\s*([^|]*?)\s*(?:\|\s*([^|]*?)\s*)?)?\|\s*$")


def _load_roles(path=None):
    if path is None:
        try:
            here = os.path.dirname(os.path.abspath(__file__))
        except NameError:
            here = os.path.dirname(os.path.abspath(
                _load_roles.__code__.co_filename))
        for cand in (os.path.join(here, "..", "references", "roles.md"),
                     os.path.join(os.getcwd(), "references", "roles.md")):
            if os.path.exists(cand):
                path = cand
                break
    roles = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = _ROLE_ROW.match(line)
            if m:
                roles[m.group(1)] = {"tier": m.group(2), "group": m.group(3),
                                     "duty": m.group(4),
                                     "forbid": (m.group(5) or "").strip(),
                                     "deliverable": (m.group(6) or "").strip()}
    for role in roles:
        if not ROLE_RE.match(role):
            raise ValueError(f"invalid role name: {role!r}")
    return roles


ROLES = _load_roles()


def tier_of(role):
    meta = ROLES.get(role or "")
    return meta["tier"] if meta else None


_FORMATION_ROW = re.compile(
    r"^\|\s*`([a-z][a-z-]*)`\s*\|\s*[^|`]*`([a-z][a-z-]*)`\s*\|\s*`([a-z][a-z-]*)`\s*\|\s*$")


def _load_formations(path=None):
    if path is None:
        try:
            here = os.path.dirname(os.path.abspath(__file__))
        except NameError:
            here = os.path.dirname(os.path.abspath(
                _load_formations.__code__.co_filename))
        for cand in (os.path.join(here, "..", "references", "roles.md"),
                     os.path.join(os.getcwd(), "references", "roles.md")):
            if os.path.exists(cand):
                path = cand
                break
    formations = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = _FORMATION_ROW.match(line)
            if not m:
                continue
            name, position, role = m.groups()
            for kind, key in (("formation", name), ("position", position)):
                if not NAME_KEY_RE.fullmatch(key):
                    # matched by the loose row regex on purpose: a row with a
                    # hyphenated key must fail loudly, not vanish silently
                    raise ValueError(
                        f"invalid {kind} name {key!r} in roles.md; expected "
                        "^[a-z]{4,20}$ (no hyphen: `-` separates label fields)")
            if role not in ROLES:
                raise ValueError(
                    f"unknown role in formation {name!r}: {role!r}")
            formations.setdefault(name, {})[position] = role
    return formations


# A formation name and a position key are names too: `-` is the label
# separator (`hao-<name>-<role>`), so neither may contain one.
NAME_KEY_RE = re.compile(r"^[a-z]{4,20}$")

FORMATIONS = _load_formations()


def formation_of(name):
    return FORMATIONS.get(name)
