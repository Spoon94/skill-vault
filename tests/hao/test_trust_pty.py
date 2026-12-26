"""Real controlling-PTY regression tests for the human trust gate."""

import contextlib
import errno
import io
import json
import os
import select
import signal
import sys
import tempfile
import time
import types
import unittest
from importlib.machinery import SourceFileLoader

try:
    import pty as _pty
except ImportError:  # pragma: no cover - non-POSIX platforms
    _pty = None


def _load(name, filename):
    path = os.path.join(os.path.dirname(__file__), "..", "..", "hao",
                        "scripts", filename)
    loader = SourceFileLoader(name, path)
    module = types.ModuleType(name)
    loader.exec_module(module)
    return module


boundary = _load("boundary_pty_test", "boundary.py")
hao = _load("hao_pty_test", "hao")

_CLEAN_ENV = (
    "HERDR_PANE_ID", "HERDR_WORKSPACE_ID", "HERDR_ENV", "HAO_EGRESS_CONFIG",
    "HAO_STATE_DIR", "HAO_TRUST_DIR", "HAO_TRUST_DOMAIN",
)


def _probe_pty():
    if _pty is None or os.name != "posix":
        return "POSIX pseudo-terminal support is unavailable"
    if not os.path.exists("/dev/tty"):
        return "/dev/tty is unavailable"
    try:
        pid, fd = _pty.fork()
    except OSError as exc:
        return f"pseudo-terminal allocation failed: {exc}"
    if pid == 0:
        os._exit(0)
    try:
        os.close(fd)
    except OSError:
        pass
    status = _reap(pid, 2.0)
    return None if status is not None else "pseudo-terminal probe timed out"


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _read_until(fd, marker, deadline):
    buf = b""
    while marker not in buf:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            break
        try:
            chunk = os.read(fd, 4096)
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                break
            raise
        if not chunk:
            break
        buf += chunk
    return buf


def _read_pipe_until_eof(fd, deadline):
    out = b""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            break
        try:
            chunk = os.read(fd, 4096)
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                break
            raise
        if not chunk:
            break
        out += chunk
    return out


def _drain(fd, timeout=0.15):
    out = b""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return out
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            return out
        try:
            chunk = os.read(fd, 4096)
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                return out
            raise
        if not chunk:
            return out
        out += chunk


def _reap(pid, timeout):
    deadline = time.monotonic() + timeout
    while True:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return status
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.01)


def _kill_and_reap(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass


def _run_pty(child_fn, prompt_marker=None, answer=None, timeout=8.0):
    """Run child_fn in a real controlling PTY and return (output, payload)."""
    assert _pty is not None
    result_r, result_w = os.pipe()
    pid, master = _pty.fork()
    if pid == 0:
        os.close(result_r)
        try:
            os.close(master)
        except OSError:
            pass
        try:
            payload = child_fn()
            if not isinstance(payload, bytes):
                payload = str(payload).encode("utf-8")
        except BaseException as exc:  # pragma: no cover - child diagnostics
            payload = f"EXCEPTION:{exc!r}".encode("utf-8", "replace")
        try:
            _write_all(result_w, payload)
        finally:
            try:
                os.close(result_w)
            except OSError:
                pass
        os._exit(0)

    os.close(result_w)
    deadline = time.monotonic() + timeout
    output = b""
    payload = b""
    reaped = None
    result_open = True
    master_open = True
    try:
        if prompt_marker is not None:
            output = _read_until(master, prompt_marker, deadline)
            if prompt_marker not in output:
                raise AssertionError(
                    f"expected prompt {prompt_marker!r}, got {output!r}")
            if answer is not None:
                _write_all(master, answer)
        while time.monotonic() < deadline:
            watch = []
            if master_open:
                watch.append(master)
            if result_open:
                watch.append(result_r)
            if watch:
                ready, _, _ = select.select(watch, [], [], 0.05)
                for fd in ready:
                    try:
                        chunk = os.read(fd, 4096)
                    except OSError as exc:
                        if exc.errno in (errno.EIO, errno.EBADF):
                            chunk = b""
                        else:
                            raise
                    if fd == master:
                        if not chunk:
                            master_open = False
                        else:
                            output += chunk
                    else:
                        if not chunk:
                            result_open = False
                        else:
                            payload += chunk
            else:
                time.sleep(0.01)
            done, status = os.waitpid(pid, os.WNOHANG)
            if done == pid:
                reaped = status
                break
        if reaped is None:
            raise AssertionError("PTY child did not exit before the timeout")
        # The child may have closed the result pipe just before exit.
        while result_open:
            ready, _, _ = select.select([result_r], [], [], 0)
            if not ready:
                break
            try:
                chunk = os.read(result_r, 4096)
            except OSError as exc:
                if exc.errno in (errno.EIO, errno.EBADF):
                    break
                raise
            if not chunk:
                break
            payload += chunk
        if master_open:
            output += _drain(master)
        return output, payload
    finally:
        try:
            os.close(master)
        except OSError:
            pass
        try:
            os.close(result_r)
        except OSError:
            pass
        if reaped is None:
            _kill_and_reap(pid)


def _run_fork_pipe(child_fn, timeout=8.0):
    result_r, result_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(result_r)
        try:
            payload = child_fn()
            if not isinstance(payload, bytes):
                payload = str(payload).encode("utf-8")
        except BaseException as exc:  # pragma: no cover - child diagnostics
            payload = f"EXCEPTION:{exc!r}".encode("utf-8", "replace")
        try:
            _write_all(result_w, payload)
        finally:
            try:
                os.close(result_w)
            except OSError:
                pass
        os._exit(0)

    os.close(result_w)
    deadline = time.monotonic() + timeout
    payload = b""
    reaped = None
    try:
        payload = _read_pipe_until_eof(result_r, deadline)
        status = _reap(pid, max(0.1, deadline - time.monotonic()))
        if status is None:
            raise AssertionError("forked child did not exit before the timeout")
        reaped = status
        return payload
    finally:
        try:
            os.close(result_r)
        except OSError:
            pass
        if reaped is None:
            _kill_and_reap(pid)


def _clean_trust_env():
    for key in _CLEAN_ENV:
        os.environ.pop(key, None)


def _gate_child(action="grant", redirect=None):
    def child():
        _clean_trust_env()
        if redirect == "stdin":
            read_fd, write_fd = os.pipe()
            os.dup2(read_fd, 0)
            os.close(read_fd)
            os.close(write_fd)
            sys.stdin = os.fdopen(0, "r", closefd=False)
        elif redirect == "stderr":
            read_fd, write_fd = os.pipe()
            os.dup2(write_fd, 2)
            os.close(read_fd)
            os.close(write_fd)
            sys.stderr = os.fdopen(2, "w", closefd=False)
        kwargs = {
            "machine": "local",
            "pane": "w2:p9",
            "name": "raven",
            "role": "analyst",
            "instance": "fixture",
            "action": action,
            "environ": {},
            "stdin": sys.stdin,
            "stderr": sys.stderr,
            "tty": None,
        }
        result = boundary.authorize_trust_grant(**kwargs)
        return "ALLOWED" if result is None else f"ERR:{result}"
    return child


class _FakeTtyStream:
    def isatty(self):
        return True


def _no_tty_child():
    _clean_trust_env()
    os.setsid()
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)
    if devnull > 2:
        os.close(devnull)
    result = boundary.authorize_trust_grant(
        "local", "w2:p9", "raven", "analyst", instance="fixture",
        environ={}, stdin=_FakeTtyStream(), stderr=_FakeTtyStream(), tty=None)
    return "ALLOWED" if result is None else f"ERR:{result}"


def _cli_child(case, state_dir):
    def child():
        _clean_trust_env()
        os.environ["HAO_STATE_DIR"] = state_dir
        os.environ["HAO_TRUST_DIR"] = os.path.join(
            os.path.dirname(state_dir), "trust-root")
        os.environ["HAO_TRUST_DOMAIN"] = "local"
        lock_root = os.path.join(os.path.dirname(state_dir), "lock-root")
        os.makedirs(lock_root, exist_ok=True)
        os.chmod(lock_root, 0o700)
        hao._trust_lock_root = lambda: lock_root
        if case == "grant":
            panes = [{"pane_id": "w2:p9", "workspace_id": "w2", "label": "",
                      "agent": "claude", "cwd": "repo",
                      "terminal_id": "term-w2_p9",
                      "agent_session": {
                          "source": "herdr:claude", "agent": "claude",
                          "kind": "id", "value": "sess-w2_p9"}}]
            agents = [{"pane_id": "w2:p9", "name": "alder",
                       "agent": "claude", "agent_status": "idle",
                       "terminal_id": "term-w2_p9",
                       "agent_session": {
                           "source": "herdr:claude", "agent": "claude",
                           "kind": "id", "value": "sess-w2_p9"}}]
            argv = ["name", "w2:p9", "raven", "--role", "analyst",
                    "--trusted", "--json"]
        else:
            panes = [{"pane_id": "w2:p9", "workspace_id": "w2",
                      "label": "hao-raven-analyst-#trusted",
                      "agent": "claude", "cwd": "repo",
                      "terminal_id": "term-w2_p9",
                      "agent_session": {
                          "source": "herdr:claude", "agent": "claude",
                          "kind": "id", "value": "sess-w2_p9"}}]
            agents = [{"pane_id": "w2:p9", "name": "raven",
                       "agent": "claude", "agent_status": "idle",
                       "terminal_id": "term-w2_p9",
                       "agent_session": {
                           "source": "herdr:claude", "agent": "claude",
                           "kind": "id", "value": "sess-w2_p9"}}]
            argv = ["name", "w2:p9", "raven", "--role", "analyst",
                    "--untrusted", "--json"]

        def fake(args, machine=None):
            a = list(args)
            if a[:2] == ["agent", "list"]:
                return 0, json.dumps({"result": {"agents": agents}}), ""
            if a[:2] == ["pane", "list"]:
                return 0, json.dumps({"result": {"panes": panes}}), ""
            if a[:2] == ["pane", "get"]:
                for pane in panes:
                    if pane["pane_id"] == a[2]:
                        return 0, json.dumps({"result": {"pane": pane}}), ""
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            if a[:2] == ["agent", "get"]:
                for agent in agents:
                    if agent["pane_id"] == a[2]:
                        return 0, json.dumps({"result": {"agent": agent}}), ""
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            if a[:2] == ["agent", "rename"]:
                for agent in agents:
                    if agent["pane_id"] == a[2]:
                        agent["name"] = a[3]
                        return 0, "", ""
                return 1, "", '{"error":{"code":"agent_not_found"}}'
            if a[:2] == ["pane", "rename"]:
                for pane in panes:
                    if pane["pane_id"] == a[2]:
                        pane["label"] = a[3]
                        return 0, "", ""
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            if a[:2] == ["pane", "layout"]:
                pane_id = a[a.index("--pane") + 1] if "--pane" in a else None
                return 0, json.dumps({"result": {"layout": {"panes": [
                    {"pane_id": pane_id,
                     "rect": {"width": 120}}]}}}), ""
            return 0, "{}", ""

        hao.run_herdr = fake
        hao._POLICY_ERROR = None
        hao._ERROR_DETAIL = None
        hao._JSON_OUTPUT = False
        hao._JSON_HANDLED = False
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hao.main(argv)
        return json.dumps({
            "rc": rc, "out": out.getvalue(),
            "label": panes[0]["label"], "name": agents[0]["name"],
        })
    return child


PTY_SKIP_REASON = _probe_pty()


@unittest.skipIf(PTY_SKIP_REASON, PTY_SKIP_REASON or "")
class TestTrustPTY(unittest.TestCase):
    def assertGateResult(self, action, answer, expected, prompt_contains=()):
        marker = (
            b"Type 'confirm untrusted raven' to continue: "
            if action == "revoke"
            else b"Type 'confirm trusted raven' to continue: ")
        output, payload = _run_pty(
            _gate_child(action), prompt_marker=marker, answer=answer)
        self.assertIn(marker, output)
        for needle in prompt_contains:
            self.assertIn(needle.encode("utf-8"), output)
        self.assertEqual(payload, expected)

    def test_grant_success_full_prompt_before_answer(self):
        self.assertGateResult(
            "grant", b"confirm trusted raven\n", b"ALLOWED",
            prompt_contains=(
                "Grant #trusted marker:", "pane: w2:p9", "name: raven",
                "role: analyst"))

    def test_revoke_success_full_prompt_before_answer(self):
        self.assertGateResult(
            "revoke", b"confirm untrusted raven\n", b"ALLOWED",
            prompt_contains=("Revoke #trusted marker:", "pane: w2:p9",
                             "name: raven", "role: analyst"))

    def test_wrong_confirmation_word_rejected(self):
        for word in (b"confirm untrusted raven\n", b"wrong\n"):
            with self.subTest(word=word):
                self.assertGateResult("grant", word, b"ERR:E_TRUST_AUTHORITY")

    def test_veof_rejected(self):
        # Default terminal VEOF character in canonical mode.
        self.assertGateResult("grant", b"\x04", b"ERR:E_TRUST_AUTHORITY")

    def test_invalid_utf8_rejected(self):
        self.assertGateResult(
            "grant", b"\xff\xfe\n", b"ERR:E_TRUST_AUTHORITY")

    def test_stdin_not_tty_rejected_without_prompt(self):
        output, payload = _run_pty(_gate_child("grant", redirect="stdin"))
        self.assertEqual(payload, b"ERR:E_TRUST_AUTHORITY")
        self.assertNotIn(b"Grant #trusted marker:", output)

    def test_stderr_not_tty_rejected_without_prompt(self):
        output, payload = _run_pty(_gate_child("grant", redirect="stderr"))
        self.assertEqual(payload, b"ERR:E_TRUST_AUTHORITY")
        self.assertNotIn(b"Grant #trusted marker:", output)

    def test_no_controlling_terminal_rejected(self):
        payload = _run_fork_pipe(_no_tty_child)
        self.assertEqual(payload, b"ERR:E_TRUST_AUTHORITY")

    def test_cli_grant_and_revoke_through_real_pty(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o700)
            state = os.path.join(tmp, "tasks")
            output, payload = _run_pty(
                _cli_child("grant", state),
                prompt_marker=b"Type 'confirm trusted raven' to continue: ",
                answer=b"confirm trusted raven\n")
            self.assertIn(b"Grant #trusted marker:", output)
            result = json.loads(payload.decode("utf-8"))
            self.assertEqual(result["rc"], 0, result)
            data = json.loads(result["out"].strip())
            self.assertTrue(data["ok"])
            self.assertEqual(data["label"], "hao-raven-analyst-#trusted")
            self.assertEqual(data["trust_state"], "active")
            self.assertEqual(data["granted_by"], "human")
            self.assertEqual(result["label"], "hao-raven-analyst-#trusted")
            self.assertEqual(result["name"], "raven")

            output, payload = _run_pty(
                _cli_child("revoke", state),
                prompt_marker=(
                    b"Type 'confirm untrusted raven' to continue: "),
                answer=b"confirm untrusted raven\n")
            self.assertIn(b"Revoke #trusted marker:", output)
            result = json.loads(payload.decode("utf-8"))
            self.assertEqual(result["rc"], 0, result)
            data = json.loads(result["out"].strip())
            self.assertTrue(data["ok"])
            self.assertEqual(data["label"], "hao-raven-analyst")
            self.assertEqual(data["trust_state"], "absent")
            self.assertEqual(result["label"], "hao-raven-analyst")


if __name__ == "__main__":
    unittest.main()
