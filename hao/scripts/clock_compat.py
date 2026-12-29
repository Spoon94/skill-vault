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


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(number)


def valid_elapsed(value):
    return _finite_number(value) and value >= 0


def elapsed_consistent(old_elapsed, new_elapsed, wall_delta):
    """Check monotonic `etime` growth within display-resolution tolerance."""
    try:
        if (not valid_elapsed(old_elapsed) or not valid_elapsed(new_elapsed)
                or not valid_elapsed(wall_delta)):
            return False
        if new_elapsed < old_elapsed:
            return False
        expected = old_elapsed + wall_delta
        if not _finite_number(expected):
            return False
        return abs(new_elapsed - expected) <= 3.5
    except (TypeError, ValueError, OverflowError, ArithmeticError):
        return False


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
    return _finite_number(value) and value >= 0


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


def _close_streams(proc):
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(proc, name, None)
        if stream is not None and hasattr(stream, "close"):
            try:
                stream.close()
            except Exception:
                pass


def _wait_reaped(proc):
    wait = getattr(proc, "wait", None)
    if not callable(wait):
        return
    try:
        wait(timeout=1)
        return
    except Exception:
        pass
    try:
        wait()
    except Exception:
        pass


def _cleanup_child(proc):
    _terminate_child(proc)
    _close_streams(proc)
    _wait_reaped(proc)


def _run_child(popen, executable, timeout):
    try:
        proc = popen(
            [executable, "-I", "-B", "-c", FIXED_SNIPPET],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True)
    except Exception:
        return None, "launch"
    cleaned = False
    try:
        try:
            out, _err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _terminate_child(proc)
            try:
                proc.communicate(timeout=1)
            except KeyboardInterrupt:
                _cleanup_child(proc)
                cleaned = True
                raise
            except Exception:
                _cleanup_child(proc)
                cleaned = True
                return None, "timeout"
            else:
                _close_streams(proc)
                cleaned = True
            return None, "timeout"
        except KeyboardInterrupt:
            _cleanup_child(proc)
            cleaned = True
            raise
        except Exception:
            _cleanup_child(proc)
            cleaned = True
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
    finally:
        if not cleaned:
            _close_streams(proc)


def check_clock_compat(popen=None, sleep=None, clock_fn=None, mono_fn=None,
                       executable=None, interval=0.8, tolerance=0.35,
                       timeout=2.0):
    """Run a read-only two-child clock comparability self-check."""
    popen = subprocess.Popen if popen is None else popen
    sleep = time.sleep if sleep is None else sleep
    clock_fn = process_observed_at if clock_fn is None else clock_fn
    mono_fn = time.monotonic if mono_fn is None else mono_fn
    executable = sys.executable if executable is None else executable

    def _clock_now():
        value = clock_fn()
        if not _valid_time(value):
            raise ValueError("invalid parent clock")
        return float(value)

    def _mono_now():
        try:
            value = mono_fn()
        except Exception:
            return None
        if not _valid_time(value):
            return None
        return float(value)

    windows = []
    for index in range(2):
        if index == 1:
            try:
                sleep(interval)
            except Exception:
                return _result(SOURCE_POSIX, "unavailable", "unverified",
                               "clock_unavailable")
        try:
            lo = _clock_now()
        except Exception:
            return _result(SOURCE_UNAVAILABLE, "unavailable", "unverified",
                           "clock_unavailable")
        mlo = _mono_now()
        child, err = _run_child(popen, executable, timeout)
        try:
            hi = _clock_now()
        except Exception:
            return _result(SOURCE_UNAVAILABLE, "unavailable", "unverified",
                           "clock_unavailable")
        mhi = _mono_now()
        if err is not None or child is None:
            return _result(SOURCE_POSIX, "unavailable", "unverified",
                           "clock_unavailable")
        if not _finite_number(hi) or not _finite_number(lo) or hi < lo:
            return _result(SOURCE_POSIX, "unavailable", "unverified",
                           "clock_unavailable")
        windows.append({"lo": lo, "hi": hi, "mlo": mlo, "mhi": mhi,
                        "child": child})

    max_window = timeout if timeout > 0 else 0.0
    for item in windows:
        width = item["hi"] - item["lo"]
        if not _finite_number(width) or width > max_window:
            return _result(SOURCE_POSIX, "unavailable", "unverified",
                           "clock_unavailable")
        if item["child"].get("posix") is None:
            return _result(SOURCE_POSIX, "unavailable", "unverified",
                           "clock_unavailable")
    resolution = min(max(float(tolerance), 0.0), 0.05)
    outside = False
    for item in windows:
        sample = item["child"]["posix"]
        if (not _finite_number(sample)
                or sample < item["lo"] - resolution
                or sample > item["hi"] + resolution):
            outside = True
            break
    s1 = windows[0]["child"]["posix"]
    s2 = windows[1]["child"]["posix"]
    delta = s2 - s1
    min_delta = windows[1]["lo"] - windows[0]["hi"]
    max_delta = windows[1]["hi"] - windows[0]["lo"]
    if (not _finite_number(delta) or delta < 0
            or delta < min_delta - resolution
            or delta > max_delta + resolution):
        outside = True
    comparison = "fail" if outside else "pass"

    legacy = "unverified"
    mono_ok = all(
        item["mlo"] is not None and item["mhi"] is not None
        and item["mhi"] >= item["mlo"]
        and (item["mhi"] - item["mlo"]) <= max_window
        and item["child"].get("mono") is not None
        for item in windows)
    if mono_ok:
        same_origin = True
        for item in windows:
            sample = item["child"]["mono"]
            if (not _finite_number(sample)
                    or sample < item["mlo"] - resolution
                    or sample > item["mhi"] + resolution):
                same_origin = False
                break
        legacy = "comparable" if same_origin else "incompatible"
    if comparison == "fail":
        return _result(SOURCE_POSIX, comparison, legacy, "sample_mismatch")
    if legacy == "comparable":
        return _result(SOURCE_POSIX, comparison, legacy, "ok")
    return _result(SOURCE_POSIX, comparison, legacy,
                   "legacy_origin_differs")


clock_self_check = check_clock_compat
