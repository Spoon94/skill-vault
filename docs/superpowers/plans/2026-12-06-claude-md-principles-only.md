# 全局 `~/.claude/CLAUDE.md` “只留原则”改造完整方案（v3，2026-12-06）

## 0. 当前状态与用户决定

- **本次动作**：仅在新切分支提交本方案文档，**不改动 `/Users/spoon/.claude/CLAUDE.md` 及 `~/.claude/` 下任何文件**。
- **用户已定事项**：
  1. **`mcp-hub`**：**暂缓不建**（第 5 节的评估与设计规格保留备查，待未来出现第二种懒加载机制或需要沉淀多条例外规则时再议）。
  2. **`~/.claude/CLAUDE.md` 草稿**：状态为 **“待批准，未应用”**（第 2 节保留完整逐字草稿，批准后才执行备份替换）。
  3. **消融试点**：**暂不跑**（第 6 节的隔离、冒烟与判定规则保留备查）。
  4. **`context-audit` 技能**：**尚未获准实施**（本版第 4 节已用直白语言写清其作用，待用户确认后再决定是否开发）。

**来源（三个）**：① X 帖子 <https://x.com/poteto/status/2128595523787431957>（@poteto，审计面向代理的文本并用消融证明其价值）；② `backnotprop/pstack` <https://github.com/backnotprop/pstack>（帖子作者的技能包，MIT，v0.15.51）；③ 用户 `CLAUDE.md` 的源头 `multica-ai/andrej-karpathy-skills` <https://github.com/multica-ai/andrej-karpathy-skills>（MIT）。三个来源的原文和克隆件只留在 quill 本机的 `~/Code/agent-context-audit/source/`，不随仓库分发。设计推演过程见 `docs/superpowers/specs/2026-12-06-claude-md-principles-design.md`。

## 1. 用户原则与分层规则

> **核心原则（用户定调）**：“`CLAUDE.md` 是原则和思想，具体的实现细节可以沉淀到 skill 中，因此 `CLAUDE.md` 是需要和 `skill-vault` 中的 skill 配合使用的。”

三层分工：① **常驻原则层（`~/.claude/CLAUDE.md`）**仅留落笔写第一行代码前须生效的行为护栏、硬政策与文本负债元原则，不写步骤、命令或模板；② **按需执行层（`skill-vault` 技能）**承接多步流程、命令清单、模板与反例；③ **机检层（代码/类型/lint/测试/hook）**接管可机检规则并删散文。

**指针硬约束**：`CLAUDE.md` 里的指针只能指向本机 `~/.claude/skills` **已安装**的技能（已核实：`mcp2cli`、`writing-plans`、`brainstorming`、`executing-plans`、`hao`、`hao-team`、`tdd-playbook` 已装——`tdd-playbook` 已随 #26 合并并由用户同步到本机；`mcp-hub` 已暂缓，不得写入指针）。且只写两类指针：① 覆盖模型默认做法的硬政策路由（第 5 节 `mcp2cli`）；② 移出 `CLAUDE.md` 的多步计划承接位（第 4 节 `writing-plans`/`executing-plans`）。

## 2. 新版 `~/.claude/CLAUDE.md` 整份逐字草稿（待批准，未应用）

> 体积核算：更正 v1 为 1995 B；本草稿为 **2140 字节**（含末尾换行；不含末尾换行 2139 B；47 行，较原版 3283 B / 84 行减 **34.8%**）。超 2 KB 的 140 B 全部来自三处不可删净增：第 6 节（363 B）、第 1 节执行权界句（134 B）与第 4 节失败测试原则（137 B）；原内容精简本身约 1640 B，贴近 1.6 KB 目标。

```markdown
# CLAUDE.md

Behavioral principles for coding. Merge with project rules; prefer caution over speed, using judgment on trivial tasks.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

- State assumptions explicitly; if unclear, stop, name what's confusing, and ask.
- Present multiple interpretations instead of picking silently; push back when a simpler approach exists.
- Once direction is settled or autonomy granted, execute reversible steps and report; pause on irreversible actions or design ambiguity.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No unrequested features, flexibility, or configurability.
- No single-use abstractions or error handling for impossible scenarios.
- If 200 lines could be 50, rewrite it.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

- Don't "improve" adjacent code, comments, or formatting, or refactor unbroken code.
- Match existing style; every changed line must trace to the request.
- Remove imports/variables/functions YOUR changes made unused; mention pre-existing dead code, don't delete it.

## 4. Goal-Driven Execution

**Define verifiable success criteria. Loop until verified.**

- Turn tasks into concrete, checkable goals, not vague targets.
- Prefer a failing test as the criterion: write it first for new behavior and bug fixes; for refactors, confirm tests pass before and after.
- State a brief step-and-verify plan for multi-step work (`writing-plans` / `executing-plans` when non-trivial).

## 5. MCP Lazy Loading

**Lazy-load MCP servers on demand; never register MCPs in client configs or install MCP packages directly.** Use the `mcp2cli` skill to check, bake, and explore commands first.

## 6. Agent-Facing Text as Liability

**Prefer code, types, lints, and tests over prose.**

- Don't restate code, types, or model defaults in agent docs or skills.
- Move checkable rules into lints, types, tests, or hooks, then delete the prose.
- On recurring mistakes, add a check first; for judgment calls, keep one concise rule plus one concrete failure example.
```

> 备查：若未来决定启用 `mcp-hub` 并完成安装，仅把第 5 节第二句换为 ``Follow the `mcp-hub` skill for MCP routing and backend selection.``（整份 2138 B）。

## 3. 逐节逐句对照表（原 84 行完整去向）

| 原文位置与内容 | 处理方式 | 新位置 / 承接方 |
|---|---|---|
| L1–5 标题、导语、Tradeoff | 改写压缩 | 新版 L1–3，保留全部要点 |
| L7–10 第 1 节标题与核心句 | 保留 | 新版第 1 节标题与粗体句（逐字） |
| L11 `Before implementing:` | 删除 | 去小标题，使末尾执行期条款通顺 |
| L12+L15 / L13+L14 | 改写去重 | 第 1 节第 1、2 条 |
| （新增）执行期可逆/不可逆权界 | 新增 | 第 1 节第 3 条，化解与无人模式的张力 |
| L17–19、L25 / L21+L23、L22+L24 / L27 | 保留/合并/去重 | 第 2 节核心句与 3 条；删 L27 重复自问句 |
| L29–31、L40 / L33,39 / L34+35、36+43、37+41 | 保留/删标题/去重 | 第 3 节拍平为 3 条，合并 L37 与 L41 重复的死代码规则 |
| L45–47、L61 第 4 节核心与验收对比 | 保留微调/压缩 | 第 4 节粗体句与第 1 条 |
| L49–52 三个测试先行/回归示例 | 原则保留 + 细节移出 | 浓缩为第 4 节第 2 条原则；详细的测试先行流程由已安装的 `tdd-playbook` 承接（靠它自己的触发描述生效，不在 `CLAUDE.md` 里加指针），多步计划由 `writing-plans`/`executing-plans` 承接 |
| L54–59 多步计划模板 | 移出 | 移由已安装 `writing-plans`/`executing-plans` 承接，第 4 节留原则与指针 |
| L63、L82 分隔线；L84 结尾口号 | 删除 | 无执行约束 |
| L65–67、L75–77 MCP 硬政策与禁令 | 改写原则化 | 第 5 节加粗句（升格为“按需懒加载”原则） |
| L69–73、L78、L80 `mcp2cli` 操作步骤 | 移到技能 | 已实读 `mcp2cli/SKILL.md`（18.2 KB）核实全覆盖 |
| （新增）第 6 节 文本负债治理序 | 新增 | 新版第 6 节（3 条操作序） |

## 4. `context-audit` 技能是干什么的

- **一句话定义与解决的问题**：`context-audit` 是一个**专门给 AI 规则文件和技能库做“体检和瘦身”的按需技能**。当你的技能装到五六十个、全局 `CLAUDE.md` 和各仓库 `AGENTS.md` 越写越长时，没人说得清哪些句子真有用、哪些只是重复废话在白占上下文窗口；它就是用来定期清理这些文字负担的。
- **何时用到、怎么触发（绝不自动触发）**：只有你主动点名时才会运行（设为禁止模型自动调用，平时写代码完全不会跑出来打扰）。典型触发原话：“审计一下我的 `CLAUDE.md`”、“看看哪些技能或规则白占上下文”、“给 `AGENTS.md` 跑一次删减对照测试”。
- **具体做哪四步（以审计原 `~/.claude/CLAUDE.md` 第 5 节为例）**：
  1. **摸底盘点并分三类**：量出每个规则文件的大小，把每条规矩分成三类——“代码/工具能自动检查的”、“模型本来就会或别处已写过的”、“必须留给人定的判断原则”。*例子*：量出原第 5 节占 1119 字节（全文 34%），分出“MCP 必须走 `mcp2cli`、禁手动改配置”是硬规矩，而“先查 `bake list`、用 `--list`/`--help`”只是把 `mcp2cli` 技能里的步骤抄了一遍。
  2. **能转自动检查的先转**：把能交给代码检查工具、测试或拦截脚本的规则先做成真正的检查并跑通，再把重复文字划入“可删”清单（*例子*：若要强拦截修改 `.mcp.json`，先配好检查再删冗长警告）。
  3. **拿不准的做对照测试（可选）**：对说不清删掉会不会变差的判断类文字，在隔离环境里用“留着这段字”和“删掉这段字”各跑同一批真实任务，遮住来源请第三方打分，并核对运行记录看模型有没有真打开过这些文件。（如果像第 5 节这样一眼就能分清哪些是复述，就跳过这一步，不花钱。）
  4. **输出对比报告等你拍板**：汇总体检结果与逐条改写建议（*例子*：列出原第 5 节 1119 字节 vs 压缩后约 200 字节的原文对比，并说明删掉的步骤已由 `mcp2cli` 技能承接）。
- **输出长什么样**：一份体检报告，列明每个文件的字节数、逐条分类、建议换成哪种自动检查、建议删改的原文对照、以及从未被模型打开过的僵尸文件；**默认只出报告，不改任何文件**。
- **它不做什么**：不自动删文件、不改你的业务代码、不是日常写代码时常开的工具。
- **与 `CLAUDE.md` 第 6 节的关系**：第 6 节是常驻的**原则**（提醒平时别乱堆文字、能自动检查就别写散文）；`context-audit` 是把原则里“把旧规矩换成自动检查、拿实验证明文字值不值”这两步做成**可复用的操作流程**，所以放在技能里，不塞进 `CLAUDE.md`。
- **值不值得用，以及耗时与成本**：
  - **值得用**：① `CLAUDE.md` / `AGENTS.md` 越写越长，感觉模型开始忽略旧规矩时；② 装了几十个技能想做季度大扫除、清掉重复或从没用过的说明时；③ 想大改一份核心规范，又怕删坏效果、需要对照实测托底时。
  - **不值得用**：① 只有几十行、一眼看得清的小文件（自己 2 分钟改完更快）；② 刚新建的项目还没有历史堆积时；③ 涉及删库、密钥等低频高危安全红线（常规任务测不到，不能靠删减测试决定删留）。
  - **耗时与成本**：只做盘点 + 改写建议（不做对照实验）约 **5–10 分钟**，开销极低；若加跑最小对照实验，约 **35–50 分钟**，按标准公开 API 价 Sonnet 约 **$5–$10**（走代理与自定义别名实际费用不同）。
- **实施规格（获准后才在 `skill-vault/context-audit/` 新建）**：`SKILL.md`（≤ 180 行，`disable-model-invocation: true`）+ `references/ablation.md`（≤ 150 行）+ `references/sources.md`（≤ 40 行，MIT 署名 `backnotprop/pstack` 与 `@poteto`）；`tests/context_audit/` 校验 frontmatter/行数/5 条护栏（默认干跑、逐批确认、worktree/改前备份、软链禁删源、红线先机检验真再删散文）；同步根 `README`/`README.zh`/`CHANGELOG`。

## 5. `mcp-hub` 评估与规格（已暂缓，保留备查）与现有技能/hook

- **暂缓理由**：本机当前 0 个已注册 MCP、`mcp2cli bake list` 为空、仅 `mcp2cli` 1 种实现；现在建 `mcp-hub` 会让 ~220 B 的 `description` 在每个会话常驻技能列表且多一跳间接调用，得不偿失。等出现第二种懒加载机制或需要沉淀多条例外规则时再建。
- **备查规格**：定位为“MCP 懒加载政策与路由入口”（严禁复述 `mcp2cli` 命令），`SKILL.md` ≤ 60 行（为何懒加载 / 默认转交 `mcp2cli` / 例外边界 / 扩展位），`compatibility` 声明依赖 `mcp2cli`，`description` 英文草稿 `"Policy and router for lazy-loading MCP servers on demand instead of registering them in client settings. Use whenever a task needs an MCP server, tool discovery, or MCP setup; routes execution to mcp2cli or other configured backends."`；`tests/mcp_hub/` 含防复述断言；入仓同步 `README`/`README.zh`/`INSTALL`/`INSTALL.zh`/`CHANGELOG`。
- **现有技能与 hook**：`mcp2cli`、`writing-plans`、`executing-plans` 已核验**无需补写**；MCP `PreToolUse` hook **暂缓**，出现实际违规再补。

## 6. 实施步骤、验证与回滚（标注当前状态）

1. **【本次执行】提交方案**：新切分支提交本方案文档，不碰 `~/.claude/`。
2. **【暂缓，已由用户决定不建】** 新建并安装 `mcp-hub`。
3. **【暂不执行，待用户批准第 2 节草稿】** 备份并替换 `~/.claude/CLAUDE.md`：`cp -p ~/.claude/CLAUDE.md ~/.claude/CLAUDE.md.bak.$(date +%Y%m%d-%H%M%S)`（核对 3283 B）→ 写入第 2 节草稿（2140 B / 47 行）→ 人工对照第 3 节核对；回滚命令 `cp -p ~/.claude/CLAUDE.md.bak.<时间戳> ~/.claude/CLAUDE.md`。
4. **【暂不执行，设计保留备查】** 最小三条件消融试点（原版 3283 B / 新版 2140 B / 空文件 0 B）：须先过 3 项冒烟（① 临时 `CLAUDE_CONFIG_DIR` 下能经用户代理与 `settings` 环境变量认证调模型，非 OAuth；② 已安装技能仍可见；③ `--append-system-prompt` 生效）；独立 detached worktree + 1 个真实编码任务 × 3 条件 × 3 重复 + 1 个 MCP 对抗探针 × 3 条件；异厂商盲评 0–10（换序消偏，禁含 eval/judge 词）+ 机械探针；预注册保留规则为机械/MCP 探针零回退且盲评中位分 ≥ 原版 − 0.5 且高于空文件 ≥ 1.5 分；标准公开 API 估算 Sonnet $5–$10 / 35–50 分钟（用户走代理与自定义别名实际不同）。

## 6a. 安装与分发方式：经 magpie 的 Library（quill 补充，2026-12-06）

用户问过“能不能用 magpie 直接安装 tdd-playbook”。quill 查到的事实：
- 本机的技能是经 magpie 的 Library 分发的：`~/.claude/skills/<名字>` 是指向 `~/.config/magpie/library/skills/<名字>` 的符号链接，库里每个技能勾选给哪些代理（目前是 agy、claude、pi、qoder）。
- **`tdd-playbook` 已经这样装好了**：库里的记录是来源 `Spoon94/skill-vault` 的 git 仓库、路径 `tdd-playbook`、提交 `57eda2a`（即 #26 的合并提交），内容与合并后的 main 逐字相同，四个代理都已勾选。不需要再做任何事。
- 以后技能在仓库里更新后，用 `magpie library skill update <名字>` 从 git 重新拉取（也可以开 `magpie library skill auto-update on`）；新增技能目前是在 magpie 应用的 Library 页面里装，命令行没有 add。
- magpie 的 Library 还能分发**共享指令**（`magpie library instructions set <文件>`，再选 `agents`），会写进每个代理的指令文件。目前这项是空的，用户的 `~/.claude/CLAUDE.md` 是一份普通文件，没有交给 magpie 管。

对方案的影响：如果草稿获批，有两条安装路径可选。**路径 A**：按第 6 节直接替换 `~/.claude/CLAUDE.md`（只影响 Claude Code，已有备份和回滚步骤）。**路径 B**：把同一份原则交给 magpie 的共享指令，一次写给 agy、claude、pi、qoder 四个代理，这更贴近“原则与技能配合使用、由 magpie 统一分发”的现状。选路径 B 之前必须先确认两件事：magpie 把共享指令写进 Claude Code 时是整体替换 `~/.claude/CLAUDE.md` 还是追加一段；其它三个代理的指令文件现在各是什么内容、会不会被覆盖。这两件事 quill 还没有验证，验证前不建议执行路径 B。

## 7. 风险、不做与剩余待拍板事项

- **不做与风险**：批准前绝不动 `~/.claude/`，不写悬空指针，不改现有技能，不装 `poteto-mode`/`setup-pstack`/`automate-me`，不自动删技能；小样本对照仅防明显回退、不宣称统计显著。
- **剩余待用户拍板事项（按重要性排序）**：
  1. **是否批准第 2 节 `CLAUDE.md` 逐字草稿（2140 B）并在后续执行备份替换？** 建议：**批准**（本轮先按你的要求不动文件、只交方案，你复核完草稿后即可一键备份替换）。
  2. **看完第 4 节说明后，是否批准在 `skill-vault` 独立 worktree 新建 `context-audit` 技能并提 PR？** 建议：**批准**（按需触发零平时干扰，把第 6 节原则的审计步骤落到实处）。
  3. **以后替换 `CLAUDE.md` 后，是否需要再启用第 6 节的最小消融试点？** 建议：**继续暂缓**，若替换后日常使用感觉第 4/5 节有回退再启用。
