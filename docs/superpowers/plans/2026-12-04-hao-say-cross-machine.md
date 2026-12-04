# hao say 支持跨机器（2026-12-04）

> 分支 `feat/hao-say-cross-machine`（从 main `363ee58` 切出），worktree `/Users/spoon/Code/.worktrees/skill-vault-say`。不 push 到 main、不合并 PR；合并由人决定。

## 需求说明

- **目标**：`hao say <target> "<text>"` 能像其它命令一样用 `--machine` 把消息发到另一台机器上的 pane。现在 `say` 没有 `--machine`（报 `unrecognized arguments`），只能改用 `herdr --machine <profile> agent prompt …`。
- **范围内**：`hao/scripts/hao` 的 `cmd_say` 与 `say` 的解析器；对应的测试和文档。顺带判断 `hao status <target>` 是否有同样的缺口（它也面向 pane，也没有 `--machine`）。
- **范围外**：`ask` / `wait` 的跨机器完成通道（对端要能运行调用方的 hao 和台账，是另一个问题）；`done` / `cancel` / `abort` / `result` / `clean`（只读写本地台账，不面向 pane）。
- **约束**：只用标准库；不带 `--machine` 时现有行为逐字节不变；错误码沿用现有约定（未知 machine exit 7，herdr 不可达 exit 8）；远端机器不需要安装 hao。
- **已定事项**：用户对方案的三条要求——简单、兼容性强、性能好。现有机制：`run_herdr(args, machine)` 给 herdr 命令加 `--machine` 前缀；`_resolve_target_ex(target, machine)` 已能按远端的 pane 列表和 agent 列表解析 label 或 agent 名。
- **验证条件**：这台机器没有保存任何远程机器（`herdr machine list --json` 为空），真机的跨机验证做不了，只能用桩；文档里要如实写明。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-say`，分支 `feat/hao-say-cross-machine`。所有读写用绝对路径。**不要碰主检出 `/Users/spoon/Code/skill-vault`，不要 push，不要合并。**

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

**给架构师**：所有回复不超过 15 行，结论先行。方案写在本文件“方案与验收标准”一节（80 行以内）：设计 / 验收标准（编号；可机检的带命令）/ 风险 / 不做。回复只给文件路径和摘要。

## 方案与验收标准

（架构师写）

## 任务清单

（技术负责人写）

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-04 | G0 需求确认 | 确认 | 用户直接下达：say 不支持跨机；要架构师出方案，要求简单、兼容性强、性能好。协调者按原话整理，同时把核对到的现状写进需求说明（say 与 status 没有 --machine；本机没有保存远程机器，只能用桩验证） |
| 2026-12-04 | 步骤1 方案（第 1 次派发） | 失败，已重派 | orion（Antigravity + Gemini 4 Neon）收到任务后立刻报 `FAILED_PRECONDITION (code 400): User location is not supported for the API use`，没有产出；文件模式的等待认不出这种失败，等满 900 秒。用一句“只回答：就绪”重试 15 秒成功，判断为间歇性错误。重派时超时压到 480 秒，并在头 60 秒盯屏幕上的报错 |
