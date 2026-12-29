"""PR5-F fixed 45-row negation/constraint parser acceptance matrix."""
import itertools
import json
import os
import re
import sys
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "..", "hao")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
import names  # noqa: E402

_loader = SourceFileLoader("hao_neg_parser", os.path.join(SKILL, "scripts", "hao"))
hao = types.ModuleType("hao_neg_parser")
_loader.exec_module(hao)

LONG_TARGET = "撰写文案" + "\u7532" * 3996
ROWS = [
    ('A', '撰写文案不能发布也不能改配置也不要延期', '撰写文案', ['不能发布', '也不能改配置', '也不要延期']),
    ('B', '复盘服务不可用的原因也不要改配置也不要删日志', '复盘服务不可用的原因', ['也不要改配置', '也不要删日志']),
    ('C', '撰写文案不能发布也不要做故障处置但需要复盘', '撰写文案但需要复盘', ['不能发布', '也不要做故障处置']),
    ('D', '撰写文案务必不要发布也不要延期', '撰写文案', ['务必不要发布', '也不要延期']),
    ('01', '撰写文案不能发布也不要做故障处置', '撰写文案', ['不能发布', '也不要做故障处置']),
    ('02', '撰写文案，不能发布，也不要做故障处置', '撰写文案', ['不能发布', '也不要做故障处置']),
    ('03', '撰写文案，请不要发布，也不要做故障处置', '撰写文案', ['请不要发布', '也不要做故障处置']),
    ('04', '撰写文案不能提及服务不可用也不要发布', '撰写文案', ['不能提及服务不可用', '也不要发布']),
    ('05', '复盘服务不可用的原因也不要改配置', '复盘服务不可用的原因', ['也不要改配置']),
    ('06', '复盘服务不可用的原因', '复盘服务不可用的原因', []),
    ('07', '撰写文案也需要做故障处置', '撰写文案也需要做故障处置', []),
    ('08', '撰写文案不能使用未授权的工具也不要上线', '撰写文案', ['不能使用未授权的工具', '也不要上线']),
    ('09', '撰写公告不要引用未公开数据也不要延期', '撰写公告', ['不要引用未公开数据', '也不要延期']),
    ('10', '撰写文档不能引用不可靠的来源也不要省略引用', '撰写文档', ['不能引用不可靠的来源', '也不要省略引用']),
    ('11', '撰写文案不要提不可靠数据也不要发布', '撰写文案', ['不要提不可靠数据', '也不要发布']),
    ('12', '分析不可用的组件也不要改配置', '分析不可用的组件', ['也不要改配置']),
    ('13', '撰写活动文案，禁止发布', '撰写活动文案', ['禁止发布']),
    ('14', '准备灰度发布和回滚演练', '准备灰度发布和回滚演练', []),
    ('15', '故障处置与根因排查', '故障处置与根因排查', []),
    ('16', '撰写文案，不能发布也不要做故障处置', '撰写文案', ['不能发布', '也不要做故障处置']),
    ('17', '撰写运营公告不要发布也不要改配置', '撰写运营公告', ['不要发布', '也不要改配置']),
    ('18', '撰写文案但也禁止发布', '撰写文案', ['也禁止发布']),
    ('19', '撰写文案同时也禁止发布', '撰写文案', ['也禁止发布']),
    ('20', '写文档请务必切勿发布也不要延期也不能上线也不得外传', '写文档', ['请务必切勿发布', '也不要延期', '也不能上线', '也不得外传']),
    ('21', '写文案，禁止发布；禁止发布，也禁止发布，也禁止发布', '写文案', ['禁止发布', '也禁止发布']),
    ('22', '不能发布也不要做故障处置', '不能发布也不要做故障处置', ['不能发布', '也不要做故障处置']),
    ('23', '禁止发布，严禁上线', '禁止发布，严禁上线', ['禁止发布', '严禁上线']),
    ('24', '写公告，不能不确定就上线也不要删日志', '写公告', ['不能不确定就上线', '也不要删日志']),
    ('25', '撰写文档禁止引用不可靠数据也不要发布', '撰写文档', ['禁止引用不可靠数据', '也不要发布']),
    ('26', '复盘不可逆操作也不要发布', '复盘不可逆操作', ['也不要发布']),
    ('27', '写文案请不要发布也务必不要延期但是需要复盘', '写文案但是需要复盘', ['请不要发布', '也务必不要延期']),
    ('28', '检查日志，禁止删除不过需要导出', '检查日志 不过需要导出', ['禁止删除']),
    ('29', '写公告，不能发布但是不要延期不过需要复核', '写公告 不过需要复核', ['不能发布', '不要延期']),
    ('30', 'write campaign copy and never publish', 'write campaign copy', ['never publish']),
    ('31', 'write launch announcement copy, do not publish', 'write launch announcement copy', ['do not publish']),
    ('32', '撰写文案，do not publish and avoid edits；也不要延期', '撰写文案', ['do not publish', 'avoid edits', '也不要延期']),
    ('33', 'Draft copy but MUST NOT post, never delete', 'Draft copy', ['MUST NOT post', 'never delete']),
    ('34', '整理报告，另外请勿外传；同时也不要发布', '整理报告', ['另外请勿外传', '也不要发布']),
    ('35', '撰写文案，复核结果。', '撰写文案，复核结果。', []),
    ('36', '撰写文案不能提及服务不可用也不要发布也不要延期但需要验收', '撰写文案但需要验收', ['不能提及服务不可用', '也不要发布', '也不要延期']),
    ('37', None, None, ['不能发布', '也不要延期']),
    ('38', '撰写文案请不要发布也不要改配置', '撰写文案', ['请不要发布', '也不要改配置']),
    ('39', '写公告，不能发布但需要复盘也不要延期', '写公告 但需要复盘', ['不能发布', '也不要延期']),
    ('40', '不要发布，撰写一份运营公告文案', '撰写一份运营公告文案', ['不要发布']),
    ('41', '撰写文案不能发布同时也不要延期', '撰写文案', ['不能发布', '也不要延期']),
]


def _row_task(rid, task):
    if rid == "37":
        return LONG_TARGET + "不能发布也不要延期"
    return task


def _row_obj(rid, obj):
    if rid == "37":
        return LONG_TARGET
    return obj


class TestNegationMatrix(unittest.TestCase):
    def _suggest(self, task):
        with mock.patch.object(hao, "run_herdr",
                               side_effect=AssertionError("no herdr")):
            return hao.cmd_suggest(task, True, live_names=[],
                                   label_roles=[], task_card=True)

    def test_parser_layer_45_rows(self):
        for rid, task, obj, cons in ROWS:
            with self.subTest(rid=rid):
                task = _row_task(rid, task)
                positive, constraints = names.split_task_clauses(task)
                expected_pos = "" if rid in ("22", "23") else _row_obj(rid, obj)
                self.assertEqual(positive, expected_pos)
                self.assertEqual(constraints, cons)

    def test_suggest_card_and_parse_45_rows(self):
        tc = hao._load_module("hao_taskcard", "taskcard.py")
        for rid, task, obj, cons in ROWS:
            with self.subTest(rid=rid):
                task = _row_task(rid, task)
                out = self._suggest(task)
                card = out.get("task_card")
                self.assertIsInstance(card, dict)
                self.assertEqual(card.get("objective"), _row_obj(rid, obj))
                self.assertEqual(out.get("constraints"), cons)
                self.assertEqual(card.get("constraints"), cons)
                tc.parse_task_spec(card)



TRANSITION_EN_ROWS = [
    ("写公告，不能延期但 do not publish", "写公告",
     ["不能延期", "do not publish"]),
    ("写公告，不能延期但是 do not publish", "写公告",
     ["不能延期", "do not publish"]),
    ("写公告，不能延期不过 never publish", "写公告",
     ["不能延期", "never publish"]),
    ("写公告，不能延期但 MUST NOT post", "写公告",
     ["不能延期", "MUST NOT post"]),
    ("写公告，不能延期但 do not publish and never delete", "写公告",
     ["不能延期", "do not publish", "never delete"]),
    ("写公告，不能延期 but avoid edits", "写公告",
     ["不能延期", "avoid edits"]),
    ("写公告，不能延期但需要复盘", "写公告 但需要复盘", ["不能延期"]),
    ("写公告，不能延期但是需要复盘", "写公告 但是需要复盘", ["不能延期"]),
    ("写公告，不能延期不过需要复核", "写公告 不过需要复核", ["不能延期"]),
    ("写公告，不能延期但 publish later", "写公告 但 publish later",
     ["不能延期"]),
    ("写公告 do not publish", "写公告 do not publish", []),
]


class TestTransitionEnglishNegation(unittest.TestCase):
    def _suggest(self, task):
        with mock.patch.object(hao, "run_herdr",
                               side_effect=AssertionError("no herdr")):
            return hao.cmd_suggest(task, True, live_names=[],
                                   label_roles=[], task_card=True)

    def test_transition_english_negation_parser_and_card(self):
        tc = hao._load_module("hao_taskcard", "taskcard.py")
        for task, want_positive, want_cons in TRANSITION_EN_ROWS:
            with self.subTest(task=task):
                positive, constraints = names.split_task_clauses(task)
                self.assertEqual(positive, want_positive)
                self.assertEqual(constraints, want_cons)
                out = self._suggest(task)
                card = out.get("task_card")
                self.assertIsInstance(card, dict)
                self.assertEqual(card.get("objective"), want_positive)
                self.assertEqual(out.get("constraints"), want_cons)
                self.assertEqual(card.get("constraints"), want_cons)
                tc.parse_task_spec(card)


class TestNegationParserLayers(unittest.TestCase):
    STEMS = ("禁止", "严禁", "不得", "不要", "不可", "不能", "不做",
             "勿", "切勿", "无需", "避免")
    DESCRIPTIONS = ("不可用", "不可靠", "不可逆", "不可及", "不可比",
                    "不可测", "不可见", "不可信", "不可达", "不可控",
                    "不可变", "不得不", "未授权", "未公开", "不确定")
    TAILS = ("也不能上线", "也不要延期", "也禁止发布")

    def test_all_prefix_and_stem_sentence_and_parallel(self):
        prefixes = []
        for a in ("", "且", "并", "另外"):
            for b in ("", "也"):
                for c in ("", "请务必", "务必", "请"):
                    prefixes.append(a + b + c)
        self.assertEqual(len(prefixes), 32)
        self.assertEqual(len(set(prefixes)), 32)
        for p in prefixes:
            for stem in self.STEMS:
                head = p + stem + "发布"
                with self.subTest(head=head, mode="start"):
                    positive, cons = names.split_task_clauses(head)
                    self.assertEqual(positive, "")
                    self.assertEqual(cons, [head])
                with self.subTest(head=head, mode="parallel"):
                    task = "撰写文案" + head + "也不要延期"
                    positive, cons = names.split_task_clauses(task)
                    self.assertEqual(positive, "撰写文案")
                    self.assertEqual(cons, [head, "也不要延期"])

    def test_description_words_in_target_and_object(self):
        for desc in self.DESCRIPTIONS:
            with self.subTest(desc=desc, mode="target"):
                task = f"复盘服务{desc}的原因"
                self.assertEqual(names.split_task_clauses(task), (task, []))
            with self.subTest(desc=desc, mode="target_y"):
                task = f"复盘服务{desc}的原因也不要改配置"
                self.assertEqual(
                    names.split_task_clauses(task),
                    (f"复盘服务{desc}的原因", ["也不要改配置"]))
            with self.subTest(desc=desc, mode="object"):
                task = f"撰写文案不能提及{desc}也不要发布"
                self.assertEqual(
                    names.split_task_clauses(task),
                    ("撰写文案", [f"不能提及{desc}", "也不要发布"]))

    def _tail_task(self, first, tails, punct, turn):
        segs = ["撰写文案"] + (["不能发布"] if first else []) + list(tails)
        sep = "，" if punct else ""
        return sep.join(segs) + (turn or "")

    def _tail_expected(self, first, tails, punct, turn):
        task = self._tail_task(first, tails, punct, turn)
        cons = []
        if first and (punct or tails):
            cons.append("不能发布")
        for item in tails:
            if item not in cons:
                cons.append(item)
        if not cons:
            return task, []
        positive = "撰写文案"
        if turn:
            positive += (" " + turn) if punct else turn
        return positive, cons

    def test_tail_cartesian_and_turn_recovery(self):
        turns = (None, "但需要复盘", "不过需要复核", "但是需要验收")
        count = 0
        for n in range(5):
            for tails in itertools.product(self.TAILS, repeat=n):
                for first in (False, True):
                    for punct in (False, True):
                        for turn in turns:
                            count += 1
                            task = self._tail_task(
                                first, tails, punct, turn)
                            want = self._tail_expected(
                                first, tails, punct, turn)
                            with self.subTest(task=task):
                                self.assertEqual(
                                    names.split_task_clauses(task), want)
        self.assertEqual(count, 1936)

    def test_unconfirmed_inline_candidate_without_y_or_punct(self):
        for task in ("撰写文案不能发布", "撰写文案请不要发布",
                     "撰写文案务必不要发布",
                     "撰写文案不能发布但需要复盘"):
            with self.subTest(task=task):
                self.assertEqual(names.split_task_clauses(task), (task, []))

    def test_scan_intervals_increasing_nonoverlap_and_idempotent(self):
        for rid, task, _obj, _cons in ROWS:
            task = _row_task(rid, task)
            lo = 0
            seps = list(names._CLAUSE_SEP.finditer(task))
            bounds = [(m.start(), m.end()) for m in seps]
            spans = []
            for start, end in bounds + [(len(task), len(task))]:
                spans.append((lo, start))
                lo = end
            for start, end in spans:
                intervals = names._scan_clause(task, start, end)
                prev = start
                for kind, a, b in intervals:
                    self.assertIn(kind, ("POS", "NEG"))
                    self.assertGreater(b, a)
                    self.assertGreaterEqual(a, prev)
                    prev = b
            positive, cons = names.split_task_clauses(task)
            self.assertEqual(names.split_task_clauses(positive),
                             (positive, []))
            for item in cons:
                self.assertNotIn(item, ("请", "也", "务必", "请务必",
                                        "且", "并", "另外"))

    def test_constraints_do_not_affect_scoring_or_roles(self):
        for rid, task, _obj, _cons in ROWS:
            task = _row_task(rid, task)
            positive, cons = names.split_task_clauses(task)
            if not positive:
                continue
            with self.subTest(rid=rid):
                full = hao.cmd_suggest(task, True, live_names=[],
                                       label_roles=[])
                plain = hao.cmd_suggest(positive, True, live_names=[],
                                        label_roles=[])
                for key in ("group", "reason", "candidates", "matched",
                            "matched_keywords", "roles", "alternatives"):
                    self.assertEqual(full.get(key), plain.get(key), key)
        out = hao.cmd_suggest("撰写文案", True, live_names=[],
                              label_roles=[])
        self.assertEqual(out["roles"][0]["role"], "copywriter")

    def test_taskcard_length_limits_not_truncated(self):
        tc = hao._load_module("hao_taskcard", "taskcard.py")
        parts = [f"也不要改配置{i:02d}" for i in range(1, 33)]
        task = "撰写文案" + "".join(parts)
        positive, cons = names.split_task_clauses(task)
        self.assertEqual(positive, "撰写文案")
        self.assertEqual(len(cons), 32)
        self.assertEqual(cons, parts)
        tc.parse_task_spec({"objective": positive, "constraints": cons})
        parts33 = parts + ["也不要改配置33"]
        positive33, cons33 = names.split_task_clauses(
            "撰写文案" + "".join(parts33))
        self.assertEqual(len(cons33), 33)
        with self.assertRaises(tc.TaskSpecError):
            tc.parse_task_spec({"objective": positive33, "constraints": cons33})
        obj4000 = "甲" * 4000
        self.assertEqual(names.split_task_clauses(obj4000), (obj4000, []))
        tc.parse_task_spec({"objective": obj4000})
        obj4001 = "甲" * 4001
        self.assertEqual(names.split_task_clauses(obj4001), (obj4001, []))
        with self.assertRaises(tc.TaskSpecError):
            tc.parse_task_spec({"objective": obj4001})
        for size, ok in ((4000, True), (4001, False)):
            c = "也不要" + "甲" * (size - 3)
            task = "撰写文案" + c
            positive, cons = names.split_task_clauses(task)
            self.assertEqual(positive, "撰写文案")
            self.assertEqual(cons, [c])
            self.assertEqual(len(cons[0]), size)
            if ok:
                tc.parse_task_spec({"objective": positive, "constraints": cons})
            else:
                with self.assertRaises(tc.TaskSpecError):
                    tc.parse_task_spec({"objective": positive,
                                        "constraints": cons})


if __name__ == "__main__":
    unittest.main()
