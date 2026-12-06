---
name: rule-diet
description: "Audit and trim agent-facing rules/skills (CLAUDE.md, AGENTS.md, skills): convert enforceable prose into checks, verify uncertain rules by ablation, report-only by default. Explicit invocation only."
disable-model-invocation: true
compatibility: "No dependency on a specific language, framework, or toolchain; optional blinded ablation needs an agent CLI that can run non-interactively."
license: MIT
---

# rule-diet

给写给代理的文字（`CLAUDE.md`、`AGENTS.md`、规则文件、技能文档）减脂：能变成检查的变成检查，剩下的用对照实验证明值不值得留；默认只出报告。

## 何时使用

- 规则或技能膨胀、季度清理、大改核心规范。
- 几十行的小文件、新项目、低频高危安全红线不强行消融，只做盘点。
- 只在用户明确要求时运行；不做日常自动触发。

## 场景路由（用到才读）

- 存量体检：走下方唯一主线。
- 反复犯同一类错、想堵漏：读 `references/fix-repeats.md`。
- 会话结束筛教训、决定要不要写进规则：读 `references/lesson-filter.md`。
- 拿不准规则价值、要做对照实验或验数字：读 `references/ablation-and-metrics.md`。

## 唯一主线

1. **盘点与三分类**：列出范围内的文件与字节数，逐条分为“复述代码/类型”“可转机械检查”“不可归约判断”。单个短文件只剩简短策略护栏时止步，不强跑消融。
2. **先转机检再删散文**：把可执行规则落成 lint、类型、测试或门禁，并验证新检查对真实违例报错；然后删掉被替代的文字，不留副本。
3. **拿不准才验真**：转读 `references/ablation-and-metrics.md`；一眼能分清价值时跳过，不花消融成本。
4. **干跑报告**：每个文件给字节数，逐条标“保留/换检查/删”，给改写前后对照，并列出从未被打开的僵尸文件。

## 5 条硬护栏

- 默认干跑，不自动修改或删除任何文件
- 删改前逐批经人确认
- 修改仓库规则使用独立 worktree，修改全局配置前先做时间戳备份
- 软链或共享目录只标 [shared/symlink]，禁止沿链删除源文件
- 安全与运维红线在对应机械检查上线并验真前禁止删除散文

## 输出格式

- 按文件列：路径、字节数、三分类计数、处置建议。
- 按 claim 列：原文位置、分类、替代检查、保留理由或删除理由。
- 单列“僵尸文件”：审计期内从未被打开或引用的规则/技能。
- 默认只写报告，不改文件；用户逐批确认后才动手。

## 与相邻技能的边界

- `clarify` 管表达层，先去歧义不改原意；本技能先判存废，再决定是否润色。
- `falsify` 管真伪层，给论断找反例；本技能不负责证明单条论断的真伪。
- 下沉成测试时，本技能只定校验目标；红绿写法交给 `tdd-playbook`。
- 教训要新建或调优技能时，交给 `skill-creator`。

## 成本与取舍

- 只做盘点与建议通常几分钟；加跑最小对照通常半小时以上，按代理与模型计费。
- 价值一眼可见的规则直接保留；拿不准的才做消融，避免为低风险文本付测量成本。
- 安全、运维、发布与数据删除红线，先有机械检查并验真，再谈删散文。

## 参考

- 三份按需参考的入口已在上方路由；来源与许可见 `references/sources.md`。
