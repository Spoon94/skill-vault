# hao P2 设计：跨机状态与成员快照（按项目名聚合）

> 状态：**方案评审中，未实施**（2026-12-05 修订）。本文件只含 orion 的方案与验收标准，供用户审核；批准后再拆卡实施。
> 目标：在线/离线成员快照（按 workspace name 跨机聚合）、`status --machine`、跨机纳管指南。
> 硬约定：本机和远程机器 **workspace name 相同即同一个项目组**，成员按项目名跨机聚合。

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
