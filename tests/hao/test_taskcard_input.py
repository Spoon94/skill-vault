"""Issue #50 Wave 1: validated task input and unified task cards."""
import argparse
import ast
import contextlib
import inspect
import io
import json
import os
import unittest
from unittest import mock

import test_issue43_default_and_cross_tier as T43
import test_remote_peer as RP

hao = T43.hao
led_mod = T43.led_mod

CARD_START = "--- HAO CARD START ---"
CARD_END = "--- HAO CARD END ---"
FIELDS_EXPECTED = ("one of: objective, deliverables, acceptance, "
                   "scope, constraints")
INCOMPAT_EXPECTED = "compatible option with --task"

PAYMENT_SPEC = {
    "objective": "核对三笔支付样例并给出对账结论",
    "deliverables": ["逐笔核对 A/B/C 差额", "给出净差额与说明"],
    "acceptance": ["逐笔差额正确", "净差额可复核"],
    "scope": "仅使用提供的公开样例数据",
    "constraints": ["只读", "不得访问网络"],
}


def _copy_spec(spec=None):
    return json.loads(json.dumps(spec or PAYMENT_SPEC, ensure_ascii=False))


def _marker(suffix):
    return "SYNTHETIC_SECRET_MARKER_" + suffix


def _parse_card_block(text):
    if CARD_START not in text or CARD_END not in text:
        raise AssertionError("no HAO CARD block in prompt: " + text[:200])
    body = text.split(CARD_START, 1)[1].split(CARD_END, 1)[0]
    out = {}
    current = None
    for raw in body.splitlines():
        line = raw.rstrip("\r\n")
        if not line:
            continue
        if line.startswith("  - "):
            if current is None or not isinstance(out.get(current), list):
                raise AssertionError("list item without list key: " + line)
            try:
                item = json.loads(line[4:].strip())
            except Exception as exc:
                raise AssertionError(f"bad list item {line!r}: {exc}")
            out[current].append(item)
            continue
        if line.endswith(":") and ": " not in line:
            current = line[:-1]
            if current in out:
                raise AssertionError("duplicate card key: " + current)
            out[current] = []
            continue
        if ": " in line:
            key, val = line.split(": ", 1)
            if key in out:
                raise AssertionError("duplicate card key: " + key)
            try:
                out[key] = json.loads(val.strip())
            except Exception as exc:
                raise AssertionError(f"bad card value for {key}: {exc}")
            current = key
            continue
        raise AssertionError("unrecognized card line: " + line)
    return out, body


class _IssueBase(unittest.TestCase):
    def setUp(self):
        self.case = T43.Issue43Case("runTest")
        self.case.setUp()

    def tearDown(self):
        try:
            self.case.tearDown()
        finally:
            try:
                self.case.doCleanups()
            finally:
                hao._ERROR_DETAIL = None
                hao._POLICY_ERROR = None
                hao._JSON_OUTPUT = False
                hao._JSON_HANDLED = False
                hao._LEDGER_WARNED = False
                hao._WAIT_DIAG = None
                hao._WAIT_MISSING_DONE = False

    def fresh(self):
        self.case.reset_state()
        return self.case.seed_into_state()

    def run_env(self, world, argv, caller="w1:p1", extra_env=None):
        return self.case.run_env(world, argv, caller, extra_env=extra_env)

    def _json_one(self, out, err=""):
        text = (out or "").strip()
        try:
            data = json.loads(text)
        except Exception as exc:
            self.fail(f"expected one JSON object on stdout: "
                      f"out={out!r} err={err!r} ({exc})")
        if not isinstance(data, dict):
            self.fail(f"expected JSON object, got {type(data).__name__}: {data!r}")
        return data

    def _task_files(self, state_dir):
        if not os.path.isdir(state_dir):
            return []
        return sorted(fn for fn in os.listdir(state_dir) if fn.endswith(".json"))

    def _last_prompt(self, world, pane):
        prompts = [p[2] for p in world.prompt_calls() if p[1] == pane]
        if not prompts:
            self.fail(f"no prompt sent to {pane}: {world.prompt_calls()!r}")
        return prompts[-1]

    def _assert_task_card(self, card, spec):
        self.assertEqual(card.get("type"), "task", card)
        for key, value in spec.items():
            self.assertEqual(card.get(key), value, (key, card))

    def _assert_invalid_task(self, rc, out, err, field, expected):
        self.assertEqual(rc, 2, (out, err))
        payload = self._json_one(out, err)
        self.assertEqual(set(payload.keys()),
                         {"ok", "exit", "error", "field", "expected"},
                         payload)
        self.assertIs(payload.get("ok"), False, payload)
        self.assertEqual(payload.get("exit"), 2, payload)
        self.assertEqual(payload.get("error"), "invalid_task", payload)
        self.assertEqual(payload.get("field"), field, payload)
        self.assertEqual(payload.get("expected"), expected, payload)
        self.assertIn("invalid task card input", err)

    def _assert_explicit_metadata(self, rec, spec, card_id):
        self.assertEqual(rec.get("task_version"), 2, rec)
        self.assertEqual(rec.get("purpose"), "assignment", rec)
        self.assertEqual(rec.get("task_spec"), spec, rec)
        self.assertEqual(rec.get("root_card_id"), card_id, rec)
        self.assertEqual(rec.get("round"), 1, rec)


class TestTaskInputPlainAndExplicit(_IssueBase):
    def test_plain_ask_objective_json_constraints_string_rejected_without_side_effects(self):
        w = self.fresh()
        raw = json.dumps({"objective": "核对样例", "constraints": "只读"},
                         ensure_ascii=False)
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", raw, "--json"], "w1:p1")
        self._assert_invalid_task(rc, out, err, "constraints", "list[str]")
        self.assertNotIn("只读", out + err)
        self.assertEqual(w.prompt_calls(), [])
        self.assertEqual(self._task_files(self.case.state), [])
        occ_dir = os.path.join(self.case.trust_dir(), "receipt-occupancy")
        if os.path.isdir(occ_dir):
            self.assertEqual(
                [fn for fn in os.listdir(occ_dir) if fn.endswith(".json")], [])

    def test_plain_ask_objective_json_constraints_list_accepted_and_kept(self):
        w = self.fresh()
        spec = {"objective": "核对样例", "constraints": ["只读"]}
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", raw, "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        card, body = _parse_card_block(self._last_prompt(w, "w1:p2"))
        self._assert_task_card(card, spec)
        self.assertEqual(card.get("task_id"), data.get("shortid"))
        self.assertEqual(card.get("card_id"), data.get("card_id"))
        self.assertIn('"只读"', body)
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        self.assertEqual(recs[0].get("card_type"), "task")
        for key in ("task_version", "purpose", "task_spec",
                    "root_card_id", "round"):
            self.assertNotIn(key, recs[0])

    def test_plain_ask_objective_json_wrong_types_and_unknown_inputs_rejected(self):
        cases = [
            ({"objective": "核对样例", "deliverables": "净差额"},
             "deliverables", "list[str]", "净差额"),
            ({"objective": "核对样例", "acceptance": "A1"},
             "acceptance", "list[str]", "A1"),
            ({"objective": "核对样例", "inputs": ["a1-marker"]},
             "inputs", FIELDS_EXPECTED, "a1-marker"),
            ({"objective": "   ", "constraints": ["只读"]},
             "objective", "nonempty string", "只读"),
        ]
        for spec, field, expected, marker in cases:
            with self.subTest(field=field):
                w = self.fresh()
                raw = json.dumps(spec, ensure_ascii=False)
                rc, out, err = self.run_env(
                    w, ["ask", "w1:p2", raw, "--json"], "w1:p1")
                self._assert_invalid_task(rc, out, err, field, expected)
                self.assertNotIn(marker, out + err)
                self.assertEqual(w.prompt_calls(), [])
                self.assertEqual(self._task_files(self.case.state), [])

    def test_plain_ask_objective_json_valid_full_spec_local_routes_task_card(self):
        for target in ("w1:p2", "w1:p3"):
            with self.subTest(target=target):
                w = self.fresh()
                spec = _copy_spec()
                raw = json.dumps(spec, ensure_ascii=False)
                rc, out, err = self.run_env(
                    w, ["ask", target, raw, "--json"], "w1:p1")
                self.assertEqual(rc, 0, (out, err))
                data = self._json_one(out, err)
                card, body = _parse_card_block(self._last_prompt(w, target))
                self._assert_task_card(card, spec)
                self.assertEqual(card.get("task_id"), data.get("shortid"))
                self.assertEqual(card.get("card_id"), data.get("card_id"))
                self.assertIn(spec["constraints"][0], body)
                recs = self.case.controlled_records()
                self.assertEqual(len(recs), 1, recs)
                self.assertEqual(recs[0].get("card_type"), "task")
                for key in ("task_version", "purpose", "task_spec",
                            "root_card_id", "round"):
                    self.assertNotIn(key, recs[0])

    def test_task_flag_full_five_fields_roundtrip_prompt_and_ledger_metadata(self):
        w = self.fresh()
        spec = _copy_spec()
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", raw, "--task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        prompt = self._last_prompt(w, "w1:p2")
        card, body = _parse_card_block(prompt)
        self._assert_task_card(card, spec)
        self.assertIn("constraints:", body)
        self.assertIn(spec["constraints"][0], body)
        self.assertIn(spec["constraints"][1], body)
        self.assertIn("done " + str(data.get("shortid")), prompt)
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        rec = recs[0]
        self.assertEqual(rec.get("card_type"), "task")
        self.assertEqual(rec.get("card_id"), data.get("card_id"))
        self._assert_explicit_metadata(rec, spec, data.get("card_id"))
        self.assertNotIn(rec.get("token"), prompt)

    def test_task_flag_local_high_low_and_high_high_task_card_metadata(self):
        for target in ("w1:p2", "w1:p3"):
            with self.subTest(target=target):
                w = self.fresh()
                spec = _copy_spec()
                raw = json.dumps(spec, ensure_ascii=False)
                rc, out, err = self.run_env(
                    w, ["ask", target, raw, "--task", "--json"], "w1:p1")
                self.assertEqual(rc, 0, (out, err))
                data = self._json_one(out, err)
                card, body = _parse_card_block(self._last_prompt(w, target))
                self._assert_task_card(card, spec)
                self.assertEqual(card.get("task_id"), data.get("shortid"))
                self.assertEqual(card.get("card_id"), data.get("card_id"))
                self.assertIn(spec["constraints"][0], body)
                recs = self.case.controlled_records()
                self.assertEqual(len(recs), 1, recs)
                rec = recs[0]
                self.assertEqual(rec.get("card_type"), "task")
                self._assert_explicit_metadata(rec, spec, data.get("card_id"))

    def test_task_flag_tricky_strings_roundtrip_exact_in_card(self):
        w = self.fresh()
        tricky = ["123", "null", "true", "hello # comment",
                  "  padded  ", 'quote " slash \\ line\nbreak']
        spec = {
            "objective": tricky[0],
            "deliverables": tricky,
            "acceptance": [tricky[4]],
            "scope": tricky[5],
            "constraints": tricky,
        }
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self.run_env(
            w, ["ask", "w1:p2", raw, "--task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        card, _body = _parse_card_block(self._last_prompt(w, "w1:p2"))
        self._assert_task_card(card, spec)

    def test_task_flag_missing_objective_and_incompatible_flags_exit2_single_json(self):
        raw = json.dumps(_copy_spec(), ensure_ascii=False)
        cases = [
            ("missing-objective",
             ["ask", "w1:p2", '{"constraints":["只读"]}', "--task", "--json"],
             "objective", "nonempty string"),
            ("feedback",
             ["ask", "w1:p2", raw, "--task", "--feedback",
              "res-123456789012", "--json"],
             "--feedback", INCOMPAT_EXPECTED),
            ("card",
             ["ask", "w1:p2", raw, "--task", "--card", "task", "--json"],
             "--card", INCOMPAT_EXPECTED),
            ("card-fields",
             ["ask", "w1:p2", raw, "--task", "-f", "objective=x", "--json"],
             "-f", INCOMPAT_EXPECTED),
            ("as-human",
             ["ask", "w1:p2", raw, "--task", "--as-human", "--json"],
             "--as-human", INCOMPAT_EXPECTED),
            ("classification",
             ["ask", "w1:p2", raw, "--task", "--classification",
              "sensitive", "--json"],
             "--classification", INCOMPAT_EXPECTED),
            ("intent",
             ["ask", "w1:p2", raw, "--task", "--intent",
              "inspect_failure", "--json"],
             "--intent", INCOMPAT_EXPECTED),
            ("mode",
             ["ask", "w1:p2", raw, "--task", "--mode", "file", "--json"],
             "--mode", INCOMPAT_EXPECTED),
        ]
        for label, argv, field, expected in cases:
            with self.subTest(case=label):
                w = self.fresh()
                rc, out, err = self.run_env(w, argv, "w1:p1")
                self._assert_invalid_task(rc, out, err, field, expected)
                self.assertNotIn("只读", out + err)
                self.assertEqual(w.prompt_calls(), [])
                self.assertEqual(self._task_files(self.case.state), [])

    def test_task_flag_stdin_valid_and_size_bound_rejected(self):
        w = self.fresh()
        spec = _copy_spec()
        payload = json.dumps(spec, ensure_ascii=False)
        with mock.patch.object(hao.sys, "stdin", io.StringIO(payload)):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", "--task", "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        card, _body = _parse_card_block(self._last_prompt(w, "w1:p2"))
        self._assert_task_card(card, spec)
        self.assertEqual(card.get("card_id"), data.get("card_id"))
        self.assertEqual(card.get("task_id"), data.get("shortid"))

        w2 = self.fresh()
        big = json.dumps({"objective": "x" * 17000})
        with mock.patch.object(hao.sys, "stdin", io.StringIO(big)):
            rc2, out2, err2 = self.run_env(
                w2, ["ask", "w1:p2", "--task", "--json"], "w1:p1")
        self._assert_invalid_task(
            rc2, out2, err2, "<json>", "JSON object up to 16384 bytes")
        self.assertEqual(w2.prompt_calls(), [])
        self.assertEqual(self._task_files(self.case.state), [])

    def test_task_flag_tty_stdin_rejected_without_reading(self):
        w = self.fresh()
        outer = self

        class SpyStdin:
            def __init__(self):
                self.read_called = False

            def isatty(self):
                return True

            def read(self, *args, **kwargs):
                self.read_called = True
                outer.fail("stdin.read must not run for TTY input")

        spy = SpyStdin()
        with mock.patch.object(hao.sys, "stdin", spy):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", "--task", "--json"], "w1:p1")
        self._assert_invalid_task(
            rc, out, err, "<stdin>", "non-TTY JSON input")
        self.assertFalse(spy.read_called)
        self.assertEqual(w.prompt_calls(), [])
        self.assertEqual(self._task_files(self.case.state), [])

    def test_task_flag_strict_json_duplicate_keys_nan_and_nonobject_rejected(self):
        cases = [
            ("duplicate",
             '{"objective":"a","objective":"b"}',
             "valid JSON object without duplicate keys"),
            ("nan", '{"objective": NaN}',
             "valid JSON object without duplicate keys"),
            ("infinity", '{"objective": Infinity}',
             "valid JSON object without duplicate keys"),
            ("non-object", '["a"]', "JSON object"),
            ("trailing", '{"objective":"a"}{"objective":"b"}',
             "valid JSON object without duplicate keys"),
        ]
        w = self.fresh()
        for label, raw, expected in cases:
            with self.subTest(case=label):
                rc, out, err = self.run_env(
                    w, ["ask", "w1:p2", raw, "--task", "--json"], "w1:p1")
                self._assert_invalid_task(rc, out, err, "<json>", expected)
                self.assertEqual(w.prompt_calls(), [])
                self.assertEqual(self._task_files(self.case.state), [])

    def test_task_flag_rejects_type_card_id_and_malicious_unknown_fields(self):
        marker_key = "BAD KEY!" + "MARKER"
        cases = [
            ('{"objective":"核对","type":"task"}', "type",
             FIELDS_EXPECTED, None),
            ('{"objective":"核对","card_id":"card-abcdef123456"}', "card_id",
             FIELDS_EXPECTED, "card-abcdef123456"),
            ('{"objective":"核对","inputs":["a1"]}', "inputs",
             FIELDS_EXPECTED, "a1"),
            (json.dumps({"objective": "核对", marker_key: "hidden"}),
             "<unknown>", FIELDS_EXPECTED, marker_key),
        ]
        w = self.fresh()
        for raw, field, expected, secret_marker in cases:
            with self.subTest(field=field):
                rc, out, err = self.run_env(
                    w, ["ask", "w1:p2", raw, "--task", "--json"], "w1:p1")
                self._assert_invalid_task(rc, out, err, field, expected)
                if secret_marker:
                    self.assertNotIn(secret_marker, out + err)
                self.assertEqual(w.prompt_calls(), [])
                self.assertEqual(self._task_files(self.case.state), [])


class TestTaskInputGuardsAndSecrets(_IssueBase):
    def test_cmd_ask_direct_task_validation_before_herdr(self):
        w = self.fresh()
        calls = []

        def fake(args, machine=None):
            calls.append((machine, tuple(args)))
            return w.fake(args, machine)

        saved = (hao._ERROR_DETAIL, hao._POLICY_ERROR, hao._JSON_OUTPUT,
                 hao._JSON_HANDLED)
        try:
            for text, kwargs, field in (
                    ('{"objective":"x","constraints":"bad"}',
                     {"task": True}, "constraints"),
                    ("ignored",
                     {"task": True,
                      "task_spec": {"objective": "x", "inputs": ["a"]}},
                     "inputs")):
                calls[:] = []
                out, err = io.StringIO(), io.StringIO()
                hao._ERROR_DETAIL = None
                hao._POLICY_ERROR = None
                hao._JSON_OUTPUT = False
                hao._JSON_HANDLED = False
                with mock.patch.object(hao, "run_herdr", side_effect=fake), \
                        contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    try:
                        rc = hao.cmd_ask("w1:p2", text, False, **kwargs)
                    except TypeError as exc:
                        self.fail(f"cmd_ask rejected task keyword: {exc}")
                self.assertEqual(rc, 2, (out.getvalue(), err.getvalue()))
                payload = self._json_one(out.getvalue(), err.getvalue())
                self.assertEqual(payload.get("error"), "invalid_task")
                self.assertEqual(payload.get("field"), field)
                self.assertTrue(payload.get("expected"))
                self.assertEqual(calls, [])
                self.assertEqual(self._task_files(self.case.state), [])
        finally:
            (hao._ERROR_DETAIL, hao._POLICY_ERROR, hao._JSON_OUTPUT,
             hao._JSON_HANDLED) = saved

    def test_task_flag_root_secret_raw_scan_policy_11_no_raw_echo(self):
        w = self.fresh()
        b = hao._boundary()
        marker = _marker("TC40_ROOT")
        raw = json.dumps({"objective": "public " + marker,
                          "constraints": ["ok"]}, ensure_ascii=False)
        with mock.patch.object(b, "scan_root_secrets",
                               side_effect=lambda s: marker in (s or "")):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", raw, "--task", "--json"], "w1:p1")
        self.assertEqual(rc, 11, (out, err))
        payload = self._json_one(out, err)
        self.assertEqual(payload.get("error_code"), "E_SECRET_REF_ONLY",
                         payload)
        self.assertNotIn(marker, out + err)
        self.assertEqual(w.prompt_calls(), [])
        self.assertEqual(self._task_files(self.case.state), [])

    def test_task_flag_cross_tier_egress_payload_scan_blocks_all_fields(self):
        w = self.fresh()
        b = hao._boundary()
        marker = _marker("TC40_EGRESS")
        raw = json.dumps({"objective": "public task",
                          "constraints": ["ok", marker]},
                         ensure_ascii=False)

        def fake_final(s, deny, **kw):
            if marker in (s or ""):
                raise b.PolicyError("E_SECRET_REF_ONLY", None, "payload_scan")
            return True

        with mock.patch.object(b, "check_final_egress_payload",
                               side_effect=fake_final):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", raw, "--task", "--json"], "w1:p1")
        self.assertEqual(rc, 11, (out, err))
        payload = self._json_one(out, err)
        self.assertEqual(payload.get("error_code"), "E_SECRET_REF_ONLY",
                         payload)
        self.assertNotIn(marker, out + err)
        self.assertEqual(w.prompt_calls(), [])
        self.assertEqual(self._task_files(self.case.state), [])

    def test_plain_objective_json_secret_scan_preserves_policy_11(self):
        w = self.fresh()
        b = hao._boundary()
        marker = "秘密标记词"
        raw = json.dumps({"objective": "普通公开目标",
                          "constraints": [marker]}, ensure_ascii=True)
        self.assertNotIn(marker, raw)

        def fake_final(s, deny, **kw):
            if marker in (s or ""):
                raise b.PolicyError("E_SECRET_REF_ONLY", None, "payload_scan")
            return True

        with mock.patch.object(b, "check_final_egress_payload",
                               side_effect=fake_final):
            rc, out, err = self.run_env(
                w, ["ask", "w1:p2", raw, "--json"], "w1:p1")
        self.assertEqual(rc, 11, (out, err))
        payload = self._json_one(out, err)
        self.assertEqual(payload.get("error_code"), "E_SECRET_REF_ONLY",
                         payload)
        self.assertNotIn(marker, out + err)
        self.assertEqual(w.prompt_calls(), [])
        self.assertEqual(self._task_files(self.case.state), [])

    def test_high_high_ordinary_natural_language_stays_question(self):
        w = self.fresh()
        text = "请帮忙看下这个问题"
        rc, out, err = self.run_env(
            w, ["ask", "w1:p3", text, "--json"], "w1:p1")
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        card, _body = _parse_card_block(self._last_prompt(w, "w1:p3"))
        self.assertEqual(card.get("type"), "question", card)
        self.assertEqual(card.get("question"), text)
        self.assertNotIn("objective", card)
        self.assertEqual(card.get("card_id"), data.get("card_id"))
        recs = self.case.controlled_records()
        self.assertEqual(len(recs), 1, recs)
        self.assertEqual(recs[0].get("card_type"), "question")

    def test_task_flag_disallowed_low_upward_and_low_low_routes_policy_11(self):
        raw = json.dumps(_copy_spec(), ensure_ascii=False)
        cases = [
            ("low-to-high", "w1:p1"),
            ("low-to-low", "w1:p5"),
        ]
        for label, target in cases:
            with self.subTest(case=label):
                w = self.fresh()
                rc, out, err = self.run_env(
                    w, ["ask", target, raw, "--task", "--json"], "w1:p2")
                self.assertEqual(rc, 11, (out, err))
                payload = self._json_one(out, err)
                self.assertEqual(payload.get("error_code"), "E_ROUTE_DENIED",
                                 payload)
                self.assertEqual(w.prompt_calls(), [])
                self.assertEqual(self._task_files(self.case.state), [])

    def test_help_budget_task_flag_and_readme_guards(self):
        parser = hao.build_parser()
        top = parser.format_help()
        self.assertLessEqual(len(top.splitlines()), 40, top)
        ask_sp = next(
            sp for sa in parser._actions
            if isinstance(sa, argparse._SubParsersAction)
            for key, sp in sa.choices.items() if key == "ask")
        ask_help = ask_sp.format_help()
        self.assertLessEqual(len(ask_help.splitlines()), 40, ask_help)
        self.assertIn("--task", ask_help)
        self.assertIn("--feedback", ask_help)
        readme = open(
            os.path.join(os.path.dirname(hao.__file__), "..", "README.md"),
            encoding="utf-8").read()
        self.assertIn("--task", readme)
        self.assertIn("--feedback", readme)

    def test_taskcard_parse_validation_immutability_and_card_dict_order(self):
        try:
            tc = hao._load_module("hao_taskcard", "taskcard.py")
        except Exception as exc:
            self.fail(f"taskcard module missing: {exc!r}")
        self.assertEqual(tc.TASK_FIELDS,
                         ("objective", "deliverables", "acceptance",
                          "scope", "constraints"))
        self.assertEqual(tc.MAX_INPUT_BYTES, 16384)
        self.assertEqual(tc.MAX_LIST_ITEMS, 32)
        self.assertEqual(tc.MAX_ITEM_CHARS, 4000)
        spec = tc.parse_task_spec(_copy_spec())
        out = spec.as_dict()
        self.assertEqual(out, PAYMENT_SPEC)
        out["deliverables"].append("mutated")
        self.assertEqual(spec.as_dict(), PAYMENT_SPEC)
        with self.assertRaises(AttributeError):
            spec.objective = "mutated"
        with self.assertRaises(AttributeError):
            spec.extra = 1
        empty = tc.parse_task_spec(
            {"objective": "核对", "deliverables": [],
             "constraints": []}).as_dict()
        self.assertEqual(empty, {"objective": "核对"})
        for bad, field, expected in (
                ({"objective": "核对", "constraints": "只读"},
                 "constraints", "list[str]"),
                ({"objective": "核对", "inputs": ["a"]},
                 "inputs", FIELDS_EXPECTED),
                ({"objective": "核对", "BAD KEY!": "x"},
                 "<unknown>", FIELDS_EXPECTED),
                ({"objective": "核对", "type": "task"},
                 "type", FIELDS_EXPECTED),
                ({"constraints": ["只读"]}, "objective", "nonempty string"),
                ({"objective": "   "}, "objective", "nonempty string"),
                (["a"], "<json>", "JSON object"),
                ({"objective": "x" * 4001}, "objective", "nonempty string"),
                ({"objective": "x", "constraints": [""]},
                 "constraints", "list[str]"),
                ({"objective": "x", "constraints": ["y"] * 33},
                 "constraints", "list[str]"),
                ({"objective": "x", "constraints": ["a\x00b"]},
                 "constraints", "list[str]")):
            with self.subTest(field=field, expected=expected):
                with self.assertRaises(tc.TaskSpecError) as cm:
                    tc.parse_task_spec(bad)
                self.assertEqual(cm.exception.field, field)
                self.assertEqual(cm.exception.expected, expected)
                self.assertEqual(str(cm.exception), "invalid task field")
        legacy = tc.parse_task_spec(
            {"type": "result", "objective": "核对"}, allow_legacy_type=True)
        self.assertEqual(legacy.as_dict(), {"objective": "核对"})
        card = tc.make_task_card_dict(
            spec.as_dict(), "card-abc", "abcdef123456", "birch", "alder",
            created_at="2026-12-26T00:00:00Z")
        self.assertEqual(
            list(card.keys()),
            ["type", "card_id", "created_at", "from", "to", "task_id",
             "objective", "deliverables", "acceptance", "constraints",
             "scope"])
        self.assertEqual(card["type"], "task")
        self.assertEqual(card["card_id"], "card-abc")
        self.assertEqual(card["created_at"], "2026-12-26T00:00:00Z")
        self.assertEqual(card["from"], "birch")
        self.assertEqual(card["to"], "alder")
        self.assertEqual(card["task_id"], "abcdef123456")
        self.assertNotIn("token", card)
        self.assertNotIn("receipt_ref", card)
        card2 = tc.make_task_card_dict(
            {"objective": "核对", "deliverables": []},
            "card-x", "abcdef654321", "a", "b")
        self.assertIn("created_at", card2)
        self.assertNotIn("deliverables", card2)

    def test_taskcard_strict_json_loads_bounds_and_pure_stdlib_imports(self):
        try:
            tc = hao._load_module("hao_taskcard", "taskcard.py")
        except Exception as exc:
            self.fail(f"taskcard module missing: {exc!r}")
        source = inspect.getsource(tc)
        tree = ast.parse(source)
        imports = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                imports.add((node.module or "").split(".")[0])
        self.assertTrue(imports.issubset({"json", "re", "time"}), imports)
        self.assertNotIn("hao", imports)
        self.assertNotIn("ledger", imports)
        self.assertEqual(tc.strict_json_loads(b'{"objective":"ok"}'),
                         {"objective": "ok"})
        self.assertEqual(tc.strict_json_loads('{"objective":"核对"}'),
                         {"objective": "核对"})
        cases = [
            ('{"objective":"a","objective":"b"}', "<json>",
             "valid JSON object without duplicate keys"),
            ('{"objective": NaN}', "<json>",
             "valid JSON object without duplicate keys"),
            ('{"objective": -Infinity}', "<json>",
             "valid JSON object without duplicate keys"),
            ('["a"]', "<json>", "JSON object"),
            ("", "<json>",
             "valid JSON object without duplicate keys"),
        ]
        for raw, field, expected in cases:
            with self.subTest(raw=raw[:24]):
                with self.assertRaises(tc.TaskSpecError) as cm:
                    tc.strict_json_loads(raw)
                self.assertEqual(cm.exception.field, field)
                self.assertEqual(cm.exception.expected, expected)
        with self.assertRaises(tc.TaskSpecError) as cm:
            tc.strict_json_loads(b"\xff\xfe")
        self.assertEqual(cm.exception.field, "<json>")
        self.assertEqual(cm.exception.expected, "valid UTF-8 JSON object")
        big = json.dumps({"objective": "x" * 17000})
        self.assertGreater(len(big.encode("utf-8")), tc.MAX_INPUT_BYTES)
        with self.assertRaises(tc.TaskSpecError) as cm:
            tc.strict_json_loads(big)
        self.assertEqual(cm.exception.field, "<json>")
        self.assertEqual(cm.exception.expected,
                         "JSON object up to 16384 bytes")


class TestCrossMachineTaskInput(unittest.TestCase):
    def setUp(self):
        from test_pull_lifecycle import PullCase
        self.h = PullCase("runTest")
        self.h.setUp()

    def tearDown(self):
        try:
            self.h.tearDown()
        finally:
            hao_r = RP.hao
            hao_r._ERROR_DETAIL = None
            hao_r._POLICY_ERROR = None
            hao_r._JSON_OUTPUT = False
            hao_r._JSON_HANDLED = False
            hao_r._LEDGER_WARNED = False
            hao_r._WAIT_DIAG = None
            hao_r._WAIT_MISSING_DONE = False

    def _ask_o(self, text, extra=(), extra_env=None):
        argv = ["ask", RP.R_PANE, text, "--machine", RP.M, *extra, "--json"]
        try:
            return self.h.run_side("o", argv, extra_env)
        except Exception as exc:
            self.fail(f"o side raised {exc!r} for {argv!r}")

    def _json_one(self, out, err=""):
        try:
            data = json.loads((out or "").strip())
        except Exception as exc:
            self.fail(f"expected one JSON object: out={out!r} err={err!r} "
                      f"({exc})")
        if not isinstance(data, dict):
            self.fail(f"expected JSON object, got {type(data).__name__}")
        return data

    def _o_prompts(self):
        if not os.path.exists(self.h.o_log):
            return []
        out = []
        with open(self.h.o_log, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    try:
                        out.append(json.loads(line))
                    except Exception as exc:
                        self.fail(f"bad prompt log line: {exc}")
        return out

    def _o_record(self, sid):
        try:
            return self.h.o_record(sid)
        except Exception as exc:
            self.fail(f"O record missing for {sid}: {exc!r}")

    def test_cross_machine_plain_five_field_json_card_type_task(self):
        spec = _copy_spec()
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self._ask_o(raw)
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        prompts = self._o_prompts()
        self.assertEqual(len(prompts), 1, prompts)
        card, body = _parse_card_block(prompts[0].get("prompt", ""))
        self.assertEqual(card.get("type"), "task", card)
        for key, value in spec.items():
            self.assertEqual(card.get(key), value, (key, card))
        self.assertEqual(card.get("task_id"), data.get("shortid"))
        self.assertEqual(card.get("card_id"), data.get("card_id"))
        self.assertIn(spec["constraints"][0], body)
        rec = self._o_record(data["shortid"])
        self.assertEqual(rec.get("card_type"), "task")
        for key in ("task_version", "purpose", "task_spec",
                    "root_card_id", "round"):
            self.assertNotIn(key, rec)

    def test_cross_machine_task_flag_five_fields_and_metadata(self):
        spec = _copy_spec()
        raw = json.dumps(spec, ensure_ascii=False)
        rc, out, err = self._ask_o(raw, extra=("--task",))
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        prompts = self._o_prompts()
        self.assertEqual(len(prompts), 1, prompts)
        card, body = _parse_card_block(prompts[0].get("prompt", ""))
        self.assertEqual(card.get("type"), "task", card)
        for key, value in spec.items():
            self.assertEqual(card.get(key), value, (key, card))
        self.assertEqual(card.get("task_id"), data.get("shortid"))
        self.assertEqual(card.get("card_id"), data.get("card_id"))
        self.assertIn(spec["constraints"][0], body)
        rec = self._o_record(data["shortid"])
        self.assertEqual(rec.get("card_type"), "task")
        self.assertEqual(rec.get("task_version"), 2)
        self.assertEqual(rec.get("purpose"), "assignment")
        self.assertEqual(rec.get("task_spec"), spec)
        self.assertEqual(rec.get("root_card_id"), data.get("card_id"))
        self.assertEqual(rec.get("round"), 1)


if __name__ == "__main__":
    unittest.main()
