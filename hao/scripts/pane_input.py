"""Pure ANSI SGR/text span parsing and visible input state classification."""
import re
import unicodedata
from decimal import Decimal

MAX_SNAPSHOT_CHARS = 131072
_PROMPTS = ("❯", "›", ">")
_PLACEHOLDER_TEXTS = frozenset({"ask anything", "ask codex to do anything"})
_PLACEHOLDER_TEXTS_BY_KIND = {
    "agy": frozenset({"auto mode: edits"}),
}
_PLACEHOLDER_SUFFIXES = ("...", "…")
_CODEX_SHADED_PLACEHOLDERS = frozenset({"ask codex to do anything"})
_APPROVAL_PATTERNS = (
    re.compile(r"\bdo you want to\b", re.I | re.S),
    re.compile(r"\bapproval\b", re.I | re.S),
    re.compile(r"\bpermission to\b", re.I | re.S),
    re.compile(r"\bapprove\b", re.I | re.S),
    re.compile(r"\[(y|Y)/[nN]\]", re.S),
    re.compile(r"\([yY]/[nN]\)", re.S),
    re.compile(r"\benter to confirm\b", re.I | re.S),
    re.compile(r"❯\s*1[.)]\s*(yes|allow)\b", re.I | re.S),
    re.compile(r"\b1\.\s*yes\b.*\b2\.\s*no\b", re.I | re.S),
)
_CSI_SGR_RE = re.compile(r"^\x1b\[[0-9;]*m$")
_BORDER_CHARS = "│─┌┐└┘╭╮╰╯ "
_BOX_EDGE_CHARS = "│┃║"
_BORDER_LINE_CHARS = frozenset("─═━┌┐└┘╭╮╰╯├┤┬┴┼")
_STATUS_LINE_RE = re.compile(
    r"^(?:"
    r"⏵⏵\s+(?:bypass permissions on|auto-accept edits on|plan mode on)"
    r"(?:\s*\(shift\+tab to cycle\))?"
    r"|·?\s*esc to (?:interrupt|cancel)"
    r"|for agents\b.*\? for shortcuts"
    r"|Update available"
    r"|Update available!\s+\S+\s+→\s+\S+"
    r"|Update available!\s+Run:\s+claude update"
    r"|Update available!\s+Run:\s+npm install -g @openai/codex"
    r"|Update available!\s+Run:\s+npm install -g @anthropic-ai/claude-code"
    r"|(?:~?/[^|\s][^|]*|[A-Za-z0-9_.-]+)\s*\|\s*"
    r"(?:main|master|develop|dev)\s*(?:\|\s*[A-Za-z0-9_.-]+\s*){0,3}"
    r")$", re.I)


def _valid_text(text):
    if (not isinstance(text, str) or not text
            or len(text) > MAX_SNAPSHOT_CHARS):
        return False
    if "\r" in text.replace("\r\n", ""):
        return False
    for ch in text:
        code = ord(ch)
        if ch in ("\n", "\t", "\x1b"):
            continue
        if code < 0x20 or code == 0x7f:
            return False
        if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn"):
            return False
    return True


def _parse_sgr(params):
    if params == "":
        return [0]
    values = []
    for part in params.split(";"):
        try:
            values.append(int(part) if part else 0)
        except ValueError:
            return None
    return values


def _apply_sgr_state(values, dim, fg, bg):
    i = 0
    while i < len(values):
        v = values[i]
        if v == 0:
            dim, fg, bg = False, None, None
            i += 1
        elif v == 1:
            i += 1
        elif v == 2:
            dim = True
            i += 1
        elif v == 22:
            dim = False
            i += 1
        elif v == 39:
            fg = None
            i += 1
        elif v == 49:
            bg = None
            i += 1
        elif (30 <= v <= 37) or (90 <= v <= 97):
            fg = ("basic", v)
            i += 1
        elif (40 <= v <= 47) or (100 <= v <= 107):
            bg = ("basic", v)
            i += 1
        elif v in (38, 48):
            if i + 1 >= len(values):
                return dim, fg, bg, False
            mode = values[i + 1]
            if mode == 5:
                if i + 2 >= len(values):
                    return dim, fg, bg, False
                n = values[i + 2]
                if not 0 <= n <= 255:
                    return dim, fg, bg, False
                if v == 38:
                    fg = ("256", n)
                else:
                    bg = ("256", n)
                i += 3
            elif mode == 2:
                if i + 4 >= len(values):
                    return dim, fg, bg, False
                r, g, b = values[i + 2], values[i + 3], values[i + 4]
                if any(not 0 <= x <= 255 for x in (r, g, b)):
                    return dim, fg, bg, False
                if v == 38:
                    fg = ("rgb", r, g, b)
                else:
                    bg = ("rgb", r, g, b)
                i += 5
            else:
                return dim, fg, bg, False
        else:
            i += 1
    return dim, fg, bg, True


def _apply_sgr(values, dim, fg):
    ndim, nfg, _bg, ok = _apply_sgr_state(values, dim, fg, None)
    return ndim, nfg, ok


def _is_grey_style(dim, fg):
    if dim:
        return True
    if not isinstance(fg, tuple) or not fg:
        return False
    if fg[0] == "256":
        return isinstance(fg[1], int) and (fg[1] == 8 or 232 <= fg[1] <= 255)
    if fg[0] == "basic":
        return fg[1] == 90
    if fg[0] == "rgb":
        r, g, b = fg[1], fg[2], fg[3]
        return (abs(r - g) <= 12 and abs(g - b) <= 12
                and (r + g + b) / 3.0 < 215)
    return False


def _parse_ansi_with_bg(text):
    if not _valid_text(text):
        return False, None, None
    text = text.replace("\r\n", "\n")
    lines = [[]]
    bg_lines = [[]]
    dim = False
    fg = None
    bg = None
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\x1b":
            j = i + 1
            if j >= n or text[j] != "[":
                return False, None, None
            j += 1
            while j < n and ("0" <= text[j] <= "9" or text[j] in ";?"):
                j += 1
            if j >= n:
                return False, None, None
            seq = text[i:j + 1]
            if not _CSI_SGR_RE.match(seq):
                return False, None, None
            values = _parse_sgr(seq[2:-1])
            if values is None:
                return False, None, None
            dim, fg, bg, ok = _apply_sgr_state(values, dim, fg, bg)
            if not ok:
                return False, None, None
            i = j + 1
            continue
        if ch == "\n":
            lines.append([])
            bg_lines.append([])
            i += 1
            continue
        lines[-1].append((ch, dim, _is_grey_style(dim, fg)))
        bg_lines[-1].append(bg)
        i += 1
    return True, lines, bg_lines


def parse_ansi_lines(text):
    """Parse visible ANSI text into lines of (char, dim, is_grey) tuples.

    Returns ``(ok, lines)``; invalid control sequences or text shapes yield
    ``(False, None)``. Public character triples stay unchanged.
    """
    ok, lines, _bg_lines = _parse_ansi_with_bg(text)
    return ok, lines


def _line_text(chars):
    return "".join(item[0] for item in chars)


def _is_horizontal_border(plain):
    stripped = plain.strip(" \xa0")
    if not stripped:
        return False
    chars = [c for c in stripped if c not in " \xa0"]
    if not chars or any(c not in _BORDER_LINE_CHARS for c in chars):
        return False
    return sum(1 for c in chars if c in "─═━") >= 4


def _is_known_status_line(plain):
    return bool(_STATUS_LINE_RE.match(plain.strip(" \xa0│┃║")))


def _has_box_edge(plain):
    stripped = plain.strip(" \xa0")
    return bool(stripped) and (stripped[0] in _BOX_EDGE_CHARS
                               or stripped[-1] in _BOX_EDGE_CHARS)


def _prompt_column(chars):
    plain = _line_text(chars)
    i = 0
    while i < len(plain) and plain[i] in " \xa0│┃║":
        i += 1
    if i < len(plain) and plain[i] in _PROMPTS:
        return i
    return None


def _approval_active_text(lines, prompt_idx, agent_kind=None):
    start = max(0, len(lines) - 16)
    if prompt_idx is None:
        return "\n".join(_line_text(line).strip()
                         for line in lines[start:])
    begin = prompt_idx
    while begin > start:
        prev_plain = _line_text(lines[begin - 1])
        if (not prev_plain.strip(" \xa0")
                or _is_horizontal_border(prev_plain)
                or (agent_kind == "claude"
                    and _claude_top_border_width(prev_plain) is not None)):
            break
        begin -= 1
    end = prompt_idx + 1
    while end < len(lines):
        plain = _line_text(lines[end])
        if not plain.strip(" \xa0") or _is_horizontal_border(plain):
            break
        end += 1
        if end - begin > 8:
            break
    return "\n".join(_line_text(line).strip()
                     for line in lines[begin:end])


def _is_approval(lines, agent_status, prompt_idx, agent_kind=None):
    if agent_status == "blocked":
        return True
    tail = _approval_active_text(lines, prompt_idx, agent_kind)
    return any(pattern.search(tail) for pattern in _APPROVAL_PATTERNS)


def _below_box_approval(lines, bottom_idx):
    texts = []
    skipped_blank = False
    nonempty = 0
    limit = min(len(lines), bottom_idx + 9)
    for idx in range(bottom_idx + 1, limit):
        plain = _line_text(lines[idx])
        stripped = plain.strip()
        if not stripped:
            if skipped_blank or idx != bottom_idx + 1:
                break
            skipped_blank = True
            continue
        if _is_horizontal_border(plain):
            break
        nonempty += 1
        if nonempty > 6:
            break
        if not _is_known_status_line(plain):
            texts.append(stripped)
    blob = "\n".join(texts)
    return any(pattern.search(blob) for pattern in _APPROVAL_PATTERNS)


def _rest_after_prompt(chars, column, boxed):
    rest = list(chars[column + 1:])
    if rest and rest[0][0] in (" ", "\xa0"):
        rest = rest[1:]
    if boxed or (rest and rest[-1][0] in _BOX_EDGE_CHARS):
        while rest and (rest[-1][0] in " \xa0" + _BOX_EDGE_CHARS):
            rest = rest[:-1]
        return rest
    raw = "".join(item[0] for item in rest)
    if any(ch not in " \xa0" for ch in raw):
        end = len(rest)
        while end > 0 and rest[end - 1][0] in (" ", "\xa0"):
            end -= 1
        rest = rest[:end]
    return rest


def _placeholder_texts(agent_kind=None):
    allowed = set(_PLACEHOLDER_TEXTS)
    if isinstance(agent_kind, str):
        allowed |= _PLACEHOLDER_TEXTS_BY_KIND.get(agent_kind, frozenset())
    return allowed


def _placeholder_text(raw, agent_kind=None):
    text = raw.strip()
    lower = text.lower()
    allowed = _placeholder_texts(agent_kind)
    if lower in allowed:
        return text, len(text)
    for suffix in _PLACEHOLDER_SUFFIXES:
        if lower.endswith(suffix):
            base = text[:-len(suffix)].rstrip()
            if base.lower() in allowed:
                return base, len(base)
    return None, 0


def _placeholder_prefix(raw, agent_kind=None):
    lower = raw.strip().lower()
    if isinstance(agent_kind, str):
        for phrase in _PLACEHOLDER_TEXTS_BY_KIND.get(agent_kind, ()):
            if lower.startswith(phrase):
                return True
    return False


_CLAUDE_TOP_LABEL_RE = re.compile(
    r"^─{4,} ([A-Za-z0-9_.:/#-]{1,32}) ─+$")
_CODEX_FOOTER_PATH_RE = re.compile(
    r"^(?:~?/|~|…/)[^|\s][^|]{0,79}\s*\|\s*"
    r"(?:codex|main|master|develop|dev)"
    r"(?:\s*\|\s*[A-Za-z0-9_.↑↓+-]{1,32}){0,3}…?$")
_CODEX_FOOTER_SHORTCUT_RE = re.compile(
    r"^(?:←\s+for\s+agents|\?\s+for\s+shortcuts)"
    r"(?:\s*[·•|]?\s*(?:\?\s+for\s+shortcuts|⚠\s*\d+\s+warnings?"
    r"|f2\s+to\s+view|shift\+tab\s+to\s+cycle|ctrl\+[a-z]|tab)){0,5}…?$")
_CODEX_FOOTER_METER_RE = re.compile(
    r"^[▁▂▃▄▅▆▇█](?:100|[0-9]{1,2})%\s+⏱[^\n]{1,80}…?$")
_CODEX_EXT_PATH_RE = re.compile(
    r"^(?:~/|/|…/)[A-Za-z0-9_.:/@+-]{1,94}$")
_CODEX_EXT_BRANCH_RE = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,47}(?: \+[0-9]{1,6})?$")
_CODEX_EXT_POS_RE = re.compile(
    r"^(?=.*[0-9])[A-Za-z0-9][A-Za-z0-9:_-]{0,15}$")
_CODEX_EXT_CLIENT_RE = re.compile(
    r"^codex(?:(?: ·| )?…)?$")
_CODEX_EXT_USAGE_UP_RE = re.compile(
    r"^↑(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?[KM]? "
    r"↓(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?[KM]?$")
_CODEX_EXT_USAGE_PCT_RE = re.compile(
    r"^[A-Z]{1,4}((?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,2})?)%$")
_CODEX_EXT_USAGE_CAP_RE = re.compile(
    r"^((?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,2})?)%/"
    r"((?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?[KM])$")
_CODEX_EXT_USAGE_TIME_RE = re.compile(
    r"^[A-Z]{1,6} ((?:0|[1-9][0-9]{0,4})(?:\.[0-9]{1,2})?)s$")
_CODEX_EXT_USAGE_TAIL_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9_-]{0,23}(?:-[0-9]{1,3}|[0-9]{1,3})"
    r"\.[0-9]{1,3}(?:\.[0-9]{1,3})?"
    r"(?: [A-Za-z][A-Za-z0-9_.-]{0,23}){0,3}"
    r"(?:(?: ·| )?…)?$")
_MIXED_BG = object()


def _codex_ext_path_ok(plain):
    if len(plain) > 160:
        return False
    parts = [part.strip() for part in plain.split("|")]
    if len(parts) == 3:
        path, branch, client = parts
    elif len(parts) == 4:
        path, branch, pos, client = parts
        if _CODEX_EXT_POS_RE.fullmatch(pos) is None:
            return False
    else:
        return False
    return (_CODEX_EXT_PATH_RE.fullmatch(path) is not None
            and _CODEX_EXT_BRANCH_RE.fullmatch(branch) is not None
            and _CODEX_EXT_CLIENT_RE.fullmatch(client) is not None)


def _codex_ext_usage_ok(plain):
    if len(plain) > 160:
        return False
    parts = [part.strip() for part in plain.split("|")]
    if len(parts) != 5:
        return False
    if _CODEX_EXT_USAGE_UP_RE.fullmatch(parts[0]) is None:
        return False
    match = _CODEX_EXT_USAGE_PCT_RE.fullmatch(parts[1])
    if match is None:
        return False
    pct = Decimal(match.group(1))
    if pct < 0 or pct > 100:
        return False
    match = _CODEX_EXT_USAGE_CAP_RE.fullmatch(parts[2])
    if match is None:
        return False
    pct = Decimal(match.group(1))
    if pct < 0 or pct > 100:
        return False
    if Decimal(match.group(2)[:-1]) <= 0:
        return False
    if _CODEX_EXT_USAGE_TIME_RE.fullmatch(parts[3]) is None:
        return False
    seconds = Decimal(parts[3].split(" ")[1][:-1])
    if seconds > Decimal("86400"):
        return False
    tail = parts[4]
    if len(tail) > 64:
        return False
    return _CODEX_EXT_USAGE_TAIL_RE.fullmatch(tail) is not None


def _claude_label_ok(label):
    if (re.search(r"approval|approve|permission|confirm|do.?you.?want"
                  r"|\[y/n\]", label, re.I)):
        return False
    return not any(pattern.search(label) for pattern in _APPROVAL_PATTERNS)


def _claude_top_border_width(plain):
    if len(plain) >= 4 and all(ch == "─" for ch in plain):
        return len(plain)
    match = _CLAUDE_TOP_LABEL_RE.fullmatch(plain)
    if match is None:
        return None
    if not _claude_label_ok(match.group(1)):
        return None
    return len(plain)


def _claude_pure_border_width(plain):
    if len(plain) >= 4 and all(ch == "─" for ch in plain):
        return len(plain)
    return None


def _claude_ghost_ok(rest):
    if not rest:
        return False
    trimmed = list(rest)
    while trimmed and trimmed[-1][0].isspace():
        trimmed.pop()
    if not 1 <= len(trimmed) <= 160:
        return False
    if not any(not item[0].isspace() for item in trimmed):
        return False
    if not all(item[1] is True for item in trimmed):
        return False
    raw = "".join(item[0] for item in trimmed)
    base, _ = _placeholder_text(raw, "claude")
    if base is None:
        lower = raw.lower()
        for phrase in _placeholder_texts("claude"):
            if lower.startswith(phrase):
                return False
    return True


def _claude_box_rest(chars, prompt_col):
    left = 0
    right = len(chars) - 1
    while left <= right and chars[left][0] in (" ", "\xa0"):
        left += 1
    while right >= left and chars[right][0] in (" ", "\xa0"):
        right -= 1
    paired = (
        left < prompt_col
        and right > prompt_col + 1
        and chars[left][0] in _BOX_EDGE_CHARS
        and chars[right][0] == chars[left][0]
        and all(chars[idx][0] in (" ", "\xa0")
                for idx in range(left + 1, prompt_col)))
    if paired:
        rest = list(chars[prompt_col + 2:right])
    else:
        rest = list(chars[prompt_col + 2:])
    while rest and rest[-1][0] in (" ", "\xa0"):
        rest.pop()
    return rest


def _classify_claude_box_rest(rest):
    if not rest:
        return {"kind": "empty", "safe_to_send": True,
                "reason": "prompt_empty"}
    if any((not dim) and (not grey)
           for ch, dim, grey in rest if not ch.isspace()):
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    if _claude_ghost_ok(rest):
        return {"kind": "placeholder", "safe_to_send": True,
                "reason": "prompt_placeholder"}
    return {"kind": "unknown", "safe_to_send": False,
            "reason": "unverified_screen"}


def _codex_line_bg(bgs):
    colors = [b for b in bgs if b is not None]
    if not colors:
        return None
    first = colors[0]
    if all(b == first for b in colors):
        return first
    return _MIXED_BG


def _codex_bg_prompts(lines, bg_lines, start):
    out = []
    for idx in range(start, len(lines)):
        col = _prompt_column(lines[idx])
        if col is None or col >= len(lines[idx]):
            continue
        if lines[idx][col][0] != "›":
            continue
        bgs = bg_lines[idx] if idx < len(bg_lines) else []
        if col < len(bgs) and bgs[col] is not None:
            out.append((idx, col, bgs[col]))
    return out


def _codex_shaded_box_present(lines, bg_lines, start):
    for p, _col, _color in _codex_bg_prompts(lines, bg_lines, start):
        for q in (p - 1, p + 1):
            if start <= q < len(lines) and _codex_line_bg(bg_lines[q]) is not None:
                return True
    return False


def _codex_adjacent_bg_incomplete(lines, bg_lines, start, candidates):
    for p, col in candidates:
        if p >= len(lines) or col >= len(lines[p]):
            continue
        if lines[p][col][0] != "›":
            continue
        bgs = bg_lines[p] if p < len(bg_lines) else []
        prompt_bg = bgs[col] if col < len(bgs) else None
        if prompt_bg is None and any(bg is not None for bg in bgs):
            return True
        for q in (p - 1, p + 1):
            if start <= q < len(lines):
                qbgs = bg_lines[q] if q < len(bg_lines) else []
                if _codex_line_bg(qbgs) is not None:
                    return True
    return False


def _codex_pad_ok(chars, bgs, color, top=False):
    if len(chars) < 4 or len(bgs) != len(chars):
        return False
    if any(bg is not None and bg != color for bg in bgs):
        return False
    indices = [idx for idx, bg in enumerate(bgs) if bg == color]
    if len(indices) < 4:
        return False
    start = indices[0]
    if indices != list(range(start, len(chars))):
        return False
    if not top and start != 0:
        return False
    if any(bg is not None for bg in bgs[:start]):
        return False
    for item in chars[start:]:
        if item[0] not in " \xa0":
            return False
    return True


def _codex_block_has_text(lines, p, col, top, bottom):
    for idx in range(top, bottom + 1):
        if idx == p:
            text = _line_text(lines[idx][col + 2:]).strip(" \xa0")
        else:
            text = _line_text(lines[idx]).strip(" \xa0")
        if text:
            return True
    return False


def _codex_footer_state(lines, bg_lines, box_bottom, box_bg):
    nonempty = 0
    for idx in range(box_bottom + 1, len(lines)):
        if any(bg is not None for bg in bg_lines[idx]):
            return False, "unknown"
        plain = _line_text(lines[idx]).strip(" \xa0")
        if not plain:
            continue
        nonempty += 1
        if nonempty > 4:
            return False, "unknown"
        if plain.endswith("……"):
            return False, "unknown"
        lower = plain.lower()
        if ("esc to cancel" in lower
                or any(pattern.search(plain)
                       for pattern in _APPROVAL_PATTERNS)):
            return False, "unknown"
        ok = (_CODEX_FOOTER_PATH_RE.fullmatch(plain) is not None
              or _CODEX_FOOTER_SHORTCUT_RE.fullmatch(plain) is not None
              or _CODEX_FOOTER_METER_RE.fullmatch(plain) is not None
              or _codex_ext_path_ok(plain)
              or _codex_ext_usage_ok(plain)
              or _is_known_status_line(plain))
        if not ok:
            cells = [item for item in lines[idx] if not item[0].isspace()]
            kind = ("draft" if any((not dim) and (not grey)
                                   for _ch, dim, grey in cells)
                    else "unknown")
            return False, kind
    return True, None


def _codex_prompt_state(rest):
    if not rest:
        return {"kind": "empty", "safe_to_send": True,
                "reason": "prompt_empty"}
    raw = "".join(item[0] for item in rest)
    lower = raw.lower()
    phrases = _CODEX_SHADED_PLACEHOLDERS
    base_text = None
    if lower in phrases:
        base_text = raw
    else:
        for suffix in _PLACEHOLDER_SUFFIXES:
            if lower.endswith(suffix):
                candidate = raw[:-len(suffix)]
                if candidate.lower() in phrases:
                    base_text = candidate
                    break
    if base_text is not None:
        span = rest[:len(base_text)]
        span_non_ws = [item for item in span if not item[0].isspace()]
        if (span_non_ws
                and all(dim or grey
                        for _ch, dim, grey in span_non_ws)):
            return {"kind": "placeholder", "safe_to_send": True,
                    "reason": "prompt_placeholder"}
    for phrase in phrases:
        if lower.startswith(phrase) and lower not in phrases:
            return {"kind": "draft", "safe_to_send": False,
                    "reason": "unsent_text"}
    non_ws = [item for item in rest if not item[0].isspace()]
    if non_ws and any((not dim) and (not grey)
                      for _ch, dim, grey in non_ws):
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    return {"kind": "unknown", "safe_to_send": False,
            "reason": "unverified_screen"}


def _codex_bg_block(lines, bg_lines, start, p, color):
    top = p
    while top - 1 >= start and _codex_line_bg(bg_lines[top - 1]) == color:
        top -= 1
    bottom = p
    while (bottom + 1 < len(lines)
           and _codex_line_bg(bg_lines[bottom + 1]) == color):
        bottom += 1
    return top, bottom


def _codex_block_rejection(lines, p, col, top, bottom):
    if (bottom - top + 1 >= 4
            and _codex_block_has_text(lines, p, col, top, bottom)):
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    return {"kind": "unknown", "safe_to_send": False,
            "reason": "unverified_screen"}


def _classify_codex_bg_box(lines, bg_lines, start):
    prompts = _codex_bg_prompts(lines, bg_lines, start)
    if not prompts:
        return None
    blocks = []
    boxes = []
    for p, col, color in prompts:
        top, bottom = _codex_bg_block(lines, bg_lines, start, p, color)
        blocks.append((p, col, color, top, bottom))
        if (bottom - top + 1 == 3 and top == p - 1 and bottom == p + 1
                and col == 0
                and _codex_pad_ok(lines[top], bg_lines[top], color,
                                  top=True)
                and _codex_pad_ok(lines[bottom], bg_lines[bottom],
                                  color)):
            boxes.append((p, col, color, top, bottom))
    if len(boxes) > 1:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    if not boxes:
        p, col, _color, top, bottom = blocks[-1]
        return _codex_block_rejection(lines, p, col, top, bottom)
    p, col, color, top, bottom = boxes[0]
    for op, ocol, _ocolor, otop, obottom in blocks:
        if op == p or obottom < top:
            continue
        return _codex_block_rejection(lines, op, ocol, otop, obottom)
    pchars = lines[p]
    pbgs = bg_lines[p]
    if (len(pchars) < 2 or len(pbgs) != len(pchars)
            or pchars[0][0] != "›" or pchars[1][0] != " "):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    if pbgs[0] != color or pbgs[1] != color:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    end = len(pchars)
    while (end > 2 and pchars[end - 1][0] == " "
           and pbgs[end - 1] == color):
        end -= 1
    if any(bg != color for bg in pbgs[:end]):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    rest = pchars[2:end]
    ok, footer_kind = _codex_footer_state(lines, bg_lines, bottom, color)
    if not ok:
        if footer_kind == "draft":
            return {"kind": "draft", "safe_to_send": False,
                    "reason": "unsent_text"}
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    return _codex_prompt_state(rest)


def _classify_rest(rest, agent_kind=None, claude_ghost=False):
    if not rest:
        return {"kind": "empty", "safe_to_send": True,
                "reason": "prompt_empty"}
    if claude_ghost and _claude_ghost_ok(rest):
        return {"kind": "placeholder", "safe_to_send": True,
                "reason": "prompt_placeholder"}
    raw = "".join(item[0] for item in rest)
    non_ws = [item for item in rest if not item[0].isspace()]
    if not non_ws:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    base, base_len = _placeholder_text(raw, agent_kind)
    if base is not None:
        stripped = raw.strip()
        # style check only the known placeholder text, not its fixed dots
        offset = raw.find(base) if base else 0
        span = rest[offset:offset + len(base)]
        span_non_ws = [item for item in span if not item[0].isspace()]
        if span_non_ws and all(dim or grey
                               for _ch, dim, grey in span_non_ws):
            return {"kind": "placeholder", "safe_to_send": True,
                    "reason": "prompt_placeholder"}
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    if _placeholder_prefix(raw, agent_kind):
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    if any((not dim) and (not grey) for _ch, dim, grey in non_ws):
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    return {"kind": "unknown", "safe_to_send": False,
            "reason": "unverified_screen"}


def _classify_inside_line(chars, agent_kind=None):
    cleaned = [item for item in chars
               if item[0] not in _BORDER_CHARS and item[0] not in "\xa0"]
    if not cleaned:
        return None
    non_ws = [item for item in cleaned if not item[0].isspace()]
    if not non_ws:
        return None
    text = "".join(item[0] for item in cleaned)
    base, _ = _placeholder_text(text, agent_kind)
    if base is not None:
        stripped = text.strip()
        offset = text.find(base)
        span = cleaned[offset:offset + len(base)]
        span_non_ws = [item for item in span if not item[0].isspace()]
        if span_non_ws and all(dim or grey
                               for _ch, dim, grey in span_non_ws):
            return None
    if any((not dim) and (not grey) for _ch, dim, grey in non_ws):
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    return {"kind": "unknown", "safe_to_send": False,
            "reason": "unverified_screen"}


def _pi_border_width(plain):
    if not _is_horizontal_border(plain):
        return None
    stripped = plain.strip(" \xa0│┃║")
    if not stripped or any(ch != "─" for ch in stripped):
        return None
    if len(stripped) < 4:
        return None
    return len(stripped)


_PI_SLOT_STRIP = " \xa0"
_PI_H = _PI_SLOT_STRIP
_PI_DOTS = "·•∙⋅‧"
_PI_ALLOWED_PUNCT = frozenset("._:/~+%#@-=…·•∙⋅‧()[]")
_PI_SPECIAL_SYMBOLS = frozenset("⟨⟩⟪⟫")
_PI_NON_ICON_SYMBOLS = frozenset("=+~<>")
_PI_APPROVAL_EXTRA_PATTERNS = (
    re.compile(r"(?<![A-Za-z])[Yy]\s*/\s*[Nn](?![A-Za-z])"),
    re.compile(r"\byes\s*/\s*no\b", re.I),
    re.compile(r"(?:是否\s*允许|是否\s*批准|按\s*回车\s*确认)"),
    re.compile(r"[\[(]\s*(?:confirm|allow|approve|yes)\s*[\])]",
               re.I),
    re.compile(r"[\[【]\s*(?:确认|允许|批准)\s*[\]】]"),
    re.compile(
        r"\b1[.)]\s*(?:yes|allow|confirm)\b.*"
        r"\b2[.)]\s*(?:no|deny|reject|cancel)\b", re.I | re.S),
    re.compile(
        r"\b(?:confirm|allow|deny|yes)\s*/\s*"
        r"(?:cancel|deny|reject|no)\b", re.I),
    re.compile(
        r"\b(?:cancel|deny|reject|no)\s*/\s*"
        r"(?:confirm|allow|yes)\b", re.I),
    re.compile(
        r"^(?:confirm|allow|approve|yes)"
        r"(?:\s*[/|·]\s*(?:cancel|deny|reject|no))?[?？]?$",
        re.I),
)
_PI_INTERACTION_EN_RE = re.compile(
    r"\b(?:press|select|choose|continue|confirm|allow|deny|accept"
    r"|reject|enter|esc|cancel)\b", re.I)
_PI_INTERACTION_CN_RE = re.compile(
    r"(?:请选择|按键|按回车|是否|继续|确认|取消)")
_PI_KEY_COMBO_RE = re.compile(
    r"\b(?:ctrl|alt|shift|cmd|command|meta|option)\s*\+", re.I)
_PI_CHECKBOX_RE = re.compile(r"\[[ xX✓✔]*\]|☐|☑|☒")
_PI_OPTION_ATOM_RE = re.compile(
    r"(?:^|[|│][ \xa0]*|[ \xa0]{2,})[0-9]{1,2}[.)][ \xa0]")
_PI_COMMAND_ATOM_RE = re.compile(
    r"(?:^|[|│][ \xa0]*|[ \xa0]{2,})[$#][ \xa0]")
_PI_OPTION_LINE_RE = re.compile(
    r"^[❯>›]?[ \xa0]*[0-9]{1,2}[.)][ \xa0]+\S.*")
_PI_IDENTITY_RE = re.compile(
    r"^([^ \xa0·•∙⋅‧]+)[ \xa0]+[·•∙⋅‧][ \xa0]+"
    r"([^ \xa0·•∙⋅‧]+)$")
_PI_CELL_START_RE = re.compile(
    r"^(?:[0-9]{1,2}[.)]|[$#])(?:[ \xa0]|$)")
_PI_SOFT_APPROVAL_WORDS = frozenset((
    "allow", "approval", "approve", "cancel", "confirm", "deny", "do",
    "enter", "n", "no", "permission", "reject", "to", "want", "y", "yes",
    "you",
))
_PI_APPROVAL_ALL_PATTERNS = _APPROVAL_PATTERNS + _PI_APPROVAL_EXTRA_PATTERNS
_PI_NORM_SEPS = "|│┃║·•∙⋅‧"
_PI_SOFT_RAW_MAX = 4096
_PI_SOFT_VIEW_MAX = 4096


def _pi_border_span(plain):
    stripped = plain.strip(_PI_H)
    if not stripped or any(ch != "─" for ch in stripped):
        return None
    width = _pi_border_width(plain)
    if width is None or width != len(stripped):
        return None
    start = len(plain) - len(plain.lstrip(_PI_H))
    return start, width


def _pi_conflict_line(plain):
    stripped = plain.strip(_PI_H)
    if not stripped:
        return False
    border_chars = _BORDER_LINE_CHARS | frozenset(_BOX_EDGE_CHARS)
    if (all(ch in border_chars for ch in stripped)
            and any(ch in "─═━" for ch in stripped)):
        return True
    lead = 0
    for ch in stripped:
        if ch in "─═━":
            lead += 1
        else:
            break
    if lead >= 4:
        return True
    trail = 0
    for ch in reversed(stripped):
        if ch in "─═━":
            trail += 1
        else:
            break
    return trail >= 4


def _pi_locate_box(lines, n):
    start = max(0, n - 16)
    borders = []
    for idx in range(start, n):
        plain = _line_text(lines[idx])
        span = _pi_border_span(plain)
        if span is not None:
            borders.append((idx, span[0], span[1]))
        elif _pi_conflict_line(plain):
            return None
    if len(borders) != 2:
        return None
    first, second = borders
    t, ts, tw = first
    b, bs, bw = second
    if b != t + 2 or ts != bs or tw != bw:
        return None
    return t, b


def _pi_norm_scan(plain):
    text = plain
    for sep in "|│┃║·•∙⋅‧":
        text = text.replace(sep, " ")
    return re.sub(r"[ \xa0]+", " ", text).strip()


def _pi_approval_text_hit(text):
    if not text:
        return False
    for pattern in _APPROVAL_PATTERNS:
        if pattern.search(text):
            return True
    for pattern in _PI_APPROVAL_EXTRA_PATTERNS:
        if pattern.search(text):
            return True
    return False


def _pi_is_ascii_letter(ch):
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z")


def _pi_is_word_char(ch):
    return ch == "_" or ch.isalnum()


def _pi_soft_join(raw_lines, subset):
    parts = []
    raw_bounds = []
    pos = 0
    for idx, line in enumerate(raw_lines):
        if idx > 0:
            if (idx - 1) in subset:
                raw_bounds.append(pos)
            else:
                parts.append(" ")
                pos += 1
        parts.append(line)
        pos += len(line)
    return "".join(parts), raw_bounds


def _pi_soft_normalize(raw, boundaries):
    chunks = []
    idx = 0
    total = len(raw)
    while idx < total:
        ch = raw[idx]
        if ch in _PI_NORM_SEPS or ch in " \xa0":
            end = idx + 1
            while (end < total
                   and (raw[end] in _PI_NORM_SEPS or raw[end] in " \xa0")):
                end += 1
            chunks.append((" ", idx, end))
            idx = end
        else:
            chunks.append((ch, idx, idx + 1))
            idx += 1
    start = 0
    end = len(chunks)
    while start < end and not chunks[start][0].strip():
        start += 1
    while end > start and not chunks[end - 1][0].strip():
        end -= 1
    text_chars = []
    raw_to_out = {}
    for chunk_idx in range(start, end):
        ch, r0, r1 = chunks[chunk_idx]
        out_idx = len(text_chars)
        text_chars.append(ch)
        for pos in range(r0, r1):
            raw_to_out[pos] = out_idx
    out_bounds = []
    for boundary in boundaries:
        out_bounds.append(raw_to_out.get(boundary))
    return "".join(text_chars), out_bounds


def _pi_soft_view_hit(raw_lines, subset):
    raw, raw_bounds = _pi_soft_join(raw_lines, subset)
    if not raw or len(raw) > _PI_SOFT_RAW_MAX:
        return False
    text, out_bounds = _pi_soft_normalize(raw, raw_bounds)
    if not text or len(text) > _PI_SOFT_VIEW_MAX:
        return False
    for boundary in out_bounds:
        if boundary is None or boundary <= 0 or boundary >= len(text):
            continue
        if not (_pi_is_ascii_letter(text[boundary - 1])
                and _pi_is_ascii_letter(text[boundary])):
            continue
        start = boundary
        while start > 0 and _pi_is_ascii_letter(text[start - 1]):
            start -= 1
        end = boundary
        while end < len(text) and _pi_is_ascii_letter(text[end]):
            end += 1
        if start >= boundary or end <= boundary:
            continue
        if text[start:end].lower() not in _PI_SOFT_APPROVAL_WORDS:
            continue
        if start > 0 and _pi_is_word_char(text[start - 1]):
            continue
        if end < len(text) and _pi_is_word_char(text[end]):
            continue
        for pattern in _PI_APPROVAL_ALL_PATTERNS:
            for match in pattern.finditer(text):
                if match.start() <= start and match.end() >= end:
                    return True
    return False


def _pi_soft_approval_hit(raw_lines):
    if len(raw_lines) < 2 or len(raw_lines) > 4:
        return False
    eligible = []
    for idx in range(len(raw_lines) - 1):
        left = raw_lines[idx]
        right = raw_lines[idx + 1]
        if (left and right and _pi_is_ascii_letter(left[-1])
                and _pi_is_ascii_letter(right[0])):
            eligible.append(idx)
    if not eligible:
        return False
    for mask in range(1, 1 << len(eligible)):
        subset = {eligible[j] for j in range(len(eligible))
                  if mask & (1 << j)}
        if _pi_soft_view_hit(raw_lines, subset):
            return True
    return False


def _pi_approval_scan(lines, start, n):
    raw_all = [_line_text(lines[idx]) for idx in range(start, n)]
    norm = [_pi_norm_scan(raw) for raw in raw_all]
    for text in norm:
        if _pi_approval_text_hit(text):
            return True
    runs = []
    current = []
    for raw, text in zip(raw_all, norm):
        if (not raw.strip() or not text
                or _is_horizontal_border(raw) or _pi_conflict_line(raw)):
            if current:
                runs.append(current)
                current = []
            continue
        current.append((raw, text))
    if current:
        runs.append(current)
    for run in runs:
        for width in (2, 3, 4):
            for pos in range(0, len(run) - width + 1):
                chunk = " ".join(item[1] for item in run[pos:pos + width])
                if chunk and _pi_approval_text_hit(
                        re.sub(r"\s+", " ", chunk).strip()):
                    return True
        raw_run = [item[0] for item in run]
        for width in (2, 3, 4):
            for pos in range(0, len(raw_run) - width + 1):
                if _pi_soft_approval_hit(raw_run[pos:pos + width]):
                    return True
    return False


def _pi_completion_echo(plain):
    return any(ch in plain for ch in "✓✔√☑✅")


def _pi_pointer_line(plain):
    stripped = plain.strip(_PI_H)
    if not stripped or stripped[0] not in "❯>›":
        return False
    return bool(stripped[1:].strip(_PI_H))


def _pi_option_text(plain):
    stripped = plain.strip(_PI_H)
    stripped = stripped.lstrip("❯>›").strip(_PI_H)
    if _PI_OPTION_LINE_RE.fullmatch(plain.strip(_PI_H)) is not None:
        match = re.match(r"^[❯>›]?[ \xa0]*[0-9]{1,2}[.)][ \xa0]+(.+)$",
                         plain.strip(_PI_H))
        return match.group(1) if match else None
    return None


def _pi_overlay_line(plain):
    if _pi_completion_echo(plain):
        return False
    if _pi_approval_text_hit(_pi_norm_scan(plain)):
        return True
    if _PI_OPTION_LINE_RE.fullmatch(plain.strip(_PI_H)) is not None:
        return True
    return _pi_pointer_line(plain)


def _pi_active_overlay_approval(lines, t):
    if t <= 0:
        return False
    idx = t - 1
    gap = 0
    while idx >= 0 and not _line_text(lines[idx]).strip(_PI_H):
        gap += 1
        idx -= 1
    if gap > 1 or idx < 0:
        return False
    suffix = []
    cursor = idx
    while cursor >= 0:
        plain = _line_text(lines[cursor])
        if not plain.strip(_PI_H):
            break
        if _pi_completion_echo(plain):
            break
        if not _pi_overlay_line(plain):
            break
        suffix.append(plain)
        cursor -= 1
    if not suffix:
        return False
    suffix.reverse()
    pointer_options = []
    option_texts = []
    question_hit = False
    for line in suffix:
        norm = _pi_norm_scan(line)
        if _pi_approval_text_hit(norm):
            question_hit = True
        if _pi_pointer_line(line):
            pointer_options.append(norm)
        opt = _pi_option_text(line)
        if opt is not None:
            option_texts.append(opt)
    if not pointer_options:
        return False
    confirm_re = re.compile(
        r"\b(?:yes|allow|confirm|accept|approve|continue|proceed)\b"
        r"|允许|确认|继续", re.I)
    reject_re = re.compile(
        r"\b(?:no|deny|reject|cancel|stop)\b|拒绝|取消", re.I)
    has_pointer_confirm = any(confirm_re.search(x) for x in pointer_options)
    has_pointer_reject = any(reject_re.search(x) for x in pointer_options)
    has_confirm = any(confirm_re.search(x) for x in option_texts)
    has_reject = any(reject_re.search(x) for x in option_texts)
    return ((has_pointer_confirm and has_reject)
            or (has_pointer_reject and has_confirm)
            or (bool(pointer_options) and question_hit))


def _pi_tail_forbidden(plain):
    if "\t" in plain:
        return True
    if "?" in plain or "？" in plain:
        return True
    if any(ch in plain for ch in ">❯›"):
        return True
    for ch in plain:
        if ch in _BORDER_LINE_CHARS or ch in "┃║":
            return True
    stripped = plain.strip(_PI_H)
    if not stripped:
        return False
    if _PI_COMMAND_ATOM_RE.search(stripped) is not None:
        return True
    if _PI_OPTION_ATOM_RE.search(stripped) is not None:
        return True
    if _PI_CHECKBOX_RE.search(stripped) is not None:
        return True
    if _PI_KEY_COMBO_RE.search(stripped) is not None:
        return True
    if _PI_INTERACTION_EN_RE.search(stripped) is not None:
        return True
    if _PI_INTERACTION_CN_RE.search(stripped) is not None:
        return True
    return False


def _pi_cell_start_forbidden(text):
    return _PI_CELL_START_RE.match(text.strip(_PI_H)) is not None


def _pi_split_cells(stripped):
    if "|" in stripped or "│" in stripped:
        if stripped[0] in "|│" or stripped[-1] in "|│":
            return None
        cells = [c.strip(_PI_H) for c in re.split(r"[|│]", stripped)]
        if any(not c for c in cells):
            return None
        if not 2 <= len(cells) <= 12:
            return None
        return cells, "vertical"
    dot_indices = []
    for i, ch in enumerate(stripped):
        if (ch in _PI_DOTS and i > 0 and stripped[i - 1] in _PI_H
                and i + 1 < len(stripped)
                and stripped[i + 1] in _PI_H):
            dot_indices.append(i)
    if dot_indices:
        cells = []
        prev = 0
        for i in dot_indices:
            cells.append(stripped[prev:i].strip(_PI_H))
            prev = i + 1
        cells.append(stripped[prev:].strip(_PI_H))
        if any(not c for c in cells):
            return None
        if not 2 <= len(cells) <= 12:
            return None
        return cells, "dot"
    if re.search(r"[ \xa0]{2,}", stripped):
        cells = [c.strip(_PI_H)
                 for c in re.split(r"[ \xa0]{2,}", stripped)]
        if any(not c for c in cells):
            return None
        if not 2 <= len(cells) <= 12:
            return None
        return cells, "space"
    return [stripped], "single"


def _pi_char_category(ch):
    return unicodedata.category(ch)


def _pi_token_chars_ok(tok):
    last_base = False
    for ch in tok:
        cat = _pi_char_category(ch)
        if cat[0] == "M":
            if not last_base:
                return False
            continue
        if (cat[0] in "LNS" or ch in _PI_ALLOWED_PUNCT
                or ch in _PI_SPECIAL_SYMBOLS or cat in ("Ps", "Pe")):
            last_base = cat[0] in "LNS"
            continue
        return False
    return True


def _pi_is_pure_word(tok):
    if not tok:
        return False
    return all(_pi_char_category(ch)[0] in "LM" for ch in tok)


def _pi_token_modifier(tok):
    has_digit = False
    for ch in tok:
        cat = _pi_char_category(ch)
        if cat[0] in "LM":
            return False
        if cat[0] == "N":
            has_digit = True
    return has_digit


def _pi_is_icon_token(tok):
    if not tok:
        return False
    for ch in tok:
        cat = _pi_char_category(ch)
        if not ((cat[0] == "S" and ch not in _PI_NON_ICON_SYMBOLS)
                or cat in ("Ps", "Pe") or ch in _PI_SPECIAL_SYMBOLS):
            return False
    return True


def _pi_keyvalue_evidence(tok):
    seps = [ch for ch in tok if ch in "=:"]
    if len(seps) != 1:
        return False
    sep = seps[0]
    left, right = tok.split(sep, 1)
    return (bool(left) and bool(right)
            and any(ch.isalnum() for ch in left)
            and any(ch.isalnum() for ch in right))


def _pi_hierarchy_evidence(tok):
    if "/" not in tok:
        return False
    if tok.endswith("/") or "//" in tok:
        return False
    parts = tok.split("/")
    if parts and parts[0] == "":
        parts = ["/"] + parts[1:]
    if any(not part for part in parts):
        return False
    if parts[0] in (".", ".."):
        return False
    return (len(parts) >= 2
            and any(any(ch.isalnum() for ch in part) for part in parts))


def _pi_ellipsis_evidence(tok):
    has_word = any(ch not in ".…" for ch in tok)
    if not has_word:
        return False
    return "…" in tok or "..." in tok


def _pi_token_compact(tok):
    classes = set()
    for ch in tok:
        cat = _pi_char_category(ch)
        if cat[0] in "LM":
            classes.add("L")
        elif cat[0] == "N":
            classes.add("N")
        elif ((cat[0] == "S" and ch not in _PI_NON_ICON_SYMBOLS)
              or cat in ("Ps", "Pe") or ch in _PI_SPECIAL_SYMBOLS):
            classes.add("V")
    if len(classes) >= 2:
        return True
    if _pi_keyvalue_evidence(tok):
        return True
    if _pi_hierarchy_evidence(tok):
        return True
    return _pi_ellipsis_evidence(tok)


def _pi_token_lexical_ok(tok, last_cell, last_seg, last_tok):
    if not _pi_token_chars_ok(tok):
        return False
    if all(ch in _PI_ALLOWED_PUNCT for ch in tok):
        if tok in ("...", "…"):
            if not (last_cell and last_seg and last_tok):
                return False
        else:
            return False
    if "..." in tok:
        if tok == "...":
            if not (last_cell and last_seg and last_tok):
                return False
        else:
            if not tok.endswith("..."):
                return False
            prefix = tok[:-3]
            if (not prefix or prefix.endswith(".") or "..." in prefix
                    or not (last_seg and last_tok)):
                return False
    if "…" in tok:
        if tok == "…":
            if not (last_cell and last_seg and last_tok):
                return False
        elif not any(ch not in ".…" for ch in tok):
            return False
    if tok.endswith("...") or tok.endswith("…"):
        if not (last_seg and last_tok):
            return False
    if "/" in tok:
        if (_pi_token_lexical_slash_ok(tok) is False):
            return False
    return True


def _pi_token_lexical_slash_ok(tok):
    if tok in ("/", "//"):
        return False
    if tok.endswith("/") or "//" in tok:
        return False
    return True


def _pi_validate_cell(cell, last_cell, vertical):
    if len(cell) > 96:
        return False, False
    if vertical:
        match = _PI_IDENTITY_RE.fullmatch(cell)
        if match is not None:
            first, _second = match.group(1), match.group(2)
            if _pi_is_pure_word(first) and first != "pi":
                return False, False
    segs = re.split("[" + re.escape(_PI_DOTS) + "]", cell)
    segs = [seg.strip(_PI_H) for seg in segs]
    if any(not seg for seg in segs):
        return False, False
    for seg in segs:
        if _pi_tail_forbidden(seg) or _pi_cell_start_forbidden(seg):
            return False, False
    all_tokens = []
    seg_tokens_list = []
    for seg in segs:
        tokens = [tok for tok in re.split(r"[ \xa0]+", seg) if tok]
        if not tokens or len(tokens) > 8:
            return False, False
        seg_tokens_list.append(tokens)
        all_tokens.extend(tokens)
    if len(all_tokens) > 8:
        return False, False
    cell_evidence = False
    for seg_idx, tokens in enumerate(seg_tokens_list):
        last_seg = seg_idx == len(seg_tokens_list) - 1
        seg_evidence = False
        has_letter = False
        seg_modifiers = 0
        pure_run = 0
        max_pure_run = 0
        pure_count = 0
        for tok_idx, tok in enumerate(tokens):
            if len(tok) > 80:
                return False, False
            last_tok = tok_idx == len(tokens) - 1
            if not _pi_token_lexical_ok(tok, last_cell, last_seg,
                                        last_tok):
                return False, False
            pure = _pi_is_pure_word(tok)
            if pure:
                pure_count += 1
                pure_run += 1
                max_pure_run = max(max_pure_run, pure_run)
            else:
                pure_run = 0
            if _pi_token_compact(tok):
                seg_evidence = True
            if _pi_token_modifier(tok):
                seg_modifiers += 1
            if any(_pi_char_category(ch)[0] in "LM" for ch in tok):
                has_letter = True
            for j in (tok_idx - 1, tok_idx + 1):
                if 0 <= j < len(tokens):
                    if (_pi_is_icon_token(tok)
                            and _pi_token_modifier(tokens[j])):
                        seg_evidence = True
                        break
        if max_pure_run >= 2 or pure_count > 2:
            return False, False
        seg_ok = seg_evidence or (seg_modifiers > 0 and has_letter)
        if len(tokens) > 1 and not seg_ok:
            return False, False
        if seg_ok:
            cell_evidence = True
    return True, cell_evidence


def _pi_hierarchy_component_ok(part, first):
    if not part or part in (".", ".."):
        return False
    if first and part in ("~", "…"):
        return True
    has_alnum = False
    prev_base = False
    for ch in part:
        cat = _pi_char_category(ch)
        if cat[0] in ("L", "N"):
            has_alnum = True
            prev_base = True
        elif cat[0] == "M":
            if not prev_base:
                return False
        elif ch in "._~-…":
            prev_base = False
        else:
            return False
    return has_alnum


def _pi_hierarchy_ok(text):
    body = text[1:] if text.startswith("/") else text
    if not body:
        return False
    parts = body.split("/")
    if len(parts) < 2:
        return False
    return all(_pi_hierarchy_component_ok(part, idx == 0)
               for idx, part in enumerate(parts))


def _pi_bracket_tag_ok(tok):
    if len(tok) < 3 or not (tok.startswith("(") and tok.endswith(")")):
        return False
    inner = tok[1:-1]
    if not 1 <= len(inner) <= 32:
        return False
    has_alnum = False
    for ch in inner:
        if ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ("0" <= ch <= "9"):
            has_alnum = True
        elif ch in "._-/…":
            continue
        else:
            return False
    return has_alnum


def _pi_kv_side_ok(side):
    if not side:
        return False
    has_alnum = False
    for ch in side:
        cat = _pi_char_category(ch)
        if cat[0] in ("L", "N"):
            has_alnum = True
        elif ch in "._+%/…-":
            continue
        else:
            return False
    return has_alnum


def _pi_kv_pair_ok(tok):
    seps = [ch for ch in tok if ch in "=:"]
    if len(seps) != 1:
        return False
    left, right = tok.split(seps[0], 1)
    return _pi_kv_side_ok(left) and _pi_kv_side_ok(right)


def _pi_single_ok(text):
    if not text or len(text) > 96:
        return False
    if _pi_tail_forbidden(text) or _pi_cell_start_forbidden(text):
        return False
    tokens = [tok for tok in re.split(r"[ \xa0]+", text) if tok]
    if not tokens or len(tokens) > 8:
        return False
    for idx, tok in enumerate(tokens):
        if len(tok) > 80:
            return False
        if not _pi_token_lexical_ok(tok, True, True,
                                    idx == len(tokens) - 1):
            return False
    if len(tokens) == 1 and _pi_hierarchy_ok(tokens[0]):
        return True
    if (len(tokens) == 2 and _pi_hierarchy_ok(tokens[0])
            and _pi_bracket_tag_ok(tokens[1])):
        return True
    if all(_pi_kv_pair_ok(tok) for tok in tokens):
        return True
    return False


def _pi_validate_plain_segment(tokens, last_cell, last_seg):
    if not tokens or len(tokens) > 8:
        return False, False
    seg_evidence = False
    has_letter = False
    seg_modifiers = 0
    pure_run = 0
    max_pure_run = 0
    pure_count = 0
    for tok_idx, tok in enumerate(tokens):
        if len(tok) > 80:
            return False, False
        last_tok = tok_idx == len(tokens) - 1
        if not _pi_token_lexical_ok(tok, last_cell, last_seg,
                                    last_tok):
            return False, False
        if _pi_is_pure_word(tok):
            pure_count += 1
            pure_run += 1
            max_pure_run = max(max_pure_run, pure_run)
        else:
            pure_run = 0
        if _pi_token_compact(tok):
            seg_evidence = True
        if _pi_token_modifier(tok):
            seg_modifiers += 1
        if any(_pi_char_category(ch)[0] in "LM" for ch in tok):
            has_letter = True
        for j in (tok_idx - 1, tok_idx + 1):
            if 0 <= j < len(tokens):
                if (_pi_is_icon_token(tok)
                        and _pi_token_modifier(tokens[j])):
                    seg_evidence = True
                    break
    if max_pure_run >= 2 or pure_count > 2:
        return False, False
    seg_ok = seg_evidence or (seg_modifiers > 0 and has_letter)
    if len(tokens) > 1 and not seg_ok:
        return False, False
    return True, seg_evidence


def _pi_cell_has_compact_token(cell):
    segs = re.split("[" + re.escape(_PI_DOTS) + "]", cell)
    for seg in segs:
        seg = seg.strip(_PI_H)
        if not seg:
            continue
        for tok in re.split(r"[ \xa0]+", seg):
            if tok and _pi_token_compact(tok):
                return True
    return False


_PI_TITLE_GROUP_FORBIDDEN = frozenset((
    "type", "input", "yes", "no", "approve", "proceed", "please",
    "prompt", "submit", "execute", "run",
))

_PI_ABBR_GROUP_FORBIDDEN = frozenset((
    "ok", "on", "off", "up", "down", "left", "right", "back", "next",
    "prev", "go", "stop", "exit", "quit", "end", "del", "esc", "tab",
    "alt", "cmd", "ctrl", "hotkey", "key", "send", "save", "edit",
    "open", "copy", "cut", "get", "put", "set", "do", "to",
))


def _pi_title_word_ok(tok):
    if len(tok) < 2 or len(tok) > 16:
        return False
    if tok.lower() in _PI_TITLE_GROUP_FORBIDDEN:
        return False
    if _pi_char_category(tok[0]) not in ("Lu", "Lt"):
        return False
    return all(_pi_char_category(ch) == "Ll" for ch in tok[1:])


def _pi_middle_group_ok(tokens):
    if all(_pi_title_word_ok(tok) for tok in tokens):
        return True
    kinds = []
    for tok in tokens:
        if _pi_title_word_ok(tok):
            kinds.append("T")
        elif re.fullmatch(r"[A-Z]{2,3}", tok) is not None:
            kinds.append("S")
        else:
            return False
    if "".join(kinds) not in ("ST", "TS", "STT", "TST", "TTS"):
        return False
    for tok in tokens:
        folded = tok.casefold()
        if (folded in _PI_TITLE_GROUP_FORBIDDEN
                or folded in _PI_ABBR_GROUP_FORBIDDEN):
            return False
    return True


def _pi_relaxed_cell_ok(cell, last_cell, vertical):
    if len(cell) > 96:
        return False, False
    if vertical:
        match = _PI_IDENTITY_RE.fullmatch(cell)
        if match is not None:
            first, _second = match.group(1), match.group(2)
            if _pi_is_pure_word(first) and first != "pi":
                return False, False
    dot_positions = [m.start() for m in
                     re.finditer("[" + re.escape(_PI_DOTS) + "]", cell)]
    if len(dot_positions) != 2:
        return False, False
    i, j = dot_positions
    if (i <= 0 or j + 1 >= len(cell)
            or cell[i - 1] not in _PI_H or cell[i + 1] not in _PI_H
            or cell[j - 1] not in _PI_H or cell[j + 1] not in _PI_H):
        return False, False
    groups = [cell[:i].strip(_PI_H), cell[i + 1:j].strip(_PI_H),
              cell[j + 1:].strip(_PI_H)]
    if any(not group for group in groups):
        return False, False
    for group in groups:
        if _pi_tail_forbidden(group) or _pi_cell_start_forbidden(group):
            return False, False
    group_tokens = []
    for group in groups:
        tokens = [tok for tok in re.split(r"[ \xa0]+", group) if tok]
        if not tokens or len(tokens) > 8:
            return False, False
        group_tokens.append(tokens)
    all_tokens = [tok for tokens in group_tokens for tok in tokens]
    if len(all_tokens) > 8:
        return False, False
    if any(len(tok) > 80 for tok in all_tokens):
        return False, False
    if any(tok.lower() in _PI_TITLE_GROUP_FORBIDDEN
           for tok in all_tokens):
        return False, False
    ok_first, _ev_first = _pi_validate_plain_segment(
        group_tokens[0], last_cell, False)
    if not ok_first:
        return False, False
    if not any(_pi_token_compact(tok) for tok in group_tokens[0]):
        return False, False
    middle_raw = groups[1]
    middle_tokens = group_tokens[1]
    if len(middle_raw) > 40:
        return False, False
    if not 2 <= len(middle_tokens) <= 3:
        return False, False
    if re.search(r"[ \xa0]{2,}", middle_raw):
        return False, False
    if len(re.split(r"[ \xa0]", middle_raw)) != len(middle_tokens):
        return False, False
    if not _pi_middle_group_ok(middle_tokens):
        return False, False
    if len(group_tokens[2]) != 1:
        return False, False
    ok_last, _ev_last = _pi_validate_plain_segment(
        group_tokens[2], last_cell, True)
    if not ok_last:
        return False, False
    return True, False


def _pi_passive_row(plain, *, first=False):
    stripped = plain.strip(_PI_H)
    if not stripped:
        return True
    if len(stripped) > 256:
        return False
    if _pi_tail_forbidden(plain):
        return False
    split = _pi_split_cells(stripped)
    if split is None:
        return False
    cells, kind = split
    if kind == "single":
        if first and cells[0] == "~":
            return True
        return _pi_single_ok(cells[0])
    for cell in cells:
        if _pi_tail_forbidden(cell) or _pi_cell_start_forbidden(cell):
            return False
    row_evidence = False
    last_idx = len(cells) - 1
    results = []
    for idx, cell in enumerate(cells):
        ok, evidence = _pi_validate_cell(cell, idx == last_idx,
                                         kind == "vertical")
        results.append((ok, evidence))
        if ok and evidence:
            row_evidence = True
    bad = [idx for idx, (ok, _ev) in enumerate(results) if not ok]
    if not bad:
        return row_evidence
    if (kind != "vertical" or not 3 <= len(cells) <= 12
            or len(bad) != 1):
        return False
    candidate = bad[0]
    compact_siblings = 0
    for idx, (ok, evidence) in enumerate(results):
        if idx == candidate:
            continue
        if (ok and evidence
                and _pi_cell_has_compact_token(cells[idx])):
            compact_siblings += 1
    if compact_siblings < 2:
        return False
    ok_relaxed, _ev_relaxed = _pi_relaxed_cell_ok(
        cells[candidate], candidate == last_idx, True)
    return ok_relaxed


def _pi_passive_tail(lines, start, n):
    if n - start > 8:
        return False
    nonempty = 0
    pending_blank = 0
    seen_nonempty = False
    seen_rows = set()
    first_nonempty = True
    for idx in range(start, n):
        plain = _line_text(lines[idx])
        stripped = plain.strip(_PI_H)
        if not stripped:
            pending_blank += 1
            continue
        if seen_nonempty or nonempty:
            if pending_blank > 1:
                return False
        else:
            if pending_blank > 1:
                return False
        pending_blank = 0
        seen_nonempty = True
        nonempty += 1
        if nonempty > 4:
            return False
        if stripped in seen_rows:
            return False
        seen_rows.add(stripped)
        if not _pi_passive_row(plain, first=first_nonempty):
            return False
        first_nonempty = False
    return True


def _pi_classify_entry(lines, n, agent_status):
    approval = {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    unknown = {"kind": "unknown", "safe_to_send": False,
               "reason": "unverified_screen"}
    if agent_status == "blocked":
        return approval
    box = _pi_locate_box(lines, n)
    if box is None:
        if _pi_approval_scan(lines, 0, n):
            return approval
        if agent_status not in ("idle", "done"):
            return None
        return unknown
    top_idx, bottom_idx = box
    if _pi_approval_scan(lines, top_idx, n):
        return approval
    if _pi_active_overlay_approval(lines, top_idx):
        return approval
    if agent_status not in ("idle", "done"):
        return None
    if n - (bottom_idx + 1) > 8:
        return unknown
    interior = lines[top_idx + 1]
    interior_stripped = _line_text(interior).strip(_PI_H)
    if interior_stripped:
        non_h = [item for item in interior if item[0] not in _PI_H]
        if non_h and all(dim or grey for _ch, dim, grey in non_h):
            return unknown
        return {"kind": "draft", "safe_to_send": False,
                "reason": "unsent_text"}
    if _pi_passive_tail(lines, bottom_idx + 1, n):
        return {"kind": "empty", "safe_to_send": True,
                "reason": "prompt_empty"}
    return unknown


def classify_visible_ansi(text, agent_status=None, agent_kind=None):
    """Classify a visible ANSI snapshot into one of five safe input states."""
    if agent_kind == "pi" and agent_status == "blocked":
        return {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    ok, lines, bg_lines = _parse_ansi_with_bg(text)
    if not ok:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    n = len(lines)
    if n and not lines[-1]:
        n -= 1
    if agent_kind == "pi":
        pi_state = _pi_classify_entry(lines, n, agent_status)
        if pi_state is not None:
            return pi_state
    start = max(0, len(lines) - 16)
    candidates = []
    for idx in range(start, len(lines)):
        col = _prompt_column(lines[idx])
        if col is not None:
            candidates.append((idx, col))
    prompt_idx = candidates[-1][0] if candidates else None
    if _is_approval(lines, agent_status, prompt_idx, agent_kind):
        return {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    if agent_kind == "codex" and agent_status in ("idle", "done"):
        codex_state = _classify_codex_bg_box(lines, bg_lines, start)
        if codex_state is not None:
            return codex_state
        if _codex_adjacent_bg_incomplete(lines, bg_lines, start,
                                         candidates):
            return {"kind": "unknown", "safe_to_send": False,
                    "reason": "unverified_screen"}
    elif (_codex_shaded_box_present(lines, bg_lines, start)
          or _codex_adjacent_bg_incomplete(lines, bg_lines, start,
                                           candidates)):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    if not candidates or len(candidates) > 1:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    prompt_idx, prompt_col = candidates[0]
    prompt_plain = _line_text(lines[prompt_idx])
    top_idx = None
    scan_from = max(0, prompt_idx - 6)
    for idx in range(prompt_idx - 1, scan_from - 1, -1):
        plain = _line_text(lines[idx])
        if not plain.strip(" \xa0"):
            break
        if _is_horizontal_border(plain):
            top_idx = idx
            break
        if _is_known_status_line(plain):
            break
    bottom_idx = None
    below_lines = []
    for idx in range(prompt_idx + 1, len(lines)):
        plain = _line_text(lines[idx])
        if _is_horizontal_border(plain):
            bottom_idx = idx
            break
        if not plain.strip(" \xa0"):
            continue
        if _is_known_status_line(plain):
            continue
        below_lines.append((idx, plain))
    if bottom_idx is not None and _below_box_approval(lines, bottom_idx):
        return {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    claude_box = False
    if (agent_kind == "claude" and agent_status in ("idle", "done")
            and len(candidates) == 1 and bottom_idx == prompt_idx + 1
            and prompt_idx > 0):
        bottom_w = _claude_pure_border_width(
            _line_text(lines[bottom_idx]))
        if bottom_w is not None:
            if top_idx is None:
                top_w = _claude_top_border_width(
                    _line_text(lines[prompt_idx - 1]))
                if top_w == bottom_w:
                    top_idx = prompt_idx - 1
            if top_idx == prompt_idx - 1:
                top_w = _claude_top_border_width(
                    _line_text(lines[top_idx]))
                if top_w == bottom_w:
                    claude_box = True
    boxed = bool(top_idx is not None or bottom_idx is not None
                 or _has_box_edge(prompt_plain) or below_lines
                 and any(_has_box_edge(p) for _idx, p in below_lines))
    if boxed and (top_idx is None or bottom_idx is None):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    if not boxed and below_lines:
        for idx, plain in below_lines:
            state = _classify_inside_line(lines[idx], agent_kind)
            if state is not None:
                return state
    if boxed:
        if top_idx is not None and bottom_idx is not None:
            for idx in range(top_idx + 1, bottom_idx):
                if idx == prompt_idx:
                    continue
                state = _classify_inside_line(lines[idx], agent_kind)
                if state is not None:
                    return state
    claude_ghost = False
    if claude_box:
        pchars = lines[prompt_idx]
        if (prompt_col + 2 <= len(pchars)
                and pchars[prompt_col][0] == "❯"
                and pchars[prompt_col + 1][0] == "\xa0"):
            claude_ghost = True
    if claude_ghost:
        rest = _claude_box_rest(pchars, prompt_col)
        return _classify_claude_box_rest(rest)
    rest = _rest_after_prompt(lines[prompt_idx], prompt_col, boxed)
    state = _classify_rest(rest, agent_kind, claude_ghost=claude_ghost)
    if agent_kind == "pi" and state.get("safe_to_send"):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    return state
