# hao 读取策略、角色名与残留进程 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 消除 `hao wait` 对"界面在动"的 pane 的读取（来回滚动的根源），角色名里禁止连字符，并让 `hao status` / `hao stop` 能看见并结束 agent 遗留的子进程。

**Architecture:** 等待内核加一道“读取闸门”：对端 working/blocked 时一律不读屏，只用 `agent wait`；对端收尾后只在状态变化时读一次，之后每 2 秒最多一次且仅当 pane 内容静止（`pane get` 的 `revision` 两次采样不变）。角色名正则改为 `^[a-z]{7,20}$`，11 个带连字符的角色改名。新增按 `HERDR_PANE_ID` 归属的进程扫描（macOS 用 `ps -E`，Linux 读 `/proc`），`hao status <pane>` 列出该 pane 上的进程与等待它的 hao 进程，`hao stop` 新增 `--waits`、`--orphans`。

**Tech Stack:** Python 3.9+ 标准库；unittest；`tests/hao/live/run_live.py`；herdr CLI；macOS `ps`、Linux `/proc`。

**Spec:** 复现记录与取舍见本文“背景”；角色编队的设计见 `2026-11-30-hao-formation-design.md`。

**分工:** quill 复现、出计划、用计数垫片验收；verse 落地 Round F–H。分支 `fix/hao-pane-reads-residue-roles`，从 `feat/hao-formation` 切出，worktree `/Users/spoon/Code/.worktrees/skill-vault-fixes`。

## Global Constraints

- 与上一份计划的约束相同：只用标准库；hao 留在 skill 内；运行时零残留；不做流水线命令。
- 每次 `hao wait` 都必须带 `--timeout`；前台等待不超过工具超时。
- 所有改动先有失败的测试，再改代码；每个 Task 一个 commit。
- 真机套件由 quill 跑；verse 只新增场景不运行（现在有别的 agent 在用这台 herdr）。

## 背景：复现记录（quill，2026-12-02）

用 herdr 计数垫片（PATH 里放一个记录参数再转发的 `herdr`）测一个 sentinel 模式的等待方对工作者 pane 的读取：

```
第 10 秒  pane wait-output   对端仍 working：每 10 秒一次的低频回退读了它
第 22 秒  pane wait-output   对端收尾
第 23–29 秒 pane read --lines 200 与 pane wait-output 交替，每秒各一次
```

静态的 pane 读多少次都不跳（对空闲 pane 采样 60 秒，`scroll.offset_from_bottom` 始终为 0）；界面在动时，每次 `pane read --lines N`（herdr 会收集应用历史再恢复视口）都是一次“翻上去再翻回来”。PR #11 只降低了频率；Round B/E 为认折行哨兵加的立即尾扫又把它提高到每秒一次。另一位用户的定位报告也指出残留的后台命令让界面持续刷新、等待方持续读取。

## Review Focus

1. 对端 `working` 但 herdr 的状态滞后（答案已出、状态 1.7–2.5 秒后才变）：闸门不能让检出变慢到超过这个滞后加一轮（Task F1）。
2. `pane get` 失败或 `revision` 缺失：闸门按“允许读”处理，不能因为元数据取不到就永远不读（Task F1）。
3. 对端收尾后界面仍在动（后台任务的指示器）：本任务的超时之前不应有任何读取，但台账通道与结果文件照常完成（Task F1）。
4. 旧 label 里的连字符角色（`hao-osprey-tech-lead`）：`hao status` 显示 tier 为 null 而不是报错，`hao restore` 不崩（Task G1）。
5. `--orphans` 绝不能杀 agent 自己、pane 的根 shell、herdr 或 hao 自身；识别不出 agent 进程时拒绝而不是猜（Task H2）。

---

## Round F — 读取闸门（verse）

### Task F1: 等待内核只在“对端收尾且界面静止”时读屏

**Files:**
- Modify: `hao/scripts/waiting.py`（`_wait_unified` 的 sentinel 与 lifecycle 两个分支、`_wait_file`；新增 `_pane_revision`、`_pane_quiet`、`_ReadGate`）
- Test: `tests/hao/test_wait_scroll.py`（改期望）、`tests/hao/test_read_gate.py`（新建）

**Interfaces:**
- Produces:
  - `_pane_revision(pane, machine=None) -> int | None`：`herdr pane get <pane>` 的 `result.pane.revision`；取不到返回 None。
  - `_pane_quiet(pane, machine=None) -> bool`：间隔 0.4 秒取两次 `_pane_revision`，相等或任一为 None 返回 True。
  - `class _ReadGate`：`allow(status, seq, machine) -> bool`。规则：`status in ("working", "blocked")` → False；`seq` 与上次读屏时不同、或距上次读屏 ≥ `SETTLED_SCAN_INTERVAL`（2 秒）且 `_pane_quiet` → True；否则 False。`note_read(status, seq)` 记录读屏时的状态。`reset()`。
- 行为：
  - sentinel 模式快路径：working/blocked 时只做 `agent wait --timeout 2000`（删除每 10 秒的低频读取）；其余状态在闸门允许时才调用 `_sentinel_check`，命中 stale 或未命中时的 `_sentinel_scan_tail` 跟在同一次允许里（一轮最多一次 read + 一次 wait-output），循环末尾 `time.sleep(0.5)` 改为 `time.sleep(1)`。
  - sentinel 模式兜底：`agent wait --timeout 8000` 之后，只有闸门允许才 `_sentinel_scan_tail`；working/blocked 不读。
  - lifecycle 模式：`_sentinel_check` 与 `_sentinel_scan_tail` 同样受闸门约束；working 时靠 `agent wait 8000`。
  - `_wait_file`：已收尾对端的哨兵扫描只在闸门允许时做。
  - `_confirm_sentinel` 不变（它在命中之后，对端已收尾）。

- [ ] **Step 1: 改 `test_wait_scroll.py` 的期望**：对端 working 的 20 秒里，`pane read` 与 `pane wait-output` 的调用数都为 0（原来是 ≤ 2 次）；保持“settle 后 2 秒内能检出”的断言。
- [ ] **Step 2: 新建 `test_read_gate.py`**（桩 `run_herdr`，记录调用序列）：
  - `test_working_peer_is_never_read`；
  - `test_settled_peer_is_read_once_per_state_change`：状态 done、seq 不变 10 秒 → read + wait-output 各 1 次；
  - `test_settled_peer_is_reread_when_seq_changes`：seq 变化后再读一次；
  - `test_animating_settled_pane_is_not_read`：`pane get` 的 revision 每次不同 → 10 秒内 0 次 read；
  - `test_missing_revision_allows_read`：`pane get` 失败 → 每 2 秒读一次；
  - `test_wrapped_sentinel_still_found_within_3s`（沿用 `test_wait_settled_scan` 的用例，确认不超过 3 秒）；
  - `test_lifecycle_mode_reads_only_when_settled`。
- [ ] **Step 3: 运行** 确认新测试 FAIL、旧套件按预期受影响。
- [ ] **Step 4: 实现** 闸门并改三处调用点。
- [ ] **Step 5: 运行全部单元测试两种模式**、覆盖率 ≥ 93。提交：`perf(hao): never read a pane that is working or still changing`
- [ ] **Step 6: 真机场景（只新增）**：`wait_does_not_read_working_peer`——自己起的 pi 上派一个 `sleep 20` 的任务，另起一个用垫片计数的 `hao wait`，断言对端 working 期间 `pane read`/`wait-output` 为 0。

### Task F2: 文档

- [ ] `hao/README.md`“等待与结果”的 sentinel 行补“只在对方收尾且界面静止时读屏”；`SKILL.md` 约定里对应一句。提交：`docs(hao): document the read gate`

---

## Round G — 角色名禁止连字符（verse）

### Task G1: 正则与改名

**Files:**
- Modify: `hao/scripts/names.py`（`ROLE_RE = re.compile(r"^[a-z]{7,20}$")`；错误文案）
- Modify: `hao/references/roles.md`（改名；编队数据表的位置键 `tech-lead` → `techlead`）
- Modify: `hao/README.md`、`hao/SKILL.md`、`hao/references/workflow.md`、`hao/references/protocol.md` 中出现的旧角色名
- Test: `tests/hao/test_roles.py`、`tests/hao/test_formation_cmd.py`、golden 夹具与断言里的旧名

**Interfaces:**
- 新名（旧 → 新）：`product-manager` → `prodmanager`；`project-manager` → `projectmanager`；`tech-lead` → `techlead`；`ux-designer` → `uxdesigner`；`frontend-developer` → `frontenddeveloper`；`backend-developer` → `backenddeveloper`；`test-engineer` → `testengineer`；`devops-engineer` → `devopsengineer`；`data-engineer` → `dataengineer`；`prompt-engineer` → `promptengineer`；`memory-curator` → `memorycurator`；`doc-writer` → `docwriter`。
- `hao name <pane> <name> --role tech-lead` → exit 2，错误里列出可用角色并说明“角色名不含连字符”。
- 旧 label（`hao-osprey-tech-lead`）仍能解析出角色段，`tier_of` 返回 None；`hao restore` 不报错。

- [ ] **Step 1: 写失败的测试**：`test_role_names_have_no_hyphen`（遍历 `names.ROLES` 断言 `^[a-z]{7,20}$`）；`test_hyphenated_role_is_rejected`；`test_legacy_hyphenated_label_parses_with_null_tier`。
- [ ] **Step 2: 运行** FAIL。
- [ ] **Step 3: 实现** 改名；全局替换文档与测试里的旧名（`grep -rn "tech-lead\|project-manager\|frontend-developer" hao tests` 归零）。
- [ ] **Step 4: README “从旧版本升级”一节补一句**：旧 label 里的连字符角色不再被识别为已知角色，重新执行 `hao name … --role techlead` 或 `hao formation`。
- [ ] **Step 5: 运行全部单元测试两种模式**、文档守卫。提交：`feat(hao)!: role names contain no hyphen; rename 12 hyphenated roles`

---

## Round H — 残留进程可见、可结束（verse）

### Task H1: 按 pane 找进程

**Files:**
- Modify: `hao/scripts/hao`（新增 `pane_processes`、`classify_processes`；`cmd_status` 增加 `processes` 与 `waiters`）
- Test: `tests/hao/test_pane_processes.py`（新建）

**Interfaces:**
- Produces: `pane_processes(pane) -> list[dict]`，每项 `{"pid", "ppid", "pgid", "elapsed_s", "command"}`，分两步（quill 实测：macOS 全量 `ps -E` 会省略 Claude Code 工具进程的环境，单靠环境归属会漏掉 agent 启动的子进程）：
  1. 种子：`ps -axwwE -o pid=,command=` 的全量输出里，环境段含完整 token `HERDR_PANE_ID=<pane>` 的进程（通常是 pane 的根 shell 与 agent 进程本身）；Linux 读 `/proc/<pid>/environ`。
  2. 展开：用不带 `-E` 的 `ps -axww -o pid=,ppid=,pgid=,etime=,command=` 取整张进程表，把种子的全部后代按 `ppid` 展开，得到该 pane 的进程集合。
  排除当前进程与它的直接子进程（`ps` 自己）。`command` 取环境变量之前的部分，截到 160 字符；环境段的值绝不能出现在任何输出里。
- Produces: `classify_processes(procs, pane, agent_kind) -> dict`：`root`（ppid 不在集合里的进程）、`agent`（root 的后代里命令行含 `agent_kind` 且运行时间最长的那个）、`hao_wait`（命令行含 `scripts/hao` 且（` ask <pane>` 带 `--wait` 或 ` wait <pane>`））、`shell`（命令行以 `sh`/`bash`/`zsh`/`dash` 的 `-c` 形式开始且是 agent 的后代）、`other`。
- `hao status <pane> --json` 增加：`"processes": {"count": N, "items": [{"pid","ppid","pgid","elapsed_s","kind","command"}...]}`（不含 root 与 agent），`"waiters": [{"pid","elapsed_s","command"}...]`（全机范围内等待该 pane 的 hao 进程：命令行含 `scripts/hao` 且含 `ask <pane>`/`wait <pane>`，且属于别的 pane 或不属于任何 pane）。文本模式只在有非 agent 进程时多打一行“该 pane 上还有 N 个进程：…”。
- [ ] **Step 1: 写失败的测试**（用固定的 `ps` 输出样本与一个临时 `/proc` 样本目录测试解析、归属、分类；`ps` 不可用时返回空列表而不是报错）。
- [ ] **Step 2: 运行** FAIL。
- [ ] **Step 3: 实现**。
- [ ] **Step 4: 运行全部单元测试**。提交：`feat(hao): status lists the processes running on a pane`

### Task H2: `hao stop` 结束残留

**Files:**
- Modify: `hao/scripts/hao`（`cmd_stop(target, dry_run, machine, waits=False, orphans=False)`；解析器加 `--waits`、`--orphans`）
- Modify: `hao/README.md`（stop 一行）、`hao/references/protocol.md`
- Test: `tests/hao/test_stop_leftovers.py`（新建）

**Interfaces:**
- `cmd_stop` 在发送 esc/ctrl+c 之后（或对端本已空闲时）扫描并输出 `"leftovers": [...]`（同 `processes.items`）；文本模式打印清单与提示。
- `--waits`：（1）把目标 pane 上所有 `running` 记录标记为 cancelled（调用方得到 exit 10）；（2）结束该 pane 上的 `hao_wait` 进程（先 SIGTERM，2 秒后仍存活则 SIGKILL，按 pid，不按进程组）。
- `--orphans`：结束该 pane 上 `shell` 类进程及其全部后代（同上信号顺序）；识别不出 `agent` 进程时 `fail(6, "cannot identify the agent process on <pane>; refusing --orphans")`。绝不结束 root、agent、herdr、hao 自身。
- `--dry-run`：只列出将结束的进程，不发信号，也不发 esc/ctrl+c（与现状一致）。
- 不加这两个 flag 时 `stop` 不读也不写任务记录（契约不变）。

- [ ] **Step 1: 写失败的测试**：`--dry-run` 列出 hao_wait 与 shell；`--waits` 取消记录并按 pid 杀；`--orphans` 只杀 agent 的后代里的 shell 类及其后代，agent/root 不在列；识别不出 agent 时 exit 6；普通 `stop` 输出 `leftovers` 但不杀。
- [ ] **Step 2: 运行** FAIL。
- [ ] **Step 3: 实现**（`os.kill` 用 `mock` 替换）。
- [ ] **Step 4: 运行全部单元测试**、文档守卫。提交：`feat(hao): hao stop can end leftover waits and shell commands`
- [ ] **Step 5: 真机场景（只新增）**：`status_lists_on pane_processes`——用 `env HERDR_PANE_ID=<pi pane>` 起一个 `sh -c 'sleep 60'`，`hao status` 的 `processes.items` 里有它，`hao stop --dry-run` 列出它，结束后清理。

### Task H3: 文档里的纪律

- [ ] `hao/SKILL.md` 约定与 `hao/README.md`“派活前要知道的几件事”各加三条：agent 内不要在前台运行 `hao ask --wait`，等待放后台并带 `--timeout`，不再需要时 `hao cancel`；长命令加 `timeout`，后台命令在任务结束前清理；任务卡必须写明工作目录与分支的绝对路径，不让对端落到默认的主检出。`hao stop` 一行改为“只停当前这一轮；它启动的后台命令不会停，`hao status <pane>` 看残留，`hao stop <pane> --waits` / `--orphans` 结束”。提交：`docs(hao): leftover processes and waiting discipline`

---

## 验收（quill）

1. 计数垫片复现同一场景：对端 working 期间 `pane read` 与 `wait-output` 为 0；收尾后 10 秒内 read ≤ 5 次。
2. `hao name … --role tech-lead` exit 2；`hao formation standard coordinator=… architect=… techlead=… worker=… --dry-run` 正常；用户四个示例 pane 用新角色名重新挂好。
3. 真机：在一个 Claude Code pane 里让 agent 后台跑 `sleep 300`，`hao status <pane>` 能看到它，`hao stop <pane> --orphans --dry-run` 列出它，`--orphans` 结束它，agent 仍在。
4. 单元测试两种模式、覆盖率、集成冒烟、完整真机套件（含 `--kinds pi,claude`）全过。
5. 更新 PR：新分支叠在 `feat/hao-formation` 上，开 PR 并注明先合并 #17。

## 验收记录（quill，2026-12-02）

### 读取闸门（Task F1）

同一个场景（工作者 pane 前台跑长命令，另挂一个 sentinel 模式的等待方，用 herdr 计数垫片记录），修复前后：

| | 对端 working 期间 | 对端收尾后 10 秒内 |
|---|---|---|
| 修复前 | `pane wait-output` 每 10 秒 1 次（低频回退） | `pane read --lines 200` 与 `wait-output` 每秒各 1 次（7 次读取） |
| 修复后 | 0 次 | `pane read` 4 次、`wait-output` 4 次，每 2.5 秒最多一组 |

静态 pane 读多少次都不跳：对空闲 pane 采样 60 秒、对有后台任务的工作者 pane 采样 20 秒，`scroll.offset_from_bottom` 始终为 0；在 TUI 的活动标签页上对自己的 pane 做同样采样，也没有偏移。所以“翻上去再翻回来”只能在对端界面正在变化时被肉眼看到，这次没有用指标直接量到跳变，量到并消除的是造成跳变的读取。

### 角色名（Task G1）

`hao name … --role tech-lead` → exit 2，错误里列出可用角色并写明“角色名不含连字符”；`hao formation standard coordinator=w2:pCC architect=w2:pCF techlead=w2:pCD worker=w2:pCE` 干跑与实跑都正常，四个示例 pane 的 label 已是 `hao-osprey-techlead`；旧 label `hao-osprey-tech-lead` 仍解析出角色段、tier 为 null；28 个角色里没有连字符。

### 残留进程（Task H1/H2）

都在工作者 wren 的真实 pane 上做的：

- `hao status w2:pCE` 列出 `caffeinate`（Claude Code 的辅助进程，`other`）、后台的 `/bin/zsh -c …`（`shell`）和它起的 `sleep 3000`（`other`）；`hao stop --dry-run --orphans` 标明前两个 shell 类和 sleep 会被结束、`caffeinate` 保留；实跑后 zsh 与 sleep 消失，`caffeinate` 和 agent 都在。
- 让 wren 在后台起一个 `hao wait`（等另一个 pane 上的任务）：`hao status w2:pCE` 把它列为 `hao_wait`，`hao status w2:pCF` 的 `waiters` 里有它；`hao stop w2:pCE --waits` 结束了它、它的 `herdr pane wait-output` 子进程和 zsh 外壳，并把它等待的记录标成 cancelled；agent 仍在。

真机测试抓到并修掉四个问题（都是 quill 修的）：

1. 命令行在解析时就被截到 160 字符，python 解释器路径把 `wait <pane>` 挤出截断点，等待进程认不出来。改成匹配用全文、只在输出时截断。
2. pane 上的等待进程规则只认“目标是该 pane”的等待，而留在 pane 上的等待轮询的是别的 pane。改成 agent 的后代里任何 `hao wait` / `ask --wait` 都算。
3. `pane_processes` 用“命令行含 `scripts/hao`”排除 hao 自身，把残留的等待进程也排除了。改成只排除当前进程和它的子进程。
4. `--waits` 只取消“目标为该 pane”的记录，而残留等待等的记录目标是别的 pane。改成同时按等待进程命令行里的 `--token` 取消。

另有两处输出改进：`stop` 现在明确区分“会结束”和“保留”的进程；`--waits` 连等待进程自己的子进程一起结束。

### 已知限制

- Linux 的 `/proc` 路径只有单元测试（样本目录），没有真机验证。
- 结束 agent 的后台任务后，Claude Code 会为“后台任务已结束”开一轮新的处理，pane 会短暂显示 working。
- `caffeinate` 这类 agent 辅助进程被列为 `other` 并保留；`--orphans` 只结束 agent 以 `sh -c`/`bash -c` 启动的命令及其后代。

### 最终复核（2026-12-02）

- 单元测试 577 个，正常与离线两种模式全过；语句覆盖率 93.6%；集成冒烟 INTEGRATION OK；文档命令守卫与 flag 守卫通过。
- 真机套件 `--kinds pi,claude` 完整运行 **48 PASS / 0 FAIL / 0 SKIP**，零残留；新增的 `claude_code_leftover_process_visible_and_stoppable` 在一个新起的 Claude Code 实例上走完了“后台起命令 → status 列出 → dry-run 不动 → --orphans 结束 → agent 仍在”。
- `custom_role_from_roles_md` 一度 SKIP：场景里自定义的角色名 `reliability-engineer` 带连字符，新正则下整份目录解析失败，表现成“所有候选名字都被占用”。改成 `reliability`，并把真实错误带进断言。
- verse 最初写的残留场景用 `pane run` 往 pi 的 TUI 里打了一条 shell 命令，进程根本没起来；改成让真实的 Claude Code 去起后台命令。
