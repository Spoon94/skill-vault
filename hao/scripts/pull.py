"""Authenticated, origin-initiated Herdr pull for explicitly shareable results."""
import base64
import hashlib
import json
import math
import os
import re
import secrets
import stat
import sys
import time
from functools import wraps
from types import SimpleNamespace

_OPS = {"register", "status", "fetch", "ack", "cancel", "ping"}
_READ_ONLY_OPS = {"status", "fetch", "ping"}
_PING_RESULT_KEYS = frozenset({
    "ok", "op", "receiver", "domain_id", "adapter", "terminal",
    "target_allowed", "executor_only", "loop_pid", "pending_count",
})
_STATES = {"registered", "ready", "acked", "cancelled"}
_TARGET = {"target_label", "target_agent_name", "target_session_digest",
           "target_terminal_id"}
_ID = {"sid", "ref", "card_id", "target_pane", "expires_at"}
_BIND = {"version", "origin", "receiver", "machine", "adapter", "terminal",
         "op", "nonce", "deadline"}
_PREFIX = "HAO_PULL_V2:"
_LIMIT = 65536
_STAGE_CODES = frozenset({
    "E_PULL_BOUNDARY_MODE",
    "E_PULL_DOMAIN_CONFIG",
    "E_PULL_TARGET_BINDING",
    "E_PULL_TASK_UNREGISTERED",
    "E_PULL_TASK_STATE",
    "E_PULL_CALLER_DRIFT",
    "E_PULL_STDIN_TTY",
    "E_PULL_SUMMARY_REJECTED",
})
_STAGE_HINTS = {
    "E_PULL_BOUNDARY_MODE":
        "Cross-machine staging requires default boundary mode.",
    "E_PULL_DOMAIN_CONFIG":
        "Executor local pull configuration or trust domain is invalid.",
    "E_PULL_TARGET_BINDING":
        "Target pane is not allowed or domain binding mismatch.",
    "E_PULL_TASK_UNREGISTERED":
        "Task is not registered for this executor in this trust domain.",
    "E_PULL_TASK_STATE":
        "Task is not open for staging or has expired.",
    "E_PULL_CALLER_DRIFT":
        "Executor pane, session, or process generation changed.",
    "E_PULL_STDIN_TTY":
        "Summary stdin must be redirected from a private file, not a TTY.",
    "E_PULL_SUMMARY_REJECTED":
        "Summary failed shareable staging checks.",
}


class PullError(Exception):
    def __init__(self, exit_code=11, code="E_CHANNEL_DENIED", definite=False,
                 unsent=False):
        super().__init__(code)
        self.exit_code = exit_code
        self.code = code
        self.unknown = exit_code == 8
        self.definite = definite
        self.unsent = unsent


def _check(condition):
    if not condition:
        raise PullError()


def _public(fn):
    @wraps(fn)
    def call(h, *args, **kwargs):
        try:
            if isinstance(h, dict):
                h = SimpleNamespace(**h)
            return fn(h, *args, **kwargs)
        except PullError:
            raise
        except Exception:
            raise PullError() from None
    return call


def _modules(h):
    return (h._load_module("hao_ledger", "ledger.py"),
            h._load_module("hao_receipt", "receipt.py"))


def _json(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _name(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}", value)


def _hex(value, n):
    return isinstance(value, str) and len(value) == n and re.fullmatch("[0-9a-f]+", value)


def _config(h):
    led, rc = _modules(h)
    try:
        base = led.trust_dir()
    except Exception:
        raise PullError(11, "E_TRUST_BINDING") from None
    path = os.path.join(base, "herdr-pull.json")
    try:
        os.lstat(path)
    except FileNotFoundError:
        return None
    except Exception:
        try:
            led._trust_dir_lstat(base)
        except Exception:
            raise PullError(11, "E_TRUST_BINDING") from None
        raise PullError(11, "E_ROUTE_DENIED") from None
    try:
        _check(led._trust_dir_lstat(base) is not None
               and _hex(led.trust_domain_id(), 32))
    except PullError:
        raise
    except Exception:
        raise PullError(11, "E_TRUST_BINDING") from None
    try:
        cfg = rc._strict_json_loads(
            led._read_private_raw_file(path, "pull", _LIMIT))
        executor = cfg["executor_only"]
        table = "origins" if executor else "remotes"
        _check(set(cfg) == {"self_peer", "version", "executor_only", table}
               and type(executor) is bool and type(cfg["version"]) is int
               and cfg["version"] == 2 and _name(cfg["self_peer"])
               and isinstance(cfg[table], dict) and cfg[table])
        for name, entry in cfg[table].items():
            extra = {"targets", "machine"} if executor else {"peer", "script"}
            _check(set(entry) == {"adapter_pane", "adapter_terminal_id"} | extra
                   and _name(name) and _name(entry["adapter_pane"])
                   and _name(entry["adapter_terminal_id"]))
            if executor:
                targets = entry["targets"]
                _check(_name(entry["machine"]) and name != cfg["self_peer"]
                       and isinstance(targets, list) and targets and all(map(_name, targets))
                       and len(targets) == len(set(targets)) and entry["adapter_pane"] not in targets)
            else:
                _check(_name(entry["peer"]) and entry["peer"] != cfg["self_peer"]
                       and re.fullmatch(r"(/[A-Za-z0-9_.-]+)*/scripts/pull\.py", entry["script"])
                       and os.path.normpath(entry["script"]) == entry["script"])
    except PullError:
        raise
    except Exception:
        raise PullError(11, "E_ROUTE_DENIED") from None
    return cfg


def config_mode(h):
    """Return absent/executor/origin; fail closed when config is unreadable."""
    if isinstance(h, dict):
        h = SimpleNamespace(**h)
    try:
        cfg = _config(h)
    except PullError:
        raise
    except Exception:
        raise PullError(11, "E_ROUTE_DENIED") from None
    if cfg is None:
        return "absent"
    return "executor" if cfg["executor_only"] else "origin"


def diagnostic_config(h):
    """Read-only task-pull config classification; never raises or writes.

    Returns ``(mode, cfg)`` where mode is ``absent``, ``invalid``,
    ``executor``, or ``origin``.  The raw cfg is internal to diagnostics and
    must never be printed or returned directly.
    """
    try:
        if isinstance(h, dict):
            h = SimpleNamespace(**h)
        led, _rc = _modules(h)
        try:
            base = led.trust_dir()
            state = led._trust_dir_lstat(base)
        except Exception:
            return "invalid", None
        if state is None:
            return "absent", None
        path = os.path.join(base, "herdr-pull.json")
        try:
            os.lstat(path)
        except FileNotFoundError:
            return "absent", None
        except Exception:
            return "invalid", None
        cfg = _config(h)
    except Exception:
        return "invalid", None
    if cfg is None:
        return "absent", None
    if not isinstance(cfg, dict):
        return "invalid", None
    if cfg.get("executor_only") is True:
        return "executor", cfg
    return "origin", cfg


def _config_summary(state, configured, reason):
    return {"state": state, "configured": bool(configured),
            "end_to_end": "unverified", "reason": reason}


def local_config_summary(h, machine=None):
    """Return the status --show-trust task_pull summary without side effects."""
    try:
        mode, cfg = diagnostic_config(h)
    except Exception:
        mode, cfg = "invalid", None
    if mode == "absent":
        return _config_summary("not_configured", False, "no_pull_config")
    if mode != "executor" and mode != "origin":
        return _config_summary("invalid", False, "invalid_pull_config")
    try:
        if mode == "executor":
            return _config_summary("configured_unverified", True,
                                   "executor_config_unprobed")
        remotes = cfg.get("remotes") if isinstance(cfg, dict) else None
        if not isinstance(remotes, dict):
            return _config_summary("invalid", False,
                                   "invalid_pull_config")
        if machine is not None and machine not in remotes:
            return _config_summary("not_configured", False,
                                   "target_not_configured")
        return _config_summary("configured_unverified", True,
                               "local_config_unprobed")
    except Exception:
        return _config_summary("invalid", False, "invalid_pull_config")


@_public
def executor_only(h):
    cfg = _config(h)
    return cfg is not None and cfg["executor_only"]


@_public
def configured(h, machine):
    cfg = _config(h)
    return cfg is not None and machine in cfg.get("remotes", {})


def _adapter(h, entry, machine, target):
    a = entry["adapter_pane"]
    _check(_name(target) and target != a and h._boundary_mode_state()[0] == "default")
    if machine is None:
        _check(os.environ.get("HERDR_PANE_ID") == a and target in entry["targets"])
    rc, raw, _ = h.run_herdr(["pane", "get", a], machine)
    _check(rc == 0)
    pane = _modules(h)[1]._strict_json_loads(raw)["result"]["pane"]
    _check(pane["pane_id"] == a and pane["terminal_id"] == entry["adapter_terminal_id"]
           and pane.get("label") in ("", None) and not pane.get("agent")
           and not pane.get("agent_session"))


@_public
def preflight(h, machine, target_pane):
    entry = _config(h)["remotes"][machine]
    _adapter(h, entry, machine, target_pane)
    _adapter_read_lines(h, entry, machine)


def _pack(obj):
    try:
        raw = _json(obj)
    except Exception:
        raise PullError() from None
    frame = base64.urlsafe_b64encode(raw).decode("ascii")
    _check(len(frame) <= _LIMIT)
    return frame


def _unpack(rc, frame):
    _check(isinstance(frame, str) and 10 < len(frame) <= _LIMIT)
    try:
        raw = base64.b64decode(frame, altchars=b"-_", validate=True)
        obj = rc._strict_json_loads(raw)
    except PullError:
        raise
    except Exception:
        raise PullError() from None
    _check(isinstance(obj, dict) and _json(obj) == raw)
    return obj


def _identity(data):
    _check(_hex(data["sid"], 12) and data["sid"].startswith("c")
           and _hex(data["ref"], 32) and _name(data["card_id"])
           and _name(data["target_pane"]) and type(data["expires_at"]) in (int, float)
           and math.isfinite(data["expires_at"]))


def _share(h, summary, ref):
    b = h._boundary()
    _check(isinstance(summary, str) and summary.strip() and len(summary) <= 4000
           and ref not in summary and "HAO_DONE" not in summary
           and b.sanitize_untrusted_reply(summary) == summary)
    if b.scan_root_secrets(summary):
        raise PullError(11, "E_SECRET_REF_ONLY")
    b.check_final_egress_payload(summary, ())
    return hashlib.sha256(summary.encode("utf-8")).hexdigest()


def _binding(h, cfg, entry, origin):
    led, _ = _modules(h)
    return dict(origin=origin, machine=entry["machine"], receiver=cfg["self_peer"],
                adapter=entry["adapter_pane"], terminal=entry["adapter_terminal_id"],
                domain_id=led.trust_domain_id())


def _live(h, reg, caller=False):
    pane = reg["target_pane"]
    pobj, agent = h._receipt_fetch_target_live(h.run_herdr, pane)
    _check(pobj and agent and _hex(reg["target_session_digest"], 64)
           and _name(reg["target_agent_name"])
           and h._receipt_target_live_check(
               pobj, agent, expected_label=reg["target_label"],
               expected_agent_name=reg["target_agent_name"],
               expected_label_name=reg["target_agent_name"],
               expected_session_digest=reg["target_session_digest"],
               expected_terminal_id=reg["target_terminal_id"]))
    kind = agent["agent"]
    proc = h._target_process_binding(pane, kind)
    _check(h._process_generation_matches(reg.get("target_process", proc), proc))
    if caller:
        _check(os.environ.get("HERDR_PANE_ID") == pane
               and h._process_generation_matches(proc, h._caller_process_binding(pane, kind)))
    return {k: proc[k] for k in ("agent_pid", "agent_start", "shell_pid", "shell_start")
            if k in proc}


def _read(led, rc, directory, sid):
    raw = led._read_private_raw_file(os.path.join(directory, sid + ".json"), "pull", _LIMIT)
    if raw is None:
        return None
    reg = rc._strict_json_loads(raw)
    _identity(reg)
    expected = _ID | _TARGET | {"version", "origin", "machine", "status", "target_process",
                                  "domain_id", "receiver", "adapter", "terminal"}
    if reg["status"] == "ready":
        expected |= {"summary", "body_sha256"}
    _check(set(reg) == expected and reg["sid"] == sid and reg["status"] in _STATES
           and type(reg["version"]) is int and reg["version"] == 2
           and _name(reg["origin"]) and _name(reg["machine"]))
    return reg


def _write(led, directory, reg):
    _check(reg["expires_at"] > time.time())
    led._raw_atomic_write_file(directory, reg["sid"] + ".json", _json(reg))


@_public
def stage(h, sid, stream, *, share=False):
    """Only the bound local executor may stage a non-echoing approved reply."""
    try:
        mode = h._boundary_mode_state()[0]
    except Exception:
        mode = None
    if mode != "default":
        raise PullError(11, "E_PULL_BOUNDARY_MODE")
    _check(share is True and _hex(sid, 12) and sid.startswith("c"))
    try:
        led, rc = _modules(h)
        base = led.trust_dir()
        directory = rc._validate_receipts_dir_for_read(base)
        cfg = _config(h)
        if not (isinstance(cfg, dict) and cfg.get("executor_only") is True):
            raise ValueError()
    except Exception:
        raise PullError(11, "E_PULL_DOMAIN_CONFIG") from None
    pane = os.environ.get("HERDR_PANE_ID")
    if not (_name(pane)
            and any(pane in entry["targets"]
                    for entry in cfg["origins"].values())):
        raise PullError(11, "E_PULL_TARGET_BINDING")
    if directory is None:
        raise PullError(11, "E_PULL_TASK_UNREGISTERED")

    def authorized():
        try:
            mode2 = h._boundary_mode_state()[0]
        except Exception:
            mode2 = None
        if mode2 != "default":
            raise PullError(11, "E_PULL_BOUNDARY_MODE")
        try:
            cfg2 = _config(h)
            directory2 = rc._validate_receipts_dir_for_read(led.trust_dir())
            if not (isinstance(cfg2, dict)
                    and cfg2.get("executor_only") is True):
                raise ValueError()
        except Exception:
            raise PullError(11, "E_PULL_DOMAIN_CONFIG") from None
        if not (_name(pane)
                and any(pane in entry["targets"]
                        for entry in cfg2["origins"].values())):
            raise PullError(11, "E_PULL_TARGET_BINDING")
        if directory2 is None:
            raise PullError(11, "E_PULL_TASK_UNREGISTERED")
        try:
            reg = _read(led, rc, directory2, sid)
        except Exception:
            raise PullError(11, "E_PULL_TASK_UNREGISTERED") from None
        if not isinstance(reg, dict) or reg.get("target_pane") != pane:
            raise PullError(11, "E_PULL_TASK_UNREGISTERED")
        if (reg.get("status") != "registered"
                or time.time() >= reg["expires_at"]):
            raise PullError(11, "E_PULL_TASK_STATE")
        try:
            entry = cfg2["origins"][reg["origin"]]
            pinned = _binding(h, cfg2, entry, reg["origin"])
        except Exception:
            raise PullError(11, "E_PULL_TARGET_BINDING") from None
        if not (reg["target_pane"] in entry["targets"]
                and all(reg.get(k) == v for k, v in pinned.items())):
            raise PullError(11, "E_PULL_TARGET_BINDING")
        try:
            _live(h, reg, caller=True)
        except Exception:
            raise PullError(11, "E_PULL_CALLER_DRIFT") from None
        return reg

    before = authorized()
    try:
        tty = bool(stream.isatty())
    except Exception:
        tty = False
    if tty:
        raise PullError(11, "E_PULL_STDIN_TTY")
    try:
        raw = getattr(stream, "buffer", stream).read(16385)
        summary = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        digest = _share(h, summary, before["ref"])
    except PullError as exc:
        if exc.code == "E_SECRET_REF_ONLY":
            raise
        raise PullError(11, "E_PULL_SUMMARY_REJECTED") from None
    except Exception:
        raise PullError(11, "E_PULL_SUMMARY_REJECTED") from None
    with rc._registry_lock(directory, ".pull"):
        again = authorized()
        if again != before:
            raise PullError(11, "E_PULL_CALLER_DRIFT")
        _write(led, directory, dict(before, status="ready", summary=summary, body_sha256=digest))
    return dict(ok=True, status="ready", shortid=sid, card_id="res-" + sid,
                reply_to=before["card_id"])



def _reserve_nonce(led, rc, directory, request):
    now = time.time()
    _check(now < request["deadline"] <= now + 30)
    name = ".pull-nonces"
    raw = led._read_private_raw_file(os.path.join(directory, name), "nonces", _LIMIT)
    seen = rc._strict_json_loads(raw) if raw is not None else {}
    seen = {k: v for k, v in seen.items() if v > now}
    _check(request["nonce"] not in seen and len(seen) < 1000)
    seen[request["nonce"]] = request["deadline"]
    led._raw_atomic_write_file(directory, name, _json(seen))


def _seat_free(led, rc, directory, target):
    for name in os.listdir(directory):
        if not re.fullmatch(r"c[0-9a-f]{11}\.json", name):
            continue
        reg = _read(led, rc, directory, name[:-5])
        if reg["expires_at"] <= time.time():
            os.unlink(os.path.join(directory, name))
        elif reg["status"] == "registered" and reg["target_pane"] == target:
            raise PullError(6)


def _ping_target_live(h, target):
    _check(_name(target))
    ret, raw, _ = h.run_herdr(["pane", "get", target], None)
    _check(ret == 0)
    try:
        pane = _modules(h)[1]._strict_json_loads(raw)["result"]["pane"]
    except Exception:
        raise PullError(11) from None
    _check(isinstance(pane, dict) and pane.get("pane_id") == target
           and pane.get("agent"))
    rc2, raw2, _ = h.run_herdr(["agent", "get", target], None)
    _check(rc2 == 0)
    try:
        agent = _modules(h)[1]._strict_json_loads(raw2)["result"]["agent"]
    except Exception:
        raise PullError(11) from None
    _check(isinstance(agent, dict) and agent.get("name")
           and agent.get("agent"))
    pt, at = pane.get("terminal_id"), agent.get("terminal_id")
    if pt is not None and at is not None:
        _check(pt == at)


def _ping_operate(h, led, rc, pinned):
    directory = os.path.join(
        led.trust_dir(), getattr(rc, "RECEIPTS_DIR", "receipts"))
    pending = 0
    if os.path.lexists(directory):
        try:
            st = os.lstat(directory)
        except Exception:
            raise PullError(11) from None
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise PullError(11)
        try:
            names = os.listdir(directory)
        except Exception:
            raise PullError(11) from None
        for name in names:
            if name.startswith("."):
                continue
            if not re.fullmatch(r"[0-9a-f]{12}\.json", name):
                continue
            path = os.path.join(directory, name)
            try:
                fd = os.open(path, os.O_RDONLY
                             | getattr(os, "O_NOFOLLOW", 0))
                try:
                    fst = os.fstat(fd)
                    if (not stat.S_ISREG(fst.st_mode)
                            or (hasattr(os, "geteuid")
                                and fst.st_uid != os.geteuid())
                            or fst.st_size > _LIMIT):
                        raise PullError(11)
                    raw = b""
                    while len(raw) <= _LIMIT:
                        chunk = os.read(fd, 65536)
                        if not chunk:
                            break
                        raw += chunk
                finally:
                    os.close(fd)
                if len(raw) > _LIMIT:
                    raise PullError(11)
                rec = rc._strict_json_loads(raw)
            except PullError:
                raise
            except Exception:
                raise PullError(11) from None
            if not isinstance(rec, dict):
                raise PullError(11)
            if rec.get("status") in ("registered", "ready"):
                pending = 1
    ppid = os.getppid()
    if type(ppid) is not int or ppid <= 0:
        raise PullError(11)
    return {
        "ok": True, "op": "ping", "receiver": pinned["receiver"],
        "domain_id": pinned["domain_id"], "adapter": pinned["adapter"],
        "terminal": pinned["terminal"], "target_allowed": True,
        "executor_only": True, "loop_pid": ppid,
        "pending_count": pending,
    }


@_public
def probe(h, machine, target_pane, timeout_s=5):
    cfg = _config(h)
    _check(cfg is not None and not cfg["executor_only"])
    entry = cfg["remotes"][machine]
    _check(_name(target_pane) and target_pane != entry["adapter_pane"]
           and type(timeout_s) in (int, float)
           and math.isfinite(timeout_s) and timeout_s > 0)
    caller = h._caller_actor(strict=True, read_only=True)
    if not (isinstance(caller, dict)
            and caller.get("kind") == "trusted_coordinator"
            and caller.get("binding") == "active"
            and caller.get("grant_id")):
        raise PullError(11, "E_TRUST_AUTHORITY")
    timeout = min(timeout_s, 10)
    req = dict(version=2, origin=cfg["self_peer"], receiver=entry["peer"],
               machine=machine, op="ping", nonce=secrets.token_hex(16),
               deadline=math.ceil(time.time() + timeout + 1),
               data={"target_pane": target_pane},
               adapter=entry["adapter_pane"],
               terminal=entry["adapter_terminal_id"])
    result = _send(h, machine, entry, req, timeout)
    if (isinstance(result, dict)
            and set(result) == {"ok", "exit"}
            and result.get("ok") is False and result.get("exit") == 11):
        raise PullError(11, definite=True)
    _check(isinstance(result, dict)
           and set(result) == _PING_RESULT_KEYS
           and result.get("ok") is True and result.get("op") == "ping"
           and result.get("receiver") == entry["peer"]
           and isinstance(result.get("domain_id"), str)
           and _hex(result["domain_id"], 32)
           and result.get("adapter") == entry["adapter_pane"]
           and result.get("terminal") == entry["adapter_terminal_id"]
           and result.get("target_allowed") is True
           and result.get("executor_only") is True
           and type(result.get("loop_pid")) is int
           and result["loop_pid"] > 0
           and type(result.get("pending_count")) is int
           and result["pending_count"] in (0, 1)
           and time.time() < req["deadline"])
    return result


def _operate(h, req, pinned):
    led, rc = _modules(h)
    data, op = req["data"], req["op"]
    if op == "ping":
        return _ping_operate(h, led, rc, pinned)
    extra = {"expected_process"} if op in ("ack", "cancel") else set()
    if op == "register":
        _check(set(data) == (_ID | _TARGET))
    else:
        _check(_ID <= set(data)
               and (set(data) - _ID) <= extra)
    _identity(data)
    _check(time.time() < data["expires_at"] <= time.time() + 3600)
    directory = rc._ensure_receipts_dir(led.trust_dir())
    sid = data["sid"]
    with rc._registry_lock(directory, ".pull"):
        _reserve_nonce(led, rc, directory, req)
        reg = _read(led, rc, directory, sid)
        op_data = {k: v for k, v in data.items() if k != "expected_process"}
        binding = dict(op_data, **pinned)
        if reg is None:
            _check(op == "register" and not os.path.lexists(
                os.path.join(led.state_dir(), sid + ".json")))
            proc = _live(h, data)
            _seat_free(led, rc, directory, data["target_pane"])
            reg = dict(binding, version=2, status="registered", target_process=proc)
            _write(led, directory, reg)
        else:
            _check(reg["ref"] == data["ref"])
            _check(all(reg[k] == v for k, v in binding.items()))
            if op in ("ack", "cancel") and "expected_process" in data:
                expected = data["expected_process"]
                _check(isinstance(expected, dict)
                       and h._process_generation_matches(
                           expected, reg.get("target_process")))
            if op in ("register", "status", "fetch"):
                _live(h, reg)
        if op in ("ack", "cancel"):
            if op == "cancel" and reg["status"] == "ready":
                raise PullError(11, "E_TASK_READY")
            previous, new = (("ready", "acked") if op == "ack"
                             else ("registered", "cancelled"))
            if reg["status"] == previous:
                reg.pop("summary", None)
                reg.pop("body_sha256", None)
                reg["status"] = new
                _write(led, directory, reg)
            _check(reg["status"] == new)
        result = dict(ok=True, status=reg["status"], sid=sid, card_id=reg["card_id"],
                      reply_version=1, target_process=reg["target_process"])
        if op == "register":
            result.update({key: reg[key] for key in _TARGET})
            result["target_name"] = reg["target_agent_name"]
        elif op == "fetch":
            _check(reg["status"] == "ready"
                   and _share(h, reg["summary"], reg["ref"]) == reg["body_sha256"])
            result.update(summary=reg["summary"], body_sha256=reg["body_sha256"])
        _check(time.time() < min(req["deadline"], reg["expires_at"]))
        return result


def _handle(h, frame):
    rc = _modules(h)[1]
    cfg = _config(h)
    req = _unpack(rc, frame)
    _check(isinstance(req, dict) and "origin" in req)
    entry = cfg["origins"][req["origin"]]
    _check(set(req) == _BIND | {"data"} and type(req["version"]) is int
           and req["version"] == 2 and req["receiver"] == cfg["self_peer"]
           and req["machine"] == entry["machine"] and req["op"] in _OPS
           and req["adapter"] == entry["adapter_pane"]
           and req["terminal"] == entry["adapter_terminal_id"]
           and _hex(req["nonce"], 32) and type(req["deadline"]) is int)
    _check(time.time() < req["deadline"])
    if req["op"] == "ping":
        try:
            data = req["data"]
            _check(isinstance(data, dict) and set(data) == {"target_pane"}
                   and _name(data["target_pane"])
                   and data["target_pane"] in entry["targets"])
            _adapter(h, entry, None, data["target_pane"])
            _ping_target_live(h, data["target_pane"])
            result = _operate(h, req,
                              _binding(h, cfg, entry, req["origin"]))
        except PullError:
            result = {"ok": False, "exit": 11}
    else:
        _check(isinstance(req["data"], dict)
               and _hex(req["data"].get("ref"), 32))
        _adapter(h, entry, None, req["data"]["target_pane"])
        try:
            result = _operate(h, req, _binding(h, cfg, entry, req["origin"]))
        except PullError as exc:
            result = dict(ok=False, exit=exc.exit_code)
            if exc.code == "E_TASK_READY" and exc.exit_code == 11:
                result["reason"] = "ready"
    response = dict(request_hash=hashlib.sha256(frame.encode()).hexdigest(), result=result)
    return _PREFIX + req["nonce"] + ":" + _pack(response)


def main(argv=None, h=None):
    """One bounded request. Invalid input never reaches a traceback or argv echo."""
    try:
        args = sys.argv[1:] if argv is None else argv
        _check(len(args) == 1)
        if h is None:
            import receipt
            h = receipt._get_hao()
        print(_handle(h, args[0]))
        return 0
    except Exception:
        return 11


def _adapter_read_lines(h, entry, machine):
    pane = entry["adapter_pane"]
    width = h.pane_width(pane, machine)
    _check(isinstance(width, int) and not isinstance(width, bool)
           and width > 0)
    max_frame = _LIMIT - 32
    prefix_chars = len(_PREFIX) + 32 + 1
    echo_prefix = len("python3 ") + len(entry["script"]) + 1
    budget = prefix_chars + max_frame + echo_prefix + max_frame + 64
    wanted = (budget + width - 1) // width
    cap = (2 * _LIMIT + width - 1) // width + 2
    return max(1, min(wanted, cap))


def _send_deadline_error(read_only, unsent):
    if read_only:
        raise PullError(4, "E_WAIT_TIMEOUT", unsent=unsent)
    raise PullError(8, unsent=unsent)


def _send(h, machine, entry, req, timeout):
    deadline = time.monotonic() + timeout
    scope = getattr(h, "_herdr_call_deadline_scope", None)
    if callable(scope):
        with scope(deadline):
            return _send_with_deadline(h, machine, entry, req, timeout, deadline)
    return _send_with_deadline(h, machine, entry, req, timeout, deadline)


def _send_with_deadline(h, machine, entry, req, timeout, deadline):
    led, rc = _modules(h)
    attempted = False
    read_only = req.get("op") in _READ_ONLY_OPS
    try:
        frame = _pack(req)
        prefix = _PREFIX + req["nonce"] + ":"
        pane = entry["adapter_pane"]
        command = "python3 " + entry["script"] + " " + frame
        with rc._registry_lock(led.trust_dir(), ".pull-transport", timeout):
            if time.monotonic() >= deadline:
                _send_deadline_error(read_only, True)
            try:
                _adapter(h, entry, machine, req["data"]["target_pane"])
            except PullError:
                if time.monotonic() >= deadline:
                    _send_deadline_error(read_only, True)
                raise
            if time.monotonic() >= deadline:
                _send_deadline_error(read_only, True)
            try:
                read_lines = _adapter_read_lines(h, entry, machine)
            except PullError:
                if time.monotonic() >= deadline:
                    _send_deadline_error(read_only, True)
                raise
            if time.monotonic() >= deadline:
                _send_deadline_error(read_only, True)
            attempted = True
            pause = getattr(h, "_pause_wait_alarm", None)
            resume = getattr(h, "_resume_wait_alarm", None)
            try:
                ret, _, _ = h.run_herdr(["pane", "run", pane, command], machine)
                if ret != 0 and time.monotonic() >= deadline:
                    _send_deadline_error(read_only, False)
                _check(ret == 0)
                alarm_token = None
                if callable(pause):
                    try:
                        alarm_token = pause()
                    except Exception:
                        alarm_token = None
                try:
                    while time.monotonic() < deadline:
                        try:
                            read_lines = _adapter_read_lines(h, entry, machine)
                        except PullError:
                            if time.monotonic() >= deadline:
                                _send_deadline_error(read_only, False)
                            raise
                        ret, text, _ = h.run_herdr(["pane", "read", pane, "--source",
                                                    "recent-unwrapped", "--lines",
                                                    str(read_lines)], machine)
                        if ret != 0 and time.monotonic() >= deadline:
                            _send_deadline_error(read_only, False)
                        _check(ret == 0 and isinstance(text, str) and len(text) <= _LIMIT * 2)
                        lines = [line for line in text.splitlines() if line.startswith(prefix)]
                        if lines:
                            _check(len(lines) == 1)
                            reply = lines[0][len(prefix):]
                            obj = _unpack(rc, reply)
                            _check(set(obj) == {"request_hash", "result"}
                                   and obj["request_hash"] == hashlib.sha256(frame.encode()).hexdigest())
                            if (time.monotonic() >= deadline
                                    or time.time() >= req["deadline"]):
                                _send_deadline_error(read_only, False)
                            return obj["result"]
                        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
                finally:
                    if callable(resume):
                        try:
                            resume(alarm_token)
                        except Exception:
                            pass
            except PullError as exc:
                if exc.code == "E_WAIT_TIMEOUT":
                    raise
                raise PullError(8) from None
            except Exception:
                raise PullError(8) from None
            if read_only:
                raise PullError(4, "E_WAIT_TIMEOUT")
    except PullError as exc:
        if exc.unsent or attempted:
            raise
        raise PullError(exc.exit_code, exc.code, definite=exc.definite,
                        unsent=True) from None
    except Exception as exc:
        if (not attempted
                and isinstance(exc, getattr(rc, "ReceiptError", ()))
                and getattr(exc, "reason", None) == "state"
                and getattr(exc, "code", None) == "E_ROUTE_DENIED"):
            _send_deadline_error(read_only, True)
        if attempted:
            raise PullError(8) from None
        raise PullError(11, "E_CHANNEL_DENIED", unsent=True) from None
    raise PullError(8, unsent=not attempted)

@_public
def exchange(h, machine, op, rec, timeout_s=5, require_anchor=False):
    """One exchange. Never redispatch or fall back to the v1 return channel."""
    try:
        cfg = _config(h)
        entry = cfg["remotes"][machine]
        caller = h._caller_actor(strict=True, read_only=True)
        _check(caller.get("kind") == "trusted_coordinator" and caller.get("binding") == "active"
               and caller.get("grant_id") and h._controlled_domain_ok(rec)
               and rec.get("caller_pane", caller["pane"]) == caller["pane"]
               and rec.get("caller_grant_id", caller["grant_id"]) == caller["grant_id"])
        if "caller_anchor" in rec:
            _check(h._originator_anchor_ok(rec))
        if "target_binding_key" in rec or "target_grant_id" in rec:
            _check(h._remote_target_binding_ok(_modules(h)[0], rec))
        _check(op in _OPS and rec["machine"] == machine
               and type(rec["receipt_version"]) is int and rec["receipt_version"] == 2
               and rec.get("result_policy", "ordinary") == "ordinary"
               and rec.get("classification") in (None, "ordinary")
               and not rec.get("protected") and not rec.get("result_protected")
               and type(timeout_s) in (int, float) and math.isfinite(timeout_s) and timeout_s > 0)
        anchor_obj = rec.get("target_anchor")
        anchor_proc = None
        if anchor_obj is not None or require_anchor:
            _check(isinstance(anchor_obj, dict)
                   and isinstance(anchor_obj.get("process"), dict))
            anchor_proc = anchor_obj["process"]
        data = dict(sid=rec["shortid"], ref=rec["receipt_ref"], card_id=rec["card_id"],
                    target_pane=rec["target_pane"], expires_at=rec["expires_at"])
        if op in ("ack", "cancel") and anchor_proc is not None:
            data["expected_process"] = anchor_proc
        _identity(data)
        _check(time.time() < data["expires_at"])
        if op == "register":
            data.update({k: rec[k] for k in _TARGET})
            _check(_name(data["target_agent_name"]) and _hex(data["target_session_digest"], 64)
                   and (data["target_terminal_id"] is None or _name(data["target_terminal_id"]))
                   and h._parse_label(data["target_label"]).get("trusted") is True
                   and h._parse_label(data["target_label"]).get("name") == data["target_agent_name"])
        timeout = min(timeout_s, 10)
        req = dict(version=2, origin=cfg["self_peer"], receiver=entry["peer"],
                   machine=machine, op=op, nonce=secrets.token_hex(16),
                   deadline=math.ceil(time.time() + timeout + 1), data=data,
                   adapter=entry["adapter_pane"], terminal=entry["adapter_terminal_id"])
    except PullError as exc:
        if exc.unsent:
            raise
        raise PullError(exc.exit_code, exc.code, definite=exc.definite,
                        unsent=True) from None
    except Exception:
        raise PullError(11, "E_CHANNEL_DENIED", unsent=True) from None
    result = _send(h, machine, entry, req, timeout)
    if result.get("ok") is False:
        if (result.get("reason") == "ready"
                and set(result) == {"ok", "exit", "reason"}
                and result.get("exit") == 11):
            raise PullError(11, "E_TASK_READY")
        _check(set(result) == {"ok", "exit"} and type(result["exit"]) is int
               and result["exit"] in (6, 8, 11))
        raise PullError(result["exit"], definite=True)
    keys = {"ok", "status", "sid", "card_id", "reply_version", "target_process"}
    if op == "register":
        keys |= _TARGET | {"target_name"}
        _check(all(result[k] == data[k] for k in _TARGET)
               and result["target_name"] == data["target_agent_name"])
    elif op == "fetch":
        keys |= {"summary", "body_sha256"}
        _check(result["status"] == "ready"
               and _share(h, result["summary"], data["ref"]) == result["body_sha256"])
    elif op in ("ack", "cancel"):
        _check(result["status"] == ("acked" if op == "ack" else "cancelled"))
    proc = result["target_process"]
    anchor = anchor_proc if anchor_proc is not None else proc
    _check(set(result) == keys and result["ok"] is True and result["status"] in _STATES
           and result["sid"] == data["sid"] and result["card_id"] == data["card_id"]
           and type(result["reply_version"]) is int and result["reply_version"] == 1
           and h._process_generation_matches(anchor, proc) and time.time() < data["expires_at"])
    return result


if __name__ == "__main__":
    raise SystemExit(main())
