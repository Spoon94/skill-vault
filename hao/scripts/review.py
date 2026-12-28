"""Pure review-input validation and public view helpers (stdlib only)."""
import hashlib
import json
import re
import time  # noqa: F401 (allowed top-level stdlib import set)

MAX_INPUT_BYTES = 16384
CHECK_STATES = ("verified", "failed", "unverified")
ALLOWED_TOP_KEYS = ("checks", "reviewer", "opinion_ref", "reason")
ALLOWED_CHECK_KEYS = ("id", "state", "evidence_ref", "note")
SAFE_REF_RE = r"[A-Za-z0-9_.:-]{1,80}"
MAX_NOTE_CHARS = 500
MAX_REASON_CHARS = 1000

_SAFE_REF = re.compile(SAFE_REF_RE)
_SAFE_LABEL = re.compile(r"[a-z][a-z0-9_]{0,31}")
_TOP_EXPECTED = "one of: checks, reviewer, opinion_ref, reason"
_INNER_EXPECTED = "allowed check keys id, state, evidence_ref, note"
_IDS_EXPECTED = "each acceptance item A1..An exactly once"
_STATE_EXPECTED = "one of: verified, failed, unverified"


class ReviewInputError(Exception):
    def __init__(self, field, expected):
        super().__init__("invalid review input")
        self.field = field
        self.expected = expected


def _valid_ref(value):
    return isinstance(value, str) and _SAFE_REF.fullmatch(value) is not None


def _valid_text(value, limit, allow_blank=False):
    if not isinstance(value, str):
        return False
    if not allow_blank and not value.strip():
        return False
    if len(value) > limit or "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _safe_label(key):
    if isinstance(key, str) and _SAFE_LABEL.fullmatch(key):
        return key
    return "<unknown>"


def acceptance_ids(task_spec_dict):
    acceptance = (task_spec_dict.get("acceptance")
                  if isinstance(task_spec_dict, dict) else None)
    if isinstance(acceptance, list) and acceptance:
        return [f"A{i}" for i in range(1, len(acceptance) + 1)]
    return ["A1"]


def acceptance_labels(task_spec_dict):
    spec = task_spec_dict if isinstance(task_spec_dict, dict) else {}
    acceptance = spec.get("acceptance")
    if isinstance(acceptance, list) and acceptance:
        return {f"A{i}": acceptance[i - 1]
                for i in range(1, len(acceptance) + 1)}
    objective = spec.get("objective")
    return {"A1": objective if isinstance(objective, str) else ""}


def parse_review_input(obj, task_spec_dict, action):
    if action not in ("hold", "accept", "rework"):
        raise ReviewInputError("action", "one of: hold, accept, rework")
    if not isinstance(obj, dict):
        raise ReviewInputError("json", "JSON object")
    for key in obj:
        if key not in ALLOWED_TOP_KEYS:
            raise ReviewInputError(_safe_label(key), _TOP_EXPECTED)
    checks = obj.get("checks")
    if (not isinstance(checks, list) or not checks or len(checks) > 64):
        raise ReviewInputError("checks", "nonempty list of check objects")
    normalized_checks = []
    for item in checks:
        if not isinstance(item, dict):
            raise ReviewInputError("checks", "nonempty list of check objects")
        for key in item:
            if key not in ALLOWED_CHECK_KEYS:
                raise ReviewInputError("checks", _INNER_EXPECTED)
        cid = item.get("id")
        state = item.get("state")
        if not isinstance(cid, str):
            raise ReviewInputError("checks", _IDS_EXPECTED)
        if not isinstance(state, str) or state not in CHECK_STATES:
            raise ReviewInputError("checks", _STATE_EXPECTED)
        row = {"id": cid, "state": state}
        if "evidence_ref" in item:
            if not _valid_ref(item["evidence_ref"]):
                raise ReviewInputError("evidence_ref", "safe reference token")
            row["evidence_ref"] = item["evidence_ref"]
        if "note" in item:
            if not _valid_text(item["note"], MAX_NOTE_CHARS):
                raise ReviewInputError("note", "short note text")
            row["note"] = item["note"]
        normalized_checks.append(row)
    ids = [row["id"] for row in normalized_checks]
    if (len(ids) != len(set(ids))
            or set(ids) != set(acceptance_ids(task_spec_dict))):
        raise ReviewInputError("checks", _IDS_EXPECTED)
    out = {"checks": normalized_checks}
    for key in ("reviewer", "opinion_ref"):
        if key in obj:
            if not _valid_ref(obj[key]):
                raise ReviewInputError(key, "safe reference token")
            out[key] = obj[key]
    if action == "rework":
        if "reason" not in obj:
            raise ReviewInputError("reason", "nonempty rework instruction")
        reason = obj.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ReviewInputError("reason", "nonempty rework instruction")
        if not _valid_text(reason, MAX_REASON_CHARS):
            raise ReviewInputError("reason", "short text")
        out["reason"] = reason
    elif "reason" in obj:
        if not _valid_text(obj["reason"], MAX_REASON_CHARS):
            raise ReviewInputError("reason", "short text")
        out["reason"] = obj["reason"]
    if action == "rework":
        if not any(row["state"] in ("failed", "unverified")
                   for row in normalized_checks):
            raise ReviewInputError(
                "checks", "at least one failed or unverified check")
    return out


def strict_review_loads(raw):
    try:
        if isinstance(raw, bytes):
            text = raw.decode("utf-8")
        elif isinstance(raw, str):
            text = raw
        else:
            raise ValueError("type")
        if len(text.encode("utf-8")) > MAX_INPUT_BYTES:
            raise ValueError("size")

        def _pairs(items):
            out = {}
            for key, value in items:
                if key in out:
                    raise ValueError("duplicate key")
                out[key] = value
            return out

        def _constant(_value):
            raise ValueError("constant")

        value = json.loads(text, object_pairs_hook=_pairs,
                           parse_constant=_constant)
        if not isinstance(value, dict):
            raise ValueError("object")
        return value
    except Exception as exc:
        raise ReviewInputError("<json>", "valid JSON object") from exc


def decision_digest(normalized_input):
    raw = json.dumps(normalized_input, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def public_review_dict(rec):
    rec = rec if isinstance(rec, dict) else {}
    spec = rec.get("task_spec")
    spec = spec if isinstance(spec, dict) else {}
    checks = rec.get("checks")
    checks_copy = (list(checks) if isinstance(checks, list) else None)
    failed = []
    if isinstance(checks, list):
        for item in checks:
            if not isinstance(item, dict):
                continue
            if item.get("state") == "verified":
                continue
            row = {"id": item.get("id"), "state": item.get("state")}
            if "note" in item:
                row["note"] = item["note"]
            failed.append(row)
    out = {
        "ok": True,
        "shortid": rec.get("sid"),
        "card_id": rec.get("card_id"),
        "root_card_id": rec.get("root_card_id"),
        "round": rec.get("round"),
        "review_state": rec.get("review_state"),
        "objective": spec.get("objective"),
    }
    for key in ("deliverables", "acceptance", "constraints"):
        if key in spec:
            value = spec.get(key)
            out[key] = list(value) if isinstance(value, list) else value
    out["scope_present"] = bool(spec.get("scope"))
    out["scope"] = spec.get("scope")
    out["reviewer"] = rec.get("reviewer")
    out["opinion_ref"] = rec.get("opinion_ref")
    out["designated_reviewer"] = rec.get("designated_reviewer")
    out["checks"] = checks_copy
    out["unverified_or_failed"] = failed
    out["requires_reply"] = False
    history = rec.get("history")
    if isinstance(history, list):
        out["history"] = json.loads(json.dumps(history, ensure_ascii=False))
    child = rec.get("rework_shortid") or rec.get("child_shortid")
    if child:
        out["child_shortid"] = child
    if rec.get("rework_shortid"):
        out["rework_shortid"] = rec.get("rework_shortid")
    if rec.get("accepted_at") is not None:
        out["accepted_at"] = rec.get("accepted_at")
    digest = rec.get("last_decision_digest")
    if digest is None:
        digest = rec.get("decision_digest")
    if digest is not None:
        out["decision_digest"] = digest
    return out
