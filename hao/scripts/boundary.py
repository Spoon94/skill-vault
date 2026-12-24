"""hao sensitive-information boundary core (Python standard library only).

This module is the single implementation point for the boundary machinery:

1. Dual-branch pane label parsing and trust resolution.
2. Route decisions, coordinator checks, and human authorization gates.
3. Session-temporary egress config loading, validation, and revision freeze.
4. Pre-approved release cards, slot cards, canonical rerendering, and the
   shared final payload check.
5. Tier-1 root-secret scanning, Tier-2 PII scanning, deny-term matching, and
   remote integrity plaintext frame extraction.
6. Two-phase session-temporary contentless audit and fixed redacted errors.

Nothing in this module writes outside a caller-provided session-temporary
path, and no error payload includes raw input, matched fragments, or values.
"""

import copy
import datetime
import io
import json
import os
import posixpath
import re
import stat
import sys
import tempfile
import unicodedata
import zlib

POLICY_EXIT = 11

ERROR_CODES = frozenset({
    "E_ROUTE_DENIED",
    "E_CALLER_UNKNOWN",
    "E_TRUST_AUTHORITY",
    "E_TRUST_BINDING",
    "E_CLASSIFICATION_REQUIRED",
    "E_CHANNEL_DENIED",
    "E_REMOTE_FRAME",
    "E_SECRET_REF_ONLY",
    "E_OUTPUT_LEAK",
    "E_AUDIT_UNAVAILABLE",
    "E_RELEASE_POLICY",
    "E_RELEASE_CHOICE",
    "E_RELEASE_SCAN",
    "E_RELEASE_STATE",
    "E_CARD_REQUIRED",
    "E_CONTRACT_INVALID",
    "E_CARD_SCHEMA",
    "E_CONTRACT_SCOPE",
    "E_CARD_LIMIT",
    "E_BAD_CHARS",
    "E_CONTRACT_DENY_TERM",
    "E_RAW_VALUE_DENIED",
    "E_BUDGET_EXHAUSTED",
})

_SAFE_ERROR_TOKEN = re.compile(r"^[A-Za-z0-9_#.-]{1,64}$")


def policy_error_payload(error_code, field=None, rule_id=None):
    """Return the fixed redacted policy rejection JSON object."""
    if error_code not in ERROR_CODES:
        error_code = "E_CONTRACT_INVALID"
    payload = {
        "ok": False,
        "error": "policy_blocked",
        "exit": POLICY_EXIT,
        "error_code": error_code,
    }
    if field and _SAFE_ERROR_TOKEN.fullmatch(field):
        payload["field"] = field
    if rule_id and _SAFE_ERROR_TOKEN.fullmatch(rule_id):
        payload["rule_id"] = rule_id
    return payload


def redacted_error(error_code, field=None, rule_id=None):
    """Alias for policy_error_payload (fixed, content-free error shape)."""
    return policy_error_payload(error_code, field, rule_id)


class PolicyError(Exception):
    """A boundary policy rejection carrying only fixed safe metadata."""

    def __init__(self, error_code, field=None, rule_id=None):
        if error_code not in ERROR_CODES:
            error_code = "E_CONTRACT_INVALID"
        self.error_code = error_code
        self.field = field if field and _SAFE_ERROR_TOKEN.fullmatch(field) else None
        self.rule_id = (rule_id if rule_id and _SAFE_ERROR_TOKEN.fullmatch(rule_id)
                        else None)
        super().__init__(self.error_code)

    def payload(self):
        return policy_error_payload(self.error_code, self.field, self.rule_id)


# ---------------------------------------------------------------------------
# 1. Labels, trust resolution, and route decisions
# ---------------------------------------------------------------------------

OLD_LABEL_RE = re.compile(r"^hao-([a-z]{4,6})(?:-([a-z0-9][a-z0-9-]{0,19}))?$")
TRUSTED_LABEL_RE = re.compile(r"hao-([a-z]{4,6})-([a-z]{7,20})-#trusted")
TRUST_STATES = ("active", "absent", "unadopted", "stale", "invalid")
COORDINATOR_ROLES = frozenset({"techlead", "orchestrator"})
ACTIVE_AGENT_STATUSES = frozenset({"idle", "working", "done", "blocked"})


def parse_label(label, valid_roles, presence="online"):
    """Parse a pane label using the two-branch zero-ambiguity rules.

    A label without ``#`` uses the historical regex and is always untrusted.
    A label with ``#`` must strictly match
    ``hao-<name>-<role>-#trusted`` with a role in ``valid_roles``.  The
    syntactic trusted marker becomes active only when ``presence == "online"``;
    other matching shapes return ``trust_state`` ``"unadopted"`` or ``"stale"``
    and fail closed as untrusted.  Malformed ``#`` labels return ``"invalid"``.
    """
    text = label if isinstance(label, str) else ""
    if "#" not in text:
        m = OLD_LABEL_RE.fullmatch(text)
        if not m:
            return {
                "label": text,
                "name": None,
                "role": None,
                "trust_marker": None,
                "trusted": False,
                "trust_state": "absent",
            }
        return {
            "label": text,
            "name": m.group(1),
            "role": m.group(2),
            "trust_marker": None,
            "trusted": False,
            "trust_state": "absent",
        }
    m = TRUSTED_LABEL_RE.fullmatch(text)
    roles = valid_roles or ()
    if not m or m.group(2) not in roles:
        return {
            "label": text,
            "name": None,
            "role": None,
            "trust_marker": None,
            "trusted": False,
            "trust_state": "invalid",
        }
    name, role = m.group(1), m.group(2)
    if presence == "online":
        return {
            "label": text,
            "name": name,
            "role": role,
            "trust_marker": "trusted",
            "trusted": True,
            "trust_state": "active",
        }
    if presence == "unadopted":
        return {
            "label": text,
            "name": name,
            "role": role,
            "trust_marker": None,
            "trusted": False,
            "trust_state": "unadopted",
        }
    return {
        "label": text,
        "name": name,
        "role": role,
        "trust_marker": None,
        "trusted": False,
        "trust_state": "stale",
    }


def trust_fields(label, valid_roles, presence="online"):
    """Return the three incremental public trust fields for JSON output."""
    parsed = parse_label(label, valid_roles, presence)
    return {
        "trust_marker": parsed["trust_marker"],
        "effective_trust": "trusted" if parsed["trusted"] else "untrusted",
        "trust_state": parsed["trust_state"],
    }


def is_trusted(label, valid_roles, presence="online"):
    return bool(parse_label(label, valid_roles, presence)["trusted"])


def is_coordinator(parsed):
    """True only for an active trusted pane with a coordinator role."""
    return bool(parsed.get("trusted")
                and parsed.get("role") in COORDINATOR_ROLES)


def classify_actor(label, valid_roles, presence="online"):
    """Classify a caller/target pane label into a route actor kind."""
    parsed = parse_label(label, valid_roles, presence)
    text = label if isinstance(label, str) else ""
    if not text or not text.startswith("hao-"):
        kind = "human"
    elif parsed["trusted"]:
        kind = ("trusted_coordinator"
                if parsed["role"] in COORDINATOR_ROLES else "trusted_handler")
    elif parsed["trust_state"] in ("unadopted", "stale"):
        kind = "trusted_inactive"
    else:
        kind = "untrusted"
    out = {"kind": kind}
    out.update(parsed)
    return out


def _deny(error_code, route_class):
    return {"allowed": False, "error_code": error_code,
            "route_class": route_class}


def _allow(route_class):
    return {"allowed": True, "error_code": None, "route_class": route_class}


def _route_actor(value, valid_roles, presence):
    if isinstance(value, dict) and "kind" in value:
        return value
    return classify_actor(value, valid_roles, presence)


def decide_route(caller, target, cmd, classification=None, card=None,
                 release=False, as_human=False, wait=False, is_tty=False,
                 wake=False, *, enhanced=False):
    """Apply the information-boundary route matrix to one command.

    ``caller`` and ``target`` are actor dictionaries from ``classify_actor``.
    Returns ``{"allowed", "error_code", "route_class"}``.  This is pure: it
    never touches herdr, the ledger, or the file system.
    """
    if wake and cmd not in ("wake", "ask"):
        cmd = "wake"
    ck = caller.get("kind")
    tk = target.get("kind")
    target_trusted = tk in ("trusted_coordinator", "trusted_handler",
                            "trusted_inactive")
    caller_trusted = ck in ("trusted_coordinator", "trusted_handler")

    if target.get("trust_state") in ("unadopted", "stale", "invalid"):
        return _deny("E_TRUST_BINDING", "denied")

    if ck in ("trusted_coordinator", "trusted_handler"):
        if caller.get("binding") is not None and caller.get("binding") != "active":
            return _deny("E_TRUST_AUTHORITY", "denied")
        if caller.get("trust_state") in ("unadopted", "stale", "invalid"):
            return _deny("E_TRUST_AUTHORITY", "denied")

    if (target_trusted and target.get("binding") is not None
            and target.get("binding") != "active"):
        return _deny("E_TRUST_BINDING", "denied")

    if ck == "trusted_inactive" and (target_trusted or cmd in ("ask", "say")):
        return _deny("E_TRUST_AUTHORITY", "denied")

    if cmd in ("cancel", "abort", "stop", "clean", "status", "list",
               "name", "clear", "restore", "formation", "doctor"):
        return check_management_route(caller, target, cmd,
                                      as_human=as_human, is_tty=is_tty)

    if cmd == "release":
        if ck == "trusted_coordinator" and not target_trusted:
            if enhanced:
                return _allow("coord_to_untrusted_release")
            return _deny("E_CONTRACT_INVALID", "coord_to_untrusted")
        return _deny("E_ROUTE_DENIED", "denied")

    if cmd == "wake":
        if target_trusted or caller_trusted:
            return _deny("E_ROUTE_DENIED", "wake_denied")
        return _allow("untrusted_to_untrusted")

    if cmd == "say":
        return _decide_say(ck, tk, target_trusted, classification,
                           as_human, target, enhanced=enhanced)

    if cmd == "ask":
        decision = _decide_ask(ck, tk, target_trusted, classification, card,
                               as_human, wait, is_tty, enhanced=enhanced)
        if (wake and decision.get("allowed")
                and decision.get("route_class") == "trusted_to_trusted_free"):
            return _deny("E_ROUTE_DENIED", "denied")
        return decision

    if cmd in ("wait", "result", "done"):
        return _decide_read(ck, tk, target_trusted, cmd)

    return _deny("E_ROUTE_DENIED", "denied")


def _decide_say(ck, tk, target_trusted, classification, as_human, target,
                enhanced=False):
    if ck == "human":
        if not target_trusted:
            if classification == "sensitive":
                return _deny("E_ROUTE_DENIED", "denied")
            return _allow("human_to_untrusted")
        if tk == "trusted_coordinator" and classification == "ordinary":
            return _allow("human_to_trusted")
        return _deny("E_CALLER_UNKNOWN", "denied")
    if ck == "untrusted":
        if target_trusted:
            return _deny("E_ROUTE_DENIED", "denied")
        if classification == "sensitive":
            return _deny("E_ROUTE_DENIED", "denied")
        return _allow("untrusted_to_untrusted")
    if ck in ("trusted_coordinator", "trusted_handler"):
        if tk == "trusted_inactive":
            return _deny("E_TRUST_BINDING", "denied")
        if not target_trusted:
            return _deny("E_ROUTE_DENIED", "denied")
        if enhanced or classification == "sensitive":
            return _deny("E_ROUTE_DENIED", "denied")
        if classification is None or classification == "ordinary":
            return _allow("trusted_to_trusted_say")
        return _deny("E_ROUTE_DENIED", "denied")
    return _deny("E_ROUTE_DENIED", "denied")


def _decide_ask(ck, tk, target_trusted, classification, card, as_human,
                wait, is_tty, enhanced=False):
    if ck == "human":
        if not target_trusted:
            if classification == "sensitive" or card is not None:
                return _deny("E_ROUTE_DENIED", "denied")
            return _allow("human_to_untrusted")
        if classification is None:
            return _deny("E_CLASSIFICATION_REQUIRED", "denied")
        if classification == "ordinary":
            if tk == "trusted_coordinator":
                if wait:
                    return _deny("E_ROUTE_DENIED", "denied")
                return _allow("human_to_trusted_coord_ordinary")
            return _deny("E_CALLER_UNKNOWN", "denied")
        if classification == "sensitive":
            if not (as_human and wait and is_tty):
                return _deny("E_CALLER_UNKNOWN", "denied")
            if not enhanced:
                return _deny("E_CONTRACT_INVALID", "denied")
            return _allow("human_to_trusted")
        return _deny("E_ROUTE_DENIED", "denied")
    if ck == "untrusted":
        if target_trusted:
            return _deny("E_ROUTE_DENIED", "denied")
        if classification == "sensitive" or card is not None:
            return _deny("E_ROUTE_DENIED", "denied")
        return _allow("untrusted_to_untrusted")
    if ck in ("trusted_coordinator", "trusted_handler"):
        if tk == "trusted_inactive":
            return _deny("E_TRUST_BINDING", "denied")
        if target_trusted:
            if card is not None or classification == "sensitive":
                if classification != "sensitive":
                    return _deny("E_ROUTE_DENIED", "denied")
                if ck == "trusted_handler" and tk != "trusted_coordinator":
                    return _deny("E_ROUTE_DENIED", "denied")
                if not enhanced:
                    return _deny("E_CONTRACT_INVALID",
                                 "coord_to_trusted"
                                 if ck == "trusted_coordinator"
                                 else "trusted_to_coord")
                if ck == "trusted_coordinator":
                    if wait or card is None:
                        return _allow("coord_to_trusted")
                    return _deny("E_ROUTE_DENIED", "denied")
                if as_human:
                    return _deny("E_ROUTE_DENIED", "denied")
                return _allow("trusted_to_coord")
            if classification is None:
                if enhanced:
                    if ck == "trusted_coordinator":
                        return _deny("E_CLASSIFICATION_REQUIRED", "denied")
                    return _deny("E_ROUTE_DENIED", "denied")
                return _allow("trusted_to_trusted_free")
            if classification == "ordinary":
                if enhanced:
                    return _deny("E_ROUTE_DENIED", "denied")
                return _allow("trusted_to_trusted_free")
            return _deny("E_ROUTE_DENIED", "denied")
        if classification == "sensitive":
            return _deny("E_ROUTE_DENIED", "denied")
        if card is not None:
            if ck == "trusted_coordinator" and classification == "ordinary":
                if not enhanced:
                    return _deny("E_CONTRACT_INVALID", "coord_to_untrusted")
                return _allow("coord_to_untrusted_card")
            return _deny("E_ROUTE_DENIED", "denied")
        if classification is None or classification == "ordinary":
            if not enhanced:
                return _allow("trusted_to_untrusted_default")
            if ck == "trusted_coordinator":
                return _deny("E_CARD_REQUIRED", "coord_to_untrusted")
            return _deny("E_ROUTE_DENIED", "denied")
        return _deny("E_ROUTE_DENIED", "denied")
    return _deny("E_ROUTE_DENIED", "denied")


def _decide_read(ck, tk, target_trusted, cmd):
    if ck == "human":
        if target_trusted:
            return _deny("E_ROUTE_DENIED", "denied")
        return _allow("human_to_untrusted")
    if ck == "untrusted":
        if target_trusted:
            return _deny("E_ROUTE_DENIED", "denied")
        return _allow("untrusted_to_untrusted")
    if ck == "trusted_coordinator":
        if target_trusted:
            return _allow("coord_to_trusted")
        return _allow("coord_to_untrusted")
    if ck == "trusted_handler":
        if target_trusted and tk == "trusted_coordinator":
            return _allow("trusted_to_coord")
        return _deny("E_ROUTE_DENIED", "denied")
    return _deny("E_ROUTE_DENIED", "denied")


def check_management_route(caller, target, cmd, *, as_human=False,
                           is_tty=False, bound_coordinator=False):
    """Route management and observation commands (read-only helper)."""
    ck = caller.get("kind")
    tk = target.get("kind")
    target_trusted = tk in ("trusted_coordinator", "trusted_handler",
                            "trusted_inactive")
    if cmd in ("status", "list"):
        # Callers filter protected details; the route itself is not denied.
        return _allow("management_observe")
    if cmd in ("cancel", "abort", "stop", "clean"):
        if target_trusted:
            if ck == "trusted_coordinator":
                if bound_coordinator or caller.get("trusted"):
                    return _allow("coord_to_trusted")
                return _allow("coord_to_trusted")
            if ck == "human" and as_human and is_tty:
                return _allow("human_to_trusted")
            return _deny("E_ROUTE_DENIED", "denied")
        if ck == "trusted_handler":
            return _deny("E_ROUTE_DENIED", "denied")
        return _allow("untrusted_to_untrusted")
    if cmd in ("name", "clear", "restore", "formation", "doctor"):
        if target_trusted and ck == "untrusted":
            return _deny("E_ROUTE_DENIED", "denied")
        return _allow("management")
    return _deny("E_ROUTE_DENIED", "denied")


def check_route(caller, target, valid_roles=None, cmd="ask",
                classification=None, card=None, release=False, as_human=False,
                wait=False, is_tty=False, wake=False,
                caller_presence="online", target_presence="online", *,
                enhanced=False):
    """Convenience wrapper accepting labels (or None) and returning a decision."""
    if valid_roles is None:
        valid_roles = ()
    c = _route_actor(caller, valid_roles, caller_presence)
    t = _route_actor(target, valid_roles, target_presence)
    return decide_route(c, t, cmd, classification=classification, card=card,
                        release=release, as_human=as_human, wait=wait,
                        is_tty=is_tty, wake=wake, enhanced=enhanced)


_OSC_SEQ_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_CSI_SEQ_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_ESC_SEQ_RE = re.compile(r"\x1b[@-_]")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def sanitize_untrusted_reply(text):
    """Strip ANSI/C0-C1 controls except newline/tab and cap at 4000 chars."""
    if text is None:
        text = ""
    if not isinstance(text, str):
        text = str(text)
    text = _OSC_SEQ_RE.sub("", text)
    text = _CSI_SEQ_RE.sub("", text)
    text = _ESC_SEQ_RE.sub("", text)
    text = _CTRL_CHARS_RE.sub("", text)
    return text[:4000]


# ---------------------------------------------------------------------------
# 2. Human authorization gates
# ---------------------------------------------------------------------------

def authorize_trust_grant(machine, pane, name, role, instance=None, *,
                          action="grant", environ=None, stdin=None, stderr=None,
                          tty=None):
    """Run the three human anti-mistake gates for trust changes.

    ``action`` is ``"grant"`` for ``--trusted`` or ``"revoke"`` for
    ``--untrusted``.  Returns None when allowed, otherwise the fixed error
    code ``E_TRUST_AUTHORITY``.  There is no environment or flag bypass.
    """
    if action not in ("grant", "revoke"):
        return "E_TRUST_AUTHORITY"
    env = os.environ if environ is None else environ
    if env.get("HERDR_PANE_ID"):
        return "E_TRUST_AUTHORITY"
    inp = sys.stdin if stdin is None else stdin
    err = sys.stderr if stderr is None else stderr
    try:
        if not (inp.isatty() and err.isatty()):
            return "E_TRUST_AUTHORITY"
    except Exception:
        return "E_TRUST_AUTHORITY"
    close = False
    stream = tty
    if stream is None:
        try:
            raw = open("/dev/tty", "r+b", buffering=0)
        except OSError:
            return "E_TRUST_AUTHORITY"
        try:
            stream = io.TextIOWrapper(raw, encoding="utf-8")
            close = True
        except Exception:
            try:
                raw.close()
            except Exception:
                pass
            return "E_TRUST_AUTHORITY"
    try:
        if action == "revoke":
            expected = f"confirm untrusted {name}"
            title = "Revoke #trusted marker:"
        else:
            expected = f"confirm trusted {name}"
            title = "Grant #trusted marker:"
        prompt = (
            f"{title}\n"
            f"  machine: {machine or 'local'}\n"
            f"  pane: {pane}\n"
            f"  name: {name}\n"
            f"  role: {role}\n"
            f"  instance: {instance or '-'}\n"
            f"Type '{expected}' to continue: "
        )
        try:
            stream.write(prompt)
            stream.flush()
            line = stream.readline()
        except Exception:
            return "E_TRUST_AUTHORITY"
        if not isinstance(line, str) or line.strip() != expected:
            return "E_TRUST_AUTHORITY"
        return None
    finally:
        if close:
            try:
                stream.close()
            except Exception:
                pass


def authorize_trust_revoke(machine, pane, name, role=None, instance=None,
                           **kw):
    """Run the human authorization gates for ``--untrusted``."""
    return authorize_trust_grant(machine, pane, name, role,
                                 instance=instance, action="revoke", **kw)


def _binding_value(binding, key, index):
    if isinstance(binding, dict):
        return binding.get(key)
    if isinstance(binding, (tuple, list)) and len(binding) > index:
        return binding[index]
    return None


def _endpoint_parts(endpoint):
    if isinstance(endpoint, dict):
        return endpoint.get("service_id"), endpoint.get("pane_id")
    if isinstance(endpoint, (tuple, list)) and len(endpoint) >= 2:
        return endpoint[0], endpoint[1]
    return None, None


def _service_token(value):
    if not isinstance(value, str):
        return None
    token = value.strip()
    if not token or token.lower() in ("unknown", "indistinguishable"):
        return None
    return token


def authorize_delegated_grant(caller_actor, caller_binding, target_endpoint,
                              valid_roles):
    """Authorize a managed trusted caller to grant ``#trusted``.

    ``caller_actor`` is the parsed caller label plus its live agent status;
    ``caller_binding`` carries the process-tree anchor and endpoint identity;
    ``target_endpoint`` identifies the target service/session and pane.
    Returns ``(None, "agent:<name>")`` on success, otherwise
    ``("E_TRUST_AUTHORITY", None)``.
    """
    failure = ("E_TRUST_AUTHORITY", None)
    if not isinstance(caller_actor, dict):
        return failure
    name = caller_actor.get("name")
    role = caller_actor.get("role")
    status = caller_actor.get("status", caller_actor.get("agent_status"))
    if (caller_actor.get("trusted") is not True
            or caller_actor.get("trust_state") != "active"
            or caller_actor.get("trust_marker") != "trusted"
            or not isinstance(name, str) or not name.strip()
            or valid_roles is None or role not in set(valid_roles)
            or not isinstance(status, str)
            or status not in ACTIVE_AGENT_STATUSES):
        return failure

    agent_pid = _binding_value(caller_binding, "agent_pid", 0)
    agent_start = _binding_value(caller_binding, "agent_start", 1)
    shell_pid = _binding_value(caller_binding, "shell_pid", 2)
    shell_start = _binding_value(caller_binding, "shell_start", 3)
    herdr_pid = _binding_value(caller_binding, "herdr_pid", 4)
    for pid in (agent_pid, shell_pid):
        if (not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0):
            return failure
    if (not isinstance(herdr_pid, int) or isinstance(herdr_pid, bool)
            or herdr_pid <= 1):
        return failure
    if len({agent_pid, shell_pid, herdr_pid}) != 3:
        return failure
    for start in (agent_start, shell_start):
        valid = ((isinstance(start, str) and bool(start.strip()))
                 or (isinstance(start, (int, float))
                     and not isinstance(start, bool)))
        if not valid:
            return failure
    if isinstance(caller_binding, dict):
        if (caller_binding.get("conflict_pane")
                or caller_binding.get("env_conflict")
                or caller_binding.get("conflict")):
            return failure

    caller_endpoint = None
    if isinstance(caller_binding, dict):
        caller_endpoint = (caller_binding.get("endpoint")
                           or caller_binding.get("caller_endpoint"))
    caller_service, caller_pane = _endpoint_parts(caller_endpoint)
    if isinstance(caller_binding, dict):
        if caller_service is None:
            caller_service = (caller_binding.get("service_id")
                              or caller_binding.get("service"))
        if caller_pane is None:
            caller_pane = (caller_binding.get("pane_id")
                           or caller_binding.get("caller_pane"))
    if isinstance(caller_actor, dict):
        if caller_service is None:
            caller_service = (caller_actor.get("service_id")
                              or caller_actor.get("service"))
        if caller_pane is None:
            caller_pane = caller_actor.get("pane_id")
    target_service, target_pane = _endpoint_parts(target_endpoint)
    if not isinstance(target_pane, str) or not target_pane.strip():
        return failure
    if (isinstance(caller_pane, str) and caller_pane
            and caller_pane == target_pane):
        caller_token = _service_token(caller_service)
        target_token = _service_token(target_service)
        if (caller_token is None or target_token is None
                or caller_token == target_token):
            return failure
    return None, f"agent:{name}"


def validate_human_invocation(action, as_human, wait, is_tty,
                              caller_label=None):
    """Validate ``--as-human --wait`` direct dispatch rules.

    Returns None when allowed or a fixed error code.  A managed ``hao-`` pane
    never gains human privilege; standalone ``wait --as-human`` is rejected.
    """
    if action == "wait" and as_human:
        return "E_ROUTE_DENIED"
    if not as_human:
        return None
    if caller_label and caller_label.startswith("hao-"):
        return "E_ROUTE_DENIED"
    if not wait or not is_tty:
        return "E_CALLER_UNKNOWN"
    return None


# ---------------------------------------------------------------------------
# 3. Egress configuration loading and validation
# ---------------------------------------------------------------------------

TOP_LEVEL_KEYS = frozenset({
    "schema_version", "revision", "contract_id", "expires_at",
    "allowed_recipients", "deny_terms", "high_side_inputs",
    "release_tickets", "slot_contract",
})
HIGH_SIDE_KEYS = frozenset({"allowed_intents", "allowed_ref_domains"})
SLOT_CONTRACT_KEYS = frozenset({
    "allow_templates", "allowed_scopes", "recipient_scopes",
    "allowed_paths", "allowed_root_causes", "no_raw_numbers",
    "allow_number_whitelist", "max_slot_chars", "max_card_chars",
    "max_releases_per_thread", "max_followups",
})
TICKET_REQUIRED_KEYS = frozenset({"id", "recipient", "group", "slot"})
TICKET_OPTIONAL_KEYS = frozenset({"body", "branches", "guide_for"})
SLOT_TEMPLATES = {
    "task": ("scope", "goal", "target_files", "constraints", "fixture"),
    "explain": ("scope", "symptom", "root_cause_class", "mechanism",
                "expected_fix"),
}

NAME_RE = re.compile(r"^[a-z]{4,6}$")
TICKET_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,23}$")
GROUP_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
SCOPE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
CONTRACT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
INTENT_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")
REF_DOMAIN_RE = re.compile(
    r"^[a-z][a-z0-9+.-]*://[A-Za-z0-9.-]+/(?:[A-Za-z0-9._-]+/)*$")
ISOFORMAT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
SAFE_FIELD_RE = re.compile(r"^[A-Za-z0-9_#.-]{1,64}$")
RELEASE_BODY_PROTOCOL_RE = re.compile(
    r"(?:\[TASK\b|\[ROLE\b|\[HAO_WAKE\]|HAO_DONE\b|TASK START|TASK END|"
    r"\[BOUNDARY\b|\[EGRESS CARD|<<<HAO-|HAO-B\b|HAO-E\b)")
RELEASE_BODY_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
RELEASE_BODY_ABS_PATH_RE = re.compile(
    r"(?:^|[\s\"'`(=])(?:/|[A-Za-z]:\\)[A-Za-z0-9_.-]")
RELEASE_BODY_FENCE_RE = re.compile(r"^(?:```|~~~)")
PUBLIC_GUIDE_HINT = (
    "For the public guide, reply with NEED_PUBLIC_GUIDE on its own line.")
PUBLIC_GUIDE_REQUEST = "NEED_PUBLIC_GUIDE"


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


def _parse_expires(text):
    if not isinstance(text, str) or not ISOFORMAT_RE.fullmatch(text):
        raise PolicyError("E_CONTRACT_INVALID", "expires_at", "format")
    try:
        return datetime.datetime.strptime(
            text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        raise PolicyError("E_CONTRACT_INVALID", "expires_at", "format")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _require_str_list(value, field, *, allow_empty=False, max_items=256):
    if not isinstance(value, list) or (not allow_empty and not value):
        raise PolicyError("E_CONTRACT_INVALID", field, "list_required")
    if len(value) > max_items:
        raise PolicyError("E_CONTRACT_INVALID", field, "too_many")
    out = []
    seen = set()
    for item in value:
        if not isinstance(item, str) or not item:
            raise PolicyError("E_CONTRACT_INVALID", field, "bad_item")
        if item in seen:
            raise PolicyError("E_CONTRACT_INVALID", field, "duplicate")
        seen.add(item)
        out.append(item)
    return out


def _validate_rel_path(path, field="allowed_paths"):
    if (not isinstance(path, str) or not path or path.startswith("/")
            or "\\" in path or "\x00" in path or re.match(r"^[A-Za-z]:", path)):
        raise PolicyError("E_CONTRACT_INVALID", field, "path")
    parts = path.split("/")
    if any(p == ".." for p in parts) or "//" in path:
        raise PolicyError("E_CONTRACT_INVALID", field, "path")
    return path


def _validate_release_body(body):
    """Validate one pre-approved card body template."""
    if not isinstance(body, str) or not body:
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_empty")
    try:
        raw = body.encode("ascii")
    except UnicodeEncodeError:
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_non_ascii")
    if len(raw) < 1 or len(raw) > 768:
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_size")
    lines = body.split("\n")
    if len(lines) < 1 or len(lines) > 8:
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_lines")
    if body != body.strip(" ") or any(
            line.startswith(" ") or line.endswith(" ") or "\r" in line
            or "\t" in line for line in lines):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_padding")
    for ch in body:
        code = ord(ch)
        if ch == "\n":
            continue
        if code < 0x20 or code > 0x7E:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "body_charset")
    for line in lines:
        if RELEASE_BODY_FENCE_RE.match(line):
            raise PolicyError("E_RELEASE_POLICY", "tickets", "body_fence")
    if RELEASE_BODY_PROTOCOL_RE.search(body):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_protocol")
    if RELEASE_BODY_URL_RE.search(body):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_url")
    if RELEASE_BODY_ABS_PATH_RE.search(body):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "body_abs_path")
    return body


def _validate_ticket(ticket, allowed_recipients, deny_terms):
    if not isinstance(ticket, dict):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_type")
    keys = set(ticket)
    if not TICKET_REQUIRED_KEYS.issubset(keys):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_key")
    if not keys.issubset(TICKET_REQUIRED_KEYS | TICKET_OPTIONAL_KEYS):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_key")
    ticket_id = ticket.get("id")
    if not isinstance(ticket_id, str) or not TICKET_ID_RE.fullmatch(ticket_id):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_id")
    recipient = ticket.get("recipient")
    if recipient not in allowed_recipients:
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_recipient")
    group = ticket.get("group")
    if not isinstance(group, str) or not GROUP_RE.fullmatch(group):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_group")
    slot = ticket.get("slot")
    if not _is_int(slot) or slot < 1 or slot > 32:
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_slot")
    has_body = "body" in ticket
    has_branches = "branches" in ticket
    if has_body == has_branches:
        raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_content")
    bodies = []
    if has_body:
        bodies.append(_validate_release_body(ticket["body"]))
    else:
        branches = ticket["branches"]
        if not isinstance(branches, dict) or len(branches) != 2:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "ticket_branches")
        for name, body in branches.items():
            if not isinstance(name, str) or not TICKET_ID_RE.fullmatch(name):
                raise PolicyError("E_RELEASE_POLICY", "tickets", "branch_name")
            bodies.append(_validate_release_body(body))
        if len(set(bodies)) != 2:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "branch_duplicate")
    if "guide_for" in ticket:
        guide_for = ticket.get("guide_for")
        if not isinstance(guide_for, str) or not TICKET_ID_RE.fullmatch(guide_for):
            raise PolicyError("E_RELEASE_POLICY", "tickets", "guide_for")
    # Pre-approval card bodies are scanned at import and before sending.
    for body in bodies:
        if any(_payload_hits(body, deny_terms).values()):
            raise PolicyError("E_RELEASE_SCAN", "tickets", "body_scan")
    return ticket


def _validate_release_tickets(tickets, allowed_recipients, deny_terms,
                              allow_withdrawals=False):
    if not isinstance(tickets, list) or not (1 <= len(tickets) <= 32):
        raise PolicyError("E_CONTRACT_INVALID", "release_tickets", "count")
    validated = []
    ids = set()
    slots_by_recipient = {}
    branch_groups = {}
    by_id = {}
    for ticket in tickets:
        item = _validate_ticket(ticket, allowed_recipients, deny_terms)
        tid = item["id"]
        if tid in ids:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "duplicate_id")
        ids.add(tid)
        by_id[tid] = item
        recipient = item["recipient"]
        slot = item["slot"]
        slots = slots_by_recipient.setdefault(recipient, [])
        if slot in slots:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "duplicate_slot")
        slots.append(slot)
        if "branches" in item:
            group = item["group"]
            if group in branch_groups:
                raise PolicyError("E_RELEASE_POLICY", "tickets",
                                  "group_branch_limit")
            branch_groups[group] = tid
        validated.append(item)
    if not allow_withdrawals:
        for recipient, slots in slots_by_recipient.items():
            if sorted(slots) != list(range(1, len(slots) + 1)):
                raise PolicyError("E_RELEASE_POLICY", "tickets", "slot_gap")
    guide_targets = set()
    guided_originals = set()
    for item in validated:
        if "guide_for" not in item:
            continue
        target = by_id.get(item["guide_for"])
        if target is None:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "guide_target")
        if (target["recipient"] != item["recipient"]
                or target["group"] != item["group"]
                or "guide_for" in target
                or item["slot"] != target["slot"] + 1):
            raise PolicyError("E_RELEASE_POLICY", "tickets", "guide_target")
        if item["guide_for"] in guide_targets:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "guide_target")
        guide_targets.add(item["guide_for"])
        guided_originals.add(item["guide_for"])
    for tid in guided_originals:
        target = by_id[tid]
        bodies = ([target["body"]] if "body" in target
                  else list(target["branches"].values()))
        for body in bodies:
            _validate_release_body(body + "\n" + PUBLIC_GUIDE_HINT)
    return validated


def _validate_high_side_inputs(hsi):
    if not isinstance(hsi, dict) or set(hsi) != HIGH_SIDE_KEYS:
        raise PolicyError("E_CONTRACT_INVALID", "high_side_inputs", "keys")
    intents = _require_str_list(hsi.get("allowed_intents"),
                                "allowed_intents", allow_empty=False)
    for intent in intents:
        if not INTENT_RE.fullmatch(intent):
            raise PolicyError("E_CONTRACT_INVALID", "allowed_intents", "item")
    domains = _require_str_list(hsi.get("allowed_ref_domains"),
                                "allowed_ref_domains", allow_empty=False)
    for prefix in domains:
        if not REF_DOMAIN_RE.fullmatch(prefix):
            raise PolicyError("E_CONTRACT_INVALID", "allowed_ref_domains",
                              "item")
    if not intents or not domains:
        raise PolicyError("E_CONTRACT_INVALID", "high_side_inputs", "empty")
    return hsi


def _validate_slot_contract(sc, allowed_recipients):
    if not isinstance(sc, dict) or set(sc) != SLOT_CONTRACT_KEYS:
        raise PolicyError("E_CONTRACT_INVALID", "slot_contract", "keys")
    templates = _require_str_list(sc.get("allow_templates"),
                                  "allow_templates")
    if any(t not in SLOT_TEMPLATES for t in templates):
        raise PolicyError("E_CONTRACT_INVALID", "allow_templates", "item")
    scopes = _require_str_list(sc.get("allowed_scopes"), "allowed_scopes")
    for scope in scopes:
        if not SCOPE_RE.fullmatch(scope):
            raise PolicyError("E_CONTRACT_INVALID", "allowed_scopes", "item")
    paths = _require_str_list(sc.get("allowed_paths"), "allowed_paths")
    for path in paths:
        _validate_rel_path(path)
    root_causes = _require_str_list(sc.get("allowed_root_causes"),
                                    "allowed_root_causes")
    for cause in root_causes:
        if not SCOPE_RE.fullmatch(cause):
            raise PolicyError("E_CONTRACT_INVALID", "allowed_root_causes",
                              "item")
    if not isinstance(sc.get("no_raw_numbers"), bool):
        raise PolicyError("E_CONTRACT_INVALID", "no_raw_numbers", "type")
    whitelist = _require_str_list(sc.get("allow_number_whitelist"),
                                  "allow_number_whitelist", allow_empty=True)
    for num in whitelist:
        if not re.fullmatch(r"\d{1,10}", num):
            raise PolicyError("E_CONTRACT_INVALID", "allow_number_whitelist",
                              "item")
    for key in ("max_slot_chars", "max_card_chars",
                "max_releases_per_thread", "max_followups"):
        val = sc.get(key)
        if not _is_int(val):
            raise PolicyError("E_CONTRACT_INVALID", key, "type")
        if key == "max_followups":
            if val < 0:
                raise PolicyError("E_CONTRACT_INVALID", key, "range")
        elif val < 1:
            raise PolicyError("E_CONTRACT_INVALID", key, "range")
    rs = sc.get("recipient_scopes")
    if not isinstance(rs, dict) or not rs:
        raise PolicyError("E_CONTRACT_INVALID", "recipient_scopes", "required")
    for recipient, rscopes in rs.items():
        if recipient not in allowed_recipients:
            raise PolicyError("E_CONTRACT_INVALID", "recipient_scopes",
                              "recipient")
        vals = _require_str_list(rscopes, "recipient_scopes")
        if any(scope not in scopes for scope in vals):
            raise PolicyError("E_CONTRACT_INVALID", "recipient_scopes",
                              "scope")
    if sc["max_card_chars"] < sc["max_slot_chars"]:
        raise PolicyError("E_CONTRACT_INVALID", "max_card_chars", "range")
    return sc


def validate_egress_config(cfg, now=None, *, allow_withdrawals=False):
    """Validate one egress config object and return a frozen deep copy."""
    if not isinstance(cfg, dict) or set(cfg) != TOP_LEVEL_KEYS:
        raise PolicyError("E_CONTRACT_INVALID", None, "keys")
    out = copy.deepcopy(cfg)
    if not _is_int(out.get("schema_version")) or out["schema_version"] != 1:
        raise PolicyError("E_CONTRACT_INVALID", "schema_version", "version")
    if not _is_int(out.get("revision")) or out["revision"] < 1:
        raise PolicyError("E_CONTRACT_INVALID", "revision", "range")
    cid = out.get("contract_id")
    if not isinstance(cid, str) or not CONTRACT_ID_RE.fullmatch(cid):
        raise PolicyError("E_CONTRACT_INVALID", "contract_id", "format")
    expires = _parse_expires(out.get("expires_at"))
    check_now = _utcnow() if now is None else now
    if not isinstance(check_now, datetime.datetime):
        raise PolicyError("E_CONTRACT_INVALID", "expires_at", "now")
    if check_now.tzinfo is None:
        check_now = check_now.replace(tzinfo=datetime.timezone.utc)
    if expires <= check_now.astimezone(datetime.timezone.utc):
        raise PolicyError("E_CONTRACT_INVALID", "expires_at", "expired")
    recipients = _require_str_list(out.get("allowed_recipients"),
                                   "allowed_recipients")
    for name in recipients:
        if not NAME_RE.fullmatch(name):
            raise PolicyError("E_CONTRACT_INVALID", "allowed_recipients",
                              "name")
    deny_terms = out.get("deny_terms")
    if not isinstance(deny_terms, list):
        raise PolicyError("E_CONTRACT_INVALID", "deny_terms", "list")
    seen_terms = set()
    for term in deny_terms:
        if (not isinstance(term, str) or not term
                or any(ord(ch) < 0x20 for ch in term)
                or len(term) > 128):
            raise PolicyError("E_CONTRACT_INVALID", "deny_terms", "item")
        if term in seen_terms:
            raise PolicyError("E_CONTRACT_INVALID", "deny_terms", "duplicate")
        seen_terms.add(term)
    _validate_high_side_inputs(out.get("high_side_inputs"))
    tickets = _validate_release_tickets(out.get("release_tickets"),
                                        set(recipients), deny_terms,
                                        allow_withdrawals=allow_withdrawals)
    sc = _validate_slot_contract(out.get("slot_contract"), set(recipients))
    ticket_groups = {t["group"] for t in tickets}
    if ticket_groups & set(sc["allowed_scopes"]):
        raise PolicyError("E_CONTRACT_INVALID", "slot_contract",
                          "scope_group_overlap")
    return out


def validate_egress_revision(prev, new):
    """Validate an already-active snapshot revision (freeze rules)."""
    if not isinstance(prev, dict) or not isinstance(new, dict):
        raise PolicyError("E_CONTRACT_INVALID", None, "revision")
    if (prev.get("schema_version") != new.get("schema_version")
            or prev.get("contract_id") != new.get("contract_id")):
        raise PolicyError("E_CONTRACT_INVALID", "contract_id", "changed")
    for key in TOP_LEVEL_KEYS - {"revision", "expires_at", "release_tickets"}:
        if prev.get(key) != new.get(key):
            raise PolicyError("E_CONTRACT_INVALID", key, "frozen")
    prev_exp = _parse_expires(prev.get("expires_at"))
    new_exp = _parse_expires(new.get("expires_at"))
    if new_exp > prev_exp:
        raise PolicyError("E_CONTRACT_INVALID", "expires_at", "extended")
    old_tickets = {t["id"]: t for t in prev.get("release_tickets", [])
                   if isinstance(t, dict) and "id" in t}
    new_tickets = {t["id"]: t for t in new.get("release_tickets", [])
                   if isinstance(t, dict) and "id" in t}
    if not set(new_tickets).issubset(set(old_tickets)):
        raise PolicyError("E_RELEASE_POLICY", "tickets", "added")
    for tid, ticket in new_tickets.items():
        if old_tickets.get(tid) != ticket:
            raise PolicyError("E_RELEASE_POLICY", "tickets", "modified")
    if not _is_int(new.get("revision")) or new["revision"] <= prev.get(
            "revision", 0):
        raise PolicyError("E_CONTRACT_INVALID", "revision", "not_advancing")
    return True


def _reject_duplicate_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise PolicyError("E_CONTRACT_INVALID", None, "duplicate_key")
        out[key] = value
    return out


def _reject_constant(value):
    raise PolicyError("E_CONTRACT_INVALID", None, "non_finite")


def default_audit_path(state_dir=None):
    """Return the session-temporary audit path (never under ~/.config)."""
    if state_dir:
        base = os.path.abspath(os.path.expanduser(state_dir))
    else:
        env = os.environ.get("HAO_STATE_DIR")
        if env:
            base = os.path.abspath(os.path.expanduser(env))
        else:
            uid = getattr(os, "getuid", lambda: "user")()
            base = os.path.join(tempfile.gettempdir(), f"hao-{uid}", "tasks")
    return os.path.join(base, "boundary-audit.jsonl")


def load_egress_config(path=None, *, now=None, prev=None,
                       allow_withdrawals=False):
    """Load and validate ``$HAO_EGRESS_CONFIG`` under strict permissions.

    The file must be a regular non-symlink file with mode 0600 inside a
    directory with mode 0700, contain strict UTF-8 JSON without duplicate
    keys, and not be expired.  When ``prev`` is supplied, the revision freeze
    rules are applied as well.  Returns a validated frozen copy.
    """
    if path is None:
        path = os.environ.get("HAO_EGRESS_CONFIG")
    if not path or not isinstance(path, str):
        raise PolicyError("E_CONTRACT_INVALID", None, "config_missing")
    try:
        st = os.lstat(path)
    except OSError:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_unreadable")
    if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
        raise PolicyError("E_CONTRACT_INVALID", None, "config_type")
    if stat.S_IMODE(st.st_mode) != 0o600:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_permissions")
    parent = os.path.dirname(os.path.abspath(path))
    try:
        pst = os.lstat(parent)
    except OSError:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_parent")
    if not stat.S_ISDIR(pst.st_mode):
        raise PolicyError("E_CONTRACT_INVALID", None, "config_parent")
    if stat.S_IMODE(pst.st_mode) != 0o700:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_dir_mode")
    if st.st_size > 1024 * 1024:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_size")
    try:
        with open(path, "rb") as fh:
            raw = fh.read(1024 * 1024 + 1)
    except OSError:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_unreadable")
    if len(raw) > 1024 * 1024:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_size")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_utf8")
    try:
        data = json.loads(text, object_pairs_hook=_reject_duplicate_pairs,
                          parse_constant=_reject_constant)
    except PolicyError:
        raise
    except Exception:
        raise PolicyError("E_CONTRACT_INVALID", None, "config_json")
    validated = validate_egress_config(
        data, now=now, allow_withdrawals=allow_withdrawals)
    if prev is not None:
        validate_egress_revision(prev, validated)
    return validated


def validate_high_side_inputs(config, intent=None, ref=None):
    """Validate high-side sensitive dispatch inputs against the whitelist."""
    if not isinstance(config, dict):
        raise PolicyError("E_CONTRACT_INVALID", "high_side_inputs", "missing")
    hsi = config.get("high_side_inputs")
    if not isinstance(hsi, dict):
        raise PolicyError("E_CONTRACT_INVALID", "high_side_inputs", "missing")
    intents = hsi.get("allowed_intents")
    domains = hsi.get("allowed_ref_domains")
    if not isinstance(intents, list) or not intents or not isinstance(
            domains, list) or not domains:
        raise PolicyError("E_CONTRACT_INVALID", "high_side_inputs", "empty")
    if not isinstance(intent, str) or not intent or intent not in intents:
        raise PolicyError("E_CONTRACT_SCOPE", "intent", "not_allowed")
    if not isinstance(ref, str) or not ref:
        raise PolicyError("E_CONTRACT_SCOPE", "ref", "required")
    if (os.path.isabs(ref) or ref.startswith("~")
            or re.match(r"^[A-Za-z]:[\\/]", ref)
            or any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in ref)):
        raise PolicyError("E_CONTRACT_SCOPE", "ref", "format")
    if not any(ref.startswith(prefix) for prefix in domains
               if isinstance(prefix, str) and prefix):
        raise PolicyError("E_CONTRACT_SCOPE", "ref", "domain")
    authority = ref.split("://", 1)[1] if "://" in ref else ref
    authority = authority.split("/", 1)[0]
    if "@" in ref or ":" in authority:
        raise PolicyError("E_SECRET_REF_ONLY", "ref", "embedded_credential")
    if tier1_hits(ref):
        raise PolicyError("E_SECRET_REF_ONLY", "ref", "embedded_secret")
    return {"intent": intent, "ref": ref}


# ---------------------------------------------------------------------------
# 4/5. Scanners, shared final payload check, cards, frames
# ---------------------------------------------------------------------------

def _scan_view(text):
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in normalized
                   if unicodedata.category(ch) not in ("Cf", "Cs"))


TIER1_PATTERNS = (
    ("private_key",
     re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----",
                re.IGNORECASE)),
    ("api_key_sk",
     re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}", re.IGNORECASE)),
    ("token_ghp",
     re.compile(r"(?<![A-Za-z0-9])ghp_[A-Za-z0-9]{36}(?![A-Za-z0-9])",
                re.IGNORECASE)),
    ("token_gho",
     re.compile(r"(?<![A-Za-z0-9])gho_[A-Za-z0-9]{36}(?![A-Za-z0-9])",
                re.IGNORECASE)),
    ("token_pat",
     re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{20,}",
                re.IGNORECASE)),
    ("aws_key",
     re.compile(r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![0-9A-Z])")),
    ("slack_token",
     re.compile(r"(?<![A-Za-z0-9])xox[baprs]-[A-Za-z0-9-]{10,}",
                re.IGNORECASE)),
    ("google_key",
     re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_-]{35}", re.IGNORECASE)),
    ("jwt",
     re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\."
                r"[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("credential_url",
     re.compile(r"[a-z][a-z0-9+.-]*://[^\s/@:]+:[^\s/@]+@",
                re.IGNORECASE)),
    ("credential_assignment",
     re.compile(r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key|"
                r"apikey|access[_-]?token|access[_-]?key|private[_-]?key)"
                r"\s*[:=]\s*[\"']?[^\s\"']{8,}")),
)

TIER2_PATTERNS = (
    ("email",
     re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("phone_cn",
     re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("id_card_cn",
     re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])"
                r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")),
    ("long_base64",
     re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{40,}={0,2}"
                r"(?![A-Za-z0-9+/])")),
)


def tier1_hits(text):
    """Return matched Tier-1 rule names (never matched fragments)."""
    view = _scan_view(text)
    hits = []
    for name, pattern in TIER1_PATTERNS:
        if pattern.search(view):
            hits.append(name)
    return hits


def scan_root_secrets(text):
    """Boolean Tier-1 root-secret detector."""
    return bool(tier1_hits(text))


def tier2_hits(text):
    """Return matched Tier-2 rule names (never matched fragments)."""
    view = _scan_view(text)
    hits = []
    for name, pattern in TIER2_PATTERNS:
        if pattern.search(view):
            hits.append(name)
    return hits


def _deny_views(text):
    normalized = unicodedata.normalize("NFKC", text or "")
    stripped = "".join(ch for ch in normalized
                       if unicodedata.category(ch) not in ("Cf", "Cs"))
    folded = stripped.lower()
    compact = "".join(ch for ch in folded if ch not in " \t\r\n-_.")
    return folded, compact


def deny_term_hits(text, deny_terms):
    """Return 1-based deny-term indices that match normalized views."""
    if not deny_terms:
        return []
    folded, compact = _deny_views(text)
    hits = []
    for index, term in enumerate(deny_terms, 1):
        if not isinstance(term, str) or not term:
            continue
        t_folded, t_compact = _deny_views(term)
        if not t_folded:
            continue
        if t_folded in folded or (t_compact and t_compact in compact):
            hits.append(index)
    return hits


def _payload_hits(text, deny_terms):
    """Return a content-free hit summary for the final payload check."""
    return {
        "root_secret": tier1_hits(text),
        "pii": tier2_hits(text),
        "deny_terms": deny_term_hits(text, deny_terms or []),
    }


def _raise_payload_error(hits, *, context="card", field=None):
    if not any(hits.values()):
        return
    if context == "release":
        raise PolicyError("E_RELEASE_SCAN", field or "card", "payload_scan")
    if hits["root_secret"]:
        raise PolicyError("E_SECRET_REF_ONLY", field or "card", "secret_hit")
    if hits["deny_terms"]:
        raise PolicyError("E_CONTRACT_DENY_TERM", field or "card",
                          f"deny_term#{hits['deny_terms'][0]}")
    if hits["pii"]:
        raise PolicyError("E_OUTPUT_LEAK", field or "card", "pii_hit")


def scan_final_payload(text, deny_terms):
    """Return content-free hit categories for a final payload."""
    return _payload_hits(text, deny_terms)


def check_final_egress_payload(text, deny_terms, *, context="card",
                               field=None):
    """Shared final egress payload guard (secrets, PII, deny terms).

    Raises PolicyError on any hit with a fixed error code and zero raw echo.
    ``context="release"`` maps every hit to ``E_RELEASE_SCAN``; the default
    card context maps secrets, deny terms, and PII to their fixed codes.
    """
    hits = _payload_hits(text, deny_terms)
    _raise_payload_error(hits, context=context, field=field)
    return True


def check_final_egress_root_secrets(text, *, context="card", field=None):
    """Root-secret-only guard for the fixed prompt wrapper.

    The wrapper and random task association number are never payload-scanned
    for PII or deny terms, but Tier-1 root secrets remain zero-skip.
    """
    if not tier1_hits(text):
        return True
    if context == "release":
        raise PolicyError("E_RELEASE_SCAN", field or "card", "payload_scan")
    raise PolicyError("E_SECRET_REF_ONLY", field or "card", "secret_hit")


# --- release cards ---------------------------------------------------------

def _find_ticket(config, ticket_id):
    tickets = config.get("release_tickets") if isinstance(config, dict) else None
    if not isinstance(tickets, list):
        raise PolicyError("E_CONTRACT_INVALID", "release_tickets", "missing")
    for ticket in tickets:
        if isinstance(ticket, dict) and ticket.get("id") == ticket_id:
            if ticket.get("recipient") not in config.get(
                    "allowed_recipients", []):
                raise PolicyError("E_CONTRACT_SCOPE", "recipient",
                                  "not_allowed")
            return ticket
    raise PolicyError("E_RELEASE_POLICY", "ticket", "unknown_ticket")


def validate_release_choice(config, ticket_id, choice=None):
    """Resolve and validate one release ticket choice."""
    ticket = _find_ticket(config, ticket_id)
    if "body" in ticket:
        if choice not in (None, ""):
            raise PolicyError("E_RELEASE_CHOICE", "choice", "fixed_no_choice")
        return {"ticket": ticket, "choice": None, "body": ticket["body"]}
    branches = ticket.get("branches") or {}
    if not isinstance(choice, str) or choice not in branches:
        raise PolicyError("E_RELEASE_CHOICE", "choice", "unknown_choice")
    return {"ticket": ticket, "choice": choice, "body": branches[choice]}


def render_release_card(config, ticket_id, choice=None):
    """Return the verbatim pre-approved card payload for one release call."""
    resolved = validate_release_choice(config, ticket_id, choice)
    ticket = resolved["ticket"]
    body = resolved["body"]
    _validate_release_body(body)
    check_final_egress_payload(body, config.get("deny_terms", []),
                               context="release")
    return {
        "ticket_id": ticket["id"],
        "recipient": ticket["recipient"],
        "group": ticket["group"],
        "slot": ticket["slot"],
        "choice": resolved["choice"],
        "body": body,
        "card_text": body,
    }


# --- slot cards ------------------------------------------------------------

def _bad_chars(text):
    for ch in text:
        code = ord(ch)
        if code < 0x20 or code == 0x7F:
            return True
        if unicodedata.category(ch) in ("Cf", "Cs", "Zl", "Zp"):
            return True
        if ch in "\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d" \
                 "\u202e\u2060\u2061\u2062\u2063\u2064\u2066\u2067\u2068" \
                 "\u2069\ufeff":
            return True
    return False


_NUMBER_PATTERNS = (
    ("raw_number", re.compile(r"\d{3,}")),
    ("decimal", re.compile(r"\d+\.\d+")),
    ("percent", re.compile(r"\d+\s*%")),
    ("date", re.compile(r"\b\d{4}-\d{2}-\d{2}\b")),
    ("time", re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")),
    ("uuid", re.compile(
        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    ("long_hex", re.compile(r"\b[0-9a-fA-F]{12,}\b")),
    ("currency", re.compile(r"[$€£¥]\s*\d")),
)
_EMAIL_RE = TIER2_PATTERNS[0][1]
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_DOMAIN_RE = re.compile(
    r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|dev|internal|local|"
    r"corp|lan|intra|co|uk|cn)\b", re.IGNORECASE)
_ABS_PATH_RE = re.compile(r"(?:^|[\s\"'`(=])(?:/|[A-Za-z]:[\\/])[\w.-]")
_PATH_TOKEN_RE = re.compile(
    r"(?:^|[\s\"'`(=])((?:[A-Za-z0-9._-]+/)+[A-Za-z0-9._-]+)")
_WS_RE = re.compile(r"\s+")


def _mask_whitelist(text, whitelist):
    masked = text
    for num in sorted(whitelist or [], key=len, reverse=True):
        if not num:
            continue
        masked = re.sub(r"(?<!\d)" + re.escape(num) + r"(?!\d)", " ", masked)
    return masked


def _check_raw_values(field, value, contract):
    if contract.get("no_raw_numbers"):
        masked = _mask_whitelist(value, contract.get("allow_number_whitelist"))
        for rule, pattern in _NUMBER_PATTERNS:
            if pattern.search(masked):
                raise PolicyError("E_RAW_VALUE_DENIED", field, rule)
    if _URL_RE.search(value):
        raise PolicyError("E_RAW_VALUE_DENIED", field, "url")
    if _EMAIL_RE.search(value):
        raise PolicyError("E_RAW_VALUE_DENIED", field, "email")
    if _IPV4_RE.search(value):
        raise PolicyError("E_RAW_VALUE_DENIED", field, "ip")
    if re.search(r"\[[0-9A-Fa-f:]{2,}\]", value):
        raise PolicyError("E_RAW_VALUE_DENIED", field, "ipv6")
    if _DOMAIN_RE.search(value):
        raise PolicyError("E_RAW_VALUE_DENIED", field, "domain")
    if _ABS_PATH_RE.search(value):
        raise PolicyError("E_RAW_VALUE_DENIED", field, "path")
    if field != "target_files":
        for match in _PATH_TOKEN_RE.finditer(value):
            token = match.group(1)
            if not _path_allowed(posixpath.normpath(token),
                                 contract.get("allowed_paths", [])):
                raise PolicyError("E_RAW_VALUE_DENIED", field,
                                  "path_not_allowed")


def _path_allowed(path, allowed_paths):
    if path.startswith("/") or path == ".." or path.startswith("../"):
        return False
    for prefix in allowed_paths or []:
        if not isinstance(prefix, str) or not prefix:
            continue
        base = prefix.rstrip("/")
        if path == base or path.startswith(prefix if prefix.endswith("/")
                                           else prefix + "/"):
            return True
    return False


def _normalize_field_value(field, value, contract):
    if not isinstance(value, str):
        raise PolicyError("E_CARD_SCHEMA", field, "type")
    if _bad_chars(value):
        raise PolicyError("E_BAD_CHARS", field, "bad_char")
    normalized = unicodedata.normalize("NFKC", value)
    if _bad_chars(normalized):
        raise PolicyError("E_BAD_CHARS", field, "bad_char")
    text = normalized.strip()
    if not text:
        raise PolicyError("E_CARD_SCHEMA", field, "empty")
    if len(text) > contract["max_slot_chars"]:
        raise PolicyError("E_CARD_LIMIT", field, "slot_length")
    return text


def _split_sentences(text):
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text) if p.strip()]
    return parts or [text]


def _render_task_card(scope, values, contract_id, release_id, followups_left):
    header = (
        f"[EGRESS CARD | type=task | scope={scope} | release={release_id} | "
        f"contract={contract_id} | followups_left={followups_left}]"
    )
    lines = [
        header,
        "Work strictly from the sanitized card below; do not request raw "
        "records.",
        "",
        f"Goal: {values['goal']}",
        f"Target files: {', '.join(values['target_files'])}",
        "Constraints:",
    ]
    lines.extend(f"- {item}" for item in values["constraints"])
    lines.append(f"Synthetic fixture: {values['fixture']}")
    lines.append(
        "Ask one specific engineering question if a detail is missing "
        f"(remaining follow-up budget: {followups_left})."
    )
    return "\n".join(lines)


def _render_explain_card(scope, values, contract_id, release_id,
                         followups_left):
    header = (
        f"[EGRESS CARD | type=explain | scope={scope} | release={release_id} "
        f"| contract={contract_id} | followups_left={followups_left}]"
    )
    lines = [
        header,
        f"Symptom: {values['symptom']}",
        f"Root cause class: {values['root_cause_class']}",
        "Mechanism:",
    ]
    lines.extend(f"- {sentence}" for sentence in values["mechanism"])
    lines.append(f"Expected fix: {values['expected_fix']}")
    return "\n".join(lines)


def validate_slot_card(template, fields, target, config, *, releases_used=0,
                       followups_used=0, is_followup=False, release_id="rel-01",
                       followups_left=None):
    """Run the eight-layer slot card validation and canonical rerender.

    ``fields`` may be a mapping or a sequence of ``(key, value)`` pairs; the
    sequence form lets duplicate keys be detected.  Raw input text is
    discarded after validation: only the fixed English card template is
    returned in ``card_text``.
    """
    if not isinstance(config, dict):
        raise PolicyError("E_CONTRACT_INVALID", "slot_contract", "missing")
    contract = config.get("slot_contract")
    if not isinstance(contract, dict) or set(contract) != SLOT_CONTRACT_KEYS:
        raise PolicyError("E_CONTRACT_INVALID", "slot_contract", "missing")
    if not isinstance(template, str) or template not in SLOT_TEMPLATES:
        raise PolicyError("E_CARD_SCHEMA", "template", "unknown")
    if template not in contract.get("allow_templates", []):
        raise PolicyError("E_CARD_SCHEMA", "template", "not_allowed")
    if not isinstance(release_id, str) or not CONTRACT_ID_RE.fullmatch(
            release_id):
        raise PolicyError("E_CONTRACT_INVALID", "release_id", "format")
    contract_id = config.get("contract_id")
    if not isinstance(contract_id, str) or not CONTRACT_ID_RE.fullmatch(
            contract_id):
        raise PolicyError("E_CONTRACT_INVALID", "contract_id", "format")

    if isinstance(fields, dict):
        items = list(fields.items())
    elif isinstance(fields, (list, tuple)):
        items = []
        for pair in fields:
            try:
                key, value = pair
            except Exception:
                raise PolicyError("E_CARD_SCHEMA", "fields", "pair")
            items.append((key, value))
    else:
        raise PolicyError("E_CARD_SCHEMA", "fields", "type")
    raw = {}
    for key, value in items:
        if not isinstance(key, str):
            raise PolicyError("E_CARD_SCHEMA", "fields", "key_type")
        if key in raw:
            raise PolicyError("E_CARD_SCHEMA", key, "duplicate_key")
        raw[key] = value

    required = SLOT_TEMPLATES[template]
    for key in required:
        if key not in raw:
            raise PolicyError("E_CARD_SCHEMA", key, "missing_key")
    for key in raw:
        if key not in required:
            raise PolicyError("E_CARD_SCHEMA", key, "unknown_key")

    # Layer 1: recipient binding.
    allowed_recipients = config.get("allowed_recipients", [])
    if not isinstance(target, str) or target not in allowed_recipients:
        raise PolicyError("E_CONTRACT_SCOPE", "recipient", "not_allowed")
    if not isinstance(releases_used, int) or isinstance(releases_used, bool):
        raise PolicyError("E_CONTRACT_INVALID", "releases_used", "type")
    if not isinstance(followups_used, int) or isinstance(followups_used, bool):
        raise PolicyError("E_CONTRACT_INVALID", "followups_used", "type")
    if followups_left is None:
        followups_left = max(0, contract["max_followups"] - followups_used)

    # Layer 4 character/length normalization per field.
    values = {}
    for key in required:
        values[key] = _normalize_field_value(key, raw[key], contract)

    # Layer 3: scope, recipient-scope pair, enums, paths, fixture.
    scope = values["scope"]
    allowed_scopes = contract.get("allowed_scopes", [])
    if scope not in allowed_scopes:
        raise PolicyError("E_CONTRACT_SCOPE", "scope", "not_allowed")
    ticket_groups = {t.get("group") for t in config.get("release_tickets", [])
                     if isinstance(t, dict)}
    if scope in ticket_groups:
        raise PolicyError("E_CONTRACT_SCOPE", "scope", "group_conflict")
    recipient_scopes = contract.get("recipient_scopes", {}).get(target, [])
    if scope not in recipient_scopes:
        raise PolicyError("E_CONTRACT_SCOPE", "scope",
                          "recipient_scope_not_approved")
    if template == "task":
        raw_paths = values["target_files"].split(",")
        paths = []
        for raw_path in raw_paths:
            candidate = raw_path.strip()
            if not candidate:
                raise PolicyError("E_CONTRACT_SCOPE", "target_files",
                                  "path_empty")
            if ("\\" in candidate or candidate.startswith("/")
                    or candidate.startswith("~")
                    or re.match(r"^[A-Za-z]:", candidate)
                    or any(seg == ".." for seg in candidate.split("/"))):
                raise PolicyError("E_CONTRACT_SCOPE", "target_files",
                                  "path_invalid")
            norm = posixpath.normpath(candidate)
            if (norm == "." or norm.startswith("../") or norm.startswith("/")
                    or norm == ".."):
                raise PolicyError("E_CONTRACT_SCOPE", "target_files",
                                  "path_invalid")
            if not _path_allowed(norm, contract.get("allowed_paths", [])):
                raise PolicyError("E_CONTRACT_SCOPE", "target_files",
                                  "path_not_allowed")
            paths.append(norm)
        vals_for_check = dict(values)
        vals_for_check["target_files"] = ", ".join(paths)
        constraint_items = [p.strip() for p in
                            values["constraints"].split(";")]
        if any(not p for p in constraint_items):
            raise PolicyError("E_CARD_SCHEMA", "constraints", "empty_item")
        if len(constraint_items) > 3:
            raise PolicyError("E_CARD_LIMIT", "constraints", "max_items")
        if not values["fixture"].startswith("SYNTHETIC:"):
            raise PolicyError("E_CONTRACT_SCOPE", "fixture",
                              "synthetic_required")
        if len(values["fixture"]) <= len("SYNTHETIC:"):
            raise PolicyError("E_CARD_SCHEMA", "fixture", "empty")
        canonical = {
            "scope": values["scope"],
            "goal": values["goal"],
            "target_files": paths,
            "constraints": constraint_items,
            "fixture": values["fixture"],
        }
    else:
        if values["root_cause_class"] not in contract.get(
                "allowed_root_causes", []):
            raise PolicyError("E_CONTRACT_SCOPE", "root_cause_class",
                              "not_allowed")
        mechanism = _split_sentences(values["mechanism"])
        if len(mechanism) > 2:
            raise PolicyError("E_CARD_LIMIT", "mechanism", "max_sentences")
        vals_for_check = dict(values)
        vals_for_check["mechanism"] = " ".join(mechanism)
        canonical = {
            "scope": values["scope"],
            "symptom": values["symptom"],
            "root_cause_class": values["root_cause_class"],
            "mechanism": mechanism,
            "expected_fix": values["expected_fix"],
        }

    # Layer 5: raw real values and external locators.
    for key in required:
        _check_raw_values(key, vals_for_check[key], contract)

    # Layer 6: follow-up budget lock.
    if releases_used >= contract["max_releases_per_thread"]:
        raise PolicyError("E_BUDGET_EXHAUSTED", "budget", "releases")
    if (is_followup or followups_used > 0) and followups_used >= contract[
            "max_followups"]:
        raise PolicyError("E_BUDGET_EXHAUSTED", "budget", "followups")

    # Layer 7: canonical rerender from validated values only.
    if template == "task":
        card_text = _render_task_card(canonical["scope"], canonical,
                                      contract_id, release_id,
                                      followups_left)
    else:
        card_text = _render_explain_card(canonical["scope"], canonical,
                                         contract_id, release_id,
                                         followups_left)
    if len(card_text) > contract["max_card_chars"]:
        raise PolicyError("E_CARD_LIMIT", "card", "card_length")

    # Layer 8: final payload recheck on the rendered card (shared guard).
    deny_terms = config.get("deny_terms", [])
    hits = _payload_hits(card_text, deny_terms)
    attributed = None
    if any(hits.values()):
        for key in required:
            for render_val in (values[key], vals_for_check.get(key, "")):
                field_hits = _payload_hits(render_val, deny_terms)
                if any(field_hits.values()):
                    attributed = key
                    break
            if attributed:
                break
    check_final_egress_payload(card_text, deny_terms, context="card",
                               field=attributed)

    return {
        "template": template,
        "scope": scope,
        "fields": canonical,
        "contract_id": contract_id,
        "release_id": release_id,
        "followups_left": followups_left,
        "followups_used": followups_used,
        "card_text": card_text,
    }


def render_slot_card(template, fields, target, config, **kwargs):
    """Convenience wrapper returning only the canonical card text."""
    return validate_slot_card(template, fields, target, config,
                              **kwargs)["card_text"]


def is_public_guide_reply(text, token=None):
    """True only when the reply body is exactly the public-guide request.

    Trailing protocol lines (the completion sentinel) and trailing blank
    lines are removed before the exact single-line ASCII comparison.
    """
    if not isinstance(text, str):
        return False
    lines = text.splitlines()
    while lines:
        line = lines[-1]
        if not line.strip():
            lines.pop()
            continue
        m = re.match(r"^HAO_DONE hao-([0-9a-f]{16})$", line)
        if m:
            if token is not None:
                expected = token[4:] if (isinstance(token, str)
                                          and token.startswith("hao-")) else token
                if not isinstance(expected, str) or m.group(1) != expected:
                    return False
            lines.pop()
            continue
        break
    return lines == [PUBLIC_GUIDE_REQUEST]


# --- remote integrity plaintext frame --------------------------------------

FRAME_HEADER_RE = re.compile(
    r"^<<<HAO-B ([0-9a-f]{12}) ([1-9][0-9]{0,4}) ([1-9][0-9]{0,5}) "
    r"([0-9a-f]{8})>>>$")
FRAME_TAIL_RE = re.compile(r"^<<<HAO-E ([0-9a-f]{12})>>>$")
SENTINEL_FULL_RE = re.compile(r"^HAO_DONE hao-([0-9a-f]{16})$")
FRAME_MAX_BYTES = 16384
TUI_BOX_CHARS = "│┃║▕▎▏"
_TUI_BOX_RE = "[" + re.escape(TUI_BOX_CHARS) + "]"
_TUI_LEFT_RE = re.compile(r"^[ \t]*(?:" + _TUI_BOX_RE + r"[ \t]*)?")
_TUI_RIGHT_RE = re.compile(r"[ \t]*(?:" + _TUI_BOX_RE + r"[ \t]*)?$")
_TUI_PREFIX_RE = re.compile(r"^([ \t]*" + _TUI_BOX_RE + r"[ \t]*)")
_TUI_LEAD_WS_RE = re.compile(r"^[ \t]*")


def _strip_tui_border(line):
    """Strip at most one TUI box border on each side plus horizontal space."""
    s = _TUI_LEFT_RE.sub("", line, count=1)
    return _TUI_RIGHT_RE.sub("", s, count=1)


def _strip_right_tui_border(line):
    """Strip trailing whitespace, at most one TUI box char, then whitespace."""
    return _TUI_RIGHT_RE.sub("", line, count=1)


def _frame_gutter(header_line):
    """Return the frame gutter: a single left box border prefix if present,
    otherwise the header line's leading horizontal whitespace."""
    m = _TUI_PREFIX_RE.match(header_line)
    if m:
        return m.group(1)
    return _TUI_LEAD_WS_RE.match(header_line).group(0)


def _normalize_frame_line(line, gutter):
    """Normalize one frame line and enforce the shared left gutter.

    Order: strip trailing whitespace, remove at most one trailing TUI box
    character, strip trailing whitespace again, require and remove the
    header-derived gutter prefix.  Indentation after the gutter is kept.
    """
    s = _strip_right_tui_border(line)
    if s == gutter.rstrip(" \t"):
        return ""
    if not s.startswith(gutter):
        raise _frame_error("frame", "gutter_mismatch")
    return s[len(gutter):]


def _validate_frame_body(body_lines, expected_lines, expected_bytes,
                         expected_crc):
    if not body_lines:
        raise _frame_error("frame", "empty_body")
    body = "\n".join(body_lines)
    if not body or body.endswith("\n"):
        raise _frame_error("frame", "trailing_lf")
    try:
        body_bytes = body.encode("utf-8")
    except UnicodeEncodeError:
        raise _frame_error("frame", "utf8")
    if len(body_bytes) < 1 or len(body_bytes) > FRAME_MAX_BYTES:
        raise _frame_error("frame", "bytes_range")
    if len(body_lines) != expected_lines:
        raise _frame_error("frame", "lines_mismatch")
    if len(body_bytes) != expected_bytes:
        raise _frame_error("frame", "bytes_mismatch")
    actual_crc = f"{zlib.crc32(body_bytes) & 0xFFFFFFFF:08x}"
    if actual_crc != expected_crc:
        raise _frame_error("frame", "crc_mismatch")
    return body


def frame_digest(text):
    """Compute the sender-side frame digest tuple for LF-normalized text."""
    body = text if isinstance(text, str) else ""
    raw = body.encode("utf-8")
    lines = body.count("\n") + 1 if body else 0
    crc = f"{zlib.crc32(raw) & 0xFFFFFFFF:08x}"
    return {"lines": lines, "bytes": len(raw), "crc32hex8": crc}


def _frame_error(field=None, rule_id=None):
    return PolicyError("E_REMOTE_FRAME", field, rule_id)


def extract_remote_frame(text, sid12, *, token=None, require_echo=True):
    """Extract and verify one remote integrity plaintext frame.

    The text must contain the non-sensitive task echo boundary
    ``[TASK <sid12>]`` ... ``--- TASK END ---`` when ``require_echo`` is true,
    followed by exactly one header/body/tail frame and the complete sentinel.
    Any malformed, truncated, ambiguous, or altered frame raises
    ``PolicyError(E_REMOTE_FRAME)`` with zero body output.  A Tier-1 root
    secret in the verified body raises ``E_OUTPUT_LEAK``.
    """
    if not isinstance(text, str) or not isinstance(sid12, str) or not re.fullmatch(
            r"[0-9a-f]{12}", sid12):
        raise _frame_error("frame", "bad_input")
    lines = text.split("\n")
    if require_echo:
        start = None
        for i, line in enumerate(lines):
            if _strip_tui_border(line) == f"[TASK {sid12}]":
                start = i
                break
        if start is None:
            raise _frame_error("echo", "missing_start")
        end = None
        for i in range(start + 1, len(lines)):
            if _strip_tui_border(lines[i]) == "--- TASK END ---":
                end = i
        if end is None:
            raise _frame_error("echo", "missing_end")
        region = lines[end + 1:]
    else:
        region = lines
    if any("\r" in line for line in region):
        raise _frame_error("frame", "bad_newline")
    if any(">>>>" in line for line in region):
        raise _frame_error("frame", "bad_marker")
    protocol_region = [_strip_tui_border(line) for line in region]
    header_matches = []
    for i, line in enumerate(protocol_region):
        m = FRAME_HEADER_RE.fullmatch(line)
        if m:
            header_matches.append((i, m))
    if len(header_matches) == 0:
        raise _frame_error("frame", "missing_header")
    if len(header_matches) > 1:
        raise _frame_error("frame", "multi_frame")
    h_idx, hm = header_matches[0]
    gutter = _frame_gutter(region[h_idx])
    header_line = _normalize_frame_line(region[h_idx], gutter)
    hm = FRAME_HEADER_RE.fullmatch(header_line)
    if not hm:
        raise _frame_error("frame", "missing_header")
    if hm.group(1) != sid12:
        raise _frame_error("frame", "sid_mismatch")
    expected_lines = int(hm.group(2))
    expected_bytes = int(hm.group(3))
    expected_crc = hm.group(4)
    if not (1 <= expected_bytes <= FRAME_MAX_BYTES):
        raise _frame_error("frame", "bytes_range")
    if not (1 <= expected_lines <= expected_bytes):
        raise _frame_error("frame", "lines_range")
    tail_matches = []
    for i, line in enumerate(protocol_region):
        m = FRAME_TAIL_RE.fullmatch(line)
        if m:
            tail_matches.append((i, m))
    if len(tail_matches) == 0:
        raise _frame_error("frame", "missing_tail")
    if len(tail_matches) > 1:
        raise _frame_error("frame", "multi_frame")
    t_idx, tm = tail_matches[0]
    if t_idx <= h_idx:
        raise _frame_error("frame", "tail_mismatch")
    tail_line = _normalize_frame_line(region[t_idx], gutter)
    tm = FRAME_TAIL_RE.fullmatch(tail_line)
    if not tm or tm.group(1) != sid12:
        raise _frame_error("frame", "tail_mismatch")
    body_lines = [_normalize_frame_line(line, gutter)
                  for line in region[h_idx + 1:t_idx]]
    body = _validate_frame_body(
        body_lines, expected_lines, expected_bytes, expected_crc)
    sentinel_idx = t_idx + 1
    if sentinel_idx >= len(region):
        raise _frame_error("frame", "missing_sentinel")
    sentinel_line = _normalize_frame_line(region[sentinel_idx], gutter)
    sm = SENTINEL_FULL_RE.fullmatch(sentinel_line)
    if not sm:
        raise _frame_error("frame", "sentinel_mismatch")
    sent_hex = sm.group(1)
    if token is not None:
        expected_token = token[4:] if isinstance(token, str) and token.startswith(
            "hao-") else token
        if not isinstance(expected_token, str) or not re.fullmatch(
                r"[0-9a-f]{12,16}", expected_token):
            raise _frame_error("frame", "token_format")
        if len(expected_token) == 12:
            if sent_hex[:12] != expected_token:
                raise _frame_error("frame", "token_mismatch")
        elif sent_hex != expected_token:
            raise _frame_error("frame", "token_mismatch")
    elif sent_hex[:12] != sid12:
        raise _frame_error("frame", "token_mismatch")
    # Reject duplicate complete sentinels anywhere else in this region.
    for i, line in enumerate(protocol_region):
        if i == sentinel_idx:
            continue
        if SENTINEL_FULL_RE.fullmatch(line):
            raise _frame_error("frame", "multi_frame")
    if tier1_hits(body):
        raise PolicyError("E_OUTPUT_LEAK", "body", "secret_hit")
    return {
        "sid12": sid12,
        "lines": expected_lines,
        "bytes": expected_bytes,
        "crc32hex8": expected_crc,
        "sentinel": sentinel_line,
        "body": body,
    }


# ---------------------------------------------------------------------------
# 6. Session-temporary two-phase contentless audit
# ---------------------------------------------------------------------------

AUDIT_FIELDS = ("ts", "policy_version", "route_class", "action", "decision",
                "reason_code")
AUDIT_DECISIONS = frozenset({"intent", "allow", "deny", "sent", "failed",
                             "uncertain"})
_AUDIT_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:#/-]{1,128}$")


def _utc_stamp():
    return _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


class SessionAudit:
    """Append-only 0600 audit file in a 0700 session-temporary directory.

    Each record contains exactly six fields: ts, policy_version, route_class,
    action, decision, reason_code.  Content, lengths, hashes, tokens, and
    model names are rejected before writing.  Any write failure raises
    ``PolicyError(E_AUDIT_UNAVAILABLE)``.
    """

    def __init__(self, path=None, state_dir=None):
        self.path = path or default_audit_path(state_dir)

    def _validate(self, policy_version, route_class, action, decision,
                  reason_code):
        if decision not in AUDIT_DECISIONS:
            raise PolicyError("E_AUDIT_UNAVAILABLE", "audit", "decision")
        for name, value in (("policy_version", policy_version),
                            ("route_class", route_class),
                            ("action", action),
                            ("reason_code", reason_code)):
            if not isinstance(value, str) or not _AUDIT_TOKEN_RE.fullmatch(
                    value):
                raise PolicyError("E_AUDIT_UNAVAILABLE", "audit", name)
        return {
            "ts": _utc_stamp(),
            "policy_version": policy_version,
            "route_class": route_class,
            "action": action,
            "decision": decision,
            "reason_code": reason_code,
        }

    def _prepare_fd(self):
        parent = os.path.dirname(os.path.abspath(self.path))
        try:
            if not os.path.exists(parent):
                os.makedirs(parent, mode=0o700, exist_ok=True)
            pst = os.lstat(parent)
            if not stat.S_ISDIR(pst.st_mode):
                raise PolicyError("E_AUDIT_UNAVAILABLE", "audit",
                                  "parent_type")
            if stat.S_IMODE(pst.st_mode) != 0o700:
                raise PolicyError("E_AUDIT_UNAVAILABLE", "audit",
                                  "parent_mode")
            existed = os.path.lexists(self.path)
            if existed:
                fst = os.lstat(self.path)
                if not stat.S_ISREG(fst.st_mode) or stat.S_ISLNK(
                        fst.st_mode):
                    raise PolicyError("E_AUDIT_UNAVAILABLE", "audit",
                                      "file_type")
                if stat.S_IMODE(fst.st_mode) != 0o600:
                    raise PolicyError("E_AUDIT_UNAVAILABLE", "audit",
                                      "file_mode")
            flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(self.path, flags, 0o600)
            try:
                fst = os.fstat(fd)
                if not stat.S_ISREG(fst.st_mode):
                    raise PolicyError("E_AUDIT_UNAVAILABLE", "audit",
                                      "file_type")
                if stat.S_IMODE(fst.st_mode) != 0o600:
                    raise PolicyError("E_AUDIT_UNAVAILABLE", "audit",
                                      "file_mode")
            except Exception:
                os.close(fd)
                raise
            return fd
        except PolicyError:
            raise
        except Exception:
            raise PolicyError("E_AUDIT_UNAVAILABLE", "audit", "open")

    def _append(self, record):
        line = json.dumps(record, ensure_ascii=True,
                          separators=(",", ":")) + "\n"
        data = line.encode("ascii")
        fd = self._prepare_fd()
        try:
            prior_size = os.fstat(fd).st_size
            written = 0
            while written < len(data):
                written += os.write(fd, data[written:])
            os.fsync(fd)
        except Exception:
            try:
                os.ftruncate(fd, prior_size)
            except Exception:
                pass
            raise PolicyError("E_AUDIT_UNAVAILABLE", "audit", "write")
        finally:
            try:
                os.close(fd)
            except Exception:
                pass
        return record

    def record(self, decision, policy_version, route_class, action,
               reason_code="ok"):
        rec = self._validate(policy_version, route_class, action, decision,
                             reason_code)
        return self._append(rec)

    def write_intent(self, policy_version, route_class, action,
                     reason_code="ok"):
        return self.record("intent", policy_version, route_class, action,
                           reason_code)

    intent = write_intent

    def write_result(self, decision, policy_version, route_class, action,
                     reason_code="ok"):
        if decision not in ("sent", "failed", "uncertain"):
            raise PolicyError("E_AUDIT_UNAVAILABLE", "audit", "decision")
        return self.record(decision, policy_version, route_class, action,
                           reason_code)

    result = write_result
