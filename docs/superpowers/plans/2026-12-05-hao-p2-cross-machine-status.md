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

### 1. 在线/离线成员快照与跨机项目聚合（实时计算，不存储）

- **双维度键**：**聚合键 = `workspace name`（项目名）**，把本机与远端同名 workspace 视为同一项目组；**隔离键 = `(machine, pane_id)`**（本机为 `None`/展示 `"local"`，远端为 profile 名），避免不同机器同名 `w1:p1` 误 join。
- **共享判定 `_member_presence(label, ag)`**：按 `HAO_LABEL_RE` 取预期名 `expected`，比对同机 `ag`（`st = ag.get("agent_status")`）：`ag is None` 或 `st in ("exited", "closed")` → `offline`；活跃且（`expected is None` 或 `ag.get("name") == expected`）→ `online`；活跃且 `expected` 非空但 `ag.get("name") != expected` → `unadopted`。
- **CLI 扩展（向后兼容）**：
  - `hao list [WORKSPACE] [--workspace W] [--machine M] [--status] [--all-machines] [--project NAME] [--json]`：不带新参数保持 1 跳、输出逐字节不变；`--machine` 与 `--all-machines` 互斥（exit 2）。
  - 单机 `--status`：补 1 次 `agent list`（本地 **2 跳**、指定 `--machine` 含预检 **3 跳**），按 `(machine, pane_id)` join，每条增 `presence`/`agent_status`/`agent_name`；`agent list` 失败按 `herdr_error_rc(..., 8)` 报错。
  - 跨机聚合 `--all-machines`（可选 `--project NAME`，默认取本机当前 `HERDR_WORKSPACE_ID` 对应的 `workspace name`）：先本地 1 次 `herdr machine list --json` 仅取 `enabled` profile，再用标准库 `ThreadPoolExecutor` **并发**查本机 + 各远端。单机按两级短路剪枝：① `workspace list` 匹配 `name == project`（无同名则 **1 跳即停**）；② `pane list --workspace <ws_id>` 滤 `hao-` pane（无则 **2 跳即停**）；③ 有 `--status` 再查 `agent list`（最多 **3 跳**，跳过冗余 `machine status` 预检）。单机不可达不阻断全局，记入 `unreachable`（stderr 警告，全失败才 exit 8）。
  - 输出格式：`--all-machines` JSON 为 `{"project": str, "panes": [{"project", "machine", "workspace_id", "pane_id", "label", "role", "tier", "agent", "agent_name"?, "agent_status"?, "presence"?, "cwd"}], "unreachable": [{"machine", "error", "exit"}]}`；文本列为 `project machine pane_id label role tier [presence agent_status]`。
- **`hao status`**：复用已有 `agent get` + `pane get`（**0 额外往返**），JSON 增 `"presence"` 与 `"machine"`（本机 `"local"`），`--text` 追加 `presence`。全程内存计算、零落盘。

### 2. `status --machine` 与跨机隔离

- **CLI 与透传**（`cmd_status(target, text_mode=False, machine=None)`、`build_parser` 约 2234 行）：给 `status` 加 `--machine`（复用 `main()` `_machine_preflight`，exit 7/8）；`machine` 非空且省略 `target` 返回 `fail(2, "target required when --machine is set")`；跨机往返 pane id **3 跳**、label **4 跳**、agent 名 **5 跳**；`suspected_missing_done` 的 `next` 与文本提示带 `--machine <m>`。
- **跳过本地 `ps`**：`machine` 非空时，`cmd_status:1671,1691` 跳过 `pane_processes`/`pane_waiters`（返回空）；`cmd_stop:1204` 同样跳过 `pane_processes`（`procs = []`）。
- **台账按 `(machine, target)` 过滤**：`Ledger.running_for`/`cancelled_for`（`ledger.py:162–202`）与 `_status_tasks`（`hao:1591`）按 `(rec.get("machine") or None) == (machine or None)` 过滤（兼容无 `machine` 键旧记录）；`cmd_ask:832`、`cmd_stop:1223`、`cmd_status:1701` 透传 `machine`，`cmd_done` 保持 `None`。

### 3. 跨机纳管指南

- 新建 `hao/references/remote.md`（约 50 行）：① 约定“跨机同名 workspace = 同项目组”；② 前置条件（远端跑兼容 `herdr server`、人完成 `herdr machine add` 与 SSH 认证、`hao doctor --machine <m>` 自检）；③ `herdr --machine <m>` 建同名 workspace/pane 与 `agent start`；④ 用 `hao list --all-machines --status`/`status --machine`/`say --machine` 纳管；⑤ 限制——跨机 `ask`/`wait` 仅走 `--text-only`，`status --machine` 不报远端进程，且**本机无远程 profile，仅桩验证**。
- `hao/README.md` 原行内联补 `--status`/`--all-machines`/`--project`/`--machine` 与 `remote.md` 引用（保 ≤ 200 行）；`SKILL.md` 与 `protocol.md` 同步 schema 与 `protocol.md:52` 风险更新。

### 验收标准

1. **P2-1 快照与跨机项目聚合（机检）**：单机 `list --status`（2 跳）与不带新参数（1 跳逐字节不变）正确；`list --all-machines --status` 按 `workspace name` 聚合本机+多台远端（含不同机器同名 `w1:p1`），正确标出 `machine`/`presence`；无同名 workspace 1 跳短路、无 `hao-` pane 2 跳短路；单台远端不可达降级进 `unreachable`；`--machine` 与 `--all-machines` 同传 exit 2；零落盘；`status` 返回 `presence`（0 额外往返）。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p2/tests/hao && python3 -m unittest test_presence_and_status_machine -v`
2. **P2-2 `status --machine`（机检）**：透传 `machine`（3/4/5 跳）、未知 exit 7、不可达 exit 8、省略 target（设 `HERDR_PANE_ID`）exit 2、`next` 带 `--machine`；纳入 `test_presence_and_status_machine.py`。
3. **P2-3 跨机 `ps` 跳过与台账隔离（机检）**：`status`/`stop --machine` 不调本地 `pane_processes`/`pane_waiters`；`running_for`/`cancelled_for`/`_status_tasks`/`cmd_ask`/`cmd_stop` 按 `(machine, target)` 隔离本地与远端 `w1:p1`；纳入 `test_presence_and_status_machine.py`。
4. **P2-4 全量回归与文档守卫（机检）**：全量单测、离线 `PATH`、`test_doc_commands`、`test_phase_d9`、覆盖率 ≥93%、`hao/README.md` ≤200 行全过。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p2/tests/hao && python3 -m unittest discover -s . -p 'test_*.py' < /dev/null && python3 -m unittest test_doc_commands test_phase_d9 && wc -l /Users/spoon/Code/.worktrees/skill-vault-p2/hao/README.md`
5. **P2-5 跨机文档核对（人工）**：`remote.md`/`protocol.md`/`README.md`/`SKILL.md` 与实现一致，写清同名 workspace 约定、`ask/wait` 限制与“仅桩验证”。

### 风险

1. **仅桩验证无真机回归**：本机 `herdr machine list --json` 为空，真实远程 `workspace list`/`machine list --json` 字段名与延迟未实测，需兼容 `id`/`workspace_id`、`label`/`id` 并待有远程机器时补冒烟测试。
2. **慢机拖尾与 `README.md` 200 行上限**：并发遍历最坏受 `HERDR_TIMEOUT_DEFAULT`（20s）约束，需允许单机超时降级进 `unreachable`；新增 4 个 flag 须在 `hao/README.md` 原行内联补齐保 ≤200 行。

### 不做

- 不持久化快照/缓存文件、不做后台轮询或事件订阅（P4 已否决）；
- 不做跨机 `file` 模式/`done`/`--wake` 完成通道，不做全自动远端建队/provision（归 P3 独立薄 skill）；
- 不通过 SSH 探测远端进程树（`status --machine` 的 `processes`/`waiters` 保持为空）。

## 任务清单

按依赖 T1（快照与聚合）→ T2（status --machine 与隔离）→ T3（文档）。

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|
| T1 | 在线/离线快照与跨机项目聚合 | `hao/scripts/hao`（`_member_presence`、`cmd_list`、`build_parser`）、`tests/hao/test_presence_and_status_machine.py` | P2-1 | done | feat/hao-p2-cross-machine-status | 0 |
| T2 | `status --machine` 与跨机隔离 | `hao/scripts/hao`（`cmd_status`、`cmd_stop`、`cmd_ask`）、`hao/scripts/ledger.py`、测试 | P2-2、P2-3 | done | feat/hao-p2-cross-machine-status | 0 |
| T3 | 跨机纳管指南文档 | `hao/references/remote.md`、`hao/README.md`、`hao/SKILL.md`、`hao/references/protocol.md` | P2-4、P2-5 | done | feat/hao-p2-cross-machine-status | 0 |

### 任务卡 T1 —— 在线/离线快照与跨机项目聚合

- **目标**：①共享判定 `_member_presence(label, ag)`：从 label 取预期名 expected，比对同机 agent——`ag is None` 或 `st in ("exited","closed")` → `offline`；活跃且（expected 为空或 `ag.name == expected`）→ `online`；活跃且 expected 非空但 `ag.name != expected` → `unadopted`。②`hao list` 加 `--status`（单机 2 跳、指定 --machine 含预检 3 跳，按 `(machine, pane_id)` join 增 `presence`/`agent_status`/`agent_name`，不带新参数逐字节不变）。③加 `--all-machines`（可选 `--project NAME`，默认取当前 workspace 名）：先 `herdr machine list --json` 取 enabled profile，用 `ThreadPoolExecutor` 并发查本机+各远端；单机两级短路（workspace list 无同名项目 1 跳停、pane list 无 hao- pane 2 跳停、带 --status 再 agent list 最多 3 跳，跳过冗余预检）；单机不可达进 `unreachable`（全失败才 exit 8）。`--machine` 与 `--all-machines` 互斥 exit 2。④`hao status` 复用现有 agent get+pane get，JSON 增 `presence` 与 `machine`（本机 `"local"`），0 额外往返。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-p2`，分支 `feat/hao-p2-cross-machine-status`。所有读写用绝对路径。
- **改动范围**：`hao/scripts/hao`（只动 `_member_presence`、`cmd_list`、`build_parser` 的 list/status 条目）、新增 `tests/hao/test_presence_and_status_machine.py`（T1、T2 共用）。不改 `cmd_ask`/`cmd_stop`/ledger。
- **输出格式**：`--all-machines` JSON 为 `{"project": str, "panes": [{"project","machine","workspace_id","pane_id","label","role","tier","agent","agent_name"?,"agent_status"?,"presence"?,"cwd"}], "unreachable":[{"machine","error","exit"}]}`；文本列 `project machine pane_id label role tier [presence agent_status]`。
- **步骤（测试先行）**：先写测试（桩 run_herdr，多机多 workspace，含不同机器同名 `w1:p1`、无同名项目短路、无 hao- pane 短路、单台不可达降级、`--machine`+`--all-machines` 互斥、不带新参数逐字节不变），跑 FAIL；改代码；跑 PASS。
- **验收（P2-1）**：`cd tests/hao && python3 -m unittest test_presence_and_status_machine -v` 通过。
- **提交**：一个 commit，第一行 `feat(hao): member presence and cross-machine project aggregation`，末尾 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- **超时**：900 秒。**交付单**（≤20 行）：三态判定、CLI 新参数、遍历与剪枝怎么做、输出格式、测试数、commit 哈希、拿不准。

### 任务卡 T2 —— `status --machine` 与跨机隔离

- **目标**：①`status` 加 `--machine`（复用 main() 预检，exit 7/8），省略 target 时 `fail(2, "target required when --machine is set")`；machine 透传给 `_resolve_target_ex`/`agent get`/`pane get`；`suspected_missing_done` 的 `next` 带 `--machine`。②跨机时 `cmd_status`/`cmd_stop` 跳过本地 `pane_processes`/`pane_waiters`（返回空）。③`Ledger.running_for`/`cancelled_for`/`_status_tasks` 增加 `machine` 参数并按 `(rec.get("machine") or None) == (machine or None)` 过滤（兼容无 machine 键旧记录归本地）；`cmd_ask`/`cmd_stop`/`cmd_status` 透传 machine，`cmd_done` 保持 None。
- **工作目录与分支**：同 T1。
- **改动范围**：`hao/scripts/hao`（`cmd_status`、`cmd_stop`、`cmd_ask`）、`hao/scripts/ledger.py`、`tests/hao/test_presence_and_status_machine.py`。
- **步骤（测试先行）**：先写测试（透传 3/4/5 跳、未知 exit 7、不可达 exit 8、省略 target exit 2、跨机跳过 ps、台账按 machine 隔离本地与远端 `w1:p1`），跑 FAIL；改代码；跑 PASS。
- **验收（P2-2、P2-3）**：`cd tests/hao && python3 -m unittest test_presence_and_status_machine -v` 通过。
- **提交**：一个 commit，第一行 `feat(hao): status --machine and cross-machine task isolation`，末尾同 T1。
- **超时**：900 秒。**交付单**（≤20 行）：CLI 变化、跳过哪些本地行为、台账过滤怎么做、测试数、commit 哈希、拿不准。

### 任务卡 T3 —— 跨机纳管指南文档

- **目标**：新建 `hao/references/remote.md`（约 50 行）：①约定“跨机同名 workspace = 同项目组”；②前置条件（远端跑兼容 herdr server、人完成 machine add 与 SSH 认证、`hao doctor --machine <m>` 自检）；③`herdr --machine <m>` 建同名 workspace/pane 与 agent start；④用 `hao list --all-machines --status`/`status --machine`/`say --machine` 纳管；⑤限制（跨机 `ask`/`wait` 仅 `--text-only`，`status --machine` 不报远端进程，本机无远程 profile 仅桩验证）。`hao/README.md` 原行内联补 `--status`/`--all-machines`/`--project`/`--machine` 与 remote.md 引用（保 ≤200 行）；`SKILL.md` 与 `protocol.md` 同步 schema 与 protocol.md:52 风险更新。
- **工作目录与分支**：同 T1。
- **改动范围**：`hao/references/remote.md`、`hao/README.md`、`hao/SKILL.md`、`hao/references/protocol.md`。不改代码。
- **验收（P2-4、P2-5）**：`cd tests/hao && python3 -m unittest test_doc_commands test_phase_d9` 通过；全量单测两种模式、覆盖率 ≥93%；`wc -l hao/README.md` ≤ 200；文档写清同名 workspace 约定、ask/wait 限制、仅桩验证。
- **提交**：一个 commit，第一行 `docs(hao): cross-machine remote guide and schema`，末尾同 T1。
- **超时**：600 秒。**交付单**（≤20 行）：各文档改了什么、README 行数、验收输出、commit 哈希、拿不准。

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
| 2026-12-05 | G1 方案门禁（P2） | 通过 | orion：方案全覆盖、可机检、顺序合理、无扩范围。提示：T1 目标④改 cmd_status 增 presence/machine 需放行 cmd_status（已放行），并在 T1 单测补“零快照文件落盘”断言 |
| 2026-12-05 | G2 交付门禁 T1 | 通过 | quill 重跑：test_presence_and_status_machine 16 个全过（三态、跨机同名 w1:p1 聚合、两级短路、不可达降级、互斥零调用、零快照落盘、status 0 额外往返）；test_phase_d9 因新 flag 未入 README 而失败，属预期依赖（T3 补）。提交 ca50a52 |
| 2026-12-05 | G2 交付门禁 T2 | 通过 | quill 重跑：test_presence_and_status_machine 29 个全过（status --machine 透传 3/4/5 跳、exit 7/8/2、跨机跳过 ps、台账 running/cancelled/_status_tasks 按 machine 隔离）；running_for/cancelled_for 签名均加 machine。提交 ddc55c7。verse 指出 wait 未传 machine 给 running_for，与方案“跨机 ask/wait 仅 text-only”一致，不算缺陷 |
| 2026-12-05 | G2 交付门禁 T3 | 通过 | quill 重跑：remote.md 约定与限制正确；README 恰 200 行、flag 补齐、test_phase_d9 转绿；全量 629 个两种模式全过；覆盖率 93.4%（_machine_snapshot 从误报 1/43 修到 37/43）；集成 OK。verse 顺带修复覆盖率工具的线程覆盖（sys.settrace 不覆盖线程池，补 threading.settrace），属必要工具修正，已核实 |
| 2026-12-05 | G3 终审（P2） | 通过 | orion：三态与跨机聚合正确（同名 w1:p1 不误 join）、CLI 互斥两层成立、不带新参数逐字节不变、status --machine 与台账隔离成立、文档一致且写清限制、覆盖率工具的 threading.settrace 只消除线程盲区不改测量语义。整个 PR（11 个文件）可交付 |
| 2026-12-05 | G4 验收 | 待人 | quill 推送并把 #22 转为正式 PR，等用户合并；之后启动 P3（独立薄 skill）方案 |
