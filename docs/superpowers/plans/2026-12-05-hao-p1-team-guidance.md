# hao P1：场景引导与角色锚定（2026-12-05）

> 分支 `feat/hao-p1-team-guidance`（从 main `e8271af` 切出，已含 #20），worktree `/Users/spoon/Code/.worktrees/skill-vault-p1`。不 push 到 main、不合并 PR；合并由人决定。

## 需求说明

- **目标**：P1 四块——①场景→形态决策表；②角色锚点注入；③compact 3-pane 编队；④角色禁区。让用户按场景被引导组队，并让 agent 在长会话里不忘角色、不越权。
- **范围内**：`hao/references/workflow.md`、`hao/SKILL.md`、`hao/references/roles.md`、`hao/scripts/hao`（`build_prompt`）、`hao/scripts/names.py`（如需）、对应测试与文档。
- **范围外**：P2（快照、status --machine、跨机纳管）、P3（独立薄 skill）、P4（事件订阅，已否决）。
- **约束**：只用标准库；不记录 agent 使用的模型；不做流水线命令；不按任务 id 自动拼历史上下文；运行时零残留；不带角色时行为逐字节不变。
- **已定事项**：
  - 角色锚点是**每次 `hao ask` 派活时由 `build_prompt` 注入一次**（约 30 token），不是每轮对话注入；缓解长会话角色遗忘，不根治。
  - compact 编队是 3 槽：`coordinator`（协调者兼技术负责人，角色 `techlead`）、`architect`（角色 `architect`）、`worker`（角色 `developer`），解决“协调者与技术负责人同 pane 时 `hao formation` 拒绝重复 pane”的问题。
  - 角色禁区写进 `roles.md` 每个角色（“绝不做什么”），供锚点注入和交付门禁参考。
- **工作目录与分支**：`/Users/spoon/Code/.worktrees/skill-vault-p1`，分支 `feat/hao-p1-team-guidance`。所有读写用绝对路径。**不要碰主检出，不要 push，不要合并。**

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

**给架构师**：所有回复不超过 15 行，结论先行。方案写在本文件“方案与验收标准”一节（80 行以内）。回复只给文件路径和摘要。

## 方案与验收标准

### 1. 场景 → 形态决策表（`workflow.md` 详表 + `SKILL.md` 2 行入口）

- **放置位置**：完整“3 问向导 + 决策表”放 `hao/references/workflow.md` 顶部“规模表”之后；`hao/SKILL.md`“编队协作流程”仅补 2 行入口指针，避免每次加载膨胀上下文且确保调用方触发即知去引导用户。
- **组队前 3 问**（调用方按顺序问用户）：① 是一步完成的小活还是要拆多张卡？② 当前可用几块 pane（1 / 3 / 4+）？③ 是否涉及安全、交互、性能或纯文档/排障？
- **决策表草案**：

| 场景特征 | 推荐形态 / 编队 | 角色配置 | 专项门禁 |
|---|---|---|---|
| 单任务、几十分钟内可完 | 轻量（无编队） | 直接派 1 个 `low`（`developer`/`debugger`/`docwriter`/`researcher`） | 无 |
| 多任务目标、3 块 pane（协调者兼技术负责人） | 紧凑编队 `compact` | `coordinator`=`techlead`、`architect`、`worker`（按专长可换） | 按需 |
| 多任务目标、4 块 pane（职责完全分离） | 标准编队 `standard` | `coordinator`=`orchestrator`、`architect`、`techlead`、`worker` | 按需 |
| 超 12 张卡或 ≥3 路并行工作者 | 扩展标准编队 | 技术负责人拆为 `projectmanager` + `reviewer`，并行工作者各占 1 pane | 按需 |
| 涉认证/权限/边界 · 界面 · 性能 · 需打分 | 在上述编队上叠加 | G2 后、G3 前独立增加 `auditor` / `uxdesigner` / `analyst` / `evaluator` | 对应专项门 |

### 2. 角色禁区（`hao/references/roles.md` 第 5 列 + `names.py` 解析）

- **写法**：在 `roles.md` 5 张角色表统一加第 5 列 `禁区`（`| 角色 | 档位 | 职能组 | 职责 | 禁区 |`），28 个角色各写 1 条 ≤16 字的硬红线（如 `architect`：`不直接改业务代码、不越过门禁`；`developer`：`不改任务卡外文件、不自行合分支`；`techlead`：`不替架构师改方案、不采信自评`；`orchestrator`：`不转述篡改交接、不替做技术评审`）。
- **解析与兼容**：`hao/scripts/names.py:65–86` 将 `_ROLE_ROW` 扩展为兼容可选第 5 列（`(?:\|\s*([^|]+?)\s*)?`），写入 `ROLES[role]["forbid"]`（缺省 `""`）；既有 4 列测试表仍兼容，正式 28 角色在 `test_roles.py` 强制断言 `forbid` 非空。
- **双处复用**：① `build_prompt` 锚点直接读 `ROLES[role]["forbid"]`；② `workflow.md` G2 交付门禁检查单增加“对照目标角色在 `roles.md` 的禁区核对 diff 与行为”。

### 3. 角色锚点注入（`hao/scripts/hao` `build_prompt` 与 `cmd_ask`）

- **签名与位置**：`build_prompt(task, token, result_path=None, text_only=False, tier=None, max_lines=None, role=None)` 新增可选 `role=None`；`cmd_ask`（约 847 行）传入已解析的 `role`。
- **注入格式**：当 `role` 在 `ROLES` 中时，在 `[TASK <shortid>]` 之后、`--- 任务开始 ---` 之前插入**恰好 1 行**（~30 token）：
  `[ROLE <role> | 职责：<duty>；禁区：<forbid>]`（若 `forbid` 为空则省略`；禁区：...`）。
- **兼容性**：`role` 为 `None`、未知或旧带连字符 label（不在 `ROLES`）时不插入任何行，现有无角色行为与 `prompt_*.golden` 逐字节不变。
- **`top` 档同样注入**：`top` 档（如 `architect`/`arbiter`）最怕长会话越权写代码，1 行仅 ~30 token，远低于返工成本，且三档规则统一无特例。

### 4. `compact` 3-pane 编队（`hao/references/roles.md` 编队表）

- **改动**：在 `roles.md:64–69` 编队表直接新增 3 行：`| compact | 协调者兼技术负责人 coordinator | techlead |`、`| compact | 架构师 architect | architect |`、`| compact | 工作者 worker | developer |`（键名均带反引号）。
- **自动加载与重复 pane**：`compact`（7 字母）与 3 个位置名均满足 `NAME_KEY_RE`（`^[a-z]{4,20}$`），`names.py:105–142` **自动加载，无需改 `names.py` 或 `cmd_formation`**。调用 `hao formation compact coordinator=<p1> architect=<p2> worker=<p3> --names a,b,c` 时 3 个槽位对应 3 个不同 pane，天然通过 `seen_panes` 校验；`standard` 对同 pane 填两槽仍保持 exit 2（坚持一 pane 一 label）。

### 验收标准

1. **P1-1 角色目录与 `compact` 加载（机检）**：`names.ROLES` 28 个角色均含非空 `duty` 与 `forbid`；`names.FORMATIONS["compact"]` 为 `[("coordinator","techlead"),("architect","architect"),("worker","developer")]`；`hao formation compact ...` 3-pane 正常执行且不放宽重复 pane 校验。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p1/tests/hao && python3 -m unittest test_roles test_formation_cmd -v`
2. **P1-2 角色锚点注入与无角色逐字节不变（机检）**：已知 `role`（含 `top`/`mid`/`low`）在 `build_prompt` 与 `cmd_ask` 的 `[TASK ...]` 后注入 1 行 `[ROLE ...]`，且防回显（`token not in prompt`）与 `tail` 提取不受影响；`role=None`/未知角色输出与 `prompt_*.golden` 逐字节一致。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p1/tests/hao && python3 -m unittest test_phase_roles_ask -v`
3. **P1-3 全量回归与文档守卫（机检）**：全量单测、离线 `PATH` 单测、文档命令守卫与 `hao/README.md` ≤ 200 行全过。
   命令：`cd /Users/spoon/Code/.worktrees/skill-vault-p1/tests/hao && python3 -m unittest discover -s . -p 'test_*.py' < /dev/null && wc -l /Users/spoon/Code/.worktrees/skill-vault-p1/hao/README.md`
4. **P1-4 文档可读性与一致性（人工）**：`workflow.md` 含 3 问向导、场景→形态决策表与 G2 禁区核对项，`SKILL.md` 含精简入口，28 条禁区简洁无矛盾、不含旧带连字符角色名。

### 风险

1. **锚点仅在每次 `hao ask` 注入一次**：无法管束对端单轮多工具调用内的内部漂移，需配合状态文件、定期清会话与 G2 diff 机检共同生效。
2. **自定义 4 列 `roles.md` 与 `hao/README.md` 200 行上限**：`_ROLE_ROW` 必须保持第 5 列可选以免破坏 4 列测试夹具；`hao/README.md` 现恰 200 行，若提及 `compact`/锚点须压行保 ≤ 200。

### 不做

- 不做每轮对话注入/常驻上下文同步，不按任务 id 自动拼历史上下文；
- 不改 `cmd_formation` 允许同一 pane 挂两个角色（坚持一 pane 一 label）；
- 不做 CLI 交互式问答命令，不记录模型，不碰 P2/P3/P4 范围。

## 任务清单

（技术负责人写）

| 编号 | 目标 | 范围 | 验收引用 | 状态 | 分支 | 退回次数 |
|---|---|---|---|---|---|---|

## 执行记录

| 时间 | 门 | 结论 | 原因 |
|---|---|---|---|
| 2026-12-05 | G0 需求确认 | 确认 | 用户拍板 P1 推进；#20 已合并 |
