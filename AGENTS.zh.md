# AGENTS.md

本仓库是一个 **Agent Skills 集合库**（`skill-vault`）。每个技能是一个自包含目录，任何人拿到仓库即可安装、修改、测试。本文件说明仓库结构与开发规则，供人和 AI 编码代理共同遵守。

## 仓库结构

- **顶层目录 = 一个技能**：`<skill>/SKILL.md`（必需，含 frontmatter）+ 该技能用的脚本、模板、参考文档（`references/`）。
- **按来源/主题再分组的目录**：`anthropics/skills/<skill>/`，以及 `diagram/`、`obsidian/`、`superpowers/` 下每个子目录也是一个技能，同样含 `SKILL.md`（`anthropics/template/` 是脚手架，不是技能）。
- **文档**：`README.md`（英文默认）与 `README.zh.md` 是仓库索引；`INSTALL.md` / `INSTALL.zh.md` 是安装指南。`docs/superpowers/{specs,plans}/` 放设计与实施计划。
- **测试**：`tests/<skill>/`（如 `tests/hao/`、`tests/hao_team/`）。
- **`agents/`**：维护中的全局指令文件，`CLAUDE.md` 与 `AGENTS.md`（内容相同，仅标题不同）。这个目录不是技能。
- **`hao/`、`herdr/`**：与 herdr 终端复用器相关的技能，有额外硬约束（见下）。

## 技能的结构约定

- 每个技能目录必须含 `SKILL.md`，其 frontmatter 至少有 `name`（与目录名一致，kebab-case）、`description`（合法 YAML 字符串：含 `: `、引号、反引号等特殊字符时用引号或块标量）、`compatibility`（存在前置依赖时必填，例如 OS、CLI 或环境变量，如 `HERDR_ENV=1`）。
- 技能要自包含：运行所需的一切都在目录内，不依赖仓库外的文件。
- 技能文档按技能自身语言书写（`hao/`、`hao-team/` 为中文，`herdr/` 为英文）；命令、flag、字段名保持原文。命令行示例必须真实可用。

## 添加一个技能

1. 建目录并写 `SKILL.md`（frontmatter 合法）与所需资源。
2. 在根 `README.md` 与 `README.zh.md` 的对应分类表各加一行，**保持两处计数一致**。
3. 在 `tests/<skill>/` 补测试（至少覆盖 frontmatter 合法性与关键行为）。
4. 按下方流程提交。

## 修改一个技能

- **文档要与实现一致**：改行为必须同步改 `SKILL.md`、`README.md`、`references/`；命令面变化要更新命令表与示例。
- **根级文档也要同步**：修改一个技能时，同时更新根 `README.md` / `README.zh.md`（技能索引）、`INSTALL.md` / `INSTALL.zh.md`（前置条件变化时）、`CHANGELOG.md`（记录变更）。一个技能的改动，只有根索引、安装说明和变更日志都反映了才算完成。
- **角色名、编队名、agent 名、位置名只用小写字母，不含连字符**（`-` 是 hao label 协议 `hao-<name>-<role>` 的分隔符）。
- 有守卫测试的技能（如 `tests/hao/test_doc_commands.py`、`test_phase_d9.py`）必须通过，不得靠放宽断言取得通过。

## 测试

- 优先只用 Python 标准库，不引入第三方依赖。
- 跑单个技能的测试：`cd tests/<skill> && python3 -m unittest discover -s . -p 'test_*.py'`。
- hao 还要跑**离线模式**（PATH 里没有 herdr）：`PATH=/usr/bin:/bin "$(which python3)" -m unittest discover -s . -p 'test_*.py'`。
- 需要真机的功能（herdr 相关、跨机）只能在桩里验证时，文档里必须如实写明“仅桩验证”。

## 硬约束（不要违反）

- **不污染主检出**：新工作在独立 worktree + 分支进行，不直接在主检出改。
- **不引入流水线命令、不记录 agent 使用的模型、不做摘要长度分档**（沿用 hao 的既定边界）。
- **运行时零残留**：任务记录、结果文件、锁在取走后删除；不新增常驻进程、不写用户主目录或 XDG 状态目录（除非技能本身需要）。
- **远程资源先经人确认**：不在用户远程机器上自动创建/安装资源；SSH 认证由人完成，agent 不代跑 `herdr machine add` / `reconnect` / `server stop`。
- **文档不虚构能力**：没验证过的路径（跨机、远程）如实标注。

## 提交流程

1. `git worktree add ../.worktrees/<repo>-<topic> -b <type>/<topic> origin/main`，所有改动在该 worktree 进行。
2. 提交用 **conventional commit**（`feat:` / `fix:` / `docs:` / `test:` / `perf:` / `chore:`）。
3. `git push -u origin <branch>`，用 `gh pr create --base main` 开 PR；方案类改动先开 **Draft PR** 供人审。
4. **PR 由人合并**，不自行合并、不 push 到 main。
5. 设计与计划文档放 `docs/superpowers/{specs,plans}/`，执行记录写进对应计划文件。

## 给 AI 代理的补充

- 先读目标技能的 `SKILL.md` 与其 `references/` 再动手；改 hao 时先读 `hao/references/workflow.md`。
- 组队协作时，角色与编队定义属于 `hao/`，本文件只约定仓库级规则。
- 不确定的事实（测试数、命令行为、目录结构）先核实再写，不要凭印象。
