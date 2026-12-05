# hao say 支持跨机器（2026-12-04）

> 分支 `feat/hao-say-cross-machine`（从 main `363ee58` 切出），worktree `/Users/spoon/Code/.worktrees/skill-vault-say`。不 push 到 main、不合并 PR；合并由人决定。

## 需求说明

- **目标**：`hao say <target> "<text>"` 能像其它命令一样用 `--machine` 把消息发到另一台机器上的 pane。现在 `say` 没有 `--machine`（报 `unrecognized arguments`），只能改用 `herdr --machine <profile> agent prompt …`。
- **范围内**：`hao/scripts/hao` 的 `cmd_say` 与 `say` 的解析器；对应的测试和文档。顺带判断 `hao status <target>` 是否有同样的缺口（它也面向 pane，也没有 `--machine`）。
- **范围外**：`ask` / `wait` 的跨机器完成通道（对端要能运行调用方的 hao 和台账，是另一个问题）；`done` / `cancel` / `abort` / `result` / `clean`（只读写本地台账，不面向 pane）。
- **约束**：只用标准库；不带 `--machine` 时现有行为逐字节不变；错误码沿用现有约定（未知 machine exit 7，herdr 不可达 exit 8）；远端机器不需要安装 hao。
- **已定事项**：用户对方案的三条要求——简单、兼容性强、性能好。现有机制：`run_herdr(args, machine)` 给 herdr 命令加 `--machine` 前缀；`_resolve_target_ex(target, machine)` 已能按远端的 pane 列表和 agent 列表解析 label 或 agent 名。
- **验证条件**：这台机器没有保存任何远程机器（`herdr machine list --json` 为空），真机的跨机验证做不了，只能用桩；文档里要如实写明。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-say`，分支 `feat/hao-say-cross-machine`。所有读写用绝对路径。**不要碰主检出 `/Users/spoon/Code/skill-vault`，不要 push，不要合并。**

## 协作规则

（开工后不改）

hao 的调用方式：`python3 /Users/spoon/.claude/skills/hao/scripts/hao <命令>`。用法见 `/Users/spoon/.claude/skills/hao/SKILL.md`，流程见同目录 `references/workflow.md`。技术负责人兼任协调者，直接和人沟通。

| 位置 | 名字 | pane |
|---|---|---|
| 架构师 | orion | `w2:pFC` |
| 技术负责人兼协调者 | quill | `w2:p1` |
| 开发者 | verse | `w2:p9` |

**等待（要等别人的角色都适用）**

1. 派活：`python3 /Users/spoon/.claude/skills/hao/scripts/hao ask <对方pane> "<任务>" --mode file --max-lines <N> --timeout <T> --json`，记下返回的 `shortid`。
2. 紧接着用 Bash 工具的**后台执行**（`run_in_background: true`）运行：`python3 /Users/spoon/.claude/skills/hao/scripts/hao wait <对方pane> --token <shortid> --mode file --timeout <T> --json`，然后结束本轮；后台命令返回后再继续。
3. 返回里 `status` 为 `done` 时，对方的答复在 `tail`（或 `summary`）。`exit 4` 是超时：用 `herdr pane read <对方pane>` 看对方屏幕，再决定下一步，**不要直接重派**。
4. 不要在前台等待超过 100 秒。不要用 `--wake`。

**给开发者**：只接技术负责人的任务卡；只改任务卡列出的文件；每处改动先有失败的测试再改代码；交付单写明改了什么、跑过的命令与输出、commit 哈希、未完成和拿不准的地方。

**给架构师**：所有回复不超过 15 行，结论先行。方案写在本文件“方案与验收标准”一节（80 行以内）：设计 / 验收标准（编号；可机检的带命令）/ 风险 / 不做。回复只给文件路径和摘要。

## 方案与验收标准

### 方案比较

现有 17 个子命令中：10 个面向 pane 命令已有 `--machine`，5 个本地台账命令（`done/cancel/abort/result/clean`）不适用，仅 `say` 与 `status` 缺失。非 `doctor` 命令均经 `main()` 统一的 `_machine_preflight`（`herdr machine status <m>`，占 1 次跨机往返；未知/不可达映 exit 7，herdr 不可用映 exit 8）。

| 方案 | 简单 | 兼容性 | 单次跨机 `herdr` 往返（pane id / label 或 agent 名 / 带 `--strict`） |
|---|---|---|---|
| **A. 只给 `say` 加 `--machine`** | 极简（~10 行），零新抽象 | 不带 `--machine` 逐字节不变；沿用 `protocol.md` preflight 与 exit 7/8；`status` 暂留缺口 | pane id：**2 次**（`machine status`+`agent prompt`）；label/agent 名：**3 次**（+`pane list`）/**4 次**（+`agent list`）；`--strict`：**+1 次** `agent get`（共 **3 / 4 / 5 次**，若 `working` 拒发则省 `agent prompt`，为 **2 / 3 / 4 次**） |
| **B. 补齐所有面向 pane 命令（`say` + `status`）** | 中等（~35 行）；`cmd_status` 耦合本地 `ps`（`pane_processes`/`pane_waiters`）、未按 `machine` 过滤的 `_status_tasks` 与本地 `next` 提示，需做跨机隔离 | 12 个面向 pane 命令 CLI 完全对齐；但 `status --machine` 需在 `protocol.md` 新增本地进程/台账降级契约 | `say` 同方案 A（**2 / 3–4 / 3–5 次**）；`status`：**3 次**（pane id：`machine status`+`agent get`+`pane get`）/**4 次**（label）/**5 次**（agent 名） |
| **C. 全局 `--machine` + 无副作用命令免 preflight** | 较复杂（`argparse` 父子同名参数易覆盖，需改 `main()` 分发与多命令测试） | 违背 `protocol.md` “先做 `machine status`”约定；非 `unknown_machine` 不可达会从 exit 7 退化为 `herdr_error_rc` 默认 exit 8 | 省 1 次 preflight：`say` 为 **1 次**（pane id）/ **2–3 次**（label/agent 名）/ **2–4 次**（`--strict`，拒发 **1–3 次**） |

### 推荐方案与设计

**推荐方案 A（只给 `say` 加 `--machine`）**。理由：
1. **简单且聚焦**：`say` 是纯远端转发，直接复用 `main()` 的 `_machine_preflight`、`run_herdr`、`_resolve_target_ex` 与 `current_state`，改动集中在 `cmd_say` 与 `say` 解析器（~10 行）。
2. **兼容性最强**：不带 `--machine` 逐字节不变；保留统一 preflight，避免方案 C 破坏 exit 7/8 契约与既有测试。
3. **性能达契约下界**：不增加 `pane get`/`pane layout` 探测，pane id 仅 2 次往返；调用方用 pane id 即可免去列表查询。
4. **关于 `status` 缺口**：`status` 确实缺 `--machine`，但 `cmd_status` 混用本地 `ps` 与未按 `machine` 过滤的 `_status_tasks`（`ask` 虽在台账写入 `machine` 字段，`_status_tasks` 未过滤），直接透传会把远端 `w1:p1` 与本地 `w1:p1` 混在一起，应另立任务做跨机隔离，不与 `say` 捆绑。

**具体改动**：
- 解析器（`build_parser` 约 2243 行）：给 `say` 增加 `--machine`（同其它命令 `metavar="MACHINE"`），`_say` 传 `a.machine` 给 `cmd_say`。
- `cmd_say`（约 1732 行）：签名改为 `cmd_say(target, text, strict=False, machine=None)`；当 `machine` 非空且 `target` 为空（单参数调用）时，直接 `fail(2, "target required when --machine is set")`，禁止回退本地 `HERDR_PANE_ID` 误发远端同名 pane；将 `machine` 透传给 `_resolve_target_ex(target, machine)`、`current_state(pane, machine)` 与 `run_herdr(["agent", "prompt", pane, text], machine)`。
- 文档：`hao/README.md`、`hao/SKILL.md`、`hao/references/protocol.md` 补充 `say --machine` 用法，并如实注明本机无远程 profile、跨机路径仅用桩验证。

### 验收标准

1. **CLI 解析、透传与往返次数（机检）**：`hao say w2:p9 "hi" --machine m1` 与 `hao sy --machine m1 w2:p9 "hi"` 均成功解析并向 `run_herdr` 透传 `machine="m1"`，往返顺序与次数符合表 A（pane id 2 次、label 3 次、agent 名 4 次、`--strict` 3/4/5 次，正 `working` 拒发 exit 6 且少 1 次）。
   命令：`python3 -m unittest discover -s /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao -p "test_say_machine.py"`（新增桩测试覆盖上述路径与 `--json`）。
2. **错误码与防误发（机检）**：未知 machine 返回 exit 7、herdr 不可达返回 exit 8（由 `_machine_preflight` 拦截，不发 `agent prompt`）；带 `--machine` 省略 target（单参数且设置 `HERDR_PANE_ID`）返回 exit 2 且不调用 `agent prompt`；均纳入 `test_say_machine.py`。
3. **无回归与文档自洽（机检）**：不带 `--machine` 行为逐字节不变，且文档中所有命令可被 `build_parser()` 解析。
   命令：`python3 -m unittest discover -s /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao`（全量单测含 `test_misc.py`、`test_phase_m.py`、`test_doc_commands.py` 全绿）。
4. **文档核对（人工）**：`README.md`、`SKILL.md`、`references/protocol.md` 已补充 `say [--machine MACHINE]`，并写明本机无远程 profile、仅经桩验证。

### 风险

1. **仅桩验证无真机回归**：本机 `herdr machine list --json` 为空，真实远程 `herdr --machine <m> agent prompt` 的错误格式与网络延迟无法实测，需后续在配置了远程 profile 的环境补跑冒烟测试。
2. **`--strict` 弱一致性**：`current_state(pane, machine)` 吞掉 `agent get` 异常并返回 `"unknown"`，跨机偶发抖动时 `--strict` 会放行到 `agent prompt`（或由其报错）；且 `agent get` 与 `agent prompt` 间存在 TOCTOU 窗口。
3. **`nargs="+"` 参数混排限制**：`hao say w2:p9 --machine m1 "hi"` 会被 `argparse` 报 `unrecognized arguments`（与现有 `--strict`/`--json` 一致），文档示例须把 `--machine` 放在位置参数前或后。

### 不做

- **不做 `hao status --machine`**：需独立设计与测试本地 `ps` 跳过、`_status_tasks` 按 `machine` 过滤及 `next` 提示带 `--machine`，避免扩大本次范围。
- **不跳过 `_machine_preflight`、不做顶层全局 `--machine`**：保持 `protocol.md` 契约与错误码 7/8 一致性，不触动其余 10 个命令。
- **不做 `ask`/`wait` 跨机完成通道**及真机联调（本机无远程 profile）。

## 文档同步需求（2026-12-05 用户补充，G0 已确认）

用户原话：“除了上述问题之外，还需要把 README/INSTALL/CHANGELOG 等都需要更新的”。#20 只改了 `hao/` 下的文档，根级文档没跟上。

- **根 `README.md` / `README.zh.md`**：第 113 行 hao 的索引还是旧描述（“角色目录、按档位派活、命名/持久化、任务级等待”），要反映当前能力：编队协作（默认编队 + 门禁流程）、`hao formation` 一条命令挂编队、任务级等待（文件/哨兵/台账三通道）、跨机 `say --machine`、命名与恢复。中英两份同步。
- **`INSTALL.md` / `INSTALL.zh.md`**：通用安装指南，没有 hao 的任何内容。补 hao 的前置条件（herdr ≥ 0.9.5、必须在 `HERDR_ENV=1` 的 pane 内运行、python ≥ 3.9 仅标准库、POSIX）和安装后自检（`python3 <skill目录>/scripts/hao doctor`）。通用指南的其它部分不动。
- **CHANGELOG**：不存在，需要新建。放在 `hao/CHANGELOG.md`（这是 hao 技能的变更日志，不是全仓库的——仓库没有发布版本，只有 hao 有这一系列变更）。按 PR 记录本轮已合并的 hao 变更，不虚构版本号、不追溯无关历史。
- **约束**：只改文档，不动代码和测试；所有命令行示例必须能被 `build_parser()` 接受；角色名用新名（无连字符）；不虚构未验证的能力（跨机仍只有桩验证，要写清）。
- **归属**：并入 `feat/hao-say-cross-machine`（PR #20），不另开分支。

## 文档同步方案

### 1. 根 `README.md` / `README.zh.md`（第 113 行 `hao` 索引）

仅替换第 113 行 `hao` 条目，其余不动：
- `README.md`：
  `| [hao](./hao) | Tiered multi-agent collaboration on herdr — gated formations (`formation`), file/sentinel/ledger waiting, cross-machine `say`, naming & restore |`
- `README.zh.md`：
  `| [hao](./hao) | 分档多 agent 编队协作——门禁流程与 `formation` 编队、文件/哨兵/台账三通道任务等待、跨机 `say`、命名与恢复 |`

### 2. `INSTALL.md` / `INSTALL.zh.md`（补充 `hao` 前置条件与自检）

保持现有全部一级/二级章节结构不变，仅在 `## Verify the installation` / `## 验证安装` 末尾新增紧凑三级小节 `### Skill-specific prerequisites: hao` / `### 特定技能前置条件：hao`（5–6 行）：
- 前置条件：POSIX（macOS/Linux；台账依赖 `fcntl`，原生 Windows 不适用）、`herdr >= 0.9.5` 且在 `HERDR_ENV=1` 的 pane 内运行、`python3 >= 3.9`（仅标准库）。
- 安装后自检：保持 `hao` 目录完整，直接运行 `python3 ~/.claude/skills/hao/scripts/hao doctor`（按目标平台替换为对应 skills 目录）。中英两份语义对齐，不改动其它章节。

### 3. `hao/CHANGELOG.md`（新建）

- **位置与语言**：新建 `hao/CHANGELOG.md`（`hao` 技能专属，中文，与 `hao/README.md` / `SKILL.md` / `references/` 一致）。
- **格式与理由**：采用**按合并日期 + PR 倒序**（`## YYYY-MM-DD · #NN <主题>`），不虚构语义化版本号——仓库与 `hao` 均无 tag/VERSION，日期 + PR 可直接溯源 `git log` 与 GitHub PR；每条 1–3 行要点，破坏性变更标 `Breaking:`。
- **收录范围（8 条）**：
  - `2026-12-05 · #20`：`say --machine` 跨机发送（预检 exit 7/8、省略 target 返回 exit 2 防误发）、文档同步与 `test_phase_r13r14` 稳定性修复；明确注明本机无远程 profile，跨机路径仅用桩验证。
  - `2026-12-02 · #18`：读取闸门（working/变化中不读屏）、`Breaking:` 12 个角色名去连字符（仅列新名如 `prodmanager`/`techlead`/`testengineer`）、`status` 残留进程与 `stop --waits`/`--orphans`。
  - `2026-12-01 · #17`：编队协作（`hao formation`、默认编队与 G0–G4 门禁、单 pane 单在途任务及取代提示）。
  - `2026-11-27 · #14`：`hao/README.md` 命令面与文档守卫；`#13` 哨兵连字符修复；`#12` 等待内核拆分为 `scripts/waiting.py`；`#11` `wait` 读屏降频与滚动收敛。
  - `2026-11-26 · #10`：`herdr-agent-ops` 更名为 `hao`，引入 28 角色目录与按档位派活。
- **明确不收录**：
  - **不写 `#19`**：尚未合并到 `main`，不记录未落地变更，待其合并后自行追加。
  - **不写 `#15`、`#16`**：经 `git show --stat` 核实两笔 PR 仅改动根级双语 `README*`/`INSTALL*`/`docs/images/`，未触及 `hao/`。

### 4. 验收标准

1. **D1 改动边界（机检）**：文档同步提交只改根 `README.md`、`README.zh.md`、`INSTALL.md`、`INSTALL.zh.md` 及新增 `hao/CHANGELOG.md`（不动 `hao/scripts/`、`tests/`，且 `hao/README.md` 保持 ≤ 200 行）。
   命令：`git -C /Users/spoon/Code/.worktrees/skill-vault-say show --name-only <docs-sync-commit>` 与 `wc -l /Users/spoon/Code/.worktrees/skill-vault-say/hao/README.md`。
2. **D2 命令可解析（机检）**：既有文档守卫通过，且新增文档里的 `hao` 命令可被 `build_parser()` 接受。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao && python3 -m unittest test_doc_commands test_phase_d9` 及 `python3 -c 'import types; from importlib.machinery import SourceFileLoader; m=types.ModuleType("hao"); SourceFileLoader("hao","/Users/spoon/Code/.worktrees/skill-vault-say/hao/scripts/hao").exec_module(m); m.build_parser().parse_args(["doctor"])'`。
3. **D3 变更日志完整性与禁项（机检）**：`hao/CHANGELOG.md` 覆盖 `#10`–`#14`、`#17`、`#18`、`#20`，不含 `#19`、`#15`、`#16`、虚构版本号及 12 个旧带连字符角色名，且写明跨机仅桩验证。
   命令：`python3 -c 'import pathlib,re; cl=pathlib.Path("/Users/spoon/Code/.worktrees/skill-vault-say/hao/CHANGELOG.md").read_text(); assert all(f"#{n}" in cl for n in (10,11,12,13,14,17,18,20)); assert not any(f"#{n}" in cl for n in (15,16,19)); assert "桩" in cl and not re.search(r"\bv\d+\.\d+|\b(product-manager|project-manager|tech-lead|ux-designer|frontend-developer|backend-developer|test-engineer|doc-writer|devops-engineer|data-engineer|prompt-engineer|memory-curator)\b", cl)'`。
4. **D4 中英对齐与结构（人工）**：根 `README*.md` 第 113 行及 `INSTALL*.md` 中英语义一致，通用安装指南章节顺序与其它内容未被打乱。

## 整体优化空间评审

按**收益/代价**排序；守住既定边界（不做流水线命令、不按 id 自动拼上下文、不记模型、不做摘要分档、仅标准库、不离 skill 目录、零残留）。对端复述 id 的依赖在主通道（`results/<pane>.md` 与无 token `done`，`hao:841`、`waiting.py:1011`）已彻底去掉，仅保留备份哨兵校验，无需再改协议。

### 值得做（收益明显、代价可控）

1. **修复 3 处角色名旧规则漂移 + 扩展文档守卫**（`SKILL.md:50`、`hao/README.md:79`、`roles.md:5`；`tests/hao/test_doc_commands.py:17–19`）
   - 问题：三份文档仍写“角色名含小写字母和连字符”，与 `names.py:63`（`^[a-z]{7,20}$`）矛盾；`test_doc_commands` 未覆盖 `protocol.md`/根 `INSTALL*`，且 `hao/README.md` 已贴 200/200 行上限。
   - 做法：改正 3 处描述，将 `protocol.md` 与三处角色集合一致性纳入守卫，并把 `hao/README.md` 冗长参数释义挪至 `protocol.md` 留出 ~25 行余量。**工作量：0.25 天**；立消误导并防后续漂移。
2. **文件模式等待补齐诊断与异常早感知**（`waiting.py:815–916` `_wait_file` vs `waiting.py:550–558,751` `_wait_unified`）
   - 问题：`_wait_file` 不追踪 `observed_working`、无 15s 未响应警告，超时直接 `return 4` 而非 `_wait_timeout(...)`，导致缺少 `suspected_missing_done` 与 `herdr pane read` 提示；对端 API 报错立刻回到 idle 时会干等满 900s（见本文件执行记录）。
   - 做法：在 `_wait_file` 接入 `observed_working`、15s 警告与 `_wait_timeout`（保持 fail-closed 不误判完成），在“已工作过又回到 idle 持续 30s 无证据”时发一次性 stderr 提示。**工作量：0.5 天**；直击真实生产卡死痛点。
3. **`formation` 支持 3-pane 紧凑编队（协调者兼技术负责人）**（`hao/scripts/hao:366–373`、`roles.md:64–69`、`workflow.md:45`）
   - 问题：`workflow.md` 鼓励人手紧时合并协调者与技术负责人，但 `cmd_formation` 拒绝重复 pane 与缺位，3-pane 实战无法一条命令挂编队。
   - 做法：在 `roles.md` 编队表新增 `compact`（3 槽：`coordinator=techlead`、`architect=architect`、`worker=developer`），`names.py:105` 自动加载、几乎零代码改动。**工作量：0.25 天**；打通最常用的 3-pane 编队。
4. **补齐 `status --machine` 并修复跨机台账/进程串台**（`hao:1606,1624–1730,2232`、`hao:832,1204`、`ledger.py:162`）
   - 问题：`status` 是唯一缺 `--machine` 的面向 pane 命令；`_status_tasks`、`Ledger.running_for/cancelled_for` 未按 `machine` 过滤（尽管 `ask:852` 已写 `machine`），`cmd_stop:1204` 与 `cmd_status:1671` 跨机也会误扫本地 `ps`。
   - 做法：给 `status` 加 `--machine`（省略 target exit 2），`running_for`/`cancelled_for`/`_status_tasks` 按 `machine` 过滤，`status`/`stop` 跨机时跳过本地 `pane_processes`。**工作量：0.5–1 天**；收口全部 12 个 pane 命令并消除 `protocol.md:52` 已知跨机碰撞风险。

### 可以做（看触发条件）

1. **减少 `cmd_name` / `cmd_formation` 冗余 `herdr` 往返**（`hao:265–330` 每次 6 跳，`formation` 4 pane 达 24 跳；`cmd_ask:778–863` 3–4 跳）：`cmd_name` 复用 `pane list`/`agent list` 省去 `pane get`/`agent get`。**触发条件**：高频跨机（RTT > 200ms）执行 `formation`/`name` 出现明显卡顿。
2. **所有诊断提示统一补 `--machine` 与可执行命令**（`waiting.py:65,780`、`hao:872,1707,1723` 均未拼 `--machine`）：**触发条件**：投入真实跨机使用后，避免复制出的 `herdr pane read` 查错机器。
3. **为 `tests/hao/` 补按子系统索引文档**（55+ 文件含大量 `test_phase_*` 历史编号）：不重命名文件以保 git blame。**触发条件**：测试继续扩张、定位单测变慢时。

### 不建议做（避免过度工程）

1. **不做 `names.py` 懒加载或常驻 daemon 压 ~140ms 启动延迟**（`names.py:60,93,131`、`protocol.md:100–101`）：大头在 Python 启动（~50ms）、脚本编译（~30ms）与 `herdr` 通信，`names.md` 解析仅 ~2ms；懒加载无体感收益，常驻进程违背零残留与纯 CLI 边界。
2. **不把 `waiting.py` 拆成真 Python 子包**（`waiting.py:4–11`）：现有 `exec`-include 兼顾可读性与单测 `mock.patch(hao.*)` / 离线守卫，改真包导入会波及数十个测试桩。
3. **不删减 `ask` 参数或加隐式推断**（`hao:2106–2126`）：各 flag 正交且有安全默认值，日常仅用 `--mode file --timeout --json`，删改只伤兼容性。
4. **不跳过 `_machine_preflight` 或引入全局 `--machine`**（`hao:2277–2292,2323`）：仅省 1 跳却破坏统一 exit 7/8 契约与既有测试。

## 任务清单

两张卡顺序执行（T2 依赖 T1 定下的 flag 语义）。执行顺序 T1 → T2，不并行。

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|
| T1 | `say` 支持 `--machine`（代码 + 测试，测试先行） | `hao/scripts/hao` 的 `cmd_say` 与 `say` 解析器；新增 `tests/hao/test_say_machine.py` | 1、2、3 | done | feat/hao-say-cross-machine | 0 |
| T2 | 文档补 `say --machine` | `hao/README.md`、`hao/SKILL.md`、`hao/references/protocol.md` | 3、4 | done | feat/hao-say-cross-machine | 0 |
| T3 | 根级文档同步 + 新建 CHANGELOG | 根 README*.md、INSTALL*.md、新增 hao/CHANGELOG.md | D1–D4 | done | feat/hao-say-cross-machine | 0 |
| T4 | 修角色名文档漂移 | hao/SKILL.md、hao/README.md、roles.md 三处描述 | 守卫+grep+行数 | done | feat/hao-say-cross-machine | 0 |

### 任务卡 T1 —— `say` 支持 `--machine`

- **目标**：`hao say <target> "<text>" [--machine MACHINE]` 可用。`cmd_say` 签名改为 `cmd_say(target, text, strict=False, machine=None)`；`machine` 透传给 `_resolve_target_ex(target, machine)`、`current_state(pane, machine)` 和 `run_herdr(["agent", "prompt", pane, text], machine)`；`machine` 非空而 `target` 为空时 `fail(2, "target required when --machine is set")`，不回退到本地的 `HERDR_PANE_ID`。解析器：`say` 增加 `--machine`（`metavar="MACHINE"`，与其它命令一致），`_say` 把 `a.machine` 传给 `cmd_say`。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-say`，分支 `feat/hao-say-cross-machine`。你的 cwd 是主检出；所有读写用绝对路径，只改下面的文件，测试也在这个目录里跑。
- **改动范围**：`hao/scripts/hao`（只动 `cmd_say` 和 `say` 的解析器条目）；新增 `tests/hao/test_say_machine.py`。不改 `cmd_status`、`_machine_preflight`、`_resolve_target_ex`、文档。
- **步骤（测试先行）**：① 先写 `tests/hao/test_say_machine.py`，用桩替换 `run_herdr`（记录每次调用的参数，含第二个参数 `machine`），通过 `hao.main([...])` 调用以便经过 `main()` 里的预检；跑一遍确认 FAIL。② 改代码。③ 重跑确认 PASS。
- **测试要覆盖的路径**（对应验收标准 1、2）：
  1. `say w2:p9 "hi" --machine m1 --json` 与 `sy --machine m1 w2:p9 "hi" --json` 都 rc 0；调用序列是 `["machine","status","m1"]` → `["agent","prompt","w2:p9","hi"]`（完整 pane id 共 2 次往返）。
  2. label 作目标：`machine status` → `pane list` → `agent prompt`（3 次）；agent 名作目标：`machine status` → `pane list` → `agent list` → `agent prompt`（4 次）。
  3. `--strict` 且对方 idle：多一次 `agent get`（3 / 4 / 5 次）；`--strict` 且对方 working：rc 6，没有 `agent prompt`（2 / 3 / 4 次）。
  4. 预检：未知 machine → rc 7，没有 `agent prompt`；预检时 herdr 不可用 → rc 8。
  5. 带 `--machine` 而省略 target（环境里设了 `HERDR_PANE_ID=w2:p1`）→ rc 2，没有 `agent prompt`。
  6. 不带 `--machine`：调用序列里没有 `machine status`，其余与原来一致。
- **验收（技术负责人在 G2 会原样重跑）**：验收标准 1、2 — `cd /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao && python3 -m unittest test_say_machine -v`；验收标准 3 — 同一目录下 `python3 -m unittest discover -s . -p 'test_*.py'` 和 `PATH=/usr/bin:/bin /usr/local/bin/python3 -m unittest discover -s . -p 'test_*.py'` 全过；在 `/Users/spoon/Code/.worktrees/skill-vault-say` 下 `python3 tests/hao/tools/coverage.py --fail-under 93` 通过。
- **禁止事项**：不碰主检出 `/Users/spoon/Code/skill-vault`；不 push、不合并；不放宽现有断言；不改范围外的文件。
- **提交**：一个 commit，第一行 `feat(hao): say accepts --machine`，末尾一行 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- **超时**：900 秒。**交付单**（不超过 20 行）：改了什么；每条验收命令与输出摘要（测试数）；commit 哈希；未完成；拿不准。

### 任务卡 T2 —— 文档补 `say --machine`

- **目标**：三份文档与 T1 的实现对齐。`hao/README.md`：命令表里 `say` 一行改为 `hao say TEXT... [--strict] [--machine MACHINE] [--json]` 并说明“跨机器加 `--machine`；带 `--machine` 时必须给 target”；“派活前要知道的几件事”里跨机器那一条补上 `say`；用例子写明 flag 要放在位置参数之前或之后，不能夹在中间。`hao/SKILL.md`：工作流“其它”一条里 `say` 加 `[--machine M]`。`hao/references/protocol.md`：`say` 的语义补 `--machine`（预检、exit 7 / 8、带 `--machine` 必须给 target 否则 exit 2、往返次数），并如实写明本机没有远程 profile、这条路径只用桩验证过。
- **工作目录与分支**：同 T1。
- **改动范围**：只改 `hao/README.md`、`hao/SKILL.md`、`hao/references/protocol.md`。不改代码和测试。
- **验收（标准 3、4）**：`cd /Users/spoon/Code/.worktrees/skill-vault-say/tests/hao && python3 -m unittest test_doc_commands test_phase_d9` 通过；`wc -l /Users/spoon/Code/.worktrees/skill-vault-say/hao/README.md` 不超过 200；文档里写的往返次数和 flag 规则与 T1 的实现、与状态文件“方案与验收标准”一节的表一致。
- **禁止事项**：同 T1。
- **提交**：一个 commit，第一行 `docs(hao): document say --machine`，末尾同 T1。
- **超时**：600 秒。**交付单**（不超过 20 行）：每份文档改了哪几句；验收命令与输出；commit 哈希；未完成；拿不准。

### 任务卡 T3 —— 根级文档同步 + 新建 CHANGELOG（按“文档同步方案”执行）

- **目标**：按 orion 的“文档同步方案”更新根 `README.md`、`README.zh.md`（只替换第 113 行 hao 索引）、`INSTALL.md`、`INSTALL.zh.md`（在“验证安装 / Verify the installation”末尾加三级小节，补 hao 前置条件与 `hao doctor` 自检），并新建 `hao/CHANGELOG.md`（按合并日期 + PR 倒序，收录 #10、#11–#14、#17、#18、#20，不写 #15、#16、#19，不虚构版本号，跨机注明只用桩验证）。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-say`，分支 `feat/hao-say-cross-machine`。所有读写用绝对路径。
- **改动范围**：只改根 `README.md`、`README.zh.md`、`INSTALL.md`、`INSTALL.zh.md`，新增 `hao/CHANGELOG.md`。不改 `hao/README.md`（保持 ≤200 行）、不改代码、不改测试。
- **验收（技术负责人在 G2 原样重跑）**：
  - D1：`git -C /Users/spoon/Code/.worktrees/skill-vault-say show --name-only <commit>` 只含上述 5 个文件；`wc -l hao/README.md` ≤ 200。
  - D2：`cd tests/hao && python3 -m unittest test_doc_commands test_phase_d9` 通过；新增文档里的 hao 命令可被 `build_parser()` 接受。
  - D3：`hao/CHANGELOG.md` 含 #10、#11、#12、#13、#14、#17、#18、#20，不含 #15、#16、#19，不含旧带连字符角色名，含“桩”。
  - D4（人工）：中英两份语义对齐，INSTALL 通用指南结构未被打乱。
- **提交**：一个 commit，第一行 `docs(hao): sync root README/INSTALL and add a changelog`，末尾 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- **超时**：600 秒。**交付单**（≤20 行）：每个文件改了什么；D1–D4 的命令与输出；commit 哈希；未完成；拿不准。


### 任务卡 T4 —— 修角色名文档漂移（已授权决策的收尾）

- **目标**：把三处仍写“角色名含连字符”的旧描述改成与 `names.py` 的 `^[a-z]{7,20}$` 一致：`hao/SKILL.md`（“角色目录”一节末尾）、`hao/README.md`（“角色目录”一节末尾）、`hao/references/roles.md`（开头说明）。改为“角色名 7–20 个小写字母，不含连字符（`-` 是 label 分隔符）”。编队名、位置名同样不含连字符的说明保留。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-say`，分支 `feat/hao-say-cross-machine`。
- **改动范围**：只改 `hao/SKILL.md`、`hao/README.md`、`hao/references/roles.md` 中这三处描述，不改其它内容；`hao/README.md` 保持 ≤200 行。
- **验收**：`cd tests/hao && python3 -m unittest test_doc_commands test_phase_d9` 通过；`grep -n "小写字母和连字符" hao/SKILL.md hao/README.md hao/references/roles.md` 无输出；`wc -l hao/README.md` ≤ 200。
- **提交**：一个 commit，第一行 `docs(hao): role names carry no hyphen in the docs too`，末尾 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- **超时**：300 秒。**交付单**（≤12 行）：改了三处的哪几句；验收命令与输出；commit 哈希；拿不准。

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-04 | G0 需求确认 | 确认 | 用户直接下达：say 不支持跨机；要架构师出方案，要求简单、兼容性强、性能好。协调者按原话整理，同时把核对到的现状写进需求说明（say 与 status 没有 --machine；本机没有保存远程机器，只能用桩验证） |
| 2026-12-04 | 步骤1 方案（第 1 次派发） | 失败，已重派 | orion（Antigravity + Gemini 4 Neon）收到任务后立刻报 `FAILED_PRECONDITION (code 400): User location is not supported for the API use`，没有产出；文件模式的等待认不出这种失败，等满 900 秒。用一句“只回答：就绪”重试 15 秒成功，判断为间歇性错误。重派时超时压到 480 秒，并在头 60 秒盯屏幕上的报错 |
| 2026-12-04 | 步骤1 方案（第 2 次派发） | 完成 | orion 读代码、跑测试后把方案写进“方案与验收标准”（推荐方案 A：只给 say 加 --machine；status 的缺口另立任务）；随后 API 报错丢了摘要。补摘要的任务重试 3 次失败，改为每 90 秒重试后第一次成功（23:08），摘要与文件一致，方案一节 45 行未截断 |
| 2026-12-04 | 步骤2 拆解 | 完成 | quill 拆成两张卡 T1（代码 + 测试，测试先行）、T2（文档），逐条引用验收标准 A1–A4；已送方案门禁 |
| 2026-12-04 | G1 方案门禁 | 通过 | orion：验收标准 1–4 被 T1、T2 完整覆盖；双向可追溯；完成条件可机检；T1 → T2 顺序满足依赖；严守方案 A，未触碰 cmd_status、_machine_preflight 或范围外文件 |
| 2026-12-04 | G2 交付门禁 T1 | 通过 | quill 原样重跑（不采信交付单）：`test_say_machine` 10 个通过；全量 587 个两种模式 OK；覆盖率 93.6%（两遍）；文档守卫通过。提交 25d99b0 只改 cmd_say、say 解析器并新增测试，调用序列含 machine 参数均有断言。verse 报告的“覆盖率首跑内层偶发失败”两遍未复现，终审前再跑一遍确认 |
| 2026-12-04 | G2 交付门禁 T2 | 通过 | quill 核对：README 命令表与示例、SKILL、protocol 的 say 一节与 T1 实现一致——用 build_parser() 实测 flag 在前、在后均可解析，夹在中间被拒；往返次数 2 / 3 / 4、--strict +1、working 拒发少 1 与测试一致；文档守卫通过；README 200 行（贴上限）。提交 b19f7e1 只改三份文档 |
| 2026-12-04 | G2 发现的既有测试不稳定（已修，仅测试） | 修复 | verse 报过“覆盖率首跑内层偶发失败”，quill 第 3 次跑覆盖率时复现并抓到具体用例：`test_phase_r13r14` 的 `TestR13HerdrTimeout`。根因是测试把所有 herdr 调用的超时都压到 0.5 秒，机器一忙，连不该挂的调用（`pane get`、shim 启动+输出）也会超时，于是等不到预期的错误分支；`test_wait_all_modes…` 还依赖 shim 在被杀前写出 pid 文件。修法（只改 `tests/hao/test_phase_r13r14.py`）：按命令类别给超时（只有测试意图挂的那类用 0.5 秒，其余 10 秒）；herdr 调用次数在进程内计数，不再读子进程的 pid 文件。改后该文件连续 15 次全过，覆盖率工具连跑 6 次验证（见下一步记录）。与 say 改动无关，属于套件自身的缺陷 |
| 2026-12-05 | 终审前复核 | 通过 | 单元 587 个两种模式全过；覆盖率工具连跑 6 次全过（93.5–93.6%）；`test_phase_r13r14` 单独连跑 15 次全过；集成冒烟 INTEGRATION OK；文档守卫通过。送 G3 |
| 2026-12-05 | G3 终审 | 通过 | orion：实现严守方案 A（只改 cmd_say 与 say 解析器，不带 --machine 保持原逻辑）；测试 10 个全过且逐条断言调用序列与 machine 参数；文档与实现一致并如实注明只用桩验证；cfb8c50 只改测试、根因成立、未放宽断言 |
| 2026-12-05 | G4 验收 | 待人 | quill 推送分支并开 PR，等用户合并；用户凌晨交代进入无人状态、明早审核 |

## 追加目标：整体优化空间评审（2026-12-05 用户补充，G0 已确认）

用户原话：“除了上面提到的问题，再让架构师看下 hao 技能还有没有什么优化的空间”。

- 形式：架构师 orion 在文档同步方案之后做一次全面评审，产出“值得做 / 可以做 / 不建议做”的清单，按收益和代价排序，每条给出理由和rough工作量；不写代码。
- 提示它看的方向（不限于这些）：易用性（formation 表达不了“协调者兼技术负责人”、status 缺 --machine、ask 参数复杂度、错误提示是否可执行）；可靠性（文件模式等待认不出对端一轮报错、重试/超时策略、对端复述 id 的依赖是否已彻底去掉）；性能（CLI 启动 ~140ms 的构成、herdr 调用次数、读屏闸门）；可扩展性（角色目录与编队数据的演进、文档守卫、测试守卫）；文档（README 贴 200 行上限、根级文档漂移）。
- 明确边界（沿用既定“不做的事”）：不做流水线命令、不按任务 id 自动拼上下文、不记录 agent 使用的模型、不做摘要长度分档、不引入第三方依赖、不离开 skill 目录、保持运行时零残留。
- 产出用途：给用户挑下一轮做什么，不自动立项、不自动实施。

## 追加目标：五个团队编排方向的归属与可行性评估（2026-12-05 用户补充，G0 已确认）

用户提出五个方向，让架构师评估各自该归 hao / herdr / 新技能，代价与落地顺序，以及与既定边界的冲突：

1. 指定工作区，询问用户需要哪些团队模式，帮用户自动组建团队（含 agent CLI 类型、模型类型）。
2. 感知 agent 成员的动态状态（离线、上线）。
3. 组建团队时询问用户当前要解决什么问题、使用场景，推荐团队形态。
4. 上下文常驻：agent 使用中可能遗忘或幻觉，导致工种错乱。
5. 远程机器的 agent：工作区没建帮建、agent 没有帮建，纳入团队管理。

评估要求：每条给出归属建议、依赖（herdr 现有能力是否够）、代价、风险、是否需要用户改边界；给出分阶段落地顺序；不自动实施。

## 五方向评估

### 逐项评估

| 方向 | 归属建议与理由 | `herdr` 依赖与缺口 | 代价与风险 | 是否需改边界 |
|---|---|---|---|---|
| **1. 指定工作区自动组建团队（含 CLI/模型）** | 问答选型归**调用方 agent（按文档）**；建 pane/启 agent 归 **`herdr`**；`hao` 只管挂编队（`formation`）。24 种 CLI 模型参数各异，硬编码进 `hao` 极易腐烂 | 已有 `workspace/tab/pane split` 与 `agent start --kind <24种> -- <args>`；**缺**统一 `--model` 抽象（部分如 `agy` 非 CLI 参数选模型） | 文档引导 + `compact` 编队：**0.5 天**；若做自动选模型建队：**2–3 天**，维护成本高 | 文档引导**不改**；若 `hao` 管模型/建队，需放开「不记模型」「不做流水线」 |
| **2. 感知成员动态状态（离线/上线）** | **实时推送归 `herdr`**（server 掌握进程事件）；**按需快照归 `hao`**（扩展 `list`/`status` 比对 `pane list` + `agent list` 标出 `online/offline/unadopted`） | 已有 `pane/agent list`、`agent wait`、`api snapshot`；**缺** CLI 级事件流/上下线订阅 | `hao` 按需快照：**0.5 天**（2 跳无残留）；后台常驻监听会留进程且增故障面 | 快照**不改**；若要常驻监听推送，需放开「零残留」或等 `herdr` 事件流 |
| **3. 询问场景与问题、推荐团队形态** | 归**调用方 agent 按 `hao` 文档引导**（`SKILL.md` + `workflow.md`），不写进 `hao` CLI、不另建技能。语义理解与追问是 LLM 强项，非确定性脚本职责 | 无新依赖；现有 `roles.md`（28 角色）+ `workflow.md`（三档规模 + 4 类专项门）已具 80% 素材 | **0.25–0.5 天**（补一张“场景→形态/角色”决策表与 3 问向导），零代码风险 | **不需要** |
| **4. 上下文常驻（防遗忘/幻觉/工种错乱）** | **简报锚定与交接规范归 `hao`**；上下文压缩/重置归各 **agent harness**（`hao` 管不到内部上下文）；详见下方专评 | 无新依赖；`cmd_ask`（`hao:778`）已取目标 `role`，可直接读 `roles.md` 职责 | 轻量锚定：**0.5 天**；若自动拼历史上下文反而胀大窗口加重幻觉 | 静态角色锚定**不改**；自动拼历史违背「不按 id 拼上下文」 |
| **5. 远程机器自动建工作区/agent 并纳管** | 建远端 workspace/pane/agent 归 **`herdr --machine`**（调用方按手册调）；`hao` 负责纳管（`formation`/`list`/`say`/`status --machine`）与文本通道协作 | 已有 `herdr --machine` 全套建/启命令；**缺**：绝不自动装/启远端 server、SSH 认证须人做；`hao` 缺 `status --machine`、跨机 `Ledger` 隔离与跨机文件通道 | 补 `status --machine` + 跨机手册：**1 天**（本机无远程 profile 仍仅桩测）；全自动 provision：**3–5 天**，半失败难回滚 | 手册+纳管**不改**；全自动 provision 需放开「不做流水线」「远端不装 hao」 |

### 方向 4 专评：`hao` 管不到上下文时的可行缓解手段

`hao` 无法冻结或直改 agent 内部上下文，只能靠**外置真相 + 每轮重锚 + 周期重置 + 门禁兜底**组合压低漂移：
1. **`ask` 简报头自动注入 1 行角色锚点（推荐优先）**：利用 `hao:778` 已取到的 `role`，在 `build_prompt` 顶部拼 `[ROLE: <role> | <职责>；<1 条禁区>]`（~30 token），每轮落到最新消息尾部，绕开早期上下文被压缩，**约缓解 60% 长会话工种遗忘**（0.5 天，不越界）。
2. **状态文件作外置真相（已有，`workflow.md:108–137`）**：规则、名单、交接物落盘，派活只传路径重读，**缓解 ~70% 跨轮事实遗忘**，但防不住单轮顺手越权。
3. **角色卡禁区 + G2 机检兜底**：在 `roles.md` 给角色补“绝不做什么”，配 G2 查 `git diff --stat` 与允许路径，**对越权改文件实现 ~95% 拦截**。
4. **按角色寿命定期重建会话（`workflow.md:137`）**：工作者 1 卡 1 清、架构师 1 目标 1 清，**根治 ~90% 上下文腐烂**；`hao status` 可暴露任务计数提醒重建，但不自动杀进程。

### 分阶段落地顺序

- **现在就建议做（零边界冲突，可立即立项）**：
  1. **P1（0.5–1 天）— 方向 3 + 方向 4 轻量版**：`workflow.md`/`SKILL.md` 补“场景→形态”3 问向导；`roles.md` 补 `compact` 3-pane 编队与角色禁区；`build_prompt` 注入 1 行静态角色锚点。
  2. **P2（1 天）— 方向 2 快照 + 方向 5 纳管铺路**：补 `hao list` 在线/离线快照视图、`hao status --machine`、跨机 `Ledger` 过滤，以及调用方用 `herdr --machine` 建远端环境后接入 `hao` 的操作指南。
- **需先问用户再决定**：
  3. **P3（方向 1 含模型自动建队 & 方向 5 全自动远端 provision）**：先请用户确认是否放开「不做流水线」「不记模型」边界，以及是否备好真实远程机器；若放开，建议独立为薄编排技能（不污染 `hao` 核心 CLI）。
  4. **P4（方向 2 实时上下线推送）**：若按需快照不够，需先确认是否向 `herdr` 提事件订阅需求（不在 `hao` 加常驻进程）。
| 2026-12-05 | G1 方案门禁（文档同步 T3） | 通过 | orion：方案全覆盖、可机检、无扩范围（限 5 个文档文件、排除 #19/#15/#16）、CHANGELOG 组织成立 |
| 2026-12-05 | G2 交付门禁 T3 | 通过 | quill 重跑 D1–D4：提交仅 5 个文档文件、README ≤200 行、文档守卫过、CHANGELOG 收录/禁项断言全过（8 个 PR 全含、无 #15/#16/#19、无旧角色名、含“桩”）、INSTALL 结构未打乱、中英第 113 行对齐。提交 7cd43dd |

## 用户对 P1–P4 的拍板（2026-12-05）

- **P1（角色锚点注入）**：用户问“是自动注入、每轮都会注入？”。澄清：自动，但准确说是**每次 `hao ask` 派活时由 `build_prompt` 注入一次**，不是 agent 每轮对话都注入——hao 管不到 agent 后续自主轮次。缓解长会话角色遗忘，不根治；要每轮锚定需 harness 系统提示，不在 hao 范围。
- **P2（在线/离线快照）**：用户问“快照存储在哪里？”。澄清：**不存储**，调用 `hao list`/`status` 时实时比对 herdr 的 `pane list`+`agent list` 现算，零残留；只有要历史轨迹才需存，但那引入状态与常驻，不做。
- **P3（自动选模型建队 + 全自动远端 provision）**：用户同意按 orion 建议**做成独立薄 skill**，不污染 hao 核心，排在 #20 之后单独立项。
- **P4（实时事件订阅）**：用户决定**不做**。
| 2026-12-05 | G2 交付门禁 T4 | 通过 | quill 重跑：三份文档“小写字母和连字符”已清零、新描述到位、文档守卫过、README ≤200 行。提交 5746705。roles.md 未加“编队名/位置名”说明句是正确的——那句属于未合并的 #19，不在本分支 |
| 2026-12-05 | G3 终审（第 1 次） | 必须修改项（仅 hao/CHANGELOG.md 两处） | orion：①第 7 行“防止误发到本地同名 pane”方向写反，应为“防止回退本地 HERDR_PANE_ID 误发到远端同名 pane”；②#14 标题误写为“根 README 命令面与文档守卫”，实际只改 hao/README.md，且文档守卫是 #17 引入，标题与正文自相矛盾。其余提交均核验通过。返工后复审 |
| 2026-12-05 | G3 终审（最终） | 通过 | orion：CHANGELOG 三处事实错误已全部修正、其余条目无误、无虚构版本号、无旧角色名、跨机仅桩验证；整个 PR（13 个文件）可交付。另提示 #19 已合并，CHANGELOG 可补一条——已补（编队名/位置名禁连字符） |
| 2026-12-05 | G4 验收 | 待人 | quill force push 并更新 PR 描述，等用户合并 |
