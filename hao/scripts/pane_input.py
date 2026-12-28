"""Pure ANSI SGR/text span parsing and visible input state classification."""
import re

MAX_SNAPSHOT_CHARS = 131072
_PROMPTS = ("❯", "›", ">")
_APPROVAL_PATTERNS = (
    re.compile(r"\bdo you want to\b", re.I),
    re.compile(r"\bapproval\b", re.I),
    re.compile(r"\bpermission to\b", re.I),
    re.compile(r"\bapprove\b", re.I),
    re.compile(r"\[(y|Y)/[nN]\]"),
    re.compile(r"\([yY]/[nN]\)"),
    re.compile(r"\benter to confirm\b", re.I),
    re.compile(r"❯\s*1[.)]\s*(yes|allow)\b", re.I),
    re.compile(r"\b1\.\s*yes\b.*\b2\.\s*no\b", re.I),
)
_PLACEHOLDER_RE = re.compile(
    r"^(?:ask\b.*|try\b.*|type\b.*|input\b.*|message\b.*|press\b.*|"
    r"(?:输入|提问|请输入).*)$", re.I | re.S)
_CSI_SGR_RE = re.compile(r"^\x1b\[[0-9;]*m$")
_CSI_VIS_RE = re.compile(r"^\x1b\[\?25[hl]$")
_CSI_CLEAR_RE = re.compile(r"^\x1b\[(?:K|2K)$")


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
    return True


def _parse_sgr(params):
    values = []
    if params == "":
        values = [0]
    else:
        for part in params.split(";"):
            try:
                values.append(int(part) if part else 0)
            except ValueError:
                values.append(0)
    return values


def _apply_sgr(values, dim, fg):
    i = 0
    while i < len(values):
        v = values[i]
        if v == 0:
            dim, fg = False, None
        elif v == 1:
            pass
        elif v == 2:
            dim = True
        elif v == 22:
            dim = False
        elif v == 39:
            fg = None
        elif 30 <= v <= 37 or 90 <= v <= 97:
            fg = ("basic", v)
        elif v in (38, 48) and i + 1 < len(values):
            mode = values[i + 1]
            if v == 38 and mode == 5 and i + 2 < len(values):
                fg = ("256", values[i + 2])
                i += 2
            elif v == 38 and mode == 2 and i + 4 < len(values):
                fg = ("rgb", values[i + 2], values[i + 3], values[i + 4])
                i += 4
            else:
                i += 1
        i += 1
    return dim, fg


def _is_grey_style(dim, fg):
    if dim:
        return True
    if not isinstance(fg, tuple) or not fg:
        return False
    if fg[0] == "256":
        return isinstance(fg[1], int) and 232 <= fg[1] <= 255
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
            if j >= n:
                return False, None
            if text[j] == "[":
                j += 1
                while j < n and ("0" <= text[j] <= "9" or text[j] in ";?"):
                    j += 1
                if j >= n:
                    return False, None
                seq = text[i:j + 1]
                if not _CSI_SGR_RE.match(seq) and not _CSI_VIS_RE.match(seq) \
                        and not _CSI_CLEAR_RE.match(seq):
                    return False, None
                if _CSI_SGR_RE.match(seq):
                    values = _parse_sgr(seq[2:-1])
                    dim, fg = _apply_sgr(values, dim, fg)
                i = j + 1
                continue
            return False, None
        if ch == "\n":
            lines.append([])
            i += 1
            continue
        if ch == "\t":
            lines[-1].append((ch, dim, _is_grey_style(dim, fg)))
            i += 1
            continue
        lines[-1].append((ch, dim, _is_grey_style(dim, fg)))
        i += 1
    return True, lines


def _line_text(chars):
    return "".join(item[0] for item in chars)


def _border_line(plain):
    stripped = plain.strip(" \xa0│")
    return bool(stripped) and re.fullmatch(r"─{4,}", stripped) is not None


def _is_approval(text, agent_status):
    if agent_status == "blocked":
        return True
    tail = "\n".join(_line_text(line).strip()
                     for line in text[-16:])
    return any(pattern.search(tail) for pattern in _APPROVAL_PATTERNS)


def classify_visible_ansi(text, agent_status=None, agent_kind=None):
    """Classify a visible ANSI snapshot into one of five safe input states."""
    return {"kind": "unknown", "safe_to_send": False,
            "reason": "unverified_screen"}
