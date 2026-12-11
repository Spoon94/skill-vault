# hao

`hao` 是在 herdr 上做**分档多 agent 协作**的 CLI——herdr 只是通道。它提供三件事：28 个带档位（top/mid/low）的角色目录（含默认编队）、按档位派活（简报长度与默认输出上限随档位收紧，贵模型只在最难处花钱）、任务级等待（等的是“这个任务完成”，不是“对方空闲”）。协作流程带门禁：需求确认、方案门禁、交付门禁、终审、验收。名字与角色的持久化、重启后的恢复是附带能力。角色定义见 `references/roles.md`，完整协作流程见 `references/workflow.md`。

## 前置条件

- POSIX（macOS/Linux；台账依赖 `fcntl`，Windows 原生不适用）
- herdr ≥ 0.9.5，且在 `HERDR_ENV=1` 的 pane 内运行
- python3 ≥ 3.9（仅标准库，无第三方依赖）
- 适用任何 herdr 支持的 CLI agent（`herdr agent start --help` 列出种类）
- `hao` 始终位于 skill 内，不复制、链接或安装到其他位置；用 `python3 <skill目录>/scripts/hao` 调用。下文 `hao` 均是该命令的简写。

## 30 秒上手：按角色派活

```bash
hao doctor                              # 自检
hao name w2:p9 hawk --role reviewer     # → agent hawk + label hao-hawk-reviewer；role=reviewer, tier=mid
hao ask w2:p9 "用三句话说明怎样做好代码评审" --wait --timeout 120   # JSON 带回 status/summary/role/tier/max_lines
```

长任务不要在前台等：派发后把 `hao wait` 放后台（agent 里前台命令受工具超时约束），返回里带 `shortid` 和一条可直接执行的 `next` 命令。`--wake` 也能用，但它依赖对方调用 `hao done`：

```bash
hao ask w2:p9 "跑完整测试并汇报" --mode file --timeout 600      # → {"shortid": "...", "next": "<python> <skill目录>/scripts/hao wait w2:p9 --token ... --mode file --timeout 600 --json", ...}
hao wait w2:p9 --token <shortid> --mode file --timeout 600      # 放后台执行
```

重启后从 label 恢复名字与角色：

```bash
hao restore --dry-run
hao restore
```

标准编队（细节见 `references/workflow.md`；把那里的协调者启动简报发给协调者即可开始）：

```bash
hao formation standard coordinator=w2:p9 architect=w2:p10 techlead=w2:p11 worker=w2:p12 --names heron,falcon,osprey,wren
```

## 命令面

| 命令 | 作用（`hao <cmd> --help` 有完整说明） |
|---|---|
| `hao name <target> <name> [--role ROLE] [--force] [--dry-run] [--machine MACHINE] [--json]` | 改 agent 名并把 label 设为 `hao-<name>[-role]`；省略 `--role` 沿用现有角色，`--role ""` 清除角色 |
| `hao clear <target> [--force] [--dry-run] [--machine MACHINE] [--json]` | 清除 hao- label 与 agent name |
| `hao formation [NAME] [PAIRS: POSITION=TARGET ...] [--names NAMES] [--force] [--dry-run] [--machine MACHINE] [--json]` | 一次给一组 pane 挂好编队；省略 NAME 列出可用编队；3 块 pane 用 `compact`（`hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names a,b,c`） |
| `hao suggest <task> [--json] [--live-names NAME] [--live-labels LABEL] [--custom NAME] [--machine MACHINE]` | 按任务关键词选名；`--custom` 校验自定义名 |
| `hao restore [WORKSPACE] [--workspace WORKSPACE] [--all] [--adopt] [--no-adopt] [--dry-run] [--pick PANE] [--machine MACHINE] [--json]` | 从 label 恢复名字与角色 |
| `hao ask <target> <text> [--wait] [--mode MODE] [--wake TARGET] [--timeout SECONDS] [--machine MACHINE] [--strict-ledger] [--text-only] [--max-lines N] [--json]` | 派任务；`--mode` 为 sentinel/lifecycle/file；不传时窄 pane（<40 列）自动用 file，否则 sentinel；`--wake` 完成后唤醒；`--text-only` 不给对方 `hao done` 命令；派发前取消目标 pane 上仍在 running 的旧任务（一个 pane 同时只有一个在途任务） |
| `hao wait <target> [TOKEN] [--token TOKEN] [--timeout SECONDS] [--mode MODE] [--machine MACHINE] [--no-agent] [--accept-unknown] [--json]` | 等任务完成；不传 `--mode` 时用台账记录的 mode，缺省 sentinel；`--json` 恒输出 JSON |
| `hao done [TOKEN] [--token TOKEN] [--summary TEXT] [--final] [--json]` | 写台账 done 并打印哨兵；省略 TOKEN 时按调用者 pane（`HERDR_PANE_ID`）上最新的 running 任务；JSON 走 stderr |
| `hao cancel <shortid> [--json]` | 只取消等待，不停止对方 |
| `hao abort <shortid> [--interrupt] [--json]` | 作废任务；`--interrupt` 另停对方 |
| `hao stop <target> [--dry-run] [--waits] [--orphans] [--machine MACHINE] [--json]` | 只停当前这一轮；它启动的后台命令不会停，`hao status <pane>` 看残留，`hao stop <pane> --waits` / `--orphans` 结束 |
| `hao list [WORKSPACE] [--workspace WORKSPACE] [--machine MACHINE] [--all-machines] [--project NAME] [--tab TAB] [--tabs] [--status] [--json]` | 列出 hao- pane（含 role、tier）；`--status` 补 presence/agent_status/agent_name；`--all-machines` 按 workspace 名跨机聚合（与 `--machine` 互斥，可选 `--project`，默认当前项目）；`--tab` 按 tab id 过滤，`--tab`/`--tabs` 补 tab_label（与 `--all-machines` 互斥），详见 `references/remote.md` |
| `hao status [TARGET] [--text] [--machine MACHINE] [--json]` | pane/agent/任务概览（role、tier、group、`presence`、`machine`；running 任务带 `suspected_missing_done`；`processes`/`waiters` 列出残留进程与等待方），默认当前 pane；`--machine` 查远端 pane（不报远端进程） |
| `hao say TEXT... [--strict] [--machine MACHINE] [--json]` | 发普通 prompt，不建任务；跨机器加 `--machine`；带 `--machine` 时必须给 target（否则 exit 2） |
| `hao result <shortid> [--target PANE] [--file PATH] [--allow-any-path] [--json]` | 读取结果或显式允许的文件 |
| `hao doctor [--machine MACHINE] [--json]` | 环境/机器自检 |
| `hao clean [--all] [--ttl SECONDS] [--dry-run] [--json]` | 清理终态/孤儿台账与结果目录 |

短别名：`n` name · `c` clear · `r` restore · `a` ask · `w` wait · `d` done · `l` list · `s` suggest · `st` status · `sy` say · `rs` result · `fm` formation。所有命令支持 `--json`；`ask`/`wait` 恒 JSON，该 flag 为 no-op。

`--machine` 放在位置参数前或后：`hao say --machine m1 w2:p9 "hi"`、`hao say w2:p9 "hi" --machine m1`；不能夹在中间（`hao say w2:p9 --machine m1 "hi"` 会被 argparse 拒绝）。

## 角色目录

28 个角色分五组；角色说明“做什么”，档位决定“怎么派活”。完整职责见 `references/roles.md`。

| 组 | 档位 | 角色 |
|---|---|---|
| 决策 | top | strategist · prodmanager · planner · architect · arbiter |
| 协调 | mid | projectmanager · orchestrator · techlead · synthesizer |
| 设计评审 | mid | designer · uxdesigner · reviewer · evaluator · analyst · auditor |
| 实施 | low | developer · frontenddeveloper · backenddeveloper · debugger · refactorer · testengineer |
| 支撑 | low | explorer · researcher · docwriter · devopsengineer · dataengineer · promptengineer · memorycurator |

角色名 7–20 个小写字母，不含连字符（`-` 是 label 分隔符）。命名与角色解耦：`suggest` 只选名字；新增角色只需在 `references/roles.md` 对应表加一行。每张表还有一列「禁区」（一条硬红线）；`ask` 把 `职责：…；禁区：…` 作为一行 `[ROLE …]` 锚点注入简报。

## 按档位派活

| 档位 | 简报 | 默认输出上限 |
|---|---|---|
| `top` | 精简简报 | 15 行 |
| `mid` | 与 `low` 共用的完整简报 | 40 行 |
| `low` / 无角色 | 完整简报 | 不限 |

`ask --max-lines N` 覆盖默认值：`0` 不限，负数 exit 2。返回 JSON 的 `role`、`tier`、`max_lines` 反映实际生效值。

## 等待与结果

完成必须有任务级证据：台账 `status=done`、对方屏幕上的哨兵 `HAO_DONE <token>`，或 file 模式的结果文件稳定；生命周期状态只作活动门槛，不是完成信号。答复载荷按优先级取：`summary`（对方调了 `hao done --summary`）→ 结果文件（file 模式读进 `tail`，文件随即删除）→ `tail`（从屏幕提取）。

`wait` 常用字段：`status`、`via`、`summary`、`tail`、`file`（台账 `summary` 与结果文件同时存在时的文件正文）、`last_line`、`tail_note`、`matched_line`、`result_path`、`result_consumed`。`ask --wait` 的返回还带 `role`、`tier`、`max_lines`、`mode`，能取到布局时另带 `target_cols`。`tail` 可能包含对方界面的思考过程，`last_line` 是最后一条非 UI 行；屏幕被审批框遮挡时 `tail` 可能为 null 并带 `tail_note`。

任务台账是运行时缓存：默认位于系统临时目录的 `hao-<uid>/tasks`（Linux 有 `XDG_RUNTIME_DIR` 则用其下 `hao/tasks`），file 模式的结果文件在同级的 `results/` 里按 pane 命名；`HAO_STATE_DIR` 可覆盖。任务被 `wait`/`result` 取走即删，不使用用户主目录或 XDG 状态目录。

| 模式 | 适用场景 |
|---|---|
| `sentinel`（宽 pane 默认，或显式指定） | 文本哨兵 + 台账；只在对方收尾且界面静止时读屏，~30 秒快路径后切 agent wait 兜底与大窗口重扫 |
| `lifecycle` | 以对方 `submit_seq` 为活动门槛；派发前若对方仍在 working，最多等 10 秒收尾；必须配 `--wait` |
| `file` | 对方把结果写进按 pane 命名的结果文件（`results/<pane>.md`，不含任务 id）；结果文件、台账 `done`、屏幕哨兵三者任一即完成，`via` 标明来源；文件读进 `tail` 后删除，`result_consumed` 标记已消费 |

`--timeout` 默认 1800 秒；超时 exit 4，错误信息带 `agent_status` 与下一步提示。

## 派活前要知道的几件事

- agent 内不要在前台运行 `hao ask --wait`：等待放后台并带 `--timeout`；不再需要时用 `hao cancel`。
- 长命令加 `timeout`；后台命令在任务结束前清理。
- 任务卡必须写明工作目录与分支的绝对路径，不让对端落到默认的主检出。
- **任务文本要自包含、有边界，并带上 `--timeout`。** 对端只能看到你发出的这段文字和它自己的工作目录。实测把一句“审查 PR 7”发给工作目录是 `/tmp` 的 pi，它花了几分钟去找是哪个仓库、哪个 PR，最后真的审了一个已合并的 PR，还在仓库里建了 worktree。
- 对方输入框必须为空；未提交的文字会被一起提交或丢失。
- 编队内一律 `--mode file`：结果文件、台账 `done`、屏幕哨兵三者任一即完成（`via` 标明来源），不依赖对方复述任务 id、不受 pane 宽度影响。
- 一个 pane 同时只跑一个任务：向同一个 pane 再派发会取消它上面还在 running 的旧任务，旧的等待方得到 exit 10（提示里写明被哪个任务顶替）；要并行就用多个 pane。
- 窄 pane（<40 列）不传 `--mode` 时自动用 file 模式，stderr 给一行提示；显式 sentinel/lifecycle 才会收到旧的文本哨兵警告，能取到布局时返回里带 `target_cols`。
- agent 里的等待放后台（前台命令受工具超时约束，默认 120 秒）；`--wake` 只在对方会调用 `hao done` 时作为补充。
- 对方干完活却不发完成信号时，`hao status` 会在该任务上标 `suspected_missing_done` 并给出 `next`；wait 则在超时返回（exit 4）。先读对方屏幕再决定重派还是上报，不要盲目重试。给 `low` 档角色设短的 `--timeout`。
- 弱模型不一定调用 `hao done`，`summary` 可能为空；这时看 `tail` / `last_line`。file 模式下 `hao done` 只是备份：等待方取走结果文件后它返回 exit 3，对端不必排查。
- 需要审批、或访问不到 hao 的对方用 `ask --text-only`，结果只走文本通道。
- `ask --wait` 返回时对方可能还在 working 一两秒；紧接着派下一个默认模式任务通常没问题。
- `agent_status=unknown` 加 `--accept-unknown`；无 agent 的 shell pane 用 `--no-agent` 或 `--mode file`。
- 跨机器加 `--machine`（含 `say`，带 `--machine` 时必须给 target）：未知 machine exit 7，herdr 不可达 exit 8。这条路径只用桩验证过，没有做过端到端的真机验证。
- 不要省略 `--timeout` 做长时间轮询。

## 命名与恢复

名字匹配 `^[a-z]{4,6}$`，per-machine 唯一；label 形如 `hao-<name>-<role>`，是名字与角色的唯一持久载体（零注册表）。旧 label 的非角色段原样保留（tier 为 null）。`restore` 从 label 恢复名字与角色，支持 `--workspace` / `--all` / `--pick` / `--dry-run` / `--adopt`，算法见 `references/restore.md`。

## 控制命令

- `cancel` / `abort`（不带 `--interrupt`）：只作废等待，不停止对方；目标 working 时输出 `peer_running:true`、`next`。
- `abort --interrupt`：先作废任务再停对方；blocked 需要 TTY 或 0600 授权。
- `stop <target>`：只停当前这一轮，不依赖任务记录；blocked 同样需要授权。
- 过期的 running 记录在 `clean`/`doctor` 中先查 target：目标已不存在才删，仍 working/blocked/unknown 或状态不可读则保留。
- 取消记录何时回收、审批文件格式等细节见 `references/protocol.md`。

## 输出契约与退出码

结果走 stdout（JSON 或单行文本）；失败原因走 stderr 一行；先看退出码再读 stderr。

```text
hao name: name 'forge' already taken by agent on w2:p9 (exit 6)
```

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 2 | 用法/参数错误 |
| 3 | target/task/result 不存在 |
| 4 | 超时 |
| 5 | blocked 或缺少授权 |
| 6 | 冲突、歧义、name taken |
| 7 | machine/profile 不可用 |
| 8 | herdr/server 错误 |
| 9 | 协议错误 |
| 10 | cancelled |

完整错误码与 JSON schema 见 `references/protocol.md`。

## 目录

```
hao/
├── SKILL.md                    # skill 入口与约束
├── README.md                   # 本文件
├── scripts/
│   ├── hao                     # CLI 主文件
│   ├── waiting.py              # 等待内核；加载时 exec 合并进 hao 命名空间，不是独立模块
│   ├── ledger.py               # 任务台账（per-shortid 锁 + 字段 merge）
│   └── names.py                # 词表与角色目录解析
└── references/
    ├── names.md                # 40 组 × 40 个名字及中英关键词
    ├── roles.md                # 28 个角色、档位与默认编队
    ├── protocol.md             # 等待协议、错误码、JSON schema
    ├── restore.md              # label 解析、pre-flight、adopt、清理
    ├── evidence-review.md      # G3 复核：证明阶梯与对抗缺陷门槛
    ├── decision-log.md         # 自主模式：追加式决策台账与交差核验
    ├── handoff-brief.md        # G4 汇报：待拍板简报与恢复胶囊
    ├── architect-principles.md # 架构师：边界、幂等、隔离与领域设计
    └── workflow.md             # 编队流程、门禁、交接格式与启动简报
```

## 测试

```bash
cd tests/hao
python3 -m unittest discover -s . -p 'test_*.py'       # 单元（589 个）
python3 integration/test_integration.py                  # 集成冒烟（需 HERDR_ENV=1）
python3 live/run_live.py --list                          # 可选真机场景，48 个（需 HERDR_ENV=1 + HERDR_WORKSPACE_ID；--quick 约 4 分钟，完整约 10 分钟；Claude Code 场景需 --kinds pi,claude）
```

## 从旧版本升级

旧版本（PR #9 之前）的台账在 `~/.local/state/hao/tasks/`；升级时若有未取走的任务，用 `HAO_STATE_DIR=~/.local/state/hao/tasks python3 <skill目录>/scripts/hao wait <target> --token <token>` 读取。只读旧目录，不迁移、不覆盖新台账。

旧 label 里的连字符角色不再被识别为已知角色（tier 为 null）；请用新角色名重新执行 `hao name … --role techlead` 或 `hao formation`。

## 设计文档与来源

- 当前设计：[docs/superpowers/specs/2026-11-26-hao-skill-design.md](../docs/superpowers/specs/2026-11-26-hao-skill-design.md)
- 历史设计：[docs/superpowers/specs/2026-11-22-herdr-agent-ops-design.md](../docs/superpowers/specs/2026-11-22-herdr-agent-ops-design.md)

全新创建（非 vendored）；名字词表由脚本生成并经保留字 + 敏感词校验。MIT。
