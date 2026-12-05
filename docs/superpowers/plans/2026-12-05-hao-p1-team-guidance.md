# hao P1：场景引导与角色锚定（2026-12-05）

> 分支 `feat/hao-p1-team-guidance`（从 main `e8271af` 切出，已含 #20），worktree `/Users/spoon/Code/.worktrees/skill-vault-p1`。不 push 到 main、不合并 PR；合并由人决定。

## 需求说明

- **目标**：P1 四块——①场景→形态决策表；②角色锚点注入；③compact 3-pane 编队；④角色禁区。让用户按场景被引导组队，并让 agent 在长会话里不忘角色、不越权。
- **范围内**：`hao/references/workflow.md`、`hao/SKILL.md`、`hao/references/roles.md`、`hao/scripts/hao`（`build_prompt`）、`hao/scripts/names.py`（如需）、对应测试与文档。
- **范围外**：P2（快照、status --machine、跨机纳管）、P3（独立薄 skill）、P4（事件订阅，已否决）。
- **约束**：只用标准库；不记录 agent 使用的模型；不做流水线命令；不按任务 id 自动拼历史上下文；运行时零残留；不带角色时行为逐字节不变。
- **已定事项**：
  - 角色锚点是**每次 `hao ask` 派活时由 `build_prompt` 注入一次**（约 30 token），不是每轮对话注入；缓解长会话角色遗忘，不根治。
  - compact 编队是 3 槽：`coordinator`（协调者兼技术负责人，角色 `techlead`）、`architect`（角色 `architect`）、`worker`（角色 `developer`），解决“协调者与技术负责人同 pane 时 `hao formation` 拒绝重复 pane”的问题。
  - 角色禁区写进 `roles.md` 每个角色（“绝不做什么”），供锚点注入和交付门禁参考。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-p1`，分支 `feat/hao-p1-team-guidance`。所有读写用绝对路径。**不要碰主检出，不要 push，不要合并。**

## 协作规则

（开工后不改）

hao 的调用方式：`python3 /Users/spoon/.claude/skills/hao/scripts/hao <命令>`。用法见 `/Users/spoon/.claude/skills/hao/SKILL.md`，流程见同目录 `references/workflow.md`。技术负责人兼任协调者，直接和人沟通。

| 位置 | 名字 | pane |
|---|---|---|
| 架构师 | orion | `w2:pFC` |
| 技术负责人兼协调者 | quill | `w2:p1` |
| 开发者 | verse | `w2:p9` |

**等待（要等别人的角色都适用）**

1. 派活：`python3 /Users/spoon/.claude/skills/hao/scripts/hao ask <对方pane> "<任务>" --mode file --max-lines <N> --timeout <T> --json`，记下返回的 `shortid`。
2. 紧接着用 Bash 工具的**后台执行**（`run_in_background: true`）运行：`python3 /Users/spoon/.claude/skills/hao/scripts/hao wait <对方pane> --token <shortid> --mode file --timeout <T> --json`，然后结束本轮；后台命令返回后再继续。
3. 返回里 `status` 为 `done` 时，对方的答复在 `tail`（或 `summary`）。`exit 4` 是超时：用 `herdr pane read <对方pane>` 看对方屏幕，再决定下一步，**不要直接重派**。
4. 不要在前台等待超过 100 秒。不要用 `--wake`。

**给开发者**：只接技术负责人的任务卡；只改任务卡列出的文件；每处改动先有失败的测试再改代码；交付单写明改了什么、跑过的命令与输出、commit 哈希、未完成和拿不准的地方。

**给架构师**：所有回复不超过 15 行，结论先行。方案写在本文件“方案与验收标准”一节（80 行以内）。回复只给文件路径和摘要。

## 方案与验收标准

（架构师写）

## 任务清单

（技术负责人写）

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-05 | G0 需求确认 | 确认 | 用户拍板 P1 推进；#20 已合并 |
