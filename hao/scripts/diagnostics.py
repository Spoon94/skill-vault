"""Read-only ledger diagnostics helpers (no writes, locks, or cleanup)."""
import json
import math
import os
import time

DEFAULT_TTL_S = 86400


def _state_dir_ok(state_path):
    try:
        if not os.path.exists(state_path):
            return True
        if not os.path.isdir(state_path):
            return False
        return os.access(state_path, os.R_OK | os.W_OK | os.X_OK)
    except Exception:
        return False


def _controlled(ledger_mod, rec):
    checker = getattr(ledger_mod, "_is_controlled_rec", None)
    if callable(checker):
        try:
            return bool(checker(rec))
        except Exception:
            pass
    return rec.get("record_kind") in ("trusted_peer", "cross_tier_downlink")


def inspect_ledger_readonly(ledger_mod, state_path, is_running_fn,
                            ttl_s=DEFAULT_TTL_S, all_=False, now=None):
    """Summarize retained running records without creating or removing files."""
    result = {"ok": _state_dir_ok(state_path), "removed": 0, "kept": 0}
    if not result["ok"] or not os.path.exists(state_path):
        return result
    try:
        names = sorted(os.listdir(state_path))
    except Exception:
        result["ok"] = False
        return result
    if now is None:
        now = time.time()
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
        if _controlled(ledger_mod, rec):
            if rec.get("status") != "running":
                continue
            expires_at = rec.get("expires_at")
            expired = (not isinstance(expires_at, bool)
                       and isinstance(expires_at, (int, float))
                       and math.isfinite(expires_at)
                       and now >= expires_at)
            aged = now - rec.get("updated", 0) > ttl_s
            if not (expired and (all_ or aged)):
                kept += 1
            continue
        if rec.get("status") != "running":
            continue
        aged = now - rec.get("updated", 0) > ttl_s
        active = None
        if is_running_fn is not None and (aged or all_):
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
    result["kept"] = kept
    return result
