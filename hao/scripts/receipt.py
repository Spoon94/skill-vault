"""Private paired cross-machine receipt transport for hao (stdlib only).

Loaded as a sibling module via hao._load_module or spawned as a short-lived
stdio JSON-RPC server.  Top-level import has zero side effects and never
imports the hao script or boundary/ledger modules eagerly.
"""
import argparse
import contextlib
import errno
import fcntl
import hashlib
import hmac
import importlib.machinery
import json
import math
import os
import re
import secrets
import selectors
import signal
import stat
import subprocess
import sys
import time
import types

MAX_FRAME = 65536
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
SID_RE = re.compile(r"^[0-9a-f]{12}$")
LABEL_SAFE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
CARD_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
ERROR_CODES = frozenset({
    "E_ROUTE_DENIED", "E_CALLER_UNKNOWN", "E_TRUST_AUTHORITY",
    "E_TRUST_BINDING", "E_CLASSIFICATION_REQUIRED", "E_CHANNEL_DENIED",
    "E_REMOTE_FRAME", "E_SECRET_REF_ONLY", "E_OUTPUT_LEAK",
    "E_AUDIT_UNAVAILABLE", "E_RELEASE_POLICY", "E_RELEASE_CHOICE",
    "E_RELEASE_SCAN", "E_RELEASE_STATE", "E_CARD_REQUIRED",
    "E_CONTRACT_INVALID", "E_CARD_SCHEMA", "E_CONTRACT_SCOPE",
    "E_CARD_LIMIT", "E_BAD_CHARS", "E_CONTRACT_DENY_TERM",
    "E_RAW_VALUE_DENIED", "E_BUDGET_EXHAUSTED",
})
DEFAULT_TIMEOUT = 8.0
PAIRINGS_NAME = "receipt-pairings.json"
RECEIPTS_DIR = "receipts"

_OP_KEYS = {
    "prepare": frozenset({
        "origin_peer", "sid", "ref", "expires_in", "card_id",
        "target_pane", "target_label", "target_name", "target_agent_name",
        "expected_session_digest", "expected_terminal_id"}),
    "submit": frozenset({"origin_peer", "sid", "ref", "summary"}),
    "verify_target": frozenset({"sid", "ref"}),
    "close": frozenset({"sid", "ref"}),
}
_COMMON_KEYS = frozenset({"version", "type", "req_id", "peer", "op"})
_ENTRY_KEYS = frozenset({
    "version", "sid", "ref", "origin_peer", "card_id", "target_pane",
    "target_label", "target_name", "target_agent_name", "target_process",
    "target_session_digest", "target_terminal_id", "created", "expires_at",
    "status", "updated"})
_PROCESS_KEYS = ("agent_pid", "agent_start")
_HAO_CACHE = None


class ReceiptError(Exception):
    """Fixed-reason receipt failure (never carries raw peer payload)."""

    def __init__(self, reason="bad_frame", code=None, exit_code=11):
        self.reason = reason
        self.code = code if code in ERROR_CODES else "E_CHANNEL_DENIED"
        self.exit_code = int(exit_code)
        super().__init__(self.reason)


def _no_dup_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ReceiptError("duplicate")
        out[key] = value
    return out


def _strict_json_loads(raw):
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_FRAME:
            raise ReceiptError("too_large")
        try:
            text = bytes(raw).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ReceiptError("bad_frame") from exc
    elif isinstance(raw, str):
        if len(raw.encode("utf-8", "surrogatepass")) > MAX_FRAME:
            raise ReceiptError("too_large")
        text = raw
    else:
        raise ReceiptError("bad_frame")
    try:
        data = json.loads(text, object_pairs_hook=_no_dup_pairs)
    except ReceiptError:
        raise
    except Exception as exc:
        raise ReceiptError("bad_frame") from exc
    if not isinstance(data, dict):
        raise ReceiptError("bad_frame")
    return data


def _safe_label(value):
    return isinstance(value, str) and bool(LABEL_SAFE_RE.fullmatch(value))


def _safe_command(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 32:
        return None
    out = []
    for item in value:
        if (not isinstance(item, str) or not item or len(item) > 4096
                or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in item)):
            return None
        out.append(item)
    return out


def _validate_route_entry(entry, label):
    if not isinstance(entry, dict):
        raise ReceiptError("config")
    keys = set(entry)
    if not keys <= {"peer", "command", "timeout_s"}:
        raise ReceiptError("config")
    if "peer" not in entry or "command" not in entry:
        raise ReceiptError("config")
    peer = entry.get("peer")
    if not _safe_label(peer):
        raise ReceiptError("config")
    command = _safe_command(entry.get("command"))
    if command is None:
        raise ReceiptError("config")
    timeout_s = entry.get("timeout_s", DEFAULT_TIMEOUT)
    if (isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not math.isfinite(timeout_s)
            or not 0.5 <= float(timeout_s) <= 10.0):
        raise ReceiptError("config")
    return {"peer": peer, "command": list(command),
            "timeout_s": float(timeout_s)}


def _validate_pairing_tables(data, trust_dir_path):
    if not isinstance(data, dict):
        raise ReceiptError("config")
    if set(data) != {"version", "self_peer", "remotes", "origins"}:
        raise ReceiptError("config")
    if data.get("version") != 1 or isinstance(data.get("version"), bool):
        raise ReceiptError("config")
    self_peer = data.get("self_peer")
    if self_peer is not None and not _safe_label(self_peer):
        raise ReceiptError("config")
    for key in ("remotes", "origins"):
        entries = data.get(key)
        if not isinstance(entries, dict):
            raise ReceiptError("config")
        out = {}
        for name, entry in entries.items():
            if not _safe_label(name):
                raise ReceiptError("config")
            out[name] = _validate_route_entry(entry, name)
        data[key] = out
    return data


def load_pairings(trust_dir_path):
    """Load and strictly validate local receipt pairings from D (read-only)."""
    if not isinstance(trust_dir_path, str) or not trust_dir_path:
        raise ReceiptError("config")
    empty = {"version": 1, "self_peer": None, "remotes": {}, "origins": {}}
    try:
        base_st = os.lstat(trust_dir_path)
    except FileNotFoundError:
        return empty
    except OSError as exc:
        raise ReceiptError("config") from exc
    if (stat.S_ISLNK(base_st.st_mode) or not stat.S_ISDIR(base_st.st_mode)
            or base_st.st_uid != os.geteuid()
            or stat.S_IMODE(base_st.st_mode) != 0o700):
        raise ReceiptError("config")
    path = os.path.join(trust_dir_path, PAIRINGS_NAME)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return empty
    except OSError as exc:
        raise ReceiptError("config") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600
            or st.st_size > MAX_FRAME):
        raise ReceiptError("config")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            raw = os.read(fd, MAX_FRAME + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise ReceiptError("config") from exc
    if len(raw) > MAX_FRAME:
        raise ReceiptError("config")
    data = _strict_json_loads(raw)
    return _validate_pairing_tables(data, trust_dir_path)


def _bounded_str(value, limit=256):
    return (isinstance(value, str) and 0 < len(value) <= limit
            and "\x00" not in value)


def _validate_request(req):
    """Strictly validate one receipt request; reject any unknown key."""
    if not isinstance(req, dict):
        raise ReceiptError("bad_frame")
    if req.get("version") != 1 or isinstance(req.get("version"), bool):
        raise ReceiptError("bad_frame")
    if req.get("type") != "receipt_request":
        raise ReceiptError("bad_frame")
    req_id = req.get("req_id")
    if not isinstance(req_id, str) or not HEX32_RE.fullmatch(req_id):
        raise ReceiptError("bad_frame")
    if not _safe_label(req.get("peer")):
        raise ReceiptError("bad_frame")
    op = req.get("op")
    if op not in _OP_KEYS:
        raise ReceiptError("bad_frame")
    allowed = _COMMON_KEYS | _OP_KEYS[op]
    required = allowed
    if op == "prepare":
        required = allowed - {"target_agent_name"}
    if not required <= set(req) <= allowed:
        raise ReceiptError("bad_frame")
    if "sid" in req and (not isinstance(req["sid"], str)
                         or not SID_RE.fullmatch(req["sid"])):
        raise ReceiptError("bad_frame")
    if "ref" in req and (not isinstance(req["ref"], str)
                         or not HEX32_RE.fullmatch(req["ref"])):
        raise ReceiptError("bad_frame")
    if op == "prepare":
        if not _safe_label(req.get("origin_peer")):
            raise ReceiptError("bad_frame")
        if not _bounded_str(req.get("card_id"), 64) or not CARD_ID_RE.fullmatch(
                req["card_id"]):
            raise ReceiptError("bad_frame")
        for key in ("target_pane", "target_label"):
            if not _bounded_str(req.get(key), 256):
                raise ReceiptError("bad_frame")
        if not _bounded_str(req.get("target_name"), 64):
            raise ReceiptError("bad_frame")
        if "target_agent_name" in req:
            tan = req.get("target_agent_name")
            if tan is not None and not _bounded_str(tan, 64):
                raise ReceiptError("bad_frame")
        exp = req.get("expires_in")
        if (isinstance(exp, bool) or not isinstance(exp, (int, float))
                or not math.isfinite(exp) or not 10 <= exp <= 3600):
            raise ReceiptError("bad_frame")
        dig = req.get("expected_session_digest")
        if dig is not None and (not isinstance(dig, str)
                                or not HEX64_RE.fullmatch(dig)):
            raise ReceiptError("bad_frame")
        tid = req.get("expected_terminal_id")
        if tid is not None and not _bounded_str(tid, 256):
            raise ReceiptError("bad_frame")
    elif op == "submit":
        if not _safe_label(req.get("origin_peer")):
            raise ReceiptError("bad_frame")
        summary = req.get("summary")
        if not isinstance(summary, str) or len(summary) > 4000:
            raise ReceiptError("bad_frame")
    return req


def _fixed_response(req_id, ok, fields):
    out = {"version": 1, "type": "receipt_response",
           "req_id": req_id if isinstance(req_id, str) else "",
           "ok": bool(ok)}
    if ok:
        for key, value in fields.items():
            out[key] = value
    else:
        code = fields.get("error_code")
        out["error_code"] = code if code in ERROR_CODES else "E_CHANNEL_DENIED"
        exit_code = fields.get("exit", 11)
        if exit_code not in (3, 4, 7, 8, 11):
            exit_code = 11
        out["exit"] = exit_code
    return out


_ALLOWED_RESPONSE_EXITS = (3, 4, 7, 8, 11)
_PREPARE_OK_KEYS = frozenset({
    "version", "type", "req_id", "ok", "target_process",
    "target_session_digest", "target_terminal_id", "target_label",
    "target_name", "target_agent_name"})
_SUBMIT_COMMITTED_KEYS = frozenset({
    "version", "type", "req_id", "ok", "committed"})
_SUBMIT_ALREADY_KEYS = frozenset({
    "version", "type", "req_id", "ok", "already"})
_VERIFY_OK_KEYS = frozenset({
    "version", "type", "req_id", "ok", "still_same"})
_CLOSE_OK_KEYS = frozenset({"version", "type", "req_id", "ok"})
_ERROR_KEYS = frozenset({
    "version", "type", "req_id", "ok", "error_code", "exit"})


def _validate_response(data, req_id, op):
    """Strict per-operation receipt response schema validation."""
    def bad():
        raise ReceiptError("bad_response")

    if not isinstance(data, dict):
        bad()
    version = data.get("version")
    if type(version) is not int or version != 1:
        bad()
    if data.get("type") != "receipt_response":
        bad()
    rid = data.get("req_id")
    if not isinstance(rid, str) or not rid.isascii():
        bad()
    try:
        if not hmac.compare_digest(rid.encode("ascii"),
                                   req_id.encode("ascii")):
            bad()
    except Exception:
        bad()
    ok = data.get("ok")
    if type(ok) is not bool:
        bad()
    keys = set(data)
    if ok:
        if op == "prepare":
            if keys != _PREPARE_OK_KEYS:
                bad()
            proc = data.get("target_process")
            if not isinstance(proc, dict):
                bad()
            if (type(proc.get("agent_pid")) is not int
                    or not isinstance(proc.get("agent_start"), str)
                    or not proc.get("agent_start")):
                bad()
            dig = data.get("target_session_digest")
            if dig is not None and (not isinstance(dig, str)
                                    or not HEX64_RE.fullmatch(dig)):
                bad()
            tid = data.get("target_terminal_id")
            if tid is not None and not _bounded_str(tid, 256):
                bad()
            if (not isinstance(data.get("target_label"), str)
                    or not isinstance(data.get("target_name"), str)):
                bad()
            tan = data.get("target_agent_name")
            if tan is not None and not _bounded_str(tan, 64):
                bad()
        elif op == "submit":
            if keys == _SUBMIT_COMMITTED_KEYS:
                if data.get("committed") is not True:
                    bad()
            elif keys == _SUBMIT_ALREADY_KEYS:
                if data.get("already") is not True:
                    bad()
            else:
                bad()
        elif op == "verify_target":
            if keys != _VERIFY_OK_KEYS:
                bad()
            if type(data.get("still_same")) is not bool:
                bad()
        elif op == "close":
            if keys != _CLOSE_OK_KEYS:
                bad()
        else:
            bad()
    else:
        if keys != _ERROR_KEYS:
            bad()
        code = data.get("error_code")
        if not isinstance(code, str) or code not in ERROR_CODES:
            bad()
        exit_code = data.get("exit")
        if (type(exit_code) is not int
                or exit_code not in _ALLOWED_RESPONSE_EXITS):
            bad()
    return data


def _kill_group_and_reap(proc, pgid=None):
    if pgid is not None:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass
        except Exception:
            pass
    if proc is None:
        return
    try:
        proc.wait(timeout=1.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.0)
        except Exception:
            pass


def rpc_call(command, payload, timeout_s=DEFAULT_TIMEOUT):
    """Run one request/response exchange with bounded streaming pipes."""
    argv = _safe_command(command)
    if argv is None:
        raise ReceiptError("config")
    if not isinstance(payload, dict):
        raise ReceiptError("bad_frame")
    if any(k in payload for k in ("version", "type", "req_id")):
        raise ReceiptError("bad_frame")
    req_id = secrets.token_hex(16)
    req = {"version": 1, "type": "receipt_request", "req_id": req_id}
    req.update(payload)
    _validate_request(req)
    raw = json.dumps(req, ensure_ascii=True,
                     separators=(",", ":")).encode("ascii") + b"\n"
    if len(raw) > MAX_FRAME:
        raise ReceiptError("too_large")
    try:
        timeout = max(0.2, min(float(timeout_s), 10.0))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    proc = None
    pgid = None
    sel = None
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True, bufsize=0)
        pgid = proc.pid
        sel = selectors.DefaultSelector()
        stdin_fd = proc.stdin.fileno()
        stdout_fd = proc.stdout.fileno()
        stderr_fd = proc.stderr.fileno()
        for fd in (stdin_fd, stdout_fd, stderr_fd):
            os.set_blocking(fd, False)
        sel.register(proc.stdin, selectors.EVENT_WRITE, "stdin")
        sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
        sel.register(proc.stderr, selectors.EVENT_READ, "stderr")
        in_pos = 0
        out_buf = bytearray()
        err_buf = bytearray()
        err_total = 0
        stdin_open = True
        stdout_eof = False
        stderr_eof = False
        deadline = time.monotonic() + timeout

        def _close_stdin():
            nonlocal stdin_open
            if not stdin_open:
                return
            stdin_open = False
            try:
                sel.unregister(proc.stdin)
            except Exception:
                pass
            try:
                proc.stdin.close()
            except Exception:
                pass

        while True:
            now = time.monotonic()
            if now >= deadline:
                raise ReceiptError("timeout")
            if in_pos >= len(raw):
                _close_stdin()
            if proc.poll() is not None and stdout_eof and stderr_eof:
                break
            events = sel.select(
                timeout=max(0.0, min(0.05, deadline - now)))
            for key, mask in events:
                tag = key.data
                if tag == "stdin":
                    if not stdin_open:
                        continue
                    if mask & selectors.EVENT_WRITE:
                        try:
                            n = os.write(
                                stdin_fd, raw[in_pos:in_pos + 16384])
                            in_pos += n
                        except BlockingIOError:
                            continue
                        except (BrokenPipeError, OSError):
                            in_pos = len(raw)
                    if in_pos >= len(raw):
                        _close_stdin()
                elif tag == "stdout":
                    try:
                        chunk = os.read(stdout_fd, 16384)
                    except BlockingIOError:
                        continue
                    except OSError:
                        chunk = b""
                    if not chunk:
                        stdout_eof = True
                        try:
                            sel.unregister(proc.stdout)
                        except Exception:
                            pass
                        try:
                            proc.stdout.close()
                        except Exception:
                            pass
                    else:
                        out_buf.extend(chunk)
                        if len(out_buf) > MAX_FRAME:
                            raise ReceiptError("too_large")
                else:
                    try:
                        chunk = os.read(stderr_fd, 16384)
                    except BlockingIOError:
                        continue
                    except OSError:
                        chunk = b""
                    if not chunk:
                        stderr_eof = True
                        try:
                            sel.unregister(proc.stderr)
                        except Exception:
                            pass
                        try:
                            proc.stderr.close()
                        except Exception:
                            pass
                    else:
                        err_total += len(chunk)
                        if len(err_buf) < MAX_FRAME:
                            err_buf.extend(chunk[:MAX_FRAME - len(err_buf)])
                        if err_total > 4 * MAX_FRAME:
                            raise ReceiptError("too_large")
        _close_stdin()
        rc = proc.returncode if proc.returncode is not None \
            else proc.wait(timeout=1.0)
        if rc != 0:
            raise ReceiptError("bad_rc")
        if len(out_buf) > MAX_FRAME:
            raise ReceiptError("too_large")
        if not out_buf:
            raise ReceiptError("bad_frame")
        data = _strict_json_loads(bytes(out_buf))
        _validate_response(data, req_id, req["op"])
        return data
    except ReceiptError:
        raise
    except OSError as exc:
        raise ReceiptError("io_error") from exc
    finally:
        if sel is not None:
            try:
                sel.close()
            except Exception:
                pass
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream is not None and not stream.closed:
                        stream.close()
                except Exception:
                    pass
            _kill_group_and_reap(proc, pgid)


def _receipts_dir(domain_base):
    return os.path.join(domain_base, RECEIPTS_DIR)


def _validate_receipts_dir_for_read(domain_base):
    path = _receipts_dir(domain_base)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ReceiptError("registry", "E_ROUTE_DENIED") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        raise ReceiptError("registry", "E_ROUTE_DENIED")
    return path


def _ensure_receipts_dir(domain_base):
    path = os.path.join(domain_base, RECEIPTS_DIR)
    if _validate_receipts_dir_for_read(domain_base) is not None:
        return path
    try:
        bst = os.lstat(domain_base)
    except OSError as exc:
        raise ReceiptError("registry", "E_CHANNEL_DENIED") from exc
    if (stat.S_ISLNK(bst.st_mode) or not stat.S_ISDIR(bst.st_mode)
            or bst.st_uid != os.geteuid()
            or stat.S_IMODE(bst.st_mode) != 0o700):
        raise ReceiptError("registry", "E_CHANNEL_DENIED")
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    except OSError as exc:
        raise ReceiptError("registry", "E_CHANNEL_DENIED") from exc
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise ReceiptError("registry", "E_CHANNEL_DENIED") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        raise ReceiptError("registry", "E_CHANNEL_DENIED")
    return path


def _validate_registry_entry(entry, sid):
    if not isinstance(entry, dict):
        raise ReceiptError("registry")
    if set(entry) != _ENTRY_KEYS:
        raise ReceiptError("registry")
    if entry.get("version") != 1 or isinstance(entry.get("version"), bool):
        raise ReceiptError("registry")
    if entry.get("sid") != sid or not SID_RE.fullmatch(sid):
        raise ReceiptError("registry")
    if not isinstance(entry.get("ref"), str) or not HEX32_RE.fullmatch(
            entry["ref"]):
        raise ReceiptError("registry")
    if not _safe_label(entry.get("origin_peer")):
        raise ReceiptError("registry")
    if not _bounded_str(entry.get("card_id"), 64):
        raise ReceiptError("registry")
    for key in ("target_pane", "target_label", "target_name"):
        if not _bounded_str(entry.get(key), 256):
            raise ReceiptError("registry")
    tan = entry.get("target_agent_name")
    if tan is not None and not _bounded_str(tan, 64):
        raise ReceiptError("registry")
    proc = entry.get("target_process")
    if not isinstance(proc, dict):
        raise ReceiptError("registry")
    if (not isinstance(proc.get("agent_pid"), int)
            or isinstance(proc.get("agent_pid"), bool)
            or not isinstance(proc.get("agent_start"), str)
            or not proc.get("agent_start")):
        raise ReceiptError("registry")
    dig = entry.get("target_session_digest")
    if dig is not None and (not isinstance(dig, str)
                            or not HEX64_RE.fullmatch(dig)):
        raise ReceiptError("registry")
    tid = entry.get("target_terminal_id")
    if tid is not None and not _bounded_str(tid, 256):
        raise ReceiptError("registry")
    for key in ("created", "expires_at", "updated"):
        val = entry.get(key)
        if (isinstance(val, bool) or not isinstance(val, (int, float))
                or not math.isfinite(val)):
            raise ReceiptError("registry")
    if entry.get("status") not in ("registered", "submitting", "submitted"):
        raise ReceiptError("registry")
    return entry


def read_registry(domain_base, sid):
    """Return registry entry, None only for a cleanly missing file/dir."""
    if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
        raise ReceiptError("registry")
    path_dir = _validate_receipts_dir_for_read(domain_base)
    if path_dir is None:
        return None
    path = os.path.join(path_dir, sid + ".json")
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ReceiptError("registry", "E_ROUTE_DENIED") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600
            or st.st_size > MAX_FRAME):
        raise ReceiptError("registry", "E_ROUTE_DENIED")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            raw = os.read(fd, MAX_FRAME + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise ReceiptError("registry", "E_ROUTE_DENIED") from exc
    if len(raw) > MAX_FRAME:
        raise ReceiptError("registry")
    return _validate_registry_entry(_strict_json_loads(raw), sid)


def _fsync_dir_path(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_entry_tmp(dir_path, name, entry):
    raw = json.dumps(entry, ensure_ascii=True, sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    for _ in range(16):
        tmp = os.path.join(dir_path, f".{name}.tmp.{secrets.token_hex(8)}")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            break
        except FileExistsError:
            continue
    else:
        raise ReceiptError("registry")
    try:
        written = 0
        while written < len(raw):
            written += os.write(fd, raw[written:])
        os.fsync(fd)
    finally:
        os.close(fd)
    return tmp, raw


def _remove_registry_locked_if(dir_path, sid, predicate, lock_timeout_s=5.0):
    """Remove one registry json under its lock if predicate allows.

    Returns ``"removed"``, ``"absent"``, or ``"kept"``.  The per-sid lock
    file is unlinked after the lock is released and only when the JSON was
    removed or was already absent; a kept active entry keeps its lock file.
    """
    path = os.path.join(dir_path, sid + ".json")
    lock_path = path + ".lock"
    clean_lock = False
    result = "kept"
    try:
        with _registry_lock(dir_path, sid, timeout_s=lock_timeout_s):
            try:
                st = os.lstat(path)
            except FileNotFoundError:
                clean_lock = True
                result = "absent"
            else:
                if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                        or st.st_uid != os.geteuid()
                        or stat.S_IMODE(st.st_mode) != 0o600
                        or st.st_size > MAX_FRAME):
                    raise ReceiptError("registry", "E_ROUTE_DENIED")
                with open(path, encoding="utf-8") as fh:
                    entry = _validate_registry_entry(
                        _strict_json_loads(fh.read()), sid)
                if not predicate(entry):
                    result = "kept"
                else:
                    os.remove(path)
                    try:
                        _fsync_dir_path(dir_path)
                    except OSError:
                        pass
                    clean_lock = True
                    result = "removed"
    finally:
        if clean_lock:
            try:
                os.unlink(lock_path)
            except OSError:
                pass
    return result


def _purge_expired(dir_path, keep_sid):
    purge_deadline = time.monotonic() + 0.3
    try:
        names = os.listdir(dir_path)
    except OSError:
        return
    for fn in names:
        if not fn.endswith(".json") or fn == keep_sid + ".json":
            continue
        sid = fn[:-5]
        if not SID_RE.fullmatch(sid):
            continue
        if time.monotonic() >= purge_deadline:
            break
        path = os.path.join(dir_path, fn)
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) != 0o600
                or st.st_size > MAX_FRAME):
            continue

        def _expired(entry):
            now = time.time()
            exp = entry.get("expires_at")
            status = entry.get("status")
            return (isinstance(exp, (int, float))
                    and not isinstance(exp, bool)
                    and ((status != "submitted" and exp < now - 60)
                         or (status == "submitted" and exp < now - 3600)))

        try:
            _remove_registry_locked_if(
                dir_path, sid, _expired, lock_timeout_s=0.05)
        except Exception:
            continue


def create_registry(domain_base, entry):
    """Exclusively create one registry JSON file in D/receipts."""
    sid = entry.get("sid") if isinstance(entry, dict) else None
    if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
        raise ReceiptError("registry")
    _validate_registry_entry(entry, sid)
    dir_path = _ensure_receipts_dir(domain_base)
    _purge_expired(dir_path, sid)
    final = os.path.join(dir_path, sid + ".json")
    tmp, raw = _write_entry_tmp(dir_path, sid, entry)
    linked = False
    try:
        try:
            os.link(tmp, final)
            linked = True
        except FileExistsError as exc:
            raise ReceiptError("duplicate", "E_ROUTE_DENIED") from exc
        except OSError as exc:
            raise ReceiptError("registry", "E_ROUTE_DENIED") from exc
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if linked:
        try:
            _fsync_dir_path(dir_path)
        except OSError:
            pass
    return entry


@contextlib.contextmanager
def _registry_lock(dir_path, sid, timeout_s=5.0):
    lock_path = os.path.join(dir_path, sid + ".json.lock")
    fd = None
    locked = False
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) != 0o600):
            raise ReceiptError("registry", "E_ROUTE_DENIED")
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EINTR):
                    raise ReceiptError("registry", "E_ROUTE_DENIED") from exc
                if time.monotonic() >= deadline:
                    raise ReceiptError("state", "E_ROUTE_DENIED")
                remaining = deadline - time.monotonic()
                time.sleep(min(0.05, max(0.0, remaining)))
        yield lock_path
    except ReceiptError:
        raise
    except OSError as exc:
        raise ReceiptError("registry", "E_ROUTE_DENIED") from exc
    finally:
        if fd is not None:
            if locked:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass


def cas_status(domain_base, sid, expect_status, new_status, expected_ref=None,
               extra_update=None):
    """Compare-and-set registry status under a local lock; returns new entry."""
    if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
        raise ReceiptError("registry")
    if new_status not in ("registered", "submitting", "submitted"):
        raise ReceiptError("registry")
    dir_path = _validate_receipts_dir_for_read(domain_base)
    if dir_path is None:
        raise ReceiptError("state", "E_ROUTE_DENIED")
    path = os.path.join(dir_path, sid + ".json")
    with _registry_lock(dir_path, sid):
        try:
            st = os.lstat(path)
            if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                    or st.st_uid != os.geteuid()
                    or stat.S_IMODE(st.st_mode) != 0o600
                    or st.st_size > MAX_FRAME):
                raise ReceiptError("registry", "E_ROUTE_DENIED")
            with open(path, encoding="utf-8") as fh:
                entry = _validate_registry_entry(
                    _strict_json_loads(fh.read()), sid)
        except FileNotFoundError as exc:
            raise ReceiptError("state", "E_ROUTE_DENIED") from exc
        if entry.get("status") != expect_status:
            raise ReceiptError("state", "E_ROUTE_DENIED")
        if expected_ref is not None:
            if (not isinstance(expected_ref, str)
                    or not hmac.compare_digest(entry.get("ref", ""),
                                               expected_ref)):
                raise ReceiptError("state", "E_ROUTE_DENIED")
        updated = dict(entry)
        updated["status"] = new_status
        updated["updated"] = time.time()
        if extra_update:
            for key, value in extra_update.items():
                if key in ("status", "ref", "sid"):
                    continue
                if key in _ENTRY_KEYS:
                    updated[key] = value
        _validate_registry_entry(updated, sid)
        tmp, _raw = _write_entry_tmp(dir_path, sid, updated)
        try:
            os.replace(tmp, path)
        except OSError as exc:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise ReceiptError("registry", "E_ROUTE_DENIED") from exc
        try:
            _fsync_dir_path(dir_path)
        except OSError:
            pass
        return updated


def remove_registry(domain_base, sid, expected_ref=None):
    """Remove one registry json and its lock file under the local lock."""
    if not isinstance(sid, str) or not SID_RE.fullmatch(sid):
        raise ReceiptError("registry")
    dir_path = _validate_receipts_dir_for_read(domain_base)
    if dir_path is None:
        return True

    def _remove_ok(entry):
        if expected_ref is not None:
            if (not isinstance(expected_ref, str)
                    or not hmac.compare_digest(entry.get("ref", ""),
                                               expected_ref)):
                raise ReceiptError("state", "E_ROUTE_DENIED")
        return True

    _remove_registry_locked_if(dir_path, sid, _remove_ok)
    return True


def _mode_of(h):
    try:
        return h._boundary_mode_state()[0]
    except Exception:
        return "invalid"


def _hook_path(name, trust_dir):
    p = os.path.join(trust_dir, name)
    return p


def _op_prepare(h, req):
    if _mode_of(h) != "default":
        raise ReceiptError("policy", "E_CONTRACT_INVALID", 11)
    led = h._load_module("hao_ledger", "ledger.py")
    base = led.trust_dir()
    cfg = load_pairings(base)
    origin_peer = req["origin_peer"]
    if origin_peer not in cfg["origins"]:
        raise ReceiptError("policy", "E_CHANNEL_DENIED", 11)
    sid = req["sid"]
    tdir = led.state_dir()
    if os.path.lexists(os.path.join(tdir, sid + ".json")):
        raise ReceiptError("policy", "E_ROUTE_DENIED", 11)
    pane = req["target_pane"]
    pobj, ag = h._receipt_fetch_target_live(h.run_herdr, pane)
    if pobj is None or ag is None:
        raise ReceiptError("policy", "E_TRUST_BINDING", 11)
    label = pobj.get("label")
    if not isinstance(label, str) or not label \
            or label != req["target_label"]:
        raise ReceiptError("policy", "E_TRUST_BINDING", 11)
    b = h._boundary()
    parsed = b.parse_label(label, h._roles(), "online")
    if (parsed.get("trusted") is not True
            or parsed.get("trust_state") != "active"
            or parsed.get("trust_marker") != "trusted"
            or parsed.get("name") != req["target_name"]
            or not isinstance(parsed.get("name"), str)):
        raise ReceiptError("policy", "E_TRUST_BINDING", 11)
    if "target_agent_name" in req:
        expected_agent_name = req.get("target_agent_name")
    else:
        expected_agent_name = ag.get("name")
    digest = req.get("expected_session_digest")
    if not isinstance(digest, str) or not digest:
        raise ReceiptError("policy", "E_TRUST_BINDING", 11)
    tid = req.get("expected_terminal_id")
    if not h._receipt_target_live_check(
            pobj, ag, expected_label=req["target_label"],
            expected_agent_name=expected_agent_name,
            expected_session_digest=digest,
            expected_terminal_id=tid,
            expected_label_name=req["target_name"]):
        raise ReceiptError("policy", "E_TRUST_BINDING", 11)
    kind = (ag.get("agent") if isinstance(ag.get("agent"), str)
            and ag.get("agent").strip() else "claude")
    proc = h._target_process_binding(pane, kind)
    if not isinstance(proc, dict) or not proc.get("agent_pid") \
            or not proc.get("agent_start"):
        raise ReceiptError("policy", "E_TRUST_BINDING", 11)
    now = time.time()
    expires_in = min(max(float(req["expires_in"]), 10.0), 1800.0)
    entry = {
        "version": 1, "sid": sid, "ref": req["ref"],
        "origin_peer": origin_peer, "card_id": req["card_id"],
        "target_pane": pane, "target_label": label,
        "target_name": parsed["name"],
        "target_agent_name": expected_agent_name,
        "target_process": proc,
        "target_session_digest": digest, "target_terminal_id": tid,
        "created": now, "expires_at": now + expires_in,
        "status": "registered", "updated": now,
    }
    create_registry(base, entry)
    return {"target_process": proc, "target_session_digest": digest,
            "target_terminal_id": tid, "target_label": label,
            "target_name": parsed["name"],
            "target_agent_name": expected_agent_name}


def _op_submit(h, req, expected_machine, expected_peer):
    if not _safe_label(expected_machine):
        raise ReceiptError("policy", "E_CHANNEL_DENIED", 11)
    ok, info = h._origin_receive_remote_receipt(
        sid=req["sid"], ref=req["ref"], summary=req["summary"],
        expected_peer_machine=expected_machine,
        caller_origin_peer=req.get("origin_peer"),
        expected_peer=expected_peer)
    if ok:
        if info.get("already") is True:
            return {"already": True}
        if info.get("committed") is True:
            return {"committed": True}
        raise ReceiptError("policy", "E_ROUTE_DENIED", 11)
    raise ReceiptError("policy", info.get("error_code", "E_ROUTE_DENIED"),
                       info.get("exit", 11))


def _op_verify_target(h, req):
    led = h._load_module("hao_ledger", "ledger.py")
    base = led.trust_dir()
    if _mode_of(h) != "default":
        raise ReceiptError("policy", "E_CONTRACT_INVALID", 11)
    sid = req["sid"]
    reg = read_registry(base, sid)
    if reg is None:
        raise ReceiptError("policy", "E_ROUTE_DENIED", 11)
    if not hmac.compare_digest(reg.get("ref", ""), req["ref"]):
        raise ReceiptError("policy", "E_ROUTE_DENIED", 11)
    now = time.time()
    if now >= reg.get("expires_at", 0):
        raise ReceiptError("policy", "E_ROUTE_DENIED", 11)
    pane = reg["target_pane"]
    try:
        pobj, ag = h._receipt_fetch_target_live(h.run_herdr, pane)
    except Exception:
        return {"still_same": False}
    if pobj is None or ag is None:
        return {"still_same": False}
    if not h._receipt_target_live_check(
            pobj, ag, expected_label=reg["target_label"],
            expected_agent_name=reg.get("target_agent_name"),
            expected_session_digest=reg["target_session_digest"],
            expected_terminal_id=reg["target_terminal_id"]):
        return {"still_same": False}
    kind = (ag.get("agent") if isinstance(ag.get("agent"), str)
            and ag.get("agent").strip() else "claude")
    try:
        proc = h._target_process_binding(pane, kind)
    except Exception:
        return {"still_same": False}
    if not isinstance(proc, dict) or not h._process_generation_matches(
            reg["target_process"], proc):
        return {"still_same": False}
    return {"still_same": True}


def _op_close(h, req):
    led = h._load_module("hao_ledger", "ledger.py")
    base = led.trust_dir()
    remove_registry(base, req["sid"], expected_ref=req["ref"])
    return {}


def _get_hao():
    global _HAO_CACHE
    if _HAO_CACHE is not None:
        return _HAO_CACHE
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hao")
    loader = importlib.machinery.SourceFileLoader("hao_receipt_target", path)
    mod = types.ModuleType(loader.name)
    mod.__file__ = path
    loader.exec_module(mod)
    _HAO_CACHE = mod
    return mod


def _write_response(out_stream, resp):
    text = json.dumps(resp, ensure_ascii=True,
                      separators=(",", ":")) + "\n"
    try:
        out_stream.write(text)
    except TypeError:
        out_stream.write(text.encode("ascii"))
    out_stream.flush()


def serve_loop(in_stream, out_stream, hao_mod=None, expected_peer=None,
               expected_machine=None):
    """Handle exactly one bounded JSON request line on stdio pipes."""
    try:
        h = hao_mod if hao_mod is not None else _get_hao()
        if h._pull_restricted():
            return 11
    except Exception:
        return 11
    try:
        raw = in_stream.readline(MAX_FRAME + 2)
    except Exception:
        return 2
    if not raw:
        return 2
    if isinstance(raw, str):
        try:
            raw_b = raw.encode("utf-8")
        except Exception:
            return 2
    else:
        raw_b = bytes(raw)
    if len(raw_b) > MAX_FRAME or not raw_b.endswith(b"\n"):
        return 2
    try:
        req = _strict_json_loads(raw_b)
    except ReceiptError:
        return 2
    req_id = req.get("req_id") if isinstance(req.get("req_id"), str) else ""
    try:
        _validate_request(req)
    except ReceiptError:
        _write_response(out_stream, _fixed_response(
            req_id, False, {"error_code": "E_CHANNEL_DENIED", "exit": 11}))
        return 2
    if expected_peer is not None and req.get("peer") != expected_peer:
        _write_response(out_stream, _fixed_response(
            req.get("req_id"), False,
            {"error_code": "E_CHANNEL_DENIED", "exit": 11}))
        return 0
    try:
        h = hao_mod if hao_mod is not None else _get_hao()
        op = req["op"]
        if op == "prepare":
            fields = _op_prepare(h, req)
        elif op == "submit":
            fields = _op_submit(h, req, expected_machine, expected_peer)
        elif op == "verify_target":
            fields = _op_verify_target(h, req)
        else:
            fields = _op_close(h, req)
        _write_response(out_stream, _fixed_response(
            req.get("req_id"), True, fields))
        return 0
    except ReceiptError as exc:
        _write_response(out_stream, _fixed_response(
            req.get("req_id"), False,
            {"error_code": exc.code, "exit": exc.exit_code}))
        return 0
    except Exception:
        _write_response(out_stream, _fixed_response(
            req.get("req_id"), False,
            {"error_code": "E_CHANNEL_DENIED", "exit": 8}))
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="receipt.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("serve")
    sp.add_argument("--trust-dir", required=True)
    sp.add_argument("--state-dir", required=True)
    sp.add_argument("--peer", required=True)
    sp.add_argument("--machine", default=None)
    sp.add_argument("--domain", default="local")
    args = parser.parse_args(argv)
    os.environ["HAO_TRUST_DIR"] = args.trust_dir
    os.environ["HAO_STATE_DIR"] = args.state_dir
    os.environ["HAO_TRUST_DOMAIN"] = args.domain
    machine = None if args.machine in (None, "", "-") else args.machine
    return serve_loop(sys.stdin, sys.stdout, hao_mod=None,
                      expected_peer=args.peer, expected_machine=machine)


if __name__ == "__main__":
    raise SystemExit(main())
