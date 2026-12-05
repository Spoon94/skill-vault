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

### 1. 技能形态与命名

- **技能名与目录**：新建顶层薄技能 `hao-team/`，仅含 2 份文档（零常驻进程、零代码耦合、零残留）：
  - `hao-team/SKILL.md`（≤ 150 行）：触发条件、4 问向导、Plan-then-Apply 确认闸门、本地/远端落地序列与失败止损。
  - `hao-team/references/cli-launch.md`（≤ 60 行）：CLI/模型参数的运行时探测与原生 `-- <args>` 透传模式（3 类常见形态，不写死 24 种 CLI）。
- **形态选择（纯文档引导，不做 CLI 包装器、不做 `hao` 子命令）**：
  1. 组队核心是自然语言追问、场景权衡、CLI 参数现场探测与人类审批，属于调用方 agent 的编排强项，不适合做成确定性单次 CLI；
  2. 避免违背 `hao` 边界（不记模型、不做流水线命令、不替 `herdr` 建 pane/启进程）；
  3. 现场调用 `hao formation --json`、`hao suggest`、`herdr agent start --help` 直接读取真值，零重复数据、零与 `hao` 漂移。

### 2. 自动组建团队（4 问 → 确认表 → 落地）

1. **4 问引导**：① 项目名（即跨机 `workspace name`，默认当前 workspace 名）及仅本机/含远端；② 问题与规模（单任务 / 需拆卡走门禁 / 涉安全、交互、性能等专项领域）；③ 选编队形态——先运行 `hao formation --json` 读现行编队，按 `hao/references/workflow.md` 决策表推荐（轻量 / `compact` 3-pane / `standard` 4-pane / 扩展拆 `projectmanager`+`reviewer` / +专项门），用 `hao suggest "<任务>" --json` 挑名字；④ 各槽的 CLI 类型与模型。
2. **防腐烂的模型/CLI 抽象（不硬编码 24 种 CLI）**：采用**「档位能力画像 × 运行时探测 × 原生透传」**三层分离：
   - 现场跑 `herdr agent start --help` 看支持的 `--kind`，用 `command -v <kind>` 核验目标机已装；
   - 按 `top`/`mid`/`low` 只描述能力要求，由用户选定 CLI 与模型；
   - 现场跑 `<kind> --help` 确认该 CLI 的模型参数写法（`cli-launch.md` 仅列 3 类通用模式：CLI flag 如 `--model`、环境变量 `pane split --env`、UI/配置切换如 `agy` 启后由人切换），经 `herdr agent start <name> --kind <kind> --pane <pane> -- <native-args>` 原样透传。
3. **Plan-then-Apply 落地**：先输出完整建队方案表（项目、机器、workspace、pane 复用/新建、角色/名/CLI/参数），**用户确认后**再依次执行 `herdr pane split --no-focus` → `herdr agent start` → `hao formation`（必要时 `hao name --role` 微调）→ `hao list --status --json` 验活；任一步失败即停并汇报已建资源。

### 3. 远程纳管（强确认闸门）

- **硬红线**：不自动安装/启动/重启远端 `herdr server`，不代跑 `herdr machine add` / `reconnect`（SSH 认证必须由人完成）。
- **步骤**：① 只读预检 `herdr machine list --json`（确认 `enabled: true`）与 `hao doctor --machine <m>`；② 只读查 `herdr --machine <m> workspace list` 与 `pane list`，检查同名项目 workspace 是否已存在及有无可复用空 shell pane；③ 向用户列出将在远端 `<m>` 创建的资源清单，**获明确确认后**执行：`herdr --machine <m> workspace create --label <project> --no-focus`（若缺）→ `pane split` → `agent start` → `hao formation`/`name --machine <m>`；④ 跑 `hao list --all-machines --project <project> --status --json` 验收跨机项目聚合，并提醒用户跨机 `ask`/`wait` 仅支持 `--text-only`（见 `hao/references/remote.md`）。

### 4. 与 `hao` / `herdr` 边界

定位：**`hao` 是基础能力，`hao-team` 是基于 `hao` 的 agent team 编排**。一句话概括：**`hao` 提供“能做什么”，`hao-team` 决定“这次该做什么、怎么做”，`herdr` 负责“真的去做”**。

| 职责 | 归属 | 说明 |
|---|---|---|
| 拓扑与进程原语（建 workspace/pane、启 agent、profile 状态） | `herdr` | 负责“真的去做”，唯一底层执行通道 |
| 角色目录/禁区、挂编队、成员快照、门禁协作（`ask`/`wait`/`say`/`status`） | `hao` | 提供“能做什么”，基础能力层，零改动 `hao/` |
| 交互选型、现场探测 CLI/模型参数、出表审批、串调 `herdr`+`hao` 建队与纳管 | `hao-team` | 决定“这次该做什么、怎么做”，独立薄编排层 |

**四条防耦合硬约束**：
1. **不改 `hao/`**：`hao-team` 不改动 `hao/` 的任何代码和文档（验收 P3-3 机检：`git diff --name-only origin/main..HEAD -- hao/` 为空）。
2. **不复制数据**：不复制 `hao` 的编队数据与角色目录，现场调 `hao formation --json` / `hao suggest` 读真值，零重复、零漂移。
3. **不越权代劳**：不替 `herdr` 建 pane/启进程，不替 `hao` 做任务协作（`ask`/`wait` 等一律由 `hao` 做）。
4. **只做编排**：只负责交互选型、现场探测 CLI/模型参数、出方案表请用户审批、串调 `herdr` + `hao` 落地（建队与远程纳管）。

### 验收标准

1. **P3-1 结构与仓库不变式（机检）**：`hao-team/SKILL.md` 与 `references/cli-launch.md` 存在；frontmatter 合法、`name == "hao-team"`、`description` ≤ 1024 字符且加引号（I1/I2）、声明 `HERDR_ENV=1`；不含 12 个旧带连字符角色名。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p3 && python3 -m unittest tests/hao_team/test_skill.py -v`（覆盖 P3-1～P3-3）。
2. **P3-2 命令自洽与红线护栏（机检）**：`hao-team/` 中所有 `hao` 命令通过 `hao.build_parser().parse_args(...)`；文档明确要求“用户确认后再创建资源”“人做 SSH 认证”“不自动装/启远端 server”，不把 `machine add`/`reconnect`/`server` 写成自动执行命令；纳入 `test_skill.py`。
3. **P3-3 不碰 `hao/` 与无静态模型表（机检）**：`git diff --name-only origin/main..HEAD -- hao/` 为空；`hao-team/` 不含硬编码 24-CLI 模型参数表，写明 `--help` 运行时探测 + `-- <args>` 透传；纳入 `test_skill.py`。
4. **P3-4 根索引同步（机检/人工）**：根 `README.md` 与 `README.zh.md` 的「操作与集成 / Operations and integrations」同步新增 `hao-team` 行且计数一致（7 → 8）。
5. **P3-5 端到端引导可读性（人工）**：通读 `SKILL.md` 与 `cli-launch.md`，确认 4 问向导清晰、复用 `hao` 编队数据无重复定义、远端路径如实注明仅桩验证与 `--text-only` 限制。

### 风险

1. **远端路径未真机验证**：本机无远程 profile，远端 `workspace create`/`pane split`/`agent start` 组合序列与错误提示只能靠 `herdr --help` 与文档校验，需后续在配置了远程机器的环境做实机冒烟。
2. **各 CLI 模型参数与非 CLI 切换差异**：部分 agent（如 `agy`）不在命令行选模型、部分 CLI 首次启动会弹登录/信任框阻塞 `agent start`（返回 `agent_not_ready`），必须在 `cli-launch.md` 写明遇阻塞停手请人处理。

### 不做

- 不改动 `hao/` 任何代码或文档；不在 `hao-team` 写 Python 流水线脚本或保存团队配置/模型偏好文件；
- 不硬编码 24 种 CLI 模型 flag 映射表；不代用户做 SSH 认证或装/启远端 `herdr server`；不做 P4 事件订阅。

## 任务清单

按依赖 T1（技能文档）→ T2（机检测试与索引）→ 终审。

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|
| T1 | 新建 hao-team 技能文档 | `hao-team/SKILL.md`、`hao-team/references/cli-launch.md` | P3-1、P3-2、P3-5 | done | feat/team-forge-skill | 0 |
| T2 | 机检测试与根索引 | `tests/hao_team/test_skill.py`、根 `README.md`、`README.zh.md` | P3-1～P3-4 | done | feat/team-forge-skill | 0 |

### 任务卡 T1 —— 新建 hao-team 技能文档

- **目标**：新建 `hao-team/SKILL.md`（≤150 行）与 `hao-team/references/cli-launch.md`（≤60 行），按 orion 的方案写：
  - SKILL.md：frontmatter（`name: hao-team`、`description` ≤1024 字符加引号、声明 `HERDR_ENV=1`）；触发条件；**4 问向导**（项目名与是否含远端 → 问题与规模 → 编队形态（复用 hao 编队数据）→ 各槽 CLI 与模型）；**Plan-then-Apply 确认闸门**（先出建队方案表请用户确认再落地）；本地/远端落地序列与失败止损；与 hao/herdr 的边界（hao 是基础能力、hao-team 是编排层，四条防耦合约束）。
  - cli-launch.md：CLI/模型参数的运行时探测（`herdr agent start --help`、`<kind> --help`、`command -v <kind>`）与原生 `-- <args>` 透传模式（3 类通用形态：CLI flag、环境变量、UI/配置切换），**不硬编码 24 种 CLI 模型参数表**；遇首次启动登录/信任框阻塞时停手请人处理。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-p3`，分支 `feat/team-forge-skill`。所有读写用绝对路径。
- **改动范围**：只新建 `hao-team/SKILL.md`、`hao-team/references/cli-launch.md`。不改 `hao/`、不改根 README（归 T2）。
- **验收（P3-1、P3-2、P3-5）**：frontmatter 合法、`name == "hao-team"`；文档里的 hao 命令能被 `hao.build_parser().parse_args()` 接受；明确写“用户确认后再创建资源”“人做 SSH 认证”“不自动装/启远端 server”；不含 12 个旧带连字符角色名；4 问向导清晰、复用 hao 编队数据无重复定义、远端路径注明仅桩验证与 `--text-only` 限制。
- **提交**：一个 commit，第一行 `feat(hao-team): add the thin team-orchestration skill docs`，末尾 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- **超时**：600 秒。**交付单**（≤20 行）：两份文档各写了什么、frontmatter 是否合法、4 问与确认闸门、边界与防耦合、验收输出、commit 哈希、拿不准。

### 任务卡 T2 —— 机检测试与根索引

- **目标**：①新建 `tests/hao_team/test_skill.py`，机检 P3-1～P3-3：frontmatter 合法（`name == "hao-team"`、description ≤1024 加引号、声明 HERDR_ENV=1）；`hao-team/` 中所有 hao 命令通过 `hao.build_parser().parse_args()`；文档含“用户确认后再创建资源”“人做 SSH 认证”“不自动装/启远端 server”；`git diff --name-only origin/main..HEAD -- hao/` 为空；`hao-team/` 不含硬编码 24-CLI 模型参数表、写明 `--help` 运行时探测 + `-- <args>` 透传；不含 12 个旧带连字符角色名。②根 `README.md` 与 `README.zh.md` 的「操作与集成 / Operations and integrations」同步新增 `hao-team` 行且计数一致（7 → 8）。
- **工作目录与分支**：同 T1。
- **改动范围**：`tests/hao_team/test_skill.py`、根 `README.md`、`README.zh.md`。不改 `hao/`。
- **验收（P3-1～P3-4）**：`cd /Users/spoon/Code/.worktrees/skill-vault-p3 && python3 -m unittest tests/hao_team/test_skill.py -v` 通过；根索引计数一致。
- **提交**：一个 commit，第一行 `test(hao-team): skill invariants and root index`，末尾同 T1。
- **超时**：600 秒。**交付单**（≤20 行）：测试覆盖哪些不变式、根索引改动、验收输出、commit 哈希、拿不准。

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-05 | G0 需求确认 | 确认 | 用户拍板 P3 推进（P1、P2 已完成待合并；P3 按 orion 建议做成独立薄技能） |
| 2026-12-05 | G1 方案门禁（hao-team） | 通过 | orion：方案全覆盖、可机检、顺序合理、无扩范围。提示：示例沿用通用占位名 myproject 不出现 skill-vault；T2 机检顺带断言代码块中不出现自动执行的 machine add/reconnect/server 命令 |
| 2026-12-05 | G2 交付门禁 T1 | 通过 | quill 重跑：frontmatter 合法（name=hao-team、description 引号、声明 HERDR_ENV=1）；必写短语齐全（用户确认后再创建资源/人做 SSH 认证/不自动装启远端 server）；无旧连字符角色名、无 skill-vault；代码块内 hao 命令均可被 build_parser() 接受；行数 100/32 ≤ 150/60。提交 8566a56 |
| 2026-12-05 | G2 交付门禁 T2 | 通过 | quill 重跑：test_skill.py 10 个全过（frontmatter、命令可解析、必写短语、代码块无红线命令、不碰 hao/、无静态模型表、无旧角色名、根索引计数 7→8 同步）。提交 f231791 |
