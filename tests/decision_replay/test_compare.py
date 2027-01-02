"""Behavioral tests for decision-replay/scripts/compare.py (stdlib only)."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "decision-replay"
SCRIPT = SKILL_DIR / "scripts" / "compare.py"

T1 = "2026-01-02T03:04:05Z"
T2 = "2026-01-02T04:05:06Z"
HEAD_A = "a" * 40
HEAD_B = "b" * 40
MAX_BYTES = 4 * 1024 * 1024


def event(source, eid, body="synthetic body", at=T1, repo="acme/demo",
          number=12, **extra):
    prefix = {
        "comment": "issuecomment-",
        "review": "pullrequestreview-",
        "inline": "discussion_r",
    }[source]
    obj = {
        "source": source,
        "id": eid,
        "url": "https://github.com/%s/pull/%d#%s%d"
               % (repo, number, prefix, eid),
        "at": at,
        "body": body,
    }
    obj.update(extra)
    return obj


def snapshot(events, number=12, head=HEAD_A, **extra):
    obj = {"number": number, "head": head, "events": events}
    obj.update(extra)
    return obj


class CompareBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self._n = 0

    def assert_script(self):
        self.assertTrue(SCRIPT.is_file(),
                        "missing decision-replay/scripts/compare.py")

    def write_obj(self, obj, name=None):
        self._n += 1
        path = self.tmp / (name or ("f%d.json" % self._n))
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    def write_raw(self, data, name=None):
        self._n += 1
        path = self.tmp / (name or ("r%d.bin" % self._n))
        path.write_bytes(data)
        return path

    def run_cli(self, *args, timeout=10):
        self.assert_script()
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *[str(a) for a in args]],
            capture_output=True, text=True, timeout=timeout, cwd=str(self.tmp))

    def assert_ok(self, res, rc, expected):
        self.assertEqual(res.returncode, rc, (res.stdout, res.stderr))
        self.assertEqual(res.stderr, "")
        self.assertTrue(res.stdout.endswith("\n"))
        self.assertEqual(res.stdout.count("\n"), 1)
        payload = json.loads(res.stdout)
        self.assertEqual(
            list(payload),
            ["scope", "pr_fields", "added", "removed", "changed",
             "uncompared"])
        self.assertEqual(payload, expected)

    def assert_error(self, res, category, forbidden=()):
        self.assertEqual(res.returncode, 2, (res.stdout, res.stderr))
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "compare: %s\n" % category)
        self.assertEqual(res.stderr.count("\n"), 1)
        for item in forbidden:
            self.assertNotIn(str(item), res.stderr)
            self.assertNotIn(str(item), res.stdout)


class TestDecisionReplayCompare(CompareBase):
    def test_help_prints_usage_examples_and_exit_codes(self):
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                res = self.run_cli(flag)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stderr, "")
                for token in ("Usage", "compare.py OLD NEW", "Example",
                              "Exit codes", "0", "1", "2", "--help"):
                    self.assertIn(token, res.stdout)

    def test_reorder_and_verdict_only_difference_exit_zero(self):
        old = snapshot([
            event("comment", 10, body="alpha", verdict="old"),
            event("review", 20, body="beta", state="", author="bob"),
        ])
        new = snapshot([
            event("review", 20, body="beta", state="", author="bob",
                  verdict="new"),
            event("comment", 10, body="alpha"),
        ])
        res = self.run_cli(self.write_obj(old), self.write_obj(new))
        self.assert_ok(res, 0, {
            "scope": "full", "pr_fields": [], "added": [], "removed": [],
            "changed": [], "uncompared": 0})
        self.assertNotIn("alpha", res.stdout)

    def test_full_compare_reports_sorted_changes_and_add_remove(self):
        old = snapshot([
            event("comment", 30, body="old body", state="open", author="a"),
            event("review", 5, body="review body", state="", author="r"),
            event("inline", 8, body="removed body", path="a.py", line=1),
        ], state="open", merged=False, head_at=T1)
        new = snapshot([
            event("review", 5, body="review body", state="", author="r"),
            event("comment", 30, body="new body", at=T2, state="closed",
                  author="a"),
            event("inline", 10, body="added ten"),
            event("inline", 2, body="added two"),
        ], head=HEAD_B, state="closed", merged=True, head_at=T2)
        res = self.run_cli(self.write_obj(old), self.write_obj(new))
        self.assert_ok(res, 1, {
            "scope": "full",
            "pr_fields": ["head", "head_at", "merged", "state"],
            "added": [["inline", 2], ["inline", 10]],
            "removed": [["inline", 8]],
            "changed": [["comment", 30, ["at", "body", "state"]]],
            "uncompared": 0,
        })

    def test_event_scope_matches_once_and_reports_uncompared(self):
        old_ev = event("comment", 30, body="old body", state="open")
        new = snapshot([
            event("comment", 30, body="new body", at=T2, state="open"),
            event("review", 5, body="review body"),
            event("inline", 8, body="other"),
        ])
        res = self.run_cli(self.write_obj(old_ev), self.write_obj(new))
        self.assert_ok(res, 1, {
            "scope": "event", "pr_fields": [], "added": [], "removed": [],
            "changed": [["comment", 30, ["at", "body"]]],
            "uncompared": 2,
        })
        self.assertNotIn("old body", res.stdout)
        self.assertNotIn("new body", res.stdout)
        same = event("comment", 30, body="same", verdict="changes")
        new_same = snapshot([
            event("comment", 30, body="same", verdict="approved"),
            event("review", 5, body="review body"),
        ])
        res2 = self.run_cli(self.write_obj(same), self.write_obj(new_same))
        self.assert_ok(res2, 0, {
            "scope": "event", "pr_fields": [], "added": [], "removed": [],
            "changed": [], "uncompared": 1,
        })

    def test_event_scope_miss_and_cross_project_exit_two(self):
        new = snapshot([event("comment", 30)])
        missing = event("comment", 99)
        res = self.run_cli(self.write_obj(missing), self.write_obj(new))
        self.assert_error(res, "event_not_found")
        other_pr = event("comment", 30, number=13)
        res2 = self.run_cli(self.write_obj(other_pr), self.write_obj(new))
        self.assert_error(res2, "cross_project")
        other_repo = event("comment", 30, repo="other/demo")
        res3 = self.run_cli(self.write_obj(other_repo), self.write_obj(new))
        self.assert_error(res3, "cross_project")

    def test_cross_source_same_id_and_duplicate_identity(self):
        old = snapshot([
            event("comment", 7, body="c1"),
            event("review", 7, body="r1"),
        ])
        new = snapshot([
            event("review", 7, body="r2"),
            event("comment", 7, body="c2"),
        ])
        res = self.run_cli(self.write_obj(old), self.write_obj(new))
        self.assert_ok(res, 1, {
            "scope": "full", "pr_fields": [], "added": [], "removed": [],
            "changed": [
                ["comment", 7, ["body"]],
                ["review", 7, ["body"]],
            ],
            "uncompared": 0,
        })
        dup = snapshot([event("comment", 7), event("comment", 7)])
        res2 = self.run_cli(self.write_obj(old), self.write_obj(dup))
        self.assert_error(res2, "invalid_format")

    def test_missing_and_null_optional_fields_are_distinct(self):
        old = event("comment", 7, body="x")
        new = snapshot([event("comment", 7, body="x", commit=None,
                              association=None, path=None, line=None,
                              state="")])
        res = self.run_cli(self.write_obj(old), self.write_obj(new))
        self.assert_ok(res, 1, {
            "scope": "event", "pr_fields": [], "added": [], "removed": [],
            "changed": [
                ["comment", 7,
                 ["association", "commit", "line", "path", "state"]]],
            "uncompared": 0,
        })
        old_null = snapshot([event("comment", 7, body="x", commit=None,
                                   association=None, path=None, line=None)])
        new_null = snapshot([event("comment", 7, body="x", commit=None,
                                   association=None, path=None, line=None)])
        res2 = self.run_cli(self.write_obj(old_null),
                            self.write_obj(new_null))
        self.assert_ok(res2, 0, {
            "scope": "full", "pr_fields": [], "added": [], "removed": [],
            "changed": [], "uncompared": 0,
        })
        empty_old = event("comment", 7, body="")
        empty_new = snapshot([event("comment", 7, body="")])
        res3 = self.run_cli(self.write_obj(empty_old),
                            self.write_obj(empty_new))
        self.assert_ok(res3, 0, {
            "scope": "event", "pr_fields": [], "added": [], "removed": [],
            "changed": [], "uncompared": 0,
        })

    def test_cross_project_and_url_identity_errors(self):
        old = snapshot([event("comment", 10)])
        new_repo = snapshot([event("comment", 10, repo="acme/other")])
        res = self.run_cli(self.write_obj(old), self.write_obj(new_repo))
        self.assert_error(res, "cross_project")
        new_pr = snapshot([event("comment", 10, number=13)], number=13)
        res2 = self.run_cli(self.write_obj(old), self.write_obj(new_pr))
        self.assert_error(res2, "cross_project")
        mixed = snapshot([
            event("comment", 10, repo="acme/demo"),
            event("review", 11, repo="acme/other"),
        ])
        res3 = self.run_cli(self.write_obj(old), self.write_obj(mixed))
        self.assert_error(res3, "cross_project")
        wrong_number = snapshot([event("comment", 10, number=13)])
        res4 = self.run_cli(self.write_obj(old), self.write_obj(wrong_number))
        self.assert_error(res4, "cross_project")
        case_old = snapshot([event("comment", 10, repo="Acme/Demo", number=12)])
        case_new = snapshot([event("comment", 10, repo="acme/demo")])
        res5 = self.run_cli(self.write_obj(case_old), self.write_obj(case_new))
        self.assert_error(res5, "cross_project")

    def test_snapshot_pr_fields_presence_and_merged_validation(self):
        ev = [event("comment", 10, body="same")]
        old = snapshot(ev)
        new = snapshot(ev, state="open", merged=False, head_at=T1)
        res = self.run_cli(self.write_obj(old), self.write_obj(new))
        self.assert_ok(res, 1, {
            "scope": "full",
            "pr_fields": ["head_at", "merged", "state"],
            "added": [], "removed": [], "changed": [], "uncompared": 0,
        })
        merged_open = snapshot(ev, state="open", merged=True)
        res2 = self.run_cli(self.write_obj(old), self.write_obj(merged_open))
        self.assert_error(res2, "invalid_format")
        merged_closed = snapshot(ev, state="closed", merged=True, head_at=T1)
        res3 = self.run_cli(self.write_obj(new), self.write_obj(merged_closed))
        self.assert_ok(res3, 1, {
            "scope": "full", "pr_fields": ["merged", "state"],
            "added": [], "removed": [], "changed": [], "uncompared": 0,
        })

    def test_schema_and_encoding_errors_are_exit_two(self):
        valid_old = snapshot([event("comment", 10, body="valid")])
        ev = event("comment", 10, body="valid")
        bad_objs = [
            [],
            "not object",
            snapshot([ev], number=0),
            snapshot([ev], number=True),
            snapshot([ev], number=12.0),
            snapshot([ev], number="12"),
            snapshot([ev], head="A" * 40),
            snapshot([ev], head="a" * 39),
            snapshot([ev], head="g" * 40),
            snapshot([]),
            snapshot("x"),
            snapshot([1]),
            snapshot([ev], state="merged"),
            snapshot([ev], state=None),
            snapshot([ev], merged=1),
            snapshot([ev], merged="false"),
            snapshot([ev], head_at="2026-02-30T00:00:00Z"),
            snapshot([ev], head_at="2026-01-02 03:04:05"),
            snapshot([ev], head_at="2026-01-02T24:00:00Z"),
            snapshot([dict(ev, unknown="x")]),
            snapshot([{k: v for k, v in ev.items() if k != "body"}]),
            snapshot([dict(ev, body=None)]),
            snapshot([dict(ev, body=7)]),
            snapshot([dict(ev, source="issue")]),
            snapshot([dict(ev, id=0)]),
            snapshot([dict(ev, id=-1)]),
            snapshot([dict(ev, id=True)]),
            snapshot([dict(ev, id=10.0)]),
            snapshot([dict(ev, id="10")]),
            snapshot([dict(ev, url="http://github.com/acme/demo/pull/12"
                               "#issuecomment-10")]),
            snapshot([dict(ev, url="https://github.com/./demo/pull/12"
                               "#issuecomment-10")]),
            snapshot([dict(ev, url="https://github.com/acme/demo/pull/012"
                               "#issuecomment-10")]),
            snapshot([dict(ev, url="https://github.com/acme/demo/pull/12"
                               "#pullrequestreview-10")]),
            snapshot([dict(ev, url="https://github.com/acme/demo/pull/12"
                               "#issuecomment-11")]),
            snapshot([dict(ev, url="https://github.com/acme/demo/pull/12"
                               "#issuecomment-10?x=1")]),
            snapshot([dict(ev, state=None)]),
            snapshot([dict(ev, state=7)]),
            snapshot([dict(ev, author="")]),
            snapshot([dict(ev, author=None)]),
            snapshot([dict(ev, commit="A" * 40)]),
            snapshot([dict(ev, commit="a" * 39)]),
            snapshot([dict(ev, association="")]),
            snapshot([dict(ev, path="")]),
            snapshot([dict(ev, line=0)]),
            snapshot([dict(ev, line=True)]),
            snapshot([dict(ev, line=1.0)]),
            snapshot([dict(ev, verdict=None)]),
            snapshot([dict(ev, verdict=7)]),
            snapshot([dict(ev, at="2026-01-02T03:04:05")]),
        ]
        for idx, bad in enumerate(bad_objs):
            with self.subTest(case=idx):
                res = self.run_cli(self.write_obj(valid_old),
                                   self.write_obj(bad))
                self.assert_error(res, "invalid_format")
        raw_bad = [
            b"",
            b"\xff\xfe\x00",
            b"{\"number\": 12, \"number\": 12, \"head\": \""
            + HEAD_A.encode() + b"\", \"events\": ["
            + json.dumps(ev).encode() + b"]}",
            b"{\"number\": NaN}",
            b"{\"number\": 12, \"head\": \"" + HEAD_A.encode()
            + b"\", \"events\": [{\"source\":\"comment\",\"id\":10,"
              b"\"url\":\"https://github.com/acme/demo/pull/12"
              b"#issuecomment-10\",\"at\":\"" + T1.encode()
            + b"\",\"body\":\"\\ud800\"}]}",
            b"{\"number\": 12, \"head\": \"" + HEAD_A.encode()
            + b"\", \"events\": [{\"source\":\"comment\",\"id\":10,"
              b"\"url\":\"https://github.com/acme/demo/pull/12"
              b"#issuecomment-10\",\"at\":\"" + T1.encode()
            + b"\",\"body\":\"x\",\"line\":1e400}]}",
        ]
        for idx, raw in enumerate(raw_bad):
            with self.subTest(raw=idx):
                res = self.run_cli(self.write_obj(valid_old),
                                   self.write_raw(raw))
                self.assert_error(res, "invalid_format")
        bad_old_event = dict(ev, body=None)
        res = self.run_cli(self.write_obj(bad_old_event),
                           self.write_obj(snapshot([ev])))
        self.assert_error(res, "invalid_format")

    def test_file_safety_limits_and_fifo_no_hang(self):
        ev = event("comment", 10, body="x")
        valid = self.write_obj(snapshot([ev]), "valid.json")
        target = self.write_obj(snapshot([ev]), "target.json")
        link = self.tmp / "link.json"
        os.symlink(target, link)
        res = self.run_cli(link, valid)
        self.assert_error(res, "unreadable", forbidden=(str(link),
                                                         str(target)))
        res2 = self.run_cli(self.tmp / "missing.json", valid)
        self.assert_error(res2, "unreadable")
        directory = self.tmp / "adir"
        directory.mkdir()
        res3 = self.run_cli(directory, valid)
        self.assert_error(res3, "unreadable")
        fifo = self.tmp / "pipe.json"
        os.mkfifo(fifo)
        res4 = self.run_cli(fifo, valid, timeout=5)
        self.assert_error(res4, "unreadable")
        too_big = self.write_raw(b" " * (MAX_BYTES + 1))
        res5 = self.run_cli(too_big, valid)
        self.assert_error(res5, "too_large")
        exact = self.write_raw(
            json.dumps(snapshot([ev])).encode() + b" " * 8,
            "exact.json")
        size = exact.stat().st_size
        if size <= MAX_BYTES:
            pad = MAX_BYTES - size
            exact.write_bytes(exact.read_bytes() + b" " * pad)
        res6 = self.run_cli(valid, exact)
        self.assert_ok(res6, 0, {
            "scope": "full", "pr_fields": [], "added": [], "removed": [],
            "changed": [], "uncompared": 0,
        })

    def test_usage_errors_do_not_echo_arguments_or_paths(self):
        a = self.tmp / "only-one.json"
        res = self.run_cli()
        self.assert_error(res, "usage")
        res2 = self.run_cli(a)
        self.assert_error(res2, "usage", forbidden=(str(a),))
        res3 = self.run_cli(a, a, a)
        self.assert_error(res3, "usage", forbidden=(str(a),))
        res4 = self.run_cli("--bogus")
        self.assert_error(res4, "usage")
        res5 = self.run_cli("--help", "extra")
        self.assert_error(res5, "usage")
        res6 = self.run_cli("--bogus", "other")
        self.assert_error(res6, "usage")

    def test_body_never_leaks_and_embedded_commands_not_executed(self):
        marker = self.tmp / "pwned-marker"
        secret = "SYNTHETIC" + "-BODY-MARKER-9f3a"
        payload = "%s $(touch %s) ; echo pwned" % (secret, marker)
        old = snapshot([event("comment", 10, body=payload)])
        new = snapshot([event("comment", 10, body="changed " + payload)])
        before = {p.name for p in self.tmp.iterdir()}
        res = self.run_cli(self.write_obj(old), self.write_obj(new))
        self.assert_ok(res, 1, {
            "scope": "full", "pr_fields": [], "added": [], "removed": [],
            "changed": [["comment", 10, ["body"]]],
            "uncompared": 0,
        })
        self.assertNotIn(secret, res.stdout)
        self.assertNotIn(secret, res.stderr)
        self.assertNotIn(str(marker), res.stdout)
        self.assertNotIn(str(marker), res.stderr)
        self.assertFalse(marker.exists(), "embedded shell command executed")
        after_inputs = {p.name for p in self.tmp.iterdir()}
        self.assertEqual(after_inputs - before,
                         {"f1.json", "f2.json"})
        bad = self.write_raw(("{\"number\": 12, \"head\": \"%s\", "
                              "\"events\": [{\"body\": \"%s\""
                              % (HEAD_A, secret)).encode() + b"}")
        res2 = self.run_cli(bad, self.write_obj(new))
        self.assert_error(res2, "invalid_format", forbidden=(secret, str(bad)))

    def test_copied_skill_directory_is_standalone(self):
        self.assertTrue(SKILL_DIR.is_dir(), "missing decision-replay directory")
        copied = self.tmp / "decision-replay"
        shutil.copytree(SKILL_DIR, copied)
        worker = self.tmp / "inputs"
        worker.mkdir()
        old_path = worker / "old.json"
        new_path = worker / "new.json"
        old_path.write_text(json.dumps(snapshot([
            event("comment", 10, body="before")])))
        new_path.write_text(json.dumps(snapshot([
            event("comment", 10, body="after")])))
        script = copied / "scripts" / "compare.py"
        self.assertTrue(script.is_file(), "copied compare.py missing")
        before = {p.relative_to(self.tmp).as_posix()
                  for p in self.tmp.rglob("*")}
        proc = subprocess.run(
            [sys.executable, "-B", str(script), str(old_path), str(new_path)],
            capture_output=True, text=True, timeout=10, cwd=str(self.tmp))
        self.assertEqual(proc.returncode, 1, (proc.stdout, proc.stderr))
        self.assertEqual(proc.stderr, "")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["changed"],
                         [["comment", 10, ["body"]]])
        after = {p.relative_to(self.tmp).as_posix()
                 for p in self.tmp.rglob("*")}
        self.assertEqual(after, before, "copied CLI left new files")
        help_proc = subprocess.run(
            [sys.executable, "-B", str(script), "--help"],
            capture_output=True, text=True, timeout=10, cwd=str(self.tmp))
        self.assertEqual(help_proc.returncode, 0)
        self.assertEqual(help_proc.stderr, "")

    def _raw_event(self, source, id_digits, body, number_digits,
                   line_digits=None, repo="acme/demo", at=T1):
        prefix = {
            "comment": "issuecomment-",
            "review": "pullrequestreview-",
            "inline": "discussion_r",
        }[source]
        url = "https://github.com/%s/pull/%s#%s%s" % (
            repo, number_digits, prefix, id_digits)
        parts = [
            '"source":' + json.dumps(source),
            '"id":' + id_digits,
            '"url":' + json.dumps(url),
            '"at":' + json.dumps(at),
            '"body":' + json.dumps(body),
        ]
        if line_digits is not None:
            parts.append('"line":' + line_digits)
        return "{" + ",".join(parts) + "}"

    def _raw_snapshot(self, number_digits, events, head=HEAD_A,
                      extra=""):
        return ('{"number":' + number_digits
                + ',"head":' + json.dumps(head)
                + ',"events":[' + ",".join(events) + "]" + extra + "}")

    def test_large_positive_integers_are_cross_version_stable(self):
        self.assert_script()
        head = HEAD_A
        for digits in (4300, 4301):
            with self.subTest(digits=digits):
                number_digits = "7" * digits
                id_digits = "5" * digits
                line_digits = "9" * digits
                raw = self._raw_snapshot(number_digits, [
                    self._raw_event("comment", id_digits, "same body",
                                    number_digits,
                                    line_digits=line_digits),
                    self._raw_event("inline", "1" * digits, "other body",
                                    number_digits, line_digits="1"),
                ], head=head)
                old = self.write_raw(raw.encode("utf-8"), "big-old.json")
                new = self.write_raw(raw.encode("utf-8"), "big-new.json")
                res = self.run_cli(old, new)
                self.assertEqual(res.returncode, 0, (res.stdout, res.stderr))
                self.assertEqual(res.stderr, "")
                self.assertEqual(
                    res.stdout,
                    '{"scope":"full","pr_fields":[],"added":[],'
                    '"removed":[],"changed":[],"uncompared":0}\n')
        number_digits = "7" * 4301
        id_digits = "5" * 4301
        old_line = self._raw_snapshot(number_digits, [
            self._raw_event("comment", id_digits, "same body",
                            number_digits, line_digits="9" * 4301)])
        new_line = self._raw_snapshot(number_digits, [
            self._raw_event("comment", id_digits, "same body",
                            number_digits, line_digits="1" * 4302)])
        res2 = self.run_cli(
            self.write_raw(old_line.encode("utf-8"), "line-old.json"),
            self.write_raw(new_line.encode("utf-8"), "line-new.json"))
        self.assertEqual(res2.returncode, 1, (res2.stdout, res2.stderr))
        self.assertEqual(res2.stderr, "")
        self.assertEqual(
            res2.stdout,
            '{"scope":"full","pr_fields":[],"added":[],"removed":[],'
            '"changed":[["comment",' + id_digits + ',["line"]]],'
            '"uncompared":0}\n')
        quoted = self._raw_snapshot(number_digits, [
            self._raw_event("comment", '"' + id_digits + '"', "same body",
                            number_digits)])
        res3 = self.run_cli(
            self.write_raw(quoted.encode("utf-8"), "quoted-id.json"),
            self.write_raw(
                self._raw_snapshot(number_digits, [
                    self._raw_event("comment", id_digits, "same body",
                                    number_digits)]).encode("utf-8"),
                "numeric-id.json"))
        self.assert_error(res3, "invalid_format")

    def test_large_integer_event_ids_sort_numerically_and_raw(self):
        self.assert_script()
        number_digits = "7" * 4301
        a_short = "1" + "0" * 4300      # 4301 digits
        a_mid = "9" * 4301              # 4301 digits, larger than a_short
        a_long = "1" * 4302             # 4302 digits, larger by length
        r_short = "5" * 4301            # 4301 digits
        r_long = "2" * 4302             # 4302 digits, larger numerically
        c_id = "3" * 4302               # changed event id
        keep_id = "4" * 4301            # unchanged event id
        old = self._raw_snapshot(number_digits, [
            self._raw_event("comment", c_id, "old body", number_digits),
            self._raw_event("inline", r_short, "remove 1", number_digits),
            self._raw_event("inline", r_long, "remove 2", number_digits),
            self._raw_event("review", keep_id, "unchanged", number_digits),
        ])
        new = self._raw_snapshot(number_digits, [
            self._raw_event("review", keep_id, "unchanged", number_digits),
            self._raw_event("inline", a_mid, "add mid", number_digits),
            self._raw_event("inline", a_short, "add short", number_digits),
            self._raw_event("inline", a_long, "add long", number_digits),
            self._raw_event("comment", c_id, "new body", number_digits),
        ])
        res = self.run_cli(
            self.write_raw(old.encode("utf-8"), "sort-old.json"),
            self.write_raw(new.encode("utf-8"), "sort-new.json"))
        self.assertEqual(res.returncode, 1, (res.stdout, res.stderr))
        self.assertEqual(res.stderr, "")
        expected = (
            '{"scope":"full","pr_fields":[],"added":['
            '["inline",' + a_short + '],["inline",' + a_mid + '],'
            '["inline",' + a_long + ']],"removed":['
            '["inline",' + r_short + '],["inline",' + r_long + ']],'
            '"changed":[["comment",' + c_id + ',["body"]]],'
            '"uncompared":0}\n')
        self.assertEqual(res.stdout, expected)
        # A huge quoted id remains a wrong type, not an integer.
        bad = self._raw_snapshot(number_digits, [
            self._raw_event("comment", '"' + c_id + '"', "old body",
                            number_digits)])
        res2 = self.run_cli(
            self.write_raw(bad.encode("utf-8"), "sort-bad.json"),
            self.write_raw(new.encode("utf-8"), "sort-new2.json"))
        self.assert_error(res2, "invalid_format")

    def test_missing_or_zero_open_flags_refuse_before_open(self):
        self.assert_script()
        spec = importlib.util.spec_from_file_location(
            "decision_replay_compare_probe", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        for label, attrs in (
                ("missing_no_follow", {"O_NONBLOCK": 1}),
                ("missing_nonblock", {"O_NOFOLLOW": 1}),
                ("zero_no_follow", {"O_NONBLOCK": 1, "O_NOFOLLOW": 0}),
                ("zero_nonblock", {"O_NOFOLLOW": 1, "O_NONBLOCK": 0})):
            with self.subTest(label=label):
                calls = []

                class FakeOS(object):
                    O_RDONLY = os.O_RDONLY

                    def __init__(self, extra):
                        for key, value in extra.items():
                            setattr(self, key, value)

                    def open(self, *args, **kwargs):
                        calls.append(args)
                        raise OSError(9, "fake open refused")

                fake = FakeOS(attrs)
                with mock.patch.object(module, "os", fake):
                    with self.assertRaises(module.CompareError) as raised:
                        module._read_bytes("never-touched-file")
                self.assertEqual(raised.exception.category, "unreadable")
                self.assertEqual(calls, [], "open must not be called")


if __name__ == "__main__":
    unittest.main()
