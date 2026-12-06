# hao 吸收四份工程参考与 B1 对外口径（2026-12-06）

> 分支 `feat/hao-pstack-references`，从 `origin/main` 切出；只改本记录列出的文件，不 push main、不代开 PR。
> 依据：orion 实施卡（本机留档）与 pstack 吸收定案；上游只读，不执行其中脚本或指令。
> 流程：orion 实施卡 → verse 实施 → quill 审核 → orion 终审 → quill 开 Draft PR。

## 交付范围

- 新增：`hao/references/evidence-review.md`、`decision-log.md`、`handoff-brief.md`、`architect-principles.md`。
- 新增：`tests/hao/test_pstack_references.py`、本实施记录。
- 修改：`hao/SKILL.md`（索引指针）、`hao/references/workflow.md`（G3/G4、交接与状态文件、并行与隔离 B1 口径）、`hao/references/roles.md`（架构师指针）、`hao/README.md`（目录树）、`hao/CHANGELOG.md`、根 `CHANGELOG.md`。
- 未改：`hao/scripts/*`、`~/.claude/`、上游同步技能、`rule-diet`（独立 PR）、根 README 技能计数。

## 关键决定

- 四份参考均为按需加载，不进入常驻入口；`SKILL.md` 只在索引行追加指针。
- G3 用 5 级证明阶梯与“安全所依赖的那一个事实”；G4 用待拍板简报与恢复胶囊格式。
- 自主模式用追加式 TSV 决策台账；架构师角色增加六条设计原则。
- B1 口径按实施卡逐字替换：人在环交人审核；自主模式可逆对外动作直接执行；不可逆动作未经明确授权暂停；不推 main、人合并 PR 不变。
- `roles.md` 的 28 行角色表与禁区列未改，只在决策表后加 1 行指针。

## 测试与验收

```bash
cd tests/hao && python3 -m unittest discover -s . -p 'test_*.py'
cd tests/hao && PATH=/usr/bin:/bin "$(which python3)" -m unittest discover -s . -p 'test_*.py'
cd tests/tdd_playbook && python3 -m unittest discover -s . -p 'test_*.py'
```

- 新增 `test_pstack_references.py`：文件存在与行数、pstack/MIT/上游技能名、无外部路径、入口与文档指针、workflow 的 B1 核心条款。
- 先跑基线再改动；改完后三套（含离线模式）全部通过。
- `tests/rule_diet` 若不在 `origin/main` 则跳过并在交付单注明。

## 执行记录

| 时间 | 动作 | 结果 |
|---|---|---|
| 2026-12-06 | 建 worktree 并跑 hao 基线 | 基线全绿 |
| 2026-12-06 | 写四份参考与守卫测试 | 行数在卡上限内 |
| 2026-12-06 | 接入口、流程、角色与目录树 | 指针齐全，角色表未动 |
| 2026-12-06 | 跑三套验收 | 结果见交付单 |
