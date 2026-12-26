"""Pure task-card input validation and card construction helpers."""
import json
import re
import time

TASK_FIELDS = ("objective", "deliverables", "acceptance", "scope",
               "constraints")
TASK_FIELDS_EXPECTED = ("one of: objective, deliverables, acceptance, "
                        "scope, constraints")
MAX_INPUT_BYTES = 16384
MAX_LIST_ITEMS = 32
MAX_ITEM_CHARS = 4000

_SAFE_FIELD_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")


class TaskSpecError(Exception):
    """Fixed, content-free invalid task field error."""

    def __init__(self, field, expected):
        self.field = field
        self.expected = expected
        super().__init__("invalid task field")


def _utf8_ok(value):
    try:
        value.encode("utf-8")
    except Exception:
        return False
    return True


def _validate_text(value):
    return (isinstance(value, str) and bool(value.strip())
            and len(value) <= MAX_ITEM_CHARS
            and "\x00" not in value
            and _utf8_ok(value))


def _safe_label(key):
    if isinstance(key, str) and _SAFE_FIELD_RE.fullmatch(key):
        return key
    return "<unknown>"


class TaskSpec:
    """Immutable validated task specification."""

    __slots__ = ("_objective", "_deliverables", "_acceptance", "_scope",
                 "_constraints")

    def __init__(self, objective, deliverables, acceptance, scope,
                 constraints):
        object.__setattr__(self, "_objective", objective)
        object.__setattr__(self, "_deliverables", tuple(deliverables))
        object.__setattr__(self, "_acceptance", tuple(acceptance))
        object.__setattr__(self, "_scope", scope)
        object.__setattr__(self, "_constraints", tuple(constraints))

    def __setattr__(self, name, value):
        raise AttributeError("immutable TaskSpec")

    def __delattr__(self, name):
        raise AttributeError("immutable TaskSpec")

    @property
    def objective(self):
        return self._objective

    @property
    def deliverables(self):
        return self._deliverables

    @property
    def acceptance(self):
        return self._acceptance

    @property
    def scope(self):
        return self._scope

    @property
    def constraints(self):
        return self._constraints

    def as_dict(self):
        out = {"objective": self._objective}
        if self._deliverables:
            out["deliverables"] = list(self._deliverables)
        if self._acceptance:
            out["acceptance"] = list(self._acceptance)
        if self._scope is not None:
            out["scope"] = self._scope
        if self._constraints:
            out["constraints"] = list(self._constraints)
        return out

    def field_dict(self):
        return self.as_dict()


def parse_task_spec(obj, allow_legacy_type=False):
    if not isinstance(obj, dict):
        raise TaskSpecError("<json>", "JSON object")
    work = dict(obj)
    if allow_legacy_type and "type" in work:
        work.pop("type", None)
    for key in work:
        if key not in TASK_FIELDS:
            raise TaskSpecError(_safe_label(key), TASK_FIELDS_EXPECTED)
    objective = work.get("objective")
    if not _validate_text(objective):
        raise TaskSpecError("objective", "nonempty string")
    scope = None
    if "scope" in work:
        scope = work.get("scope")
        if not _validate_text(scope):
            raise TaskSpecError("scope", "nonempty string")
    lists = {}
    for key in ("deliverables", "acceptance", "constraints"):
        if key not in work:
            lists[key] = ()
            continue
        value = work.get(key)
        if type(value) is not list or len(value) > MAX_LIST_ITEMS:
            raise TaskSpecError(key, "list[str]")
        for item in value:
            if not _validate_text(item):
                raise TaskSpecError(key, "list[str]")
        lists[key] = tuple(value)
    return TaskSpec(objective, lists["deliverables"], lists["acceptance"],
                    scope, lists["constraints"])


def _no_dup_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate json key")
        out[key] = value
    return out


def _reject_constant(value):
    raise ValueError("non-finite json constant")


def strict_json_loads(raw):
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise TaskSpecError("<json>", "valid UTF-8 JSON object")
    elif isinstance(raw, str):
        text = raw
    else:
        raise TaskSpecError("<json>", "JSON object")
    try:
        encoded = text.encode("utf-8")
    except UnicodeEncodeError:
        raise TaskSpecError("<json>", "valid UTF-8 JSON object")
    if len(encoded) > MAX_INPUT_BYTES:
        raise TaskSpecError("<json>", "JSON object up to 16384 bytes")
    try:
        parsed = json.loads(text, object_pairs_hook=_no_dup_pairs,
                            parse_constant=_reject_constant)
    except Exception:
        raise TaskSpecError("<json>",
                            "valid JSON object without duplicate keys")
    if not isinstance(parsed, dict):
        raise TaskSpecError("<json>", "JSON object")
    return parsed


def _utc_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def make_task_card_dict(spec_dict, card_id, task_id, from_name, to_name,
                        created_at=None):
    card = {
        "type": "task",
        "card_id": card_id,
        "created_at": created_at or _utc_iso(),
        "from": from_name,
        "to": to_name,
        "task_id": task_id,
    }
    if isinstance(spec_dict, dict):
        objective = spec_dict.get("objective")
        if isinstance(objective, str) and objective.strip():
            card["objective"] = objective
        for key in ("deliverables", "acceptance"):
            value = spec_dict.get(key)
            if isinstance(value, (list, tuple)) and value:
                card[key] = list(value)
        constraints = spec_dict.get("constraints")
        if isinstance(constraints, (list, tuple)) and constraints:
            card["constraints"] = list(constraints)
        scope = spec_dict.get("scope")
        if isinstance(scope, str) and scope.strip():
            card["scope"] = scope
    return card
