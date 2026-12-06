# 全局 `~/.claude/CLAUDE.md` “只留原则”改造完整方案（v4，2026-12-06）

## 0. 当前状态与用户决定

- **本次动作**：仅在新切分支提交本方案文档，**不改动 `/Users/spoon/.claude/CLAUDE.md` 及 `~/.claude/` 下任何文件**。
- **用户已定事项**：
  1. **按场景显式区分工作模式**：用户明确指出推文、`CLAUDE.md` 与 `pstack` 本不冲突，要求在 `CLAUDE.md` 中显式区分 **`human-in-the-loop`（人在环，人审核）** 与 **`agent-auto`（代理自动，自决策完成）** 两种场景，替代原先的折中调和写法。
  2. **`mcp-hub`**：**暂缓不建**（第 5 节评估与规格保留备查）。
  3. **`~/.claude/CLAUDE.md` 草稿**：状态为 **“待批准，未应用”**（第 2 节为最新逐字草稿，批准后才执行备份替换）。
  4. **消融试点**：**暂不跑**（第 6 节设计保留备查）。
  5. **`context-audit` 技能**：**尚未获准实施**（第 4 节已写清其作用，待用户确认）。

**来源（三个）**：① X 帖子 <https://x.com/poteto/status/2128595523787431957>（@poteto，审计面向代理的文本并用消融证明其价值）；② `backnotprop/pstack` <https://github.com/backnotprop/pstack>（帖子作者的技能包，MIT，v0.15.51）；③ 用户 `CLAUDE.md` 的源头 `multica-ai/andrej-karpathy-skills` <https://github.com/multica-ai/andrej-karpathy-skills>（MIT）。三个来源的原文和克隆件只留在 quill 本机的 `~/Code/agent-context-audit/source/`，不随仓库分发。设计推演过程见 `docs/superpowers/specs/2026-12-06-claude-md-principles-design.md`。

## 1. 用户原则、三源关系与分层规则

> **核心原则（用户定调）**：“`CLAUDE.md` 是原则和思想，具体的实现细节可以沉淀到 skill 中，因此 `CLAUDE.md` 是需要和 `skill-vault` 中的 skill 配合使用的。”

- **三源关系（按场景互补，并非冲突）**：`andrej-karpathy-skills`（停下来问、先对齐再动手）面向**人在环**场景；`pstack` 的自主原则（`never-block-on-the-human`）面向**代理自动**场景；`@poteto` 推文的文本治理（第 6 节）与前两者**正交**，对两种模式同时生效。区分场景后三者各归其位，无需强行调和。
- **三层分工**：① **常驻原则层（`~/.claude/CLAUDE.md`）**仅留模式边界、行为护栏、硬政策与文本负债元原则，不写步骤、命令或模板；② **按需执行层（`skill-vault` 技能）**承接多步流程、命令清单、模板与反例；③ **机检层（代码/类型/lint/测试/hook）**接管可机检规则并删散文。
- **指针硬约束**：只能指向本机 `~/.claude/skills` **已安装**的技能（已装：`mcp2cli`、`writing-plans`、`brainstorming`、`executing-plans`、`hao`、`hao-team`、`tdd-playbook`——`tdd-playbook` 已随 #26 合并并经 magpie 装好；未建：`mcp-hub`，不得写入指针）；且只写硬政策路由（第 5 节 `mcp2cli`）与多步计划承接位（第 4 节 `writing-plans`/`executing-plans`）。

## 2. 新版 `~/.claude/CLAUDE.md` 整份逐字草稿（待批准，未应用）

> 体积核算：本版新增 `Operating Modes` 显式区分两种场景，并删去原第 1 节第 3 条折中句，实测 **2297 字节**（含末尾换行；不含末尾换行 2296 字节；49 行），控制在 **2.3 KB 以内**，较原版 3283 字节（84 行）净减 **30.0%**。

```markdown
# CLAUDE.md

Coding principles. Merge with project rules; use judgment on trivial tasks.

## Operating Modes

- **Human-in-the-loop (default):** Present assumptions and approach before non-trivial edits; humans review deliverables and decide merges/releases.
- **Agent-auto (explicit opt-in):** Only when told "auto", "unattended", "decide yourself", or given a run-to-completion goal. Decide direction and finish end-to-end; plans are self-tools, not approval gates; report decisions and results when done.
- **Both modes:** Pause before irreversible or external actions unless explicitly authorized.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

- State assumptions, interpretations, and simpler options; push back when warranted.
- When unclear, stop, name what's confusing, and ask (human-in-the-loop), or decide and log (agent-auto).

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No unrequested features, flexibility, or configurability; no single-use abstractions or impossible-case error handling.
- If 200 lines could be 50, rewrite it.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

- Don't "improve" adjacent code/comments/formatting or refactor unbroken code; match existing style.
- Every changed line must trace to the request; remove imports/variables/functions YOUR changes make unused, and mention (don't delete) pre-existing dead code.

## 4. Goal-Driven Execution

**Define verifiable success criteria. Loop until verified.**

- Use checkable goals: write a failing test first for new behavior/fixes; confirm tests pass before/after refactors.
- Multi-step work: align a plan first in human-in-the-loop (`writing-plans`/`executing-plans` if non-trivial); self-plan as needed in agent-auto.

## 5. MCP Lazy Loading

**Lazy-load MCPs on demand; never register them in client configs or install MCP packages directly.** Use `mcp2cli` skill first.

## 6. Agent-Facing Text as Liability

**Prefer code, types, lints, and tests over prose.**

- Don't restate code, types, or model defaults in agent docs/skills.
- Move checkable rules to lints, types, tests, or hooks, then delete prose.
- On recurring mistakes, add a check first; for judgment calls, keep one concise rule with a failure example.
```

> 备查：若未来决定启用并安装 `mcp-hub`，仅将第 5 节 ``Use `mcp2cli` skill first.`` 改为 ``Use `mcp-hub` skill first.``（仍为 2335 B）。

## 3. 逐节逐句对照表（原 84 行完整去向）

| 原文位置与内容 | 处理方式 | 新位置 / 承接方 |
|---|---|---|
| L1–5 标题、导语、Tradeoff | 改写压缩 | 新版 L1–3（去与自动模式潜在抵触的“慎于求快”固定偏向，保留合并项目规则与琐碎任务酌情） |
| （新增）`Operating Modes` | **新增** | 显式区分 `human-in-the-loop`（默认）、`agent-auto`（显式授权信号）与两模式共同不可逆/对外红线；取代 v3 第 1 节第 3 条折中句 |
| L7–10 第 1 节标题与核心句 | 保留 | 新版第 1 节标题与粗体句（逐字） |
| L11 `Before implementing:` | 删除 | 去小标题 |
| L12–15 假设/多解/更简方案/不明即停下问 | 改写并按模式分流 | 第 1 节 2 条：保留假设/多解/反驳；遇不明确时，人在环停下问、代理自动自决并记录（原 v3 第 3 条折中句已删） |
| L17–19、L25 / L21–24 / L27 | 保留/合并/去重 | 第 2 节核心句与 2 条（模式无关）；删 L27 重复自问句 |
| L29–31、L40 / L33,39 / L34–37,41,43 | 保留/删标题/去重 | 第 3 节拍平为 2 条（模式无关），合并 L37 与 L41 重复的死代码规则 |
| L45–47、L61 第 4 节核心与验收对比 | 保留微调/压缩 | 第 4 节粗体句与第 1 条前半句 |
| L49–52 三个测试先行/回归示例 | 原则保留 + 细节移出 | 融入第 4 节第 1 条；详细的测试先行流程由已安装的 `tdd-playbook` 承接（靠它自己的触发描述生效，不在 `CLAUDE.md` 里加指针） |
| L54–59 多步计划模板 | **移出并按模式分流** | 第 4 节第 2 条：人在环先对齐计划（非平凡交 `writing-plans`/`executing-plans`），代理自动按需自用计划、不作审批关卡 |
| L63、L82 分隔线；L84 结尾口号 | 删除 | 无执行约束 |
| L65–67、L75–77 MCP 硬政策与禁令 | 改写原则化 | 第 5 节加粗句（模式无关） |
| L69–73、L78、L80 `mcp2cli` 操作步骤 | 移到技能 | 已实读 `mcp2cli/SKILL.md`（18.2 KB）核实全覆盖 |
| （新增）第 6 节 文本负债治理序 | 新增 | 新版第 6 节（正交于两种模式） |

## 4. `context-audit` 技能是干什么的

- **一句话定义与解决的问题**：`context-audit` 是一个**专门给 AI 规则文件和技能库做“体检和瘦身”的按需技能**。当你的技能装到五六十个、全局 `CLAUDE.md` 和各仓库 `AGENTS.md` 越写越长时，没人说得清哪些句子真有用、哪些只是重复废话在白占上下文窗口；它就是用来定期清理这些文字负担的。
- **何时用到、怎么触发（绝不自动触发）**：只有你主动点名时才会运行（设为禁止模型自动调用，平时写代码完全不会跑出来打扰）。典型触发原话：“审计一下我的 `CLAUDE.md`”、“看看哪些技能或规则白占上下文”、“给 `AGENTS.md` 跑一次删减对照测试”。
- **具体做哪四步（以审计原 `~/.claude/CLAUDE.md` 第 5 节为例）**：
  1. **摸底盘点并分三类**：量出每个规则文件的大小，把每条规矩分成三类——“代码/工具能自动检查的”、“模型本来就会或别处已写过的”、“必须留给人定的判断原则”。*例子*：量出原第 5 节占 1119 字节（全文 34%），分出“MCP 必须走 `mcp2cli`、禁手动改配置”是硬规矩，而“先查 `bake list`、用 `--list`/`--help`”只是把 `mcp2cli` 技能里的步骤抄了一遍。
  2. **能转自动检查的先转**：把能交给代码检查工具、测试或拦截脚本的规则先做成真正的检查并跑通，再把重复文字划入“可删”清单（*例子*：若要强拦截修改 `.mcp.json`，先配好检查再删冗长警告）。
  3. **拿不准的做对照测试（可选）**：对说不清删掉会不会变差的判断类文字，在隔离环境里用“留着这段字”和“删掉这段字”各跑同一批真实任务，遮住来源请第三方打分，并核对运行记录看模型有没有真打开过这些文件。（像第 5 节这样一眼就能分清复述的，就跳过这步，不花钱。）
  4. **输出对比报告等你拍板**：汇总体检结果与逐条改写建议（*例子*：列出原第 5 节 1119 字节 vs 压缩后约 150 字节的原文对比，并说明删掉的步骤已由 `mcp2cli` 技能承接）。
- **输出与边界**：输出一份体检报告（每文件字节数、逐条分类、建议换成的自动检查、删改原文对照、从未被打开的僵尸文件），**默认只看不改**；不自动删文件、不改业务代码、不是日常写代码时挂着用的工具。
- **与 `CLAUDE.md` 第 6 节的关系**：第 6 节是常驻的**原则**（提醒平时别乱堆文字、能自动检查就别写散文）；`context-audit` 是把原则里“把旧规矩换成自动检查、拿实验证明文字值不值”做成**可复用的操作流程**，放在技能里而不塞进 `CLAUDE.md`。
- **值不值得用，以及耗时与成本**：
  - **值得用**：① `CLAUDE.md` / `AGENTS.md` 越写越长、感觉模型开始忽略旧规矩时；② 装了几十个技能想做季度大扫除时；③ 想大改一份核心规范、怕删坏效果需要实测托底时。
  - **不值得用**：① 只有几十行一眼看得清的小文件；② 刚新建的项目还没有历史堆积时；③ 删库、密钥等低频高危安全红线（常规任务测不到，不能靠删减测试决定删留）。
  - **耗时与成本**：只做盘点 + 改写建议约 **5–10 分钟**、开销极低；若加跑最小对照实验约 **35–50 分钟**，标准公开 API 价 Sonnet 约 **$5–$10**（走代理与自定义别名实际费用不同）。
- **实施规格（获准后才在 `skill-vault/context-audit/` 新建）**：`SKILL.md`（≤ 180 行，`disable-model-invocation: true`）+ `references/ablation.md`（≤ 150 行）+ `references/sources.md`（≤ 40 行，MIT 署名 `backnotprop/pstack` 与 `@poteto`）；`tests/context_audit/` 校验 frontmatter/行数/5 条护栏（默认干跑、逐批确认、worktree/改前备份、软链禁删源、红线先机检验真再删散文）；同步根 `README`/`README.zh`/`CHANGELOG`。

## 5. `mcp-hub` 评估与规格（已暂缓，保留备查）与现有技能/hook

- **暂缓理由**：本机当前 0 个已注册 MCP、`mcp2cli bake list` 为空、仅 `mcp2cli` 1 种实现；现在建会让 ~220 B 的 `description` 常驻每会话技能列表且多一跳间接调用。等出现第二种懒加载机制或需要沉淀多条例外规则时再建。
- **备查规格**：定位为“MCP 懒加载政策与路由入口”（严禁复述 `mcp2cli` 命令），`SKILL.md` ≤ 60 行（为何懒加载 / 默认转交 `mcp2cli` / 例外边界 / 扩展位），`compatibility` 声明依赖 `mcp2cli`，`description` 英文草稿 `"Policy and router for lazy-loading MCP servers on demand instead of registering them in client settings. Use whenever a task needs an MCP server, tool discovery, or MCP setup; routes execution to mcp2cli or other configured backends."`；`tests/mcp_hub/` 含防复述断言；入仓同步 `README`/`README.zh`/`INSTALL`/`INSTALL.zh`/`CHANGELOG`。
- **现有技能与 hook**：`mcp2cli`、`writing-plans`、`executing-plans` 已核验**无需补写**；MCP `PreToolUse` hook **暂缓**，出现实际违规再补。

## 6. 实施步骤、验证与回滚（标注当前状态）

1. **【本次执行】提交方案**：新切分支提交本方案文档，不碰 `~/.claude/`。
2. **【暂缓，已由用户决定不建】** 新建并安装 `mcp-hub`。
3. **【暂不执行，待用户批准第 2 节草稿】** 备份并替换 `~/.claude/CLAUDE.md`：`cp -p ~/.claude/CLAUDE.md ~/.claude/CLAUDE.md.bak.$(date +%Y%m%d-%H%M%S)`（核对 3283 B）→ 写入第 2 节草稿（2335 B / 49 行）→ 人工对照第 3 节核对；回滚命令 `cp -p ~/.claude/CLAUDE.md.bak.<时间戳> ~/.claude/CLAUDE.md`。
4. **【暂不执行，设计保留备查】** 最小三条件消融试点（原版 3283 B / 新版 2335 B / 空文件 0 B）：须先过 3 项冒烟（① 临时 `CLAUDE_CONFIG_DIR` 下经用户代理与 `settings` 环境变量认证调模型，非 OAuth；② 已安装技能仍可见；③ `--append-system-prompt` 生效）；独立 detached worktree + 1 个真实编码任务 × 3 条件 × 3 重复 + 1 个 MCP 对抗探针 × 3 条件；异厂商盲评 0–10（换序消偏，禁含 eval/judge 词）+ 机械探针；预注册保留规则为机械/MCP 探针零回退且盲评中位分 ≥ 原版 − 0.5 且高于空文件 ≥ 1.5 分；标准公开 API 估算 Sonnet $5–$10 / 35–50 分钟（走代理与自定义别名实际不同）。

## 6a. 安装与分发方式：经 magpie 的 Library（quill 补充，2026-12-06）

用户问过“能不能用 magpie 直接安装 tdd-playbook”。quill 查到的事实：
- 本机的技能是经 magpie 的 Library 分发的：`~/.claude/skills/<名字>` 是指向 `~/.config/magpie/library/skills/<名字>` 的符号链接，库里每个技能勾选给哪些代理（目前是 agy、claude、pi、qoder）。
- **`tdd-playbook` 已经这样装好了**：库里的记录是来源 `Spoon94/skill-vault` 的 git 仓库、路径 `tdd-playbook`、提交 `57eda2a`（即 #26 的合并提交），内容与合并后的 main 逐字相同，四个代理都已勾选。不需要再做任何事。
- 以后技能在仓库里更新后，用 `magpie library skill update <名字>` 从 git 重新拉取（也可以开 `magpie library skill auto-update on`）；新增技能目前是在 magpie 应用的 Library 页面里装，命令行没有 add。
- magpie 的 Library 还能分发**共享指令**（`magpie library instructions set <文件>`，再选 `agents`），会写进每个代理的指令文件。目前这项是空的，用户的 `~/.claude/CLAUDE.md` 是一份普通文件，没有交给 magpie 管。

对方案的影响：如果草稿获批，有两条安装路径可选。**路径 A**：按第 6 节直接替换 `~/.claude/CLAUDE.md`（只影响 Claude Code，已有备份和回滚步骤）。**路径 B**：把同一份原则交给 magpie 的共享指令，一次写给 agy、claude、pi、qoder 四个代理，这更贴近“原则与技能配合使用、由 magpie 统一分发”的现状。选路径 B 之前必须先确认两件事：magpie 把共享指令写进 Claude Code 时是整体替换 `~/.claude/CLAUDE.md` 还是追加一段；其它三个代理的指令文件现在各是什么内容、会不会被覆盖。这两件事 quill 还没有验证，验证前不建议执行路径 B。

## 7. 风险、不做与剩余待拍板事项

- **不做与风险**：批准前绝不动 `~/.claude/`，不写悬空指针，不改现有技能，不装 `poteto-mode`/`setup-pstack`/`automate-me`，不自动删技能；小样本对照仅防明显回退、不宣称统计显著；需防模型误把模糊口令（如“帮我搞定”）当成 `agent-auto`（已靠“无显式信号即默认人在环”收口）。
- **剩余待用户拍板事项（按重要性排序）**：
  1. **确认第 2 节两模式英文定稿与授权信号边界，并决定何时批准备份替换 `~/.claude/CLAUDE.md`（2297 B）？** 建议：若认可两模式 wording，本轮先交方案，随后批准替换；并顺便明确 **`hao` 团队子代理或 `/goal` 长任务是否直接视为 `agent-auto` 授权信号**（建议：`/goal` 算，`hao` 子代理仅在已派任务边界内自决、门禁仍交人审）。
  2. **看完第 4 节说明后，是否批准在 `skill-vault` 独立 worktree 新建 `context-audit` 技能并提 PR？** 建议：**批准**。
  3. **替换 `CLAUDE.md` 后是否再启用第 6 节的最小消融试点？** 建议：**继续暂缓**，出现体感回退再启用。
