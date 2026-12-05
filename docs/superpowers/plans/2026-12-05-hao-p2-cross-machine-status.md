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

### 1. 在线/离线成员快照（实时计算，不存储）

- **共享判定 `_member_presence(label, ag)`**：从 `label` 提取预期名 `expected`（`HAO_LABEL_RE`），比对 live agent `ag`（`st = ag.get("agent_status")`）：
  - `offline`：`ag is None` 或 `st in ("exited", "closed")`；
  - `online`：`ag` 活跃且（`expected is None` 或 `ag.get("name") == expected`）；
  - `unadopted`：`ag` 活跃、`expected` 非空且 `ag.get("name") != expected`（待 `hao restore` 认领）。
- **`hao list [--status]`**（`cmd_list(..., with_status=False)`）：
  - 不带 `--status`：保持 1 次 `pane list`（跨机含预检 2 次），JSON 与 6 列文本输出逐字节不变（兼容既有单测）。
  - 带 `--status`：再调 1 次 `run_herdr(["agent", "list"], machine)`（本地共 **2 次**、跨机含 `machine status` 共 **3 次**），以 `pane_rows` 为左表按 `pane_id` 实时 join，每条新增 `"presence"`、`"agent_status"`、`"agent_name"`；文本末尾追加 `presence` 与 `agent_status`；`agent list` 失败直接按 `herdr_error_rc(..., 8)` 报错，不伪造 `offline`。
- **`hao status`**：已有 `agent get` + `pane get`，**0 次额外往返**，JSON 新增 `"presence"`，`--text` 的 `agent:` 行追加 `presence`。全程内存计算、零文件落盘。

### 2. `status --machine` 与跨机隔离

- **CLI 与透传**（`cmd_status(target, text_mode=False, machine=None)`、`build_parser` 约 2234 行）：给 `status` 加 `--machine`（复用 `main()` `_machine_preflight`，exit 7/8）；`machine` 非空且省略 `target` 时 `fail(2, "target required when --machine is set")`（禁回退本地 `HERDR_PANE_ID`）；`machine` 透传给 `_resolve_target_ex`、`agent get`、`pane get`。跨机往返（含预检）：pane id **3 次**、label **4 次**、agent 名 **5 次**。`suspected_missing_done` 的 `next` 与文本提示带 `--machine <m>`（本地保持不变）。
- **跳过本地 `ps` 扫描**：`machine` 非空时，`cmd_status`（约 1671/1691 行）跳过 `pane_processes`/`pane_waiters`，返回 `processes: {"count": 0, "items": []}` 与 `waiters: []`；`cmd_stop`（约 1204 行）同样跳过 `pane_processes`（`procs = []`），避免跨机误扫或误杀本地同名 `w1:p1` 进程。
- **台账按 `machine` 过滤**：`Ledger.running_for(target, machine=None)` / `cancelled_for(target, machine=None)`（`ledger.py:162–202`）与 `_status_tasks(pane, agent_status=None, machine=None)`（`hao:1591`）增加 `(rec.get("machine") or None) == (machine or None)`（兼容历史无 `machine` 键的本地记录）；`cmd_ask:832`、`cmd_stop:1223`、`cmd_status:1701` 透传 `machine`，`cmd_done` 保持 `machine=None`，彻底消除本地与远端 `w1:p1` 串台。

### 3. 跨机纳管指南

- **文档落点**：新建 `hao/references/remote.md`（约 45 行）；`hao/SKILL.md` 与 `hao/README.md` 内联引用（`README.md` 原行补 `list --status`、`status --machine` 保 ≤ 200 行）；`hao/references/protocol.md` 同步字段 schema、跨机隔离并更新第 52 行已解决的 `running_for` 残余风险。
- **内容**：① 前置条件（远端已跑兼容 `herdr server`、本机已 `herdr machine add` 并由人完成 SSH 认证，`hao doctor --machine <m>` 自检）；② 用 `herdr --machine <m>` 建 workspace/pane 与 `agent start`；③ 用 `hao formation`/`list --status`/`status`/`say`/`stop --machine <m>` 纳管；④ 限制与实话——远端不装 `hao`，跨机 `ask`/`wait` 仅能走 `--text-only`（`--mode file`/`done`/`--wake` 不可用），`status --machine` 不报远端进程，且**本机无远程 profile，仅桩验证**。

### 验收标准

1. **P2-1 在线/离线快照（机检）**：`list --status`（本地 2 跳、跨机 3 跳）正确返回 `online`/`offline`/`unadopted` 与 `agent_status`/`agent_name`，不创建任何快照文件；不带 `--status` 保持 1 跳逐字节不变；`status` 返回 `presence` 且不增往返。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p2/tests/hao && python3 -m unittest test_presence_and_status_machine -v`
2. **P2-2 `status --machine`（机检）**：透传 `machine`（3/4/5 跳）、未知 machine exit 7、不可达 exit 8、省略 target（设 `HERDR_PANE_ID`）exit 2、`next` 带 `--machine`；纳入 `test_presence_and_status_machine.py`。
3. **P2-3 跨机 `ps` 跳过与台账隔离（机检）**：`status`/`stop --machine` 不调 `pane_processes`/`pane_waiters`；`running_for`/`cancelled_for`/`_status_tasks`/`cmd_ask`/`cmd_stop` 按 `machine` 严格隔离本地与远端同名 `w1:p1`（历史无 `machine` 键记录归本地）；纳入 `test_presence_and_status_machine.py`。
4. **P2-4 全量回归与文档守卫（机检）**：全量单测、离线 `PATH`、`test_doc_commands`、`test_phase_d9`、覆盖率 ≥93%、`hao/README.md` ≤200 行全过。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p2/tests/hao && python3 -m unittest discover -s . -p 'test_*.py' < /dev/null && python3 -m unittest test_doc_commands test_phase_d9 && wc -l /Users/spoon/Code/.worktrees/skill-vault-p2/hao/README.md`
5. **P2-5 跨机文档核对（人工）**：`remote.md`、`protocol.md`、`README.md`、`SKILL.md` 与实现一致，写清 `ask/wait` 跨机限制与“仅桩验证”。

### 风险

1. **仅桩验证无真机回归**：本机 `herdr machine list --json` 为空，真实远程 `pane list`/`agent list`/`agent get` 延迟与报错格式未实测，需后续在有远程 profile 的环境补冒烟测试。
2. **`list --status` 跨 workspace 匹配**：`herdr agent list` 返回整机 agent 而 `pane list` 按 `--workspace` 过滤，join 必须以 `pane_rows` 为左表按 `pane_id` 匹配，避免把其它 workspace 的 agent 混入输出。
3. **`hao/README.md` 200 行上限**：新增 `--status`（`list`）与 `--machine`（`status`）须在原表格行内联补齐，避免突破 `test_phase_d9` 与 200 行约束。

### 不做

- 不持久化快照文件、不做后台轮询或事件订阅（P4 已否决）；
- 不做跨机 `file` 模式/`done`/`--wake` 完成通道，不做全自动远端建队/provision（归 P3 独立薄 skill）；
- 不通过 SSH 探测远端进程树（`status --machine` 的 `processes`/`waiters` 保持为空）。

## 任务清单

（技术负责人写）

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-05 | G0 需求确认 | 确认 | 用户拍板 P2 推进（P1 已完成，#21 待合并） |

## 补充硬约定（2026-12-05 用户确认）：项目 = workspace name（跨机）

用户明确：本机和远程机器 **workspace name 相同即同一个项目组**，该 workspace 下的所有 agent 都是这个项目的成员。

- **项目边界 = workspace name（跨机器），不是机器。** 本机 `skill-vault` 与远端 `skill-vault` 是同一个项目组。
- **成员 = 所有机器上该 workspace name 下的 pane/agent**，本机 `w2:p9` 与远端 `w1:p3` 可同属一个项目组。
- **快照与成员列表必须按项目名（workspace name）跨机聚合**：`hao list --status`/`hao status` 要能把“这个项目在所有机器上的成员”一起列出，每条标出机器与在不在线。
- **跨机隔离用 `(machine, pane_id)` 区分同名 pane，但聚合用 `workspace name`**：同项目里不同机器 pane id 相同是常态，不能只按 pane id join。
- 快照仍**不存储**，调用时现算；需要评估跨机遍历各机器的成本。
