# P3：独立薄技能——自动组建团队与远程纳管（2026-12-05）

> 分支 `feat/team-forge-skill`（从 main `8b9bdfb` 切出），worktree `/Users/spoon/Code/.worktrees/skill-vault-p3`。不 push 到 main、不合并 PR；合并由人决定。
> **流程**：orion 出方案 → 报用户审核 → 批准后拆卡实施 → 验收 → 终审 → 开 PR。
> **这是一个独立于 hao 的薄技能**，不污染 hao 核心 CLI。

## 需求说明

- **目标**：按 orion 建议，把“自动选模型建队 + 全自动远端 provision”做成**独立的薄技能**，帮用户按场景自动组建团队（含 agent CLI 类型、模型类型），并在需要时帮用户在远程机器上建工作区/agent 并纳入团队管理。
- **范围内**：在 skill-vault 里新建一个技能目录（名字由 orion 定），含 `SKILL.md` 与必要的脚本/参考文档；不改动 `hao/`。
- **范围外**：P4（事件订阅，已否决）；hao 核心 CLI 的改动；不经用户确认的远程资源创建。
- **约束**：只用标准库；**不硬编码 24 种 CLI 的模型参数**（模型选择要可扩展）；远程 provision 涉及在用户远程机器上创建资源，必须**先经用户确认**，且**人做 SSH 认证**（agent 不代跑 `machine add`/`reconnect`）；不自动安装/启动远端 herdr server；保持零残留。
- **已定事项**：
  - 项目 = workspace name（跨机），成员 = 同名 workspace 下所有 agent。
  - 团队形态复用 hao 的编队数据（轻量 / compact / standard / 扩展 / 专项门禁），不重复造一套。
  - 与 hao 的边界：建 pane/启 agent 归 herdr，挂编队归 hao `formation`，本技能负责**引导与编排**（问用户、按场景推荐、调 herdr/hao 落地）。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-p3`，分支 `feat/team-forge-skill`。所有读写用绝对路径。**不要碰主检出，不要 push，不要合并。**

## 协作规则

（开工后不改）

hao 的调用方式：`python3 /Users/spoon/.claude/skills/hao/scripts/hao <命令>`。技术负责人兼任协调者，直接和人沟通。

| 位置 | 名字 | pane |
|---|---|---|
| 架构师 | orion | `w2:pFC` |
| 技术负责人兼协调者 | quill | `w2:p1` |
| 开发者 | verse | `w2:p9` |

**等待（要等别人的角色都适用）**

1. 派活：`python3 /Users/spoon/.claude/skills/hao/scripts/hao ask <对方pane> "<任务>" --mode file --max-lines <N> --timeout <T> --json`，记下返回的 `shortid`。
2. 紧接着用 Bash 工具的**后台执行**（`run_in_background: true`）运行 `hao wait <对方pane> --token <shortid> --mode file --timeout <T> --json`，结束本轮，后台返回后再继续。
3. `status` 为 `done` 时答复在 `tail`（或 `summary`）。`exit 4` 是超时：用 `herdr pane read <对方pane>` 看屏幕再决定，**不要直接重派**。
4. 不要在前台等待超过 100 秒。不要用 `--wake`。

**给开发者**：只接任务卡；只改卡上文件；每处改动先有失败的测试再改代码；交付单写明改动、命令与输出、commit 哈希、未完成、拿不准。

**给架构师**：回复不超过 15 行，结论先行。方案写在“方案与验收标准”一节（80 行以内），回复只给文件路径和摘要。

## 方案与验收标准

（架构师写）

## 任务清单

（技术负责人写）

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-05 | G0 需求确认 | 确认 | 用户拍板 P3 推进（P1、P2 已完成待合并；P3 按 orion 建议做成独立薄技能） |
