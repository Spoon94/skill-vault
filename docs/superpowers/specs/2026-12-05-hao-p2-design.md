# hao P2 设计：跨机状态与成员快照

> 状态：**方案评审中，未实施**（2026-12-05）。本文件只含 orion 的方案与验收标准，供用户审核；批准后再拆卡实施。
> 目标：在线/离线成员快照、`status --machine`、跨机纳管指南。

## 为什么做：跨机状态解决什么问题

团队成员分布在多台机器上时，“感知成员状态”这件事在多机环境下会直接出错。现状有三个具体问题：

1. **`hao status` 根本看不了远端**：它没有 `--machine`，想看另一台机器上某个成员的状态，只能退回 `herdr --machine <profile> agent get <pane>`（和 `say` 之前的毛病一样）。
2. **本地和远端可能有同名的 pane，会串台**：herdr 的 pane id 各机器自编，本地有 `w2:p9`，远端也可以有 `w2:p9`。而任务台账按 pane id 存，`running_for`/`_status_tasks` 读时不按机器过滤——查远端 `w2:p9` 可能把本地 verse 的任务列出来；无 token 的 `hao done` 按 pane 找“最新 running 任务”，不过滤机器就会把远端的任务标到本地 verse 头上，或反过来。
3. **跨机时还会误扫、误杀本机进程**：`status`/`stop` 会扫本机的 `pane_processes`，目标 pane id 恰好和本机某个 pane 相同时，扫的是本机那个毫不相干的进程树，`stop --orphans` 甚至可能误杀。

**与快照的关系**：快照（`presence`）回答“这个成员**在不在线**”，跨机状态回答“这个成员**在哪台机器上、查它时会不会和本机同名 pane 搞混**”。多机组队时这两块必须一起做，否则“感知成员状态”在多机环境下就是错的。orion 的方案把三件事一起收掉：`status` 加 `--machine`（能看）、台账按 `machine` 过滤（不看错）、跨机跳过本地 `ps`（不误杀）。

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
