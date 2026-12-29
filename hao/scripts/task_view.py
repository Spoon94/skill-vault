"""Pure read-only task list projection and rendering helpers (stdlib only)."""
import re
import time
from typing import Any, Dict, Iterable, List

ROW_KEYS = (
    "shortid", "root_sid", "parent_sid", "round", "card_id",
    "root_card_id", "target", "machine", "role", "task_state",
    "review_state", "next_step", "next_hint", "created_at", "expires_at",
)
_ACTIVE = {
    "unknown": ("verify_original",
                "Delivery or confirmation is unknown; check or cancel the "
                "original task before retrying."),
    "awaiting_claim": ("claim_result",
                       "Run hao wait on the original task to claim the "
                       "delivered result."),
    "awaiting_review": (
        "review_result",
        "Review the claimed result and run hao review to accept, hold, or "
        "request rework."),
    "reworking": ("wait_rework",
                  "Wait for the active rework round to complete and claim "
                  "the result."),
    "running": ("wait_result",
                "Wait for the executor to finish and submit the result."),
}
REVIEW_STATES = ("pending_review", "accepted", "rework_requested")
_SID_RE = re.compile(r"^[0-9a-f]{12}$")


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return value == value and value not in (float("inf"), float("-inf"))


def _expires(rec, now):
    expires = rec.get("expires_at")
    if not _finite_number(expires):
        return False
    return now >= expires


def _sid(value):
    return value if isinstance(value, str) and _SID_RE.fullmatch(value) else None


def _review_for(sid, infos):
    info = infos.get(sid) if isinstance(infos, dict) else None
    if not isinstance(info, dict):
        return None, None
    rev = info.get("review")
    state = info.get("state")
    return (rev if isinstance(rev, dict) else None,
            state if isinstance(state, dict) else None)


def _has_active_child(sid, records, infos, now):
    for rec in records:
        if not isinstance(rec, dict):
            continue
        rid = _sid(rec.get("shortid") or rec.get("_shortid"))
        if rid is None or rid == sid:
            continue
        parent = _sid(rec.get("parent_sid"))
        root = _sid(rec.get("root_sid"))
        if sid not in (parent, root):
            continue
        status = rec.get("status")
        if status == "running":
            if rec.get("delivery") in ("pending", "registering", "unknown"):
                return True
            if rec.get("delivery_state") in (
                    "registration_unverified", "pending_verification",
                    "maybe_sent"):
                return True
            if not _expires(rec, now):
                return True
        if status == "done" and not _expires(rec, now):
            return True
        if status == "consumed":
            rev, _st = _review_for(rid, infos)
            if rev is not None and rev.get("review_state") == "pending_review":
                return True
    return False


def collect_task_rows(records, review_infos, now=None):
    """Collect active task rows (15-key whitelist) from validated data."""
    if now is None:
        now = time.time()
    if not _finite_number(now):
        now = 0.0
    recs = [r for r in (records or []) if isinstance(r, dict)]
    infos = review_infos if isinstance(review_infos, dict) else {}
    by_sid = {}
    for rec in recs:
        sid = _sid(rec.get("shortid") or rec.get("_shortid"))
        if sid is not None and sid not in by_sid:
            by_sid[sid] = rec
    rows = []
    seen = set()
    parent_sids_with_children = set()
    for rec in recs:
        pid = _sid(rec.get("parent_sid"))
        root = _sid(rec.get("root_sid"))
        if pid:
            parent_sids_with_children.add(pid)
        if root and root != _sid(rec.get("shortid") or rec.get("_shortid")):
            parent_sids_with_children.add(root)
    for sid, rec in by_sid.items():
        if sid in seen:
            continue
        status = rec.get("status")
        if status == "cancelled":
            continue
        rev, state = _review_for(sid, infos)
        state_review = (state or {}).get("review_state") if isinstance(
            state, dict) else None
        rec_review = (rev or {}).get("review_state") if isinstance(
            rev, dict) else state_review
        if rec_review is None:
            rec_review = rec.get("review_state")
        parent_sid = _sid(rec.get("parent_sid"))
        root_sid = _sid(rec.get("root_sid")) or parent_sid or sid
        if parent_sid is None and rec_review == "rework_requested":
            if sid in parent_sids_with_children:
                continue
            if _has_active_child(sid, recs, infos, now):
                continue
            if status in ("consumed", "running", "done"):
                task_state = "unknown"
            else:
                continue
        else:
            delivery = rec.get("delivery")
            delivery_state = rec.get("delivery_state")
            if status == "running" and (
                    delivery in ("pending", "registering", "unknown")
                    or delivery_state in (
                        "registration_unverified", "pending_verification",
                        "maybe_sent")):
                task_state = "unknown"
            elif _expires(rec, now):
                continue
            elif status == "done":
                task_state = "awaiting_claim"
            elif status == "consumed" and isinstance(rev, dict) \
                    and rev.get("review_state") == "pending_review":
                task_state = "awaiting_review"
            elif status == "running" and (
                    rec.get("round", 1) >= 2 or parent_sid is not None):
                task_state = "reworking"
            elif status == "running":
                task_state = "running"
            else:
                continue
        if task_state == "awaiting_review" and sid in parent_sids_with_children:
            # A parent pending review may still pair with active children;
            # keep the child chain represented, not the parent duplicate.
            if rec_review == "rework_requested":
                continue
        step, hint = _ACTIVE[task_state]
        round_val = rec.get("round", 1)
        if isinstance(round_val, bool) or not isinstance(round_val, int) \
                or round_val < 1:
            round_val = 1
        row = {
            "shortid": sid,
            "root_sid": root_sid,
            "parent_sid": parent_sid,
            "round": round_val,
            "card_id": rec.get("card_id") or (
                rev.get("card_id") if rev else None),
            "root_card_id": rec.get("root_card_id") or (
                rev.get("root_card_id") if rev else None) or rec.get("card_id"),
            "target": rec.get("target") or rec.get("target_pane"),
            "machine": rec.get("machine"),
            "role": rec.get("role"),
            "task_state": task_state,
            "review_state": rec_review,
            "next_step": step,
            "next_hint": hint,
            "created_at": rec.get("created_at", rec.get("created")),
            "expires_at": rec.get("expires_at"),
        }
        seen.add(sid)
        rows.append(row)
    rows.sort(key=lambda r: (
        -(r["created_at"] if _finite_number(r.get("created_at")) else 0),
        r["shortid"]))
    return rows


def render_task_list_json(rows):
    return {"ok": True, "read_only": True, "tasks": list(rows or [])}


def render_task_list_text(rows):
    rows = list(rows or [])
    if not rows:
        return "no active tasks\n"
    lines = []
    for row in rows:
        target = row.get("target") or ""
        machine = row.get("machine")
        if machine:
            target = f"{target}@{machine}"
        lines.append(
            f"{row.get('shortid')}  {row.get('task_state')}  "
            f"r{row.get('round')}  root={row.get('root_sid')}  "
            f"target={target}  next={row.get('next_step')}")
    return "\n".join(lines) + "\n"


def summarize_review_states(states):
    counts = {}
    if isinstance(states, dict):
        values = states.values()
    elif isinstance(states, (list, tuple, set)):
        values = states
    else:
        values = ()
    for state in values:
        if isinstance(state, str) and state in REVIEW_STATES:
            counts[state] = counts.get(state, 0) + 1
    return {k: v for k, v in counts.items() if v > 0}
