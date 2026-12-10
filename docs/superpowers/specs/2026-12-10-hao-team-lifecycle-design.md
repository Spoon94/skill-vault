# `hao-team` 优化与生命周期补全：设计稿（2026-12-10）

> 状态：设计稿，待审，未实施。命令面与参数语义都在真机上实测过；源码分析基于仓库当前 `hao-team/`、`hao/` 与 `tests/`。严守约束：不碰非自建资源、零运行时残留、不写脚本/不存配置/不复制 `hao` 数据、不记模型、建/关资源均须人确认、改 `hao-team/` 的 PR 不动 `hao/`。

## 1. 现状与问题

对照用户三个诉求，核查现有文件发现四处具体缺口（下文 `hao-team/SKILL.md` 行号以 `main` 为准，PR #32 合并后会整体下移约 10 行，实施时按小节标题定位）：

1. **只用 workspace，完全未用 tab**：`hao-team/SKILL.md` L34–37 的 4 问向导只问 workspace 名、不问 tab 落点；L51–68 本地落地与 L78–82 远端落地直接从当前 pane `herdr pane split`，导致多 pane 挤在用户日常 tab 内，曾出现 25 列极窄 pane 读屏来回滚屏。
2. **无布局预设，连切同方向易压窄**：`hao-team/SKILL.md` L55、L80 只有单句 `pane split <root> --direction right --no-focus`，无 2D 布局选择、无 `--ratio` 方向说明、无建队后宽度自检。
3. **只管创建，不管解散与重塑**：`hao-team/SKILL.md` L3 的 description 写了 `"build or reshape an agent team"`，但正文 L51–86 只有创建序列，缺少解散流程、扩缩编、单成员上下文换窗；`herdr agent` 无关闭命令且 CLI `close` 无 TUI 确认，直接手动关极易误伤普通 pane 或留下僵尸 `hao-` 标签。
4. **底层 `hao` 看不见 tab**：`hao/scripts/hao` 的 `cmd_status`（L1704–1718）、`_machine_snapshot`（L1940–1949）与 `cmd_list`（L2023–2031）输出 JSON 只有 `workspace_id`/`pane_id`，不含 `tab_id`/`tab_label`，同 workspace 开多个编队 tab 时无法按 tab 盘点与解散。

## 2. tab 的设计

### 2.1 放置选择与默认策略

| 选项 | 适用场景 | 规则 |
|---|---|---|
| **新开专用语义 tab（默认，用于多 pane 编队）** | 2+ pane 编队、并行工作 | 在目标 workspace 下建新 tab，整屏宽度归编队，不动用户当前 tab，解散时边界最干净 |
| 复用当前 tab | 单 pane 轻量任务或用户明确要求同屏看 | 沿用当前 tab 切兄弟 pane，**绝不修改用户既有 tab 名** |
| 复用已有空 tab | 用户提前手动建好空 tab | 只复用确认无普通进程/无其他编队的空 tab；改名须经人确认 |

### 2.2 命名规范与 `hao` 项目聚合的关系

- **起名约定**：沿用用户日常习惯（如 `ai-work`/`dev`），按本次目标起简短语义名（如 `rule-diet`、`auth`、`audit`）；多队同项目时各自独立命名（如 `auth-core`、`auth-workers`）。
- **不唯一性硬约束**：真机已测 `herdr tab create --label` 允许重名，**禁止靠 tab 名反查 tab**；建完必须记下 `.result.tab.tab_id`（形如 `w1:t2`）用于后续所有命令。
- **与 `hao` 聚合的关系**：`hao` 的跨机项目聚合键**仍然是 `workspace` 的 label**（`hao/references/remote.md` L3），不改变 `^hao-<name>[-<role>]$` label 协议；tab 只负责同项目内的编队分区，不升格为身份真源。

### 2.3 4 问向导与确认表改造

- **第 1 问（项目与范围）补子项“放在哪里”**：确认项目名（workspace label）和机器范围后，紧接确认 tab 落点（默认：新开专用 tab，建议名为本次目标短词；备选：复用当前 tab / 复用已有空 tab）以及每个成员的工作目录/分支（默认要求工作者用独立 worktree，避免脏主检出）。
- **第 3 问（编队形态）补子项“布局”**：选定人数与编队后，按第 3 节给出默认布局示意图与备选。
- **确认闸门表模板（用户明确回复“确认/开始/可以”前只读零创建）**：

| 项目 | 机器 | workspace | tab（新建/复用+名） | 布局 | pane | 角色 | 名字 | 工作目录/分支 | CLI kind | 模型参数/切换 |
|---|---|---|---|---|---|---|---|---|---|---|
| `skill-vault` | `local` | `w1` 复用 | 新建 `rule-diet` | 主从左右 | root | `techlead` | `heron` | `/repo` (只读协调) | `<kind>` | 现场探测或手切 |
| `skill-vault` | `local` | `w1` 复用 | 同上 | 同上 | split-1 | `architect` | `falcon` | `/repo` (只读设计) | `<kind>` | 现场探测或手切 |
| `skill-vault` | `local` | `w1` 复用 | 同上 | 同上 | split-2 | `developer` | `robin` | `/wt/feat-x` | `<kind>` | 现场探测或手切 |

### 2.4 确切落地命令序列与返回字段提取

```bash
# 0. 若 workspace 不存在先建；记下 .result.workspace.workspace_id、.result.tab.tab_id、.result.root_pane.pane_id
herdr workspace create --label <project> --cwd <cwd1> --no-focus

# 1. 复用已有 workspace 且选“新开专用 tab”时建 tab；记下 .result.tab.tab_id 与 .result.root_pane.pane_id（作 p1）
herdr tab create --workspace <ws_id> --cwd <cwd1> --label <tab_name> --no-focus

# 2. 按选定布局顺序切 pane（见第 3 节），每步记下 .result.pane.pane_id
# 3. 逐 pane 启动 agent（参数现场探测透传）
herdr agent start <name> --kind <kind> --pane <pane_id> -- <native-args>
# 4. 挂编队与角色
hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names <a>,<b>,<c>
# 5. 验活 + 宽度自检（见 3.2）
hao list --status --json
herdr pane layout --pane <p1>
```

## 3. 布局的设计

> **实测语义警示（真机实测）**：`pane split --ratio R` 的 `R` 是**原 pane 保留的比例**！`--direction right --ratio 0.55` 表示原 pane 留在**左侧占 55%**、新 pane 在右侧占 45%；`--direction down --ratio 0.5` 表示原 pane 留在**上方占 50%**、新 pane 在下方占 50%。

### 3.1 三套固定预设（加“不预设 / 复用空 pane”）

**预设 1：`主从左右`（推荐 `compact` 3 pane）** — 主窗口 `p1` 占左半 55% × 100%，右侧上下均分各 45% × 50%。

```text
+-------------------+---------------+
|                   | p2 architect  |
| p1 coordinator    | (45% x 50%)   |
|    (techlead)     +---------------+
|   (55% x 100%)    | p3 developer  |
|                   | (45% x 50%)   |
+-------------------+---------------+
```

```bash
# p1 = root_pane（已在 tab create 绑定 cwd1）
# 1) p1 留左 55%，新 p2 在右 45% -> 取 .result.pane.pane_id 为 p2
herdr pane split <p1> --direction right --ratio 0.55 --cwd <cwd2> --no-focus
# 2) p2 留上 50%，新 p3 在下 50% -> 取 .result.pane.pane_id 为 p3
herdr pane split <p2> --direction down --ratio 0.5 --cwd <cwd3> --no-focus
```

**预设 2：`田字四格`（推荐 `standard` 4 pane）** — 2×2 对称，每格 50% × 50%（主窗口 `p1` 坐左上）。

```text
+-----------------+-----------------+
| p1 orchestrator | p2 architect    |
|   (50% x 50%)   |   (50% x 50%)   |
+-----------------+-----------------+
| p3 techlead     | p4 developer    |
|   (50% x 50%)   |   (50% x 50%)   |
+-----------------+-----------------+
```

```bash
# 1) p1 留左 50%，新 p2 在右 50%
herdr pane split <p1> --direction right --ratio 0.5 --cwd <cwd2> --no-focus
# 2) p1 留上 50%，新 p3 在左下 50%
herdr pane split <p1> --direction down --ratio 0.5 --cwd <cwd3> --no-focus
# 3) p2 留上 50%，新 p4 在右下 50%
herdr pane split <p2> --direction down --ratio 0.5 --cwd <cwd4> --no-focus
```

**预设 3：`一主多工`（推荐 4–5 pane：多工作者 / 叠加专项门）** — 主窗口 `p1` 占左列 45% × 100%，右列 55% 按行等分 3–4 格。

```text
+----------------+------------------+
|                | p2 architect/rev |
| p1 coordinator +------------------+
|  (45% x 100%)  | p3 worker-1      |
|                +------------------+
|                | p4 worker-2      |
|                +------------------+
|                | p5 (可选第 5 格)  |
+----------------+------------------+
```

```bash
# 1) p1 留左 45%，右列 p2 占 55%
herdr pane split <p1> --direction right --ratio 0.45 --cwd <cwd2> --no-focus
# 若共 4 pane（右 3 格）：p2 留上 1/3 -> p3 在下占 2/3 -> p3 留上 1/2 得 p4
herdr pane split <p2> --direction down --ratio 0.33 --cwd <cwd3> --no-focus
herdr pane split <p3> --direction down --ratio 0.5  --cwd <cwd4> --no-focus
# 若共 5 pane（右 4 格）：改用 0.25 -> 0.33 -> 0.5 依次对最新下方 pane 切分，四格均分
```

### 3.2 超人数拆 tab、小终端策略、宽度自检与人机分工

- **人数 >5 强制拆双 tab**：单 tab 最多 5 pane；达到 6+ pane（如扩展编队 + 多并行工作者/专项门）拆为 `<topic>-core`（协调/架构/评审）与 `<topic>-workers`（并行工作者），杜绝微型格。
- **小终端规则**：282×74 终端下三套预设列宽均远超 40 列；当 tab 总宽 `<160` 列时先提示用户注意空间，**绝不连切 3 竖列**；若切分后任一格 `<40` 列或 `<20` 行（例如 74 行终端里预设 3 右列切 4 格每格仅十几行），要求换布局或拆成两个 tab。
- **建队后宽高自检**：落地后跑 `herdr pane layout --pane <p1>` 同时检查 `.result.layout.panes[].rect.width` 与 `rect.height`；任一成员 `<40` 列要求换布局或拆 tab（并提示 `hao` 将自动退回 `file` 模式），任一成员 `<20` 行同样提示换布局或拆 tab。
- **留给人在界面做的事**：拖拽微调宽窄（不写 `pane resize` 猜像素）、切换 focus/zoom 细读输出、按外接屏/笔记本屏临时调整。

## 4. 解散的设计

### 4.1 触发条件与保守归属判定（无快照：宁漏关，不误关）

- **触发**：用户说“解散团队 / 收队 / 关掉这个编队 / 清理这些 agent”。
- **Pane 归属**：仅 label 匹配 `^hao-[a-z]{4,6}(?:-[a-z0-9-]+)?$` 的受管 pane 入选。**三条一票否决**：① 无 `hao-` label 的普通 pane；② 执行解散的调用者自身 `$HERDR_PANE_ID`；③ `working`/`blocked` 或 `tasks.running`/`processes` 非空且未经用户明确指令打断的 pane。
- **Tab 归属**：须同时满足 ① 非调用者所在 tab；② `herdr pane list --workspace <ws>` 核实该 tab 下 **100% pane 都在已确认关闭的 `hao-` 清单内（0 个普通 pane 混居）**；③ tab 经用户确认。混入 1 个普通 pane 即**拒关 tab**，只逐个关受管 pane。
- **Workspace 归属**：`herdr tab list --workspace <ws>` 核实除待关编队 tab 外再无任何 tab/pane，且获用户**二次确认**后才关；**硬红线：永远不传 `--group`**（防误删关联 worktree workspaces）。

### 4.2 解散清单表模板（确认前零变更）

| 机器 | workspace | tab（混居检查） | pane | 名字/角色 | 状态 / 在途任务 / 进程 | 拟执行动作 |
|---|---|---|---|---|---|---|
| `local` | `w1` | `w1:t2` `rule-diet`（0 混居） | `w1:p3` | `falcon`/`architect` | `idle` / 0 / 0 | 清标签并关 pane |
| `local` | `w1` | 同上 | `w1:p4` | `robin`/`developer` | `working` / 1 / 1 | **待确认：等完或打断** |
| `local` | `w1` | 同上（自身所在） | `w1:p2` | `heron`/`techlead` | 调用者自身 | **仅清标签，留给人关** |
| `local` | `w1` | `w1:t2` | — | — | 待上述确认后 | 仅在无混居且非自身 tab 时关 tab |

### 4.3 七步收尾顺序（含每步完成判据）

1. **只读盘点**：`hao list --status --json` + `herdr tab list --workspace <ws>` + `herdr pane list --workspace <ws>` + 逐个 `hao status <pane> --json`。判据：拿到全部成员状态、在途任务、进程与各 tab 混居情况。
2. **确认闸门**：出示 4.2 解散清单表，高亮 `working`/`blocked`/未保存风险项。判据：收到用户明确同意（未同意零动作）。
3. **停在途任务与孤儿进程**：对已批准打断的成员依次跑 `hao abort <shortid> --interrupt`（`blocked` 无授权时停手请人处理）与 `hao stop <pane> --waits`；`hao stop <pane> --orphans` 作为可选下一步，若因认不出代理进程返回 exit 6，记为“跳过并写入汇报”（不算失败）。台账清理因 `hao clean` 是全局命令，先跑 `hao clean --dry-run --json` 给人确认，人同意后再跑 `hao clean`（不带 `--all`）。判据：复跑 `hao status <pane> --json` 见 `tasks.running == []`、`waiters == []`（未跳过 `--orphans` 时 `processes.count == 0`）。
4. **让 Agent 退出（对 Agent 负责）**：`herdr agent` 无关闭命令且各 CLI 退出键不同，不猜退出键。优先请用户在其 pane 优雅退出；若用户明确授权按已知退出键发送，用 `herdr agent send-keys <pane> <keys>` 后按两项判据确认已退出：`herdr agent list` 里不再有这个 agent 名，并且 `herdr pane get <pane>` 的 `agent_status` 为 `unknown`（或经人明确同意在步骤 6 随 pane 一起关闭）。
5. **剥离 `hao` 身份**：对每个解散成员逐个执行 `hao clear <pane>`（先清 label 与 agent 名，防后续失败残留僵尸编队身份）。判据：`hao list --json` 中不再出现已清 pane。
6. **由里到外关闭资源（跳过自身）**：
   - 先逐个 `herdr pane close <pane_id>`（绝不关 `$HERDR_PANE_ID`）；
   - 复跑 `herdr pane list --workspace <ws>` 确认目标 tab 剩余 pane 为 0（或仅剩已批准关闭且 0 混居）→ `herdr tab close <tab_id>`；
   - 复跑 `herdr tab list --workspace <ws>` 确认目标 workspace 已无其他 tab 且获二次确认 → `herdr workspace close <ws>`（**禁 `--group`**）。
   - **调用者自己也是成员时**：清完他人后跑 `hao clear "$HERDR_PANE_ID"`，输出终态报告，把关闭自己所在最后一块 pane/tab 交给人（防止自杀中断汇报）。
7. **终态复验**：`hao list --status --json` + `herdr tab list --workspace <ws>`，证实受管残留为 0 并出收尾摘要。

### 4.4 中途失败止损与远端解散

- **中途失败**：任一步非零立即停手，**绝不重试破坏性 `close` 命令**。先只读重查 `hao list` / `herdr pane list` / `herdr tab list`，固定汇报四项：① 已清/已关清单；② 失败命令、退出码与 stderr；③ 现场实剩 pane/tab/label；④ 供人选的下一步（单步重试 / 交人手工关 / 维持现状）。
- **远端解散**：先 `herdr machine list --json` 与 `hao doctor --machine <m>`；全部 `hao`/`herdr` 命令统一加 `--machine <m>`。注意限制：`status --machine` 不扫描远端进程树、`stop --machine` 不杀远端本地子进程，清单必须标明请人确认远端无未保存工作；无真实远端 profile 时文档明注“仅桩验证，首次真机操作须人盯”。

## 5. 额外的优化点（按优先级排序）

> 注：三档选型闸门（单代理 / 单代理+子代理 / 编队）已在 PR #32 落地，本设计不重复建设；下表 `hao-team/SKILL.md` 行号以 `main` 为准（PR #32 合并后整体下移约 10 行），实施时按小节标题定位。

| 优先级 | 优化点 | 解决的问题与现状依据 | 具体改法 |
|---|---|---|---|
| **P0** | 建队绑定 `--cwd` 与独立 worktree | `hao-team/SKILL.md` L45 确认表无目录列、L55 `pane split` 未传 `--cwd`，工作者默认落主检出，直接撞 `AGENTS.md` 禁脏主检出与 `hao/SKILL.md` L110 | 确认表增“工作目录/分支”列；`tab create` 与每步 `pane split` 必传 `--cwd <path>`；落地前提醒为写码工作者备好独立 worktree |
| **P1** | 单成员热换窗（不解散全队） | 常驻成员上下文逼近 75–90% 易退化违纪（上轮实证），但 `hao-team` 无单人换窗流程；`hao/references/workflow.md` L55 虽写“一任务一窗”却无操作步 | `references/teardown.md` 增“单成员换窗”小节：`hao status` 确认无在途任务 → 人优雅退旧 agent（不关 pane、不 `clear` label）→ `herdr agent start` 启新窗 → `hao restore` 恢复名字与角色 |
| **P1** | 建队后宽高（`<40` 列 / `<20` 行）自检 | 仅到派活 `hao ask` 或 `doctor` 时才暴露窄屏滚屏（`hao/scripts/hao` L799、L2223），且未查过矮格 | 建队验活后顺带跑 `herdr pane layout --pane <p1>` 检查全部成员 `width`/`height`，`<40` 列或 `<20` 行即建议换布局或拆 tab |
| **P2** | 补齐“重塑团队（reshape）”增量流程 | `hao-team/SKILL.md` L3 description 承诺 `"reshape an agent team"`，但正文 L51–86 只有从零建队 | `SKILL.md` 加 4 行扩缩入口、细节放 `references/teardown.md`：增员（向现有编队 tab 或新 tab 切 pane → `agent start` → `hao name <p> <n> --role <r>`）；减员（对该单成员走第 4 节简化解散） |
| **P2** | 补全 `tests/hao_team/test_skill.py` 守卫 | 现 `test_skill.py` L13/L58 只扫 `SKILL.md` 与 `cli-launch.md`，新增参考会脱离命令与红线检查 | 把 `references/layouts.md`、`teardown.md` 纳入行数、命令解析与红线扫描；围栏新增禁 `workspace close --group`；必含短语新增“用户确认后再关闭资源” |

## 6. `hao` 要不要连带改（严守单 PR 隔离）

`tests/hao_team/test_skill.py` L115 硬性禁止同一 PR 同时动 `hao-team/` 与 `hao/`，连带改动必须拆独立前置 PR。

### 6.1 分层界定

- **只改 `hao-team/` 文档就够**：tab 编排、三套预设布局、解散全流程与归属判定、`--cwd` 绑定、单成员换窗、扩编/缩编（用现有 `hao` + `herdr` 已可跑通）。
- **明确不在 `hao/` 做**：① 不做 `hao disband --close`（CLI 关资源无确认框，`hao` 不做破坏性拓扑销毁）；② 不做 `hao layout` 引擎（不写流水线命令）；③ 不把 tab/模型写进 `hao-` label（守住不记模型与纯小写协议）；④ 不存团队配置或快照（守住零运行时残留）。

### 6.2 `hao` 独立 PR 的最小代码设计与守卫冲突揭示

核查 `hao/scripts/hao` 源码发现关键约束：`tests/hao/test_presence_and_status_machine.py` 有 **7 条既有测试**精确断言了 `list`/`status` 的 JSON 键集合与 `herdr` 往返次数（L197、210、223、280、476、489、501）。若无条件追加 `herdr tab list`/`tab get` 调用，会直接破坏这 7 条守卫并给每次跨机调用多加 1 次 SSH 往返。

- **改动位置**：`hao/scripts/hao` 的 `cmd_list`（L1991）、`_machine_snapshot`（L1896）、`cmd_status`（L1634）、`build_parser`（L2436/L2454），新增辅助函数 `_tab_labels(ws, machine)`（调 `herdr tab list --workspace <ws>` 返回 `{tab_id: label}`，失败或离线降级返回 `{}`，绝不阻断主流程）。
- **推荐设计（方案 6A：零破坏既有 7 条守卫 + 零多余往返）**：
  1. `tab_id`：直接取自已拿到的 `pane` JSON 的 `p.get("tab_id")`（**0 额外 herdr 调用**）；仅当 `tab_id` 非空时写入输出（真机 herdr 恒带 `tab_id`，老 stub 缺该键时输出与旧字节完全一致，7 条既有测试 0 改动全绿）。
  2. `hao list --tab <tab_id>`：按 `p.get("tab_id") == tab_id` 过滤（单机与 `--machine` 可用；与 `--all-machines` 互斥报 exit 2，因 `tab_id` 仅单机唯一）。
  3. `tab_label`：`cmd_list` 仅在显式传 `--tab` 或 `--tabs` 时调一次 `_tab_labels` 补写 `tab_label`（失败/找不到填 `None`）；`cmd_status` 在 `pane_obj.get("tab_id")` 非空时调一次 `herdr tab get <tab_id>` 补 `tab_label`（老 stub 无 `tab_id` 不触发，失败降级 `None`）。
  4. **备选（方案 6B）**：无论是否传参，所有 `list` 均多调 1 次 `tab list` 恒出 `tab_id`/`tab_label`（含 null）。代价：须经用户批准升级 `protocol.md` 往返契约并修改 4 条 `list` 守卫断言。
- **可选顺带（独立子项，等拍板）**：① `hao/references/workflow.md` 补 4 行“单成员上下文超 75% 原地换窗”约定；② `hao clear` 支持多 pane 参数（`nargs="+"`，仍只清标签不关 pane）。
- **离线测试（新增 `tests/hao/test_list_status_tab.py`，使用 `World` 替身 `herdr` + `install_offline_guard(hao)`，全离线可跑）**：
  1. `list --json` 在 pane 含 `tab_id` 时透出 `tab_id` 且 0 额外调用；不含时与旧输出字节一致。
  2. `list --tab <id> --json` 精确过滤目标 tab，并补出 `tab_label`；`list --tabs --json` 列出全 workspace 各成员的 `tab_id`/`tab_label`。
  3. `list --tab <id> --all-machines` 返回 exit 2。
  4. `tab list` 返回错误或非法 JSON 时降级 `tab_label: null`，`list` 仍 exit 0。
  5. `status <pane> --json` 在 `pane get` 含 `tab_id` 时补出 `tab_id`/`tab_label`；`tab get` 失败时降级 `tab_label: null`；跨机 `--machine` 透传机器参数。
  6. 文本模式（无 `--json`）列数与旧测试保持向后兼容。
  7. `PATH=/usr/bin:/bin`（无真实 `herdr`）跑全量 `tests/hao` 通过。

## 7. 改动清单

| PR | 文件 | 动作 | 内容概要与预计行数 |
|---|---|---|---|
| PR 1（`hao`） | `hao/scripts/hao` | 修改 | `_tab_labels`、`cmd_list`/`_machine_snapshot`/`cmd_status`/`build_parser`（+45 行） |
| PR 1（`hao`） | `hao/references/protocol.md`、`workflow.md` | 修改 | 补 `tab_id`/`tab_label`、`--tab`/`--tabs` 契约与 75% 换窗约定（+15 行） |
| PR 1（`hao`） | `tests/hao/test_list_status_tab.py` | 新增 | 7 条离线替身测试（~130 行） |
| PR 1（`hao`） | `hao/CHANGELOG.md`、根 `CHANGELOG.md` | 修改 | 各加 1 条记录（+6 行） |
| PR 2（`hao-team`） | `hao-team/SKILL.md` | 修改 | 100（以 `main` 为准，PR #32 合并后下移约 10 行，实施时按小节标题定位）→ **~136–146 行（≤150 上限）**：第 1/3 问补 tab/布局/cwd、确认表加三列、本地/远端序列补 `tab create` 与 `--cwd`、补宽高自检与解散/换窗/扩缩入口指针 |
| PR 2（`hao-team`） | `hao-team/references/layouts.md` | 新增 | 3 套预设字符画、切分顺序、`--ratio` 实测语义、>5 pane 拆 tab、小终端策略（~75 行） |
| PR 2（`hao-team`） | `hao-team/references/teardown.md` | 新增 | 归属判定、解散清单表、7 步收尾顺序、失败 4 项汇报、远端限制、单成员换窗与扩缩流程（~95 行） |
| PR 2（`hao-team`） | `tests/hao_team/test_skill.py` | 修改 | 扫描新增 references、行数上限（`layouts` ≤90、`teardown` ≤110）、禁 `--group`、必含关闭确认短语（+25 行） |
| PR 2（`hao-team`） | 根 `CHANGELOG.md`（及 `README*.md` 若调简介） | 修改 | 记录 `hao-team` 生命周期升级（+6 行） |

## 8. 分批与验收

- **PR 1（前置，分支 `feat/hao-list-status-tab`，独立 worktree）**：
  - 自动化验收：`cd tests/hao && python3 -m unittest discover -s . -p 'test_*.py'` + 离线模式 `PATH=/usr/bin:/bin "$(which python3)" -m unittest discover -s . -p 'test_*.py'` 全绿。
  - **真机验证 1**：在本地含 ≥2 个命名 tab 的 workspace 里跑 `hao list --tabs --json`、`hao list --tab <id> --json`、`hao status <pane> --json`，逐项核对 `tab_id`/`tab_label` 与 `herdr tab list` 完全一致。
- **PR 2（核心，分支 `feat/hao-team-lifecycle`，PR 1 合并后从 `origin/main` 切独立 worktree）**：
  - 自动化验收：`cd tests/hao_team && python3 -m unittest discover -s . -p 'test_*.py'`（含 `test_hao_directory_is_untouched` 全绿）+ `tests/hao` 回归全绿。
  - **真机验证 2（小终端布局）**：把测试终端缩至 `<160` 列（如 140×40），在自建测试 tab 中依次按 `layouts.md` 实跑三套预设，记录每格 `rect.width` 与 `rect.height`，核实 `--ratio` 方向未压窄主窗，并验证 `<160` 列提示、`<40` 列与 `<20` 行告警边界。
  - **真机验证 3（真 agent 完整解散）**：在专用测试 tab 建 2–3 pane 真 agent 编队 → 先手动切入 1 个无 `hao-` label 的普通 shell pane，走解散确认**拒绝关 tab、只关受管 pane** → 再建纯受管测试 tab 走完整 7 步解散（含 `stop --waits`、可选 `--orphans` 遇 exit 6 跳过、`clean --dry-run` 经人确认后执行 → 退出验 `agent list` 消失且 `pane get` 为 `unknown` → `clear` → `pane/tab close` → `hao list` 确认 0 残留），确认绝不触碰调用者自身 pane。
  - **真机验证 4（远端解散）**：若无真实远端 machine profile，在 `teardown.md` 与 PR 说明中明确标注“远端解散仅桩验证，首次真机须人盯”。

## 9. 需要用户拍板的点（共 5 件）

1. **Tab 默认策略**：多 pane 编队默认在当前 workspace **新开专用语义 tab**（按目标命名，如 `rule-diet`），还是保持“默认当前 tab 切兄弟 pane”？→ **建议：默认新开专用 tab**（避开 25 列挤屏，且解散边界天然干净）。
2. **预设布局集合**：采用 3 套预设（`主从左右` 55/45、`田字四格` 50/50、`一主多工` 45/55 + `>5 pane` 拆双 tab），是否需要增删或调主窗比例？→ **建议：按本稿 3 套先落地，真机小屏复测微调**。
3. **解散三条硬规则**：活跃 agent 优先交人优雅退出（不猜陌生 CLI 退出键）；永远不关调用者自身 pane；永远不自动传 `workspace close --group`——是否全部定死为不可越红线？→ **建议：全部定死**。
4. **`hao` 独立 PR 的往返契约（方案 6A vs 6B）及 `clear` 批量**：选 **6A**（`tab_id` 零额外调用始终透出、`tab_label` 按 `--tab`/`--tabs` 与有 `tab_id` 的 `status` 查，0 改动既有 7 条守卫测试），还是 **6B**（每次 `list` 恒多 1 次 `tab list` 并升级既有测试）？是否顺带给 `hao clear` 加多 pane 参数？→ **建议：选 6A，且 `clear` 暂不扩参以保持 PR 1 极小**。
5. **建队 `--cwd` 强制级别**：确认表加“工作目录/分支”列后，对写码工作者是“默认提醒建独立 worktree（允许用户选同目录）”还是“强制独立目录”？→ **建议：默认推荐独立 worktree，最终由用户在确认表拍板**。
