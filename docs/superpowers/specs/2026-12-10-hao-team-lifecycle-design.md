# `hao-team` 优化与生命周期补全：设计稿（2026-12-10 起草，2026-12-11 定稿）

> 状态：设计稿，待定点已于 2026-12-11 定完，未实施。命令面与参数语义都在真机上实测过；源码分析基于仓库当前 `hao-team/`、`hao/` 与 `tests/`。严守约束：不碰非自建资源、零运行时残留、不写脚本/不存配置/不复制 `hao` 数据、不记模型、建/关资源均须人确认、改 `hao-team/` 的 PR 不动 `hao/`。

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
| **复用当前 tab 切兄弟 pane（默认）** | 沿用 herdr 默认做法，不自动新开 tab | 在当前 tab 切兄弟 pane；**绝不修改用户既有 tab 名** |
| 新开专用语义 tab（命中条件时主动提示，用户决定） | 编队需 **≥4 个 pane**，或按布局算当前 tab 内**任一格 `<80` 列**（哪怕仅 2–3 人） | 主动提示是否新开专用 tab，同意后在目标 workspace 下建新 tab（整屏宽、解散边界干净），绝不自动开 |
| 复用已有空 tab | 用户提前手动建好空 tab | 只复用确认无普通进程/无其他编队的空 tab；改名须经人确认 |

### 2.2 命名规范与 `hao` 项目聚合的关系

- **起名约定**：沿用按用途起名的习惯（如 `ai-work`、`dev`），按本次目标起简短语义名（如 `rule-diet`、`auth`、`audit`）；多队同项目时各自独立命名（如 `auth-core`、`auth-workers`）。
- **不唯一性硬约束**：真机已测 `herdr tab create --label` 允许重名，**禁止靠 tab 名反查 tab**；建完必须记下 `.result.tab.tab_id`（形如 `w1:t2`）用于后续所有命令。
- **与 `hao` 聚合的关系**：`hao` 的跨机项目聚合键**仍然是 `workspace` 的 label**（`hao/references/remote.md` L3），不改变 `^hao-<name>[-<role>]$` label 协议；tab 只负责同项目内的编队分区，不升格为身份真源。

### 2.3 4 问向导与确认表改造

- **第 1 问（项目与范围）补子项“放在哪里”**：确认项目名（workspace label）和机器范围后，说明默认在当前 tab 切兄弟 pane；当编队 ≥4 pane 或按布局算当前 tab 任一格 `<80` 列时，主动提示用户是否新开专用语义 tab（建议用目标短词，也可选复用已有空 tab，由用户拍板）。同时确认各成员工作目录/分支：写码成员默认填独立 worktree（不强制，用户可在确认表改为同目录），协调者/架构师等只读角色可留主检出。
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

> **比例原则与实测语义**：**切分默认等分，不偏向哪一格；只有用户明确要求某一格更大时才用非等分比例。** 按真机实测，`pane split --ratio R` 的 `R` 是**原 pane 保留的比例**（例：`--direction right --ratio 0.3` 原 pane 留左占 30%、新 pane 在右占 70%；`--direction down --ratio 0.5` 上下各 50%）。

### 3.1 三套固定预设（加“不预设 / 复用空 pane”）

**预设 1：`主从左右`（推荐 `compact` 3 pane）** — 默认等分：左右 50/50，右侧上下各 50%（用户要求某一格更大时再调比例）。

```text
+-----------------+-----------------+
|                 | p2 architect    |
| p1 coordinator  |   (50% x 50%)   |
|   (techlead)    +-----------------+
|  (50% x 100%)   | p3 developer    |
|                 |   (50% x 50%)   |
+-----------------+-----------------+
```

```bash
# p1 = root_pane（已在 tab create 绑定 cwd1）
# 1) p1 留左 50%，新 p2 在右 50% -> 取 .result.pane.pane_id 为 p2
herdr pane split <p1> --direction right --ratio 0.5 --cwd <cwd2> --no-focus
# 2) p2 留上 50%，新 p3 在下 50% -> 取 .result.pane.pane_id 为 p3
herdr pane split <p2> --direction down --ratio 0.5 --cwd <cwd3> --no-focus
```

**预设 2：`田字四格`（推荐 `standard` 4 pane）** — 默认等分：2×2 对称，四格各 50% × 50%（用户要求某一格更大时再调比例）。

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

**预设 3：`一主多工`（推荐 4–5 pane：多工作者 / 叠加专项门）** — 默认等分：左右 50/50，列内等分（4 pane 为**左 1 右 3**；5 pane 为**左 2 右 3**，原左 1 右 4 作废；用户要求某一格更大时再调比例）。

```text
4 pane（左 1 右 3）                     5 pane（左 2 右 3）
+-----------------+-----------------+   +-----------------+-----------------+
|                 | p2 arch/review  |   | p1 coordinator  | p2 review/arch  |
| p1 coordinator  +-----------------+   |   (50% x 50%)   +-----------------+
|  (50% x 100%)   | p3 worker-1     |   +-----------------+ p4 worker-1     |
|                 +-----------------+   | p3 arch/lead    +-----------------+
|                 | p4 worker-2     |   |   (50% x 50%)   | p5 worker-2     |
+-----------------+-----------------+   +-----------------+-----------------+
```

- **5 pane 角色落位**：左列 2 格（每格 50%×50%，纵向更宽裕）放核心协调与设计/把关角色（如 `p1` `orchestrator`/`coordinator`、`p3` `architect` 或 `techlead`）；右列 3 格（每格 50%×33%，74 行终端每格约 24 行）放实施与专项评审角色（如 `p2` 专项评审/`auditor` 或 `architect`、`p4`/`p5` `worker`，或 3 路并行 `worker`）。

```bash
# 4 pane（左 1 右 3）：p1 留左 50% 得 p2 -> 右列 p2 留上 1/3 得 p3 -> p3 留上 1/2 得 p4
herdr pane split <p1> --direction right --ratio 0.5  --cwd <cwd2> --no-focus
herdr pane split <p2> --direction down  --ratio 0.33 --cwd <cwd3> --no-focus
herdr pane split <p3> --direction down  --ratio 0.5  --cwd <cwd4> --no-focus
# 5 pane（左 2 右 3）：左右 50/50 -> 左列 0.5 两等分 -> 右列 0.33、0.5 三等分
herdr pane split <p1> --direction right --ratio 0.5  --cwd <cwd2> --no-focus
herdr pane split <p1> --direction down  --ratio 0.5  --cwd <cwd3> --no-focus
herdr pane split <p2> --direction down  --ratio 0.33 --cwd <cwd4> --no-focus
herdr pane split <p4> --direction down  --ratio 0.5  --cwd <cwd5> --no-focus
```

### 3.2 超人数拆 tab、小终端策略、宽度自检与人机分工

- **人数 >5 提示拆双 tab（不强制）**：单 tab 超过 5 pane 时主动提示拆为 `<topic>-core`（协调/架构/评审）与 `<topic>-workers`（并行工作者），**经用户同意后再拆**，不擅自建第二个 tab。
- **小终端规则**：282×74 终端下三套预设列宽与行高均安全（5 pane 改左 2 右 3 后右列每格约 24 行）；编队 ≥4 pane 或 tab 总宽 `<160` 列（等分两列即任一格 `<80` 列）时先提示用户是否新开 tab，**绝不连切 3 竖列**；若切分后任一格 `<40` 列或 `<20` 行（如 `<60` 行小屏切右列 3 格将 `<20` 行），提示换布局或拆成两个 tab（同样等用户同意）。
- **建队后宽高自检**：落地后跑 `herdr pane layout --pane <p1>` 同时检查 `.result.layout.panes[].rect.width` 与 `rect.height`；任一成员 `<40` 列要求换布局或拆 tab（并提示 `hao` 将自动退回 `file` 模式），任一成员 `<20` 行同样提示换布局或拆 tab。
- **留给人在界面做的事**：拖拽微调宽窄（不写 `pane resize` 猜像素）、切换 focus/zoom 细读输出、按外接屏/笔记本屏临时调整。

## 4. 解散的设计

### 4.1 触发条件与保守归属判定（无快照：宁漏关，不误关）

- **触发**：用户说“解散团队 / 收队 / 关掉这个编队 / 清理这些 agent”。
- **Pane 归属**：仅 label 匹配 `^hao-[a-z]{4,6}(?:-[a-z0-9-]+)?$` 的受管 pane 入选。**三条一票否决**：① 无 `hao-` label 的普通 pane；② 执行解散的调用者自身 `$HERDR_PANE_ID`；③ `working`/`blocked` 或 `tasks.running`/`processes` 非空且未经用户明确指令打断的 pane。
- **Tab 归属**：须同时满足 ① 非调用者所在 tab；② `herdr pane list --workspace <ws>` 核实该 tab 下 **100% pane 都在已确认关闭的 `hao-` 清单内（0 个普通 pane 混居）**；③ tab 经用户确认。混入 1 个普通 pane 即**拒关 tab**，只逐个关受管 pane。
- **Workspace 归属**：`herdr tab list --workspace <ws>` 核实除待关编队 tab 外再无任何 tab/pane，且获用户**二次确认**后才关；**硬红线：永远不传 `--group`**（防误删关联 worktree workspaces）。

### 4.2 解散清单表模板（确认前零变更，含 worktree）

| 机器/类型 | workspace / 路径 | tab / 分支（检查） | pane | 名字/角色 | 状态 / 在途 / 干净与推送 | 拟执行动作 |
|---|---|---|---|---|---|---|
| `local` pane | `w1` | `w1:t2` `rule-diet`（0 混居） | `w1:p3` | `falcon`/`architect` | `idle` / 0 任务 / 0 进程 | 清标签并关 pane |
| `local` pane | `w1` | 同上 | `w1:p4` | `robin`/`developer` | `working` / 1 / 1 | **待确认：等完或打断** |
| `local` pane | `w1` | 同上（自身所在） | `w1:p2` | `heron`/`techlead` | 调用者自身 | **仅清标签，留给人关** |
| `local` tab | `w1` | `w1:t2`（0 混居） | — | — | 非自身 tab 时可关 | 仅无混居且获批后关 tab |
| `local` worktree | `../.worktrees/feat-x` | `feat/x`（本队建，PR 已合） | — | `robin` | 干净 / 无未跟踪 / 无未推 | 删 worktree 再删本地分支 |
| `local` worktree | `../.worktrees/feat-y` | `feat/y`（本队建，PR 未合） | — | `robin` | 有未跟踪文件 | **保留（条件不满）** |

### 4.3 七步收尾顺序（含每步完成判据）

1. **只读盘点**：`hao list --status --json` + `herdr tab list --workspace <ws>` + `herdr pane list --workspace <ws>` + 逐个 `hao status <pane> --json`；对受管成员 `cwd` 所在非主检出 worktree 跑 `git worktree list --porcelain`、`git status --porcelain` 与未推提交检查。判据：拿到全部成员状态、混居情况与 worktree 三条件核查结果。
2. **确认闸门**：出示 4.2 解散清单表，高亮 `working`/`blocked` 与不满足三条件的 worktree。判据：收到用户明确同意（未同意零动作）。
3. **停在途任务与孤儿进程**：对已批准打断的成员依次跑 `hao abort <shortid> --interrupt`（`blocked` 无授权时停手请人处理）与 `hao stop <pane> --waits`；`hao stop <pane> --orphans` 作为可选下一步，若因认不出代理进程返回 exit 6，记为“跳过并写入汇报”（不算失败）。台账清理因 `hao clean` 是全局命令，先跑 `hao clean --dry-run --json` 给人确认，人同意后再跑 `hao clean`（不带 `--all`）。判据：复跑 `hao status <pane> --json` 见 `tasks.running == []`、`waiters == []`（未跳过 `--orphans` 时 `processes.count == 0`）。
4. **让 Agent 退出（对 Agent 负责）**：`herdr agent` 无关闭命令且各 CLI 退出键不同，不猜退出键。优先请用户在其 pane 优雅退出；若用户明确授权按已知退出键发送，用 `herdr agent send-keys <pane> <keys>` 后按两项判据确认已退出：`herdr agent list` 里不再有这个 agent 名，并且 `herdr pane get <pane>` 的 `agent_status` 为 `unknown`（或经人明确同意在步骤 6 随 pane 一起关闭）。
5. **剥离 `hao` 身份**：对每个解散成员逐个执行 `hao clear <pane>`（先清 label 与 agent 名，防后续失败残留僵尸编队身份）。判据：`hao list --json` 中不再出现已清 pane。
6. **由里到外关闭资源并清理已批准 worktree（跳过自身）**：
   - 先逐个 `herdr pane close <pane_id>`（绝不关 `$HERDR_PANE_ID`）；再复查 `pane list` 后关已批准且 0 混居的 `tab`；再复查 `tab list` 后关已空且二次确认的 `workspace`（**禁 `--group`**）。
   - 对清单中用户点头清理的 worktree，按 **先 `git worktree remove <path>`、再 `git branch -d <branch>`** 执行（不动远程分支，除非用户另说）。
   - **调用者自己也是成员时**：清完他人后跑 `hao clear "$HERDR_PANE_ID"`，输出终态报告，把关闭自己所在最后一块 pane/tab 交给人（防止自杀中断汇报）。
7. **终态复验**：`hao list --status --json` + `herdr tab list --workspace <ws>`（有清 worktree 时补 `git worktree list`），证实受管残留为 0 并出收尾摘要。

### 4.4 中途失败止损与远端解散

- **中途失败**：任一步非零立即停手，**绝不重试破坏性 `close`/`remove` 命令**。先只读重查现场，固定汇报四项：① 已清/已关清单；② 失败命令、退出码与 stderr；③ 现场实剩 pane/tab/label/worktree；④ 供人选的下一步（单步重试 / 交人手工关 / 维持现状）。
- **远端解散**：先 `herdr machine list --json` 与 `hao doctor --machine <m>`；全部 `hao`/`herdr` 命令统一加 `--machine <m>`。注意限制：`status --machine` 不扫描远端进程树、`stop --machine` 不杀远端本地子进程，清单必须标明请人确认远端无未保存工作；无真实远端 profile 时文档明注“仅桩验证，首次真机操作须人盯”。

### 4.5 worktree 清理（永不自动清）

- **两个时机**：① 编队解散时，与 pane/tab 同表盘点；② 编队不散、连续做多个目标时，每个目标的 PR 合并后清一次（不等解散；清前先确认对应成员已切出该目录或空闲）。
- **三个条件（须全部满足才列入可删，缺任一条即保留并在清单写明原因）**：① PR 已合并，或用户明确说这块工作不要了；② 工作树无未提交改动且无未跟踪文件；③ 无未推送提交。
- **三条保护**：① **只删这个 team 建的 worktree**（无快照下仅把受管成员 `cwd` 所在非主检出 worktree 列为候选并交人确认归属，不是本队建的哪怕干过活也不碰）；② 删前入清单给人看，用户点头才删；③ 顺序为先移除 worktree（`git worktree remove`），再删本地分支（`git branch -d`），不动远程分支除非用户另说。
- **永不自动清**：不满足条件或未获确认的 worktree 一直留着，等用户处理。

## 5. 额外的优化点（按优先级排序）

> 注：三档选型闸门（单代理 / 单代理+子代理 / 编队）已在 PR #32 落地，本设计不重复建设；下表 `hao-team/SKILL.md` 行号以 `main` 为准（PR #32 合并后整体下移约 10 行），实施时按小节标题定位。

| 优先级 | 优化点 | 解决的问题与现状依据 | 具体改法 |
|---|---|---|---|
| **P0** | 建队绑定 `--cwd` 与独立 worktree（默认推荐，不强制） | `hao-team/SKILL.md` L45 确认表无目录列、L55 `pane split` 未传 `--cwd`，工作者易落主检出（撞 `AGENTS.md` 与 `hao/SKILL.md` L110） | 确认表增“工作目录/分支”列，给写码成员默认填独立 worktree（不强制，用户确认时可改为同目录；只读角色可留主检出）；`tab create` 与每步 `pane split` 必传 `--cwd <path>` |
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
- **已选方案 6A（零破坏既有 7 条守卫 + 零多余往返；`hao clear` 本次不扩批量参数以保持 PR 最小）**：
  1. `tab_id`：直接取自已拿到的 `pane` JSON 的 `p.get("tab_id")`（**0 额外 herdr 调用**）；仅当 `tab_id` 非空时写入输出（真机 herdr 恒带 `tab_id`，老 stub 缺该键时输出与旧字节完全一致，7 条既有测试 0 改动全绿）。
  2. `hao list --tab <tab_id>`：按 `p.get("tab_id") == tab_id` 过滤（单机与 `--machine` 可用；与 `--all-machines` 互斥报 exit 2，因 `tab_id` 仅单机唯一）。
  3. `tab_label`：`cmd_list` 仅在显式传 `--tab` 或 `--tabs` 时调一次 `_tab_labels` 补写 `tab_label`（失败/找不到填 `None`）；`cmd_status` 在 `pane_obj.get("tab_id")` 非空时调一次 `herdr tab get <tab_id>` 补 `tab_label`（老 stub 无 `tab_id` 不触发，失败降级 `None`）。
  4. 备选 6B（无条件在所有 `list` 增调 `tab list` 并改既有守卫测试）已弃用；顺带在 `hao/references/workflow.md` 补 4 行“单成员上下文超 75% 原地换窗”约定。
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
| PR 2（`hao-team`） | `hao-team/references/layouts.md` | 新增 | 3 套预设字符画（含 4 pane 左 1 右 3 与 5 pane 左 2 右 3）、切分顺序、`--ratio` 实测语义、>5 pane 提示拆 tab、小终端策略（~85 行） |
| PR 2（`hao-team`） | `hao-team/references/teardown.md` | 新增 | 归属判定、解散清单表（含 worktree）、7 步收尾、worktree 清理（两时机/三条件/三保护/永不自动清）、失败汇报、远端限制、换窗与扩缩（~110 行） |
| PR 2（`hao-team`） | `tests/hao_team/test_skill.py` | 修改 | 扫描新增 references、行数上限（`layouts` ≤100、`teardown` ≤130）、禁 `--group`、必含关闭确认短语（+25 行） |
| PR 2（`hao-team`） | 根 `CHANGELOG.md`（及 `README*.md` 若调简介） | 修改 | 记录 `hao-team` 生命周期升级（+6 行） |

## 8. 分批与验收

- **PR 1（前置，分支 `feat/hao-list-status-tab`，独立 worktree）**：
  - 自动化验收：`cd tests/hao && python3 -m unittest discover -s . -p 'test_*.py'` + 离线模式 `PATH=/usr/bin:/bin "$(which python3)" -m unittest discover -s . -p 'test_*.py'` 全绿。
  - **真机验证 1**：在本地含 ≥2 个命名 tab 的 workspace 里跑 `hao list --tabs --json`、`hao list --tab <id> --json`、`hao status <pane> --json`，逐项核对 `tab_id`/`tab_label` 与 `herdr tab list` 完全一致。
- **PR 2（核心，分支 `feat/hao-team-lifecycle`，PR 1 合并后从 `origin/main` 切独立 worktree）**：
  - 自动化验收：`cd tests/hao_team && python3 -m unittest discover -s . -p 'test_*.py'`（含 `test_hao_directory_is_untouched` 全绿）+ `tests/hao` 回归全绿。
  - **真机验证 2（小终端布局）**：把测试终端缩至 `<160` 列（如 140×40），在自建测试 tab 中依次按 `layouts.md` 实跑三套预设（预设 3 测 4 pane 左 1 右 3 与 5 pane 左 2 右 3），记录每格 `rect.width` 与 `rect.height`，核实 `--ratio` 语义与等分效果，并验证 `<160` 列提示、`<40` 列与 `<20` 行告警边界。
  - **真机验证 3（真 agent 完整解散）**：在专用测试 tab 建 2–3 pane 真 agent 编队 → 先手动切入 1 个无 `hao-` label 的普通 shell pane，走解散确认**拒绝关 tab、只关受管 pane** → 再建纯受管测试 tab 走完整 7 步解散（含 `stop --waits`、可选 `--orphans` 遇 exit 6 跳过、`clean --dry-run` 经人确认后执行 → 退出验 `agent list` 消失且 `pane get` 为 `unknown` → `clear` → `pane/tab close` → `hao list` 确认 0 残留），确认绝不触碰调用者自身 pane。
  - **真机验证 4（worktree 清理）**：用测试分支新建 1 个本队 worktree 与 1 个预置“非本队”worktree → 先在本队 worktree 留 1 个未跟踪文件或未推提交，验证盘点将其**保留并写明原因** → 清干净并模拟 PR 已合/用户确认不要后，验证仅对用户点头且属本队的 worktree 按“先 `git worktree remove` 再 `git branch -d`（不动远程）”清理，非本队 worktree 纹丝不动。
  - **真机验证 5（远端解散）**：若无真实远端 machine profile，在 `teardown.md` 与 PR 说明中明确标注“远端解散仅桩验证，首次真机须人盯”。

## 9. 已定事项（2026-12-11）

1. **tab 默认策略（已定）**：默认在当前 tab 切兄弟 pane（不自动新开、不改既有 tab 名）；编队 ≥4 pane 或按布局算任一格 `<80` 列时提示是否新开专用 tab，由用户决定；保留复用已有空 tab。
2. **预设布局（已定）**：采用 3 套预设，**切分默认等分、不偏向哪一格，只有用户明确要求某一格更大时才用非等分比例**——`主从左右` 50/50（右侧上下等分）、`田字四格` 50/50（四格等分）、`一主多工` 50/50（4 pane 左 1 右 3、**5 pane 左 2 右 3，原左 1 右 4 作废**，列内等分），保留“不预设/复用空 pane”；超过 5 个 pane 时**提示并等用户同意**再拆双 tab（不强制）。
3. **解散三条硬规则（已定，不留例外）**：活跃 agent 优先让人优雅退出（不猜陌生 CLI 退出键）；永不关调用者自身 pane；永不自动带 `workspace close --group`。
4. **`hao` 独立前置 PR（已定）**：选方案 **6A**（`tab_id` 零额外调用始终透出、`tab_label` 仅在 `list --tab`/`--tabs` 与带 `tab_id` 的 `status` 中查，既有 7 条守卫不改）；本次**不给 `hao clear` 扩批量参数**。
5. **建队工作目录（已定）**：默认给写码成员填独立 worktree，**不强制**（用户可在确认表改为同目录）；协调者、架构师等只读角色可留主检出。
6. **worktree 清理（已定，补充）**：两时机（解散同表盘点 / 编队不散时每目标 PR 合并后清一次）、三条件全满足才可列删、三条保护（只删本队建、清单经人点头、先删 worktree 再删本地分支不动远程）、**永不自动清**。
