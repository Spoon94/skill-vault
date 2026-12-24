import unittest
import json
from unittest import mock
import os
import types
from importlib.machinery import SourceFileLoader

_loader = SourceFileLoader("hao", os.path.join(os.path.dirname(__file__), "..", "..", "hao", "scripts", "hao"))
hao = types.ModuleType(_loader.name)
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

cmd_suggest = hao.cmd_suggest


class TestSuggest(unittest.TestCase):
    def test_cn_task(self):
        r = cmd_suggest("\u5ba1\u67e5 PR 7", json_out=True, live_names=[], label_roles=[])
        self.assertEqual(r["group"], "Verification & Review")
        self.assertEqual(len(r["candidates"]), 3)

    def test_reserved_excluded(self):
        r = cmd_suggest("wait output", json_out=True, live_names=[], label_roles=[])
        self.assertNotIn("wait", r["candidates"])

    def test_occupied_skipped(self):
        r = cmd_suggest("\u5ba1\u67e5 PR 7", json_out=True, live_names=["hawk"], label_roles=[])
        self.assertNotIn("hawk", r["candidates"])

    def test_en_task(self):
        r = cmd_suggest("build a new adapter", json_out=True, live_names=[], label_roles=[])
        self.assertIn(r["group"], ["Implementation & Build", "Backend Services", "Architecture & Interfaces"])

    def test_live_labels_flag_is_accepted(self):
        args = hao.build_parser().parse_args(
            ["suggest", "task", "--live-labels", "hao-hawk-developer"])
        self.assertEqual(args.live_labels, ["hao-hawk-developer"])

    def test_old_label_roles_flag_is_rejected(self):
        with self.assertRaises(SystemExit):
            hao.build_parser().parse_args(
                ["suggest", "task", "--label-roles", "hao-hawk-developer"])


    def test_no_match_and_exhausted_notes_and_pagination(self):
        r = cmd_suggest("zzxqkv blorf 998877", True, live_names=[], label_roles=[])
        self.assertFalse(r["matched"])
        self.assertIn("no domain keywords matched", r["note"])
        self.assertEqual(len(r["candidates"]), 3)
        self.assertEqual(r["roles"], [])
        self.assertEqual(r["alternatives"], [])

        full = cmd_suggest("审查 PR 7", True, live_names=[],
                           label_roles=[], count=10)
        self.assertEqual(len(full["candidates"]), 10)
        p1 = cmd_suggest("审查 PR 7", True, live_names=[],
                         label_roles=[], count=2)
        p2 = cmd_suggest("审查 PR 7", True, live_names=[],
                         label_roles=[], count=2, offset=2)
        self.assertEqual(p1["candidates"], ["hawk", "lens"])
        self.assertEqual(p2["candidates"], ["prism", "ward"])
        self.assertFalse(p1["exhausted"])
        self.assertTrue(p1["has_more"])
        ex = cmd_suggest("审查 PR 7", True, live_names=[],
                         label_roles=[], offset=999)
        self.assertTrue(ex["exhausted"])
        self.assertEqual(ex["candidates"], [])
        self.assertIn("no available names remain", ex["note"])
        self.assertTrue(ex["matched"])

    def test_count_and_offset_validation_exit_2(self):
        for kw in ({"count": 0}, {"count": 21}, {"count": True},
                   {"offset": -1}, {"offset": True}, {"count": "3"}):
            with self.subTest(kw=kw):
                self.assertEqual(
                    cmd_suggest("审查 PR 7", True, live_names=[],
                                label_roles=[], **kw), 2)

    def test_cli_suggest_count_and_offset_flags(self):
        import contextlib
        import io
        from unittest import mock as _m
        for extra, bad in ((["--count", "0"], True),
                           (["--offset", "-1"], True),
                           (["--count", "2"], False)):
            out, err = io.StringIO(), io.StringIO()
            argv = ["suggest", "审查 PR 7", "--json", "--live-names",
                    "--live-labels", *extra]
            with _m.patch.object(hao, "run_herdr",
                                 side_effect=AssertionError("no herdr")), \
                    contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = hao.main(argv)
            self.assertEqual(rc, 2 if bad else 0)
            if not bad:
                data = json.loads(out.getvalue().strip())
                self.assertEqual(data["candidates"], ["hawk", "lens"])

    def test_roles_output_shape_and_alternatives_nonzero_only(self):
        r = cmd_suggest("支付对账与退款差异定位", True,
                        live_names=[], label_roles=[])
        names_got = [item["role"] for item in r["roles"]]
        self.assertIn("paymentengineer", names_got)
        self.assertIn("reconanalyst", names_got)
        for item in r["roles"]:
            for key in ("role", "tier", "group", "duty", "forbid",
                        "deliverable", "matched_by"):
                self.assertIn(key, item)
        for alt in r["alternatives"]:
            self.assertGreater(alt["score"], 0)
            self.assertNotEqual(alt["group"], r["group"])
            self.assertLessEqual(len(alt["candidates"]), 3)

if __name__ == "__main__":
    unittest.main()
