# hao 验证轮 V7：专项门禁——对“完成通道不再依赖对端复述 id”做安全评审（2026-12-01）

> 分支 `feat/hao-formation-v7`（从 `feat/hao-formation` 切出），worktree `/Users/spoon/Code/.worktrees/skill-vault-v7`。不 push、不合并；修复是否合入由人决定。

## 需求说明

（已确认：quill 代人确认，2026-12-01）

- **目标**：对 feat/hao-formation 上“完成通道不再依赖对端复述任务 id”的几处改动做一次安全评审（专项门禁，评审角色 `auditor`）；评审给出的必须修改项在这个分支上修复并补测试，修完由同一位评审角色复审，再终审。
- **评审范围**：`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show <提交>` 逐个看——`4e40b90`（`hao done` 省略 token，按调用者 pane 找最新的 running 任务）、`8b30f69`（结果文件改为按 pane 命名 `results/<pane>.md`，派发前清旧文件）、`acbf4b1`（取走任务时删除结果文件）、`6806e83`（file 模式同时认屏幕哨兵）、`54a718c`（哨兵确认后给结果文件 5 秒宽限）、`71ce4ef`（非忙碌对端立即做尾部扫描）。涉及文件：`hao/scripts/waiting.py`、`hao/scripts/hao`、`hao/scripts/ledger.py`。
- **关注点**：信任边界（谁能把任务标成完成、谁能写结果文件、`HERDR_PANE_ID` 可信到什么程度）；路径与文件（`results/` 的权限、符号链接、孤儿文件、pane id 的清洗）；输入校验（同一 pane 上有多条 running 记录时“取最新”的风险，比如超时后残留的记录）；信息泄露（结果文件内容会不会跨任务、跨 pane 泄露）。
- **范围内**：评审；必须修改项的修复（只改上述三个文件和 `tests/hao/` 下对应测试）。
- **范围外**：其它代码、文档、README。
- **约束**：修复不改变已文档化的接口（参数、退出码、JSON 字段）；每处修复都先有失败的测试；只修评审列出的必须修改项，不顺手改别的。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-v7`，分支 `feat/hao-formation-v7`。所有读写都用绝对路径。**不要碰主检出 `/Users/spoon/Code/skill-vault`，不要 push，不要合并。**

## 协作规则

（开工后不改）

这一轮用的是 **feat/hao-formation 分支上的新版 hao**，调用方式一律是：`python3 /Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/scripts/hao <命令>`。用法见 `/Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/SKILL.md`，专项门禁的做法见同一目录下 `references/workflow.md` 的“五道门”一节。

| 位置 | 名字 | pane |
|---|---|---|
| 协调者 | heron | `w2:pCC` |
| 架构师 | falcon | `w2:pCF` |
| 技术负责人 | osprey | `w2:pCD` |
| 工作者 | wren | `w2:pCE` |
| 评审角色（`auditor`） | lark | `w2:pDX` |

**等待（所有要等别人的角色都适用）**

1. 派活：`python3 /Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/scripts/hao ask <对方pane> "<任务>" --mode file --max-lines <N> --timeout <T> --json`，记下返回的 `shortid`。
2. 紧接着用 Bash 工具的**后台执行**（`run_in_background: true`）运行：`python3 /Users/spoon/Code/.worktrees/skill-vault-feat-formation/hao/scripts/hao wait <对方pane> --token <shortid> --mode file --timeout <T> --json`，然后结束本轮；后台命令返回后再继续。
3. 返回里 `status` 为 `done` 时，对方的答复在 `tail`（或 `summary`）。`exit 4` 是超时：用 `herdr pane read <对方pane>` 看对方屏幕，再决定下一步，**不要直接重派**。
4. 不要在前台等待超过 100 秒。不要用 `--wake`。

**给技术负责人**

- 交付门禁看产物：在指定 worktree 里自己重跑任务卡引用的验收命令，看提交范围，主检出 `git -C /Users/spoon/Code/skill-vault status --porcelain` 必须为空。不采信交付单里的自我评价。
- **评审包**：G2 通过后准备，内容是送审单 + 改动范围（分支 `feat/hao-formation-v7`、提交范围、涉及的文件）+ 方案里对应的验收标准。协调者会把它原样转给评审角色。
- 评审角色的必须修改项，每一条变成一张任务卡（引用该项，写明位置、风险、建议修法）派给工作者，修完过 G2，然后告诉协调者可以复审。同一道专项门第二次仍不过，停下来向协调者报告（由架构师裁决）。
- 不通过就写一张新任务卡退回，写明哪条标准没过、观察到的与期望的各是什么。同一个任务退回两次，停下来向协调者报告。
- 全部通过后把任务表的状态改为 done，回复协调者“清单执行完毕”，附送审单（结论 / 证据 / 风险 / 拿不准，12 行以内）。

**给架构师**

- 所有回复不超过 15 行，结论先行。裁决只有两种：`通过`，或 `退回` + 缺口清单（引用验收标准的编号）。
- 方案写在本文件“方案与验收标准”一节（80 行以内）：设计 / 门禁计划（这一轮必须有 `auditor` 专项门）/ 验收标准（编号；可机检的带命令）/ 风险 / 不做。回复只给文件路径和摘要。

**给评审角色（auditor）**

- 自己读 diff、自己跑命令（`git -C /Users/spoon/Code/.worktrees/skill-vault-v7 show/diff/log`），不采信送审单里的自评。不改任何文件。
- 裁决不超过 15 行，只有两种：`通过`，或 `必须修改项`——每项写明位置（文件与函数）、风险（能造成什么）、建议的修法。只列真正必须改的，风格与命名不列。

## 方案与验收标准

（架构师写）

## 任务清单

（技术负责人写）

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-01 03:15 | G0 需求确认 | 确认 | quill 代人确认 |
