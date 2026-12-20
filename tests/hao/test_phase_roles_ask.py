import unittest, types, os, json, tempfile
from importlib.machinery import SourceFileLoader
from hao_test_guard import install_offline_guard
_l = SourceFileLoader("hao", os.path.join(os.path.dirname(__file__), "..", "..", "hao", "scripts", "hao"))
hao = types.ModuleType("hao"); _l.exec_module(hao)
install_offline_guard(hao)

FULL = "The completion report below is a protocol step"
TOK = "hao-" + "aabbccdd" + "eeff0011"
FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def golden(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def prompt(tier, text_only=False, max_lines=None, role=None):
    p = hao.build_prompt("Review this proposal", TOK, text_only=text_only, tier=tier,
                         max_lines=max_lines, role=role)
    return p.replace(hao.hao_command(), "<HAO>")


class TestTierBriefs(unittest.TestCase):
    def test_top_is_compact_and_capped(self):
        p = prompt("top")
        self.assertNotIn(FULL, p)
        self.assertIn("keep the reply body within 15 lines", p)
        self.assertLess(len(p), len(prompt("low")))

    def test_mid_is_full_with_cap(self):
        p = prompt("mid")
        self.assertIn(FULL, p)
        self.assertIn("at most 40 lines", p)

    def test_low_and_unknown_match_the_golden_prompts(self):
        self.assertEqual(prompt("low"), golden("prompt_low.golden"))
        self.assertEqual(prompt(None), golden("prompt_low.golden"))
        self.assertEqual(prompt("low", text_only=True), golden("prompt_low_text_only.golden"))
        self.assertNotIn("at most", prompt("low"))

    def test_top_matches_the_golden_prompt(self):
        self.assertEqual(prompt("top"), golden("prompt_top.golden"))

    def test_done_command_needs_no_token(self):
        for tier in ("top", "mid", "low", None):
            with self.subTest(tier=tier):
                p = prompt(tier)
                self.assertIn("done --summary", p)
                self.assertNotIn("done --token", p)
                self.assertNotIn("<full token>", p)
                self.assertIn("do not retry", p)

    def test_max_lines_overrides_and_zero_means_unlimited(self):
        self.assertIn("keep the reply body within 5 lines", prompt("top", max_lines=5))
        self.assertIn("at most 5 lines", prompt("low", max_lines=5))
        self.assertNotIn("at most", prompt("top", max_lines=0))
        self.assertEqual(prompt("low", max_lines=0), golden("prompt_low.golden"))

    def test_compact_keeps_sentinel_before_done_command(self):
        p = prompt("top")
        self.assertLess(p.index("HAO_DONE"), p.index("done --summary"))

    def test_compact_respects_text_only(self):
        p = prompt("top", text_only=True)
        self.assertNotIn("done --token", p)
        self.assertIn("HAO_DONE", p)

    def test_echo_guard_holds_for_every_template(self):
        for tier in ("top", "mid", "low", None):
            self.assertNotIn(TOK, prompt(tier))

    def test_ask_reports_role_tier_and_cap(self):
        sent = {}
        def fake(args, machine=None):
            a = " ".join(args[:2])
            if a == "pane layout":
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            if a == "agent get":
                return 0, '{"result":{"agent":{"agent_status":"idle","state_change_seq":1}}}', ""
            if a == "pane get":
                return 0, '{"result":{"pane":{"pane_id":"w2:p9","label":"hao-moth-arbiter"}}}', ""
            if a == "agent prompt":
                sent["prompt"] = args[-1]
                return 0, '{"result":{}}', ""
            return 0, '{"result":{}}', ""
        hao.run_herdr = fake
        with tempfile.TemporaryDirectory() as d:
            os.environ["HAO_STATE_DIR"] = d
            out = hao.cmd_ask("w2:p9", "Decide the proposal", False, "sentinel", None, 30)
            out7 = hao.cmd_ask("w2:p9", "Decide the proposal", False, "sentinel", None, 30, max_lines=7)
            bad = hao.cmd_ask("w2:p9", "Decide the proposal", False, "sentinel", None, 30, max_lines=-1)
        os.environ.pop("HAO_STATE_DIR", None)
        self.assertEqual((out["role"], out["tier"], out["max_lines"]), ("arbiter", "top", 15))
        self.assertEqual((out7["tier"], out7["max_lines"]), ("top", 7))
        self.assertNotIn(FULL, sent["prompt"])
        self.assertEqual(bad, 2)
        role_line = "[ROLE arbiter | duty: Final review and adjudication; forbid: Never implement or overturn settled acceptance criteria]"
        self.assertIn(role_line, sent["prompt"].splitlines())
        lines = sent["prompt"].splitlines()
        self.assertEqual(sum(1 for l in lines if l.startswith("[ROLE ")), 1)
        task_i = next(i for i, l in enumerate(lines) if l.startswith("[TASK "))
        begin_i = lines.index("--- TASK START ---")
        self.assertEqual(lines.index(role_line), task_i + 1)
        self.assertLess(task_i, begin_i)

    def test_ask_to_unroled_target_reports_nulls(self):
        def fake(args, machine=None):
            a = " ".join(args[:2])
            if a == "pane layout":
                return 1, "", '{"error":{"code":"pane_not_found"}}'
            if a == "agent get":
                return 0, '{"result":{"agent":{"agent_status":"idle","state_change_seq":1}}}', ""
            if a == "pane get":
                return 0, '{"result":{"pane":{"pane_id":"w2:p9","label":"hao-verse"}}}', ""
            return 0, '{"result":{}}', ""
        hao.run_herdr = fake
        with tempfile.TemporaryDirectory() as d:
            os.environ["HAO_STATE_DIR"] = d
            out = hao.cmd_ask("w2:p9", "Do this task", False, "sentinel", None, 30)
        os.environ.pop("HAO_STATE_DIR", None)
        self.assertEqual((out["role"], out["tier"], out["max_lines"]), (None, None, None))


class TestRoleAnchor(unittest.TestCase):
    ARBITER = ("[ROLE arbiter | duty: Final review and adjudication; "
               "forbid: Never implement or overturn settled acceptance criteria]")

    def test_anchor_injected_for_every_tier(self):
        for tier in ("top", "mid", "low"):
            with self.subTest(tier=tier):
                lines = prompt(tier, role="arbiter").splitlines()
                self.assertEqual(sum(1 for l in lines if l.startswith("[ROLE ")), 1)
                self.assertIn(self.ARBITER, lines)
                task_i = next(i for i, l in enumerate(lines)
                              if l.startswith("[TASK "))
                begin_i = lines.index("--- TASK START ---")
                self.assertEqual(lines.index(self.ARBITER), task_i + 1)
                self.assertLess(task_i, begin_i)

    def test_empty_forbid_omits_the_forbid_segment(self):
        nm = hao._load_module("names", "names.py")
        meta = nm.ROLES["arbiter"]
        saved = meta["forbid"]
        meta["forbid"] = ""
        try:
            lines = prompt("mid", role="arbiter").splitlines()
        finally:
            meta["forbid"] = saved
        role_lines = [l for l in lines if l.startswith("[ROLE ")]
        self.assertEqual(role_lines, ["[ROLE arbiter | duty: Final review and adjudication]"])
        self.assertNotIn("forbid", role_lines[0])

    def test_none_unknown_and_legacy_roles_keep_golden_prompts(self):
        self.assertEqual(prompt("low", role=None), golden("prompt_low.golden"))
        self.assertEqual(prompt("low", role="ops"), golden("prompt_low.golden"))
        self.assertEqual(prompt("low", role="tech-lead"),
                         golden("prompt_low.golden"))
        self.assertEqual(prompt("top", role="nope"), golden("prompt_top.golden"))

    def test_echo_guard_holds_with_a_role(self):
        for tier in ("top", "mid", "low", None):
            with self.subTest(tier=tier):
                self.assertNotIn(TOK, prompt(tier, role="arbiter"))

    def test_tail_excludes_the_role_anchor(self):
        p = hao.build_prompt("Decide the proposal", TOK, role="arbiter")
        lines = []
        for line in p.splitlines():
            for i in range(0, len(line), 40):
                lines.append("│ " + line[i:i + 40] + " │")
        lines += ["│ answer from peer │", "│ HAO_DONE " + TOK + " │"]
        tail = hao._tail_from_pane_text("\n".join(lines), TOK, TOK[4:16],
                                        prompt=p)
        self.assertEqual(tail, "answer from peer")
        self.assertNotIn("[ROLE", tail)


if __name__ == "__main__":
    unittest.main()
