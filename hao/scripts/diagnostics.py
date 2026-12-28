"""Read-only ledger diagnostics helpers (no writes, locks, or cleanup)."""
import json
import math
import os
import sys
import time

DEFAULT_TTL_S = 86400


def state_dir_ok(state_path):
    if not isinstance(state_path, str) or not state_path:
        return False
    try:
        if not os.path.exists(state_path):
            return True
        if not os.path.isdir(state_path):
            return False
        return os.access(state_path, os.R_OK | os.W_OK | os.X_OK)
    except Exception:
        return False


_state_dir_ok = state_dir_ok


def resolve_state_dir_readonly():
    """Resolve the ledger state path without tempfile probes or mkdir."""
    override = os.environ.get("HAO_STATE_DIR")
    if isinstance(override, str) and override:
        if not os.path.isabs(override):
            return None
        return os.path.abspath(os.path.expanduser(override))
    if sys.platform.startswith("linux"):
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if isinstance(runtime, str) and runtime and os.path.isabs(runtime):
            return os.path.join(runtime, "hao", "tasks")
    tmp = os.environ.get("TMPDIR")
    if isinstance(tmp, str) and tmp and os.path.isabs(tmp):
        base = tmp
    else:
        base = "/tmp"
    uid = getattr(os, "getuid", lambda: "user")()
    return os.path.join(base, "hao-%s" % uid, "tasks")


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _aged(now, rec, ttl_s):
    updated = rec.get("updated")
    if not _finite(now) or not _finite(updated):
        return False
    try:
        return (now - updated) > ttl_s
    except (TypeError, ValueError, OverflowError, ArithmeticError):
        return False


def _expired(now, rec):
    expires_at = rec.get("expires_at")
    if not _finite(now) or not _finite(expires_at):
        return False
    try:
        return now >= expires_at
    except (TypeError, ValueError, OverflowError):
        return False


def _cancelled_ts(rec):
    raw = []
    for key in ("cancelled_at", "updated"):
        value = rec.get(key)
        if value:
            raw.append(value)
    if not raw:
        return 0
    if any(not _finite(value) for value in raw):
        return None
    try:
        return min(raw)
    except (TypeError, ValueError):
        return None


def _cancelled_old(now, rec):
    ts = _cancelled_ts(rec)
    if ts is None or not _finite(now):
        return False
    try:
        return (now - ts) > 3600
    except (TypeError, ValueError, OverflowError):
        return False


def _controlled(ledger_mod, rec):
    checker = getattr(ledger_mod, "_is_controlled_rec", None)
    if callable(checker):
        try:
            return bool(checker(rec))
        except Exception:
            pass
    return (rec.get("record_kind") in ("trusted_peer",
                                       "cross_tier_downlink")
            or rec.get("egress_kind") in ("card", "release", "sensitive")
            or rec.get("boundary_version") is not None
            or rec.get("protected") is True
            or rec.get("classification") == "sensitive")


def _protected_kept(rec, now, ttl_s, all_):
    status = rec.get("status")
    aged = _aged(now, rec, ttl_s)
    if status == "consumed":
        remove = (rec.get("review_claim") is None) and (all_ or aged)
    elif status == "cancelled":
        remove = all_ or aged or _cancelled_old(now, rec)
    elif status in ("running", "done") and _expired(now, rec):
        remove = all_ or aged
    else:
        remove = False
    return not remove


def inspect_ledger_readonly(ledger_mod, state_path, is_running_fn,
                            ttl_s=DEFAULT_TTL_S, all_=False, now=None):
    """Summarize retained running records without creating or removing files."""
    ok = state_dir_ok(state_path)
    result = {"ok": ok, "removed": 0, "kept": 0}
    if not ok or not os.path.exists(state_path):
        return result
    try:
        names = sorted(os.listdir(state_path))
    except Exception:
        result["ok"] = False
        return result
    if now is None:
        now = time.time()
    if not _finite(now):
        now = 0.0
    kept = 0
    for fn in names:
        if not fn.endswith(".json"):
            continue
        path = os.path.join(state_path, fn)
        try:
            with open(path, encoding="utf-8") as fh:
                rec = json.load(fh)
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        kind = rec.get("record_kind")
        if kind in ("trusted_peer", "cross_tier_downlink"):
            if _protected_kept(rec, now, ttl_s, all_):
                kept += 1
            continue
        if _controlled(ledger_mod, rec) and rec.get("status") != "consumed":
            kept += 1
            continue
        status = rec.get("status")
        if status == "running":
            aged = _aged(now, rec, ttl_s)
            active = None
            local_only = not rec.get("machine")
            if not local_only or is_running_fn is None:
                active = True
            elif aged or all_:
                try:
                    active = bool(is_running_fn(rec))
                except Exception:
                    active = True
            if all_:
                remove = active is False
            else:
                remove = aged and active is not True
            if not remove:
                kept += 1
            continue
        if status in ("done", "cancelled"):
            aged = _aged(now, rec, ttl_s)
            if status == "cancelled":
                if rec.get("interrupted") and not all_:
                    continue
                _ = aged or _cancelled_old(now, rec)
            continue
    result["kept"] = kept
    return result
