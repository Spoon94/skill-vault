# Changelog

`hao` 技能按**合并日期 + PR 编号**倒序记录，不使用语义化版本号；日期与 PR 可直接对照 `git log` 和 GitHub PR 追溯。

## 2026-12-14 · #<PR> 等待滚屏与台账缺失死等修复（待合并）

- `_ReadGate` 改为按 `(state_change_seq, pane.revision)` 门控：稳态 idle 每轮仅 1 次 `pane get`、0 次 `pane read`；`note_read` 移到读屏之后并吸收 `--lines 200` 翻页造成的 revision 递增，同 `seq` 重扫受 `(2, 8, 30)` 秒退避与次数封顶约束。
- settle 读屏改为 `visible` 优先；同一 `seq` 最多 1 次 `recent-unwrapped --lines 200` 深扫，覆盖 sentinel/lifecycle/file 三种模式与命中确认；完成时 `tail` 不足再补 1 次深读。
- 台账健康但记录自始缺失：同 pane 有更新 `running` 立即 exit 10；否则 `idle`/`done` 完成首轮扫描后满 10 秒仍无证据 exit 3；台账不可读或目录不可访问仍按 r9#2 降级。新增 8 条离线测试，同步 `protocol.md`。

## 2026-12-12 · #35 全局盘点提醒与移除真终态（待合并）

- `hao doctor` 增加纯本地 `herdr machine list --json` 检查：存在 `enabled: true` 的远端 profile 时，输出 `remote_machines` 字段与一行提醒，指向 `hao list --all-machines --project <name> --status --json`；无远端、列表失败或格式不对时输出与旧版逐字节一致，`ok` 与退出码不变。
- `workflow.md` 补全机盘点四节点、`unreachable` 停手、新建前查重复用，并写明 `stop` + `clear` 不是移除。
- `remote.md` 补跨机查重与远端单成员真清理要点；远端移除仅桩验证，首次真机须人盯。

## 2026-12-11 · #34 hao list/status 补 tab 字段（待合并）

- `hao list` / `hao status` 的 JSON 在 pane 有 `tab_id` 时透出 `tab_id`；`--tab` 按 tab 过滤，`--tab` / `--tabs` 补 `tab_label`，查询失败降级为 `null`。
- 不传新 flag 或旧 stub 无 `tab_id` 时，输出与旧版逐字节一致，且不增加 herdr 调用；`--tab` 与 `--all-machines` 互斥，冲突 exit 2。
- 更新 `protocol.md` schema 与 `workflow.md` 的上下文交接约定；新增 7 条离线测试。

## 2026-12-06 · #31 hao 对外动作口径补充草稿 PR 与工单通知（待合并）

- 自主模式下开的 PR 一律是草稿；会通知到人的工单更新按不可逆动作处理，与全局指令的修订同步。

## 2026-12-06 · #30 hao 吸收四份工程参考与 B1 对外口径（待合并）

- 新增 `references/evidence-review.md`、`decision-log.md`、`handoff-brief.md`、`architect-principles.md` 四份按需参考，分别挂 G3、自主模式、G4 与架构师角色。
- G3 终审按证明阶梯核对关键安全事实。G4 汇报与续跑交接，改用待拍板简报/恢复胶囊格式。架构师角色增加设计原则指针。
- 对外动作口径与 B1 同步：人在环模式下，对外动作交人审核。自主模式下，可直接执行可逆对外动作。不可逆动作一律暂停。仓库“不推 main、人合并 PR”的硬约束不变。

## 2026-12-05 · #20 跨机 `say` 与文档同步

- `say` 新增 `--machine`：经统一预检 `herdr machine status`，未知 machine exit 7，herdr 不可达 exit 8；带 `--machine` 省略 target 返回 exit 2，防止回退本地 `HERDR_PANE_ID` 误发到远端同名 pane。
- 同步 hao 与根级文档，修复 `test_phase_r13r14` 的偶发超时（测试自身把 herdr 调用超时压得过短）。
- 本机没有远程 machine profile，跨机路径只用桩验证，未做端到端真机验证。

## 2026-12-05 · #19 编队名与位置名禁连字符

- 编队名、位置名同样要求不含连字符（`^[a-z]{4,20}$`）；`references/roles.md` 的编队数据表里写了带连字符的键，hao 启动时直接报错，不再静默忽略。

## 2026-12-02 · #18 读取闸门、角色名与残留进程

- 读取闸门：对端 working 或界面仍在变化时不读屏，消除等待时的来回滚动。
- `Breaking:` 12 个角色名去掉连字符，新名如 `prodmanager`、`techlead`、`testengineer`；旧 label 的连字符角色段不再识别为已知角色（tier 为 null）。
- `status` 显示 pane 上的残留进程与等待方；`stop --waits` / `--orphans` 可结束遗留等待与 shell 命令。

## 2026-12-01 · #17 编队协作

- 新增 `hao formation`：默认编队、G0–G4 门禁与交接格式。
- 一个 pane 同时只有一个在途任务；新派发取代旧任务，被顶替的等待方得到显式提示。
- 引入文档命令守卫（`test_doc_commands.py`）：检查 `hao/README.md`、`SKILL.md`、`references/workflow.md` 里的 hao 命令均可被 `build_parser()` 解析。

## 2026-11-27 · #14 hao/README.md 重写与命令面补齐

- `hao/README.md` 重写并补齐命令面与使用说明。

## 2026-11-27 · #13 哨兵连字符容忍

- 哨兵匹配容忍 token 两段之间插入一个连字符（仅当两侧各 8 位且拼接后与已知令牌一致）。

## 2026-11-27 · #12 等待内核拆分

- 等待内核拆分为 `scripts/waiting.py`，加载时合并进 `hao` 命名空间，保持单测的 patch 与离线守卫不变。

## 2026-11-27 · #11 读屏降频与滚动收敛

- `wait` 的 fast path 按 agent 状态分流读取频率，降低对端活跃输出时的翻屏与滚动。

## 2026-11-26 · #10 更名为 hao

- `herdr-agent-ops` 更名为 `hao`，引入 28 个带档位的角色目录与按档位派活（简报长度与默认输出上限随档位收紧）。
