"""Pure elapsed-time validation helpers and cross-process clock checks."""
import json
import math
import os
import signal
import subprocess
import sys
import time

CLOCK_TAG = "posix_monotonic_v1"
SOURCE_POSIX = "posix_monotonic"
SOURCE_UNAVAILABLE = "unavailable"
FIXED_SNIPPET = (
    "import json,time\n"
    "print(json.dumps({'mono': time.monotonic(), "
    "'posix': time.clock_gettime(time.CLOCK_MONOTONIC)}))\n"
)
HINTS = {
    "ok": "Process sample clocks are comparable; no action needed.",
    "legacy_origin_differs": (
        "Update both scripts to the current version, check unfinished "
        "original tasks before retrying, and do not blindly redispatch."),
    "clock_unavailable": (
        "Pause controlled dispatch and check the Python runtime "
        "environment clocks on this host."),
    "sample_mismatch": (
        "Pause controlled dispatch and check the Python runtime "
        "environment clocks for consistency."),
}


def valid_elapsed(value):
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and not math.isnan(value)
            and value >= 0)


def elapsed_consistent(old_elapsed, new_elapsed, wall_delta):
    """Check monotonic `etime` growth within display-resolution tolerance."""
    if (not valid_elapsed(old_elapsed) or not valid_elapsed(new_elapsed)
            or not valid_elapsed(wall_delta)):
        return False
    if new_elapsed < old_elapsed:
        return False
    expected = old_elapsed + wall_delta
    return abs(new_elapsed - expected) <= 3.5


def process_observed_at():
    """Return the host-wide POSIX monotonic clock, or raise if unavailable."""
    try:
        clock_fn = time.clock_gettime
        clock_id = time.CLOCK_MONOTONIC
    except Exception as exc:
        raise RuntimeError("CLOCK_MONOTONIC unavailable") from exc
    if not callable(clock_fn):
        raise RuntimeError("CLOCK_MONOTONIC unavailable")
    try:
        value = clock_fn(clock_id)
    except Exception as exc:
        raise RuntimeError("CLOCK_MONOTONIC unavailable") from exc
    if (not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            or value < 0):
        raise ValueError("invalid CLOCK_MONOTONIC sample")
    return float(value)


def _valid_time(value):
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0)


def _result(source, comparison, legacy, reason):
    ok = reason in ("ok", "legacy_origin_differs")
    return {
        "ok": ok,
        "clock": {
            "source": source,
            "comparison": comparison,
            "legacy_monotonic": legacy,
            "reason": reason,
            "hint": HINTS[reason],
        },
    }


def _terminate_child(proc):
    pid = getattr(proc, "pid", None)
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
        try:
            os.killpg(pid, signal.SIGKILL)
            return
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


def _run_child(popen, executable, timeout):
    try:
        proc = popen(
            [executable, "-I", "-B", "-c", FIXED_SNIPPET],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True)
    except Exception:
        return None, "launch"
    try:
        out, _err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _terminate_child(proc)
        try:
            proc.communicate(timeout=1)
        except Exception:
            pass
        return None, "timeout"
    except Exception:
        _terminate_child(proc)
        return None, "io"
    if getattr(proc, "returncode", None) != 0:
        return None, "exit"
    if not isinstance(out, str) or len(out) > 4096:
        return None, "output"
    text = out.strip()
    if not text or "\n" in text:
        return None, "output"
    try:
        obj = json.loads(text)
    except Exception:
        return None, "output"
    if not isinstance(obj, dict) or set(obj) != {"mono", "posix"}:
        return None, "output"
    posix = obj.get("posix")
    if not _valid_time(posix):
        return None, "output"
    mono = obj.get("mono")
    return {
        "posix": float(posix),
        "mono": float(mono) if _valid_time(mono) else None,
    }, None


def check_clock_compat(popen=None, sleep=None, clock_fn=None, mono_fn=None,
                       executable=None, interval=0.8, tolerance=0.35,
                       timeout=2.0):
    """Run a read-only two-child clock comparability self-check."""
    popen = subprocess.Popen if popen is None else popen
    sleep = time.sleep if sleep is None else sleep
    clock_fn = process_observed_at if clock_fn is None else clock_fn
    mono_fn = time.monotonic if mono_fn is None else mono_fn
    executable = sys.executable if executable is None else executable
    try:
        t0 = clock_fn()
    except Exception:
        return _result(SOURCE_UNAVAILABLE, "unavailable", "unverified",
                       "clock_unavailable")
    if not _valid_time(t0):
        return _result(SOURCE_UNAVAILABLE, "unavailable", "unverified",
                       "clock_unavailable")
    m0 = None
    try:
        m0 = mono_fn()
    except Exception:
        pass
    if not _valid_time(m0):
        m0 = None
    first, err = _run_child(popen, executable, timeout)
    if err is not None:
        return _result(SOURCE_POSIX, "unavailable", "unverified",
                       "clock_unavailable")
    try:
        sleep(interval)
    except Exception:
        return _result(SOURCE_POSIX, "unavailable", "unverified",
                       "clock_unavailable")
    second, err = _run_child(popen, executable, timeout)
    if err is not None:
        return _result(SOURCE_POSIX, "unavailable", "unverified",
                       "clock_unavailable")
    try:
        t1 = clock_fn()
    except Exception:
        return _result(SOURCE_UNAVAILABLE, "unavailable", "unverified",
                       "clock_unavailable")
    if not _valid_time(t1) or t1 < t0:
        return _result(SOURCE_UNAVAILABLE, "unavailable", "unverified",
                       "clock_unavailable")
    m1 = None
    try:
        m1 = mono_fn()
    except Exception:
        pass
    if not _valid_time(m1) or m0 is None or m1 < m0:
        m1 = None
    window = t1 - t0
    posix_delta = second["posix"] - first["posix"]
    if posix_delta < 0 or abs(posix_delta - window) > tolerance:
        comparison = "fail"
    else:
        comparison = "pass"
    legacy = "unverified"
    if m0 is not None and m1 is not None:
        mono_window = m1 - m0
        if first.get("mono") is not None and second.get("mono") is not None:
            mono_delta = second["mono"] - first["mono"]
            if abs(mono_delta - mono_window) <= tolerance:
                legacy = "comparable"
            else:
                legacy = "incompatible"
    if comparison == "unavailable":
        return _result(SOURCE_POSIX, comparison, legacy, "clock_unavailable")
    if comparison == "fail":
        return _result(SOURCE_POSIX, comparison, legacy, "sample_mismatch")
    if legacy == "comparable":
        return _result(SOURCE_POSIX, comparison, legacy, "ok")
    return _result(SOURCE_POSIX, comparison, legacy,
                   "legacy_origin_differs")


clock_self_check = check_clock_compat
