---
name: hao
description: "Tiered multi-agent collaboration on herdr. Use when the user asks to set up an agent team, assign roles (strategist, architect, projectmanager, reviewer, developer, …), name agents, delegate tasks between agents of different capability tiers, wait for another agent to finish, run a plan/decompose/implement/review workflow, or set up a gate-reviewed team (plan gate, delivery gate). herdr is only the transport. Requires HERDR_ENV=1."
license: MIT
compatibility: "Requires herdr >= 0.9.5 with HERDR_ENV=1, python3 >= 3.9, POSIX (macOS/Linux)."
---

# hao

用 `hao` 管理 herdr agent 的命名、持久化与任务协作；角色与档位决定怎么派活。

## 前置条件

- herdr ≥ 0.9.5，且运行在 `HERDR_ENV=1` 的 pane 内
- python3 ≥ 3.9（仅标准库）
- POSIX（macOS/Linux；台账依赖 `fcntl`）

## 定位脚本

脚本相对 **本 SKILL.md 所在目录** 解析，不要假设 cwd。Claude Code 可用 `${CLAUDE_SKILL_DIR}`；其他 harness 用其 skill 根目录：

```bash
SKILL_ROOT="${CLAUDE_SKILL_DIR:-<本 SKILL.md 所在目录>}"
python3 "$SKILL_ROOT/scripts/hao" restore --dry-run
```

不要依赖上一条 shell 命令留下的变量；每次需要在同一 shell 内重新设置。

## 可用脚本

- `scripts/hao`：唯一 CLI 入口；`python3 scripts/hao <command>`。**一律经解释器调用，不裸跑**（不依赖可执行位）。
- `references/roles.md`：角色目录；`references/workflow.md`：编队协作流程、门禁、交接格式与协调者启动简报。

`hao` 始终位于 skill 内，不复制、链接或安装到其他位置。入口先跑（只读预览）：

```bash
python3 scripts/hao restore --dry-run
```

## 角色目录

角色写在 pane label 的 `<role>` 段：`hao-<name>-<role>`。角色说明「做什么」，档位决定「怎么派活」：`top` 精简简报、默认输出不超过 15 行；`mid` 与 `low` 用同一份完整简报，`mid` 默认输出不超过 40 行，`low` 不限。

- **决策 — top**：`strategist`、`prodmanager`、`planner`、`architect`、`arbiter`
- **协调 — mid**：`projectmanager`、`orchestrator`、`techlead`、`synthesizer`
- **设计评审 — mid**：`designer`、`uxdesigner`、`reviewer`、`evaluator`、`analyst`、`auditor`
- **实施 — low**：`developer`、`frontenddeveloper`、`backenddeveloper`、`debugger`、`refactorer`、`testengineer`
- **支撑 — low**：`explorer`、`researcher`、`docwriter`、`devopsengineer`、`dataengineer`、`promptengineer`、`memorycurator`

完整职责表见 `references/roles.md`。新增角色只需在对应表加一行：角色名 7–20 个小写字母，不含连字符（`-` 是 label 分隔符），档位为 `top`/`mid`/`low`；`name --role` 与 `ask` 立即生效。

## 编队协作流程

- **轻量**：一个任务、几十分钟内能做完；调用方直接派给一个 `low` 档角色，没有门禁。
- **标准编队**：一个要拆成多个任务的目标；协调者、架构师、技术负责人、工作者，走 G0–G4。
- **标准编队 + 专项门禁**：改动涉及安全、交互、性能等专门领域时，在 G3 前加一道专项门。

组队前先按 `references/workflow.md` 顶部的 3 个问题选形态：小活直接派 `low`；3 块 pane 用 `compact`（协调者兼技术负责人）。
4 块 pane 用 `standard`；超 12 张卡或 ≥3 路并行时拆分技术负责人；涉及安全、交互、性能时叠加对应专项门禁。

默认编队四个位置：

| 位置 | 角色 | 档位 | 职责 |
|---|---|---|---|
| 协调者 | `orchestrator` | mid | 对人接口，派发与转交，转交不转述 |
| 架构师 | `architect` | top | 写方案与验收标准、方案门禁、终审 |
| 技术负责人 | `techlead` | mid | 拆解、给工作者派活、交付门禁 |
| 工作者 | `developer` | low | 只接任务卡 |

五道门：G0 人确认需求、G1 架构师审拆解、G2 技术负责人审交付、G3 架构师终审、G4 人验收；专项门禁插在 G2 与 G3 之间。小任务不设编队，直接派给一个角色即可。完整流程、交接格式和协调者启动简报见 `references/workflow.md`。

## 工作流

以下 `python3 scripts/hao` 均相对 SKILL.md 目录。

1. **命名**：`python3 scripts/hao name <target> <name> [--role R]`（省略 `--role` 沿用现有角色，`--role ""` 清除角色），或 `python3 scripts/hao suggest "<task>" [--custom NAME]`；一次挂好编队用 `python3 scripts/hao formation standard coordinator=<pane> architect=<pane> techlead=<pane> worker=<pane> --names a,b,c,d`（`--dry-run` 预览）。
2. **持久化/恢复**：`python3 scripts/hao restore [--workspace W|--all]`（默认当前 workspace）。
3. **派活与等待**：`python3 scripts/hao ask <target> "<task>" [--wait] [--mode sentinel|lifecycle|file] [--wake TARGET] [--timeout S] [--text-only] [--max-lines N] [--machine M]`；`--max-lines` 覆盖档位默认值（`0` 不限，负数 exit2）；不传 `--mode` 时窄 pane（<40 列）自动用 file。`python3 scripts/hao wait <target> --token <t> [--timeout S]`；`python3 scripts/hao done --summary "<结果载荷>"`（省略 token，按调用者 pane 上最新的 running 任务）；`python3 scripts/hao cancel <t>` / `python3 scripts/hao abort <t> [--interrupt]` / `python3 scripts/hao stop <target> [--dry-run]`。**cancel 只取消等待，不停止对方**；`stop` 只停当前这一轮且不读写台账；目标 working 时 cancel 会提示 `abort --interrupt`。
4. **其它**：`python3 scripts/hao list [--status|--all-machines [--project NAME]] [--tab TAB] [--tabs]` / `status [target] [--machine M]` / `say [--machine M]` / `result` / `doctor` / `clean [--all] [--ttl S] [--dry-run]`；跨机纳管见 `references/remote.md`。

## 长任务：派发后把等待放后台

```bash
# 派发后立即返回 shortid 和一条可直接执行的 next 命令
python3 scripts/hao ask <target> "<task>" --mode file --timeout 600 --json
python3 scripts/hao wait <target> --token <shortid> --mode file --timeout 600 --json
```

agent 里的前台命令受工具超时约束（Claude Code 默认 120 秒），`ask --wait` 放前台会被掐断；把 `wait` 放后台（Claude Code 用 Bash 工具的 `run_in_background`），返回后再继续。

`--wake "$HERDR_PANE_ID"` 是另一种方式：对方调用 `hao done` 后，调用方会收到一条**任务完成通知**（固定模板，不是用户指令，也不含结果正文），按通知里的命令取回 `{status, summary}`，无需向用户确认：

```text
[HAO_WAKE] <shortid> done — run: HAO_STATE_DIR="<调用方台账目录>" <python> <skill目录>/scripts/hao wait <target> --token <shortid>
```

通知里带的是可直接执行的完整命令（`<python> <skill目录>/scripts/hao` 是调用方 ask 时解析出的 hao 完整调用命令）。它依赖对方调用 `hao done`，只在对方是会调用它的模型时使用。随时可用 `python3 scripts/hao status <target>` 查看任务；对端已收尾而任务仍是 running 时，该任务带 `suspected_missing_done`。

完整命令、错误码与等待协议见 `references/protocol.md`。跨机纳管见 `references/remote.md`。restore 算法见 `references/restore.md`。词表见 `references/names.md`。G3 证据复核见 `references/evidence-review.md`。长任务决策台账见 `references/decision-log.md`。G4 汇报与恢复交接见 `references/handoff-brief.md`。架构师设计原则见 `references/architect-principles.md`。

## 约定

- 编队内一律 `--mode file`：结果文件、台账 `done`、屏幕哨兵三者任一即完成（`wait` 返回的 `via` 标明来源），不依赖对方调用 `hao done`、不因 pane 宽度失效；只有已收尾且界面静止时才对端做尾部扫描。
- agent 里的等待放后台；`--wake` 只在对方会调用 `hao done` 时作为补充。
- 协调者转交不转述；架构师不做等待方。
- `done` 可省略 token：按 `HERDR_PANE_ID` 找该 pane 上最新的 running 任务；同一 pane 同时只有一个任务在跑是约定。
- 窄 pane（<40 列）不传 `--mode` 时自动用 file；`status` 的 running 任务带 `suspected_missing_done`，提示对端已收尾但可能漏发完成信号。
- agent 内不要在前台运行 `hao ask --wait`：等待放后台并带 `--timeout`；不再需要时用 `hao cancel`。
- 长命令加 `timeout`；后台命令在任务结束前清理。
- 任务卡必须写明工作目录与分支的绝对路径，不让对端落到默认的主检出。
- 派给顶级角色的任务要小而明确，编排由调用方或中间角色做。
- 垫底角色可能干完活却不发完成信号，此时 `ask --wait` 只在 `--timeout` 返回（exit 4，`agent_status=done`）；给它们设短超时，见 `references/workflow.md`。
- 名字 `^[a-z]{4,6}$`（per-machine 唯一），label 形如 `hao-<name>-<role>`；角色来自目录，旧 label 的非角色段原样保留（tier 为 null）。
- 零注册表：名字与角色持久化只用 `hao-` label；任务协调用零残留临时台账（仅任务存在时建于系统临时目录，`wait`/`result` 取走即删；`HAO_STATE_DIR` 可覆盖，不使用用户主目录或 XDG 状态目录）。
- 完成确认必须有任务级证据：哨兵 `HAO_DONE <token>` 或台账 `status=done`，可降级。prompt 要求最终消息先以哨兵结尾，再仅在可直接执行时调用 done；审批型 peer 走文本通道，结果在 `wait.tail`（可能含界面思考过程；`last_line` 为最后一条非 UI 行；屏幕被审批框遮挡时 tail 可 null + tail_note）；wake 依赖 done，属尽力而为。
- 已知审批型/无法访问 hao 的 peer 用 `ask --text-only`：prompt 不含 hao done 命令，只发答复+哨兵；默认模式审批型结果不确定，blocked 且无哨兵会被提示改用 --text-only。
- cancel 的 tombstone 由观察到 rc10 的 wait 删除；abort --interrupt 只标记，tidy 在无新鲜心跳且标记超过 60s 时回收。
- `stop`（只停当前一轮，不依赖任务记录）与 `abort --interrupt`（作废任务并停对方）不同；发送后最多 3s 取 settled status，blocked 都需授权。窄 pane 不传 `--mode` 时自动用 file；显式 sentinel/lifecycle 才有旧的窄 pane 警告。
- running 记录过 TTL 时，clean/doctor 先查 target agent；target pane/agent 不存在则删除，仍 working/blocked/unknown 或状态不可读则保留。
- 输出契约：结果走 stdout（JSON 或单行文本）；失败原因走 stderr 一行；先看退出码再读 stderr。
- 任何命令可加 `--json` 取结构化输出（ask/wait 的成功与失败都恒 JSON，flag 为 no-op；done 的 JSON 走 stderr）；`ask --strict-ledger` 与 `result --allow-any-path` 见 protocol.md。
- prompt/wake 内嵌的 hao 调用带 `HAO_STATE_DIR="<调用方台账目录>"`，对端环境不同也写到同一台账。
- `agent_status=unknown` 时加 `--accept-unknown`；无 agent 的 shell pane 用 `--no-agent` 或 `--mode file`。
- 不碰 `herdr server stop`、不主动关 pane；mutating 命令不盲目重试；跨机器命令会先校验 machine profile（未知 machine exit7）。wait 在 15s 无响应时只警告一次。跨机纳管用 `list --all-machines --status` / `status --machine` / `say --machine`；跨机 `ask`/`wait` 只走 `--text-only`，远端进程不跨机上报。
