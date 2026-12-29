"""Pure ANSI SGR/text span parsing and visible input state classification."""
import re
import unicodedata

MAX_SNAPSHOT_CHARS = 131072
_PROMPTS = ("❯", "›", ">")
_PLACEHOLDER_TEXTS = frozenset({"ask anything", "ask codex to do anything"})
_PLACEHOLDER_TEXTS_BY_KIND = {
    "agy": frozenset({"auto mode: edits"}),
}
_PLACEHOLDER_SUFFIXES = ("...", "…")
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


def _apply_sgr(values, dim, fg):
    i = 0
    while i < len(values):
        v = values[i]
        if v == 0:
            dim, fg = False, None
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
        elif (30 <= v <= 37) or (90 <= v <= 97):
            fg = ("basic", v)
            i += 1
        elif v == 49 or (40 <= v <= 47) or (100 <= v <= 107):
            i += 1
        elif v in (38, 48):
            if i + 1 >= len(values):
                return dim, fg, False
            mode = values[i + 1]
            if mode == 5:
                if i + 2 >= len(values):
                    return dim, fg, False
                n = values[i + 2]
                if not 0 <= n <= 255:
                    return dim, fg, False
                if v == 38:
                    fg = ("256", n)
                i += 3
            elif mode == 2:
                if i + 4 >= len(values):
                    return dim, fg, False
                r, g, b = values[i + 2], values[i + 3], values[i + 4]
                if any(not 0 <= x <= 255 for x in (r, g, b)):
                    return dim, fg, False
                if v == 38:
                    fg = ("rgb", r, g, b)
                i += 5
            else:
                return dim, fg, False
        else:
            i += 1
    return dim, fg, True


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


def parse_ansi_lines(text):
    """Parse visible ANSI text into lines of (char, dim, is_grey) tuples.

    Returns ``(ok, lines)``; invalid control sequences or text shapes yield
    ``(False, None)``.  No raw content is returned beyond the internal chars.
    """
    if not _valid_text(text):
        return False, None
    text = text.replace("\r\n", "\n")
    lines = [[]]
    dim = False
    fg = None
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\x1b":
            j = i + 1
            if j >= n or text[j] != "[":
                return False, None
            j += 1
            while j < n and ("0" <= text[j] <= "9" or text[j] in ";?"):
                j += 1
            if j >= n:
                return False, None
            seq = text[i:j + 1]
            if not _CSI_SGR_RE.match(seq):
                return False, None
            values = _parse_sgr(seq[2:-1])
            if values is None:
                return False, None
            dim, fg, ok = _apply_sgr(values, dim, fg)
            if not ok:
                return False, None
            i = j + 1
            continue
        if ch == "\n":
            lines.append([])
            i += 1
            continue
        lines[-1].append((ch, dim, _is_grey_style(dim, fg)))
        i += 1
    return True, lines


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


def _approval_active_text(lines, prompt_idx):
    start = max(0, len(lines) - 16)
    if prompt_idx is None:
        return "\n".join(_line_text(line).strip()
                         for line in lines[start:])
    begin = prompt_idx
    while begin > start:
        prev_plain = _line_text(lines[begin - 1])
        if (not prev_plain.strip(" \xa0")
                or _is_horizontal_border(prev_plain)):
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


def _is_approval(lines, agent_status, prompt_idx):
    if agent_status == "blocked":
        return True
    tail = _approval_active_text(lines, prompt_idx)
    return any(pattern.search(tail) for pattern in _APPROVAL_PATTERNS)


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


def _classify_rest(rest, agent_kind=None):
    if not rest:
        return {"kind": "empty", "safe_to_send": True,
                "reason": "prompt_empty"}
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
_PI_QUANTITY = r"[0-9]+(?:\.[0-9]+)?[KM]?"
_PI_F_RE = re.compile(
    r"^↑" + _PI_QUANTITY + r"[ \xa0]+↓" + _PI_QUANTITY + r"$")
_PI_U_RE = re.compile(
    r"^" + _PI_QUANTITY + r"/" + _PI_QUANTITY + r"$")
_PI_P_RE = re.compile(r"^[▁▂▃▄▅▆▇█](?:100|[0-9]|[1-9][0-9])%$")
_PI_P_CLOCK_RE = re.compile(
    r"^[▁▂▃▄▅▆▇█](?:100|[0-9]|[1-9][0-9])%[ \xa0]+⏱"
    r"[0-9]+(?:\.[0-9]+)?$")
_PI_E_PIPE_RE = re.compile(r"^(?:[0-9]+(?:\.[0-9]+)?s|\.\.\.)$")
_PI_IDENT_BASE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:/-]{0,63}$")
_PI_I_COUNT_RE = re.compile(
    r"^([A-Za-z0-9_][A-Za-z0-9_.:/-]{0,63})"
    r"(?:[ \xa0]\+([1-9][0-9]{0,5}))?$")
_PI_T_RE = re.compile(
    r"^pi(?:[ \xa0]·[ \xa0][A-Za-z][A-Za-z0-9]{0,23})?$")
_PI_Q = r"[0-9]{1,6}(?:\.[0-9]{1,2})?[KM]"
_PI_NEW_U_RE = re.compile(r"^[A-Z]" + _PI_Q + r"$")
_PI_NEW_P_RE = re.compile(
    r"^(?:(?:[0-9]|[1-9][0-9])(?:\.[0-9])?|100(?:\.0)?)%/"
    + _PI_Q + r"$")
_PI_NEW_P_2DEC_RE = re.compile(
    r"^(?:(?:0|[1-9][0-9]?)\.[0-9]{2}|100\.00)%/"
    + _PI_Q + r"$")
_PI_NEW_E_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9]{0,15}[ \xa0][0-9]{1,3}\.[0-9]{1,3}"
    r"[ \xa0][A-Za-z][A-Za-z0-9]{0,15}[ \xa0]·[ \xa0]"
    r"[A-Za-z][A-Za-z0-9]{0,15}(?:\.\.\.)?$")
_PI_E_WORD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,15}$")
_PI_VERSION_TOKEN_RE = re.compile(
    r"^[A-Zv][0-9]{1,3}(?:\.[0-9]{1,3}){1,2}$")
_PI_DIGIT_WORD_RE = re.compile(r"^[0-9]{1,6}$")
_PI_T_H = " \xa0"


def _pi_c_ok(slot):
    if not isinstance(slot, str) or not slot.startswith("…"):
        return False
    rest = slot[1:]
    if not rest:
        return False
    return all(ch.isprintable() and not ch.isspace() and ch != "|"
               for ch in rest)


def _pi_i_ok(slot):
    if len(slot) > 72:
        return False
    match = _PI_I_COUNT_RE.fullmatch(slot)
    if match is None:
        return False
    return len(match.group(1)) <= 64


def _pi_j_ok(slot):
    return (_PI_IDENT_BASE_RE.fullmatch(slot) is not None
            and len(slot) <= 64)


def _pi_duration_ok(text):
    units = "dhms"
    pos = 0
    seg = 0
    prev = None
    while pos < len(text):
        start = pos
        while pos < len(text) and "0" <= text[pos] <= "9":
            pos += 1
        digits = text[start:pos]
        if not digits:
            return False
        if seg == 0:
            if len(digits) > 3:
                return False
            if len(digits) == 3 and digits[0] == "0":
                return False
        elif len(digits) > 2:
            return False
        if pos >= len(text):
            return False
        unit = text[pos]
        pos += 1
        if unit not in units:
            return False
        idx = units.index(unit)
        if prev is not None and idx != prev + 1:
            return False
        prev = idx
        if seg > 0:
            value = int(digits)
            if unit == "h" and value > 23:
                return False
            if unit in ("m", "s") and value > 59:
                return False
        seg += 1
        if seg > 4:
            return False
    return 1 <= seg <= 4


def _pi_t_ok(slot):
    if not isinstance(slot, str) or len(slot) > 29:
        return False
    if slot == "pi":
        return True
    if (slot[:2] != "pi" or len(slot) < 6
            or slot[2] not in _PI_T_H or slot[3] != "·"
            or slot[4] not in _PI_T_H):
        return False
    rest = slot[5:]
    if not rest:
        return False
    if "A" <= rest[0] <= "Z" or "a" <= rest[0] <= "z":
        return _PI_T_RE.fullmatch(slot) is not None
    if "0" <= rest[0] <= "9":
        return _pi_duration_ok(rest)
    return False


def _pi_new_u_ok(slot):
    return (len(slot) <= 11
            and _PI_NEW_U_RE.fullmatch(slot) is not None)


def _pi_u_ok(slot):
    return ((_PI_U_RE.fullmatch(slot) is not None)
            or _pi_new_u_ok(slot))


def _pi_p_ok(slot, prefixed_u=False):
    if _PI_P_RE.fullmatch(slot) is not None:
        return True
    if len(slot) > 18:
        return False
    if _PI_NEW_P_RE.fullmatch(slot) is not None:
        return True
    return (prefixed_u and len(slot) <= 18
            and _PI_NEW_P_2DEC_RE.fullmatch(slot) is not None)


def _pi_p_clock_ok(slot):
    return _PI_P_CLOCK_RE.fullmatch(slot) is not None


def _pi_e_words(text):
    if not text:
        return None
    tokens = []
    cur = []
    for ch in text:
        if ch in _PI_T_H:
            if not cur:
                return None
            tokens.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if not cur:
        return None
    tokens.append("".join(cur))
    return tokens


def _pi_versioned_e_ok(slot):
    if not isinstance(slot, str) or len(slot) > 63:
        return False
    text = slot
    if text.endswith("..."):
        text = text[:-3]
    if not text:
        return False
    parts = text.split("·")
    if len(parts) not in (2, 3):
        return False
    left = parts[0]
    if not left or left[-1] not in _PI_T_H:
        return False
    left_words = _pi_e_words(left[:-1])
    if left_words is None or not (2 <= len(left_words) <= 5):
        return False
    if _PI_E_WORD_RE.fullmatch(left_words[0]) is None:
        return False
    if _PI_VERSION_TOKEN_RE.fullmatch(left_words[1]) is None:
        return False
    extras = left_words[2:]
    if len(extras) > 3:
        return False
    w_count = 0
    num_count = 0
    for token in extras:
        if _PI_E_WORD_RE.fullmatch(token) is not None:
            w_count += 1
        elif _PI_DIGIT_WORD_RE.fullmatch(token) is not None:
            num_count += 1
        else:
            return False
    if w_count > 2 or num_count > 1:
        return False
    rights = []
    if len(parts) == 2:
        right = parts[1]
        if not right or right[0] not in _PI_T_H:
            return False
        right = right[1:]
        if _PI_E_WORD_RE.fullmatch(right) is None:
            return False
        rights.append(right)
    else:
        mid = parts[1]
        right = parts[2]
        if (len(mid) < 2 or mid[0] not in _PI_T_H
                or mid[-1] not in _PI_T_H):
            return False
        mid = mid[1:-1]
        if _PI_E_WORD_RE.fullmatch(mid) is None:
            return False
        if not right or right[0] not in _PI_T_H:
            return False
        right = right[1:]
        if _PI_E_WORD_RE.fullmatch(right) is None:
            return False
        rights.extend([mid, right])
    if len(left_words) + len(rights) > 7:
        return False
    return True


def _pi_e_ok(slot):
    if _PI_E_PIPE_RE.fullmatch(slot) is not None:
        return True
    if len(slot) > 63:
        return False
    return (_PI_NEW_E_RE.fullmatch(slot) is not None
            or _pi_versioned_e_ok(slot))


def _valid_pi_header(slots):
    if len(slots) not in (2, 3, 4):
        return False
    if not _pi_c_ok(slots[0]) or not _pi_t_ok(slots[-1]):
        return False
    if len(slots) == 2:
        return True
    if not _pi_i_ok(slots[1]):
        return False
    if len(slots) == 3:
        return True
    return _pi_j_ok(slots[2])


def _valid_pi_metrics(slots):
    if len(slots) < 2 or len(slots) > 4:
        return False
    start = 1 if _PI_F_RE.fullmatch(slots[0]) is not None else 0
    rest = slots[start:]
    if not _pi_u_ok(rest[0]):
        return False
    prefixed_u = _pi_new_u_ok(rest[0])
    if len(rest) == 2:
        return (_pi_p_ok(rest[1], prefixed_u)
                or _pi_p_clock_ok(rest[1]))
    if len(rest) == 3:
        return (_pi_p_ok(rest[1], prefixed_u)
                and _pi_e_ok(rest[2]))
    return False


def _parse_pi_status_line(plain):
    if not isinstance(plain, str):
        return "invalid"
    line = plain.strip(_PI_SLOT_STRIP)
    if not line:
        return "invalid"
    slots = [slot.strip(_PI_SLOT_STRIP) for slot in line.split("|")]
    if not slots or any(not slot for slot in slots):
        return "invalid"
    if slots[0].startswith("…"):
        return "header" if _valid_pi_header(slots) else "invalid"
    return "metrics" if _valid_pi_metrics(slots) else "invalid"


def _valid_pi_footer(plain_lines):
    kinds = []
    for plain in plain_lines:
        if not isinstance(plain, str):
            return False
        if not plain.strip(_PI_SLOT_STRIP):
            continue
        kind = _parse_pi_status_line(plain)
        if kind == "invalid":
            return False
        kinds.append(kind)
    if len(kinds) == 0:
        return True
    if len(kinds) == 1:
        return kinds[0] in ("header", "metrics")
    if len(kinds) == 2:
        return kinds == ["header", "metrics"]
    return False


def _classify_pi_box(lines, start):
    border_indices = []
    widths = {}
    for idx in range(start, len(lines)):
        plain = _line_text(lines[idx])
        width = _pi_border_width(plain)
        if width is not None:
            border_indices.append(idx)
            widths[idx] = width
    if not border_indices:
        return None
    if len(border_indices) != 2:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    top_idx, bottom_idx = border_indices
    if bottom_idx != top_idx + 2:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    if widths[top_idx] != widths[bottom_idx]:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    footer_plain = [_line_text(lines[idx])
                    for idx in range(bottom_idx + 1, len(lines))]
    if not _valid_pi_footer(footer_plain):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    interior = lines[top_idx + 1]
    interior_plain = _line_text(interior)
    if all(ch in _PI_SLOT_STRIP for ch in interior_plain):
        return {"kind": "empty", "safe_to_send": True,
                "reason": "prompt_empty"}
    non_ws = [item for item in interior
              if item[0] not in _PI_SLOT_STRIP]
    if all(dim or grey for _ch, dim, grey in non_ws):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    return {"kind": "draft", "safe_to_send": False,
            "reason": "unsent_text"}


def classify_visible_ansi(text, agent_status=None, agent_kind=None):
    """Classify a visible ANSI snapshot into one of five safe input states."""
    ok, lines = parse_ansi_lines(text)
    if not ok:
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    start = max(0, len(lines) - 16)
    candidates = []
    for idx in range(start, len(lines)):
        col = _prompt_column(lines[idx])
        if col is not None:
            candidates.append((idx, col))
    prompt_idx = candidates[-1][0] if candidates else None
    if _is_approval(lines, agent_status, prompt_idx):
        return {"kind": "approval", "safe_to_send": False,
                "reason": "approval_modal"}
    if agent_kind == "pi" and agent_status in ("idle", "done"):
        pi_state = _classify_pi_box(lines, start)
        if pi_state is not None:
            return pi_state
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
    rest = _rest_after_prompt(lines[prompt_idx], prompt_col, boxed)
    state = _classify_rest(rest, agent_kind)
    if agent_kind == "pi" and state.get("safe_to_send"):
        return {"kind": "unknown", "safe_to_send": False,
                "reason": "unverified_screen"}
    return state
