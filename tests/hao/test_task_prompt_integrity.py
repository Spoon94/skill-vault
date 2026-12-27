"""Regression guards for controlled card prompt integrity (PR #51 round-2 P1).

Verifies that quoting delivery instructions (such as "Submit a nonblank
conclusion of at most 4000 characters.") or similar prompt text inside any
task-card field or rework reason never truncates the rendered card block or
trailing delivery command across local ordinary, local --protect-result,
and simulated cross-machine v2 pull routes (stub-verified only).
"""
import copy
import io
import json
from pathlib import Path
import unittest

import test_remote_peer as RP
import test_task_pull as pull
import test_task_review as TR

DELIVERY_PHRASE = "Submit a nonblank conclusion of at most 4000 characters."
SIMILAR_PHRASES = (
    "Submit a nonblank conclusion",
    "Keep the result private. Use a private file with mode 0600.",
    "Prepare only a sanitized result approved for sharing.",
    "Run the following command exactly once.",
    "Keep the conclusion within 40 lines.",
)

BASE_SPEC = {
    "objective": "Translate synthetic prompt documentation lines",
    "deliverables": ["Translated summary table", "Term consistency checklist"],
    "acceptance": [
        "Every quoted source phrase is preserved verbatim",
        "No publishing or external side effects occur",
    ],
    "scope": "Synthetic translation batch v1; source text provided in card",
    "constraints": [
        "Read-only draft; do not publish",
        "Keep exact English quoted strings untouched",
    ],
}


def _spec_with_phrase(field_name, phrase=DELIVERY_PHRASE):
    spec = copy.deepcopy(BASE_SPEC)
    if field_name == "all":
        spec["objective"] = f"Translate: {phrase}"
        spec["deliverables"] = [f"Echo check: {phrase}", "Glossary notes"]
        spec["acceptance"] = [
            f"Matches verbatim: {phrase}",
            "Do not publish constraint respected",
        ]
        spec["scope"] = f"Synthetic source excerpt: {phrase}"
        spec["constraints"] = [
            f"Preserve literal quote: {phrase}",
            "Read-only draft; do not publish",
        ]
    elif field_name in ("objective", "scope"):
        spec[field_name] = f"Source line: {phrase} (synthetic)"
    else:
        spec[field_name] = [f"Check literal: {phrase}", *spec[field_name]]
    return spec


def _assert_complete_delivered_prompt(testcase, prompt, sid, spec, *,
                                      delivery_mode, expected_changes=None):
    testcase.assertIn(TR.CARD_START, prompt, prompt)
    testcase.assertIn(TR.CARD_END, prompt, prompt)
    start_idx = prompt.index(TR.CARD_START)
    end_idx = prompt.index(TR.CARD_END)
    testcase.assertLess(start_idx, end_idx, prompt)

    card, _raw_body = TR._parse_card_block(prompt)
    testcase.assertEqual(card.get("type"), "task", card)
    testcase.assertEqual(card.get("task_id"), sid, card)
    for key in ("objective", "deliverables", "acceptance",
                "scope", "constraints"):
        testcase.assertEqual(card.get(key), spec.get(key), (key, card))

    if expected_changes is not None:
        changes = card.get("changes")
        testcase.assertIsInstance(changes, list, card)
        joined = "\n".join(changes)
        for item in expected_changes:
            testcase.assertIn(item, joined, (item, changes))

    trailer = prompt[end_idx + len(TR.CARD_END):]
    if delivery_mode == "ordinary":
        testcase.assertIn("Submit a nonblank conclusion", trailer)
        testcase.assertIn(f"done {sid} --summary=", trailer)
    elif delivery_mode == "local_private":
        testcase.assertIn("Keep the result private.", trailer)
        testcase.assertIn(f"done {sid} --summary-stdin", trailer)
        testcase.assertIn('< "$PRIVATE_SUMMARY_FILE"', trailer)
        testcase.assertNotIn("--share-result", trailer)
        testcase.assertNotIn("--summary=", trailer)
    elif delivery_mode == "remote_pull":
        testcase.assertIn(
            "Prepare only a sanitized result approved for sharing.", trailer)
        testcase.assertIn(
            f"done {sid} --summary-stdin --share-result", trailer)
        testcase.assertIn('< "$PRIVATE_SUMMARY_FILE"', trailer)
        testcase.assertNotIn("--summary=", trailer)
    else:
        testcase.fail(f"unknown delivery_mode: {delivery_mode}")
    return card


class TestLocalPromptIntegrity(TR._IssueBase):
    def _ask_private(self, world, spec, target="w1:p3"):
        rc, out, err = self.run_env(
            world,
            ["ask", target, json.dumps(spec, ensure_ascii=False),
             "--task", "--protect-result", "--json"],
            "w1:p1",
        )
        self.assertEqual(rc, 0, (out, err))
        return self._json_one(out, err)

    def _done_private(self, world, sid, text, target="w1:p3"):
        rc, out, err = self.run_env(
            world,
            ["done", sid, "--summary-stdin", "--json"],
            target,
            stdin=io.StringIO(text),
        )
        self.assertEqual(rc, 0, (out, err))
        return self._json_one(out, err)

    def test_local_ordinary_control_keeps_complete_card_with_delivery_phrase(self):
        for target in ("w1:p2", "w1:p3"):
            with self.subTest(target=target):
                world = self.fresh()
                spec = _spec_with_phrase("all")
                asked = self._ask_task(world, spec, target=target)
                sid = asked["shortid"]
                prompt = self._last_prompt(world, target)
                _assert_complete_delivered_prompt(
                    self, prompt, sid, spec, delivery_mode="ordinary")

    def test_local_protect_result_every_field_keeps_complete_card(self):
        for field_name in ("objective", "deliverables", "acceptance",
                           "scope", "constraints", "all"):
            with self.subTest(field=field_name):
                world = self.fresh()
                spec = _spec_with_phrase(field_name)
                asked = self._ask_private(world, spec)
                sid = asked["shortid"]
                prompt = self._last_prompt(world, "w1:p3")
                _assert_complete_delivered_prompt(
                    self, prompt, sid, spec, delivery_mode="local_private")

    def test_local_protect_result_similar_phrases_not_truncated(self):
        for phrase in SIMILAR_PHRASES:
            with self.subTest(phrase=phrase):
                world = self.fresh()
                spec = _spec_with_phrase("all", phrase=phrase)
                asked = self._ask_private(world, spec)
                sid = asked["shortid"]
                prompt = self._last_prompt(world, "w1:p3")
                _assert_complete_delivered_prompt(
                    self, prompt, sid, spec, delivery_mode="local_private")

    def test_local_protect_result_rework_reason_with_delivery_phrase(self):
        world = self.fresh()
        spec = copy.deepcopy(BASE_SPEC)
        a1 = self._ask_private(world, spec)
        s1 = a1["shortid"]
        _assert_complete_delivered_prompt(
            self, self._last_prompt(world, "w1:p3"), s1, spec,
            delivery_mode="local_private")
        self._done_private(world, s1, "Round 1 synthetic translation draft")
        rc_w1, out_w1, err_w1 = self.run_env(
            world, ["wait", "w1:p3", s1, "--json"], "w1:p1")
        self.assertEqual(rc_w1, 0, (out_w1, err_w1))

        rework_note = f"Keep literal string: {DELIVERY_PHRASE}"
        rework_reason = (
            f"Restore exact quote '{DELIVERY_PHRASE}' without truncation "
            "and keep do-not-publish constraint."
        )
        rw_in = {
            "checks": [
                {"id": "A1", "state": "failed", "note": rework_note},
                {"id": "A2", "state": "verified", "evidence_ref": "check-a2"},
            ],
            "reason": rework_reason,
        }
        rc_rw, out_rw, err_rw = self._review(
            world, s1, "rework", "w1:p1",
            stdin_text=json.dumps(rw_in, ensure_ascii=False))
        self.assertEqual(rc_rw, 0, (out_rw, err_rw))
        s2 = self._json_one(out_rw, err_rw)["new_shortid"]
        prompt2 = self._last_prompt(world, "w1:p3")
        _assert_complete_delivered_prompt(
            self, prompt2, s2, spec,
            delivery_mode="local_private",
            expected_changes=("A1", rework_note, rework_reason))


class TestCrossMachineV2PromptIntegrity(unittest.TestCase):
    """Simulated cross-machine v2 pull prompt integrity (stub-verified only)."""

    def _fresh_pull(self):
        fixture = RP.RemotePeerCase("runTest")
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        pull.configure(fixture)
        return fixture

    def _call(self, fixture, side, args, data=b"", expected=0):
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        proc = pull.invoke(fixture, side, [*args, "--json"], data)
        self.assertEqual(proc.returncode, expected,
                         (args, proc.stdout, proc.stderr))
        return json.loads(proc.stdout) if proc.stdout else {}

    def _delivered_prompts(self, fixture):
        text = Path(fixture.o_log).read_text(encoding="utf-8")
        return [json.loads(line)["prompt"] for line in text.splitlines()
                if line.strip()]

    def test_cross_machine_v2_every_field_keeps_complete_card(self):
        for field_name in ("objective", "deliverables", "acceptance",
                           "scope", "constraints", "all"):
            with self.subTest(field=field_name):
                f = self._fresh_pull()
                spec = _spec_with_phrase(field_name)
                task = self._call(
                    f, "o",
                    ["ask", RP.R_PANE, "--task", "--machine", RP.M],
                    spec,
                )
                sid = task["shortid"]
                prompts = self._delivered_prompts(f)
                self.assertEqual(len(prompts), 1)
                _assert_complete_delivered_prompt(
                    self, prompts[-1], sid, spec, delivery_mode="remote_pull")

    def test_cross_machine_v2_similar_phrases_and_plain_json_objective(self):
        for idx, phrase in enumerate(SIMILAR_PHRASES):
            with self.subTest(phrase=phrase):
                f = self._fresh_pull()
                spec = _spec_with_phrase("all", phrase=phrase)
                if idx == 0:
                    # Plain JSON containing objective (no --task) also routes to v2 pull.
                    task = self._call(
                        f, "o",
                        ["ask", RP.R_PANE, json.dumps(spec, ensure_ascii=False),
                         "--machine", RP.M],
                    )
                else:
                    task = self._call(
                        f, "o",
                        ["ask", RP.R_PANE, "--task", "--machine", RP.M],
                        spec,
                    )
                sid = task["shortid"]
                prompts = self._delivered_prompts(f)
                self.assertEqual(len(prompts), 1)
                _assert_complete_delivered_prompt(
                    self, prompts[-1], sid, spec, delivery_mode="remote_pull")

    def test_cross_machine_v2_rework_reason_with_delivery_phrase(self):
        f = self._fresh_pull()
        spec = copy.deepcopy(BASE_SPEC)
        t1 = self._call(
            f, "o", ["ask", RP.R_PANE, "--task", "--machine", RP.M], spec)
        s1 = t1["shortid"]
        _assert_complete_delivered_prompt(
            self, self._delivered_prompts(f)[-1], s1, spec,
            delivery_mode="remote_pull")

        self._call(
            f, "r",
            ["done", s1, "--summary-stdin", "--share-result"],
            b"Round 1 sanitized translation draft",
        )
        self._call(
            f, "o",
            ["wait", RP.R_PANE, s1, "--machine", RP.M, "--timeout", "5"],
        )

        rework_note = f"Restore literal phrase: {DELIVERY_PHRASE}"
        rework_reason = (
            f"Include verbatim '{DELIVERY_PHRASE}' in translation "
            "and keep do-not-publish constraint."
        )
        rw = self._call(
            f, "o",
            ["review", s1, "rework"],
            {
                "checks": [
                    {"id": "A1", "state": "failed", "note": rework_note},
                    {"id": "A2", "state": "verified", "evidence_ref": "a2-ok"},
                ],
                "reason": rework_reason,
            },
        )
        s2 = rw["new_shortid"]
        prompts = self._delivered_prompts(f)
        self.assertEqual(len(prompts), 2)
        _assert_complete_delivered_prompt(
            self, prompts[-1], s2, spec,
            delivery_mode="remote_pull",
            expected_changes=("A1", rework_note, rework_reason))


if __name__ == "__main__":
    unittest.main()
