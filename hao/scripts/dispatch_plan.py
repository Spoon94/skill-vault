"""Pure dispatch request bundles and planning helpers (stdlib only)."""
from dataclasses import dataclass
from typing import Any, Optional, Tuple


@dataclass(frozen=True)
class DispatchRequest:
    target: str = ""
    text: Optional[str] = None
    wait: bool = False
    mode: Optional[str] = None
    wake: Optional[str] = None
    timeout: int = 1800
    machine: Optional[str] = None
    strict_ledger: bool = False
    text_only: bool = False
    max_lines: Optional[int] = None
    as_human: bool = False
    protect_result: bool = False


@dataclass(frozen=True)
class CardContext:
    classification: Optional[str] = None
    intent: Optional[str] = None
    ref: Optional[str] = None
    card: Optional[str] = None
    card_fields: Any = None
    card_stdin: bool = False
    thread: Optional[str] = None
    feedback: Optional[str] = None
    task: bool = False
    task_spec: Any = None
    task_explicit: bool = False
    rework_meta: Any = None


@dataclass(frozen=True)
class ResolvedDispatch:
    pane: str
    label: str
    workspace: Optional[str]
    role: Optional[str]
    tier: Optional[str]
    caller: dict
    route_class: str


_DISPATCH_FIELDS = frozenset(DispatchRequest.__dataclass_fields__)
_CARD_FIELDS = frozenset(CardContext.__dataclass_fields__)
_ALL_FIELDS = _DISPATCH_FIELDS | _CARD_FIELDS


def bundle_ask_params(**kwargs) -> Tuple[DispatchRequest, CardContext]:
    """Bundle cmd_ask keyword arguments into immutable request/context."""
    unknown = set(kwargs) - _ALL_FIELDS
    if unknown:
        raise TypeError("unknown ask parameters: " + ", ".join(sorted(unknown)))
    req_kwargs = {k: v for k, v in kwargs.items() if k in _DISPATCH_FIELDS}
    card_kwargs = {k: v for k, v in kwargs.items() if k in _CARD_FIELDS}
    return DispatchRequest(**req_kwargs), CardContext(**card_kwargs)


def build_role_plan(task, explicit_role, nm):
    """Single production role-plan computation for suggest (pure, no I/O)."""
    positive_text, constraints = nm.split_task_clauses(task)
    positive = (positive_text.strip()
                if isinstance(positive_text, str) else "")
    scored = []
    for group, info in nm.NAMES.items():
        if positive:
            score, matched = nm.score_keywords(
                positive, info["keywords_zh"], info["keywords_en"])
        else:
            score, matched = 0, []
        scored.append((group, score, list(dict.fromkeys(matched))))
    ordered = sorted(scored, key=lambda row: -row[1])
    best, best_score, _best_m = ordered[0]
    matched_domain = best_score > 0 if positive else False
    roles = (nm.suggest_roles_for(positive, best if matched_domain else None)
             if positive else [])
    explicit = (explicit_role
                if isinstance(explicit_role, str)
                and explicit_role in nm.ROLES else None)
    if explicit is not None:
        selected = None
        rest = []
        for item in roles:
            if item.get("role") == explicit and selected is None:
                selected = dict(item)
            else:
                rest.append(item)
        if selected is None:
            selected = dict(role=explicit, **nm.ROLES[explicit],
                            matched_by=["explicit_role"])
        roles = ([selected] + rest)[:4]
    selected_role = (explicit if explicit is not None
                     else (roles[0].get("role") if roles else None))
    role_priority = {}
    if selected_role is not None:
        role_priority[selected_role] = 3
    listed = [r.get("role") for r in roles
              if isinstance(r, dict) and r.get("role")]
    for idx, rname in enumerate(listed):
        if rname not in role_priority:
            role_priority[rname] = 2 if idx else max(
                role_priority.get(rname, 0), 2)
    selected_group = (nm.ROLES.get(selected_role, {}).get("group")
                      if selected_role else None)
    return {
        "positive_text": positive,
        "constraints": constraints,
        "ordered": ordered,
        "matched": matched_domain,
        "roles": roles,
        "selected_role": selected_role,
        "role_priority": role_priority,
        "selected_group": selected_group,
    }
