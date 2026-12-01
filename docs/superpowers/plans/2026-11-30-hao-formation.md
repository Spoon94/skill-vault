# hao 编队协作 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把“角色 + 门禁 + 模型分层”的编队协作写进 hao，并顺手修掉真机探针暴露的等待内核与易用性问题，让编队成为可扩展的数据。

**Architecture:** 文档承载流程（三种规模、五道门、七种交接物、状态文件模板、协调者启动简报）；角色目录新增 `tech-lead`，并把“编队”做成 `roles.md` 里的一张数据表，由 `names.py` 解析、新命令 `hao formation` 一次挂好一组 pane；等待内核只做两处有探针证据的小改动。不改协议、不做流水线命令。

**Tech Stack:** Python 3.9+ 标准库（argparse、re、json、fcntl）；unittest；`tests/hao/live/run_live.py` 真机场景；herdr CLI。

**Spec:** `docs/superpowers/specs/2026-11-30-hao-formation-design.md`（同分支）。

**分工:** quill 出计划、审核、跑真机验证轮（V1–V7）；verse 落地 Round A–D。所有工作在 worktree `/Users/spoon/Code/.worktrees/skill-vault-feat-formation`、分支 `feat/hao-formation`；不要碰主检出，不要 push 到 main，不要合并 PR。

## Global Constraints

- hao 只用 Python 标准库；`hao` 始终留在 skill 目录内，不复制、不安装、不写 PATH 包装器。
- 运行时零残留：任务记录、结果文件、锁在取走后删除；不新增常驻进程。
- 不做：按任务 id 自动拼上下文、流水线命令、摘要长度分档、按档位设默认超时、记录 agent 使用的模型。
- 角色名 7–20 个字符（`^[a-z][a-z-]{6,19}$`），档位只有 `top`/`mid`/`low`；新增角色只改 `roles.md`。
- 文档全中文正文，命令、flag、字段名保持原文；`README.md` 不超过 200 行。
- 文档代码块里的每条 `python3 scripts/hao …` 命令都必须能被 `build_parser().parse_args()` 接受。
- 每次等待都带 `--timeout`；提交用 conventional commit；提交信息末尾带 `Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- 单元测试两种模式都要过：`cd tests/hao && python3 -m unittest discover -s . -p 'test_*.py'`，以及把 herdr 从 PATH 里拿掉再跑一遍（`PATH=/usr/bin:/bin /usr/local/bin/python3 -m unittest discover -s . -p 'test_*.py'`，离线守卫 `hao_test_guard.py` 保证不依赖真 herdr；实测 497 个测试 24 秒）。语句覆盖率不低于 93%（`python3 tests/hao/tools/coverage.py --fail-under 93`）。

## Review Focus

1. `hao formation` 同一位置给两次、或同一 pane 填给两个位置：应当 exit 2 并指出重复的是哪一项，不改任何 pane（Task C2）。
2. `hao formation` 中途失败（第三个 pane 已有别人的名字）：前两个已改名的要在输出里如实列出，退出码用失败那一步的码（Task C2）。
3. 已收尾对端的立即尾部扫描不得波及**正在输出**的对端：`working` 状态下快路径不新增 `pane read`（Task B1）。
4. 窄 pane 上留着上一个任务的折行哨兵：立即扫描必须按令牌拒绝它，继续等本任务（Task B1）。
5. `ask --timeout 0` 时 `next` 与唤醒里的等待命令要保留 `--timeout 0` 的语义，不能变成默认 1800（Task B3）。

---

## Round A — 文档（verse）

起点是 quill 已写好的三份草稿：设计稿、`hao/references/roles.md`（已加 `tech-lead` 与“默认编队”一节）、`hao/references/workflow.md`（已重写）。

### Task A1: 文档命令守卫

**Files:**
- Create: `tests/hao/test_doc_commands.py`
- Test: 同上

**Interfaces:**
- Produces: `extract_hao_commands(text) -> list[str]`（从 markdown 代码块里抽出以 `python3 scripts/hao` 开头的命令行，去掉行尾注释；含 `$(…)`, `|`, `&&`, `;` 的行跳过）；`TestDocCommands.test_readme_workflow_skill_commands_parse`。

- [x] **Step 1: 写测试**：读取 `hao/README.md`、`hao/SKILL.md`、`hao/references/workflow.md`，对每条命令 `hao.build_parser().parse_args(shlex.split(cmd[len("python3 "):]))` 不得抛 `SystemExit`；占位符 `<shortid>`、`<pane>` 等按普通字符串解析。断言抽到的命令数 ≥ 15。
- [x] **Step 2: 运行**：`cd tests/hao && python3 -m unittest test_doc_commands -v`。预期要么 PASS，要么指出草稿里某条命令不可解析——逐条修正草稿直到 PASS。
- [x] **Step 3: 变异验证**：把 `workflow.md` 里任意一条 `--max-lines` 改成 `--maxlines`，测试必须 FAIL；改回。
- [x] **Step 4: 提交**：`test(hao): guard every documented hao command with the parser`

### Task A2: SKILL.md

**Files:**
- Modify: `hao/SKILL.md`

- [x] **Step 1:** 第 32 行对 `workflow.md` 的描述改为“编队协作流程、门禁、交接格式与协调者启动简报”。
- [x] **Step 2:** “角色目录”的协调一行加入 `tech-lead`。
- [x] **Step 3:** 把“## 三档协作流程”整节换成“## 编队协作流程”：三种规模一句话各一行；默认编队四位置一张四行小表；五道门一句话；小任务不设编队；指向 `references/workflow.md`。
- [x] **Step 4:** “约定”加三条：编队内一律 `--mode file`；agent 里的等待放后台，`--wake` 只在对方会调用 `hao done` 时作为补充；协调者转交不转述、架构师不做等待方。
- [x] **Step 5:** frontmatter `description` 在 “run a plan/decompose/implement/review workflow” 后加 “, or set up a gate-reviewed team (plan gate, delivery gate)”。
- [x] **Step 6: 运行** `test_doc_commands` 与 `test_phase_d9`，PASS 后提交：`docs(hao): describe the formation workflow in SKILL.md`

### Task A3: README.md

**Files:**
- Modify: `hao/README.md`

- [x] **Step 1:** 定位段（第 3 行）：27 → 28；三件事改为“角色目录（28 个带档位的角色，含默认编队）、按档位派活、任务级等待”，补一句“协作流程带门禁：需求确认、方案门禁、交付门禁、终审、验收”。
- [x] **Step 2:** “30 秒上手”里的“最小的三档配合”代码块（规划→拆解→实施→初审→终审五行）换成四行 `hao name … --role …`（`orchestrator` / `architect` / `tech-lead` / `developer`）加一句“把 `references/workflow.md` 里的协调者启动简报发给协调者即可开始”。
- [x] **Step 3:** 角色目录表：协调一行加 `tech-lead`；“27 个角色分五组” → 28。
- [x] **Step 4:** “派活前要知道的几件事”加两条：编队内一律 `--mode file`（结果文件写稳即算完成，不依赖 `hao done`、不受 pane 宽度影响）；agent 里的等待放后台（前台命令受工具超时约束，默认 120 秒）。保留“给 `low` 档角色设短的 `--timeout`”。
- [x] **Step 5:** 目录树里 `workflow.md` 与 `roles.md` 的注释按新内容更新；测试一节的数字按实际结果更新。
- [x] **Step 6: 运行** `test_doc_commands`、`test_phase_d9`（flag 守卫），`wc -l hao/README.md` ≤ 200；通读一遍：新读者能否照着跑起编队。提交：`docs(hao): README around the formation workflow`

### Task A4: 角色目录断言

**Files:**
- Modify: `tests/hao/test_roles.py`

- [x] **Step 1:** `test_catalog_has_27_roles_in_three_tiers` 改名为 `…28…`，断言 28；`test_tier_of_known_and_unknown` 加 `self.assertEqual(names.tier_of("tech-lead"), "mid")`。
- [x] **Step 2: 运行全部单元测试（两种模式）**，PASS 后提交：`test(hao): tech-lead joins the role catalog`

**Round A 验收（quill）:** 逐条核对设计稿 §2–§8 在 `workflow.md` 里都有落点；抽查 10 处事实对着代码；README 上手示例在真机原样跑一遍。

---

## Round B — 等待内核与易用性（verse）

### Task B1: 已收尾的对端立即做折行感知的尾部扫描

**Files:**
- Modify: `hao/scripts/waiting.py:632-658`（`_wait_unified` 快路径的 `else` 分支）
- Test: `tests/hao/test_wait_settled_scan.py`（新建）
- Test: `tests/hao/live/run_live.py`（新增场景）

**Interfaces:**
- Consumes: 现有 `_sentinel_scan_tail(pane, token, sid, machine) -> (matched_line | None, error_rc | None)`。
- Produces: 行为变化——sentinel 模式下，对端状态为 `idle`/`done` 且 `pane wait-output` 没有命中时，同轮调用 `_sentinel_scan_tail`；`working` 状态的分支不动。

- [x] **Step 1: 写失败的测试**（桩 `run_herdr`：`agent get` 返回 `done`；`pane wait-output` 返回 timeout；`pane read` 返回两行 `  HAO_DONE` 与 `  hao-<16hex>`）：
  - `test_settled_wrapped_sentinel_found_within_short_timeout`：`hao.main(["wait", "w2:p9", "--token", sid, "--timeout", "5", "--json"])` 返回 0，`status=done`，且总耗时 < 5 秒。
  - `test_working_peer_gets_no_extra_pane_read`：状态 `working` 时快路径不出现 `pane read` 调用（沿用 `test_wait_scroll.py` 的计数方法）。
  - `test_settled_scan_rejects_stale_wrapped_sentinel`：屏幕上是别的任务的折行哨兵 → 继续等待直到超时，exit 4。
- [x] **Step 2: 运行** 确认第一条 FAIL（现在要等到 30 秒后的兜底扫描）。
- [x] **Step 3: 实现**：在 `ml, errc, stale = _sentinel_check(...)` 与 `if stale:` 之后加：`if not ml and last_status in ("idle", "done"): last, serr = _sentinel_scan_tail(...); if serr is not None: return serr; ml = last`。注释写明：已收尾的对端不在输出，读它不会翻屏（PR #11 修的是正在输出的 pane）；短于 30 秒的等待原先到不了兜底扫描。
- [x] **Step 4: 运行** 全部单元测试两种模式；`python3 tests/hao/tools/coverage.py --fail-under 93`。
- [x] **Step 5: 真机场景**：在 `run_live.py` 加 `settled_wrapped_sentinel_short_timeout`（不依赖模型的确定性场景：自己起的 shell pane + 种记录 + `printf` 把 `HAO_DONE` 和令牌分两行打印；`hao wait --timeout 8 --no-agent` 在 8 秒内返回 `status=done`）。在未修代码上跑一遍确认能抓到问题，再在修后跑。
- [x] **Step 6: 提交**：`perf(hao): scan a settled peer's tail immediately so wrapped sentinels need no 30s`

### Task B2: `ask` 的 `next` 与唤醒命令带上可直接执行的等待

**Files:**
- Modify: `hao/scripts/hao:742-744`（非 `--wait` 输出）
- Modify: `hao/scripts/waiting.py:915-917`（`cmd_done` 的唤醒文本）
- Test: `tests/hao/test_phase_d7.py:46`（更新期望）；`tests/hao/test_phase_c1c2.py` 或新文件加 ask 的 `next` 断言

**Interfaces:**
- Produces: `ask` 输出的 `next` 变为 `f"{hao_command()} wait {pane} --token {shortid} --mode {mode} --timeout {timeout} --json"`（`machine` 非空时追加 ` --machine {machine}`）；`cmd_wait` 的 JSON 仍带 `role`、`tier`、`max_lines`。唤醒文本在 `mode != "sentinel"` 时追加 ` --mode {mode}`。

- [x] **Step 1: 写失败的测试**：ask 默认超时 → `next` 以 `wait w2:p9 --token <shortid> --mode sentinel --timeout 1800 --json` 结尾；`--timeout 0` → `--timeout 0`；`--mode file` → `--mode file`；唤醒文本（file 模式）带 `--mode file`。
- [x] **Step 2: 运行** 确认 FAIL。
- [x] **Step 3: 实现** 两处字符串；完整简报里 `hao done` 那一行末尾补一句“（这是等待方唯一能立即返回的途径）”。
- [x] **Step 4: 运行全部单元测试两种模式**；`grep -rn "hao wait {pane}" hao/scripts` 确认没有旧格式残留。提交：`feat(hao): ask returns a ready-to-run wait command`

### Task B3: 文件模式的轮询节奏（先量后改）

**Files:**
- Modify: `hao/scripts/waiting.py:725-800`（`_wait_file`）
- Test: `tests/hao/test_wait_file_cadence.py`（新建）

**Interfaces:**
- Produces: `_wait_file` 在对端 `working` 时每轮用 `run_herdr(["agent", "wait", pane, "--until", "idle", "--until", "done", "--until", "blocked", "--timeout", "2000"])` 代替 `time.sleep(1)`；对端 `idle`/`done` 时保持 1 秒节奏（结果文件稳定性检查需要两次间隔 ≥1 秒的读取）。

- [x] **Step 1: 量基线**：用 `tests/hao/live/` 里的 herdr 包装器计数法（见 `docs/superpowers/plans/2026-11-27-hao-wait-scroll.md`）量一次 60 秒的文件模式等待（对端 working）：每秒 `agent get` 调用数。把数字写进本任务下方。
- [x] **Step 2: 写失败的测试**：桩 `run_herdr` 记录调用序列；对端 `working` 时，循环里出现 `agent wait … --timeout 2000`，且 10 秒内 `agent get` 调用 ≤ 6；对端 `done` 且文件稳定时 ≤ 3 秒返回。
- [x] **Step 3: 实现**（基线若已 ≤ 0.5 次/秒则不实现，只记录）。
- [x] **Step 4: 运行全部单元测试**；真机跑 `run_live.py --quick`。提交：`perf(hao): block on agent state while a file-mode peer is working`

### Task B4: 漏发完成信号可被发现（只提示，不判完成）

来源：另一个项目的协调者经 hao 报来的实测——maker 早已干完（commit 已推、报告已写），台账里 4 个任务却挂了约 24 小时都是 `running`，因为对方从没调用 `hao done`。现在的 `hao wait` 只会在 `--timeout` 到期时才以 exit 4 告诉调用方“对端其实早就 done 了”。

**Files:**
- Modify: `hao/scripts/hao`（`cmd_status`）
- Modify: `hao/scripts/waiting.py`（`_wait_timeout` 的 JSON 载荷）
- Test: `tests/hao/test_phase_c1c2.py` 或新文件 `tests/hao/test_missing_done.py`

**Interfaces:**
- Produces: `hao status <target> --json` 对每个 `running` 任务增加字段 `suspected_missing_done`（布尔）：对端 `agent_status` 为 `idle`/`done` 时为 true；为 true 时顶层增加 `next`，值为 `herdr pane read <pane>`。文本模式多打一行“对端已收尾但任务 <sid> 仍是 running：可能漏发了完成信号，先 herdr pane read <pane>”。
- `hao wait` 超时（exit 4）的 JSON 错误载荷在 `agent_status` 为 `idle`/`done` 且本任务曾观察到 `working` 时增加 `suspected_missing_done: true`；**不**提前返回、不自动判完成（v3 的取舍不变：暂时 idle 不等于完成）。

- [x] **Step 1: 写失败的测试**：记录 running + 状态桩 `done` → `status --json` 的该任务 `suspected_missing_done` 为 true 且顶层 `next` 以 `herdr pane read w2:p9` 结尾；状态桩 `working` → 字段为 false、无 `next`；wait 的超时载荷在“先 working 后 done、无信号”时带该字段，在“一直 working”时不带。
- [x] **Step 2: 运行** FAIL。
- [x] **Step 3: 实现** 两处。
- [x] **Step 4: 运行全部单元测试两种模式**；README 的 `status` 一行补 `suspected_missing_done` 的说明。提交：`feat(hao): flag a settled peer whose task is still running`

### Task B5: 窄 pane 自动改用文件模式

**Files:**
- Modify: `hao/scripts/hao`（`build_parser` 的 `ask --mode`、`wait --mode` 默认值改为 None；`cmd_ask`、`cmd_wait`）
- Test: `tests/hao/test_narrow_file_mode.py`（新建）；`tests/hao/test_phase_r.py:219`（现有窄 pane 警告测试改为“显式 sentinel 时才有旧警告”）

**Interfaces:**
- Produces: `cmd_ask(..., mode=None, ...)`——`mode` 为 None 时：目标宽度已知且 < 40 列 → `file`，否则 `sentinel`；自动改用文件模式时 stderr 一行 `hao ask: warning: target pane <pane> is N columns (<40); using file mode for this task so completion does not depend on the text sentinel`；`ask` 的 JSON（同步与异步两种）增加字段 `mode`。显式传了 `--mode` 则照旧（含原有的窄 pane 警告文案）。
- `cmd_wait(target, token, timeout, mode=None, machine, ...)`——`mode` 为 None 时取台账记录里的 `mode`，取不到用 `sentinel`。这样自动改成文件模式的任务，调用方照旧执行 `hao wait <pane> --token <shortid>` 也能按文件模式等待。
- `lifecycle` 仍必须显式指定并配 `--wait`（行为不变）。

- [x] **Step 1: 写失败的测试**（桩 `run_herdr`）：
  - `test_ask_narrow_defaults_to_file_mode`：宽度 25、不传 `--mode` → prompt 含结果文件路径，台账 `mode == "file"`，JSON `mode == "file"`，stderr 含 `using file mode`，不含旧文案 `text sentinel may be unrecognized`；
  - `test_ask_wide_defaults_to_sentinel`：宽度 80、不传 `--mode` → 行为与现在一致，JSON `mode == "sentinel"`；
  - `test_ask_explicit_sentinel_on_narrow_keeps_old_warning`；
  - `test_wait_defaults_to_record_mode`：记录 `mode=file`，`wait` 不传 `--mode` → 走 `_wait_file`（结果文件稳定即 done）；
  - `test_wait_without_record_defaults_to_sentinel`。
- [x] **Step 2: 运行** FAIL。
- [x] **Step 3: 实现**。注意 `cmd_ask --wait` 内联等待要把解析后的 `mode` 传给 `cmd_wait`。
- [x] **Step 4: 运行全部单元测试两种模式**、`test_doc_commands`、`test_phase_d9`；真机：25 列的 shell pane 上不传 `--mode` 派一个写结果文件的任务，`wait` 不传 `--mode` 能取回。提交：`feat(hao): narrow panes default to file mode`

### Task B6: 文件模式同时认文本哨兵（三种完成通道取并集）

来源：验证轮 V4。工作者 glm-5.3-flash 把活干对了（提交、行数、主检出干净全部达标），但把结果文件写进了错误的任务目录——它日志里路径的 id 段是 19 个字符的占位符原文，不是 12 位十六进制。文件模式的等待不读屏幕，于是它打印的哨兵也救不回来，两次等待都超时。在这个环境里，凡是需要对方复述 id 的动作（`hao done --token`、结果文件路径）对弱模型都不可靠；**打印哨兵是它们做得最稳的一件事**。

**Files:**
- Modify: `hao/scripts/waiting.py:725-800`（`_wait_file`）
- Test: `tests/hao/test_wait_file_sentinel.py`（新建）

**Interfaces:**
- Produces: `_wait_file` 每轮在 `agent get` 之后，若 `agent_status` 为 `idle`/`done`，调用 `_sentinel_scan_tail(pane, token, sid, machine)`；命中且 `_confirm_sentinel(pane, token, sid, machine, False)` 确认后，按 `_finish_sentinel(l, sid, conf, pane, token, machine, prompt=prompt)` 返回——载荷优先级不变（台账 `summary` → 结果文件进 `tail` → 屏幕 `tail`），并在返回的 JSON 里加 `"via": "sentinel"`（文件通道完成时 `"via": "file"`，台账通道 `"via": "ledger"`），文本模式下不打印该字段。没有 agent 的 pane（`agent get` 返回 `agent_not_found`，`st` 为 None）不扫描，避免 shell 回显被当成哨兵。

- [x] **Step 1: 写失败的测试**（桩 `run_herdr`，记录里 `mode=file`、`result_path` 指向不存在的文件；`agent get` 返回 `done`；`pane read` 返回含本任务完整哨兵的屏幕）：
  - `test_file_mode_completes_on_text_sentinel`：`hao.main(["wait", "w2:p9", "--token", sid, "--mode", "file", "--timeout", "5", "--json"])` 返回 0，`status=done`，`via == "sentinel"`，`tail` 含屏幕上的答复；
  - `test_file_mode_still_prefers_result_file`：结果文件稳定且屏幕上也有哨兵 → `via == "file"`，`tail` 是文件内容；
  - `test_file_mode_shell_pane_does_not_scan`：`agent get` 返回 `agent_not_found`、屏幕上有回显的哨兵 → 不因它返回，仍按文件稳定判定。
- [x] **Step 2: 运行** 确认第一条 FAIL。
- [x] **Step 3: 实现**；注意 Task B1 的“已收尾对端立即扫描”在 sentinel 模式，这里是 file 模式，逻辑可共用一个辅助函数 `_settled_sentinel(pane, token, sid, machine, no_agent)`。
- [x] **Step 4: 运行全部单元测试两种模式**、覆盖率；`hao/README.md` 的“等待与结果”一节把文件模式一句改成“结果文件、台账 `done`、屏幕哨兵三者任一即完成”。提交：`feat(hao): file mode also accepts the text sentinel`

### Task B7: `hao done` 不再需要 token

来源：验证轮 V1（协调者 `hao done` 报 invalid token）与 V4b（工作者打印的哨兵三次都没有一次等于任务令牌）。这台机器上的 Claude Code 把十六进制 id 显示成 `{{SECRET_…}}` 占位符，弱模型复述不可靠。对端其实不需要知道 id：它自己的 `HERDR_PANE_ID` 就能定位任务。

**Files:**
- Modify: `hao/scripts/waiting.py:875-933`（`cmd_done`）
- Modify: `hao/scripts/hao`（`_done_run` 允许不传 token；`build_prompt` 两个分支的 done 命令去掉 `--token`）
- Modify: `hao/scripts/ledger.py`（新方法）
- Test: `tests/hao/test_done_by_pane.py`（新建）；golden 夹具与断言 `done --token` 的现有测试
- Docs: `hao/README.md` 的 `done` 一行、`hao/SKILL.md` 约定、`hao/references/protocol.md`

**Interfaces:**
- Produces（`ledger.py`）：`Ledger.running_for(target) -> list[dict]`——状态为 `running` 且 `target` 等于给定 pane 的记录，按 `created` 升序。
- Produces（`waiting.py`）：`cmd_done(token, summary, final=False)` 在 `token is None` 时：取 `os.environ.get("HERDR_PANE_ID")`；没有则 `fail(2, "token required when HERDR_PANE_ID is unset")`；`running_for(pane)` 为空则 `fail(3, f"no running task on {pane}")`；否则取**最新**的一条（`created` 最大）。`--token` 显式给出时行为不变。
- 简报：完整简报与顶级简报里的命令改为 `{hao_command()} done --summary "<…>"`（不带 `--token`）。
- 冲突规则写进文档：同一 pane 上同时只有一个任务在跑是约定；若有多个 running，`done` 落在最新的那个上。

- [x] **Step 1: 写失败的测试**：无 token + `HERDR_PANE_ID=w2:p9` + 一条 running → rc 0，台账该任务 `done` 且 `summary` 写入，stdout 哨兵是该任务的令牌；两条 running → 最新的那条变 done；没有 running → exit 3；无 token 且无 `HERDR_PANE_ID` → exit 2；`--token` 旧用法仍通过；`build_prompt` 两个分支的文本不再含 `done --token`。
- [x] **Step 2: 运行** FAIL。
- [x] **Step 3: 实现**；更新 golden 夹具。
- [x] **Step 4: 运行全部单元测试两种模式**、`test_doc_commands`、`test_phase_d9`；README 的 `done` 行改为 `hao done [TOKEN] [--token TOKEN] [--summary TEXT] [--final] [--json]` 并说明“省略 TOKEN 时按调用者所在 pane 上最新的 running 任务”。提交：`feat(hao): hao done finds the task by the caller's pane`

### Task B8: 结果文件路径不再含 id

来源：验证轮 V4（工作者把结果文件写进了错误的任务目录）。

**Files:**
- Modify: `hao/scripts/ledger.py`（`state_dir()` 旁加 `pane_result_path(pane)`）
- Modify: `hao/scripts/hao`（`cmd_ask` 文件模式：用新路径，派发前删除旧文件）
- Modify: `hao/scripts/hao`（`cmd_clean`：清理孤儿结果文件）
- Test: `tests/hao/test_pane_result_path.py`（新建）

**Interfaces:**
- Produces（`ledger.py`）：`pane_result_path(pane) -> str`——`os.path.join(os.path.dirname(state_dir()), "results", re.sub(r"[^A-Za-z0-9._-]", "_", pane) + ".md")`；必要时创建 `results/` 目录（0700）。
- `cmd_ask` 文件模式：`result_path = _led.pane_result_path(pane)`；派发前若该文件已存在则删除（忽略删除失败）；台账 `result_path` 记这个路径。`_wait_file` 的逻辑不变；它原有的 `state_dir/<sid>/result.md` 回退保留。
- `cmd_clean`：记录整理之后，删除 `results/` 下没有对应 running 记录（`target` 等于该 pane）的结果文件；`--dry-run` 只列出。
- 简报里那句“请先把最终结果完整写入文件 {result_path}”不变，只是路径变了：路径里不再有十六进制 id。

- [x] **Step 1: 写失败的测试**：文件模式 ask 的 prompt 含 `results/w2-p9.md` 结尾的路径、不含 `tasks/<12hex>/result.md`；派发前已存在的旧结果文件被删除，且删除发生在 `agent prompt` 之前（桩记录调用顺序）；结果文件稳定后 wait 返回并删除文件；`hao result <shortid>` 仍能读取；`clean` 删除孤儿结果文件、保留有 running 记录的；`--dry-run` 不删。
- [x] **Step 2: 运行** FAIL。
- [x] **Step 3: 实现**。
- [x] **Step 4: 运行全部单元测试两种模式**；README 文件模式一行与 `references/protocol.md` 写明新路径。提交：`feat(hao): per-pane result path with no task id to copy`

---

## Round C — 可扩展性（verse）

### Task C1: 编队成为数据

**Files:**
- Modify: `hao/references/roles.md`（“默认编队”一节改成数据表 + 说明）
- Modify: `hao/scripts/names.py`
- Test: `tests/hao/test_roles.py`

**Interfaces:**
- Produces（`names.py`）：
  - `_load_formations(path=None) -> dict[str, dict[str, str]]`：`{编队名: {位置键: 角色名}}`，保持文件顺序；角色不在 `ROLES` 里时抛 `ValueError`。
  - `FORMATIONS = _load_formations()`；`def formation_of(name) -> dict | None`。
  - 数据表格式（`roles.md` 里一张独立的表，表头固定）：

    ```markdown
    | 编队 | 位置 | 角色 |
    |---|---|---|
    | `standard` | 协调者 `coordinator` | `orchestrator` |
    | `standard` | 架构师 `architect` | `architect` |
    | `standard` | 技术负责人 `tech-lead` | `tech-lead` |
    | `standard` | 工作者 `worker` | `developer` |
    ```

    行正则：`^\|\s*`([a-z][a-z-]*)`\s*\|\s*[^|`]*`([a-z][a-z-]*)`\s*\|\s*`([a-z][a-z-]*)`\s*\|\s*$`。

- [x] **Step 1: 写失败的测试**：`names.FORMATIONS["standard"] == {"coordinator": "orchestrator", "architect": "architect", "tech-lead": "tech-lead", "worker": "developer"}`（且键顺序一致）；`formation_of("standard")` 返回同一字典，`formation_of("nope")` 为 None；临时 roles.md 里编队行引用不存在的角色 → `_load_formations(path)` 抛 `ValueError`。
- [x] **Step 2: 运行** FAIL。
- [x] **Step 3: 实现** 数据表与解析；“默认编队”一节的说明文字保留（替换角色、一分为二、专项门禁、可合并与不可合并）。
- [x] **Step 4: 运行** PASS。提交：`feat(hao): formations as data in roles.md`

### Task C2: `hao formation` 命令

**Files:**
- Modify: `hao/scripts/hao`（新 `cmd_formation`；`build_parser` 加子命令与别名 `fm`；`_CMD_ALIASES` 加 `"fm": "formation"`）
- Modify: `hao/README.md`（命令表加一行）
- Modify: `hao/references/workflow.md`（“一个完整周期”用 `hao formation` 一次挂好）
- Test: `tests/hao/test_formation_cmd.py`（新建）

**Interfaces:**
- Produces: `cmd_formation(name, pairs, names_list, force, dry_run, machine) -> int`。
  - CLI：`hao formation [name] [position=target ...] [--names a,b,c] [--force] [--dry-run] [--machine MACHINE] [--json]`。
  - `name` 省略：列出编队与位置（`--json` 输出 `{"formations": {...}}`），exit 0。
  - `--names` 的个数必须等于 `pairs` 的个数，按 `pairs` 的顺序对应；名字规则同 `hao name`。
  - 校验失败一律 exit 2 并在 stderr 指明是哪一项：未知编队（列出可用的）、未知位置、缺少位置、重复位置、重复 pane、`--names` 个数不符。
  - 逐个位置调用现有 `cmd_name(target, name, role, force, dry_run, machine)`；某一步失败即停：JSON 输出 `{"ok": false, "formation": name, "applied": [...], "failed": {"position", "pane_id", "error"}}`，退出码用那一步的码。
  - 成功：`{"ok": true, "formation": name, "assigned": [{"position", "name", "pane_id", "role", "tier", "label"} ...]}`；文本模式打印同样的表（可直接贴进状态文件）。
  - `--dry-run`：只校验与预览，不改任何 pane。

- [x] **Step 1: 写失败的测试**（桩 `run_herdr`，沿用 `test_phase_c1c2.py` 的 `run_cli`/`state_stub` 风格）：
  - `test_lists_formations_without_name`；
  - `test_dry_run_assigns_all_positions`：四个 pane、`--names heron,falcon,osprey,wren`、`--dry-run --json` → ok，四行 assigned，没有任何 `pane rename`/`agent rename` 调用；
  - `test_missing_position_is_exit_2_and_names_it`；
  - `test_duplicate_position_or_pane_is_exit_2`（Review Focus 1）；
  - `test_partial_failure_reports_applied`（第三个 pane 已有同名 → exit 6，applied 两项，failed 一项；Review Focus 2）；
  - `test_names_count_mismatch_is_exit_2`。
- [x] **Step 2: 运行** FAIL。
- [x] **Step 3: 实现** `cmd_formation` 与解析器条目；README 命令表加 `hao formation [NAME] [POSITION=TARGET ...] [--names a,b] [--force] [--dry-run] [--machine MACHINE] [--json]`；短别名一行加 `fm`。
- [x] **Step 4: 运行全部单元测试两种模式**（含 `test_phase_d9` 的 flag 守卫、`test_doc_commands`）。提交：`feat(hao): hao formation names a team in one command`
- [x] **Step 5: 真机**（quill 验收时跑）：对 `w2:t64` 的四个 pane 先 `--dry-run` 再实跑，`hao list` 显示四个 label，`hao restore --dry-run` 能恢复。

---

## Round D — 文档侧的性能事实（verse）

CLI 启动的实测（quill，2026-11-30）：`hao status --json` 中位 140ms，其中 Python 解释器启动约 50ms、编译两份脚本约 30ms、`names.md` 词表解析只有 2ms——不值得做懒加载。把这段数字写进 `references/protocol.md` 末尾的“性能备注”一小节（3 行以内），并写明文件模式等待不读屏幕、折行哨兵在已收尾对端上 1–2 秒内认出（Task B1 之后）。提交：`docs(hao): record CLI latency facts`.

---

## Round E — 真机套件暴露的问题（verse，2026-12-01）

quill 跑 `run_live.py --quick` 得到 36 PASS / 6 FAIL / 1 SKIP 后追加的一轮，五个 commit：`54a718c`（哨兵确认后给结果文件 5 秒宽限）、`71ce4ef`（非 working/blocked 的对端都立即尾扫，覆盖无 agent 的 shell pane）、`7a51d66`（`clean` 删空的 `results/` 与 state 根目录）、`51a3c3b`（套件里写死的名字改为未被占用的）、`9c30937`（两个非哨兵场景改用 file 模式）。之后完整真机套件 45 PASS / 0 FAIL / 1 SKIP。

## 真机验证轮（quill；每轮把结果补到本文件末尾的“验证记录”）

四个示例 pane：协调者 `w2:pCC` heron（deepseek v4.1 flash）、架构师 `w2:pCF` falcon（kimi k3.1 pro）、技术负责人 `w2:pCD` osprey（Qwen3.8 Max，暂用 `project-manager`）、工作者 `w2:pCE` wren（glm-5.3-flash）。每轮结束用 `agentsview session usage <id> --no-sync --json` 量各角色 token。

| 轮 | 场景 | 验什么 | 状态 |
|---|---|---|---|
| V1 | 协议探针 A1–A4 | 各模型能否走完协议；嵌套唤醒链 | 已完成，见设计稿 §11 |
| V2 | 设计稿双审 R1–R2 | 架构师与技术负责人的门禁判断质量 | 已完成，见设计稿 §11 |
| V3 | 标准编队完整周期 | 协调者启动简报、五道门、状态文件、后台等待；目标是 Task B2 之外的两个小改动（由编队实施，单独分支 `feat/hao-formation-v3`，审核后合入） | 已完成（旧内核；G0–G3 留下裁决，协调者一段由 quill 接手） |
| V4 | 轻量直派 | 调用方 → 工作者，`--mode file`，短超时与 exit 4 处理 | 已完成（工作做对、信号没送达；产物 `599675e` 已合入） |
| V5 | 返工与升级 | 任务卡含容易被漏的标准；交付门禁退回、两次后升级到协调者 | 已完成（新内核；方案门禁退两次→上报→架构师改方案→第三次通过；产物 `dbf367d` 已合入） |
| V6 | 并行工作者与合并 | 两个工作者各一个 worktree（quill 另起一个工作者 pane），技术负责人合并后重跑验收 | 已完成（新内核；Claude Code 与 pi 并行，合并后暴露红基线并升级，终审退一次后返工通过；protocol.md 字段速查表已合入） |
| V7 | 专项门禁 | 变更涉及信任边界与输入处理，加独立的 `auditor`（quill 另起一个 Qwen 评审 pane） | 已完成（新内核；初审给出唯一必须修改项 → 返工 → 同一位评审角色复审通过 → 终审退一次 → 再返工 → 第二轮复审与终审通过；修复已合入） |

V3 的目标改动（编队实施；verse 不做这两项）：

- **Task V3-a: 文件模式下不查宽度、不报窄 pane 警告。** `cmd_ask` 在 `mode == "file"` 时跳过 `pane_width()` 与 `warn_narrow_pane()`，输出里不带 `target_cols`。测试：`tests/hao/test_phase_r.py` 加 `test_ask_file_mode_skips_width_and_warning`（宽度 25 的桩 → stderr 无 warning，JSON 无 `target_cols`）。
- **Task V3-b: 顶级简报的 `--summary` 说明。** `build_prompt` 的 top 分支把 `--summary "<结论>"` 改为 `--summary "<结论本身，不要写'已给出…'之类的描述>"`。测试：更新断言该字符串的现有测试（`grep -n '<结论>' tests/hao`）。

V4–V7 的目标任务（都是小而真、能用命令验收的文档改动，通过后由 quill 合入 `feat/hao-formation`；在分支 `spike/hao-validation` 上做，避免和 verse 的 Round A 抢同一个 worktree）：

| 轮 | 目标任务 | 场景要点 |
|---|---|---|
| V4 | `hao/references/protocol.md` 末尾加“性能备注”一节（≤8 行，数字取本计划“验证记录”里的实测） | 调用方直接派给工作者，`--mode file --timeout 300`；另派一次不带 `--mode`、`--timeout 20` 的短超时任务，验证 exit 4 之后的处理路径 |
| V5 | `tests/hao/live/README.md` 加 `## 文件模式场景` 一节（≤25 行，只改这一个文件，其它行不得变动） | 任务卡里放两条容易被漏的标准（只改一个文件、不超过 25 行），观察交付门禁退回、第二次仍不过时升级到协调者 |
| V6 | 两个互不依赖的小节：A `hao/references/workflow.md` 加“常见故障排查”（≤20 行）；B `hao/references/protocol.md` 加“wait 返回字段速查”表 | 两个工作者各一个 worktree（第二个由 quill 另起 pane），技术负责人合并后在合并分支上重跑单元测试，再送终审 |
| V7 | 对 Round C 的 `hao formation` 参数解析做安全评审（纯评审，不改代码） | 技术负责人出送审单，`auditor`（quill 另起一个评审 pane）出“通过 / 必须修改项”，然后终审 |

---

## 收尾（quill）

1. 全量：单元测试两种模式、覆盖率、集成冒烟、`run_live.py` 完整运行（零残留）。
2. README 上手示例与 `hao formation` 在真机原样跑；`git status` 干净、`git worktree list` 无多余。
3. 文档对照 CLI 真实面全量核对（解析器的全部 flag 与 README 命令表）。
4. push 分支，`gh pr create --base main`，等用户合并。

## 验证记录

（逐轮补充：时间、场景、各门裁决、各角色 token、发现的问题与处置。）

- **CLI 启动基线（2026-11-30）**：`status --json` 140ms、`list --json` 117ms、`doctor --json` 160ms（各 5 次取中位）。
- **V1 + V2 的各角色 token（2026-11-30，agentsview）**：探针 A1–A4 与设计稿双审合计。

  | 角色 | 模型 | 调用 | 处理 | 输出 | 输出占比 | 峰值上下文 |
  |---|---|---|---|---|---|---|
  | 协调者 | deepseek v4.1 flash | 6 | 21.3 万 | 5.28 万 | 24.8% | 6.1 万 |
  | 架构师 | kimi k3.1 pro | 5 | 15.3 万 | 0.96 万 | 6.3% | 3.9 万 |
  | 技术负责人 | Qwen3.8 Max | 7 | 27.2 万 | 1.72 万 | 6.3% | 5.5 万 |
  | 工作者 | glm-5.3-flash | 3 | 8.9 万 | 0.60 万 | 6.8% | 3.2 万 |

  最便宜的协调者输出了最多的 token（是架构师的 5.5 倍），原因是 pane 开着 max effort，一步汇报推理了 2.5 万 token、耗时 7.7 分钟。短会话里推理开销占比高（6%–25%），长会话里是上下文重读占主导（上一轮 0.3%）；两种情况指向同一个结论：**角色用多少 token，主要取决于它被叫到几次、每次带多大上下文、开多高的推理档**，和模型标价关系不大。
- **V1 补记：协调者把 `hao done` 的任务 id 抄错了。** A3b 里它最后调用 `hao done` 时报 “invalid token”，于是按简报的约定只打印了汇报和哨兵、没有重试（这一点是对的）；但当时 pane 只有 26 列，哨兵被折成两行，文本通道也认不出。台账记录一直停在 running，事后由 quill 取消。结论：对 deepseek v4.1 flash 这类协调者，文件模式不是可选项——它的汇报必须靠结果文件取回，不能靠它拼对 id。
- **环境事实（2026-11-30）：这台机器上的 Claude Code 会把十六进制 id 显示成 `{{SECRET_…}}` 占位符。** 对端模型看到的是占位符而不是真实 id，只有原样复述占位符才会被还原。kimi、qwen、verse（deepseek flash）复述得稳；协调者那次的 `hao done` 报 invalid token、V4 里工作者把结果文件写进错误的目录，都是弱模型没有原样复述的结果。凡是要求对端复述 id 的完成动作（`hao done --token`、结果文件路径）对弱模型都不可靠；打印哨兵是它们做得最稳的一件事。由此加了 Task B6：文件模式同时认文本哨兵。
- **V4b（exit 4 路径，2026-11-30 23:41–23:44）：工作者在 141 列的宽 pane 上打印了哨兵，`hao wait --timeout 150` 仍然认不出。** 把它的会话记录和任务令牌比对（不打印 id）：三次输出里一次是没被还原的占位符原文，两次是 `hao-` 后只有 11 位十六进制，没有一次等于任务令牌。短超时那次（15 秒）按文档先 `hao status` 再续等，流程本身对，但哨兵通道对它已经失效。
- **根因（2026-12-01 00:00 前后确认）：这台机器上共用的 Claude Code 代理把十六进制 id 显示成 `{{SECRET_…}}` 占位符，而占位符到真实值的映射在不同会话之间共享、会被重新绑定。** 直接证据：verse（deepseek flash，此前两次都写对了结果文件）把 Round B 的汇报写进了协调者那个任务的目录，协调者等待“清单执行完毕”时拿到的 `tail` 是 verse 的汇报；协调者自己调用 `hao done` 时令牌被拼成“占位符 + 半段字面量”。结论：**任何要求对端复述 id 的完成通道都不可靠，与模型强弱无关**。由此新增 Task B7（`hao done` 不需要 token，按调用者 pane 找最新任务）、B8（结果文件按 pane 命名，不含 id）；B6 让 file 模式同时认哨兵。三者都已在 Round C 落地并由 quill 在真机上单独验证（token-less done、文件取走即删）。
- **V3（标准编队完整周期，2026-11-30 23:25 起，用已安装的旧版 hao）**：协调者收到启动简报后 5 分钟派出第一步；架构师 6 分钟写出带编号验收命令（A1–A6）、风险与不做的事；技术负责人写出三张自包含任务卡；架构师的方案门禁结论是“A1–A6 均由 T1–T3 覆盖，无缺口”。工作者用测试先行完成 T1（提交 `a34e736`），交付单写进了错误目录（旧版路径含 id）。技术负责人的后台等待满 900 秒后按规则读屏恢复，并到工作者的会话记录里核对“实现前 FAIL、实现后 PASS”，T1 过交付门禁（带注记），还登记了一个与本次无关的基线缺陷并给出三个裁决选项、没有擅自处理。协调者这一侧在等待技术负责人时被串台的内容取走，按规则停下来报告、没有重派——它是对的，错的是旧内核。剩余步骤（T2、T3、终审）由 quill 接手协调完成。各角色 token 见本节末尾的汇总。
- **V3 收尾（2026-12-01 00:52–01:08）**：技术负责人把三张卡全部过完交付门禁（T2、T3 各自重跑验收命令、核对提交范围、到工作者会话记录里取“实现前 FAIL”的证据），提交送审单（`7be628c`）；quill 用新版内核派终审，架构师 15 行内给出“通过”并对送审单的每条风险和拿不准各一句裁决（195 秒，`via=file`）。产物里只有 `426470d`（顶级简报 `--summary` 说明）是上游没有的，已 cherry-pick 为 `74a54fa`；另外两个提交与上游的 B5、A4 重复，不合并。
- **到 V3 为止的各角色累计 token（agentsview，含 V1–V4）**：

  | 角色 | 模型 | 调用 | 处理 | 输出 | 峰值上下文 |
  |---|---|---|---|---|---|
  | 协调者 | deepseek v4.1 flash | 36 | 374 万 | 10.0 万 | 15.3 万 |
  | 架构师 | kimi k3.1 pro | 21 | 132 万 | 2.6 万 | 9.3 万 |
  | 技术负责人 | Qwen3.8 Max | 64 | 728 万 | 14.2 万 | 16.6 万 |
  | 工作者 | glm-5.3-flash | 56 | 303 万 | 4.0 万 | 7.3 万 |

  最贵的模型处理得最少（架构师的量是技术负责人的 18%），这是设计想要的分布。技术负责人承担了最多的轮次：拆解之外，它为每个交付重跑验收、还替传输层的缺陷去翻会话记录取证据。
- **V5（返工与升级，2026-12-01 01:07–01:38，四个 pane 全部走 feat/hao-formation 上的新版内核，pane 当时都只有约 25 列）**：目标是在 `tests/hao/live/README.md` 追加“文件模式场景”一节。方案门禁第一次退回（任务卡缺可执行的验收命令、人工判断项 A5 的判定位置与流程冲突、A6 没有任务覆盖），协调者原样转给技术负责人；第二次仍退回（架构师自己写的方案文字与任务清单冲突），协调者按简报停下来向 quill 报告并附证据。quill 裁决“请架构师改方案后再审”，第三次通过（01:28）。工作者首轮过交付门禁（`dbf367d`，+6 行），**交付单第一次自动取回（`via=file`，全程没依赖 `hao done`）**；终审通过（01:38）。全程 31 分钟，其中 quill 的介入只有一条裁决。两处收获：（1）启动简报第 3 步原来只写“第二次仍退回就停下来”，少了设计里的“架构师改方案后再审一次”，已补进 `workflow.md`；（2）架构师在方案里明确写“不得为了演练退回而故意制造失败”，交付门禁因此没有人为触发出退回，返工路径是由方案门禁真实触发的。
- **V6（并行工作者与合并，2026-12-01 01:45–02:58，新内核）**：两个互不依赖的小节，技术负责人在同一秒把两张卡分别派给 Claude Code 工作者 wren 和 pi 工作者 robin（quill 另起的一个 pane），两个后台等待都返回后才进门禁，各自首轮通过；在 A 的 worktree 里 `git merge` B 的分支后重跑单元测试，暴露出验证分支基于修复前的提交（`test_roles` 27≠28，红基线）——技术负责人停下上报，协调者转给架构师，架构师裁决一次性窄豁免并补一张卡；终审第一次退回（新表里两处释义与事实不符），返工卡派给 pi 工作者，再合并，复审通过。73 分钟，quill 全程没有介入。基线不一致（两个 worktree 的起点差一个提交）也是技术负责人先发现、架构师裁决 ff-only 对齐的。
- **最终数字（2026-12-01，V7 合入后）**：见本文件末尾“最终复核”。
- **各角色累计 token（agentsview，V1–V7，各角色自会话开始计）**：

  | 角色 | 模型 | 调用 | 处理 | 输出 | 峰值上下文 |
  |---|---|---|---|---|---|
  | 协调者 | deepseek v4.1 flash | 207 | 4481 万 | 19.6 万 | 33.1 万 |
  | 架构师 | kimi k3.1 pro | 91 | 1248 万 | 7.3 万 | 23.3 万 |
  | 技术负责人 | Qwen3.8 Max | 204 | 4750 万 | 44.2 万 | 39.1 万 |
  | 工作者 | glm-5.3-flash | 89 | 614 万 | 7.2 万 | 11.7 万 |
  | 评审角色（只跑了 V7） | Qwen3.8 Max | 17 | 84 万 | 5.8 万 | 7.4 万 |

  协调者和技术负责人是同一个会话连跑了五个目标（V3–V7），上下文一路涨到 33–39 万，处理量分别是架构师的 3.6 倍和 3.8 倍——这正是设计里“一个目标一份上下文、换目标就清空”要避免的；这一轮为了连续观察没有清空，数字反过来印证了那条规则。最贵的模型架构师的处理量只有技术负责人的四分之一；专项门禁的评审角色一轮只用了 84 万 token，换来一条真实的必须修改项和四条残余风险。
- **V4（轻量直派，2026-11-30 23:35–23:40）：工作做对了，完成信号没送达。** quill 直接用 `--mode file --timeout 300` 派给工作者 wren（glm-5.3-flash，pane 当时 25 列）：在 `protocol.md` 末尾追加“性能备注”。它 2 分 17 秒完成，提交 `599675e`（+6 行，只追加），主检出干净，交付单内容完整（从会话记录读到）——但把结果文件写进了错误的任务目录（它日志里路径的 id 段是 19 个字符的占位符原文），文件模式的两次等待都在超时结束。这正是 Task B6 要修的缺口；产物本身可用，收尾时由 quill 把 `599675e` 合入 `feat/hao-formation`。

### 最终复核（2026-12-01，V7 合入后）

- 单元测试 553 个，正常与离线两种模式全过；语句覆盖率 93.8%；集成冒烟 INTEGRATION OK；文档命令守卫与 flag 守卫通过。
- 真机套件完整运行 45 PASS / 0 FAIL / 1 SKIP（跳过的是需要 `--kinds pi,claude` 的 Claude Code 场景，单独运行 2 PASS），零残留。
- `hao formation standard …` 在四个真实 pane 上先 `--dry-run` 再实跑，`hao restore --dry-run` 能恢复全部四个。
- 七轮真机场景（V1–V7）全部完成；协调者、技术负责人、工作者、评审角色用的都是用户的或 quill 另起的真实实例，没有桩。
