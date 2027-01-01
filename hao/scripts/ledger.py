"""hao — tiered agent collaboration CLI: per-shortid locked task ledger.

Best-effort coordination cache. Names are zero-registry (pane labels);
this ledger only tracks in-flight task state for wait/cancel/wake/result.
All writes are fresh read-modify-write field merges under a per-shortid lock.

The ledger is runtime-only: it lives in a system temporary directory, only
exists while tasks do, and is removed as soon as a waiter/result consumes it.
The state directory is resolved per call (env changes take effect immediately).
"""
import base64
import contextlib
import contextvars
import errno
import fcntl
import hashlib
import hmac
import json
import math
import os
import re
import copy
import shutil
import stat
import sys
import secrets
import signal
import tempfile
import threading
import time

SHORTID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")


def default_state_dir_without_env():
    """Default state dir when HAO_STATE_DIR is unset (pure local)."""
    if sys.platform.startswith("linux") and os.environ.get("XDG_RUNTIME_DIR"):
        return os.path.join(os.environ["XDG_RUNTIME_DIR"], "hao", "tasks")
    uid = getattr(os, "getuid", lambda: "user")()
    return os.path.join(tempfile.gettempdir(), f"hao-{uid}", "tasks")


def state_dir():
    override = os.environ.get("HAO_STATE_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return default_state_dir_without_env()


LOC_POINTER_PREFIX = ".loc-"


def _is_safe_owned_private_dir(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return False
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return False
    return stat.S_IMODE(st.st_mode) == 0o700


def _loc_pointer_path(shortid):
    if not isinstance(shortid, str) or not SHORTID_RE.match(shortid):
        return None
    return os.path.join(default_state_dir_without_env(),
                        LOC_POINTER_PREFIX + shortid)


def write_locator_pointer(shortid, ledger_dir):
    """Best-effort 0600 pointer in default dir when ledger_dir is non-default."""
    ptr = _loc_pointer_path(shortid)
    if ptr is None:
        return False
    src = os.path.realpath(ledger_dir)
    if src == os.path.realpath(default_state_dir_without_env()):
        return False
    tmp = None
    try:
        d = os.path.dirname(ptr)
        made_d = not os.path.lexists(d)
        if made_d:
            os.makedirs(d, mode=0o700, exist_ok=True)
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass
        if not _is_safe_owned_private_dir(d):
            return False
        raw = json.dumps({"shortid": shortid, "dir": src}).encode("utf-8")
        tmp = f"{ptr}.tmp.{os.getpid()}.{os.urandom(4).hex()}"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fd = None
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            if fd is not None:
                os.close(fd)
        os.link(tmp, ptr)
        return True
    except Exception:
        return False
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def remove_locator_pointer(shortid):
    ptr = _loc_pointer_path(shortid)
    if ptr is None:
        return
    try:
        os.unlink(ptr)
    except OSError:
        pass


def read_locator_target(shortid):
    """Read a verified pointer target dir (0600 owner file in 0700 owner dir)."""
    ptr = _loc_pointer_path(shortid)
    if ptr is None:
        return None
    fd = None
    try:
        d = os.path.dirname(ptr)
        if not _is_safe_owned_private_dir(d):
            return None
        fd = os.open(ptr, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
                or (hasattr(os, "getuid") and st.st_uid != os.getuid())
                or stat.S_IMODE(st.st_mode) != 0o600 or st.st_size > 4096):
            return None
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(4097)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or data.get("shortid") != shortid:
            return None
        target = data.get("dir")
        if not isinstance(target, str) or not os.path.isabs(target):
            return None
        real_t = os.path.realpath(target)
        if not _is_safe_owned_private_dir(real_t):
            return None
        return real_t
    except Exception:
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def pane_result_path(pane):
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", pane or "")
    base = os.path.join(os.path.dirname(state_dir()), "results")
    os.makedirs(base, mode=0o700, exist_ok=True)
    return os.path.join(base, safe + ".md")


def _path(shortid):
    if not SHORTID_RE.match(shortid or ""):
        raise ValueError(f"invalid shortid: {shortid!r}")
    return os.path.join(state_dir(), shortid + ".json")


def _ensure_dir():
    base = state_dir()
    parent = os.path.dirname(base)
    parent_existed = os.path.isdir(parent)
    os.makedirs(base, mode=0o700, exist_ok=True)
    parents = [parent] if (not parent_existed
                           or os.path.basename(parent).startswith("hao")) else []
    for path in [base] + parents:
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    return base


def _is_private_0700_dir(st):
    """Shared private directory predicate: non-symlink dir, euid, exact 0700."""
    return (st is not None
            and stat.S_ISDIR(st.st_mode)
            and not stat.S_ISLNK(st.st_mode)
            and st.st_uid == os.geteuid()
            and stat.S_IMODE(st.st_mode) == 0o700)


def _task_dir_mode_ok(st, private_required):
    if st is None:
        return False
    if private_required:
        return _is_private_0700_dir(st)
    return (stat.S_ISDIR(st.st_mode)
            and not stat.S_ISLNK(st.st_mode)
            and st.st_uid == os.geteuid()
            and (stat.S_IMODE(st.st_mode) & 0o022) == 0)


def ensure_task_dir(private=False):
    """Create or verify the task directory before a write reservation lock.

    Missing directories (including missing parents) are created at 0700
    without chmodding pre-existing ancestors or directories.  By default an
    existing task directory must be a real directory owned by euid and not
    group or world writable; paired remote paths require exact private 0700
    via ``private=True``.  Pre-existing directories are never chmodded.
    """
    base = state_dir()
    if not isinstance(base, str) or not os.path.isabs(base):
        raise OSError("task ledger dir invalid")
    try:
        st = os.lstat(base)
    except FileNotFoundError:
        st = None
    except OSError as exc:
        raise OSError("task ledger dir unreadable") from exc
    if st is not None:
        if not _task_dir_mode_ok(st, private):
            raise OSError("task ledger dir permissions"
                          if private else "task ledger dir unsafe")
        return base
    missing = []
    cur = base
    while True:
        try:
            os.lstat(cur)
        except FileNotFoundError:
            missing.append(cur)
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
            continue
        except OSError as exc:
            raise OSError("task ledger dir unreadable") from exc
        break
    try:
        for d in reversed(missing):
            created = False
            try:
                os.mkdir(d, 0o700)
                created = True
            except FileExistsError:
                pass
            dst = os.lstat(d)
            if (stat.S_ISLNK(dst.st_mode) or not stat.S_ISDIR(dst.st_mode)
                    or dst.st_uid != os.geteuid()):
                raise OSError("task ledger dir unsafe")
            if created:
                os.chmod(d, 0o700)
            elif not _task_dir_mode_ok(dst, private):
                raise OSError("task ledger dir permissions"
                              if private else "task ledger dir unsafe")
    except OSError:
        raise
    except Exception as exc:
        raise OSError("task ledger dir create failed") from exc
    st = os.lstat(base)
    if not _task_dir_mode_ok(st, private):
        raise OSError("task ledger dir permissions"
                      if private else "task ledger dir unsafe")
    return base


def _remove(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def _cancelled_ts(rec):
    vals = [v for v in (rec.get("cancelled_at"), rec.get("updated")) if v]
    return min(vals) if vals else 0


def _remove_tree(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
            return True
    except OSError:
        pass
    return False


class ProtectedConflict(Exception):
    """An active protected task already owns the target pane."""

    def __init__(self, shortid=None):
        self.shortid = shortid
        super().__init__(shortid or "protected_conflict")


class EgressBusy(Exception):
    """The egress recipient is busy or already owns an active task."""


class EgressTransport(Exception):
    """Transport failure while preparing an egress reservation."""

    def __init__(self, rc, message=""):
        self.rc = rc
        self.message = message
        super().__init__(message or f"egress transport failure {rc}")


class EgressStateError(Exception):
    """The session-temporary egress state is unreadable or corrupt."""


EGRESS_STATE_NAME = ".boundary-egress"


def _is_protected_rec(rec):
    if not isinstance(rec, dict):
        return False
    return (rec.get("boundary_version") is not None
            or rec.get("protected") is True
            or rec.get("classification") == "sensitive")


def _is_controlled_rec(rec):
    return isinstance(rec, dict) and (
        rec.get("record_kind") in ("trusted_peer", "cross_tier_downlink")
        or rec.get("egress_kind") in ("card", "release", "sensitive")
        or _is_protected_rec(rec)
    )


def _flock_ex_bounded(fd, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EINTR):
                raise
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("ledger lock timeout")
            time.sleep(min(0.05, left))


class ControlledTransitionError(Exception):
    """A controlled ledger transition was rejected (fixed safe metadata)."""

    def __init__(self, exit_code, code="E_ROUTE_DENIED", reason=""):
        super().__init__(reason or code)
        self.exit_code = int(exit_code)
        self.code = code
        self.reason = reason


def _controlled_expired_running(rec, now=None):
    """True for an expired running default controlled record."""
    if not isinstance(rec, dict):
        return False
    if rec.get("record_kind") not in ("trusted_peer", "cross_tier_downlink"):
        return False
    if rec.get("status") != "running":
        return False
    expires = rec.get("expires_at")
    if (isinstance(expires, bool) or not isinstance(expires, (int, float))
            or not math.isfinite(expires)):
        return False
    ts = time.time() if now is None else now
    return ts >= expires


def _record_occupies_seat(rec):
    """True while a record still owns its target seat.

    A one-way completion marks ``release_pending`` before writing done and
    only frees the seat when the record is actually deleted; a failed
    release stays running with ``release_failed`` so dispatch keeps
    rejecting the seat.
    """
    if not isinstance(rec, dict):
        return False
    if _controlled_expired_running(rec):
        return False
    return (rec.get("status") == "running"
            or rec.get("release_pending") is True
            or rec.get("release_failed") is True)


def _same_machine(rec, machine, machine_match=None, target_machine=False):
    """Compare one record's machine field with the requested selector."""
    if target_machine:
        stored = rec.get("target_machine", rec.get("machine")) or None
    else:
        stored = rec.get("machine", rec.get("target_machine")) or None
    if machine_match is not None:
        return bool(machine_match(stored))
    return stored == (machine or None)


_PROTECTED_FORBIDDEN = frozenset({
    "prompt", "summary", "result_path", "tail", "screen", "last_line",
    "matched_line", "crc32hex8", "lines", "bytes", "crc",
})


def _boundary_lock(base, timeout=5.0):
    path = os.path.join(base, ".boundary.lock")
    lf = open(path, "a+")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    deadline = time.time() + timeout
    while True:
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lf
        except OSError:
            if time.time() >= deadline:
                lf.close()
                raise TimeoutError("protected ledger lock timeout")
            time.sleep(0.05)


def _unlock(lf):
    try:
        fcntl.flock(lf, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        lf.close()
    except OSError:
        pass


def _egress_path():
    return os.path.join(trust_dir(), EGRESS_STATE_NAME)


def _read_egress_state(base):
    path = os.path.join(base, EGRESS_STATE_NAME)
    if not os.path.lexists(path):
        return {}
    try:
        st = os.lstat(path)
        if (not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)
                or stat.S_IMODE(st.st_mode) != 0o600):
            raise EgressStateError("egress state permissions")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except EgressStateError:
        raise
    except Exception as exc:
        raise EgressStateError(f"egress state unreadable: {exc}")
    if not isinstance(data, dict):
        raise EgressStateError("egress state type")
    return data


def _write_json_atomic(path, obj, sync=True):
    tmp = path + ".tmp"
    data = json.dumps(obj, ensure_ascii=True, separators=(",", ":"))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        raw = data.encode("ascii")
        written = 0
        while written < len(raw):
            written += os.write(fd, raw[written:])
        if sync:
            os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _write_egress_state(base, state, sync=True):
    _write_json_atomic(os.path.join(base, EGRESS_STATE_NAME), state, sync=sync)
    if sync:
        dfd = None
        try:
            dfd = os.open(base, os.O_RDONLY)
            os.fsync(dfd)
        except OSError as exc:
            raise EgressStateError(
                f"egress state directory sync failed: {exc}") from exc
        finally:
            if dfd is not None:
                try:
                    os.close(dfd)
                except OSError:
                    pass
    if isinstance(state, dict) and isinstance(state.get("config"), dict):
        try:
            mark_enhanced_required()
        except Exception as exc:
            raise EgressStateError(
                f"egress enhanced latch failed: {exc}") from exc


TRUST_BINDINGS_NAME = ".trust-bindings"
TRUST_PENDING_PREFIX = ".trust-pending."
TRUST_REVOKED_NAME = ".trust-revoked"
DOMAIN_MANIFEST_NAME = ".domain"
TRUST_ORIGINS_DIR = "receipt-origins"
TRUST_BINDINGS_TXN_NAME = ".bindings-txn.json"
RECEIPT_OCCUPANCY_DIR = "receipt-occupancy"
LOCAL_SEAT_MACHINE_KEY = "local-seat-internal"
_OCCUPANCY_LOCK_NAME = ".occupancy.lock"
_OCCUPANCY_LOCK_TIMEOUT = 3.0
_BINDINGS_TXN_MAX_BYTES = 8 * 1024 * 1024
_TRUST_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_TRUST_GRANT_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_ORIGIN_SID_RE = re.compile(r"^[0-9a-f]{12}$")
_TRUST_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


class TrustBindingError(Exception):
    """The trust binding table is missing required shape or unreadable."""


class TrustBindingWriteError(Exception):
    """The trust binding table could not be replaced."""


class TrustBindingWriteUncertain(TrustBindingWriteError):
    """The replacement happened, but directory sync failed."""


_REVOCATION_ACTIVE = contextvars.ContextVar("hao_trust_revocation",
                                            default=False)


@contextlib.contextmanager
def revocation_transaction():
    """Mark the enclosed binding transaction as a grant revocation.

    Revocation entry points wrap their table write/removal so removed grant
    ids are tombstoned inside the same transaction before the journal is
    unlinked.  Crash recovery derives the same tombstone set from the
    validated journal tables regardless of this scope.
    """
    token = _REVOCATION_ACTIVE.set(True)
    try:
        yield
    finally:
        _REVOCATION_ACTIVE.reset(token)


def domain_name():
    raw = os.environ.get("HAO_TRUST_DOMAIN", "local")
    if not isinstance(raw, str) or not _TRUST_DOMAIN_RE.fullmatch(raw):
        raise TrustBindingError("invalid trust domain")
    return raw


def trust_root_base():
    override = os.environ.get("HAO_TRUST_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg and os.path.isabs(xdg):
        base = xdg
    else:
        home = os.environ.get("HOME")
        if not isinstance(home, str) or not home or not os.path.isabs(home):
            raise TrustBindingError("invalid trust root")
        base = os.path.join(home, ".local", "state")
    return os.path.join(base, "hao", "trust-domains")


def trust_dir():
    return os.path.join(trust_root_base(), domain_name())


ENHANCED_REQUIRED_NAME = ".enhanced-required"


def control_dir():
    """Return the domain-scoped control state directory (pure path)."""
    return trust_dir()


def _control_write_dir():
    """Create and return the verified domain control directory."""
    base = _ensure_trust_dir()
    ensure_domain_manifest(base)
    return base


def _trust_dir_lstat(base=None):
    base = trust_dir() if base is None else base
    try:
        dst = os.lstat(base)
    except FileNotFoundError:
        return None
    except Exception as exc:
        raise TrustBindingError(
            "trust binding directory unreadable") from exc
    if (stat.S_ISLNK(dst.st_mode) or not stat.S_ISDIR(dst.st_mode)
            or dst.st_uid != os.geteuid()
            or stat.S_IMODE(dst.st_mode) != 0o700):
        raise TrustBindingError("trust binding directory permissions")
    return dst


def _read_trust_private_json(path, label):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except Exception as exc:
        raise TrustBindingError(f"trust {label} unreadable") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600):
        raise TrustBindingError(f"trust {label} permissions")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle,
                             object_pairs_hook=_trust_binding_pairs)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError(f"trust {label} unreadable") from exc


def _validate_domain_manifest(data, name):
    if not isinstance(data, dict):
        raise TrustBindingError("trust domain manifest type")
    if not set(data) <= {"version", "domain_id", "name", "table_seal"}:
        raise TrustBindingError("trust domain manifest fields")
    if (data.get("version") != 1
            or isinstance(data.get("version"), bool)):
        raise TrustBindingError("trust domain manifest version")
    domain_id = data.get("domain_id")
    if (not isinstance(domain_id, str)
            or not _TRUST_GRANT_ID_RE.fullmatch(domain_id)):
        raise TrustBindingError("trust domain manifest id")
    if data.get("name") != name:
        raise TrustBindingError("trust domain manifest name")
    if "table_seal" in data:
        seal = data.get("table_seal")
        if not isinstance(seal, str) or not _TRUST_HEX64_RE.fullmatch(seal):
            raise TrustBindingError("trust domain manifest seal")
    return domain_id


def _read_domain_manifest(base, name):
    data = _read_trust_private_json(
        os.path.join(base, DOMAIN_MANIFEST_NAME), "domain manifest")
    if data is None:
        return None
    _validate_domain_manifest(data, name)
    return data


def _table_seal(domain_id, raw):
    return hashlib.sha256(
        domain_id.encode("ascii") + b"\n" + raw).hexdigest()


def _write_domain_manifest(base, manifest, name, sync_dir=True):
    _validate_domain_manifest(manifest, name)
    path = os.path.join(base, DOMAIN_MANIFEST_NAME)
    raw = json.dumps(manifest, ensure_ascii=True, sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    tmp = None
    fd = None
    replaced = False
    try:
        tmp, fd = _trust_json_tmp(base, DOMAIN_MANIFEST_NAME)
        _trust_write_all(fd, raw)
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(tmp, path)
        replaced = True
        tmp = None
    except Exception as exc:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None and not replaced:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if isinstance(exc, TrustBindingError):
            raise
        raise TrustBindingWriteError(
            "trust domain manifest write failed") from exc
    except BaseException:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None and not replaced:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise
    if sync_dir:
        try:
            _fsync_dir(base)
        except Exception as exc:
            raise TrustBindingWriteUncertain(
                "trust domain manifest directory sync failed") from exc


def trust_domain_id():
    name = domain_name()
    base = os.path.join(trust_root_base(), name)
    if _trust_dir_lstat(base) is None:
        return None
    data = _read_domain_manifest(base, name)
    if data is None:
        return None
    return _validate_domain_manifest(data, name)


def _validate_revoked_table(data):
    if not isinstance(data, dict):
        raise TrustBindingError("trust revoked table type")
    if (data.get("version") != 1
            or isinstance(data.get("version"), bool)):
        raise TrustBindingError("trust revoked version")
    revoked = data.get("revoked")
    if not isinstance(revoked, list):
        raise TrustBindingError("trust revoked list")
    out = set()
    for gid in revoked:
        if (not isinstance(gid, str)
                or not _TRUST_GRANT_ID_RE.fullmatch(gid)):
            raise TrustBindingError("trust revoked grant id")
        out.add(gid)
    return out


def revoked_grant_ids():
    base = trust_dir()
    if _trust_dir_lstat(base) is None:
        return set()
    data = _read_trust_private_json(
        os.path.join(base, TRUST_REVOKED_NAME), "revoked table")
    if data is None:
        return set()
    return _validate_revoked_table(data)


def is_grant_revoked(grant_id):
    if (not isinstance(grant_id, str)
            or not _TRUST_GRANT_ID_RE.fullmatch(grant_id)):
        return False
    return grant_id in revoked_grant_ids()


def _trust_json_tmp(base, name):
    for _ in range(16):
        candidate = os.path.join(
            base, f"{name}.tmp.{secrets.token_hex(8)}")
        try:
            fd = os.open(candidate,
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            return candidate, fd
        except FileExistsError:
            continue
    raise TrustBindingWriteError("trust binding temp allocation")


def _trust_write_all(fd, raw):
    written = 0
    while written < len(raw):
        written += os.write(fd, raw[written:])


def _ensure_trust_dir():
    """Create the verified 0700 trust domain directory; never symlinks."""
    try:
        target = trust_dir()
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingWriteError(
            "trust binding directory unreadable") from exc
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        st = None
    except Exception as exc:
        raise TrustBindingWriteError(
            "trust binding directory unreadable") from exc
    if st is not None:
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
                or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) != 0o700):
            raise TrustBindingWriteError(
                "trust binding directory permissions")
        return target
    missing = []
    cur = target
    while True:
        try:
            pst = os.lstat(cur)
        except FileNotFoundError:
            missing.append(cur)
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
            continue
        except Exception as exc:
            raise TrustBindingWriteError(
                "trust binding directory unreadable") from exc
        if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
            raise TrustBindingWriteError(
                "trust binding directory permissions")
        break
    try:
        for d in reversed(missing):
            created = False
            try:
                os.mkdir(d, 0o700)
                created = True
            except FileExistsError:
                pass
            st = os.lstat(d)
            if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
                    or st.st_uid != os.geteuid()):
                raise TrustBindingWriteError(
                    "trust binding directory permissions")
            if stat.S_IMODE(st.st_mode) != 0o700:
                if created:
                    os.chmod(d, 0o700)
                else:
                    raise TrustBindingWriteError(
                        "trust binding directory permissions")
    except TrustBindingWriteError:
        raise
    except Exception as exc:
        raise TrustBindingWriteError(
            "trust binding directory create failed") from exc
    return target


def ensure_domain_manifest(base=None):
    base = _trust_binding_write_dir() if base is None else base
    name = domain_name()
    path = os.path.join(base, DOMAIN_MANIFEST_NAME)
    existing = _read_trust_private_json(path, "domain manifest")
    if existing is not None:
        return _validate_domain_manifest(existing, name)
    manifest = {"version": 1, "domain_id": secrets.token_hex(16),
                "name": name}
    raw = json.dumps(manifest, ensure_ascii=True, sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    tmp = None
    fd = None
    try:
        tmp, fd = _trust_json_tmp(base, DOMAIN_MANIFEST_NAME)
        _trust_write_all(fd, raw)
        os.fsync(fd)
        os.close(fd)
        fd = None
        while True:
            try:
                os.link(tmp, path)
                break
            except FileExistsError:
                existing = _read_trust_private_json(path, "domain manifest")
                if existing is None:
                    raise TrustBindingError(
                        "trust domain manifest unreadable")
                return _validate_domain_manifest(existing, name)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingWriteError(
            "trust domain manifest write failed") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return manifest["domain_id"]


def record_revoked_grant(grant_id):
    if (not isinstance(grant_id, str)
            or not _TRUST_GRANT_ID_RE.fullmatch(grant_id)):
        raise TrustBindingError("invalid revoked grant id")
    base = _trust_binding_write_dir()
    ensure_domain_manifest(base)
    path = os.path.join(base, TRUST_REVOKED_NAME)
    existing = _read_trust_private_json(path, "revoked table")
    revoked = (_validate_revoked_table(existing)
               if existing is not None else set())
    revoked.add(grant_id)
    out = {"version": 1, "revoked": sorted(revoked)}
    raw = json.dumps(out, ensure_ascii=True, sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    tmp = None
    fd = None
    replaced = False
    try:
        tmp, fd = _trust_json_tmp(base, TRUST_REVOKED_NAME)
        _trust_write_all(fd, raw)
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(tmp, path)
        replaced = True
        tmp = None
    except Exception as exc:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None and not replaced:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if isinstance(exc, TrustBindingError):
            raise
        raise TrustBindingWriteError("trust revoked table write failed") from exc
    try:
        _fsync_dir(base)
    except Exception as exc:
        raise TrustBindingWriteUncertain(
            "trust revoked table directory sync failed") from exc


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def mark_enhanced_required():
    """Write the single-purpose enhanced activation latch in D."""
    base = _control_write_dir()
    path = os.path.join(base, ENHANCED_REQUIRED_NAME)
    raw = json.dumps({"mode": "enhanced"}, ensure_ascii=True,
                     sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    tmp = None
    fd = None
    replaced = False
    try:
        tmp, fd = _trust_json_tmp(base, ENHANCED_REQUIRED_NAME)
        _trust_write_all(fd, raw)
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(tmp, path)
        replaced = True
        tmp = None
    except Exception as exc:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None and not replaced:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if isinstance(exc, TrustBindingError):
            raise
        raise TrustBindingWriteError(
            "enhanced required latch write failed") from exc
    try:
        _fsync_dir(base)
    except Exception as exc:
        raise TrustBindingWriteUncertain(
            "enhanced required latch directory sync failed") from exc


def enhanced_required():
    """Return True iff the enhanced latch exists and is strictly valid."""
    try:
        base = trust_dir()
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError(
            "trust binding directory unreadable") from exc
    if _trust_dir_lstat(base) is None:
        return False
    path = os.path.join(base, ENHANCED_REQUIRED_NAME)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except Exception as exc:
        raise TrustBindingError(
            "enhanced required latch unreadable") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600):
        raise TrustBindingError("enhanced required latch permissions")
    data = _read_trust_private_json(path, "enhanced required latch")
    if data != {"mode": "enhanced"}:
        raise TrustBindingError("enhanced required latch shape")
    return True


def _trust_binding_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise TrustBindingError("duplicate key in trust bindings")
        out[key] = value
    return out


def _valid_trust_hex(value):
    return isinstance(value, str) and bool(_TRUST_HEX64_RE.fullmatch(value))


def _validate_trust_binding_record(key, rec):
    if not isinstance(rec, dict):
        raise TrustBindingError("trust binding record type")
    required = ("grant_id", "machine", "pane_id", "name", "role",
                "agent_kind", "anchor_kind", "session", "terminal",
                "granted_by", "granted_at")
    if any(field not in rec for field in required):
        raise TrustBindingError("trust binding record fields")
    grant_id = rec["grant_id"]
    if not isinstance(grant_id, str) or not _TRUST_GRANT_ID_RE.fullmatch(
            grant_id):
        raise TrustBindingError("trust binding grant id")
    machine = rec["machine"]
    pane_id = rec["pane_id"]
    if not isinstance(machine, str) or not machine:
        raise TrustBindingError("trust binding machine")
    if machine != "local":
        if (not machine.startswith("machine:")
                or len(machine) <= len("machine:")
                or "|" in machine):
            raise TrustBindingError("trust binding machine")
    if not isinstance(pane_id, str) or not pane_id.strip() or "|" in pane_id:
        raise TrustBindingError("trust binding pane")
    if not isinstance(key, str) or key != f"{machine}|{pane_id}":
        raise TrustBindingError("trust binding key mismatch")
    for field in ("name", "role", "agent_kind", "granted_by", "granted_at"):
        value = rec[field]
        if not isinstance(value, str) or not value.strip():
            raise TrustBindingError("trust binding field type")
    anchor = rec["anchor_kind"]
    if anchor not in ("session", "terminal"):
        raise TrustBindingError("trust binding anchor kind")
    session = rec["session"]
    if anchor == "session":
        if not isinstance(session, dict):
            raise TrustBindingError("trust binding session type")
        for field in ("agent", "kind", "source", "value"):
            if field not in session:
                raise TrustBindingError("trust binding session fields")
        if session["kind"] not in ("id", "path"):
            raise TrustBindingError("trust binding session kind")
        for field in ("agent", "source"):
            value = session[field]
            if not isinstance(value, str) or not value.strip():
                raise TrustBindingError("trust binding session field type")
        if not _valid_trust_hex(session["value"]):
            raise TrustBindingError("trust binding session digest")
    elif session is not None:
        raise TrustBindingError("trust binding terminal session")
    terminal = rec["terminal"]
    if terminal is not None and not _valid_trust_hex(terminal):
        raise TrustBindingError("trust binding terminal digest")
    if anchor == "terminal" and terminal is None:
        raise TrustBindingError("trust binding terminal missing")
    if (anchor == "session" and session["kind"] == "path"
            and terminal is None):
        raise TrustBindingError("trust binding path terminal missing")
    if "pending_cleanup" in rec and not isinstance(
            rec["pending_cleanup"], bool):
        raise TrustBindingError("trust binding cleanup flag")
    return rec


def _validate_trust_bindings_table(data):
    if not isinstance(data, dict):
        raise TrustBindingError("trust binding table type")
    if (not isinstance(data.get("schema_version"), int)
            or isinstance(data.get("schema_version"), bool)
            or data.get("schema_version") != 1):
        raise TrustBindingError("trust binding schema")
    salt = data.get("salt")
    if not _valid_trust_hex(salt):
        raise TrustBindingError("trust binding salt")
    bindings = data.get("bindings")
    if not isinstance(bindings, dict):
        raise TrustBindingError("trust binding bindings type")
    for key, record in bindings.items():
        if not isinstance(key, str):
            raise TrustBindingError("trust binding key type")
        _validate_trust_binding_record(key, record)
    return data


def _raw_fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def confirm_state_dir_sync():
    """Re-fsync the current task directory after a possibly unconfirmed replace."""
    dfd = None
    try:
        base = state_dir()
        dfd = os.open(base, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        os.fsync(dfd)
        return True
    except Exception:
        return False
    finally:
        if dfd is not None:
            try:
                os.close(dfd)
            except OSError:
                pass


def _raw_atomic_write_file(dir_path, filename, raw_bytes):
    """Low-level atomic replace helper used by journal and rollback paths."""
    if not isinstance(raw_bytes, (bytes, bytearray)):
        raise TrustBindingWriteError("trust binding raw write type")
    raw = bytes(raw_bytes)
    path = os.path.join(dir_path, filename)
    tmp = None
    fd = None
    replaced = False
    try:
        for _ in range(16):
            cand = os.path.join(
                dir_path, f".{filename}.tmp.{secrets.token_hex(8)}")
            try:
                fd = os.open(
                    cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                    | getattr(os, "O_NOFOLLOW", 0), 0o600)
                tmp = cand
                break
            except FileExistsError:
                continue
        if tmp is None or fd is None:
            raise TrustBindingWriteError("trust binding temp allocation")
        _trust_write_all(fd, raw)
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(tmp, path)
        replaced = True
        tmp = None
    except Exception as exc:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None and not replaced:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if isinstance(exc, TrustBindingWriteError):
            raise
        raise TrustBindingWriteError("trust binding raw write failed") from exc
    except BaseException:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None and not replaced:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise
    try:
        _raw_fsync_dir(dir_path)
    except OSError as exc:
        raise TrustBindingWriteError(
            "trust binding raw directory sync failed") from exc


def _read_private_raw_file(path, label, max_bytes=8 * 1024 * 1024):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except Exception as exc:
        raise TrustBindingError(f"trust {label} unreadable") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600):
        raise TrustBindingError(f"trust {label} permissions")
    if st.st_size > max_bytes:
        raise TrustBindingError(f"trust {label} unreadable")
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        fst = os.fstat(fd)
        if (not stat.S_ISREG(fst.st_mode)
                or fst.st_uid != os.geteuid()
                or stat.S_IMODE(fst.st_mode) != 0o600):
            raise TrustBindingError(f"trust {label} permissions")
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(max_bytes + 1)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError(f"trust {label} unreadable") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if len(raw) > max_bytes:
        raise TrustBindingError(f"trust {label} unreadable")
    return raw


def _occupancy_key(machine_id, target_pane):
    if (not isinstance(machine_id, str) or not machine_id
            or not isinstance(target_pane, str) or not target_pane):
        return None
    return hashlib.sha256(
        (machine_id + "\n" + target_pane).encode("utf-8")).hexdigest()


def _ensure_occupancy_dir():
    """Return the verified 0700 domain occupancy directory, creating it."""
    base = trust_dir()
    try:
        st = os.lstat(base)
    except OSError as exc:
        raise ControlledTransitionError(
            8, "E_ROUTE_DENIED", "bad_record") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        raise ControlledTransitionError(
            8, "E_ROUTE_DENIED", "bad_record")
    path = os.path.join(base, RECEIPT_OCCUPANCY_DIR)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise ControlledTransitionError(
                8, "E_ROUTE_DENIED", "bad_record") from exc
        try:
            st = os.lstat(path)
        except OSError as exc:
            raise ControlledTransitionError(
                8, "E_ROUTE_DENIED", "bad_record") from exc
    except OSError as exc:
        raise ControlledTransitionError(
            8, "E_ROUTE_DENIED", "bad_record") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        raise ControlledTransitionError(
            8, "E_ROUTE_DENIED", "bad_record")
    return path


@contextlib.contextmanager
def _occupancy_lock(dir_path, timeout=None):
    """Leaf mutex for domain receipt occupancy records (never unlinked)."""
    lock_path = os.path.join(dir_path, _OCCUPANCY_LOCK_NAME)
    fd = None
    locked = False
    try:
        try:
            fd = os.open(
                lock_path, os.O_RDWR | os.O_CREAT
                | getattr(os, "O_NOFOLLOW", 0), 0o600)
            fst = os.fstat(fd)
            if (not stat.S_ISREG(fst.st_mode)
                    or fst.st_uid != os.geteuid()
                    or stat.S_IMODE(fst.st_mode) != 0o600):
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "bad_record")
            limit = _OCCUPANCY_LOCK_TIMEOUT if timeout is None else timeout
            deadline = time.monotonic() + limit
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError as exc:
                    if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK,
                                     errno.EACCES):
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise ControlledTransitionError(
                                8, "E_ROUTE_DENIED", "busy") from exc
                        time.sleep(min(0.01, remaining))
                        continue
                    if exc.errno == errno.EINTR:
                        if time.monotonic() >= deadline:
                            raise ControlledTransitionError(
                                8, "E_ROUTE_DENIED", "busy") from exc
                        continue
                    raise ControlledTransitionError(
                        8, "E_ROUTE_DENIED", "bad_record") from exc
        except ControlledTransitionError:
            raise
        except OSError as exc:
            raise ControlledTransitionError(
                8, "E_ROUTE_DENIED", "bad_record") from exc
        yield lock_path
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


def _occupancy_owner_terminal(entry):
    """Read-only check whether an occupancy owner task is releasable."""
    old_dir = entry.get("ledger_dir")
    old_sid = entry.get("sid")
    if (not isinstance(old_dir, str) or not old_dir
            or not os.path.isabs(old_dir) or "\x00" in old_dir
            or not isinstance(old_sid, str) or not old_sid
            or not re.fullmatch(r"[0-9a-f]{12,64}", old_sid)):
        return False
    try:
        dst = os.lstat(old_dir)
    except OSError:
        return False
    if (stat.S_ISLNK(dst.st_mode) or not stat.S_ISDIR(dst.st_mode)
            or dst.st_uid != os.geteuid()
            or stat.S_IMODE(dst.st_mode) != 0o700):
        return False
    path = os.path.join(old_dir, old_sid + ".json")
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        try:
            if os.path.realpath(old_dir) == os.path.realpath(
                    default_state_dir_without_env()):
                return False
        except Exception:
            return False
        return True
    except OSError:
        return False
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or st.st_size > 2 * 1024 * 1024):
        return False
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        fst = os.fstat(fd)
        if (not stat.S_ISREG(fst.st_mode)
                or fst.st_uid != os.geteuid()
                or fst.st_size > 2 * 1024 * 1024):
            return False
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(2 * 1024 * 1024 + 1)
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if len(raw) > 2 * 1024 * 1024:
        return False
    try:
        rec = json.loads(raw.decode("utf-8"),
                         object_pairs_hook=_trust_binding_pairs)
    except Exception:
        return False
    if not isinstance(rec, dict):
        return False
    status = rec.get("status")
    if status in ("consumed", "cancelled", "failed"):
        return True
    if rec.get("record_kind") not in ("trusted_peer", "cross_tier_downlink"):
        return False
    if status == "done":
        return True
    if status == "running":
        expires = rec.get("expires_at")
        return (not isinstance(expires, bool)
                and isinstance(expires, (int, float))
                and math.isfinite(expires)
                and time.time() >= expires)
    return False


def acquire_receipt_occupancy(machine_id, target_pane, sid, expires_at):
    """Atomically claim domain-wide occupancy for one remote target seat."""
    key = _occupancy_key(machine_id, target_pane)
    if (key is None or not isinstance(sid, str) or not sid
            or isinstance(expires_at, bool)
            or not isinstance(expires_at, (int, float))
            or not math.isfinite(expires_at)):
        raise ControlledTransitionError(8, "E_ROUTE_DENIED", "bad_record")
    try:
        dir_path = _ensure_occupancy_dir()
        name = "occ-" + key + ".json"
        path = os.path.join(dir_path, name)
        with _occupancy_lock(dir_path):
            raw = _read_private_raw_file(path, "receipt occupancy")
            if raw is not None:
                try:
                    entry = json.loads(
                        raw.decode("utf-8"),
                        object_pairs_hook=_trust_binding_pairs)
                except TrustBindingError:
                    raise
                except Exception as exc:
                    raise ControlledTransitionError(
                        8, "E_ROUTE_DENIED", "bad_record") from exc
                if (not isinstance(entry, dict)
                        or entry.get("version") != 1
                        or isinstance(entry.get("version"), bool)
                        or entry.get("key") != key):
                    raise ControlledTransitionError(
                        8, "E_ROUTE_DENIED", "bad_record")
                old_exp = entry.get("expires_at")
                if (isinstance(old_exp, bool)
                        or not isinstance(old_exp, (int, float))
                        or not math.isfinite(old_exp)):
                    raise ControlledTransitionError(
                        8, "E_ROUTE_DENIED", "bad_record")
                if time.time() < old_exp:
                    if not _occupancy_owner_terminal(entry):
                        return False, "busy"
            new_entry = {
                "version": 1, "key": key, "sid": sid,
                "machine_id": machine_id, "target_pane": target_pane,
                "expires_at": float(expires_at),
                "ledger_dir": state_dir(),
            }
            new_raw = json.dumps(
                new_entry, ensure_ascii=True, sort_keys=True,
                separators=(",", ":")).encode("ascii")
            try:
                _raw_atomic_write_file(dir_path, name, new_raw)
                _raw_fsync_dir(dir_path)
            except Exception as exc:
                try:
                    cur_raw = _read_private_raw_file(
                        path, "receipt occupancy")
                except Exception:
                    cur_raw = None
                cur = None
                if cur_raw is not None:
                    try:
                        cur = json.loads(
                            cur_raw.decode("utf-8"),
                            object_pairs_hook=_trust_binding_pairs)
                    except Exception:
                        cur = None
                if (isinstance(cur, dict) and cur.get("key") == key
                        and isinstance(cur.get("sid"), str)
                        and hmac.compare_digest(cur["sid"], str(sid))):
                    try:
                        os.remove(path)
                    except FileNotFoundError:
                        pass
                    except OSError:
                        pass
                    try:
                        _raw_fsync_dir(dir_path)
                    except Exception:
                        pass
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "occ_commit_failed") from exc
            return True, ""
    except ControlledTransitionError:
        raise
    except TrustBindingError as exc:
        raise ControlledTransitionError(
            8, "E_ROUTE_DENIED", "bad_record") from exc
    except Exception as exc:
        raise ControlledTransitionError(
            8, "E_ROUTE_DENIED", "bad_record") from exc


def read_receipt_occupancy(machine_id, target_pane):
    """Read one domain occupancy owner entry without creating any path."""
    try:
        key = _occupancy_key(machine_id, target_pane)
        if key is None:
            return None
        base = trust_dir()
        st = os.lstat(base)
        if not _is_private_0700_dir(st):
            return None
        dir_path = os.path.join(base, RECEIPT_OCCUPANCY_DIR)
        dst = os.lstat(dir_path)
        if not _is_private_0700_dir(dst):
            return None
        path = os.path.join(dir_path, "occ-" + key + ".json")
        raw = _read_private_raw_file(path, "receipt occupancy")
        if raw is None:
            return None
        entry = json.loads(raw.decode("utf-8"),
                           object_pairs_hook=_trust_binding_pairs)
        if (not isinstance(entry, dict)
                or entry.get("version") != 1
                or isinstance(entry.get("version"), bool)
                or entry.get("key") != key
                or entry.get("machine_id") != machine_id
                or entry.get("target_pane") != target_pane
                or not isinstance(entry.get("sid"), str)
                or not entry.get("sid")
                or not isinstance(entry.get("ledger_dir"), str)
                or not os.path.isabs(entry.get("ledger_dir"))
                or isinstance(entry.get("expires_at"), bool)
                or not isinstance(entry.get("expires_at"), (int, float))
                or not math.isfinite(entry.get("expires_at"))):
            return None
        return entry
    except Exception:
        return None


def release_receipt_occupancy(machine_id, target_pane, sid):
    """Best-effort release of one occupancy record; never raises."""
    try:
        key = _occupancy_key(machine_id, target_pane)
        if key is None or not isinstance(sid, str) or not sid:
            return False
        try:
            base = trust_dir()
            st = os.lstat(base)
        except Exception:
            return False
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
                or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) != 0o700):
            return False
        dir_path = os.path.join(base, RECEIPT_OCCUPANCY_DIR)
        try:
            dst = os.lstat(dir_path)
        except OSError:
            return False
        if (stat.S_ISLNK(dst.st_mode) or not stat.S_ISDIR(dst.st_mode)
                or dst.st_uid != os.geteuid()
                or stat.S_IMODE(dst.st_mode) != 0o700):
            return False
        path = os.path.join(dir_path, "occ-" + key + ".json")
        try:
            with _occupancy_lock(dir_path, timeout=1.0):
                try:
                    raw = _read_private_raw_file(path, "receipt occupancy")
                except Exception:
                    return False
                if raw is None:
                    return False
                try:
                    entry = json.loads(
                        raw.decode("utf-8"),
                        object_pairs_hook=_trust_binding_pairs)
                except Exception:
                    return False
                if not isinstance(entry, dict):
                    return False
                if entry.get("key") != key:
                    return False
                esid = entry.get("sid")
                if (not isinstance(esid, str)
                        or not hmac.compare_digest(esid, str(sid))):
                    return False
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
                except OSError:
                    return False
                try:
                    _raw_fsync_dir(dir_path)
                except OSError:
                    pass
                return True
        except Exception:
            return False
    except Exception:
        return False


def _lstat_missing_only(path):
    """Return True only when ``os.lstat`` confirms the path is absent.

    A generic existence check can treat every ``OSError`` as absent, hiding
    an I/O failure as a concurrently removed file. Only an explicit
    ``FileNotFoundError`` is confirmed absence; any other error is not.
    """
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def _occupancy_scan_for_task(occ_dir, base_real, sid):
    """Read-only check of domain occupancy entries for one task record.

    Returns ``(True, matched)`` only when the occupancy directory and every
    entry in it were verified readable and valid, so ``matched`` is the
    definitive set of occupancy entries owned by ``(base_real, sid)``.
    Returns ``(False, [])`` when the directory or an entry could not be
    confirmed; callers must then preserve the terminal record.
    """
    try:
        st = os.lstat(occ_dir)
    except FileNotFoundError:
        return True, []
    except OSError:
        return False, []
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        return False, []
    try:
        names = os.listdir(occ_dir)
    except OSError:
        return False, []
    matched = []
    for fn in sorted(names):
        if not (fn.startswith("occ-") and fn.endswith(".json")):
            continue
        path = os.path.join(occ_dir, fn)
        try:
            raw = _read_private_raw_file(path, "receipt occupancy")
        except Exception:
            if not _lstat_missing_only(path):
                return False, []
            continue
        if raw is None:
            if not _lstat_missing_only(path):
                return False, []
            continue
        try:
            entry = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_trust_binding_pairs)
        except Exception:
            if not _lstat_missing_only(path):
                return False, []
            continue
        try:
            if not isinstance(entry, dict):
                raise ValueError("occupancy entry type")
            esid = entry.get("sid")
            machine_id = entry.get("machine_id")
            target_pane = entry.get("target_pane")
            ledger_dir = entry.get("ledger_dir")
            if (not isinstance(esid, str) or not esid
                    or not isinstance(machine_id, str) or not machine_id
                    or not isinstance(target_pane, str) or not target_pane
                    or not isinstance(ledger_dir, str) or not ledger_dir):
                raise ValueError("occupancy entry fields")
            key = _occupancy_key(machine_id, target_pane)
            if key is None or fn != "occ-" + key + ".json":
                raise ValueError("occupancy entry key")
            if "key" in entry and entry.get("key") != key:
                raise ValueError("occupancy entry key field")
            owned = (esid == sid
                     and os.path.realpath(ledger_dir) == base_real)
        except Exception:
            if not _lstat_missing_only(path):
                return False, []
            continue
        if owned:
            matched.append((machine_id, target_pane, entry))
    return True, matched


def _confirm_clear_and_release_for_record(base, sid):
    """Release live occupancy for (base, sid) and confirm none remains."""
    try:
        occ_dir = os.path.join(trust_dir(), RECEIPT_OCCUPANCY_DIR)
        base_real = os.path.realpath(base)
        ok, matched = _occupancy_scan_for_task(occ_dir, base_real, sid)
        if not ok:
            return False
        if not matched:
            return True
        for machine_id, target_pane, _entry in matched:
            try:
                release_receipt_occupancy(machine_id, target_pane, sid)
            except Exception:
                pass
        ok2, matched2 = _occupancy_scan_for_task(occ_dir, base_real, sid)
        if not ok2:
            return False
        return not matched2
    except Exception:
        return False


def _record_needs_occupancy_check(rec):
    if not isinstance(rec, dict):
        return False
    return (rec.get("record_kind") in ("trusted_peer",
                                       "cross_tier_downlink")
            or rec.get("status") == "consumed")


def _parse_manifest_raw(raw, name):
    try:
        data = json.loads(raw.decode("utf-8"),
                          object_pairs_hook=_trust_binding_pairs)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError("trust domain manifest unreadable") from exc
    _validate_domain_manifest(data, name)
    return data


def _parse_table_raw(raw):
    try:
        data = json.loads(raw.decode("utf-8"),
                          object_pairs_hook=_trust_binding_pairs)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError("trust binding table unreadable") from exc
    return _validate_trust_bindings_table(data)


_TXN_KEYS = frozenset({
    "version", "kind", "domain_id", "old_table_b64", "old_manifest_b64",
    "new_table_b64", "new_manifest_b64"})


def _read_binding_txn(base):
    """Strictly read and validate the binding transaction journal."""
    name = domain_name()
    path = os.path.join(base, TRUST_BINDINGS_TXN_NAME)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except Exception as exc:
        raise TrustBindingError(
            "trust binding transaction unreadable") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600):
        raise TrustBindingError("trust binding transaction permissions")
    if st.st_size > _BINDINGS_TXN_MAX_BYTES:
        raise TrustBindingError("trust binding transaction unreadable")
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        fst = os.fstat(fd)
        if (not stat.S_ISREG(fst.st_mode)
                or fst.st_uid != os.geteuid()
                or stat.S_IMODE(fst.st_mode) != 0o600):
            raise TrustBindingError(
                "trust binding transaction permissions")
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(_BINDINGS_TXN_MAX_BYTES + 1)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError(
            "trust binding transaction unreadable") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if len(raw) > _BINDINGS_TXN_MAX_BYTES:
        raise TrustBindingError("trust binding transaction unreadable")
    try:
        data = json.loads(raw.decode("utf-8"),
                          object_pairs_hook=_trust_binding_pairs)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError(
            "trust binding transaction unreadable") from exc
    if not isinstance(data, dict) or set(data) != _TXN_KEYS:
        raise TrustBindingError("trust binding transaction schema")
    if (data.get("version") != 1
            or isinstance(data.get("version"), bool)):
        raise TrustBindingError("trust binding transaction version")
    kind = data.get("kind")
    if kind not in ("write", "remove"):
        raise TrustBindingError("trust binding transaction kind")
    domain_id = data.get("domain_id")
    if (not isinstance(domain_id, str)
            or not _TRUST_GRANT_ID_RE.fullmatch(domain_id)):
        raise TrustBindingError("trust binding transaction domain")

    def _dec(key, allow_empty):
        val = data.get(key)
        if not isinstance(val, str):
            raise TrustBindingError("trust binding transaction field")
        if val == "":
            if allow_empty:
                return None
            raise TrustBindingError("trust binding transaction field")
        if len(val) > _BINDINGS_TXN_MAX_BYTES:
            raise TrustBindingError("trust binding transaction too large")
        try:
            decoded = base64.b64decode(val.encode("ascii"), validate=True)
        except Exception as exc:
            raise TrustBindingError(
                "trust binding transaction encoding") from exc
        if len(decoded) > _BINDINGS_TXN_MAX_BYTES:
            raise TrustBindingError("trust binding transaction too large")
        return decoded

    old_table = _dec("old_table_b64", True)
    old_manifest = _dec("old_manifest_b64", False)
    new_table = _dec("new_table_b64", True)
    new_manifest = _dec("new_manifest_b64", False)
    if old_manifest is None or new_manifest is None:
        raise TrustBindingError("trust binding transaction field")
    total = (len(old_manifest) + len(new_manifest)
             + (len(old_table) if old_table is not None else 0)
             + (len(new_table) if new_table is not None else 0))
    if total > _BINDINGS_TXN_MAX_BYTES:
        raise TrustBindingError("trust binding transaction too large")
    new_manifest_obj = _parse_manifest_raw(new_manifest, name)
    if new_manifest_obj.get("domain_id") != domain_id:
        raise TrustBindingError("trust binding transaction domain")
    new_table_obj = None
    if new_table is not None:
        new_seal = new_manifest_obj.get("table_seal")
        if (not isinstance(new_seal, str)
                or not _TRUST_HEX64_RE.fullmatch(new_seal)
                or not hmac.compare_digest(
                    _table_seal(domain_id, new_table), new_seal)):
            raise TrustBindingError("trust binding transaction seal")
        new_table_obj = _parse_table_raw(new_table)
    elif "table_seal" in new_manifest_obj:
        raise TrustBindingError("trust binding transaction seal")
    old_manifest_obj = _parse_manifest_raw(old_manifest, name)
    if old_manifest_obj.get("domain_id") != domain_id:
        raise TrustBindingError("trust binding transaction domain")
    old_table_obj = None
    if old_table is not None:
        old_seal = old_manifest_obj.get("table_seal")
        if (not isinstance(old_seal, str)
                or not _TRUST_HEX64_RE.fullmatch(old_seal)
                or not hmac.compare_digest(
                    _table_seal(domain_id, old_table), old_seal)):
            raise TrustBindingError("trust binding transaction seal")
        old_table_obj = _parse_table_raw(old_table)
    elif "table_seal" in old_manifest_obj:
        raise TrustBindingError("trust binding transaction seal")
    old_keys = (set(old_table_obj["bindings"].keys())
                if old_table_obj is not None else set())
    new_keys = (set(new_table_obj["bindings"].keys())
                if new_table_obj is not None else set())
    expected_kind = ("remove" if (old_table_obj is not None
                                  and new_keys < old_keys) else "write")
    if kind != expected_kind:
        raise TrustBindingError("trust binding transaction kind")
    return {
        "version": 1, "kind": kind, "domain_id": domain_id,
        "old_table": old_table, "old_manifest": old_manifest,
        "new_table": new_table, "new_manifest": new_manifest,
        "old_table_obj": old_table_obj, "new_table_obj": new_table_obj,
    }


def _write_binding_txn(base, kind, domain_id, old_table, old_manifest,
                       new_table, new_manifest):
    entry = {
        "version": 1, "kind": kind, "domain_id": domain_id,
        "old_table_b64": (base64.b64encode(old_table).decode("ascii")
                          if old_table is not None else ""),
        "old_manifest_b64": base64.b64encode(old_manifest).decode("ascii"),
        "new_table_b64": (base64.b64encode(new_table).decode("ascii")
                          if new_table is not None else ""),
        "new_manifest_b64": base64.b64encode(new_manifest).decode("ascii"),
    }
    raw = json.dumps(entry, ensure_ascii=True, sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    if len(raw) > _BINDINGS_TXN_MAX_BYTES:
        raise TrustBindingWriteError("trust binding transaction too large")
    _raw_atomic_write_file(base, TRUST_BINDINGS_TXN_NAME, raw)
    return entry


def _removed_grant_ids(old_table_obj, new_table_obj):
    """Derive removed or superseded grant ids from validated tables."""
    old_bindings = (old_table_obj.get("bindings")
                    if isinstance(old_table_obj, dict) else None)
    if not isinstance(old_bindings, dict):
        return set()
    new_bindings = (new_table_obj.get("bindings")
                    if isinstance(new_table_obj, dict) else None)
    if not isinstance(new_bindings, dict):
        new_bindings = {}
    new_gids = set()
    for rec in new_bindings.values():
        gid = rec.get("grant_id") if isinstance(rec, dict) else None
        if isinstance(gid, str) and _TRUST_GRANT_ID_RE.fullmatch(gid):
            new_gids.add(gid)
    removed = set()
    for key, rec in old_bindings.items():
        gid = rec.get("grant_id") if isinstance(rec, dict) else None
        if (not isinstance(gid, str)
                or not _TRUST_GRANT_ID_RE.fullmatch(gid)):
            continue
        if gid in new_gids:
            continue
        if key not in new_bindings:
            removed.add(gid)
            continue
        nrec = new_bindings.get(key)
        ngid = nrec.get("grant_id") if isinstance(nrec, dict) else None
        if ngid != gid:
            removed.add(gid)
    return removed


def _merge_revoked_grants_raw(base, grant_ids):
    """Union ``grant_ids`` into the revoked table via raw atomic writes."""
    ids = set()
    for gid in grant_ids:
        if (not isinstance(gid, str)
                or not _TRUST_GRANT_ID_RE.fullmatch(gid)):
            raise TrustBindingError("invalid revoked grant id")
        ids.add(gid)
    if not ids:
        return
    path = os.path.join(base, TRUST_REVOKED_NAME)
    raw = _read_private_raw_file(path, "revoked table")
    if raw is None:
        revoked = set()
    else:
        try:
            data = json.loads(raw.decode("utf-8"),
                              object_pairs_hook=_trust_binding_pairs)
        except TrustBindingError:
            raise
        except Exception as exc:
            raise TrustBindingError("trust revoked table unreadable") from exc
        revoked = _validate_revoked_table(data)
    if ids <= revoked:
        return
    revoked |= ids
    out = {"version": 1, "revoked": sorted(revoked)}
    out_raw = json.dumps(out, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":")).encode("ascii")
    _raw_atomic_write_file(base, TRUST_REVOKED_NAME, out_raw)


def _restore_binding_snapshot_raw(base, table_raw, manifest_raw):
    """Write one journaled binding table/manifest snapshot via raw helpers."""
    if table_raw is None:
        try:
            os.remove(os.path.join(base, TRUST_BINDINGS_NAME))
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise TrustBindingWriteError(
                "trust binding table removal failed") from exc
    else:
        _raw_atomic_write_file(base, TRUST_BINDINGS_NAME, table_raw)
    _raw_atomic_write_file(base, DOMAIN_MANIFEST_NAME, manifest_raw)


def _recover_binding_txn_locked(base):
    """Recover one leftover binding transaction; caller MUST hold L2."""
    journal = os.path.join(base, TRUST_BINDINGS_TXN_NAME)
    try:
        os.lstat(journal)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise TrustBindingError(
            "trust binding transaction unreadable") from exc
    entry = _read_binding_txn(base)
    if entry is None:
        return False
    try:
        if entry["kind"] == "remove":
            if entry["new_table"] is not None:
                _raw_atomic_write_file(
                    base, TRUST_BINDINGS_NAME, entry["new_table"])
                _raw_atomic_write_file(
                    base, DOMAIN_MANIFEST_NAME, entry["new_manifest"])
            else:
                _raw_atomic_write_file(
                    base, DOMAIN_MANIFEST_NAME, entry["new_manifest"])
                try:
                    os.remove(os.path.join(base, TRUST_BINDINGS_NAME))
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    raise TrustBindingWriteError(
                        "trust binding transaction recovery failed") from exc
            _raw_fsync_dir(base)
            removed_grants = _removed_grant_ids(
                entry["old_table_obj"], entry["new_table_obj"])
            if removed_grants:
                _merge_revoked_grants_raw(base, removed_grants)
        else:
            _restore_binding_snapshot_raw(
                base, entry["old_table"], entry["old_manifest"])
            _raw_fsync_dir(base)
    except (TrustBindingError, TrustBindingWriteError):
        raise
    except Exception as exc:
        raise TrustBindingWriteError(
            "trust binding transaction recovery failed") from exc
    try:
        _raw_fsync_dir(base)
    except OSError as exc:
        raise TrustBindingWriteError(
            "trust binding transaction recovery sync failed") from exc
    try:
        os.remove(journal)
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise TrustBindingWriteError(
            "trust binding transaction recovery unlink failed") from exc
    try:
        _raw_fsync_dir(base)
    except OSError:
        pass
    return True


def recover_trust_txn_locked(base=None):
    """Public alias: recover a leftover transaction; caller holds L2."""
    base = trust_dir() if base is None else base
    return _recover_binding_txn_locked(base)


def load_trust_bindings():
    """Read the binding table without taking a lock.

    Returns None when the table does not exist.  Only ENOENT counts as
    absence; unreadable, untraversable, non-directory or unsafe paths raise
    TrustBindingError so callers fail closed.  When the table exists the
    domain manifest must be valid and its table seal must match the raw
    table bytes.
    """
    try:
        name = domain_name()
        base = os.path.join(trust_root_base(), name)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError(
            "trust binding directory unreadable") from exc
    if _trust_dir_lstat(base) is None:
        return None
    journal_path = os.path.join(base, TRUST_BINDINGS_TXN_NAME)
    try:
        os.lstat(journal_path)
        journal_present = True
    except FileNotFoundError:
        journal_present = False
    except Exception as exc:
        raise TrustBindingError(
            "trust binding transaction unreadable") from exc
    if journal_present:
        entry = _read_binding_txn(base)
        if entry is not None:
            cur_table = _read_private_raw_file(
                os.path.join(base, TRUST_BINDINGS_NAME),
                "trust binding table")
            cur_manifest = _read_private_raw_file(
                os.path.join(base, DOMAIN_MANIFEST_NAME), "domain manifest")
            if (cur_table == entry["new_table"]
                    and cur_manifest == entry["new_manifest"]):
                if entry["new_table"] is None:
                    return None
                return _parse_table_raw(entry["new_table"])
            if (cur_table == entry["old_table"]
                    and cur_manifest == entry["old_manifest"]):
                if entry["old_table"] is None:
                    return None
                return _parse_table_raw(entry["old_table"])
            raise TrustBindingError("binding transaction in progress")
    manifest = _read_domain_manifest(base, name)
    path = os.path.join(base, TRUST_BINDINGS_NAME)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except Exception as exc:
        raise TrustBindingError("trust binding file unreadable") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600):
        raise TrustBindingError("trust binding file permissions")
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        fst = os.fstat(fd)
        if (not stat.S_ISREG(fst.st_mode)
                or fst.st_uid != os.geteuid()
                or stat.S_IMODE(fst.st_mode) != 0o600
                or fst.st_size > 8 * 1024 * 1024):
            raise TrustBindingError("trust binding file permissions")
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(8 * 1024 * 1024 + 1)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError("trust binding table unreadable") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if len(raw) > 8 * 1024 * 1024:
        raise TrustBindingError("trust binding table unreadable")
    if manifest is None:
        raise TrustBindingError("trust domain manifest missing")
    domain_id = _validate_domain_manifest(manifest, name)
    seal = manifest.get("table_seal")
    if not isinstance(seal, str) or not _TRUST_HEX64_RE.fullmatch(seal):
        raise TrustBindingError("trust domain binding seal missing")
    expected = _table_seal(domain_id, raw)
    if not hmac.compare_digest(expected, seal):
        raise TrustBindingError("trust domain binding mismatch")
    try:
        data = json.loads(raw.decode("utf-8"),
                          object_pairs_hook=_trust_binding_pairs)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError("trust binding table unreadable") from exc
    return _validate_trust_bindings_table(data)


def _trust_binding_write_dir():
    """Return the verified 0700 domain directory for writing, creating it."""
    return _ensure_trust_dir()


def _run_binding_txn_locked(base, new_raw):
    """Run one shared binding transaction; caller MUST hold L2.

    ``new_raw`` is the canonical table JSON bytes, or None to remove the
    binding table file and clear the manifest table seal.  The journal is
    staged before any live change; tombstones for removed or superseded
    grants derived from the old/new table diff are persisted inside the
    same transaction before the journal is unlinked when the caller marks a
    revocation with ``revocation_transaction()``.
    """
    name = domain_name()
    _recover_binding_txn_locked(base)
    table_path = os.path.join(base, TRUST_BINDINGS_NAME)
    manifest_path = os.path.join(base, DOMAIN_MANIFEST_NAME)
    manifest_raw = _read_private_raw_file(manifest_path, "domain manifest")
    if manifest_raw is None:
        if os.path.lexists(table_path):
            raise TrustBindingError("trust domain manifest missing")
        if new_raw is None:
            return
        ensure_domain_manifest(base)
        manifest_raw = _read_private_raw_file(
            manifest_path, "domain manifest")
        if manifest_raw is None:
            raise TrustBindingError("trust domain manifest missing")
    manifest = _parse_manifest_raw(manifest_raw, name)
    domain_id = _validate_domain_manifest(manifest, name)
    old_table_raw = _read_private_raw_file(table_path, "trust binding table")
    old_table_parsed = None
    snapshot_table_raw = old_table_raw
    snapshot_manifest_raw = manifest_raw
    consistent_old = True
    if old_table_raw is not None:
        seal = manifest.get("table_seal")
        if (not isinstance(seal, str)
                or not _TRUST_HEX64_RE.fullmatch(seal)
                or not hmac.compare_digest(
                    _table_seal(domain_id, old_table_raw), seal)):
            consistent_old = False
        else:
            try:
                old_table_parsed = _parse_table_raw(old_table_raw)
            except TrustBindingError:
                consistent_old = False
    elif "table_seal" in manifest:
        consistent_old = False
    if not consistent_old:
        old_table_parsed = None
        snapshot_table_raw = None
        clean_manifest = dict(manifest)
        clean_manifest.pop("table_seal", None)
        snapshot_manifest_raw = json.dumps(
            clean_manifest, ensure_ascii=True, sort_keys=True,
            separators=(",", ":")).encode("ascii")
    new_table_obj = None
    new_manifest = dict(manifest)
    if new_raw is not None:
        new_table_obj = _parse_table_raw(new_raw)
        new_manifest["table_seal"] = _table_seal(domain_id, new_raw)
    else:
        new_manifest.pop("table_seal", None)
    _validate_domain_manifest(new_manifest, name)
    new_manifest_raw = json.dumps(
        new_manifest, ensure_ascii=True, sort_keys=True,
        separators=(",", ":")).encode("ascii")
    old_keys = (set(old_table_parsed["bindings"].keys())
                if old_table_parsed is not None else set())
    new_keys = (set(new_table_obj["bindings"].keys())
                if new_table_obj is not None else set())
    kind = ("remove" if (old_table_parsed is not None
                         and new_keys < old_keys) else "write")
    removed_grants = set()
    if kind == "remove":
        removed_grants = _removed_grant_ids(old_table_parsed, new_table_obj)
    journal_path = os.path.join(base, TRUST_BINDINGS_TXN_NAME)
    try:
        _write_binding_txn(
            base, kind, domain_id, snapshot_table_raw,
            snapshot_manifest_raw, new_raw, new_manifest_raw)
    except Exception as exc:
        if isinstance(exc, TrustBindingWriteError):
            raise
        raise TrustBindingWriteError(
            "trust binding transaction write failed") from exc
    try:
        if new_raw is not None:
            _raw_atomic_write_file(base, TRUST_BINDINGS_NAME, new_raw)
            _write_domain_manifest(base, new_manifest, name, sync_dir=False)
        else:
            _write_domain_manifest(base, new_manifest, name, sync_dir=False)
            try:
                os.remove(table_path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise TrustBindingWriteError(
                    "trust binding table removal failed") from exc
    except Exception as exc:
        try:
            _restore_binding_snapshot_raw(
                base, snapshot_table_raw, snapshot_manifest_raw)
            _raw_fsync_dir(base)
            try:
                os.remove(journal_path)
            except FileNotFoundError:
                pass
            _raw_fsync_dir(base)
        except Exception:
            raise TrustBindingWriteError(
                "trust binding transaction rollback failed") from exc
        raise TrustBindingWriteError(
            "trust binding transaction rolled back") from exc
    if removed_grants and _REVOCATION_ACTIVE.get():
        try:
            _merge_revoked_grants_raw(base, removed_grants)
        except Exception as exc:
            try:
                _raw_fsync_dir(base)
            except OSError:
                pass
            raise TrustBindingWriteError(
                "tombstone persistence pending recovery") from exc
    try:
        _raw_fsync_dir(base)
    except OSError as exc:
        raise TrustBindingWriteError(
            "trust binding transaction directory sync failed") from exc
    try:
        os.remove(journal_path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise TrustBindingWriteError(
            "trust binding transaction commit pending recovery") from exc
    try:
        _fsync_dir(base)
    except Exception as exc:
        raise TrustBindingWriteUncertain(
            "trust binding directory sync failed") from exc


def write_trust_bindings(data):
    """Transactionally replace the binding table and its domain seal."""
    _validate_trust_bindings_table(data)
    base = _trust_binding_write_dir()
    new_raw = json.dumps(data, ensure_ascii=True, sort_keys=True,
                         separators=(",", ":")).encode("ascii")
    _run_binding_txn_locked(base, new_raw)


def remove_trust_bindings_file():
    """Transactionally remove the binding table and clear its domain seal."""
    try:
        name = domain_name()
        base = os.path.join(trust_root_base(), name)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError(
            "trust binding directory unreadable") from exc
    if _trust_dir_lstat(base) is None:
        return
    _run_binding_txn_locked(base, None)


def _origin_ledger_dir_safe(path):
    if not isinstance(path, str) or not os.path.isabs(path):
        return None
    try:
        real = os.path.realpath(path)
        st = os.lstat(real)
    except OSError:
        return None
    if not _is_private_0700_dir(st):
        return None
    return real


def _origin_dir_read():
    name = domain_name()
    base = os.path.join(trust_root_base(), name)
    if _trust_dir_lstat(base) is None:
        return None
    odir = os.path.join(base, TRUST_ORIGINS_DIR)
    try:
        st = os.lstat(odir)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise TrustBindingError("trust origin directory unreadable") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        raise TrustBindingError("trust origin directory permissions")
    return odir


def _origin_dir_write():
    base = _ensure_trust_dir()
    odir = os.path.join(base, TRUST_ORIGINS_DIR)
    try:
        st = os.lstat(odir)
    except FileNotFoundError:
        try:
            os.mkdir(odir, 0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise TrustBindingError(
                "trust origin directory create failed") from exc
        try:
            st = os.lstat(odir)
        except OSError as exc:
            raise TrustBindingError(
                "trust origin directory unreadable") from exc
    except OSError as exc:
        raise TrustBindingError("trust origin directory unreadable") from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        raise TrustBindingError("trust origin directory permissions")
    return odir


def write_origin_locator(sid, ledger_dir, expires_at):
    """Persist a durable origin task-dir locator for one receipt task."""
    if not isinstance(sid, str) or not _ORIGIN_SID_RE.fullmatch(sid):
        raise TrustBindingError("invalid origin sid")
    if not isinstance(ledger_dir, str) or not os.path.isabs(ledger_dir):
        raise TrustBindingError("invalid origin ledger dir")
    if (isinstance(expires_at, bool)
            or not isinstance(expires_at, (int, float))
            or not math.isfinite(expires_at)):
        raise TrustBindingError("invalid origin expiry")
    real_dir = _origin_ledger_dir_safe(ledger_dir)
    if real_dir is None:
        raise TrustBindingError("origin ledger dir permissions")
    odir = _origin_dir_write()
    path = os.path.join(odir, sid + ".json")
    entry = {"version": 1, "sid": sid, "ledger_dir": real_dir,
             "expires_at": expires_at}
    raw = json.dumps(entry, ensure_ascii=True, sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    tmp = None
    fd = None
    try:
        for _ in range(16):
            cand = os.path.join(
                odir, f".{sid}.tmp.{secrets.token_hex(8)}")
            try:
                fd = os.open(cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | getattr(os, "O_NOFOLLOW", 0), 0o600)
                tmp = cand
                break
            except FileExistsError:
                continue
        if tmp is None or fd is None:
            raise TrustBindingError("origin locator temp allocation")
        _trust_write_all(fd, raw)
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(tmp, path)
        tmp = None
        _fsync_dir(odir)
    except TrustBindingError:
        raise
    except Exception as exc:
        raise TrustBindingError("origin locator write failed") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return entry


def read_origin_locator(sid):
    """Read one origin locator; None when absent, expired, or unsafe."""
    if not isinstance(sid, str) or not _ORIGIN_SID_RE.fullmatch(sid):
        return None
    try:
        odir = _origin_dir_read()
    except Exception:
        return None
    if odir is None:
        return None
    path = os.path.join(odir, sid + ".json")
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        return None
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600
            or st.st_size > 4096):
        return None
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        fst = os.fstat(fd)
        if (not stat.S_ISREG(fst.st_mode)
                or fst.st_uid != os.geteuid()
                or stat.S_IMODE(fst.st_mode) != 0o600):
            return None
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(4097)
        if len(raw) > 4096:
            return None
        data = json.loads(raw.decode("utf-8"),
                          object_pairs_hook=_trust_binding_pairs)
    except Exception:
        return None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if (not isinstance(data, dict)
            or set(data) != {"version", "sid", "ledger_dir", "expires_at"}):
        return None
    if data.get("version") != 1 or isinstance(data.get("version"), bool):
        return None
    if data.get("sid") != sid:
        return None
    ledger_dir = data.get("ledger_dir")
    if not isinstance(ledger_dir, str) or not os.path.isabs(ledger_dir):
        return None
    exp = data.get("expires_at")
    if (isinstance(exp, bool) or not isinstance(exp, (int, float))
            or not math.isfinite(exp)):
        return None
    if time.time() >= exp:
        try:
            os.remove(path)
            _fsync_dir(odir)
        except OSError:
            pass
        return None
    return data


def remove_origin_locator(sid):
    """Remove one origin locator; idempotent and best-effort."""
    if not isinstance(sid, str) or not _ORIGIN_SID_RE.fullmatch(sid):
        return
    try:
        odir = _origin_dir_read()
    except Exception:
        return
    if odir is None:
        return
    path = os.path.join(odir, sid + ".json")
    try:
        os.remove(path)
    except OSError:
        return
    try:
        _fsync_dir(odir)
    except OSError:
        pass


def trust_pending_marker_name(grant_id):
    """Validate one grant generation and return its marker basename."""
    if (not isinstance(grant_id, str)
            or not _TRUST_GRANT_ID_RE.fullmatch(grant_id)):
        raise TrustBindingError("trust pending grant id")
    return TRUST_PENDING_PREFIX + grant_id


def write_trust_pending_marker(grant_id):
    """Create the per-generation pending marker without taking a lock.

    Returns True when the marker is a regular file owned by this user,
    created now or already present.  Never follows a symlink and never
    replaces an existing entry.
    """
    try:
        name = trust_pending_marker_name(grant_id)
        base = _trust_binding_write_dir()
    except Exception:
        return False
    path = os.path.join(base, name)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        try:
            st = os.lstat(path)
        except OSError:
            return False
        return stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid()
    except Exception:
        return False
    try:
        os.close(fd)
        _fsync_dir(base)
    except OSError:
        return False
    return True


def trust_pending_marker_exists(grant_id):
    """True when a pending marker entry exists for this generation."""
    try:
        name = trust_pending_marker_name(grant_id)
        base = trust_dir()
    except TrustBindingError:
        return False
    try:
        os.lstat(os.path.join(base, name))
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def remove_trust_pending_marker(grant_id):
    """Remove one generation's pending marker; return True when absent."""
    try:
        name = trust_pending_marker_name(grant_id)
    except TrustBindingError:
        return False
    try:
        base = trust_dir()
    except Exception:
        return False
    try:
        dst = _trust_dir_lstat(base)
    except TrustBindingError:
        return False
    if dst is None:
        return True
    path = os.path.join(base, name)
    try:
        os.remove(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        _fsync_dir(base)
    except OSError:
        return False
    return True


REVIEW_HIDDEN_DIRS = (".reviews",)
_REVIEW_HEX12_RE = re.compile(r"^[0-9a-f]{12}$")
_REVIEW_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
REVIEW_LOCK_TIMEOUT = 5.0


def _review_bad():
    return ControlledTransitionError(8, "E_ROUTE_DENIED", "review_store")


def _review_dir_safe(path, missing_ok=False):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if missing_ok:
            return False
        raise _review_bad()
    except OSError as exc:
        raise _review_bad() from exc
    if (not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)
            or st.st_uid != os.geteuid()
            or (stat.S_IMODE(st.st_mode) & 0o077) != 0):
        raise _review_bad()
    return True


_PRIVATE_HANDLE_RE = re.compile(r"^pr-[0-9a-f]{32}$")


def new_private_result_handle():
    return "pr-" + os.urandom(16).hex()


def _private_results_dir(create=False):
    base = state_dir()
    try:
        ensure_task_dir(private=True)
        ost = os.lstat(base)
    except Exception as exc:
        raise _review_bad() from exc
    if not _is_private_0700_dir(ost):
        raise _review_bad()
    directory = os.path.join(base, ".private-results")
    try:
        st = os.lstat(directory)
    except FileNotFoundError:
        if not create:
            return directory
        try:
            directory, created = _review_ensure_one(base, ".private-results")
            if created:
                _raw_fsync_dir(base)
            st = os.lstat(directory)
        except ControlledTransitionError:
            raise
        except Exception as exc:
            raise _review_bad() from exc
    except OSError as exc:
        raise _review_bad() from exc
    if not _is_private_0700_dir(st):
        raise _review_bad()
    return directory


def validate_private_results_dir():
    """Validate the task dir and any existing .private-results before writes."""
    _private_results_dir(create=False)
    return True


def _safe_remove_private_body(base, handle):
    """Remove one known private body only under safe private storage."""
    if not isinstance(handle, str) or _PRIVATE_HANDLE_RE.fullmatch(handle) is None:
        return False
    try:
        base = os.path.abspath(base)
    except Exception:
        return False
    try:
        bst = os.lstat(base)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not _is_private_0700_dir(bst):
        return False
    directory = os.path.join(base, ".private-results")
    fd = None
    try:
        try:
            dst = os.lstat(directory)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if not _is_private_0700_dir(dst):
            return False
        flags = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                 | getattr(os, "O_NOFOLLOW", 0))
        fd = os.open(directory, flags)
        fst = os.fstat(fd)
        if (not _is_private_0700_dir(fst)
                or fst.st_dev != dst.st_dev or fst.st_ino != dst.st_ino):
            return False
        name = handle + ".body"
        try:
            st = os.lstat(name, dir_fd=fd)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) != 0o600
                or st.st_nlink != 1):
            return False
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        try:
            os.fsync(fd)
        except OSError:
            pass
        return True
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _save_private_result(rec, summary):
    try:
        handle = rec.get("result_handle")
        if (not isinstance(handle, str)
                or _PRIVATE_HANDLE_RE.fullmatch(handle) is None):
            handle = new_private_result_handle()
        directory = _private_results_dir(create=True)
        raw = summary.encode("utf-8")
        _raw_atomic_write_file(directory, handle + ".body", raw)
        _raw_fsync_dir(directory)
        rec.update(result_handle=handle, result_protected=True,
                   private_sha256=hashlib.sha256(raw).hexdigest())
    except ControlledTransitionError as exc:
        raise ControlledTransitionError(
            8, "E_ROUTE_DENIED", "private_store") from exc
    except Exception as exc:
        raise ControlledTransitionError(8, "E_ROUTE_DENIED", "private_store") from exc


def _verify_private_result(rec):
    try:
        handle = rec["result_handle"]
        if (not isinstance(handle, str)
                or _PRIVATE_HANDLE_RE.fullmatch(handle) is None):
            raise ValueError("invalid handle")
        directory = _private_results_dir(create=False)
        path = os.path.join(directory, handle + ".body")
        st = os.lstat(path)
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                or st.st_nlink != 1):
            raise ValueError("invalid links")
        raw = _read_private_raw_file(path, "private result", 16384)
        if not raw or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), rec["private_sha256"]):
            raise ValueError("invalid body")
    except Exception as exc:
        raise ControlledTransitionError(8, "E_ROUTE_DENIED", "private_store") from exc


def review_store_dir(t_dir):
    return os.path.join(t_dir, ".reviews")


def review_root_dir(t_dir, root_sid):
    if (not isinstance(root_sid, str)
            or _REVIEW_HEX12_RE.fullmatch(root_sid) is None):
        raise _review_bad()
    return os.path.join(review_store_dir(t_dir), root_sid)


def review_by_sid_path(t_dir, sid):
    if not isinstance(sid, str) or _REVIEW_HEX12_RE.fullmatch(sid) is None:
        raise _review_bad()
    return os.path.join(review_store_dir(t_dir), "by-sid", sid + ".json")


def review_round_path(t_dir, root_sid, sid):
    if not isinstance(sid, str) or _REVIEW_HEX12_RE.fullmatch(sid) is None:
        raise _review_bad()
    return os.path.join(review_root_dir(t_dir, root_sid),
                        "round-" + sid + ".json")


def review_state_path(t_dir, root_sid):
    return os.path.join(review_root_dir(t_dir, root_sid), "state.json")


def review_rework_path(t_dir, root_sid, digest):
    if (not isinstance(digest, str)
            or _REVIEW_DIGEST_RE.fullmatch(digest) is None):
        raise _review_bad()
    return os.path.join(review_root_dir(t_dir, root_sid),
                        "rework-" + digest + ".json")


def review_validate_base(t_dir):
    if not isinstance(t_dir, str) or not t_dir:
        raise _review_bad()
    return _review_dir_safe(review_store_dir(t_dir), missing_ok=True)


def review_validate_by_sid_dir(t_dir):
    if not review_validate_base(t_dir):
        return False
    return _review_dir_safe(
        os.path.join(review_store_dir(t_dir), "by-sid"), missing_ok=True)


def review_validate_root_dir(t_dir, root_sid):
    if not review_validate_base(t_dir):
        return False
    return _review_dir_safe(review_root_dir(t_dir, root_sid),
                            missing_ok=True)


def _review_ensure_one(parent, name):
    path = os.path.join(parent, name)
    created = False
    try:
        os.mkdir(path, 0o700)
        created = True
    except FileExistsError:
        pass
    except OSError as exc:
        raise _review_bad() from exc
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise _review_bad() from exc
    if (not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)
            or st.st_uid != os.geteuid()
            or (stat.S_IMODE(st.st_mode) & 0o077) != 0):
        raise _review_bad()
    if created and stat.S_IMODE(st.st_mode) != 0o700:
        try:
            os.chmod(path, 0o700)
        except OSError as exc:
            raise _review_bad() from exc
        st = os.lstat(path)
        if (not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)
                or stat.S_IMODE(st.st_mode) != 0o700):
            raise _review_bad()
    return path, created


def review_ensure_dirs(t_dir, root_sid):
    if (not isinstance(t_dir, str) or not os.path.isabs(t_dir)):
        raise _review_bad()
    try:
        ost = os.lstat(t_dir)
    except OSError as exc:
        raise _review_bad() from exc
    if (not stat.S_ISDIR(ost.st_mode) or stat.S_ISLNK(ost.st_mode)
            or ost.st_uid != os.geteuid()):
        raise _review_bad()
    base_dir, made_base = _review_ensure_one(t_dir, ".reviews")
    _review_ensure_one(base_dir, root_sid)
    _review_ensure_one(base_dir, "by-sid")
    if made_base:
        try:
            _fsync_dir(t_dir)
        except OSError:
            pass
    return base_dir


def review_write_atomic(path, obj):
    if not isinstance(path, str) or not path:
        raise _review_bad()
    parent = os.path.dirname(path)
    name = os.path.basename(path)
    if not name or name in (".", "..") or "/" in name or "\x00" in name:
        raise _review_bad()
    _review_dir_safe(parent, missing_ok=False)
    try:
        raw = json.dumps(obj, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
        _raw_atomic_write_file(parent, name, raw)
    except ControlledTransitionError:
        raise
    except Exception as exc:
        raise _review_bad() from exc


def review_read_json(path):
    if not isinstance(path, str) or not path:
        raise _review_bad()
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise _review_bad() from exc
    if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or stat.S_IMODE(st.st_mode) != 0o600
            or st.st_size > 2 * 1024 * 1024):
        raise _review_bad()
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        fst = os.fstat(fd)
        if (not stat.S_ISREG(fst.st_mode) or fst.st_uid != os.geteuid()
                or stat.S_IMODE(fst.st_mode) != 0o600
                or fst.st_size > 2 * 1024 * 1024):
            raise _review_bad()
        with os.fdopen(fd, "rb") as fh:
            fd = None
            raw = fh.read(2 * 1024 * 1024 + 1)
    except ControlledTransitionError:
        raise
    except OSError as exc:
        raise _review_bad() from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if len(raw) > 2 * 1024 * 1024:
        raise _review_bad()
    try:
        def _pairs(items):
            out = {}
            for key, value in items:
                if key in out:
                    raise ValueError("duplicate key")
                out[key] = value
            return out

        def _constant(_value):
            raise ValueError("constant")

        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                          parse_constant=_constant)
    except Exception as exc:
        raise _review_bad() from exc
    if not isinstance(data, dict):
        raise _review_bad()
    return data


@contextlib.contextmanager
def review_root_lock(t_dir, root_sid, timeout=None):
    root_dir = review_root_dir(t_dir, root_sid)
    _review_dir_safe(root_dir, missing_ok=False)
    lock_path = os.path.join(root_dir, "root.lock")
    fd = None
    locked = False
    try:
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            fst = os.fstat(fd)
            if (not stat.S_ISREG(fst.st_mode)
                    or fst.st_uid != os.geteuid()
                    or stat.S_IMODE(fst.st_mode) != 0o600):
                raise _review_bad()
            limit = (REVIEW_LOCK_TIMEOUT if timeout is None
                     else float(timeout))
            deadline = time.monotonic() + limit
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError as exc:
                    if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK,
                                     errno.EACCES, errno.EINTR):
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise ControlledTransitionError(
                                6, "E_ROUTE_DENIED",
                                "review_lock_busy") from exc
                        time.sleep(min(0.01, remaining))
                        continue
                    raise _review_bad() from exc
        except ControlledTransitionError:
            raise
        except OSError as exc:
            raise _review_bad() from exc
        yield lock_path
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


_REVIEW_SNAPSHOT_KEYS = (
    "schema", "snapshot_version", "sid", "root_sid", "card_id",
    "root_card_id", "round", "parent_sid", "task_spec", "domain_id",
    "t_dir_hash", "caller_pane", "caller_grant_id", "caller_anchor",
    "caller_label", "caller_role", "caller_agent_name",
    "caller_agent_kind", "target_pane", "target_label", "target_grant_id",
    "target_agent_name", "target_agent_kind", "target_anchor",
    "target_session_digest", "target_terminal_id", "target_workspace",
    "target_machine", "machine", "target_binding_key", "record_kind",
    "route_class", "result_policy", "card_type", "timeout_s",
)
_REVIEW_CLAIM_FIELDS = (
    "version", "schema", "sid", "t_dir_hash", "domain_id", "card_id",
    "root_card_id", "root_sid", "round", "parent_sid", "caller_pane",
    "caller_grant_id", "target_pane", "target_label", "target_grant_id",
    "target_agent_name", "target_agent_kind", "target_session_digest",
    "target_terminal_id", "target_machine", "machine", "snapshot_digest",
)


def _review_claim_bad():
    return ControlledTransitionError(11, "E_ROUTE_DENIED", "review_claim")


def review_t_dir_hash(t_dir):
    if not isinstance(t_dir, str) or not t_dir:
        raise _review_bad()
    return hashlib.sha256(
        os.path.realpath(t_dir).encode("utf-8")).hexdigest()


def review_snapshot_payload(rec):
    if not isinstance(rec, dict):
        return {}
    return {key: rec.get(key) for key in _REVIEW_SNAPSHOT_KEYS}


def review_snapshot_digest(rec):
    raw = json.dumps(review_snapshot_payload(rec), sort_keys=True,
                     separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _review_claim_expected(t_dir, sid, source):
    if not isinstance(source, dict):
        raise _review_claim_bad()
    return {
        "t_dir_hash": review_t_dir_hash(t_dir),
        "domain_id": source.get("domain_id"),
        "card_id": source.get("card_id"),
        "root_card_id": source.get("root_card_id") or source.get("card_id"),
        "root_sid": source.get("root_sid") or sid,
        "round": source.get("round", 1),
        "parent_sid": source.get("parent_sid"),
        "caller_pane": source.get("caller_pane"),
        "caller_grant_id": source.get("caller_grant_id"),
        "target_pane": source.get("target_pane") or source.get("target"),
        "target_label": source.get("target_label"),
        "target_grant_id": source.get("target_grant_id"),
        "target_agent_name": source.get("target_agent_name"),
        "target_agent_kind": source.get("target_agent_kind"),
        "target_session_digest": source.get("target_session_digest"),
        "target_terminal_id": source.get("target_terminal_id"),
        "target_machine": source.get("target_machine"),
        "machine": source.get("machine"),
    }


def review_claim_evidence(t_dir, review_rec):
    if not isinstance(review_rec, dict):
        raise _review_bad()
    if review_rec.get("t_dir_hash") != review_t_dir_hash(t_dir):
        raise _review_bad()
    digest = review_rec.get("snapshot_digest")
    if (not isinstance(digest, str)
            or _REVIEW_DIGEST_RE.fullmatch(digest) is None
            or digest != review_snapshot_digest(review_rec)):
        raise _review_bad()
    sid = review_rec.get("sid")
    expected = _review_claim_expected(t_dir, sid, review_rec)
    ev = {"version": 1, "schema": "hao-review-claim-v1", "sid": sid}
    for key in ("t_dir_hash", "domain_id", "card_id", "root_card_id",
                "root_sid", "round", "parent_sid", "caller_pane",
                "caller_grant_id", "target_pane", "target_label",
                "target_grant_id", "target_agent_name",
                "target_agent_kind", "target_session_digest",
                "target_terminal_id", "target_machine", "machine"):
        ev[key] = expected[key]
    ev["snapshot_digest"] = digest
    return ev


def review_claim_validate(ev, t_dir, sid, source, *, require_claimed_at=False,
                          now=None):
    if not isinstance(ev, dict):
        raise _review_claim_bad()
    required = set(_REVIEW_CLAIM_FIELDS)
    allowed = required | {"claimed_at"}
    keys = set(ev.keys())
    if not required <= keys or not keys <= allowed:
        raise _review_claim_bad()
    if (isinstance(ev.get("version"), bool) or ev.get("version") != 1
            or ev.get("schema") != "hao-review-claim-v1"
            or ev.get("sid") != sid):
        raise _review_claim_bad()
    digest = ev.get("snapshot_digest")
    if (not isinstance(digest, str)
            or _REVIEW_DIGEST_RE.fullmatch(digest) is None):
        raise _review_claim_bad()
    expected = _review_claim_expected(t_dir, sid, source)
    for key, value in expected.items():
        if ev.get(key) != value:
            raise _review_claim_bad()
    out = {key: ev.get(key) for key in _REVIEW_CLAIM_FIELDS}
    if now is not None:
        out["claimed_at"] = now
    elif require_claimed_at:
        claimed_at = ev.get("claimed_at")
        if (isinstance(claimed_at, bool)
                or not isinstance(claimed_at, (int, float))):
            raise _review_claim_bad()
        out["claimed_at"] = claimed_at
    elif "claimed_at" in ev:
        out["claimed_at"] = ev.get("claimed_at")
    return out


def review_claim_verify_loaded(t_dir, sid, review_rec, o_rec):
    if (not isinstance(o_rec, dict)
            or o_rec.get("status") != "consumed"):
        raise _review_claim_bad()
    ev = o_rec.get("review_claim")
    clean = review_claim_validate(ev, t_dir, sid, o_rec,
                                  require_claimed_at=True)
    clean_snap = review_claim_validate(ev, t_dir, sid, review_rec,
                                       require_claimed_at=True)
    if clean != clean_snap:
        raise _review_claim_bad()
    if (review_rec.get("snapshot_digest") != clean.get("snapshot_digest")
            or review_snapshot_digest(review_rec)
            != clean.get("snapshot_digest")):
        raise _review_claim_bad()
    return clean


def _review_claim_snapshot_binding(t_dir, sid, rec, ev):
    root_sid = rec.get("root_sid") or sid
    if (not isinstance(root_sid, str)
            or _REVIEW_HEX12_RE.fullmatch(root_sid) is None
            or not review_validate_by_sid_dir(t_dir)
            or not review_validate_root_dir(t_dir, root_sid)):
        raise _review_claim_bad()
    snap = review_read_json(review_round_path(t_dir, root_sid, sid))
    ptr = review_read_json(review_by_sid_path(t_dir, sid))
    if (not isinstance(snap, dict) or not isinstance(ptr, dict)
            or ptr != {"root_sid": root_sid, "sid": sid}):
        raise _review_claim_bad()
    if (snap.get("schema") != "hao-review-v1"
            or isinstance(snap.get("snapshot_version"), bool)
            or snap.get("snapshot_version") != 1
            or snap.get("sid") != sid or snap.get("root_sid") != root_sid
            or snap.get("snapshot_digest") != ev.get("snapshot_digest")
            or review_snapshot_digest(snap) != ev.get("snapshot_digest")):
        raise _review_claim_bad()
    expected_rec = _review_claim_expected(t_dir, sid, rec)
    expected_snap = _review_claim_expected(t_dir, sid, snap)
    for key in expected_rec:
        if (expected_rec[key] != ev.get(key)
                or expected_snap[key] != ev.get(key)):
            raise _review_claim_bad()
    return True


def _cleanup_remove_private_body(base, rec):
    if not isinstance(rec, dict):
        return True
    if not (rec.get("result_protected") is True
            or rec.get("result_policy") == "private"):
        return True
    handle = rec.get("result_handle")
    if handle is None:
        return True
    if (not isinstance(handle, str)
            or _PRIVATE_HANDLE_RE.fullmatch(handle) is None):
        return False
    return _safe_remove_private_body(base, handle)


def _cleanup_private_round_bodies(base, ttl_s, all_, now):
    try:
        bst = os.lstat(base)
    except OSError:
        return
    if not _is_private_0700_dir(bst):
        return
    try:
        if (not review_validate_base(base)
                or not review_validate_by_sid_dir(base)):
            return
        bydir = os.path.join(review_store_dir(base), "by-sid")
        names = sorted(
            fn for fn in os.listdir(bydir)
            if fn.endswith(".json")
            and _REVIEW_HEX12_RE.fullmatch(fn[:-5]))
    except Exception:
        return
    try:
        pst = os.lstat(os.path.join(base, ".private-results"))
    except OSError:
        return
    if not _is_private_0700_dir(pst):
        return
    for fn in names:
        sid = fn[:-5]
        try:
            ptr = review_read_json(review_by_sid_path(base, sid))
            if (not isinstance(ptr, dict)
                    or set(ptr) != {"root_sid", "sid"}
                    or ptr.get("sid") != sid):
                continue
            root = ptr.get("root_sid")
            if (not isinstance(root, str)
                    or _REVIEW_HEX12_RE.fullmatch(root) is None):
                continue
            if not review_validate_root_dir(base, root):
                continue
            rec = review_read_json(review_round_path(base, root, sid))
            if (not isinstance(rec, dict) or rec.get("sid") != sid
                    or rec.get("root_sid") != root):
                continue
            state = rec.get("review_state")
            if state not in ("accepted", "rework_requested"):
                continue
            if not all_:
                ts = (rec.get("accepted_at")
                      if state == "accepted" else rec.get("updated_at"))
                if (not isinstance(ts, (int, float))
                        or isinstance(ts, bool) or not math.isfinite(ts)):
                    ts = rec.get("updated_at")
                if (not isinstance(ts, (int, float))
                        or isinstance(ts, bool) or not math.isfinite(ts)):
                    continue
                if now - ts <= ttl_s:
                    continue
            raw = _read_private_raw_file(
                os.path.join(base, sid + ".json"), "task record",
                2 * 1024 * 1024)
            if raw is None:
                continue
            t_rec = json.loads(raw.decode("utf-8"))
            if (not isinstance(t_rec, dict)
                    or t_rec.get("status") != "consumed"
                    or t_rec.get("result_protected") is not True):
                continue
            review_claim_verify_loaded(base, sid, rec, t_rec)
            handle = t_rec.get("result_handle")
            if (not isinstance(handle, str)
                    or _PRIVATE_HANDLE_RE.fullmatch(handle) is None):
                continue
            _safe_remove_private_body(base, handle)
        except Exception:
            continue


class Ledger:
    def __init__(self):
        # Lazy on purpose: constructing a Ledger must not create anything.
        pass

    def _rw(self, shortid, fn, lock_timeout=5.0, create=True):
        p = _path(shortid)
        if not create and not os.path.exists(p):
            return None
        if create:
            base = _ensure_dir()
        else:
            base = os.path.dirname(p)
            if not os.path.isdir(base):
                return None
        with open(p + ".lock", "a+") as lf:
            try:
                os.chmod(lf.name, 0o600)
            except OSError:
                pass
            deadline = time.time() + lock_timeout
            while True:
                try:
                    fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.time() >= deadline:
                        raise TimeoutError(f"ledger lock timeout: {shortid}")
                    time.sleep(0.05)
            rec = {}
            exists = os.path.exists(p)
            if not exists and not create:
                fcntl.flock(lf, fcntl.LOCK_UN)
                return None
            if exists:
                with open(p) as f:
                    rec = json.load(f)
            fn(rec)
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                os.chmod(tmp, 0o600)
                json.dump(rec, f)
            os.replace(tmp, p)
            fcntl.flock(lf, fcntl.LOCK_UN)
        return rec

    def prepare_pi_dispatch(self, *, target, shortid, expected_running,
                            expected_result, fields, machine=None,
                            machine_match=None, machine_maybe=None,
                            destination=None):
        """Prepare one ordinary Pi dispatch transaction (local or remote).

        Entry acquires the machine-scoped per-pane placeholder and the record
        locks without waiting, verifies the frozen snapshot under those locks,
        and stages the new record plus old-record cancellation copies before
        the final input check.  The yielded transaction's ``commit``
        publishes the staged state atomically and rolls back on failure.
        """
        return _PiDispatchTransaction(
            self, target, shortid, expected_running, expected_result,
            fields, machine=machine, machine_match=machine_match,
            machine_maybe=machine_maybe, destination=destination)

    def _controlled_txn(self, shortid, mutate_fn, now=None,
                        lock_timeout=None, deadline_mono=None):
        """Run one single-record controlled transition under ``.json.lock``.

        Never creates the record file, never unlinks the lock file, and never
        writes to disk when ``mutate_fn`` rejects or leaves the record
        unchanged.
        """
        p = _path(shortid)
        lp = p + ".lock"
        base = os.path.dirname(p)
        fd = None
        locked = False
        tmp = None
        try:
            try:
                fd = os.open(lp, os.O_CREAT | os.O_RDWR
                             | getattr(os, "O_NOFOLLOW", 0), 0o600)
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                    raise ControlledTransitionError(
                        8, "E_ROUTE_DENIED", "lock_failed")
                _flock_ex_bounded(
                    fd, timeout=5.0 if lock_timeout is None
                    else max(0.0, float(lock_timeout)))
                locked = True
            except ControlledTransitionError:
                raise
            except TimeoutError:
                if lock_timeout is not None:
                    raise ControlledTransitionError(
                        4, "E_WAIT_TIMEOUT", "lock_timeout")
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "lock_failed")
            except OSError:
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "lock_failed")
            if deadline_mono is not None and time.monotonic() >= deadline_mono:
                raise ControlledTransitionError(
                    4, "E_WAIT_TIMEOUT", "claim_deadline")
            if not os.path.exists(p):
                raise ControlledTransitionError(3, "E_ROUTE_DENIED", "missing")
            try:
                with open(p, encoding="utf-8") as fh:
                    raw_before = fh.read()
                rec = json.loads(raw_before)
                if not isinstance(rec, dict):
                    raise ValueError("record is not an object")
            except (OSError, ValueError):
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "read_failed")
            ts = time.time() if now is None else now
            result, changed = mutate_fn(rec, ts)
            if not changed:
                return result
            if deadline_mono is not None and time.monotonic() >= deadline_mono:
                raise ControlledTransitionError(
                    4, "E_WAIT_TIMEOUT", "claim_deadline")
            try:
                tmp = f"{p}.tmp.{os.getpid()}.{os.urandom(4).hex()}"
                wfd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY
                              | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    with os.fdopen(wfd, "w", encoding="utf-8") as fh:
                        wfd = None
                        json.dump(rec, fh, separators=(",", ":"))
                        fh.flush()
                        os.fsync(fh.fileno())
                finally:
                    if wfd is not None:
                        os.close(wfd)
                os.replace(tmp, p)
                tmp = None
                synced = False
                last_sync_error = None
                for _attempt in range(2):
                    dfd = None
                    try:
                        dfd = os.open(base, os.O_RDONLY)
                        os.fsync(dfd)
                        synced = True
                    except Exception as exc:
                        last_sync_error = exc
                    finally:
                        if dfd is not None:
                            try:
                                os.close(dfd)
                            except OSError:
                                pass
                    if synced:
                        break
                if not synced:
                    try:
                        _raw_atomic_write_file(
                            base, os.path.basename(p),
                            raw_before.encode("utf-8"))
                    except Exception:
                        pass
                    raise ControlledTransitionError(
                        8, "E_ROUTE_DENIED", "write_failed") from last_sync_error
            except ControlledTransitionError:
                raise
            except Exception:
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "write_failed")
            if rec.get("status") != "running":
                remove_locator_pointer(shortid)
            return result
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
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

    def confirm_state_dir_sync(self):
        return confirm_state_dir_sync()

    @staticmethod
    def _controlled_expiry_ok(rec, ts):
        expires = rec.get("expires_at")
        return (not isinstance(expires, bool)
                and isinstance(expires, (int, float))
                and math.isfinite(expires) and ts < expires)

    def complete_controlled_once(self, shortid, *, expected_kind,
                                 expected_token, expected_caller_grant_id,
                                 expected_target_grant_id, expected_snapshot,
                                 summary, now=None):
        captured = {}

        def mutate(rec, ts):
            if rec.get("record_kind") != expected_kind:
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "wrong_kind")
            if rec.get("status") == "consumed":
                raise ControlledTransitionError(3, "E_ROUTE_DENIED", "consumed")
            if rec.get("status") != "running":
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "not_running")
            if rec.get("delivery") != "sent":
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "not_sent")
            if not self._controlled_expiry_ok(rec, ts):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "expired")
            if not hmac.compare_digest(str(rec.get("token") or ""),
                                       str(expected_token or "")):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "token")
            if rec.get("caller_grant_id") != expected_caller_grant_id:
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "caller")
            if (expected_kind == "trusted_peer"
                    and rec.get("target_grant_id") != expected_target_grant_id):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "target")
            if isinstance(expected_snapshot, dict):
                for key, value in expected_snapshot.items():
                    if rec.get(key) != value:
                        raise ControlledTransitionError(
                            11, "E_ROUTE_DENIED", "snapshot")
            if rec.get("result_policy") == "private":
                _save_private_result(rec, summary)
                stored_summary = None
            else:
                stored_summary = summary
            rec.update(status="done", summary=stored_summary, done_at=ts,
                       updated=ts, reply_version=1)
            captured.update({
                "record_kind": rec.get("record_kind"),
                "receipt_version": rec.get("receipt_version"),
                "machine": rec.get("machine"),
                "target_machine": rec.get("target_machine"),
                "target_pane": rec.get("target_pane"),
                "target": rec.get("target"),
            })
            return ({"ok": True, "shortid": shortid, "status": "done",
                     "reply_version": 1, "done_at": ts}, True)
        result = self._controlled_txn(shortid, mutate, now=now)
        if (isinstance(result, dict) and result.get("status") == "done"
                and captured.get("record_kind") in (
                    "trusted_peer", "cross_tier_downlink")
                and captured.get("receipt_version") is None
                and isinstance(shortid, str) and shortid):
            try:
                release_receipt_occupancy(
                    captured.get("machine")
                    or captured.get("target_machine")
                    or LOCAL_SEAT_MACHINE_KEY,
                    captured.get("target_pane") or captured.get("target"),
                    shortid)
            except Exception:
                pass
        return result

    def claim_and_consume_controlled(self, shortid, *, expected_kind,
                                     expected_token,
                                     expected_caller_grant_id,
                                     expected_target_grant_id,
                                     expected_snapshot,
                                     expected_reply_version, now=None,
                                     review_claim=None, lock_timeout=None,
                                     deadline_mono=None):
        def mutate(rec, ts):
            if rec.get("record_kind") != expected_kind:
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "wrong_kind")
            if rec.get("status") == "consumed":
                raise ControlledTransitionError(3, "E_ROUTE_DENIED", "consumed")
            if rec.get("status") != "done":
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "not_done")
            if not self._controlled_expiry_ok(rec, ts):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "expired")
            if not hmac.compare_digest(str(rec.get("token") or ""),
                                       str(expected_token or "")):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "token")
            if rec.get("caller_grant_id") != expected_caller_grant_id:
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "caller")
            if (expected_kind == "trusted_peer"
                    and rec.get("target_grant_id") != expected_target_grant_id):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "target")
            if isinstance(expected_snapshot, dict):
                for key, value in expected_snapshot.items():
                    if rec.get(key) != value:
                        raise ControlledTransitionError(
                            11, "E_ROUTE_DENIED", "snapshot")
            if rec.get("reply_version") != expected_reply_version:
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "reply_version")
            if rec.get("result_policy") == "private":
                _verify_private_result(rec)
            claim_copy = None
            if review_claim is not None:
                if (rec.get("task_version") != 2
                        or rec.get("purpose") != "assignment"
                        or not isinstance(rec.get("task_spec"), dict)):
                    raise ControlledTransitionError(
                        11, "E_ROUTE_DENIED", "review_claim")
                t_dir = state_dir()
                claim_copy = review_claim_validate(
                    review_claim, t_dir, shortid, rec, now=ts)
                _review_claim_snapshot_binding(
                    t_dir, shortid, rec, claim_copy)
            out = {"shortid": shortid, "status": "done",
                   "summary": rec.get("summary"),
                   "reply_version": rec.get("reply_version")}
            saved = {key: rec.get(key) for key in (
                "record_kind", "target", "target_pane", "machine",
                "target_machine", "caller_pane", "caller_grant_id",
                "target_grant_id", "target_label", "target_terminal_id",
                "target_session_digest", "target_agent_name",
                "target_role", "target_agent_kind", "target_anchor",
                "target_workspace", "target_binding_key", "domain_id",
                "card_id", "root_card_id", "root_sid", "round",
                "parent_sid", "task_version", "purpose", "route_class",
                "card_type", "result_policy", "caller_label",
                "caller_role", "caller_agent_name", "caller_agent_kind")}
            private_handle = rec.get("result_handle") if rec.get("result_policy") == "private" else None
            pull_ack = None
            if rec.get("receipt_version") == 2:
                pull_ack = {key: rec.get(key) for key in (
                    "shortid", "receipt_ref", "machine", "target_pane", "card_id",
                    "expires_at", "receipt_version", "caller_anchor", "domain_id",
                    "target_binding_key", "target_label", "target_grant_id",
                    "target_agent_name", "target_session_digest", "target_terminal_id",
                    "target_anchor", "caller_pane", "caller_grant_id", "reply_version")}
            rec.clear()
            tomb = {
                "record_kind": saved["record_kind"],
                "status": "consumed",
                "shortid": shortid,
                "target": saved["target"],
                "target_pane": saved["target_pane"],
                "machine": saved["machine"],
                "target_machine": saved["target_machine"],
                "caller_pane": saved["caller_pane"],
                "caller_grant_id": saved["caller_grant_id"],
                "target_grant_id": saved["target_grant_id"],
                "target_label": saved["target_label"],
                "target_terminal_id": saved["target_terminal_id"],
                "target_session_digest": saved["target_session_digest"],
                "target_agent_name": saved["target_agent_name"],
                "target_role": saved["target_role"],
                "target_agent_kind": saved["target_agent_kind"],
                "target_anchor": saved["target_anchor"],
                "consumed_at": ts,
                "updated": ts,
            }
            if claim_copy is not None:
                for key in (
                        "target_workspace", "target_binding_key",
                        "domain_id", "card_id", "root_card_id", "root_sid",
                        "round", "parent_sid", "task_version", "purpose",
                        "route_class", "card_type", "result_policy",
                        "caller_label", "caller_role", "caller_agent_name",
                        "caller_agent_kind"):
                    tomb[key] = saved.get(key)
                tomb["review_claim"] = claim_copy
            if private_handle is not None:
                tomb["result_handle"] = private_handle
                tomb["result_protected"] = True
            if pull_ack is not None:
                tomb["pull_ack"] = pull_ack
                tomb["receipt_version"] = 2
            rec.update(tomb)
            return (out, True)
        return self._controlled_txn(
            shortid, mutate, now=now, lock_timeout=lock_timeout,
            deadline_mono=deadline_mono)

    def cancel_controlled_running(self, shortid, *, expected_kind,
                                  expected_token, expected_caller_grant_id,
                                  expected_target_grant_id, now=None):
        def mutate(rec, ts):
            if rec.get("record_kind") != expected_kind:
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "wrong_kind")
            if rec.get("status") == "consumed":
                raise ControlledTransitionError(3, "E_ROUTE_DENIED", "consumed")
            status = rec.get("status")
            if status == "done":
                raise ControlledTransitionError(
                    6, "E_ROUTE_DENIED", "already_done")
            if status == "cancelled":
                return ({"changed": False, "status": "cancelled"}, False)
            if status != "running":
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "not_running")
            if not hmac.compare_digest(str(rec.get("token") or ""),
                                       str(expected_token or "")):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "token")
            if rec.get("caller_grant_id") != expected_caller_grant_id:
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "caller")
            if (expected_kind == "trusted_peer"
                    and rec.get("target_grant_id") != expected_target_grant_id):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "target")
            rec["status"] = "cancelled"
            rec["cancelled_at"] = ts
            rec["updated"] = ts
            rec.pop("summary", None)
            return ({"changed": True, "status": "cancelled"}, True)
        result = self._controlled_txn(shortid, mutate, now=now)
        if isinstance(result, dict) and result.get("changed") is True:
            try:
                remove_origin_locator(shortid)
            except Exception:
                pass
        return result

    def write_running(self, shortid, **fields):
        def go(rec):
            if rec.get("status") == "done":
                return  # never downgrade done -> running
            rec.update(fields)
            rec["status"] = "running"
            rec.setdefault("created", time.time())
            rec["updated"] = time.time()
        return self._rw(shortid, go)

    def reserve_protected(self, shortid, target=None, machine=None,
                          fields=None, before_write=None, egress_prepare=None,
                          machine_match=None):
        """Atomically reserve a protected task when no active protected task
        exists on the same target/machine.

        Protected writes never degrade to best-effort.  ``before_write`` (for
        example the audit intent writer) runs inside the boundary lock before
        the record file is created; if it raises, no record is written.
        When ``egress_prepare`` is provided, it mutates a deep copy of the
        egress state inside the lock before ``before_write``; the updated
        state is written atomically with the record and rolled back together.
        """
        p = _path(shortid)
        task_base = _ensure_dir()
        ctrl_base = _control_write_dir()
        lf = _boundary_lock(ctrl_base)
        try:
            for fn in os.listdir(task_base):
                if not fn.endswith(".json") or fn == shortid + ".json":
                    continue
                try:
                    with open(os.path.join(task_base, fn)) as f:
                        old = json.load(f)
                except Exception:
                    continue
                if (old.get("target_pane", old.get("target")) == target
                        and _same_machine(
                            old, machine, machine_match, target_machine=True)
                        and _record_occupies_seat(old)):
                    raise ProtectedConflict(fn[:-5])
            new_egress = None
            if egress_prepare is not None:
                old_state = _read_egress_state(ctrl_base)
                new_state = copy.deepcopy(old_state)
                egress_prepare(new_state)
                new_egress = new_state
            if before_write is not None:
                before_write()
            rec = {}
            if isinstance(fields, dict):
                for key, value in fields.items():
                    if key in _PROTECTED_FORBIDDEN:
                        continue
                    rec[key] = value
            if target is not None:
                rec["target"] = target
                rec["target_pane"] = target
            rec["machine"] = machine
            rec["target_machine"] = machine
            rec["status"] = "running"
            rec.setdefault("delivery", "pending")
            now = time.time()
            rec.setdefault("created", now)
            rec["updated"] = now
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                os.chmod(tmp, 0o600)
                json.dump(rec, f)
            os.replace(tmp, p)
            if new_egress is not None:
                try:
                    _write_egress_state(ctrl_base, new_egress, sync=True)
                except Exception:
                    _remove(p)
                    raise
            return rec
        finally:
            _unlock(lf)

    def seat_busy_controlled(self, target, machine, machine_match=None):
        """True when a controlled or protected active task owns ``target``."""
        base = state_dir()
        if not os.path.isdir(base):
            return False
        try:
            names = os.listdir(base)
        except OSError:
            raise ControlledTransitionError(8, "E_ROUTE_DENIED", "bad_record")
        now = time.time()
        for fn in names:
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(base, fn)) as f:
                    rec = json.load(f)
            except Exception:
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "bad_record")
            if not isinstance(rec, dict):
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "bad_record")
            if (rec.get("target_pane") or rec.get("target")) != target:
                continue
            if not _same_machine(rec, machine, machine_match,
                                 target_machine=True):
                continue
            if not _record_occupies_seat(rec):
                continue
            if rec.get("record_kind") in ("trusted_peer",
                                          "cross_tier_downlink"):
                expires = rec.get("expires_at")
                if (rec.get("status") == "running"
                        and not isinstance(expires, bool)
                        and isinstance(expires, (int, float))
                        and math.isfinite(expires) and now >= expires):
                    continue
            return True
        return False

    def create_controlled_exclusive(self, shortid, fields):
        """Atomically create one new controlled record without overwriting."""
        p = _path(shortid)
        base = os.path.dirname(p)
        rec = dict(fields)
        rec["shortid"] = shortid
        tmp = f"{p}.tmp.{os.getpid()}.{os.urandom(4).hex()}"
        fd = None
        linked = False
        try:
            data = json.dumps(rec, ensure_ascii=True, separators=(",", ":"))
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            raw = data.encode("ascii")
            written = 0
            while written < len(raw):
                written += os.write(fd, raw[written:])
            os.fsync(fd)
            os.close(fd)
            fd = None
            try:
                os.link(tmp, p)
            except FileExistsError:
                raise ControlledTransitionError(
                    11, "E_ROUTE_DENIED", "duplicate_sid")
            linked = True
            try:
                os.unlink(tmp)
                tmp = None
            except OSError:
                pass
            dfd = None
            try:
                dfd = os.open(base, os.O_RDONLY)
                os.fsync(dfd)
            except OSError:
                raise ControlledTransitionError(
                    8, "E_ROUTE_DENIED", "create_failed")
            finally:
                if dfd is not None:
                    try:
                        os.close(dfd)
                    except OSError:
                        pass
            if os.path.realpath(base) != os.path.realpath(
                    default_state_dir_without_env()):
                try:
                    _ptr_ok = write_locator_pointer(shortid, base)
                except Exception:
                    _ptr_ok = False
                if not _ptr_ok:
                    raise ControlledTransitionError(
                        8, "E_ROUTE_DENIED", "locator_pointer_failed")
            return rec
        except ControlledTransitionError:
            if linked:
                try:
                    os.unlink(p)
                except OSError:
                    pass
            raise
        except Exception:
            if linked:
                try:
                    os.unlink(p)
                except OSError:
                    pass
            raise ControlledTransitionError(
                8, "E_ROUTE_DENIED", "create_failed")
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def mark_controlled_failed(self, shortid, expected_token, delivery="failed",
                               delivery_state=None):
        """Mark one running controlled record failed after a prompt error."""
        def mutate(rec, ts):
            if not hmac.compare_digest(str(rec.get("token") or ""),
                                       str(expected_token or "")):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "token")
            if rec.get("status") != "running":
                return ({"changed": False, "status": rec.get("status")}, False)
            rec["status"] = "cancelled"
            rec["delivery"] = delivery
            if delivery_state is not None:
                rec["delivery_state"] = delivery_state
            rec["updated"] = ts
            return ({"changed": True, "status": "cancelled"}, True)
        result = self._controlled_txn(shortid, mutate)
        if (isinstance(result, dict)
                and result.get("changed") is True
                and result.get("status") == "cancelled"):
            try:
                remove_origin_locator(shortid)
            except Exception:
                pass
        return result

    def mark_controlled_delivery_unverified(self, shortid, expected_token):
        """Mark one running controlled record's delivery as unverified.

        Keeps status ``running`` and delivery ``sent`` so an already delivered
        task can still complete normally, and leaves the origin locator,
        expiry, and timestamps untouched.
        """
        def mutate(rec, ts):
            if rec.get("status") != "running":
                return ({"changed": False, "status": rec.get("status")}, False)
            if not hmac.compare_digest(str(rec.get("token") or ""),
                                       str(expected_token or "")):
                raise ControlledTransitionError(11, "E_ROUTE_DENIED", "token")
            rec["delivery_state"] = "pending_verification"
            return ({"changed": True,
                     "delivery_state": "pending_verification"}, True)

        return self._controlled_txn(shortid, mutate)

    def mark_protected_delivery(self, shortid, delivery):
        if delivery not in ("pending", "sent", "uncertain", "failed"):
            raise ValueError("invalid protected delivery state")
        p = _path(shortid)
        base = _ensure_dir()
        lf = _boundary_lock(base)
        try:
            if not os.path.exists(p):
                return None
            with open(p) as f:
                rec = json.load(f)
            rec["delivery"] = delivery
            if delivery == "uncertain":
                rec["uncertain"] = True
            else:
                rec.pop("uncertain", None)
            rec["updated"] = time.time()
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                os.chmod(tmp, 0o600)
                json.dump(rec, f)
            os.replace(tmp, p)
            return rec
        finally:
            _unlock(lf)

    def write_done(self, shortid, create=True, **fields):
        def go(rec):
            rec.update(fields)
            rec["status"] = "done"
            rec["updated"] = time.time()
        return self._rw(shortid, go, create=create)

    def mark_release_pending(self, shortid):
        """Keep a one-way record occupying its seat while release runs."""
        def go(rec):
            rec["release_pending"] = True
            rec["updated"] = time.time()
        return self._rw(shortid, go, create=False)

    def mark_release_failed(self, shortid):
        """Keep a one-way record occupying its seat after a failed release."""
        def go(rec):
            rec["status"] = "running"
            rec["release_failed"] = True
            rec.pop("release_pending", None)
            rec["updated"] = time.time()
        return self._rw(shortid, go, create=False)

    def heartbeat(self, shortid):
        # field-level merge of updated only; never creates a stub record.
        if not os.path.exists(_path(shortid)):
            return None
        return self._rw(shortid,
                        lambda rec: rec.__setitem__("updated", time.time()),
                        create=False)

    def get(self, shortid):
        p = _path(shortid)
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return json.load(f)

    def running_for(self, target, machine=None, machine_match=None,
                    failures=None):
        """Running task records whose target pane is `target`, oldest first.

        When ``failures`` is a list, unreadable record files are recorded
        there instead of being silently skipped; missing files are skipped.
        """
        base = state_dir()
        out = []
        if not os.path.isdir(base):
            return out
        for fn in os.listdir(base):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(base, fn)) as f:
                    rec = json.load(f)
            except FileNotFoundError:
                continue
            except Exception:
                if failures is not None:
                    failures.append(fn)
                continue
            if (not _controlled_expired_running(rec)
                    and _record_occupies_seat(rec)
                    and rec.get("target") == target
                    and _same_machine(rec, machine, machine_match)):
                rec = dict(rec)
                rec["shortid"] = fn[:-5]
                out.append(rec)
        out.sort(key=lambda r: r.get("created") or 0)
        return out

    def cancelled_for(self, target, machine=None):
        """Cancelled task records whose target pane is `target`, oldest first."""
        base = state_dir()
        out = []
        if not os.path.isdir(base):
            return out
        for fn in os.listdir(base):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(base, fn)) as f:
                    rec = json.load(f)
            except Exception:
                continue
            if (rec.get("status") == "cancelled" and rec.get("target") == target
                    and (rec.get("machine") or None) == (machine or None)):
                rec = dict(rec)
                rec["shortid"] = fn[:-5]
                out.append(rec)
        out.sort(key=lambda r: r.get("created") or 0)
        return out

    def cancel(self, shortid, extra=None):
        """Cancel a record. `extra` fields are merged into it (a dispatch
        that supersedes the record tags it with `superseded_by`)."""
        if not os.path.exists(_path(shortid)):
            return 3
        rc = 0

        def go(rec):
            nonlocal rc
            if rec.get("status") == "done":
                rc = 6  # done > cancelled, no-op
            else:
                rec["status"] = "cancelled"
                rec["cancelled_at"] = time.time()
                rec["updated"] = time.time()
                if extra:
                    rec.update(extra)
                rc = 0
        if self._rw(shortid, go, create=False) is None:
            return 3
        return rc

    def mark_interrupted(self, shortid):
        """Mark a cancelled record as interrupted; waiters/tidy consume it."""
        def go(rec):
            rec["interrupted"] = True
            rec["interrupted_at"] = time.time()
            rec["updated"] = time.time()
        return self._rw(shortid, go, create=False)

    def consume(self, shortid, keep_result=False):
        """Delete a consumed record and its per-record artifacts.

        Call after wait observes done/cancelled, or after result reads a file.
        keep_result=True leaves a file-mode record/result for `hao result`.
        """
        if keep_result:
            return False
        p = _path(shortid)
        base = os.path.dirname(p)
        result_path = None
        if os.path.exists(p):
            try:
                with open(p) as f:
                    result_path = (json.load(f) or {}).get("result_path")
            except Exception:
                result_path = None
        lock_path = p + ".lock"
        removed = False
        if os.path.exists(lock_path) and os.path.exists(p):
            try:
                with open(lock_path, "a+") as lf:
                    deadline = time.time() + 5.0
                    while True:
                        try:
                            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except OSError:
                            if time.time() >= deadline:
                                break  # best-effort: never wedge a wait return
                            time.sleep(0.05)
                    removed = _remove(p)
                    _remove(lock_path)
                    fcntl.flock(lf, fcntl.LOCK_UN)
            except OSError:
                removed = _remove(p)
                _remove(lock_path)
        elif os.path.exists(p):
            removed = _remove(p)
            _remove(lock_path)
        _remove_tree(os.path.join(base, shortid))
        if result_path:
            results = os.path.realpath(
                os.path.join(os.path.dirname(state_dir()), "results"))
            rp = os.path.realpath(result_path)
            if rp.startswith(results + os.sep):
                _remove(rp)
        if removed:
            remove_locator_pointer(shortid)
        self._tidy()
        return removed

    def tidy(self):
        self._tidy()

    def tidy_cancelled(self, is_running, max_age=3600, force=False):
        """Remove cancelled tombstones whose target is no longer running
        or whose cancellation is older than max_age. Callers must invoke
        this only from state-changing commands, doctor, or clean."""
        removed = 0
        base = state_dir()
        if not os.path.isdir(base):
            return removed
        try:
            names = os.listdir(base)
        except OSError:
            return removed
        now = time.time()
        for fn in names:
            if not fn.endswith(".json"):
                continue
            sid = fn[:-5]
            try:
                with open(os.path.join(base, fn)) as f:
                    rec = json.load(f)
            except Exception:
                continue
            if _is_controlled_rec(rec):
                continue
            if rec.get("status") != "cancelled":
                continue
            if rec.get("interrupted"):
                interrupted_at = rec.get("interrupted_at",
                                         rec.get("updated", 0))
                heartbeat_age = now - rec.get("updated", 0)
                if not force and (now - interrupted_at <= 60
                                  or heartbeat_age <= 60):
                    continue
                if self.consume(sid):
                    removed += 1
                continue
            cancelled_at = _cancelled_ts(rec)
            try:
                running = bool(is_running(rec))
            except Exception:
                running = True  # unreadable peer state: retain for a retry
            if force or now - cancelled_at > max_age or not running:
                if self.consume(sid):
                    removed += 1
        return removed

    def _tidy(self):
        """Collect orphan locks/results and remove the empty state tree."""
        base = state_dir()
        if not os.path.isdir(base):
            return
        try:
            names = os.listdir(base)
        except OSError:
            return
        for fn in names:
            path = os.path.join(base, fn)
            if fn.endswith(".json.lock"):
                sid = fn[:-len(".json.lock")]
                if not os.path.exists(os.path.join(base, sid + ".json")):
                    _remove(path)
            elif (os.path.isdir(path) and not os.path.islink(path)
                  and not fn.startswith(".") and fn not in REVIEW_HIDDEN_DIRS):
                if not os.path.exists(os.path.join(base, fn + ".json")):
                    _remove_tree(path)
        # legacy cleanup lock no longer used
        try:
            names = os.listdir(base)
        except OSError:
            return
        if any(fn in REVIEW_HIDDEN_DIRS for fn in names):
            return
        if any(fn.endswith(".json") for fn in names):
            return
        _remove(os.path.join(base, ".cleanup.lock"))
        try:
            os.rmdir(base)
        except OSError:
            return
        parent = os.path.dirname(base)
        while os.path.basename(parent).startswith("hao"):
            try:
                os.rmdir(parent)
            except OSError:
                break
            parent = os.path.dirname(parent)

    def egress_peek_config(self):
        """Read the active frozen config snapshot without creating state."""
        try:
            base = trust_dir()
        except TrustBindingError as exc:
            raise EgressStateError("egress state permissions") from exc
        path = os.path.join(base, EGRESS_STATE_NAME)
        if not os.path.lexists(path):
            return None
        lf = _boundary_lock(base)
        try:
            return copy.deepcopy(_read_egress_state(base).get("config"))
        finally:
            _unlock(lf)

    def egress_reserve(self, shortid, target, machine, fields, prepare,
                       before_write=None, busy_check=None, machine_match=None):
        """Atomically validate, reserve, audit-intent, and write one egress task.

        ``prepare(new_state)`` runs inside the boundary lock on a deep copy of
        the session egress state and returns a caller context after mutating
        the reservation.  The target busy scan runs before the audit intent
        callback; any exception leaves the stored state untouched.
        """
        p = _path(shortid)
        task_base = _ensure_dir()
        ctrl_base = _control_write_dir()
        lf = _boundary_lock(ctrl_base)
        try:
            old_state = _read_egress_state(ctrl_base)
            new_state = copy.deepcopy(old_state)
            ctx = prepare(new_state)
            for fn in os.listdir(task_base):
                if not fn.endswith(".json") or fn == shortid + ".json":
                    continue
                try:
                    with open(os.path.join(task_base, fn),
                              encoding="utf-8") as fh:
                        old = json.load(fh)
                except Exception:
                    continue
                if (_record_occupies_seat(old)
                        and old.get("target", old.get("target_pane")) == target
                        and _same_machine(old, machine, machine_match)):
                    raise EgressBusy(fn[:-5])
            if busy_check is not None:
                busy_check()
            if before_write is not None:
                before_write()
            rec = dict(fields)
            rec["status"] = "running"
            rec.setdefault("delivery", "pending")
            now = time.time()
            rec.setdefault("created", now)
            rec["updated"] = now
            old_rec = None
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8") as fh:
                        old_rec = fh.read()
                except Exception:
                    old_rec = None
            _write_json_atomic(p, rec)
            try:
                _write_egress_state(ctrl_base, new_state)
            except Exception:
                try:
                    if old_rec is None:
                        _remove(p)
                    else:
                        with open(p, "w", encoding="utf-8") as fh:
                            fh.write(old_rec)
                        os.chmod(p, 0o600)
                except Exception:
                    pass
                raise
            return ctx
        finally:
            _unlock(lf)

    def egress_mark(self, shortid, status, delivery=None, ticket_id=None,
                    block_session=False):
        """Update reservation delivery state and the task record atomically."""
        ctrl_base = _control_write_dir()
        lf = _boundary_lock(ctrl_base)
        try:
            state = _read_egress_state(ctrl_base)
            now = time.time()
            delivery = delivery or status
            if ticket_id:
                ticket = state.get("tickets", {}).get(ticket_id)
                if isinstance(ticket, dict):
                    ticket["status"] = status
                    ticket["delivery"] = delivery
                    ticket["updated"] = now
                slots = state.get("slots", {})
                if isinstance(slots, dict):
                    for slot_map in slots.values():
                        if not isinstance(slot_map, dict):
                            continue
                        for entry in slot_map.values():
                            if (isinstance(entry, dict)
                                    and entry.get("ticket") == ticket_id
                                    and entry.get("status") not in (
                                        "skipped", "withdrawn")):
                                entry["status"] = status
                                entry["delivery"] = delivery
                                entry["updated"] = now
                groups = state.get("groups", {})
                for entry in groups.values() if isinstance(groups, dict) else []:
                    if isinstance(entry, dict) and entry.get("ticket") == ticket_id:
                        entry["status"] = status
                        entry["delivery"] = delivery
                        entry["updated"] = now
            if block_session:
                state["blocked"] = "audit_pending"
            _write_egress_state(ctrl_base, state)
            p = _path(shortid)
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8") as fh:
                        rec = json.load(fh)
                    if isinstance(rec, dict):
                        rec["delivery"] = delivery
                        rec["egress_status"] = status
                        rec["updated"] = now
                        _write_json_atomic(p, rec)
                except Exception:
                    pass
        finally:
            _unlock(lf)

    def egress_note_reply(self, shortid, requested):
        """Record a completed release reply's public-guide request or skip."""
        try:
            ctrl_base = trust_dir()
        except TrustBindingError as exc:
            raise EgressStateError("egress state permissions") from exc
        path = os.path.join(ctrl_base, EGRESS_STATE_NAME)
        if not os.path.exists(path):
            return False
        lf = _boundary_lock(ctrl_base)
        try:
            state = _read_egress_state(ctrl_base)
            p = _path(shortid)
            if not os.path.exists(p):
                return False
            try:
                with open(p, encoding="utf-8") as fh:
                    rec = json.load(fh)
            except Exception:
                return False
            if not isinstance(rec, dict) or rec.get("egress_kind") != "release":
                return False
            tid = rec.get("egress_ticket")
            ticket = state.get("tickets", {}).get(tid)
            if not isinstance(ticket, dict):
                return False
            config = state.get("config") or {}
            guide = None
            for item in config.get("release_tickets", []):
                if (isinstance(item, dict)
                        and item.get("guide_for") == tid):
                    guide = item
                    break
            if guide is None:
                return False
            now = time.time()
            if requested:
                if ticket.get("guide_requested") is True:
                    return False
                ticket["guide_requested"] = True
                ticket["updated"] = now
            else:
                if ticket.get("guide_requested") is True:
                    return False
                if ticket.get("guide_skipped") is True:
                    return False
                ticket["guide_skipped"] = True
                ticket["updated"] = now
                gid = guide.get("id")
                gt = state.get("tickets", {}).get(gid)
                if isinstance(gt, dict) and gt.get("status") == "pending":
                    gt["status"] = "skipped"
                    gt["delivery"] = "skipped"
                    gt["updated"] = now
                slots = state.get("slots", {})
                if isinstance(slots, dict):
                    for slot_map in slots.values():
                        if not isinstance(slot_map, dict):
                            continue
                        for entry in slot_map.values():
                            if (isinstance(entry, dict)
                                    and entry.get("ticket") == guide.get("id")
                                    and entry.get("status") == "pending"):
                                entry["status"] = "skipped"
                                entry["delivery"] = "skipped"
                                entry["updated"] = now
            _write_egress_state(ctrl_base, state)
            return True
        finally:
            _unlock(lf)

    def cleanup(self, ttl_s=86400, dry_run=False, all_=False, is_running=None):
        stats = {"removed": 0, "locks_removed": 0,
                 "dirs_removed": 0, "kept_running": 0}
        removed_ids = set()
        now = time.time()
        base = state_dir()
        if not os.path.isdir(base):
            return stats
        try:
            dfd = os.open(base, os.O_RDONLY)
        except OSError:
            return stats
        try:
            try:
                fcntl.flock(dfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return stats  # another cleanup holds the lock: conservatively skip
            for fn in os.listdir(base):
                if not fn.endswith(".json"):
                    continue
                path = os.path.join(base, fn)
                try:
                    with open(path) as f:
                        rec = json.load(f)
                except Exception:
                    continue  # skip bad JSON
                if rec.get("record_kind") in ("trusted_peer",
                                              "cross_tier_downlink"):
                    status = rec.get("status")
                    aged = now - rec.get("updated", 0) > ttl_s
                    expires_at = rec.get("expires_at")
                    expired = (not isinstance(expires_at, bool)
                               and isinstance(expires_at, (int, float))
                               and math.isfinite(expires_at)
                               and now >= expires_at)
                    if status == "consumed":
                        if rec.get("review_claim") is not None:
                            remove = False
                        else:
                            remove = all_ or aged
                    elif status == "cancelled":
                        remove = (all_ or aged
                                  or now - _cancelled_ts(rec) > 3600)
                    elif status in ("running", "done") and expired:
                        remove = all_ or aged
                    else:
                        remove = False
                    if not remove:
                        stats["kept_protected"] = (
                            stats.get("kept_protected", 0) + 1)
                        stats["kept_running"] += 1
                        continue
                    sid = fn[:-5]
                    if dry_run:
                        stats["removed"] += 1
                        removed_ids.add(sid)
                    else:
                        if (_record_needs_occupancy_check(rec)
                                and not _confirm_clear_and_release_for_record(
                                    base, sid)):
                            continue
                        if not _cleanup_remove_private_body(base, rec):
                            stats["kept_protected"] = (
                                stats.get("kept_protected", 0) + 1)
                            stats["kept_running"] += 1
                            continue
                        try:
                            os.remove(path)
                            remove_locator_pointer(sid)
                            stats["removed"] += 1
                            removed_ids.add(sid)
                        except OSError:
                            pass
                    continue
                if _is_controlled_rec(rec) and rec.get("status") != "consumed":
                    stats["kept_protected"] = stats.get("kept_protected", 0) + 1
                    stats["kept_running"] += 1
                    continue
                status = rec.get("status")
                aged = now - rec.get("updated", 0) > ttl_s
                if status == "running":
                    active = None
                    if is_running is not None and (aged or all_):
                        try:
                            active = bool(is_running(rec))
                        except Exception:
                            active = True  # unreadable peer state: conservative
                    if all_:
                        # --all may remove running records only when the
                        # target is confirmed inactive/gone; active or
                        # unreadable targets stay.
                        remove = active is False
                    else:
                        remove = aged and active is not True
                    if not remove:
                        stats["kept_running"] += 1
                elif status in ("done", "cancelled"):
                    remove = all_ or aged
                    if status == "cancelled":
                        if rec.get("interrupted") and not all_:
                            interrupted_at = rec.get("interrupted_at",
                                                     rec.get("updated", 0))
                            heartbeat_age = now - rec.get("updated", 0)
                            remove = (now - interrupted_at > 60
                                      and heartbeat_age > 60)
                        else:
                            cancelled_at = _cancelled_ts(rec)
                            remove = remove or (now - cancelled_at > 3600)
                else:
                    remove = aged
                if remove:
                    sid = fn[:-5]
                    if dry_run:
                        stats["removed"] += 1
                        removed_ids.add(sid)
                    else:
                        if (_record_needs_occupancy_check(rec)
                                and not _confirm_clear_and_release_for_record(
                                    base, sid)):
                            continue
                        if not _cleanup_remove_private_body(base, rec):
                            stats["kept_running"] += 1
                            continue
                        try:
                            os.remove(path)
                            stats["removed"] += 1
                            removed_ids.add(sid)
                        except OSError:
                            pass
            if not dry_run:
                _cleanup_private_round_bodies(base, ttl_s, all_, now)
                for _removed_sid in removed_ids:
                    try:
                        remove_origin_locator(_removed_sid)
                    except Exception:
                        pass
            # orphan locks and result directories
            for fn in os.listdir(base):
                path = os.path.join(base, fn)
                if fn.endswith(".json.lock"):
                    sid = fn[:-len(".json.lock")]
                    if (sid in removed_ids
                            or not os.path.exists(os.path.join(base, sid + ".json"))):
                        stats["locks_removed"] += 1
                        if not dry_run and not _remove(path):
                            stats["locks_removed"] -= 1
                elif (os.path.isdir(path) and not os.path.islink(path)
                      and not fn.startswith(".")
                      and fn not in REVIEW_HIDDEN_DIRS):
                    if (fn in removed_ids
                            or not os.path.exists(os.path.join(base, fn + ".json"))):
                        stats["dirs_removed"] += 1
                        if not dry_run and not _remove_tree(path):
                            stats["dirs_removed"] -= 1
            fcntl.flock(dfd, fcntl.LOCK_UN)
        finally:
            os.close(dfd)
        if not dry_run:
            self._tidy()
        if not stats.get("kept_protected"):
            stats.pop("kept_protected", None)
        return stats


class PiDispatchError(Exception):
    """Typed local Pi dispatch failure (fixed rc and reason category)."""

    def __init__(self, rc, reason):
        super().__init__(reason)
        self.rc = int(rc)
        self.reason = reason


_PiDispatchError = PiDispatchError


def _pi_dispatch_key(machine, target):
    raw = json.dumps([machine or "", target or ""], ensure_ascii=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _pi_remote_result_path(target, machine, shortid):
    if not SHORTID_RE.match(shortid or ""):
        raise ValueError("invalid shortid")
    key = _pi_dispatch_key(machine, target)
    base = os.path.join(os.path.dirname(state_dir()), "results")
    os.makedirs(base, mode=0o700, exist_ok=True)
    return os.path.join(base, "remote@" + key + "@" + shortid + ".md")


def _pi_pane_lock_path(target, *, machine=None):
    if machine is None:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", target or "")
        return os.path.join(state_dir(), ".pi-pane-" + safe + ".lock")
    key = _pi_dispatch_key(machine, target)
    return os.path.join(state_dir(), ".pi-remote-" + key + ".lock")


def _stage_pi_json(obj, directory=None, register=None):
    """Stage one JSON object under a random hidden O_EXCL 0600 name.

    Returns ``(path, (dev, ino))`` for the created file.  When ``register``
    is given, it is called as ``register(path, (dev, ino))`` inside a short
    SIGINT-blocked handoff before returning; ownership of the staged file
    passes to that registration.
    """
    if directory is None:
        directory = state_dir()
    try:
        raw = json.dumps(obj, ensure_ascii=True).encode("utf-8")
    except Exception:
        raise PiDispatchError(8, "stage_failed")
    last_err = None
    for _ in range(8):
        path = os.path.join(directory,
                            ".pi-stage-" + secrets.token_hex(12))
        fd = None
        created = False
        ino = None
        handed_off = False
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            created = True
            st = os.fstat(fd)
            ino = (st.st_dev, st.st_ino)
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fd = None
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            if register is not None:
                with _pi_block_sigint():
                    register(path, ino)
                    handed_off = True
            return path, ino
        except FileExistsError:
            if not handed_off and created and ino is not None:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    fd = None
                try:
                    cur = os.lstat(path)
                    if (not stat.S_ISLNK(cur.st_mode)
                            and stat.S_ISREG(cur.st_mode)
                            and (cur.st_dev, cur.st_ino) == ino):
                        os.unlink(path)
                except OSError:
                    pass
            elif not handed_off and fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            continue
        except BaseException as exc:
            if handed_off:
                raise
            if created and ino is not None:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    fd = None
                try:
                    cur = os.lstat(path)
                    if (not stat.S_ISLNK(cur.st_mode)
                            and stat.S_ISREG(cur.st_mode)
                            and (cur.st_dev, cur.st_ino) == ino):
                        os.unlink(path)
                except OSError:
                    pass
            elif fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if isinstance(exc, OSError):
                last_err = exc
                break
            if isinstance(exc, Exception):
                raise PiDispatchError(8, "stage_failed")
            raise
    if last_err is None:
        last_err = OSError("stage name collision")
    raise PiDispatchError(8, "stage_failed")


@contextlib.contextmanager
def _pi_block_sigint():
    old = None
    sigmod = None
    try:
        import signal as sigmod
        import threading as _threading
        if (hasattr(sigmod, "pthread_sigmask")
                and _threading.current_thread()
                is _threading.main_thread()):
            old = sigmod.pthread_sigmask(sigmod.SIG_BLOCK,
                                         {sigmod.SIGINT})
    except Exception:
        old = None
        sigmod = None
    try:
        yield
    finally:
        if old is not None:
            try:
                sigmod.pthread_sigmask(sigmod.SIG_SETMASK, old)
            except Exception:
                pass


def _pi_placeholder_stat_ok(st):
    try:
        euid = os.geteuid()
    except AttributeError:
        euid = None
    return (stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode)
            and stat.S_IMODE(st.st_mode) == 0o600
            and (euid is None or st.st_uid == euid)
            and st.st_nlink == 1 and st.st_size == 0)


def _pi_acquire_placeholder(path):
    """Acquire one machine-scoped pane placeholder under a flock.

    Creates an exclusive 0600 marker first; on EEXIST opens the existing
    marker once without truncating or chmodding, locks it nonblocking, and
    accepts only an euid-owned 0600 zero-byte regular single-link file whose
    path inode matches the locked fd.  Empty leftovers from killed holders are
    safely reused; foreign/nonempty markers stay untouched and return busy.
    """
    if os.path.dirname(path) != state_dir():
        raise PiDispatchError(8, "io")
    flags = (os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_CLOEXEC", 0))
    fd = None
    created = False
    locked = False
    try:
        try:
            fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
            try:
                os.set_inheritable(fd, False)
            except Exception:
                pass
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                raise PiDispatchError(8, "io")
        except FileExistsError:
            try:
                fd = os.open(path, flags, 0o600)
            except FileNotFoundError:
                raise PiDispatchError(6, "target_busy")
            except OSError:
                raise PiDispatchError(8, "io")
            try:
                os.set_inheritable(fd, False)
            except Exception:
                pass
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN,
                             getattr(errno, "EWOULDBLOCK", errno.EAGAIN)):
                raise PiDispatchError(6, "target_busy")
            raise PiDispatchError(8, "io")
        fst = os.fstat(fd)
        try:
            lst = os.lstat(path)
        except FileNotFoundError:
            raise PiDispatchError(6, "target_busy")
        except OSError:
            raise PiDispatchError(8, "io")
        if (not _pi_placeholder_stat_ok(fst)
                or not _pi_placeholder_stat_ok(lst)
                or (fst.st_dev, fst.st_ino)
                != (lst.st_dev, lst.st_ino)):
            raise PiDispatchError(6, "target_busy")
        return fd, path, fst.st_dev, fst.st_ino
    except BaseException:
        if fd is not None:
            if locked and created:
                try:
                    fst = os.fstat(fd)
                except OSError:
                    fst = None
                if fst is not None:
                    try:
                        lst = os.lstat(path)
                        if (not stat.S_ISLNK(lst.st_mode)
                                and stat.S_ISREG(lst.st_mode)
                                and (lst.st_dev, lst.st_ino)
                                == (fst.st_dev, fst.st_ino)):
                            os.unlink(path)
                    except OSError:
                        pass
            try:
                os.close(fd)
            except OSError:
                pass
            fd = None
        raise


def _try_pi_record_lock(lock_path):
    """Try one nonblocking exclusive lock on a standard .json.lock path."""
    fd = None
    created = False
    st_fd = None
    try:
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            created = True
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        except FileExistsError:
            fd = os.open(lock_path, os.O_RDWR
                         | getattr(os, "O_NOFOLLOW", 0))
            created = False
        st_fd = os.fstat(fd)
        st_path = os.lstat(lock_path)
        if (not stat.S_ISREG(st_fd.st_mode)
                or (st_fd.st_dev, st_fd.st_ino)
                != (st_path.st_dev, st_path.st_ino)):
            raise PiDispatchError(8, "lock_io")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EINTR,
                             getattr(errno, "EWOULDBLOCK", errno.EAGAIN)):
                raise PiDispatchError(6, "lock_busy")
            raise PiDispatchError(8, "lock_io")
        return fd, created
    except BaseException as exc:
        if fd is not None:
            if created:
                try:
                    fst = st_fd if st_fd is not None else os.fstat(fd)
                    cur = os.lstat(lock_path)
                    if (not stat.S_ISLNK(cur.st_mode)
                            and stat.S_ISREG(cur.st_mode)
                            and (cur.st_dev, cur.st_ino)
                            == (fst.st_dev, fst.st_ino)):
                        os.unlink(lock_path)
                except Exception:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass
        if isinstance(exc, OSError):
            raise PiDispatchError(8, "lock_io")
        raise


def _pi_record_protected(rec):
    if _is_protected_rec(rec) or _is_controlled_rec(rec):
        return True
    label = rec.get("target_label")
    return isinstance(label, str) and "#" in label


def _pi_scan_records(base):
    records = {}
    try:
        names = os.listdir(base)
    except OSError:
        raise PiDispatchError(8, "record_io")
    for name in names:
        if not name.endswith(".json"):
            continue
        sid = name[:-5]
        path = os.path.join(base, name)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            continue
        except OSError:
            raise PiDispatchError(8, "record_io")
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise PiDispatchError(8, "bad_record")
        fd = None
        try:
            fd = os.open(path, os.O_RDONLY
                         | getattr(os, "O_NOFOLLOW", 0))
            fst = os.fstat(fd)
            if (not stat.S_ISREG(fst.st_mode)
                    or (fst.st_dev, fst.st_ino)
                    != (st.st_dev, st.st_ino)):
                raise PiDispatchError(8, "bad_record")
            with os.fdopen(fd, "rb") as fh:
                fd = None
                raw = fh.read()
        except PiDispatchError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise
        except FileNotFoundError:
            continue
        except OSError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise PiDispatchError(8, "record_io")
        try:
            rec = json.loads(raw.decode("utf-8"))
        except Exception:
            raise PiDispatchError(8, "bad_record")
        if not isinstance(rec, dict):
            raise PiDispatchError(8, "bad_record")
        records[sid] = (rec, st)
    return records


def _pi_same_target_running(records, target, machine=None,
                            machine_match=None):
    out = {}
    for sid, info in records.items():
        rec = info[0]
        if not _record_occupies_seat(rec):
            continue
        if rec.get("target") != target:
            continue
        if not _same_machine(rec, machine, machine_match):
            continue
        if _controlled_expired_running(rec):
            continue
        out[sid] = rec
    return out


def _pi_fingerprint(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _pi_result_snapshot_current(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False, None
    except OSError:
        raise PiDispatchError(8, "bad_result")
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise PiDispatchError(8, "bad_result")
    return True, _pi_fingerprint(st)


def _pi_reserve_hidden(directory, prefix):
    """Reserve one hidden 0600 name; return ``(path, (dev, ino))``."""
    for _ in range(8):
        path = os.path.join(directory,
                            prefix + secrets.token_hex(12) + ".tmp")
        fd = None
        created = False
        ino = None
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            created = True
            st = os.fstat(fd)
            ino = (st.st_dev, st.st_ino)
            os.fchmod(fd, 0o600)
            os.close(fd)
            fd = None
            return path, ino
        except FileExistsError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            continue
        except BaseException:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
                fd = None
            if created and ino is not None:
                try:
                    cur = os.lstat(path)
                    if (not stat.S_ISLNK(cur.st_mode)
                            and stat.S_ISREG(cur.st_mode)
                            and (cur.st_dev, cur.st_ino) == ino):
                        os.unlink(path)
                except OSError:
                    pass
            raise
    raise OSError("hidden reserve collision")


class _PiDispatchTransaction:
    def __init__(self, ledger, target, shortid, expected_running,
                 expected_result, fields, machine=None,
                 machine_match=None, machine_maybe=None,
                 destination=None):
        self._ledger = ledger
        self.target = target
        self.shortid = shortid
        self.expected_result = expected_result
        self.fields = dict(fields or {})
        self.machine = machine or None
        self.remote = self.machine is not None
        self.machine_match = machine_match
        self.machine_maybe = machine_maybe
        self.destination = destination
        self._result_conflict = False
        self._expected = {}
        for item in (expected_running or ()):
            if not isinstance(item, dict):
                raise PiDispatchError(8, "bad_args")
            sid = item.get("sid", item.get("shortid"))
            if not isinstance(sid, str) or not SHORTID_RE.match(sid):
                raise PiDispatchError(8, "bad_args")
            if sid in self._expected or sid == shortid:
                raise PiDispatchError(8, "bad_args")
            self._expected[sid] = {
                key: item.get(key) for key in
                ("token", "created", "target", "machine", "mode",
                 "result_path", "status")}
        self._base = None
        self._created_state_dir = False
        self._placeholder = None
        self._locks = []
        self._locks_released = False
        self._stages = []
        self._new_stage = None
        self._new_stage_ino = None
        self._cancel_stages = {}
        self._cancel_inodes = {}
        self._backups = {}
        self._backup_inodes = {}
        self._result_reserved = None
        self._result_reserved_ino = None
        self._result_backup = None
        self._result_backup_ino = None
        self._keep_paths = set()
        self._old_records = {}
        self._enter_ok = False
        self._committed = False
        self._commit_called = False
        self._closed = False
        self._rollback_failed = False

    def _guarded_action(self, fn, primary):
        try:
            fn()
        except Exception:
            pass
        except BaseException:
            if not primary:
                raise

    def __enter__(self):
        if self._closed:
            raise PiDispatchError(8, "bad_state")
        if not isinstance(self.target, str) or not self.target:
            raise PiDispatchError(8, "bad_args")
        if (not isinstance(self.shortid, str)
                or not SHORTID_RE.match(self.shortid)):
            raise PiDispatchError(8, "bad_args")
        if self.remote:
            if not isinstance(self.machine, str) or not self.machine:
                raise PiDispatchError(8, "bad_args")
            if (self.fields.get("machine") != self.machine
                    or self.fields.get("target") != self.target):
                raise PiDispatchError(8, "bad_args")
            if self.destination is not None:
                if (not isinstance(self.destination, dict)
                        or self.fields.get("result_path")
                        != self.destination.get("path")):
                    raise PiDispatchError(8, "bad_args")
        base = state_dir()
        self._base = base
        self._created_state_dir = not os.path.isdir(base)
        try:
            _ensure_dir()
        except Exception:
            self._created_state_dir = False
            raise PiDispatchError(8, "io")
        except BaseException:
            self._cleanup_uncommitted(primary=True)
            self._closed = True
            raise
        try:
            try:
                self._enter_locked()
            except PiDispatchError:
                raise
            except Exception:
                raise PiDispatchError(8, "io")
            self._enter_ok = True
            return self
        except BaseException:
            self._cleanup_uncommitted(primary=True)
            self._closed = True
            raise

    def __exit__(self, exc_type, exc, tb):
        primary = exc_type is not None
        if self._committed:
            self._guarded_action(self._release_placeholder, primary)
        else:
            self._cleanup_uncommitted(primary=primary)
        self._closed = True
        return False

    def _cleanup_unclaimed(self):
        if self._closed or self._committed:
            return
        self._cleanup_uncommitted(primary=True)
        self._closed = True

    def _enter_locked(self):
        ph_path = _pi_pane_lock_path(self.target, machine=self.machine)
        with _pi_block_sigint():
            self._placeholder = _pi_acquire_placeholder(ph_path)
        sids = sorted(set(self._expected) | {self.shortid})
        for sid in sids:
            lock_path = _path(sid) + ".lock"
            lfd = None
            created = False
            try:
                with _pi_block_sigint():
                    lfd, created = _try_pi_record_lock(lock_path)
                    st = os.fstat(lfd)
                    self._locks.append({
                        "sid": sid, "fd": lfd, "path": lock_path,
                        "created": bool(created),
                        "dev": st.st_dev, "ino": st.st_ino})
                    lfd = None
            except BaseException as exc:
                if lfd is not None:
                    fst = None
                    try:
                        fst = os.fstat(lfd)
                    except OSError:
                        fst = None
                    if created and fst is not None:
                        try:
                            cur = os.lstat(lock_path)
                            if (not stat.S_ISLNK(cur.st_mode)
                                    and stat.S_ISREG(cur.st_mode)
                                    and (cur.st_dev, cur.st_ino)
                                    == (fst.st_dev, fst.st_ino)):
                                os.unlink(lock_path)
                        except Exception:
                            pass
                    try:
                        os.close(lfd)
                    except OSError:
                        pass
                if isinstance(exc, PiDispatchError):
                    raise
                if isinstance(exc, OSError):
                    raise PiDispatchError(8, "lock_io")
                raise
        records = self._verify_locked()
        self._old_records = {
            sid: copy.deepcopy(records[sid][0])
            for sid in self._expected}
        now = time.time()
        new_rec = dict(self.fields)
        new_rec["status"] = "running"
        new_rec.setdefault("created", now)
        new_rec["updated"] = now
        def _register_new_stage(path, ino):
            self._stages.append(path)
            self._new_stage_ino = ino
            self._new_stage = path

        try:
            staged_new = _stage_pi_json(
                new_rec, self._base, register=_register_new_stage)
        except Exception:
            raise PiDispatchError(8, "new_record_stage")
        stage, sino = staged_new
        try:
            st = os.lstat(stage)
        except OSError:
            raise PiDispatchError(8, "new_record_stage")
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                or (st.st_dev, st.st_ino) != sino):
            raise PiDispatchError(8, "new_record_stage")
        for sid in sorted(self._expected):
            rec = copy.deepcopy(self._old_records[sid])
            rec["status"] = "cancelled"
            rec["cancelled_at"] = now
            rec["updated"] = now
            rec["superseded_by"] = self.shortid
            if (self.remote and rec.get("mode") == "file"
                    and rec.get("result_path")):
                rec.pop("result_path", None)
            def _register_cancel_stage(path, ino, _sid=sid):
                self._stages.append(path)
                self._cancel_stages[_sid] = path
                self._cancel_inodes[_sid] = ino

            try:
                staged_cancel = _stage_pi_json(
                    rec, self._base, register=_register_cancel_stage)
            except Exception:
                raise PiDispatchError(8, "stage_failed")
            path, sino = staged_cancel
            try:
                st = os.lstat(path)
            except OSError:
                raise PiDispatchError(8, "stage_failed")
            if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                    or (st.st_dev, st.st_ino) != sino):
                raise PiDispatchError(8, "stage_failed")
        for sid in sorted(self._expected):
            old_path = _path(sid)
            try:
                st = os.lstat(old_path)
            except FileNotFoundError:
                raise PiDispatchError(6, "record_gone")
            except OSError:
                raise PiDispatchError(8, "record_io")
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise PiDispatchError(8, "bad_record")
            scanned = records[sid][1]
            if (st.st_dev, st.st_ino) != (scanned.st_dev, scanned.st_ino):
                raise PiDispatchError(6, "record_changed")
            backup = None
            for _ in range(8):
                cand = os.path.join(self._base,
                                    ".pi-bak-" + secrets.token_hex(12))
                try:
                    with _pi_block_sigint():
                        os.link(old_path, cand)
                        self._backups[sid] = cand
                        self._backup_inodes[sid] = (st.st_dev,
                                                    st.st_ino)
                    backup = cand
                    break
                except FileExistsError:
                    continue
                except OSError:
                    raise PiDispatchError(8, "backup_failed")
            if backup is None:
                raise PiDispatchError(8, "backup_failed")
            try:
                bst = os.lstat(backup)
            except OSError:
                raise PiDispatchError(8, "backup_failed")
            if ((bst.st_dev, bst.st_ino) != (st.st_dev, st.st_ino)
                    or not stat.S_ISREG(bst.st_mode)):
                raise PiDispatchError(8, "backup_failed")

    def _verify_placeholder_locked(self):
        if self._placeholder is None:
            raise PiDispatchError(8, "lock_lost")
        fd, ph_path, pdev, pino = self._placeholder
        try:
            fst = os.fstat(fd)
        except OSError:
            raise PiDispatchError(8, "lock_lost")
        try:
            st = os.lstat(ph_path)
        except FileNotFoundError:
            raise PiDispatchError(6, "target_busy")
        except OSError:
            raise PiDispatchError(8, "lock_lost")
        expected_path = _pi_pane_lock_path(self.target,
                                           machine=self.machine)
        if (ph_path != expected_path
                or not _pi_placeholder_stat_ok(fst)
                or not _pi_placeholder_stat_ok(st)
                or (fst.st_dev, fst.st_ino) != (pdev, pino)
                or (st.st_dev, st.st_ino) != (pdev, pino)):
            raise PiDispatchError(6, "target_busy")

    def _verify_locked(self):
        self._verify_placeholder_locked()
        for item in self._locks:
            try:
                fst = os.fstat(item["fd"])
                lst = os.lstat(item["path"])
            except OSError:
                raise PiDispatchError(8, "lock_lost")
            if (not stat.S_ISREG(fst.st_mode)
                    or (fst.st_dev, fst.st_ino) != (item["dev"],
                                                    item["ino"])
                    or (lst.st_dev, lst.st_ino) != (item["dev"],
                                                    item["ino"])):
                raise PiDispatchError(8, "lock_lost")
        if os.path.lexists(_path(self.shortid)):
            raise PiDispatchError(6, "new_sid_conflict")
        records = _pi_scan_records(self._base)
        for sid, item in self._expected.items():
            info = records.get(sid)
            if info is None:
                raise PiDispatchError(6, "record_gone")
            rec = info[0]
            if _pi_record_protected(rec):
                raise PiDispatchError(11, "protected")
            if (rec.get("status") != "running"
                    or not _record_occupies_seat(rec)):
                raise PiDispatchError(6, "record_changed")
            for key in ("token", "created", "target", "machine", "mode",
                        "result_path", "status"):
                if rec.get(key) != item.get(key):
                    raise PiDispatchError(6, "record_changed")
        same = _pi_same_target_running(
            records, self.target, self.machine, self.machine_match)
        extra = set(same) - set(self._expected)
        missing = set(self._expected) - set(same)
        if extra:
            for sid in extra:
                if _pi_record_protected(same[sid]):
                    raise PiDispatchError(11, "protected")
            raise PiDispatchError(6, "target_busy")
        if missing:
            raise PiDispatchError(6, "record_changed")
        if self.machine is not None and self.machine_maybe is not None:
            for sid, info in records.items():
                if sid in self._expected:
                    continue
                rec = info[0]
                if not _record_occupies_seat(rec):
                    continue
                if rec.get("target") != self.target:
                    continue
                if _controlled_expired_running(rec):
                    continue
                stored = (rec.get("machine",
                                  rec.get("target_machine")) or None)
                if not self.machine_maybe(stored):
                    continue
                if _pi_record_protected(rec):
                    raise PiDispatchError(11, "protected")
                raise PiDispatchError(6, "target_busy")
        if (self.remote or self.expected_result is not None
                or self.destination is not None):
            self._verify_result(records)
        return records

    def _pi_old_result_path_ok(self, sid, rec, path):
        if not isinstance(path, str) or not path:
            return False
        try:
            candidates = {pane_result_path(self.target)}
        except Exception:
            candidates = set()
        if self.remote:
            try:
                candidates.add(_pi_remote_result_path(
                    self.target, self.machine, sid))
            except Exception:
                pass
            stored = rec.get("machine")
            if (isinstance(stored, str) and stored
                    and stored != self.machine
                    and (self.machine_match is None
                         or self.machine_match(stored))):
                try:
                    candidates.add(_pi_remote_result_path(
                        self.target, stored, sid))
                except Exception:
                    pass
        return path in candidates

    def _verify_remote_result(self, records):
        if self.destination is not None:
            dest = self.destination
            if not isinstance(dest, dict):
                raise PiDispatchError(8, "bad_result")
            try:
                dest_path = _pi_remote_result_path(
                    self.target, self.machine, self.shortid)
            except Exception:
                raise PiDispatchError(8, "bad_result")
            if dest.get("path") != dest_path:
                raise PiDispatchError(6, "result_path_changed")
            if dest.get("invalid"):
                raise PiDispatchError(8, "bad_result")
            cur_exists, _cur_fp = _pi_result_snapshot_current(dest_path)
            if cur_exists or bool(dest.get("exists")):
                raise PiDispatchError(6, "destination_busy")
            for _sid, info in records.items():
                rec = info[0]
                if rec.get("result_path") == dest_path:
                    raise PiDispatchError(6, "destination_busy")
        old_file = []
        for sid in self._expected:
            info = records.get(sid)
            if info is None:
                continue
            rec = info[0]
            if (rec.get("mode") == "file"
                    and isinstance(rec.get("result_path"), str)
                    and rec.get("result_path")):
                old_file.append((sid, rec))
        exp = self.expected_result
        if exp is None:
            if old_file:
                self._result_conflict = True
            return
        if not isinstance(exp, dict):
            raise PiDispatchError(8, "bad_result")
        if exp.get("conflict"):
            self._result_conflict = True
            return
        if len(old_file) != 1:
            self._result_conflict = True
            return
        owner_sid, owner_rec = old_file[0]
        source_path = owner_rec.get("result_path")
        if not isinstance(source_path, str) or exp.get("path") != source_path:
            self._result_conflict = True
            return
        if not self._pi_old_result_path_ok(owner_sid, owner_rec,
                                           source_path):
            self._result_conflict = True
            return
        if exp.get("invalid"):
            raise PiDispatchError(8, "bad_result")
        exp_exists = bool(exp.get("exists"))
        exp_fp = exp.get("fingerprint")
        cur_exists, cur_fp = _pi_result_snapshot_current(source_path)
        if cur_exists != exp_exists:
            raise PiDispatchError(6, "result_changed")
        exp_tuple = None
        if exp_exists:
            if (not isinstance(exp_fp, (list, tuple))
                    or len(exp_fp) != 4):
                raise PiDispatchError(8, "bad_result")
            try:
                exp_tuple = tuple(int(x) for x in exp_fp)
            except Exception:
                raise PiDispatchError(8, "bad_result")
            if cur_fp != exp_tuple:
                raise PiDispatchError(6, "result_changed")
        if cur_exists:
            try:
                src_st = os.lstat(source_path)
            except OSError:
                raise PiDispatchError(8, "bad_result")
            if (stat.S_ISLNK(src_st.st_mode)
                    or not stat.S_ISREG(src_st.st_mode)):
                raise PiDispatchError(8, "bad_result")
            if src_st.st_nlink != 1:
                self._result_conflict = True
                return
        refs = []
        for sid, info in records.items():
            rec = info[0]
            if rec.get("result_path") == source_path:
                refs.append(sid)
        if len(refs) != 1 or refs[0] != owner_sid:
            self._result_conflict = True
            return
        if cur_exists and exp_tuple is not None:
            for sid, info in records.items():
                rec = info[0]
                other = rec.get("result_path")
                if not isinstance(other, str) or other == source_path:
                    continue
                try:
                    ost = os.lstat(other)
                except FileNotFoundError:
                    continue
                except OSError:
                    raise PiDispatchError(8, "bad_result")
                if stat.S_ISLNK(ost.st_mode) or not stat.S_ISREG(ost.st_mode):
                    continue
                if ((ost.st_dev, ost.st_ino)
                        == (exp_tuple[0], exp_tuple[1])):
                    self._result_conflict = True
                    return

    def _verify_result(self, records):
        if self.remote:
            self._verify_remote_result(records)
            return
        exp = self.expected_result
        if not isinstance(exp, dict):
            raise PiDispatchError(8, "bad_result")
        result_path = pane_result_path(self.target)
        if exp.get("path") != result_path:
            raise PiDispatchError(6, "result_path_changed")
        if exp.get("invalid"):
            raise PiDispatchError(8, "bad_result")
        exp_exists = bool(exp.get("exists"))
        exp_fp = exp.get("fingerprint")
        cur_exists, cur_fp = _pi_result_snapshot_current(result_path)
        if cur_exists != exp_exists:
            raise PiDispatchError(6, "result_changed")
        if exp_exists:
            if (not isinstance(exp_fp, (list, tuple))
                    or len(exp_fp) != 4):
                raise PiDispatchError(8, "bad_result")
            try:
                exp_tuple = tuple(int(x) for x in exp_fp)
            except Exception:
                raise PiDispatchError(8, "bad_result")
            if cur_fp != exp_tuple:
                raise PiDispatchError(6, "result_changed")
        for sid, item in self._expected.items():
            if (item.get("mode") == "file"
                    and item.get("result_path") != result_path):
                raise PiDispatchError(6, "result_path_changed")
        for sid, info in records.items():
            rec = info[0]
            if rec.get("result_path") != result_path:
                continue
            if sid in self._expected:
                continue
            if rec.get("status") == "cancelled":
                continue
            raise PiDispatchError(6, "result_owner_changed")
        refs = [sid for sid, item in self._expected.items()
                if item.get("result_path") == result_path]
        if len(refs) > 1:
            raise PiDispatchError(6, "result_owner_changed")
        if cur_exists:
            if len(refs) != 1:
                raise PiDispatchError(6, "result_owner_changed")
            owner = self._expected[refs[0]]
            if owner.get("mode") != "file":
                raise PiDispatchError(6, "result_owner_changed")

    def commit(self):
        if self._closed or self._commit_called or not self._enter_ok:
            raise PiDispatchError(8, "commit_state")
        self._commit_called = True
        try:
            self._verify_locked()
        except PiDispatchError:
            raise
        except Exception:
            raise PiDispatchError(8, "io")
        if self._result_conflict:
            raise PiDispatchError(6, "result_owner_changed")
        self._publish()
        self._committed = True
        self._cleanup_after_commit_success()
        self._release_record_locks(keep_created=True)

    def _publish(self):
        steps = []
        try:
            new_path = _path(self.shortid)
            try:
                os.link(self._new_stage, new_path)
            except FileExistsError:
                raise PiDispatchError(6, "new_sid_conflict")
            steps.append(("new", new_path, self._new_stage_ino))
            st = os.lstat(new_path)
            if (st.st_dev, st.st_ino) != self._new_stage_ino:
                raise OSError("new record inode mismatch")
            for sid in sorted(self._cancel_stages):
                src = self._cancel_stages[sid]
                dst = _path(sid)
                os.replace(src, dst)
                steps.append(("old", sid, dst, self._cancel_inodes[sid]))
            if (self.expected_result is not None
                    and bool(self.expected_result.get("exists"))):
                if self.remote:
                    result_path = self.expected_result.get("path")
                else:
                    result_path = pane_result_path(self.target)
                if not isinstance(result_path, str) or not result_path:
                    raise PiDispatchError(8, "bad_result")
                backup, rino = _pi_reserve_hidden(
                    os.path.dirname(result_path), ".pi-result-")
                self._result_reserved = backup
                self._result_reserved_ino = rino
                rst = os.lstat(backup)
                if (stat.S_ISLNK(rst.st_mode)
                        or not stat.S_ISREG(rst.st_mode)
                        or (rst.st_dev, rst.st_ino) != rino):
                    raise OSError("result reservation not regular")
                os.replace(result_path, backup)
                exp_fp = tuple(
                    int(x) for x in self.expected_result["fingerprint"])
                self._result_backup = backup
                self._result_backup_ino = (exp_fp[0], exp_fp[1])
                steps.append(("result", result_path, backup))
                bst = os.lstat(backup)
                if (bst.st_dev, bst.st_ino) != (exp_fp[0], exp_fp[1]):
                    raise OSError("result backup inode mismatch")
        except PiDispatchError:
            self._rollback_publish(steps)
            if self._rollback_failed:
                raise PiDispatchError(8, "rollback_failed")
            raise
        except OSError:
            self._rollback_publish(steps)
            if self._rollback_failed:
                raise PiDispatchError(8, "rollback_failed")
            raise PiDispatchError(8, "publish_failed")

    def _rollback_publish(self, steps):
        ok = True
        exp_fp = None
        if (isinstance(self.expected_result, dict)
                and isinstance(self.expected_result.get("fingerprint"),
                               (list, tuple))
                and len(self.expected_result.get("fingerprint")) == 4):
            try:
                exp_fp = tuple(
                    int(x) for x in self.expected_result["fingerprint"])
            except Exception:
                exp_fp = None
        for step in reversed(steps):
            kind = step[0]
            if kind == "result":
                src, backup = step[1], step[2]
                try:
                    if not os.path.lexists(src):
                        bst = os.lstat(backup)
                        if (exp_fp is not None
                                and (bst.st_dev, bst.st_ino)
                                == (exp_fp[0], exp_fp[1])):
                            os.replace(backup, src)
                        else:
                            ok = False
                            self._keep_paths.add(backup)
                    else:
                        ok = False
                        self._keep_paths.add(backup)
                except OSError:
                    ok = False
                    self._keep_paths.add(backup)
            elif kind == "old":
                sid, dst, ino = step[1], step[2], step[3]
                backup = self._backups.get(sid)
                try:
                    cur = os.lstat(dst)
                    if (cur.st_dev, cur.st_ino) != ino:
                        ok = False
                        if backup:
                            self._keep_paths.add(backup)
                        continue
                    if not backup or not os.path.lexists(backup):
                        ok = False
                        continue
                    bst = os.lstat(backup)
                    if ((bst.st_dev, bst.st_ino)
                            != self._backup_inodes.get(sid)):
                        ok = False
                        self._keep_paths.add(backup)
                        continue
                    os.replace(backup, dst)
                except OSError:
                    ok = False
                    if backup:
                        self._keep_paths.add(backup)
            elif kind == "new":
                path, ino = step[1], step[2]
                try:
                    cur = os.lstat(path)
                    if (cur.st_dev, cur.st_ino) == ino:
                        os.unlink(path)
                except FileNotFoundError:
                    pass
                except OSError:
                    ok = False
        if not ok:
            self._rollback_failed = True

    def _remove_tracked(self, path):
        if not path or path in self._keep_paths:
            return
        try:
            os.unlink(path)
        except OSError:
            pass

    def _unlink_owned(self, path, ino):
        if not path or ino is None or path in self._keep_paths:
            return False
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return False
        except OSError:
            self._keep_paths.add(path)
            return False
        if (stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode)
                or (st.st_dev, st.st_ino) != ino):
            self._keep_paths.add(path)
            return False
        try:
            os.unlink(path)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            self._keep_paths.add(path)
            return False

    def _stage_owned_ino(self, path):
        if path == self._new_stage:
            return self._new_stage_ino
        for sid, stage in self._cancel_stages.items():
            if stage == path:
                return self._cancel_inodes.get(sid)
        return None

    def _cleanup_result_artifacts(self):
        if self._result_backup is not None:
            self._unlink_owned(self._result_backup,
                               self._result_backup_ino)
        if (self._result_reserved is not None
                and self._result_reserved != self._result_backup):
            self._unlink_owned(self._result_reserved,
                               self._result_reserved_ino)

    def _cleanup_after_commit_success(self):
        for path in list(self._stages):
            self._guarded_action(
                lambda p=path: self._unlink_owned(
                    p, self._stage_owned_ino(p)), False)
        for sid, path in list(self._backups.items()):
            self._guarded_action(
                lambda p=path, s=sid: self._unlink_owned(
                    p, self._backup_inodes.get(s)), False)
        self._cleanup_result_artifacts()
        self._stages = []
        self._new_stage = None
        self._cancel_stages = {}
        self._backups = {}
        self._result_backup = None
        self._result_backup_ino = None
        self._result_reserved = None
        self._result_reserved_ino = None

    def _release_record_locks(self, keep_created):
        if self._locks_released:
            return
        self._locks_released = True
        locks = self._locks
        self._locks = []
        for item in reversed(locks):
            try:
                fcntl.flock(item["fd"], fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                os.close(item["fd"])
            except Exception:
                pass
            if item["created"] and not keep_created:
                try:
                    st = os.lstat(item["path"])
                    if (not stat.S_ISLNK(st.st_mode)
                            and stat.S_ISREG(st.st_mode)
                            and (st.st_dev, st.st_ino)
                            == (item["dev"], item["ino"])):
                        os.unlink(item["path"])
                except Exception:
                    pass

    def _release_placeholder(self):
        if self._placeholder is None:
            return
        fd, path, dev, ino = self._placeholder
        self._placeholder = None
        try:
            try:
                st = os.lstat(path)
                if (not stat.S_ISLNK(st.st_mode)
                        and stat.S_ISREG(st.st_mode)
                        and (st.st_dev, st.st_ino) == (dev, ino)):
                    os.unlink(path)
            except Exception:
                pass
        finally:
            try:
                os.close(fd)
            except Exception:
                pass

    def _cleanup_uncommitted(self, primary=False):
        self._guarded_action(
            lambda: self._release_record_locks(keep_created=False),
            primary)
        for path in list(self._stages):
            self._guarded_action(
                lambda p=path: self._unlink_owned(
                    p, self._stage_owned_ino(p)), primary)
        for sid, path in list(self._backups.items()):
            self._guarded_action(
                lambda p=path, s=sid: self._unlink_owned(
                    p, self._backup_inodes.get(s)), primary)
        if self._result_backup is not None:
            self._guarded_action(
                lambda: self._unlink_owned(
                    self._result_backup, self._result_backup_ino),
                primary)
        if (self._result_reserved is not None
                and self._result_reserved != self._result_backup):
            self._guarded_action(
                lambda: self._unlink_owned(
                    self._result_reserved, self._result_reserved_ino),
                primary)
        self._guarded_action(self._release_placeholder, primary)
        if self._created_state_dir and self._base:
            self._guarded_action(lambda: os.rmdir(self._base), primary)
