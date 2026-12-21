---
name: rule-diet
description: "Audit and trim agent-facing rules and skills (CLAUDE.md, AGENTS.md, and skill docs). Convert enforceable rules into checks. Test uncertain rules with ablation. Output a report only by default. Run only when the user asks."
disable-model-invocation: true
compatibility: "No dependency on a specific language, framework, or toolchain; optional blinded ablation needs an agent CLI that can run non-interactively."
license: MIT
---

# rule-diet

审计面向代理的规则文本（`CLAUDE.md`、`AGENTS.md`、规则文件、技能文档）。把能机检的规则改成检查。用对照实验验证其余规则的价值。默认只输出报告。

## 何时使用与默认范围

- 适用场景：规则或技能膨胀、季度清理、大改核心规范。
- 遇到几十行的小文件、新项目或低频高危安全红线时，代理只做盘点，不强行做消融。
- 默认范围：当前仓库的代理指令文件（`CLAUDE.md`、`AGENTS.md`、`.claude/` 与 `.agents/` 下的规则与技能目录）。用户点名范围时，按点名范围执行；全局配置（`~/.claude/`）只在用户明确要求时纳入。
- 只有用户明确要求时，代理才运行本技能。本技能不自动触发。

## 场景路由（用到才读）

- 存量体检：走下方两阶段主线。
- 反复犯同一类错、想堵漏：读 `references/fix-repeats.md`。
- 会话结束筛教训、决定要不要写进规则：读 `references/lesson-filter.md`。
- 拿不准规则价值、要做对照实验或验数字：读 `references/ablation-and-metrics.md`。

## 唯一主线

### 阶段一（默认，干跑）

1. **盘点与三分类**：列出范围内的文件与字节数。把每条规则分为三类：复述代码或类型、可转机械检查、不可归约判断。单个短文件只剩简短策略护栏时，在这里停下，不强跑消融。
2. **拟写检查草案**：把可转机械检查的项写成检查草案放进报告，不落盘、不改文件。
3. **拟定对照方案**：拿不准价值的项给出对照方案，不开跑；一眼能分清价值时跳过。
4. **出干跑报告并停下**：按“输出格式”输出报告。默认不改任何文件。等用户逐批批准后，再进入阶段二。

### 阶段二（用户逐批批准后）

1. 修改仓库规则前先建独立 worktree；修改全局配置前先做时间戳备份。
2. 落地已批准的检查。在真实违例上验红。
3. 删掉被新检查替代的文字，不留副本。
4. 仅对用户批准的拿不准项，按 `references/ablation-and-metrics.md` 跑消融。按预注册规则决定保留或删除。

## 5 条硬护栏

- 默认干跑，不自动修改或删除任何文件
- 删改前逐批经人确认
- 修改仓库规则使用独立 worktree，修改全局配置前先做时间戳备份
- 软链或共享目录只标 [shared/symlink]，不通过链接修改或删除源文件
- 安全与运维红线在对应机械检查上线并验真前禁止删除散文

需要修改软链指向的内容时，把改法写进报告，由用户到源头修改。

## 输出格式

- 按文件列：路径、字节数、三分类计数、处置建议。
- 按条目列：原文位置、分类、替代检查草案、保留理由或删除理由。
- 单列“从未被打开的文件”：只有手上有一轮对照的运行记录时才列；没有运行记录就写“无使用数据”，不凭印象列。
- 默认只输出报告，不改文件。用户逐批批准后，代理才执行修改。

## 与相邻技能的边界

- `clarify` 管表达层，负责去歧义且不改原意。本技能管存废层。先用本技能判存废，再决定是否用 `clarify` 润色。
- `falsify` 管真伪层，给论断找反例；本技能不负责证明单条论断的真伪。
- 下沉成测试时，本技能只定校验目标；红绿写法交给 `tdd-playbook`。
- 教训要新建或调优技能时，交给 `skill-creator`。

## 成本与取舍

- 只做盘点与建议通常几分钟；加跑最小对照通常半小时以上，按代理与模型计费。
- 价值明确的规则直接保留。拿不准价值的规则才做消融。不要为低风险文本付测量成本。
- 安全、运维、发布与数据删除红线，先有机械检查并验真，再谈删散文。

## 参考

- 三份按需参考的入口已在上方路由；来源与许可见 `references/sources.md`。
