"""Issue #52 round 2 characterization baseline (must stay green)."""
import hashlib
import inspect
import json
import os
import sys
import time
import types
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "hao", "scripts"))
_loader = SourceFileLoader("hao_char2",
                          os.path.join(HERE, "..", "..", "hao", "scripts", "hao"))
hao = types.ModuleType("hao_char2")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

import test_task_review as _TR  # noqa: E402

CMD_ASK_PARAMS = [
    "target", "text", "wait", "mode", "wake", "timeout", "machine",
    "strict_ledger", "text_only", "max_lines", "classification", "as_human",
    "intent", "ref", "card", "card_fields", "card_stdin", "thread",
    "feedback", "task", "task_spec", "task_explicit", "rework_meta",
    "protect_result", "_preflight_evidence",
]
PROMPT_HASH = "a5d998d7181e550eae3d5d48dd821d72854a44ba8b6d33a13f2dc088a7e0c3c0"


class TestSuggestCharacterization(unittest.TestCase):
    def test_suggest_baseline_groups_and_roles(self):
        cases = [
            ("审查 PR", "Verification & Review", ["reviewer"]),
            ("活动文案撰写", "Planning & Orchestration", ["copywriter"]),
            ("准备灰度发布和回滚演练", "Release & Operations",
             ["releaseengineer"]),
        ]
        for task, group, roles in cases:
            with self.subTest(task=task):
                out = hao.cmd_suggest(task, True, live_names=[],
                                      label_roles=[])
                self.assertEqual(out["group"], group)
                self.assertEqual([r["role"] for r in out["roles"]], roles)

    def test_cmd_ask_signature_and_build_prompt_hash(self):
        self.assertEqual(list(inspect.signature(hao.cmd_ask).parameters),
                         CMD_ASK_PARAMS)
        with mock.patch.object(hao, "hao_command",
                               return_value="FIXED_HAO_CMD"):
            prompt = hao.build_prompt(
                "fixed task", "hao-" + "a" * 16, result_path=None,
                text_only=False, tier="mid", max_lines=None, role="developer")
        self.assertEqual(
            hashlib.sha256(prompt.encode("utf-8")).hexdigest(), PROMPT_HASH)


class TestReworkCharacterization(_TR._IssueBase):
    def test_rework_round2_replay_and_in_progress_6(self):
        w = self.fresh()
        info = self._claim_payment(w)
        sid = info["sid"]
        rc, out, err = self._review(w, sid, "rework", "w1:p1",
                                    stdin_text=self._rework_json())
        self.assertEqual(rc, 0, (out, err))
        data = self._json_one(out, err)
        new_sid = data.get("new_shortid")
        self.assertRegex(new_sid or "", r"^[0-9a-f]{12}$")
        self.assertEqual(data.get("round"), 2)
        rc2, out2, err2 = self._review(w, sid, "rework", "w1:p1",
                                       stdin_text=self._rework_json())
        self.assertEqual(rc2, 0, (out2, err2))
        self.assertIs(self._json_one(out2, err2).get("already"), True)

        w2 = self.fresh()
        info2 = self._claim_payment(w2)
        sid2 = info2["sid"]
        prompt_count = self._prompt_count(w2)
        root = self._review_root(sid2)
        os.makedirs(root, mode=0o700, exist_ok=True)
        rework_in = self._rework_input()
        digest = _TR._digest_input(rework_in["checks"],
                                   reason=rework_in["reason"])
        res_path = os.path.join(root, f"rework-{digest}.json")
        with open(res_path, "w", encoding="utf-8") as fh:
            json.dump({"status": "reserved", "digest": digest,
                       "root_sid": sid2, "parent_sid": sid2, "round": 2,
                       "child_sid": None, "created_at": time.time(),
                       "updated_at": time.time()}, fh)
        os.chmod(res_path, 0o600)
        rc3, out3, err3 = self._review(w2, sid2, "rework", "w1:p1",
                                       stdin_text=self._rework_json())
        self.assertEqual(rc3, 6, (out3, err3))
        self.assertEqual(self._json_one(out3, err3).get("error"),
                         "rework_in_progress")
        self.assertEqual(self._prompt_count(w2), prompt_count)


if __name__ == "__main__":
    unittest.main()
