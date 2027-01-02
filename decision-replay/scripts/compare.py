#!/usr/bin/env python3
"""Read-only offline comparison for decision-replay review snapshots.

Usage: python3 -B scripts/compare.py OLD NEW

The command reads only the two explicitly named regular files, validates them
as strict UTF-8 JSON objects, and prints one JSON line describing objective
differences.  It never writes files, opens sockets, spawns subprocesses, reads
configuration, or executes input data.
"""
import datetime
import json
import math
import os
import re
import stat
import sys

MAX_BYTES = 4 * 1024 * 1024
SOURCES = ("comment", "review", "inline")
ANCHOR_PREFIX = {
    "comment": "issuecomment-",
    "review": "pullrequestreview-",
    "inline": "discussion_r",
}
HEX40_RE = re.compile(r"^[0-9a-f]{40}\Z")
TIME_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T"
                     r"[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
URL_RE = re.compile(
    r"^https://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)/"
    r"pull/([1-9][0-9]*)#([^\r\n]+)\Z")
EVENT_REQUIRED = frozenset(("source", "id", "url", "at", "body"))
EVENT_OPTIONAL = frozenset((
    "state", "author", "commit", "association", "path", "line", "verdict"))
EVENT_KEYS = EVENT_REQUIRED | EVENT_OPTIONAL
SNAPSHOT_REQUIRED = frozenset(("number", "head", "events"))
SNAPSHOT_KEYS = SNAPSHOT_REQUIRED | frozenset(("state", "merged", "head_at"))
COMPARE_FIELDS = (
    "association", "at", "author", "body", "commit", "line", "path",
    "state", "url",
)
PR_FIELDS = ("head", "head_at", "merged", "state")

HELP = """Usage:
  python3 -B scripts/compare.py OLD NEW
  python3 -B scripts/compare.py --help

Read two explicit regular files (each at most 4 MiB, final path component not a
symlink, opened non-blocking) as strict UTF-8 JSON objects. NEW must be a
snapshot with number, head, and events; OLD may be a snapshot or one bare
event. No network, writes, subprocesses, config probing, or following paths in
the input are used.

Output:
  stdout: one JSON line with keys scope, pr_fields, added, removed, changed,
          uncompared
  stderr: empty on success; one fixed category line on failure

Exit codes:
  0  no differences in the compared scope
  1  differences found
  2  error: usage, unreadable, too_large, invalid_format, cross_project,
     event_not_found

Example:
  python3 -B scripts/compare.py old.json new.json
"""


class CompareError(Exception):
    def __init__(self, category):
        super().__init__(category)
        self.category = category


class _PositiveInt(object):
    __slots__ = ("text",)

    def __init__(self, text):
        self.text = text

    def __eq__(self, other):
        return isinstance(other, _PositiveInt) and self.text == other.text

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.text)


def _parse_positive_int(text):
    if not isinstance(text, str) or re.fullmatch(r"[1-9][0-9]*", text) is None:
        raise CompareError("invalid_format")
    return _PositiveInt(text)


def _positive_int(value):
    return isinstance(value, _PositiveInt)


def _valid_head(value):
    return isinstance(value, str) and HEX40_RE.fullmatch(value) is not None


def _valid_time(value):
    if not isinstance(value, str) or TIME_RE.fullmatch(value) is None:
        return False
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _no_duplicate_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompareError("invalid_format")
        result[key] = value
    return result


def _bad_constant(_text):
    raise CompareError("invalid_format")


def _bounded_float(text):
    try:
        value = float(text)
    except ValueError:
        raise CompareError("invalid_format")
    if not math.isfinite(value):
        raise CompareError("invalid_format")
    return value


def _check_unicode(value):
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise CompareError("invalid_format")
        return
    if isinstance(value, list):
        for item in value:
            _check_unicode(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _check_unicode(key)
            _check_unicode(item)


def _read_bytes(path):
    no_follow = getattr(os, "O_NOFOLLOW", None)
    nonblock = getattr(os, "O_NONBLOCK", None)
    if not no_follow or not nonblock:
        raise CompareError("unreadable")
    flags = os.O_RDONLY | nonblock | no_follow
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError, TypeError):
        raise CompareError("unreadable")
    try:
        try:
            st = os.fstat(fd)
        except OSError:
            raise CompareError("unreadable")
        if not stat.S_ISREG(st.st_mode):
            raise CompareError("unreadable")
        if st.st_size > MAX_BYTES:
            raise CompareError("too_large")
        chunks = []
        remaining = MAX_BYTES + 1
        while remaining > 0:
            try:
                chunk = os.read(fd, min(65536, remaining))
            except OSError:
                raise CompareError("unreadable")
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > MAX_BYTES:
            raise CompareError("too_large")
        return data
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _load_json(path):
    data = _read_bytes(path)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise CompareError("invalid_format")
    try:
        value = json.loads(
            text,
            object_pairs_hook=_no_duplicate_pairs,
            parse_constant=_bad_constant,
            parse_float=_bounded_float,
            parse_int=_parse_positive_int,
        )
    except CompareError:
        raise
    except Exception:
        raise CompareError("invalid_format")
    _check_unicode(value)
    if not isinstance(value, dict):
        raise CompareError("invalid_format")
    return value


def _parse_url(url, source, eid):
    if not isinstance(url, str):
        raise CompareError("invalid_format")
    match = URL_RE.fullmatch(url)
    if match is None:
        raise CompareError("invalid_format")
    owner, repo, number_text, fragment = match.groups()
    if owner in (".", "..") or repo in (".", ".."):
        raise CompareError("invalid_format")
    if source not in ANCHOR_PREFIX:
        raise CompareError("invalid_format")
    if not isinstance(eid, _PositiveInt):
        raise CompareError("invalid_format")
    expected_fragment = ANCHOR_PREFIX[source] + eid.text
    if fragment != expected_fragment:
        raise CompareError("invalid_format")
    return owner, repo, _PositiveInt(number_text)


def _validate_event(obj):
    if not isinstance(obj, dict):
        raise CompareError("invalid_format")
    keys = set(obj)
    if not EVENT_REQUIRED <= keys or not keys <= EVENT_KEYS:
        raise CompareError("invalid_format")
    source = obj["source"]
    if not isinstance(source, str) or source not in SOURCES:
        raise CompareError("invalid_format")
    eid = obj["id"]
    if not _positive_int(eid):
        raise CompareError("invalid_format")
    target = _parse_url(obj["url"], source, eid)
    if not _valid_time(obj["at"]):
        raise CompareError("invalid_format")
    if not isinstance(obj["body"], str):
        raise CompareError("invalid_format")
    if "state" in obj and not isinstance(obj["state"], str):
        raise CompareError("invalid_format")
    if "author" in obj:
        author = obj["author"]
        if not isinstance(author, str) or not author:
            raise CompareError("invalid_format")
    for key in ("commit", "association", "path", "line"):
        if key not in obj:
            continue
        value = obj[key]
        if value is None:
            continue
        if key == "commit":
            if not _valid_head(value):
                raise CompareError("invalid_format")
        elif key == "line":
            if not _positive_int(value):
                raise CompareError("invalid_format")
        elif not isinstance(value, str) or not value:
            raise CompareError("invalid_format")
    if "verdict" in obj and not isinstance(obj["verdict"], str):
        raise CompareError("invalid_format")
    return obj, target


def _validate_snapshot(obj):
    if not isinstance(obj, dict):
        raise CompareError("invalid_format")
    keys = set(obj)
    if (not SNAPSHOT_REQUIRED <= keys
            or not keys <= SNAPSHOT_KEYS):
        raise CompareError("invalid_format")
    number = obj["number"]
    if not _positive_int(number):
        raise CompareError("invalid_format")
    if not _valid_head(obj["head"]):
        raise CompareError("invalid_format")
    events = obj["events"]
    if not isinstance(events, list) or not events:
        raise CompareError("invalid_format")
    if "state" in obj and obj["state"] not in ("open", "closed"):
        raise CompareError("invalid_format")
    if "merged" in obj and not isinstance(obj["merged"], bool):
        raise CompareError("invalid_format")
    if "head_at" in obj and not _valid_time(obj["head_at"]):
        raise CompareError("invalid_format")
    if obj.get("merged") is True and obj.get("state") == "open":
        raise CompareError("invalid_format")
    validated = []
    seen = set()
    target = None
    for raw in events:
        event, event_target = _validate_event(raw)
        if event_target[2] != number:
            raise CompareError("cross_project")
        key = (event["source"], event["id"])
        if key in seen:
            raise CompareError("invalid_format")
        seen.add(key)
        if target is None:
            target = event_target
        elif event_target != target:
            raise CompareError("cross_project")
        validated.append(event)
    return {
        "number": number,
        "head": obj["head"],
        "events": validated,
        "state": obj.get("state", _MISSING),
        "merged": obj.get("merged", _MISSING),
        "head_at": obj.get("head_at", _MISSING),
        "target": target,
    }


class _Missing(object):
    pass


_MISSING = _Missing()


def _parse_old(obj):
    keys = set(obj)
    if EVENT_REQUIRED <= keys and keys <= EVENT_KEYS:
        event, target = _validate_event(obj)
        return ("event", {"event": event, "target": target})
    if SNAPSHOT_REQUIRED <= keys and keys <= SNAPSHOT_KEYS:
        return ("snapshot", _validate_snapshot(obj))
    raise CompareError("invalid_format")


def _event_diff(old_event, new_event):
    fields = []
    for field in COMPARE_FIELDS:
        in_old = field in old_event
        in_new = field in new_event
        if in_old != in_new:
            fields.append(field)
        elif in_old and old_event[field] != new_event[field]:
            fields.append(field)
    return sorted(fields)


def _key_order(pair):
    eid = pair[1]
    return (pair[0], len(eid.text), eid.text)


def _event_key(event):
    return (event["source"], event["id"])


def _compare_full(old, new):
    old_map = {_event_key(ev): ev for ev in old["events"]}
    new_map = {_event_key(ev): ev for ev in new["events"]}
    added = [[source, eid] for source, eid in
             sorted(set(new_map) - set(old_map), key=_key_order)]
    removed = [[source, eid] for source, eid in
               sorted(set(old_map) - set(new_map), key=_key_order)]
    changed = []
    for key in sorted(set(old_map) & set(new_map), key=_key_order):
        fields = _event_diff(old_map[key], new_map[key])
        if fields:
            changed.append([key[0], key[1], fields])
    pr_fields = []
    for field in PR_FIELDS:
        old_value = old[field]
        new_value = new[field]
        if old_value is _MISSING and new_value is _MISSING:
            continue
        if old_value is _MISSING or new_value is _MISSING:
            pr_fields.append(field)
        elif old_value != new_value:
            pr_fields.append(field)
    pr_fields.sort()
    result = {
        "scope": "full",
        "pr_fields": pr_fields,
        "added": added,
        "removed": removed,
        "changed": changed,
        "uncompared": 0,
    }
    differs = bool(pr_fields or added or removed or changed)
    return result, differs


def _compare_event(old_event, new_snapshot):
    new_map = {_event_key(ev): ev for ev in new_snapshot["events"]}
    key = _event_key(old_event)
    match = new_map.get(key)
    if match is None:
        raise CompareError("event_not_found")
    fields = _event_diff(old_event, match)
    changed = [[key[0], key[1], fields]] if fields else []
    result = {
        "scope": "event",
        "pr_fields": [],
        "added": [],
        "removed": [],
        "changed": changed,
        "uncompared": len(new_snapshot["events"]) - 1,
    }
    return result, bool(changed)


def _render_json(value):
    if isinstance(value, _PositiveInt):
        return value.text
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if type(value) is int:
        return str(value)
    if isinstance(value, list):
        return "[" + ",".join(_render_json(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(
            json.dumps(str(key), ensure_ascii=True) + ":"
            + _render_json(item) for key, item in value.items()) + "}"
    raise CompareError("invalid_format")


def _run(argv):
    if argv in (["--help"], ["-h"]):
        sys.stdout.write(HELP)
        return 0
    if len(argv) != 2 or any(arg.startswith("-") for arg in argv):
        raise CompareError("usage")
    old_obj = _load_json(argv[0])
    new_obj = _load_json(argv[1])
    new = _validate_snapshot(new_obj)
    kind, old = _parse_old(old_obj)
    if kind == "event":
        if old["target"] != new["target"]:
            raise CompareError("cross_project")
        result, differs = _compare_event(old["event"], new)
    else:
        if old["target"] != new["target"]:
            raise CompareError("cross_project")
        result, differs = _compare_full(old, new)
    sys.stdout.write(_render_json(result) + "\n")
    return 1 if differs else 0


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    try:
        return _run(list(argv))
    except CompareError as exc:
        sys.stderr.write("compare: %s\n" % exc.category)
        return 2
    except Exception:
        sys.stderr.write("compare: invalid_format\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
