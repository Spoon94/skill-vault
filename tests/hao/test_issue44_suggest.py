"""Issue #44 regression: 40 scenario tasks, phrase priority, and role hints."""
import importlib.machinery
import json
import os
import types
import unittest
from unittest import mock

HERE = os.path.dirname(__file__)
_loader = importlib.machinery.SourceFileLoader(
    "hao_i44", os.path.join(HERE, "..", "..", "hao", "scripts", "hao"))
hao = types.ModuleType("hao_i44")
_loader.exec_module(hao)
from hao_test_guard import install_offline_guard  # noqa: E402
install_offline_guard(hao)

FIXTURE = os.path.join(HERE, "fixtures", "issue44_tasks.json")
EXPECTED_GROUPS = {
    '把会议纪要整理成行动清单': 'Docs & Writing',
    '协调下周日程与差旅安排': 'Planning & Orchestration',
    '分析门店毛利下滑原因': 'Strategy & Analysis',
    '月末关账时核对费用报销': 'Finance & Billing',
    '核对预算偏差并解释现金流变化': 'Finance & Billing',
    '整理候选人面试提纲': 'HR & Recruiting',
    '审阅采购合同的违约条款': 'Legal & Risk',
    '比较三家供应商的报价和交期': 'Procurement & Supply Chain',
    '制定门店补货与安全库存计划': 'Procurement & Supply Chain',
    '准备客户拜访提纲和售前演示': 'Sales & Marketing',
    '整理客诉并拟一份回复': 'Support & Success',
    '写一篇新品种草文案': 'Sales & Marketing',
    '制定短视频分镜和剪辑方案': 'Content & Social',
    '英译中并统一术语': 'Localization & Translation',
    '设计新员工入职课程': 'Teaching & Explanation',
    '梳理竞品定价与用户反馈': 'User Research',
    '制定新品定价策略': 'Product & Requirements',
    '编写品牌活动策划案': 'Sales & Marketing',
    '整理学术论文并核对引文': 'Research & Retrieval',
    '制作季度经营汇报演示文稿': 'Content & Social',
    '领域建模与微服务边界划分': 'Architecture & Interfaces',
    'API 兼容性与版本演进': 'Architecture & Interfaces',
    'React 无障碍走查与浏览器兼容性': 'Frontend Experience',
    'iOS 客户端适配': 'Mobile & Desktop',
    '桌面端内存泄漏定位': 'Mobile & Desktop',
    'Java 并发排障': 'Backend Services',
    '分布式事务与消息幂等': 'Backend Services',
    'SQL 慢查询优化与索引设计': 'Storage & Retrieval',
    '分库分表与不停机迁移': 'Storage & Retrieval',
    '容量压测与性能调优': 'Testing & Experiments',
    '自动化回归与端到端用例': 'Testing & Experiments',
    'CI/CD 灰度发布与回滚演练': 'Release & Operations',
    'Kubernetes 容器排障': 'Infrastructure',
    '线上故障止血与根因复盘': 'Release & Operations',
    '可观测性与链路追踪': 'Monitoring & Cost',
    '多 Agent 会话鉴权': 'Security & Privacy',
    '支付对账与退款差异定位': 'Finance & Billing',
    '数据质量校验与指标口径': 'Data Engineering',
    'RAG 知识库召回优化': 'Machine Learning',
    '大模型评测与工具调用回归': 'Machine Learning',
}

CASES = json.load(open(FIXTURE, encoding="utf-8"))


def suggest(task, **kw):
    with mock.patch.object(hao, "run_herdr",
                           side_effect=AssertionError("no herdr when live lists given")):
        return hao.cmd_suggest(task, True, live_names=[],
                               label_roles=[], **kw)


class TestIssue44Suggest(unittest.TestCase):
    def test_fixture_has_40_cases(self):
        self.assertEqual(len(CASES), 40)

    def test_all_40_tasks_hit_expected_domain_and_roles(self):
        for case in CASES:
            with self.subTest(task=case["task"]):
                r = suggest(case["task"])
                self.assertTrue(r["matched"])
                self.assertEqual(r["group"], EXPECTED_GROUPS[case["task"]])
                self.assertEqual(len(r["candidates"]), 3)
                self.assertEqual(len(set(r["candidates"])), 3)
                got_roles = [item["role"] for item in r["roles"]]
                self.assertTrue(got_roles)
                self.assertTrue(
                    set(got_roles) & set(case["candidate_roles"]),
                    (got_roles, case["candidate_roles"]))

    def test_named_phrase_priorities(self):
        for task in ("制定门店补货与安全库存计划", "安全库存计划"):
            r = suggest(task)
            self.assertEqual(r["group"], "Procurement & Supply Chain")
        for task in ("SQL 慢查询优化与索引设计", "慢查询与索引设计",
                     "SQL slow query optimization and index design"):
            r = suggest(task)
            self.assertEqual(r["group"], "Storage & Retrieval")
        for task in ("设计新员工入职课程", "新员工入职课程设计", "入职课程"):
            r = suggest(task)
            self.assertEqual(r["group"], "Teaching & Explanation")

    def test_payment_reconciliation_offers_both_roles_short_and_long(self):
        for task in ("支付对账", "支付对账与退款差异定位"):
            got = [x["role"] for x in suggest(task)["roles"]]
            self.assertIn("paymentengineer", got)
            self.assertIn("reconanalyst", got)

    def test_english_and_abbreviations_and_role_only_hit(self):
        for q, g in (("RAG recall optimization", "Machine Learning"),
                     ("iOS client adaptation", "Mobile & Desktop"),
                     ("面试提纲", "HR & Recruiting")):
            self.assertEqual(suggest(q)["group"], g, q)
        r = suggest("update agent prompt")
        self.assertFalse(r["matched"])
        self.assertIn("promptengineer", [x["role"] for x in r["roles"]])

    def test_rapid_prototype_not_captured_by_api_substring(self):
        r = suggest("rapid prototype")
        self.assertNotEqual(r["group"], "Architecture & Interfaces")
        self.assertEqual(r["reason"], "keywords matched 0")

    def test_role_hints_and_default_roles_integrity(self):
        nm = hao._load_module("names", "names.py")
        self.assertEqual(set(nm.ROLE_HINTS), set(nm.ROLES))
        self.assertEqual(set(nm.GROUP_DEFAULT_ROLES), set(nm.NAMES))
        for g, rs in nm.GROUP_DEFAULT_ROLES.items():
            for r in rs:
                self.assertIn(r, nm.ROLES)
        for role, (zh, en) in nm.ROLE_HINTS.items():
            self.assertTrue(zh or en, role)


if __name__ == "__main__":
    unittest.main()
