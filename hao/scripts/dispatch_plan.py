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


def build_role_plan(positive_text, constraints, roles_catalog,
                    selected_role=None, max_roles=4):
    """Normalize a pure role recommendation plan without I/O or side effects."""
    text = positive_text if isinstance(positive_text, str) else ""
    cons = [c for c in (constraints or []) if isinstance(c, str)]
    if isinstance(roles_catalog, dict):
        names = list(roles_catalog)
    elif isinstance(roles_catalog, (list, tuple)):
        names = [r for r in roles_catalog if isinstance(r, str)]
    else:
        names = []
    ordered = []
    if isinstance(selected_role, str) and selected_role in names:
        ordered.append(selected_role)
    for role in names:
        if role not in ordered:
            ordered.append(role)
    try:
        cap = int(max_roles)
    except Exception:
        cap = 4
    if cap < 0:
        cap = 0
    return {
        "positive_text": text.strip(),
        "constraints": cons,
        "selected_role": (selected_role
                          if isinstance(selected_role, str)
                          and selected_role in names else None),
        "ordered_roles": ordered[:cap],
    }


_TRUSTED_CALLER = frozenset({"trusted_coordinator", "trusted_handler"})
_ALLOWED_ROUTES = frozenset({
    "trusted_to_trusted_free",
    "trusted_to_untrusted_default",
    "untrusted_to_untrusted",
    "coord_to_untrusted_card",
})


def plan_route(snapshot):
    """Pure route-category plan from an already verified caller/target snapshot."""
    if not isinstance(snapshot, dict):
        return {"allowed": False, "route_class": None,
                "reason": "invalid_snapshot"}
    pull_state = snapshot.get("pull_state")
    if pull_state not in (None, "absent", "origin"):
        return {"allowed": False, "route_class": None,
                "reason": "E_ROUTE_DENIED"}
    if snapshot.get("denied") is True:
        return {"allowed": False, "route_class": None,
                "reason": snapshot.get("deny_reason") or "E_ROUTE_DENIED"}
    caller = snapshot.get("caller_kind")
    target = snapshot.get("target_kind")
    explicit = snapshot.get("route_class")
    if explicit in _ALLOWED_ROUTES and caller in _TRUSTED_CALLER:
        return {"allowed": True, "route_class": explicit, "reason": "ok"}
    if snapshot.get("card") is True:
        if caller == "trusted_coordinator" and target == "untrusted":
            return {"allowed": True,
                    "route_class": "coord_to_untrusted_card",
                    "reason": "ok"}
        return {"allowed": False, "route_class": None,
                "reason": "E_ROUTE_DENIED"}
    if snapshot.get("classification") == "sensitive":
        if caller in _TRUSTED_CALLER and target in _TRUSTED_CALLER:
            return {"allowed": True,
                    "route_class": "trusted_to_trusted_free",
                    "reason": "ok"}
        return {"allowed": False, "route_class": None,
                "reason": "E_ROUTE_DENIED"}
    if caller in _TRUSTED_CALLER and target in _TRUSTED_CALLER:
        return {"allowed": True, "route_class": "trusted_to_trusted_free",
                "reason": "ok"}
    if caller in _TRUSTED_CALLER and target == "untrusted":
        return {"allowed": True,
                "route_class": "trusted_to_untrusted_default",
                "reason": "ok"}
    if caller == "untrusted" and target == "untrusted":
        return {"allowed": True, "route_class": "untrusted_to_untrusted",
                "reason": "ok"}
    return {"allowed": False, "route_class": None, "reason": "E_ROUTE_DENIED"}
