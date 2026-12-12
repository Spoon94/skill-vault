# 解散、调整与 worktree 清理

本页只读盘点，默认不改任何资源。**用户确认后再关闭资源**；没有明确同意，停在清单。

## 零快照保守归属

- pane 只认 `hao-` 协议标签。三条一票否决：普通无 `hao-` 标签的 pane、调用者自身 `$HERDR_PANE_ID`、`working`/`blocked` 或有在途任务且未获准打断。
- tab 须不是调用者自身 tab，且 `pane list` 核实 0 个混居普通 pane。
- workspace 须 `tab list` 核实已空，并做二次确认。
- 全机盘点出现 `unreachable` 时停手，先恢复连通再判归属。
- 永不加 `workspace close --group`；围栏内也不出现该参数。

## 解散清单模板

| 机器/类型 | workspace/路径 | tab/分支与检查 | pane | 名字/角色 | 状态/在途/干净与推送 | 拟执行动作 |
|---|---|---|---|---|---|---|
| `local` / pane | `w1` | `w1:t1` / 无混居 | `w1:p1` | `<name>` / `developer` | `idle` / 无 / 干净已推 | `hao clear <pane>` + `pane close` |
| `local` / tab | `w1` | `w1:t1` / 纯受管 | — | — | 空 | `tab close` |
| `local` / worktree | `<path>` | `<branch>` / PR 已合 | — | — | 干净、无未推 | `worktree remove` + `branch -d` |

## 7 步收尾

1. **只读盘点**：`hao list --all-machines --project <project> --status --json`（需要 tab 字段时本机另跑 `hao list --tabs --json`）、`herdr tab list`、`herdr pane list`、`hao status <pane> --json`、`git worktree list --porcelain`、`git status --porcelain`，并检查未推提交。判据：清单每行都有真实来源。
2. **出清单等同意**：按上表列出，等用户明确同意。判据：未获同意的行不动。
3. **停在途**：`hao abort <shortid> --interrupt`、`hao stop <pane> --waits`；`hao stop <pane> --orphans` 作可选下一步，遇 exit 6 记跳过；`hao clean --dry-run --json` 经人同意后再跑 `hao clean`（不带 `--all`）。判据：无 running 或已记录跳过原因。
4. **活跃 agent 优雅退出**：优先交给人在界面里退出，不猜退出键。判据：`herdr agent list` 无该名，且 `herdr pane get <pane>` 的 `agent_status` 为 `unknown`。
5. **剥离身份**：`hao clear <pane>`。判据：pane label 不再是 `hao-` 协议标签。
6. **由里到外关闭**：先关 pane，跳过自身；复查关 tab；复查关 workspace；按序清已批准 worktree。调用者在队内时，先清自身 label，再交人关最后一块 pane。判据：每一步复查通过后才进下一步。
7. **终态复验**：`hao list --all-machines --project <project> --status --json` 与 `herdr tab list` 确认 0 残留；worktree 列表复原。判据：清单与现场一致。

## 中途失败止损

- 遇非零即停，绝不重试破坏性 `close` / `remove`。
- 只读重查现场，固定汇报 4 项：已清/已关、失败命令与报错、现场实剩、可选下一步。
- 不猜失败原因，不用重跑掩盖。

## 驱逐 / 移除单个成员（真清理，禁只做 stop + clear）

**`hao stop <pane>` 只打断当前这一轮，`hao clear <pane>` 只清标签和名字；两者相加也不是移除。** 只有进程已退出（或随 pane 结束）、`hao-` 标签已清、pane 已关（除非人明确留空 shell）、全机复验无残留，才算移除完成。与换窗区分：换窗保留 pane 与 label，原地重开。

1. **核查与确认**：`hao status <pane> --json` + `herdr pane list`，确认不是自身 `$HERDR_PANE_ID`、是否占用独立 worktree；出示单行移除项，用户确认后再关闭资源。用户当场要求撤销刚误建的成员时，按明确指令直接走完本流程。
2. **停在途**：有 running 任务先 `hao abort <shortid> --interrupt`，再 `hao stop <pane> --waits`；可选 `hao stop <pane> --orphans`，遇 exit 6 记跳过入汇报。
3. **退出 agent 进程**：优先交人在界面优雅退出，不猜退出键；或经用户明确授权，由步骤 5 的 `pane close` 一并结束。判据：`herdr agent list` 无该名，`herdr pane get <pane>` 的 `agent_status` 为 `unknown`。
4. **清身份**：`hao clear <pane>`。判据：pane label 不再是 `hao-` 协议标签。
5. **关 pane 与复验**：`herdr pane close <pane>`，不关自身 pane、不误伤同 tab 其他成员；为其专建的 worktree 按上文三条件三保护经人确认后清理。最后跑 `hao list --all-machines --project <project> --status --json`、`herdr agent list`、`herdr pane list`，确认 pane、进程与编队名 0 残留。

**远端成员**：全部 `hao`/`herdr` 命令加 `--machine <m>`，顺序为 `status` → `stop --waits` → 交人优雅退出或经人确认强关 → `clear` → `herdr --machine <m> pane close <pane>` → `list --all-machines` 复验。`status --machine` 不报远端进程树，`stop --machine` 不杀远端本地子进程；关 pane 前请人确认远端无未保存工作。远端移除仅桩验证，首次真机须人盯。

## 远端解散

- 全部命令加 `--machine <m>`。
- `status --machine` 不报远端进程树；`stop --machine` 不杀远端进程。
- 远端解散仅桩验证；首次真机须人盯。

## 单成员换窗、扩缩与 worktree

- **换窗（上下文 ≥75%）**：`hao status <pane> --json` 确认无在途 → 优雅退旧 agent、不关 pane、不清 label → `herdr agent start` → `hao restore`。
- **扩编**：切 pane 传 `--cwd` → `herdr agent start` → `hao name <pane> <name> --role <role>`。
- **缩编**：被移除的成员按“真清理”五步走，保留其余 pane。
- **worktree 清理**：两个时机——解散同表，或编队不散但每个目标 PR 合并后清一次；清前确认成员已切出目录。
- **三条件全满才可列删**：PR 已合或用户明确说不要；无未提交、无未跟踪；无未推提交。缺一即留，并写明原因。
- **三条保护**：只删本队建、且由人确认归属的 worktree；清单点头后才删；先 `git worktree remove`，再 `git branch -d`，不动远程。
- **永不自动清**：worktree 与分支的删除都必须经人确认。
