---
name: hao-team
description: "Plan-then-apply team formation for herdr agents. Use when the user asks to build or reshape an agent team, start agents in panes, choose a CLI or model per role, or manage a team across machines. It asks four questions, reads hao's live formation and name data, probes each CLI at runtime, and creates resources only after the user confirms the plan. Requires HERDR_ENV=1 and the hao skill."
license: MIT
compatibility: "Requires herdr >= 0.9.5 with HERDR_ENV=1, python3 >= 3.9, POSIX (macOS/Linux), and the hao skill."
---

# hao-team

**`hao` 是基础能力，`hao-team` 是基于 `hao` 的 agent 团队编排层。** 一句话：`hao` 提供“能做什么”，`hao-team` 决定“这次该做什么、怎么做”，`herdr` 负责“真的去做”。

本技能只有文档：不写 Python 流水线脚本，不保存团队配置或模型偏好，不复制 `hao` 的编队与角色数据。

## 触发条件

- 用户说“组建团队 / 建队 / 招几个 agent / 分配角色 / 给每个角色选 CLI 或模型”。
- 用户要把现有团队扩成多 pane、多机器，或问“这个任务该用轻量还是编队”。
- 用户已经有任务目标，但还没有 pane、角色、名字或模型方案。
- 用户要解散团队 / 收队 / 给单个成员换窗 / 扩编或缩编。

## 先判：该不该建队

不要默认建队。跑 `hao doctor` 和走 4 问向导之前，先从轻到重过一遍：

1. **单代理**：一个窗口装得下、步骤不多、有机械检查兜底。直接在当前会话做，不建队。
2. **单代理加子代理**：只需要卸载大阅读、并行做只读探索，或者做一次轻量复核，而且不需要跨 CLI、跨机器、跨天，也不需要人盯着过程。留在当前会话用子代理，不建队。
3. **编队**：需要不同模型的独立复核、写和审分开且可审计、人能看见每个 pane 并随时接手，或者要跨天跨机器。继续往下走；建队后的规模和形态按 `../hao/references/workflow.md` 选。

逐维对比、实测数字和避坑清单见 `references/mode-selection.md`。

## 开始前

`hao` 必须已安装且可用。下文 `hao` 指 `python3 <hao技能目录>/scripts/hao`（与本技能同级，例如 `../hao`）。先确认基础能力：

```bash
hao doctor
```

探测不到 `hao` 时停手：先装好 `hao`，不要在本技能里重建角色或编队数据。

再跑全机盘点，确认没有可复用的现有成员：

```bash
herdr machine list --json
hao list --all-machines --project <project> --status --json
```

`unreachable` 非空时停手报人；同角色 `online` 成员直接复用，不新建。盘点结果写进确认表。

## 4 问向导

按顺序问，一次问一个；用户答完再进入下一问。**问完并确认方案前，不创建任何资源。**

1. **项目与范围**：项目名（即跨机 workspace name，默认当前 workspace 名）；只在本机，还是包含远端机器（哪些 `<m>`）。先跑全机盘点：同项目已有同角色 `online` 成员时复用，`unreachable` 非空时停手报人。再问两个子项：**放哪里**：默认留在当前 tab 切兄弟 pane，不改用户 tab 名；编队 ≥4 个 pane，或按布局算任一格 <80 列时，提示是否新开专用语义 tab（用户决定，不自动开；可复用已有空 tab）。**工作目录与分支**：写码成员默认推荐独立 worktree（不强制，确认表可改同目录；只读角色可留主检出）。
2. **问题与规模**：当前要解决什么问题？是一步能完成的小活、要拆多张卡走门禁，还是涉及安全、交互、性能等专项领域？
3. **编队形态**：先跑 `hao formation --json` 读现行编队，再按 `../hao/references/workflow.md` 顶部的场景决策表推荐：轻量（不建队）、`compact`（3 pane）、`standard`（4 pane）、扩展（`projectmanager` + `reviewer`）、按需叠加专项门。名字用 `hao suggest "<任务>" --json` 选。选定人数后，按 `references/layouts.md` 给三套等分预设供选（默认等分；`>5` pane 先问再拆双 tab）。不要在本技能里复制编队或角色表。
4. **各槽 CLI 与模型**：每个位置问 CLI 类型（从 `herdr agent start --help` 的 `--kind` 选）与模型参数（按 `references/cli-launch.md` 现场探测；用户可以选择“启动后在界面里切换”）。

把推荐理由和备选一并说清；用户改主意时回到对应问题，不要偷偷改方案。

## 确认闸门：先出表，后落地

把方案整理成一张表，请用户确认；**用户确认后再创建资源**，**用户确认后再关闭资源**。表里至少有：

| 项目 | 机器 | workspace | tab（当前/新建+名） | 布局 | pane（复用/新建） | 角色 | 名字 | CLI kind | 模型参数/切换方式 | 工作目录/分支 |
|---|---|---|---|---|---|---|---|---|---|---|
| `<project>` | `local` / `<m>` | 复用/新建 | 当前 / 新建 `<name>` | `<preset>` | `<p1>` 新建 | `<role>` | `<name>` | `<kind>` | `--model <value>` 或启动后手切 | `<dir>` / `<branch>` |

确认前的动作只能是只读：`hao formation --json`、`hao suggest "<任务>" --json`、`hao doctor`、`herdr ... list`、`command -v`、`--help`。确认后才允许 `workspace create`、`pane split`、`agent start`。用户没说“确认/开始/可以”就继续等，不要用沉默当同意。

## 本地落地序列

```bash
# 1. 需要新 tab 时先建；记 tab_id 与 root pane id
herdr tab create --workspace <ws> --cwd <dir> --label <name> --no-focus

# 2. 按 references/layouts.md 切 pane；每步传 --cwd
herdr pane split <root> --direction right --ratio 0.5 --cwd <dir> --no-focus

# 3. 启动 agent；-- 之后是现场探测到的原生参数，原样透传
herdr agent start <name> --kind <kind> --pane <pane> -- <native-args>

# 4. 挂编队（compact 3 pane；standard 换成四个位置）
hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names <a>,<b>,<c>

# 5. 需要微调角色或名字
hao name <pane> <name> --role <role>

# 6. 验活：tab 字段 + 宽高自检
hao list --tabs --json
herdr pane layout --pane <p1>
```

任一格 <40 列或 <20 行时，提示换布局或拆 tab。

**失败止损**：任一步非零就停，不盲目重试。汇报已经创建了哪些 pane/agent、停在哪一步、下一步需要用户决定什么。`agent start` 因登录/信任框阻塞时按 `references/cli-launch.md` 停手请人处理。

## 远端落地

硬红线：**人做 SSH 认证**；agent 不代跑 `herdr machine add` / `reconnect`，**不自动装/启远端 server**。需要这些动作时停手，把命令和原因告诉用户，由人执行。

1. **只读预检**：`herdr machine list --json`（确认 profile `enabled: true`）；`hao doctor --machine <m>`。
2. **只读盘点**：`herdr --machine <m> workspace list`；`herdr --machine <m> pane list --workspace <ws>`。确认同名项目 workspace 是否存在、有没有可复用的空 shell pane。
3. **再出表**：列出将在远端 `<m>` 创建的资源，等用户明确确认后再执行：
   - `herdr --machine <m> workspace create --label <project> --no-focus`（缺 workspace 时）
   - `herdr --machine <m> tab create --workspace <ws> --cwd <dir> --label <name> --no-focus`
   - `herdr --machine <m> pane split <root> --direction right --ratio 0.5 --cwd <dir> --no-focus`
   - `herdr --machine <m> agent start <name> --kind <kind> --pane <pane> -- <native-args>`
   - `hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names <a>,<b>,<c> --machine <m>`，或用 `hao name <pane> <name> --role <role> --machine <m>` 微调。
4. **验活**：`hao list --all-machines --project <project> --status --json`。
5. **限制**：跨机 `ask`/`wait` 只走 `--text-only`；`status --machine` 不报远端进程；本机没有远程 profile 时这条路径**只用桩验证过**，首次真机操作要人盯。

远端完成通道不成立（远端没有调用方的 `hao` 与台账），跨机协作按 `../hao/references/remote.md` 的文本通道约定执行。

## 解散与调整（换窗 / 扩缩 / worktree）

- **用户确认后再关闭资源**；没有明确同意，只出清单。
- **禁止只做 `hao stop <pane>` + `hao clear <pane>`**：那只是逻辑摘牌，进程和 pane 还在；单成员移除按 `references/teardown.md` 的真清理走完并全机复验。
- 活跃 agent 优先交人在界面里优雅退出；不猜退出键。
- 永不关调用者自身 pane；永不自动加 `workspace close --group`。
- 7 步解散（盘点 → 清单同意 → 停在途 → agent 退出 → `hao clear <pane>` → pane/tab/workspace 复查 → 终态复验）见 `references/teardown.md`。
- 单成员换窗（上下文 ≥75%）、扩编、缩编与 worktree 清理也见 `references/teardown.md`；worktree 永不自动清。

## 与 hao / herdr 的边界（四条防耦合约束）

1. **不改 `hao/`**：只读它的命令与数据，不改其代码或文档。
2. **不复制数据**：编队、角色、名字都现场调 `hao formation --json` / `hao suggest "<任务>" --json` 读真值，不在本技能重复定义。
3. **不越权代劳**：不替 `herdr` 建 pane/启进程（确认后的编排调用除外），不替 `hao` 做 `ask`/`wait` 等任务协作。
4. **只做编排**：交互选型、现场探测 CLI/模型参数、出方案表请用户审批、串调 `herdr` + `hao` 落地与纳管。

## 不做

- 不硬编码 CLI/模型参数表；不猜某 CLI 的模型 flag。
- 不自动装、启、重启远端 `herdr server`；不代做 SSH 认证。
- 不保存团队配置、模型偏好或快照文件；每次按现场真值重新计算。
- 不替 `hao` 做任务等待与完成确认；那属于 `hao`。
- 不自动新开或拆 tab；不自动清 worktree；不自动传 `workspace close --group`；不关调用者自身 pane。
