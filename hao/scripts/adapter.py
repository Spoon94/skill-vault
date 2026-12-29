"""Pure adapter lifecycle helpers (stdlib only, no CLI or hao imports)."""
import math
import os
import re
import time

LEASE_KEYS = frozenset({
    "version", "run_id", "lease", "created_by_grant_id", "caller_pane",
    "caller_generation", "domain_id", "machine", "target_pane",
    "resource_type", "pane_id", "terminal_id", "foreground_pgid", "loop_pid",
    "remote_domain_id", "created_at", "last_used_at", "expires_at", "state",
})
RESOURCE_TYPES = ("adapter_pane", "loop_only")
LEASE_STATES = ("starting", "active", "closing", "unknown")
AUTHORIZE_ACTIONS = ("probe", "start", "release")
_HEX32 = re.compile(r"^[0-9a-f]{32}$")


def _unknown_process_info():
    return {"known": False, "foreground_pgid": None, "shell_pid": None,
            "foreground_pids": []}


def parse_process_info(proc_info_payload):
    """Extract loop/shell identity from a `pane process-info` response."""
    if not isinstance(proc_info_payload, dict):
        return _unknown_process_info()
    info = None
    if isinstance(proc_info_payload.get("result"), dict):
        info = proc_info_payload["result"].get("process_info")
    elif "process_info" in proc_info_payload:
        info = proc_info_payload.get("process_info")
    if not isinstance(info, dict) or not info:
        return _unknown_process_info()
    fg = info.get("foreground_process_group_id")
    shell = info.get("shell_pid")
    if fg is not None and (type(fg) is not int or fg <= 0):
        return _unknown_process_info()
    if shell is not None and (type(shell) is not int or shell <= 0):
        return _unknown_process_info()
    pids = []
    procs = info.get("foreground_processes")
    if procs is not None:
        if not isinstance(procs, list):
            return _unknown_process_info()
        for item in procs:
            if isinstance(item, dict):
                pid = item.get("pid")
                if type(pid) is not int or pid <= 0:
                    return _unknown_process_info()
                pids.append(pid)
            elif type(item) is int and item > 0:
                pids.append(item)
            else:
                return _unknown_process_info()
    if fg is None and shell is None and procs is None:
        return _unknown_process_info()
    return {"known": True, "foreground_pgid": fg, "shell_pid": shell,
            "foreground_pids": pids}


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def validate_lease(obj):
    """Validate the closed lease record shape and types."""
    if not isinstance(obj, dict) or set(obj) != LEASE_KEYS:
        return False
    if type(obj.get("version")) is not int or obj["version"] != 1:
        return False
    for key in ("run_id", "lease", "created_by_grant_id", "caller_pane",
                "machine", "target_pane", "pane_id", "terminal_id"):
        if not _nonempty_str(obj.get(key)):
            return False
    generation = obj.get("caller_generation")
    if not (_nonempty_str(generation)
            or (type(generation) is int and generation > 0)):
        return False
    for key in ("domain_id", "remote_domain_id"):
        value = obj.get(key)
        if not isinstance(value, str) or not _HEX32.fullmatch(value):
            return False
    if obj.get("resource_type") not in RESOURCE_TYPES:
        return False
    if obj.get("state") not in LEASE_STATES:
        return False
    for key in ("foreground_pgid", "loop_pid"):
        value = obj.get(key)
        if value is not None and (type(value) is not int or value <= 0):
            return False
    if obj.get("state") in ("active", "closing"):
        for key in ("foreground_pgid", "loop_pid"):
            if type(obj.get(key)) is not int or obj[key] <= 0:
                return False
        if obj.get("remote_domain_id") == "0" * 32:
            return False
    for key in ("created_at", "last_used_at", "expires_at"):
        if not _finite(obj.get(key)) or obj[key] < 0:
            return False
    return True


def authorize(action, run_id, grant, machine, pane, scope, expiry, now=None):
    """Check an approved plan scope tuple without I/O."""
    if action not in AUTHORIZE_ACTIONS:
        return False, "authorization_required"
    if isinstance(grant, dict):
        plan = grant
        plan_run = plan.get("run_id")
        plan_grant = plan.get("grant_id") or plan.get("grant")
        plan_scope = plan.get("scope")
        if not _nonempty_str(run_id) or not _nonempty_str(plan_run) \
                or run_id != plan_run:
            return False, "authorization_required"
        if not _nonempty_str(plan_grant):
            return False, "authorization_required"
        if scope is None:
            scope = plan_scope
        if expiry is None:
            expiry = plan.get("expires_at")
        if plan.get("machine") is not None and machine != plan.get("machine"):
            return False, "authorization_required"
        plan_pane = plan.get("target_pane") or plan.get("pane")
        if plan_pane is not None and pane != plan_pane:
            return False, "authorization_required"
    else:
        if not _nonempty_str(run_id) or not _nonempty_str(grant):
            return False, "authorization_required"
    if not _nonempty_str(machine) or not _nonempty_str(pane):
        return False, "authorization_required"
    if not isinstance(scope, (list, tuple, set)) or action not in scope:
        return False, "authorization_required"
    if not _finite(expiry):
        return False, "authorization_required"
    if now is None:
        now = time.time()
    if not _finite(now) or not (now < expiry):
        return False, "authorization_required"
    return True, "ok"


def _release_result(allowed, rc, reason, next_):
    return {"allowed": allowed, "rc": rc, "reason": reason, "next": next_}


def evaluate_release(lease, actor_pane, actor_grant_id, pane_meta, proc_info,
                     ping_result, local_pending, reviews_clear,
                     close_permitted, now=None):
    """Pure six-guard release decision in contract order."""
    if not validate_lease(lease):
        return _release_result(False, 6, "borrowed", "leave_untouched")
    if (lease.get("caller_pane") != actor_pane
            or lease.get("created_by_grant_id") != actor_grant_id):
        return _release_result(False, 11, "authorization_required",
                               "ask_admin")
    if close_permitted is not True:
        return _release_result(False, 11, "authorization_required",
                               "ask_admin")
    if lease.get("state") in ("starting", "closing", "unknown"):
        return _release_result(False, 8, "unknown", "recheck_lease")
    if now is not None and _finite(now) and lease.get("expires_at") < now \
            and lease.get("state") != "active":
        return _release_result(False, 8, "unknown", "recheck_lease")
    if not isinstance(pane_meta, dict):
        return _release_result(False, 11, "identity_changed",
                               "revalidate_route")
    expected_pane = lease.get("pane_id") or lease.get("target_pane")
    if (pane_meta.get("pane_id") != expected_pane
            or pane_meta.get("terminal_id") != lease.get("terminal_id")
            or pane_meta.get("label") not in ("", None)
            or pane_meta.get("agent") not in (None, "")
            or pane_meta.get("agent_session") not in (None, "")):
        return _release_result(False, 11, "identity_changed",
                               "revalidate_route")
    if ping_result is None:
        return _release_result(False, 8, "unknown", "recheck_lease")
    if isinstance(proc_info, dict) and (
            "foreground_pgid" in proc_info or "known" in proc_info):
        parsed = proc_info
    else:
        parsed = parse_process_info(proc_info)
    if not isinstance(parsed, dict) or not parsed.get("known"):
        return _release_result(False, 8, "unknown", "recheck_lease")
    if (lease.get("foreground_pgid") is not None
            and parsed.get("foreground_pgid") is not None
            and parsed.get("foreground_pgid") != lease.get("foreground_pgid")):
        return _release_result(False, 11, "identity_changed",
                               "revalidate_route")
    if (lease.get("loop_pid") is not None
            and isinstance(ping_result, dict)
            and ping_result.get("loop_pid") != lease.get("loop_pid")):
        return _release_result(False, 11, "identity_changed",
                               "revalidate_route")
    if (isinstance(ping_result, dict) and "domain_id" in ping_result
            and lease.get("remote_domain_id") is not None
            and ping_result.get("domain_id")
            != lease.get("remote_domain_id")):
        return _release_result(False, 11, "identity_changed",
                               "revalidate_route")
    loop_pid = lease.get("loop_pid")
    shell_pid = parsed.get("shell_pid")
    if (type(loop_pid) is not int or loop_pid <= 0
            or loop_pid == shell_pid):
        return _release_result(False, 8, "unknown", "recheck_lease")
    pids = parsed.get("foreground_pids") or []
    fg = parsed.get("foreground_pgid")
    if pids:
        if loop_pid not in pids:
            return _release_result(False, 11, "identity_changed",
                                   "revalidate_route")
    elif fg is None or fg != loop_pid:
        return _release_result(False, 8, "unknown", "recheck_lease")
    pending_count = (ping_result.get("pending_count")
                     if isinstance(ping_result, dict) else None)
    if pending_count != 0 or local_pending is True \
            or reviews_clear is False:
        return _release_result(False, 6, "busy", "reconcile_original")
    return _release_result(True, 0, "released", "none")
