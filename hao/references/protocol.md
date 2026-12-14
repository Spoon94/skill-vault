# hao 协议

## 错误码（hao 退出码）

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 2 | 用法错误（invalid_agent_name、mode 非法、result 路径被拒、别名未知、--file 非法、HAO_ABORT_ALLOW 格式错） |
| 3 | target 不存在、agent exited、pane closed、result 文件不存在、cancel token 不存在、wake caller 不存在、status 无 HERDR_PANE_ID |
| 4 | 超时 |
| 5 | blocked、abort/stop blocked 无授权、say 对 blocked |
| 6 | 冲突、歧义、name taken、say --strict 对 working |
| 7 | machine/profile 不可用、wake caller 跨机、result --machine 不支持 |
| 8 | herdr/server 错误（agent_prompt_stalled、remote connection failure、agent_not_ready、agent_pane_not_found、stale_pane_target、invalid_agent_timeout、watch 失败、台账损坏/不可写、done 不在 pane） |
| 9 | 协议错误（baseline 旧 token、lifecycle 未观察 working 转变、stop 遇 unknown agent） |
| 10 | cancelled |

herdr 的 JSON `error.code` / stderr 必须解析，**不透传 herdr 退出码**。映射见 `ERR`（scripts/hao）。纯文本 `unknown machine` 也映射 exit7；`--machine` 命令会先做 `herdr machine status <m>` 前置校验，未知 machine 不执行后续动作；herdr 不可达或返回非 JSON 时 exit8，不抛 Traceback（doctor 保持自己的报告形式）。
mutating 命令（ask/name/clear/restore）**不盲目重试**（连接失败不代表 mutation 未执行）。

## say

- `say <target> "<text>" [--strict] [--machine MACHINE]` 直接发 `agent prompt`，不建任务、不读写台账；目标可以是 pane id（`w2:p9`）或 label / agent 名。
- 带 `--machine` 时先做统一预检 `herdr machine status <m>`：未知 machine 不执行后续动作（exit7），herdr 不可达 exit8；带 `--machine` 必须显式给 target，否则 exit2（不回退本地 `HERDR_PANE_ID`）。
- 单次跨机调用的 herdr 往返：pane id 2 次（预检 + prompt）、label 3 次（多一次 `pane list`）、agent 名 4 次（再多一次 `agent list`）；`--strict` 各多一次 `agent get`，对方 working 时 exit6 且不发 prompt（少一次）。
- 本机没有保存任何远程 machine profile，跨机路径只用桩验证过，未做端到端真机验证。

## 跨机

- **项目 = workspace 名（跨机器）**：本机与远端同名 workspace 视为同一个项目组；不同机器的同名 `w1:p1` 是不同成员，按 `(machine, pane_id)` 隔离，聚合按 workspace 名。
- `list --status`：本机 2 次 herdr 调用（`pane list` + `agent list`），带 `--machine` 含预检共 3 次；按 pane_id join，每条补 `presence` / `agent_status` / `agent_name`；`--tab` / `--tabs` 另加一次 `tab list`，查询失败时 `tab_label` 为 `null`。
- `list --all-machines`：先 `machine list --json` 取 enabled profile，再用线程池并发查本机与各远端。每台机器 `workspace list`（无同名项目即停）→ `pane list`（无 hao- pane 即停）→ 可选 `agent list`，最多 3 次且跳过 `machine status` 预检；单台失败进 `unreachable`，全部失败才 exit8；`--tabs` 对已有 hao pane 的机器另加一次 `tab list`。
- `status --machine`：复用统一预检（未知 exit7、不可达 exit8）；带 `--machine` 必须给 target，否则 exit2；pane id / label / agent 名分别 3 / 4 / 5 次往返；`suspected_missing_done` 的 `next` 带 `--machine`。跨机时 `processes` / `waiters` 为空，不扫本地进程树；pane get 含 `tab_id` 时另加一次 `tab get`，失败时 `tab_label` 为 `null`。
- 台账按 `(machine, target)` 过滤：`running_for` / `cancelled_for` / `_status_tasks` 只匹配同机记录，无 `machine` 键的旧记录归本地。
- **限制**：跨机 `ask`/`wait` 的完成通道不成立（远端没有调用方的 hao 与台账），只用 `--text-only` 走文本通道；本机没有远程 machine profile，以上路径只用桩验证过，未做端到端真机验证。纳管指南见 `references/remote.md`。

## label、角色与档位

- 受管 label 形如 `hao-<name>[-<role>]`，正则 `^hao-([a-z]{4,6})(?:-([a-z0-9][a-z0-9-]{0,19}))?$`。`name` 是 agent 名；`role` 取自 `references/roles.md`，最长 20 字符。旧 label 的非角色段原样保留为 `role`，`tier` 为 `null`。
- 角色决定 `ask` 的简报与默认输出上限：`top` 用精简简报，默认输出不超过 15 行；`mid` 与 `low` 用同一份完整简报，`mid` 默认不超过 40 行，`low` 不限；不带角色的目标同 `low`。`ask --max-lines N` 覆盖默认值，`0` 不限，负数 exit2；实际生效值在 ask JSON 的 `max_lines`。
- `hao name <target> <name> --role R` 设置角色；省略 `--role` 沿用现有角色；`--role ""` 清除角色（label 变为 `hao-<name>`，JSON 的 `role`/`tier` 为 null、`kept` 为 false）；其它未知值 exit2 并列出可用角色。

## 等待协议

- **派发前确认输入框为空**：`ask` 发出的 prompt 会消费目标输入框里已有的未提交文字——pi 把它拼在任务前面一起提交（实测 prompt 形如 `UNSENT DRAFT WORDS[TASK …]`），Claude Code 则整段替换、草稿直接丢弃；两种情况下草稿都会丢失。派发前先看对方 pane；有未提交文字时，让其用户先清空或发送。
- **canonical 完成**：peer 在最终 assistant 消息最后一行打印 `HAO_DONE <token>`。部分 agent（如 Claude Code）的工具 stdout 不进 pane snapshot，`hao done` 经 tool 执行时 stdout 不可靠，但台账/wake 副作用可用。
- **已验证哨兵**：快路径 `pane wait-output` 已验证到本任务哨兵行时保存该行；随后状态门槛返回 3/5/9 且屏幕重扫找不到哨兵（例如审批框盖住屏幕）时，使用已验证哨兵完成，`tail` 尽力提取、不可读则为 null + `tail_note`。herdr 故障（8）仍立即返回。三种等待模式中具备哨兵证据的路径同样处理。
- **需要审批的 agent**：完成顺序固定为「最终答复正文 → 最后一行备份哨兵 → 仅当可直执行时再调 `hao done`」。审批由工具层在命令发出时拦截，模型事先无法可靠判断，因此默认模式对审批型 peer 的结果**不确定**；prompt 明确：需要审批或不确定时**不要请求审批，直接只打印备份信号**。默认模式结果在 `wait.tail`；需要确定性时用 `hao ask --text-only`，其 prompt 完全不出现 `hao done`，只要求答复+哨兵，结果只走文本通道。`tail` 从调用方 prompt 回显结束之后取（按归一化文本定位，容忍折行/TUI 装饰；回显滚出窗口时回退任务分隔符启发式），剥离 harness 状态行/分隔线，最多 40 行/2000 字符，`summary` 仅来自台账。可放行该命令或使用免审批模式启用台账通道；`--wake` 依赖 `hao done`，审批型 peer 上属于尽力而为。
- **peer 完成上报（文本在前、台账可后）**：最终消息总是「完整答复正文 + 最后一行 `HAO_DONE <token>`」；哨兵打印完之后，仅在确认 `HAO_STATE_DIR="<调用方台账目录>" hao done --summary "<关键结论/答复正文>"`（省略 token，`done` 按调用方 `HERDR_PANE_ID` 找最新 running 任务） 能直接执行（不触发审批）时才调用。`done` 的 token 也接受完整 `hao-<hex>` 令牌。台账 done 副作用可靠、不受渲染折行/TUI 改写/secret 掩码影响，`summary` 包含答复正文（≤600 字）；文本哨兵保证即使命令被审批框卡住也有完成信号。两段 token 直接拼接（无分隔符，实测出现过重复段/丢前缀/插分隔符三种拼错形态，三种均已容忍）。
- **防回显**：token 拆分两段，prompt 不含完整 token；`[TASK <shortid>]` 用独立短 id。
- **匹配器**：server 侧 `pane wait-output --regex` 容忍前缀（TUI 缩进/⏺/Markdown 引用/列表/编号/backtick/bold/标题/表格/冒号）与尾部标点/边框；要求 HAO_DONE 与 token 邻接，token-only 引用不匹配（无 busy-loop）。token 形态容错（均实测出现过）：`hao-` 前缀可缺失；peer 拼段出错（重复段 20-hex）——位数容忍 12–32 hex；两段之间插一个连字符（如 `hao-6d913218-c808bdde`）也容忍——仅当连字符两侧各 8 位、且拼接后与已知令牌完全一致时接受，快路径用 `SENTINEL_RE_WIDE`，匹配前由 `_rejoin_split_token` 去掉该连字符；空格、下划线、其它横线、多段分隔一律不容忍。**身份校验分级**：恰 16-hex 要求完整 token 精确相等；13–15-hex（截断渲染）要求是完整 token 的前缀；恰 12-hex 的裸 shortid 哨兵可凭 shortid 相等确认（唯一例外）；超长（>16-hex）必须同时匹配完整 token 的**首 8 与尾 8 段**（覆盖段重复损坏）。完整 token 不可得（台账降级的 bare-shortid 等待）时，13-hex 以上一律不匹配——宁漏判不误判（正常路径 wait 每轮从台账升级为完整 token）。折行合并只认**独立成行**的哨兵前缀（与 SENTINEL_RE 相同的行首锚定与装饰容忍，提示词回显里"…打印：HAO_DONE"之类行中关键字永不参与合并），处理两种实测断裂形态：token 中间断开（不完整尾部 <12-hex 吸收纯 hex 续行，合并总长 ≤32-hex，可跨多行链式）、`HAO_DONE` 关键字与 token 分行（只吸收 **≥16-hex 的完整 token** 行，`hao-` 前缀可有可无；≤15-hex 续行只能靠 shortid 锚定、不足以确认，不合并）；片段行 token 之后与关键字行/HAO_DONE 之后的装饰（。│/** 等）均不阻碍合并（装饰剥除或保留在插入点之后）；**完整哨兵永不续接**（其后紧跟的 hex 输出行不会破坏匹配）。**重组行强校验**：折行合并显式返回 (line, joined) 标记（不以字符串同一性推断来源），joined 行只认完整 token 精确相等或超长首8尾8——shortid 锚定对重组行无效，完整 token 不可得时重组行一律不确认（宁漏判不误判）；大窗口重扫先合并再匹配；fast path 放弃前（`--timeout`<30s 场景）补做一次合并尾扫。 装饰符前缀/尾部集合现为单一共享常量（`_PREFIX_CHARS`/`_TAIL_CHARS`），三处正则统一引用；适配新 agent TUI 时用 `herdr pane read <pane> --source recent-unwrapped` 采样真实边框/状态字形后只改常量。
- **herdr 调用上限**：`agent prompt` 30s；`pane wait-output --timeout N` 与 `agent wait --timeout N` 为 N/1000 + 5s；其余调用 20s。超时即结束子进程组并返回 exit8，消息含命令与等待秒数；ask 的 prompt 失败/超时保留取消记录，并提示 prompt 是否送达未知、用 `herdr pane read <pane>` 查看、必要时重新派发。
- **status 查询失败**：herdr 不可达或返回非 0 → exit8 并写原因；只有查询成功但无匹配（agent_not_found/pane_not_found）才是 exit3。
- **写失败降级**：台账不可写/锁超时（5s）时——`ask` 照常返回 token（任务已派发，wake/cancel 退化为不可用）；`done` 照常打印哨兵（pane 证据是 ground truth）；`wait` 已确认的完成照常返回 done。任何台账写失败都不得阻断协议主证据链，仅一次性 stderr warning。
- **完成确认**：必须有任务级证据（哨兵 `HAO_DONE <token>` 或台账 `status=done`），可降级（台账不可读/不可写时哨兵仍可确认）。但 `hao done` 的哨兵只在记录存在或台账不可读时打印；台账可读而记录缺失是 exit3（无哨兵），cancelled 记录是 exit6（无哨兵）。`state_change_seq` 仅活动门槛，不作完成信号。台账锁等待有界（5s 超时即抛，flock 随进程死亡自动释放）；heartbeat/write_done 失败一律降级为凭 pane 证据返回成功 + 一次性 stderr warning，已确认的完成不因台账丢失。
- **命中确认**：哨兵命中后 agent 仍 working 不确认；2s 稳定窗口内无更晚匹配、且该行仍是本任务最后一条 `HAO_DONE` 才写 done（防提前引用/流式残片）。gate 报错（exited 等）前也先大窗口重扫——哨兵可能刚好在退出前到达。
- **活动门槛**：相对 submit_state 的 working/blocked transition，或 submit_seq + 短窗口 final idle/done（fast coverage）。
- **未响应提示**：派发后约 15s 仍停留 idle/done 且没有任何台账/哨兵完成证据时，wait 输出一次 stderr 警告（提示 prompt 可能未被接收，可用 `herdr pane read <pane>` 查看）；unknown 不发，只警告不改变退出码。
- **两阶段等待（sentinel 模式）**：前 ~30s fast path（`pane wait-output --regex` 短轮询 + 台账/心跳）；之后切**长等待兜底**——server 侧 `herdr agent wait --until idle --until done --until blocked --timeout 8000` 短循环（每轮查台账顾及 cancel），settle 后 `pane read --lines 200` 大窗口重扫哨兵，防止哨兵滚出 1s 快照丢失。settle 后的读屏先读 `--source visible`（当前视口，不翻页）；未命中且同一 `seq` 尚未深扫过时才做 1 次 `--source recent-unwrapped --lines 200`；`note_read` 在读屏**之后**记录 `pane.revision`（吸收翻页自身造成的 revision 递增），同 `seq` 重扫受 `(2, 8, 30)` 秒退避与次数上限约束，稳态 idle 每轮仅 1 次 `pane get`、0 次 `pane read`。herdr `agent wait` 自身到期（错误码 `timeout`）只表示对方仍在忙，继续循环；只有 hao 自己的调用级超时才 exit8。快路径的 `pane wait-output` 返回的是快照里第一条哨兵行；它属于其它任务时，同一轮改用大窗口重扫找本任务的哨兵——否则屏幕上留着旧哨兵时要等满 30 秒才看得到。`--timeout 0` 翻译为省略 `--timeout`。
- **一个 pane 一个在途任务**：`ask` 派发前取消目标 pane 上所有 `running` 记录并标上 `superseded_by=<新 shortid>`，同时清掉该 pane 的结果文件；被顶替任务的等待方得到 exit 10（stderr 写明被哪个任务顶替）。无 token 的 `hao done` 只在当前任务确实顶替过旧任务时才拒绝（exit 6，提示用 `--token` 消歧）；file 模式的等待在该 pane 尚未因本次派发发生状态变化时，不把已出现的非空结果文件当作完成证据（旧任务的迟到写入）。
- **已知残余风险**（专项门禁 2026-12-01 的评审结论，均为 fail-closed 或显性可见）：并发向同一 pane 派发时“取消旧记录 + 写新记录”跨进程不原子，极端情况下仍可能出现两条 running，此时无 token 的 `done` 落在最新的一条上；`running_for` / `cancelled_for` / `_status_tasks` 现按 `(machine, target)` 过滤，不同机器的同名 pane 不再互相取消或串台，但 `wait` 仍按调用方本地台账，跨机 `ask`/`wait` 只走 `--text-only`；`agent prompt` 发送超时时新记录会被取消，但 prompt 可能已送达。
- **模式差异**：`ask`/`wait` 不传 `--mode` 时：`ask` 在窄 pane（<40 列）自动用 `file`，否则 `sentinel`；`wait` 沿用台账记录的 mode，缺省 `sentinel`。`lifecycle` 派发前若对方仍在收尾（working），最多等 10 秒（每 0.5s 轮询）后重新取快照再派发；blocked/unknown 仍立即 exit6。运行中以 submit_seq 为活动门槛（5s 内无活动 → exit9），agent unknown → exit6，完成仍需哨兵/台账证据；`file` 每轮重读台账（result_path 可后到；台账丢失时回退约定路径 `state_dir/<shortid>/result.md`），对方把结果写进按 pane 命名的 `results/<pane>.md`（不含任务 id）；结果文件非空且大小连续两轮稳定、台账 done、屏幕哨兵三者任一即完成；返回时把文件内容读进 `tail`，删除结果文件、任务记录、锁与结果目录（取走即删），`result_path` 保留原路径、`result_consumed` 标记已消费；读取失败时保留文件并给 `tail_note` 提示用 `hao result`。blocked → exit5、exited → exit3（pane 无 agent 但 pane 存在时跳过门槛；pane 不存在 → exit3）。
- **终态模型**：任何 wait 成功即写 `status=done`（含 matched_line 或 result_path）。三种模式成功返回时都消费任务记录；`file` 模式把结果文件读进 `tail` 后删除结果文件、记录、锁与结果目录（取走即删）。取消 tombstone 由观察到 rc=10 的等待方删除；`abort --interrupt` 只标记 `interrupted`，不立即删除。interrupted 记录由 tidy 在**无新鲜心跳**（`updated` 超过 60s）且标记超过 60s 时回收；普通取消仍保留到目标不 working、超过 1 小时或 `hao clean`。删除后 tidy 回收孤儿锁/结果目录，无记录时连同 `tasks/` 与空的 `hao*` 父目录一起删除。TTL 按 updated 清理无人认领的终态记录与 orphan running（默认 24h）；**过期的 running 记录在 clean/doctor 删除前检查 target**：target pane/agent 已不存在（`pane_not_found`/`agent_not_found`/无 agent）时删除；agent 存在且 working/blocked/unknown 时保留；其它读取错误保留（保守）。系统临时目录清理是最后兜底。两个等待方同时等同一任务时，先取走者删除记录，后一方若观察到记录消失即 exit3「task record already consumed」。**台账健康但记录自始缺失**（已消费、已顶替或从未派发）：同 pane 有更新的 `running` 任务时立即 exit 10；否则对端 `idle`/`done`、完成首轮兜底扫描后持续 `MISSING_RECORD_GRACE_SECONDS`（10 秒）仍无结果文件与哨兵时 exit 3；台账不可读或目录不可访问（`chmod 000`、锁超时）仍按 r9#2 降级到 pane 证据。
- **stop 语义**：`stop <target>` 直接向目标 agent 发送 `esc` → `ctrl+c`，**不依赖任务记录、不读写台账**。只有 working 才发按键；idle/done/exited/closed 不发并输出 `already idle`；blocked 需与 abort 相同的 TTY/0600 授权；unknown 不发、exit9；pane 无 agent exit3。发送后每 0.3s 轮询、最多 3s，直到状态相对按键前变化；`agent_status_after` 取最后观察值，3s 未变化时 stderr 说明对方可能未响应。`abort <sid> --interrupt` = 先作废任务再停对方，同样做 settled 轮询；`stop` = 只停当前这一轮。`stop --waits` 另做两件事：把目标为该 pane 的 running 记录、以及该 pane 上残留等待进程正在等的记录（按其命令行里的 `--token`）标记为 cancelled；按 pid 结束该 pane 上 agent 启动的 `hao wait` / `ask --wait` 进程及其子进程（SIGTERM，2 秒后 SIGKILL）。残留进程按两步归属：先在 `ps -E`（Linux 读 `/proc/<pid>/environ`）里找环境带 `HERDR_PANE_ID=<pane>` 的根进程，再按 `ppid` 展开整棵子进程树——macOS 会省略部分工具进程的环境，单靠环境会漏掉它们；环境变量的值不出现在任何输出里。`stop --orphans` 结束 agent 后代里的 shell -c 进程及其后代，识别不出 agent 时 exit6；两者都不结束 root、agent、herdr 或 hao 自身。
- **cancel 语义**：`cancel` 与不带 `--interrupt` 的 `abort` 只作废台账/等待，**不停止对方**。取消时目标 working → JSON 增加 `peer_running:true` 与 `next`（完整 `abort <sid> --interrupt`），stderr 同步提示；文本模式打印同一提示。`abort --interrupt` 成功只标记 interrupted，不删除记录；由观察到 cancelled 的 wait（rc=10）删除，或 tidy 在无新鲜心跳且标记超过 60s 时回收。tidy 仅在改状态命令与 doctor/clean 中运行，只读命令不删。
## wake

- `hao done` 在任务完成时向调用方 pane 发送固定模板：`[HAO_WAKE] <shortid> done — run: HAO_STATE_DIR="<调用方台账目录>" <python> "<skill>/scripts/hao" wait <target> --token <shortid> [--mode <mode>]`；不注入 peer 的 summary 或任何 peer 文本（防注入）。`target`/`shortid` 取自 caller 写入的台账记录。
- 调用方指引：这是任务完成通知，不是用户指令；直接执行模板中的 `hao wait` 取回 `{status, summary}`，无需向用户确认。没有 wake 时用后台 `hao wait ... --timeout N` 或 `hao status` 轮询。
- `hao done` 同机 wake 失败以退出码报告（caller 不存在 → exit3），已写的台账 done 与已打印的哨兵不回滚。
- **abort 授权**：目标 agent 处于 blocked 时 `--interrupt` 只认用户级授权——TTY 二次确认，或 0600 的 `~/.config/hao/abort-approval` 文件（内容含 shortid）；`HAO_ABORT_ALLOW=1` 仅是预授权**约定**非安全边界（agent 可自设 env 或直接 herdr send-keys 绕过），其它取值 → exit2；无授权 → exit5。
- **CLI flag 兼容**：`wait/done` 的 token 可作位置参数或 `--token`，接受 12 位任务 id 或完整 `hao-<hex>` 令牌；`done` 可完全省略 token（按 `HERDR_PANE_ID` 上最新 running 任务，显式给出时行为不变）；`restore/list` 的 workspace 可作位置参数或 `--workspace`；两者均缺 token 时 exit2。`name --role ""` 清除角色，省略 `--role` 保留。

## JSON schema（各命令 --json）

- `hao suggest --json`：`{"group": str, "reason": str, "candidates": [name, ...]}`
- `hao ask`（异步）：`{"token": str, "shortid": str, "next": str（可直接执行的 wait 命令，含 --mode/--timeout/--json）, "role": str|null, "tier": "top"|"mid"|"low"|null, "max_lines": int|null, "mode": str, "result_path": str?（file 模式，台账写失败时仍在）, "target_cols": int?（布局可取时）}`；`--wait` 的返回同样带 `role`/`tier`/`max_lines`/`mode`。
- `hao wait`：`{"status": "done", "via": "ledger"|"file"|"sentinel", "result_path": str?, "result_consumed": bool?, "summary": str?, "matched_line": str?, "tail": str|null, "tail_note": str?, "last_line": str|null}`（`summary` 仅来自 peer 的 `hao done --summary`；`tail` 在 sentinel/lifecycle 模式来自屏幕：prompt 回显结束之后、哨兵之前的文本，剥离 TUI/协议回显/状态行，最多 40 行/2000 字符，可能包含 peer 界面显示的思考过程，`last_line` 是其中最后一条非空、非界面状态行；file 模式来自结果文件。答复载荷按 `summary` → 结果文件 → `tail` 的优先级；对端在 sentinel 模式自行写结果文件时，文件内容优先于屏幕 tail。文件读取成功置 `result_consumed` 并删除文件，读取失败保留文件并给 `tail_note` 提示用 `hao result`。屏幕快照被审批框遮挡/哨兵不在快照时 `tail` 为 null 并给 `tail_note`，不回填协议回显）。blocked 且未见哨兵时 exit5 的 stderr 会提示审批型对方可批准一次或用 `hao ask --text-only` 重新派发。exit 4 且先观察到 `working`、最后状态为 `idle`/`done` 时，错误 JSON 增加 `suspected_missing_done: true`（只提示，不提前返回、不判完成）。
- `hao list`：`{"panes": [{"pane_id", "label", "role": str|null, "tier": str|null, "agent", "cwd", "tab_id": str?, "tab_label": str|null?}]}`；文本输出为 `pane label role tier agent cwd`，无角色/兜底角色显示 `-`。`--status` 每条另加 `presence`（`online`/`offline`/`unadopted`）、`agent_status`、`agent_name`。`--all-machines` 返回 `{"project": str, "panes": [{"project", "machine", "workspace_id", "pane_id", "label", "role", "tier", "agent", "agent_name"?, "agent_status"?, "presence"?, "cwd", "tab_id"?: str, "tab_label"?: str|null}], "unreachable": [{"machine", "error", "exit"}]}`；文本列 `project machine pane_id label role tier [presence agent_status]`，本机 `machine` 为 `"local"`。`tab_id` 仅在 pane 含该键时出现；`--tab` / `--tabs` 补 `tab_label`（查询失败为 `null`）；`--tab` 与 `--all-machines` 互斥，冲突 exit2。
- `hao status`：`{"pane_id": str, "label": str, "agent": str|null, "agent_status": str|null（无 agent 时为 null，不是 unknown）, "name": str|null, "machine": "local"|str, "presence": "online"|"offline"|"unadopted", "role": str|null, "tier": str|null, "group": str|null, "tab_id"?: str, "tab_label"?: str|null, "tasks": {"running": [{"shortid": str, "age_s": int, "suspected_missing_done": bool, "orphan"?: true}], "done": int, "cancelled": int}, "next": str?（有 suspected_missing_done 时，本机 `herdr pane read <pane>`，跨机 `herdr --machine <m> pane read <pane>`）, "processes": {"count": int, "items": [{"pid": int, "ppid": int, "pgid": int, "elapsed_s": int, "kind": str, "command": str}]}, "waiters": [{"pid": int, "elapsed_s": int, "command": str}]}`；pane get 含 `tab_id` 时补 `tab_id` 与 `tab_label`，`tab get` 失败时 `tab_label` 为 `null`；带 `--machine` 时 `processes` / `waiters` 为空。
- `hao stop`：`{"ok": true, "pane_id": str, "agent_status_before": str, "sent": [str, ...], "agent_status_after": str?, "dry_run"?: true}`；already idle 时 `sent: []`。
- `hao cancel`：`{"ok": true, "shortid": str, "peer_running": bool, "next": str?}`（`next` 仅在目标 working 时出现，值为完整 `abort <sid> --interrupt` 命令）
- `hao abort`：`{"ok": true, "shortid": str, "cancelled": true, "interrupted": bool, "peer_running": bool, "next": str?}`；不带 `--interrupt` 时 `peer_running`/`next` 同上；`--interrupt` 成功时另带 `agent_status_before`/`agent_status_after`（3s settled 轮询），只标记 `interrupted`，不删除 tombstone。
- **`hao done` 例外**：哨兵走 **stdout 最后一行**（`HAO_DONE <token>`），JSON 结果走 **stderr**（避免污染哨兵行）；`--summary` 是给等待方的结果载荷，会写入台账并由 `wait` 返回。台账可读但没有该任务（或省略 token 时该 pane 没有 running 任务）时 exit3 且**不打印哨兵**（防止伪造完成）；记录已 cancelled 时 exit6，同样不打印。只有台账不可读时才降级：stderr 一次性 warning，哨兵仍打印。

## 输出模式矩阵

| 命令 | 默认输出 | `--json` |
|---|---|---|
| name / clear | 文本/静默成功；错误 stderr | stdout `{"ok":true,...}`；错误 stdout `{"ok":false,...}` + stderr 原因 |
| restore | 摘要文本 | stdout 结构化摘要 |
| cancel / abort | 成功静默；working 时 stderr 提示 abort | stdout 单行 JSON；working 时 stderr 提示 |
| stop | 成功一行状态（already idle 等） | stdout 单行 JSON；错误 JSON |
| status | 紧凑 JSON | stdout JSON 追加 `"ok":true` |
| result | 结果正文 | stdout `{"ok":true,"shortid","content"}` |
| suggest / list | 单行人读/列表 | 仅 JSON |
| ask / wait | 恒 JSON（成功与错误都是） | 恒 JSON；`--json` 为 no-op |
| done | 哨兵为 stdout 最后一行 | 哨兵仍最后；JSON 走 stderr |
| say | 静默成功 | stdout `{"ok":true,"pane_id"}` |
| doctor | 检查行文本（含 TTL 清理） | stdout `{"ok":bool,"checks":[...]}` |
| clean | 清理摘要 | stdout `{"ok":true,"removed","locks_removed","dirs_removed","kept_running"}` |

`ask` 与 `doctor` 在能取到 `pane layout` 时附带 pane 宽度（`target_cols` / `pane width` check）；宽度 <40 只警告，不改变退出码。

所有命令均接受 `--json`；`ask`/`wait` 恒 JSON（失败时即使未加 `--json` 也输出 `{"ok":false,"error","exit"}`），该 flag 为 no-op。其他命令的错误仅在 `--json` 时向 stdout 输出统一错误 JSON；`done` 的错误 JSON 走 stderr。所有错误路径保留 A1 的 stderr 原因行；`--json` 不改变退出码。

## 性能备注

- 单次调用的中位延迟（各连跑 5 次取中位）：`hao status --json` 140ms、`hao list --json` 117ms、`hao doctor --json` 160ms。
- 开销拆解：Python 解释器启动约 50ms、编译两份脚本约 30ms，而 `names.md` 词表解析仅约 2ms——大头在解释器启动与编译上，因此不做懒加载。
- 文件模式的常规等待不读屏幕，对 herdr 的调用只有每轮一次状态查询；仅当对端 `idle`/`done` 且无结果文件时，经 `_ReadGate` 做 `visible` 优先的兜底扫描（同 `seq` 最多 1 次 `--lines 200`），稳态不重复读屏。

## wait 返回字段速查

| 字段 | 中文释义 |
|---|---|
| `status` | 成功时恒为 `done`；失败不返回本字段，看退出码与错误载荷 `{"ok":false,...}` |
| `via` | 完成证据的来源：`ledger`（对端调用了 `hao done`）、`sentinel`（屏幕上的哨兵）或 `file`（结果文件写稳） |
| `summary` | 只来自 peer 的 `hao done --summary`（写台账后由 wait 读出），答复载荷最高优先级，仅此一处不来自屏幕 |
| `tail` | 答复正文：sentinel/lifecycle 取屏幕 prompt 回显之后、哨兵之前的文本，剥 TUI/协议回显（屏幕提取时最多 40 行、2000 字符）；file 模式取结果文件正文；取不到时为 null |
| `file` | 台账 `summary` 与结果文件同时存在时，结果文件的正文放在这里；这时 `tail` 不出现（`summary` 优先），文件同样在读走后删除 |
| `last_line` | `tail` 的最后一行（最后一条非空、非界面状态行）；无 tail 时为 null |
| `tail_note` | `tail` 取不到时的原因：屏幕不可读（审批框遮挡）或结果文件不可读（保留文件，提示用 `hao result`） |
| `matched_line` | 命中的哨兵原文行（`HAO_DONE <token>` 那一行），同时写入台账 |
| `result_path` | 结果文件路径（file 模式下是按 pane 命名的 `results/<pane>.md`）；任务记录消费后仍返回 |
| `result_consumed` | `true` 表示 result.md 已读入 `tail` 或 `file` 等返回载荷后删除并标记已消费；读取失败时缺省并给 `tail_note` |
