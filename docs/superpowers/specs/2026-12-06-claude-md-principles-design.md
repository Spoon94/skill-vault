# 三源融合（帖子 + pstack + karpathy-skills）优化全局 CLAUDE.md 设计方案（v3，2026-12-06）

> 状态：**设计推演留档（v3）**。面向审核的完整方案（含整份 `CLAUDE.md` 草稿与逐句对照）见 `docs/superpowers/plans/2026-12-06-claude-md-principles-only.md`。原始状态：v3 待用户拍板（融合 @poteto 帖子、`backnotprop/pstack` v0.15.51 与源头仓库 `multica-ai/andrej-karpathy-skills`；本轮未修改 `/Users/spoon/.claude/` 及任何其他文件，未 commit/push）。

> **补记（2026-12-06，方案 v7 定稿后）**：本文是 v3 推演留档，最终以 `docs/superpowers/plans/2026-12-06-claude-md-principles-only.md`（v7）为准。后续已定：技能定名 `rule-diet`，内容扩为 `no-prose` + `correct` + 测量验真 + `reflect` 耐久过滤（三份按需 references）；pstack 60 个技能已全量评估（quill 与 orion 独立双评后按用户三条原则合并），只新建这 1 个技能，另开 1 个 `hao` 独立 PR 吸收四份参考，不改上游同步技能；`attack-the-premise` 一行已入草稿（3102 B / 53 行）；`create-verification-skill` 与 `typescript-best-practices` 暂缓。

## A. 目标与约束

- **方法论内核**：面向 agent 的非结构化文本是持续付上下文租金且可能降质的**负债**。治理序：**① 代码/类型自明 → ② 可机检规则下沉到 lint/类型/测试/hook 后删散文 → ③ 写不成检查的判断类问题，锐化规则并配 1 个真实失败反例 → ④ 剩余文本经盲评消融证明净收益，未达阈值即删**。
- **三源定位与所有权**：用户 `~/.claude/CLAUDE.md`（3283B）前 64 行与 L84 来自 `andrej-karpathy-skills`（MIT，正文自 1 月起冻结、上游基本停更），第 5 节 MCP（1119B）为用户自加。上游停更意味着**零同步负担，用户完全拥有该文件，可按个人工作流自由裁剪与演进**。
- **核心约束**：反堆文本（不把长审计流或 `poteto-mode` 塞进全局）；坚持用户“先审方案、人合并 PR”工作方式；审计默认干跑、可回滚、严禁删软链共享技能。

## B. 形式分工、技能选型与三源取舍

### 1. 三层分工与上游技能版评估
- **全局 `~/.claude/CLAUDE.md`**：只留极短常驻行为护栏（1–3 节精简版 + 第 5 节 MCP 指针 + 第 6 节文本负债原则）。**不把 1–4 节挪进上游的按需技能 `karpathy-guidelines`**：行为护栏须在落笔第一行代码前就位，按需加载存在滞后风险（犯完错才想起加载）与宽泛 description 导致的误/漏触发；精简后仅 ~1KB，常驻性价比远高于按需。
- **不引用上游 `EXAMPLES.md`（14.8 KB）**：`encode-lessons-in-structure` 要求的是规则旁 1–2 行针对真实高频踩坑的反例，而非挂一份 14.8KB 通用 Python 教学示例集；在全局留指针要么从未打开白占字节，要么被 `Read` 后瞬间灌入 3500+ tokens，直接违背反堆文本原则。
- **按需技能 `rule-diet`**：承载盘点/三分类/转检查/盲评消融/报告 4 步低频重流程。
- **测试 / CI / Hook**：可机检规则沉到单元测试、lint 或可选 `PreToolUse` hook，再删重复散文。

### 2. 审计技能路线（复用 vs 适配 vs 自建）
| 维度 | 直接装 pstack `no-prose` | 适配进 `skill-vault` 为 `rule-diet`（推荐） | 纯自建 |
|---|---|---|---|
| 依赖与适配 | 重依赖 `poteto-mode`/`eval.md`/`arena` 与 Cursor 映射；缺干跑与软链护栏 | **零外部依赖**，原生 Claude Code/通用写法，补齐 5 条安全护栏 | 零依赖，但漏吸收 `eval.md` 盲评防偏细节 |
| 许可与维护 | MIT，受上游滚动更新影响 | MIT 实名署名 `backnotprop/pstack` 于 `sources.md`，随 `skill-vault` 自管 | 同左 |

### 3. 三源哲学冲突裁定与 pstack 其余组件取舍
- **冲突 ①（Karpathy 第 1 节“不清楚就停下问” vs pstack `never-block-on-the-human`“可逆直接做”）**：按阶段划界——**需求与设计阶段**守 Karpathy（歧义与方案取舍先停下确认）；**方案已定或显式授权后的执行阶段**采纳 pstack 克制内核（可逆步骤直接做完汇报，不可逆动作与新设计歧义仍暂停）。**该句放进第 1 节末尾**，不放第 6 节，保证文题一致。
- **冲突 ②（Karpathy 第 4 节“多步先列计划” vs pstack“不相信规划”）**：坚持用户“先审方案”工作方式，拒绝 pstack 反规划主张；但 Karpathy 第 4 节的 3 个入门示例与计划模板和现代模型默认行为及 `tdd-playbook`/`writing-plans` 重叠，**列为试点消融第一候选**验证删留。
- **pstack 24 条 `principle-*`**：8 条高增量可作参考或按需单装 2–3 条（`encode-lessons-in-structure`、`attack-the-premise`、`explain-the-number`、`model-the-domain`、`boundary-discipline`、`type-system-discipline`、`make-operations-idempotent`、`separate-before-serializing-shared-state`）；11 条与 `CLAUDE.md`/`tdd-playbook`/`superpowers`/`hao` 重叠不装；5 条冲突不装（`outcome-oriented-execution`、`migrate-callers-then-delete-legacy-apis`、`redesign-from-first-principles`、`exhaust-the-design-space`、`build-the-lever`）。
- **`poteto-mode` / `automate-me`**：均不用（前者反规划且全生态撞车；后者默认路由回 `pstack` 且多叠一份 `-mode` 违背反堆文本）。
- **安装与 `~/.claude/rules/` 核实**：`npx skills add backnotprop/pstack` 仅交互安装选中技能到 `.claude/skills/`（`-g` 为 `~/.claude/skills/`），**不动 `CLAUDE.md`**；但 `setup-pstack` 会写无 `paths:` 的 `~/.claude/rules/pstack-models.md`——已查官方 `code.claude.com` 证实，无 `paths:` frontmatter 的规则每会话自动加载，故也不用 `setup-pstack`。

## C. `~/.claude/CLAUDE.md` 拟改动逐字稿

### 1. 新增第 6 节（纯讲文本治理，英文 7 行）
```markdown
## 6. Treat Agent-Facing Text as Liability

**Prefer code, types, lints, and tests over prose.**

- Don't add rules to `CLAUDE.md`, `AGENTS.md`, or skills that restate code, types, or model defaults.
- When a rule can be mechanically checked (linter, type check, test, hook), enforce it there and delete the prose.
- On recurring mistakes, add a check first; if it truly requires judgment, sharpen the rule with one concrete failure example instead of piling on prose.
- Keep only irreducible judgment calls — concise, and worth their context window.
```

### 2. 第 1 节 `Think Before Coding` 拟追加 1 行（化解与无人模式/pstack 的冲突）
```markdown
- Once direction or a plan is settled (or autonomy is explicitly granted), proceed on reversible execution steps and report results; still pause before irreversible actions or unresolved design ambiguity.
```

### 3. 可选同步精简项（不与上面捆绑，须用户单独拍板）
1. 删 L84 结尾口号（上游原文，无执行约束）；
2. 将第 5 节 MCP（用户自加，**1119B 占全文 34%**）压成 3–4 行硬禁令 + 调 `mcp2cli` 技能指针；
3. 合并第 1 节（L12/L15）与第 3 节（L37/L41）的重复句；第 4 节交试点消融决定删留。

## D. 按需技能 `rule-diet` 轮廓与安全护栏

- **形态**：`rule-diet`（`disable-model-invocation: true`；`SKILL.md` + `references/ablation.md` + `references/sources.md`），仅在用户显式请求审计/精简规则或跑消融时触发。
- **四步流程**：① 盘点字节与逐条三分类；② 先转 lint/测试/hook 验真再拟删散文（单文件且只剩简短运维/策略护栏时止步，不强跑消融）；③ 对存疑判断项跑盲评消融与 transcript 实读审计；④ 出记分卡，确认后执行。
- **5 条护栏**：默认干跑；删改前逐批确认；仓库用独立 worktree、全局 `~/.claude/` 改前强制时间戳备份；软链/共享目录标 `[shared/symlink]` 禁沿链删源；安全/运维红线在真正执行检查上线验过前不得删除。

## E. 单机消融实验做法（经 `claude --help` 实测 + 吸收 `eval.md`）

- **隔离**：本机 `claude` 支持 `-p`、`--model`、`--effort`、`--no-session-persistence`、`--output-format stream-json`、`--max-budget-usd`、`--append-system-prompt`、`--disable-slash-commands`、`--strict-mcp-config`、`--safe-mode`、`--setting-sources`。避坑：`--bare` 跳过 OAuth，订阅用户改用 `--safe-mode`（先 10 秒冒烟确认是否透传 `--append-system-prompt`，否则改 `--setting-sources "" --disable-slash-commands --strict-mcp-config --append-system-prompt`）；多条件技能对照用独立 detached worktree + 临时 `CLAUDE_CONFIG_DIR`（仅复用凭据）。
- **盲评与保留规则**：候选路径/prompt 禁含 `eval`/`judge`/`rubric`/`benchmark`/`candidate` 词且不问用了哪条规则；配 1–2 真实任务 + 1 负控制任务 + 隐藏探针；`stream-json` 审真实打开记录并按 intention-to-treat 统计；异厂商裁判单标尺 0–10 盲评 + A/B 换序消位置偏置。预注册阈值：长文本组须探针无回退且盲评中位分高 ≥ 2 分才保留；安全红线改用专项对抗探针。
- **成本**：最小试点（1 任务 × 2 条件 × 3 重复，设 `--max-budget-usd 1.0`）约 **$2–$5、20–30 分钟**；完整 3 条件（2 任务 × 3 条件 × 3 重复 + 负控制）约 **$8–$20、60–90 分钟**（Opus 约 2–3×）。

## F. 现有 `~/.claude/CLAUDE.md`（84 行 / 3283B）盘点

| 节（行号 / 占比） | 来源 | 分类判断 | 建议 |
|---|---|---|---|
| 导语（L1–5 / ~6%） | 上游原文（karpathy-skills） | 不可归约判断 | 设谨慎基调，精炼，**常驻保留** |
| 1. Think Before Coding（L7–15 / ~12%） | 上游原文（karpathy-skills） | 不可归约判断（含重复） | **常驻保留**；建议补 C.2 一行化解执行期张力并去重 L12/L15 |
| 2. Simplicity First（L17–27 / ~14%） | 上游原文（karpathy-skills） | 不可归约判断（微冗余） | 前沿模型仍易过度工程，**常驻保留**，可略压 L25/L27 |
| 3. Surgical Changes（L29–43 / ~18%） | 上游原文（karpathy-skills） | 混合（判断 + 可机检） | “只改任务行”极有价值，**常驻保留**；unused import 交 linter，去重 L37/L41 |
| 4. Goal-Driven Execution（L45–61 / ~17%） | 上游原文（karpathy-skills） | 偏模型默认 / 技能重叠 | 3 个入门示例与 `tdd-playbook`/`writing-plans` 重叠，**首选进试点消融验证删留** |
| 5. MCP via mcp2cli（L65–80 / **1119B, 34%**） | **用户自加** | 私有硬偏好 + 复述技能 | 禁手动配 MCP 必留（可选配 hook）；12 行步骤重复 `mcp2cli/SKILL.md`，**最优先压成 3–4 行指针** |
| 结尾总结（L84 / ~5%） | 上游原文（karpathy-skills） | 复述 / 口号 | 无执行约束，**建议删除** |

## G. 风险、方法局限与不做

- **局限**：小样本噪声大易误删；低频高危红线常规任务不触发须用专项探针；单仓库结论难外推全局；静态检查无法替代语义克制。
- **不做**：不改 `~/.claude/` 任何文件；不挪 1–4 节进按需技能；不引用 `EXAMPLES.md`；不装 `poteto-mode`/`setup-pstack`/`automate-me`；不自动删技能。

## H. 待用户拍板事项（按重要性排序）

1. **全局 `CLAUDE.md` 改动**：是否认可 C.1（7 行第 6 节）与 C.2（第 1 节末尾补 1 行化解执行期张力）；同时批不批 C.3 精简项（把用户自加占 34% 的第 5 节压成指针、删 L84、去重第 1/3 节）？
2. **审计技能路线**：同意将 `no-prose` + `encode-lessons-in-structure` + `eval.md` 适配进 `skill-vault` 为自包含 `rule-diet`（MIT 署名、带 5 条安全护栏），还是直接装上游 `no-prose`？
3. **试点消融与 principle 精选**：是否先跑最小试点消融（$2–$5，重点验证上游第 4 节是否删留及精简前后对比）；pstack 8 条高增量 principle 先不装还是单装 2–3 条？
4. **（可选）MCP 禁令增强**：第 5 节是否同步加轻量 `PreToolUse` hook 机械拦截直接写 MCP client 配置？
