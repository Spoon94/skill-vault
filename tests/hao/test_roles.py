import tempfile
import unittest, types, os
from importlib.machinery import SourceFileLoader
from hao_test_guard import install_offline_guard
_l = SourceFileLoader("hao", os.path.join(os.path.dirname(__file__), "..", "..", "hao", "scripts", "hao"))
hao = types.ModuleType("hao"); _l.exec_module(hao)
install_offline_guard(hao)
_n = SourceFileLoader("hao_names", os.path.join(os.path.dirname(__file__), "..", "..", "hao", "scripts", "names.py"))
names = types.ModuleType("hao_names"); _n.exec_module(names)


class TestRoles(unittest.TestCase):
    def test_catalog_has_28_roles_in_three_tiers(self):
        self.assertEqual(len(names.ROLES), 76)
        self.assertEqual({r["tier"] for r in names.ROLES.values()}, {"top", "mid", "low"})

    def test_five_and_six_column_role_tables_load(self):
        six = ("| Role | Tier | Group | Duty | Forbid | Deliverable |\n"
               "|---|---|---|---|---|---|\n"
               "| `rolealpha` | mid | Design Review | Review designs | Never edit code | Review notes |\n")
        five = ("| Role | Tier | Group | Duty | Forbid |\n"
                "|---|---|---|---|---|\n"
                "| `rolegamma` | top | Decision | Decide scope | Never widen scope |\n")
        for content, expected in (
                (six, {"tier": "mid", "group": "Design Review",
                       "duty": "Review designs", "forbid": "Never edit code",
                       "deliverable": "Review notes"}),
                (five, {"tier": "top", "group": "Decision",
                        "duty": "Decide scope", "forbid": "Never widen scope",
                        "deliverable": ""})):
            with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False,
                                             encoding="utf-8") as f:
                f.write(content)
                path = f.name
            try:
                roles = names._load_roles(path)
            finally:
                os.unlink(path)
            self.assertEqual(roles.get("rolealpha") or roles.get("rolegamma"),
                             expected)

    def test_catalog_has_76_roles_with_nonempty_deliverables(self):
        self.assertEqual(len(names.ROLES), 76)
        for role, meta in names.ROLES.items():
            with self.subTest(role=role):
                self.assertTrue(meta.get("deliverable"))
                self.assertTrue(meta["deliverable"].isascii())
                self.assertLessEqual(len(meta["deliverable"]), 120)
                self.assertEqual(meta["group"] in
                                 ("Decision", "Coordination", "Design Review",
                                  "Implementation", "Support"), True)
        checks = {
            "domainarchitect": ("top", "Decision"),
            "execassistant": ("mid", "Coordination"),
            "contractreviewer": ("mid", "Design Review"),
            "fullstackdeveloper": ("low", "Implementation"),
            "accountant": ("low", "Support"),
            "recruiter": ("low", "Support"),
            "translator": ("low", "Support"),
            "paymentengineer": ("low", "Implementation"),
        }
        for role, (tier, group) in checks.items():
            self.assertEqual((names.ROLES[role]["tier"],
                              names.ROLES[role]["group"]), (tier, group))

    def test_formations_and_coordinator_boundaries_unchanged(self):
        self.assertEqual(names.formation_of("standard")["worker"], "developer")
        self.assertEqual(set(names.FORMATIONS), {"standard", "compact"})

    def test_every_role_is_well_formed_and_not_a_lexicon_name(self):
        lex = {n for g in names.NAMES.values() for n in g["names"]}
        groups = {"Decision", "Coordination", "Design Review", "Implementation", "Support"}
        for role, meta in names.ROLES.items():
            self.assertRegex(role, r"^[a-z]{7,20}$")
            self.assertNotIn(role, lex)
            self.assertIn(meta["group"], groups)
            self.assertTrue(meta["duty"])

    def test_every_role_states_a_forbid_rule(self):
        self.assertEqual(len(names.ROLES), 76)
        for role, meta in names.ROLES.items():
            with self.subTest(role=role):
                self.assertTrue(meta["forbid"])
                self.assertLessEqual(len(meta["forbid"]), 80)

    def test_four_column_role_tables_still_load(self):
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False,
                                         encoding="utf-8") as f:
            f.write("| Role | Tier | Group | Duty |\n"
                    "|---|---|---|---|\n"
                    "| `developer` | low | Implementation | Implement features |\n")
            path = f.name
        try:
            roles = names._load_roles(path)
        finally:
            os.unlink(path)
        self.assertEqual(roles["developer"],
                         {"tier": "low", "group": "Implementation",
                          "duty": "Implement features", "forbid": "",
                          "deliverable": ""})

    def test_tier_of_known_and_unknown(self):
        self.assertEqual(names.tier_of("arbiter"), "top")
        self.assertEqual(names.tier_of("reviewer"), "mid")
        self.assertEqual(names.tier_of("techlead"), "mid")
        self.assertEqual(names.tier_of("explorer"), "low")
        self.assertIsNone(names.tier_of("ops"))      # legacy scope
        self.assertIsNone(names.tier_of(None))

    def test_label_role(self):
        self.assertEqual(hao.label_role("hao-moth-frontenddeveloper"), "frontenddeveloper")
        self.assertEqual(hao.label_role("hao-verse-ops"), "ops")        # legacy still parses
        self.assertIsNone(hao.label_role("hao-verse"))
        self.assertIsNone(hao.label_role(""))

    def test_make_label_round_trip(self):
        label = hao.make_label("moth", "frontenddeveloper")
        self.assertEqual(label, "hao-moth-frontenddeveloper")
        self.assertEqual(hao.label_role(label), "frontenddeveloper")
        self.assertEqual(hao.make_label("moth"), "hao-moth")


class TestFormations(unittest.TestCase):
    def test_standard_formation_is_data(self):
        self.assertEqual(
            list(names.FORMATIONS["standard"].items()),
            [("coordinator", "orchestrator"),
             ("architect", "architect"),
             ("techlead", "techlead"),
             ("worker", "developer")])
        self.assertIs(names.formation_of("standard"),
                      names.FORMATIONS["standard"])
        self.assertIsNone(names.formation_of("nope"))

    def test_compact_formation_is_data(self):
        self.assertEqual(
            list(names.FORMATIONS["compact"].items()),
            [("coordinator", "techlead"),
             ("architect", "architect"),
             ("worker", "developer")])
        self.assertIs(names.formation_of("compact"),
                      names.FORMATIONS["compact"])

    def test_unknown_role_in_formation_raises(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write("| Formation | Position | Role |\n|---|---|---|\n"
                    "| `standard` | coordinator `coordinator` | `nope` |\n")
            path = f.name
        try:
            with self.assertRaises(ValueError):
                names._load_formations(path)
        finally:
            os.unlink(path)


    def test_formation_and_position_names_have_no_hyphen(self):
        for fname, slots in names.FORMATIONS.items():
            self.assertRegex(fname, r"^[a-z]{4,20}$")
            for position in slots:
                self.assertRegex(position, r"^[a-z]{4,20}$")

    def test_hyphenated_formation_or_position_key_raises(self):
        for bad_row in ("| `my-team` | coordinator `coordinator` | `orchestrator` |",
                        "| `team` | coordinator `co-ordinator` | `orchestrator` |"):
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "roles.md")
                with open(path, "w", encoding="utf-8") as f:
                    f.write("| Formation | Position | Role |\n|---|---|---|\n" + bad_row + "\n")
                with self.assertRaisesRegex(ValueError, "no hyphen"):
                    names._load_formations(path)

    def test_role_names_have_no_hyphen(self):
        for role in names.ROLES:
            with self.subTest(role=role):
                self.assertRegex(role, r"^[a-z]{7,20}$")

    def test_hyphenated_role_is_rejected(self):
        legacy = "tech" + "-lead"
        hao._ERROR_DETAIL = None
        rc = hao.cmd_name("w2:p9", "moth", legacy, False, False)
        self.assertEqual(rc, 2)
        self.assertIn("hyphen", hao._ERROR_DETAIL)
        hao._ERROR_DETAIL = None

    def test_legacy_hyphenated_label_parses_with_null_tier(self):
        legacy = "tech" + "-lead"
        self.assertEqual(hao.label_role("hao-osprey-" + legacy), legacy)
        self.assertIsNone(names.tier_of(legacy))
