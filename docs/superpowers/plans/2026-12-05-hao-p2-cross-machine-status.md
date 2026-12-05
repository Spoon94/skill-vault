# hao P2：跨机状态与成员快照（2026-12-05）

> 分支 `feat/hao-p2-cross-machine-status`（从 main `e8271af` 切出），worktree `/Users/spoon/Code/.worktrees/skill-vault-p2`。不 push 到 main、不合并 PR；合并由人决定。
> **流程**：orion 出方案 → 报用户审核 → 批准后拆卡实施 → 验收 → 终审 → 开 PR。

## 需求说明

- **目标**：P2 三块——①在线/离线成员快照；②`hao status <target>` 支持 `--machine`；③跨机纳管指南。
- **范围内**：`hao/scripts/hao`（`cmd_status`、`cmd_list`、跨机过滤）、`hao/scripts/ledger.py`（按 machine 过滤）、文档与测试。
- **范围外**：P3（独立薄 skill）、P4（事件订阅，已否决）；全自动远端 provision。
- **约束**：只用标准库；快照**不存储**（调用时实时比对 herdr 的 `pane list` + `agent list`，零残留）；不带 `--machine` 时行为逐字节不变；错误码沿用现有约定（未知 machine exit 7，herdr 不可达 exit 8）。
- **已定事项**：
  - 快照是调用 `hao list`/`status` 时实时算出 online/offline/unadopted，**没有任何快照文件落盘**。
  - `status --machine` 省略 target 时 exit 2（防误发/误查远端同名 pane），与 say 一致。
  - `status`/`stop` 跨机时要跳过本地 `ps` 进程扫描（`pane_processes`/`pane_waiters` 是本机的，跨机无意义）；`running_for`/`cancelled_for`/`_status_tasks` 要按 `machine` 过滤，避免远端 `w1:p1` 与本地 `w1:p1` 串台。
  - 本机没有保存任何远程 machine，跨机路径只能用桩验证，文档如实写。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-p2`，分支 `feat/hao-p2-cross-machine-status`。所有读写用绝对路径。**不要碰主检出，不要 push，不要合并。**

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
| 2026-12-05 | G0 需求确认 | 确认 | 用户拍板 P2 推进（P1 已完成，#21 待合并） |
