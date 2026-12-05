# tdd-playbook 多语言实战验证方案（2026-12-05）

> 由 orion 与 quill 共同设计；执行路径在仓库外 `/Users/spoon/Code/tdd-playbook-lab/<round>/`（每轮独立 git 仓库，零安装，仅用本机现成工具链），单轮控制在 25–30 分钟（适配当前偏弱执行模型，实现总计 ≤ 150 行、3–5 个垂直切片）。

## A. 14 轮定稿清单（14 种语言/运行时，无经典背题卡塔）

| 轮 | 语言与测试命令 | 业务任务（2–3 句） | 公共接口约定 | 验收例子（含边界/异常） | 压测技能部分 | 预置骨架 |
|---|---|---|---|---|---|---|
| R1 | Python 3.15 · `python3 -m unittest` | 分级运费与满减定价引擎：按会员等级、满减门槛、互斥券与免邮线算实付额（单位：分，避浮点误差） | `quote(items, tier, coupon) -> Quote{subtotal,discount,shipping,total}` | 满 10000 减 1500；VIP 满 5000 免邮；负单价/未知等级抛 `ValueError` | `SKILL.md` 第 0 步、`tasking`、`test-design`（判定表/边界值）、`test-strategy` | 空模块 + 1 样例测试 + `GLOSSARY.md`（测术语对齐） |
| R2 | Node 26 JS · `node --test` | API 限流规则解析与校验：解析 `"100/1m;burst=20"` 类规则为策略对象，支持 `s/m/h` 单位、默认 burst 与错误码 | `parseRule(raw) -> {ok,policy}|{ok:false,code}` | `"60/1m"`→`burst=60`；`"0/1s"`/`"10/5d"`/`""`→固定错误码 | `test-design`（等价类/独立异常断言）、`test-honesty`（测行为不测文案） | ESM 骨架 + 1 样例测试 |
| R3 | Node 26 TS · `node --test` | 多端口任务派发器：依次调配额、执行器、审计三个注入端口；超额拒发、执行失败回滚配额并记审计 | `dispatch(job, ports:{quota,runner,audit}) -> Result` | 正常扣配额+执行+审计；配额不足不调 runner；runner 抛错必回滚配额 | `schools`（**伦敦学派**、5 类替身边界）、`test-honesty`（区分类型错与断言红） | TS 端口接口 + 1 样例测试 + `ADR-001.md` |
| R4 | Go 1.27 · `go test ./...` | 带指数退避与抖动的重试执行器：上限 N 次、最大退避截断、区分可重试错误、响应取消信号 | `Retry(ctx, cfg, clock, randFn, op) error` | 第 3 次成功 sleep 2 次；不可重试错立停；`max=0` 仅跑 1 次；ctx 取消立返 | `schools`（**假时钟/随机替身**、无 `time.Sleep`）、`tasking`（seam 抓/漏） | `go.mod` + `Clock` 接口 + 1 样例测试 |
| R5 | Ruby 2.6 · `ruby -Ilib -Itest test/*_test.rb` | 遗留地铁票价计费改造：先用特征测试锁住旧代码隐式规则（高峰加价、换乘折、封顶），再安全新增老年半价 | `Fare.calc(hops, peak:, transfer:, senior: false) -> Integer` | 先锁定旧分支字面量输入/输出；新加 `senior: true` 享 5 折且不破封顶；`hops<=0` 抛错 | `test-design`（**遗留特征测试 6 步法**）、`discipline`（禁 skip） | **预置 60 行无测试遗留 `lib/fare.rb`** + 空测试入口 |
| R6 | C · `make test`（`clang -Wall -Werror`） | 固定缓冲 INI 解析器：解析 `[sec]`、`k=v`、注释与空白裁剪，写进调用方定长结构，零 `malloc` | `int ini_parse(const char *src, IniDoc *out, size_t max_entries)` | 正常节/键；`max_entries` 边界（满/溢返回 `INI_ERR_FULL`）；超长 key 返回截断错；空输入返回 0 | `tasking`（C 公共边界与先拆解再驱动）、`test-design`（缓冲边界） | `Makefile` + `test_assert.h` + `ini.h` 签名 + 1 样例 |
| R7 | C++20 · `make test`（`clang++`） | 带 TTL 过期的定容 LRU 缓存：满容淘汰最久未用；条目带 TTL（注入时钟函数），过期 `get` 视未命中并释放槽 | `LruCache(cap, clockFn)`：`put(k,v,ttl)`、`get(k)->optional`、`size()` | `cap=2` 访问刷新顺序；TTL 到期不命中且 `size` 降；`cap=0` 抛异常或恒未命中 | `test-design`（状态迁移/边界）、`schools`（经典状态验证 + 时钟替身） | `Makefile` + `test_assert.hpp` + `lru.hpp` 签名 + 1 样例 |
| R8 | Perl 5.34 · `prove -Ilib t/` | CSV 行解析缺陷修复：已有基础实现与 4 条测试，但存在引号转义 `""` 错位与行尾空字段丢失两处真 bug，另补未闭合引号报错 | `CsvLine::parse_line($str) -> (\@fields, $err)` | `"a,\"b\"\"c\","` → `['a','b"c','']`；未闭合引号返错；普通行保持原绿 | `discipline`（**修 bug 先写复现失败测试**）、`test-design`（等价类/异常） | **预置带 2 处真实 bug 的 `CsvLine.pm`** + 4 条通过测试 |
| R9 | Lua 5.5 · `lua tests/run.lua` | 订阅订单状态机：5 态（draft/paid/active/paused/canceled）× 6 事件，带守卫条件与迁移记录 | `M.new(state)`、`m:transit(event, ctx) -> ok, err`、`m:history()` | 全部合法迁移与关键禁止迁移独立断言；守卫不满足拒迁且状态不变 | `test-design`（**状态迁移全表** + Example Mapping）、`test-strategy`（活规格） | 极简 `assert.lua` + 空模块 + 1 样例测试 |
| R10 | Zig 0.15 · `zig test src/main.zig` | SemVer 解析、格式化与比较：纯切片/定长缓冲支持 `M.m.p[-pre]`，零堆分配（规避 0.15 stdlib 变动） | `parse([]const u8) !Ver`、`format(Ver, []u8) ![]u8`、`cmp(a,b) Order` | `1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0`；前导零/缺段报错；parse→format 往返 | `test-design`（**性质测试**：往返/反对称/传递性 + 边界）、`test-honesty` | 单文件 `src/main.zig`（仅签名 + 1 `test` 块） |
| R11 | Tcl · `tclsh tests/all.tcl` | 多策略密码强度校验：按配置（长度、字符类、禁用词、连字上限）返回强度档位与全部违规码 | `pwd::check $pwd $policy -> dict{level reasons}` | 边界长度 7/8/64；含禁用词判弱；多参数用两两组合覆齐且返回全部违规码 | `test-design`（**判定表 + 两两组合**）、`test-strategy`（一次一件事） | `tcltest` 入口 + 空模块 + 1 样例测试 |
| R12 | Bun 1.4 · `bun test` | 日程区间合并与空闲时段计算（重构）：对 120 行深嵌套旧实现补安全网、做两层重构与大测试拆小，再加跨日区间切分 | `mergeSlots(slots)`、`freeSlots(busy, dayRange)` | 重构期间原行为 100% 保持；新增跨日区间 `[23:00,02:00]` 自动拆分为当日片段 | `refactoring`（**两层重构、保护边界、大粒度测试拆小**、结构/行为分提交） | **预置 120 行混乱全绿实现** + 1 个大粒度 E2E 测试 |
| R13 | Java 21 · `./test.sh`（JUnit 5 console jar） | 工作日工期计算器：工作日为非周末且非注入日历节假日；支持推进 `n` 个工作日（`n=0` 取起日首个工作日，`n>0` 严格晚于起日）与统计左闭右开区间工作日数 | `HolidayCalendar.isHoliday(LocalDate)`；`BusinessDays.add(start,n,cal)->LocalDate`、`countBetween(from,toExcl,cal)->long` | 周末起点、`n=0` 落周末顺延、连续节假日、闰日 `2024-02-29`、跨年、`countBetween(d,d)==0`；`n<0`/`to<from` 抛 `IllegalArgumentException`（参数非空由调用方保证） | `schools`（边界替身）、`test-design`（边界值/等价类）、`test-strategy`（参数化按规则分组） | `lib/` 下 JUnit 5 standalone jar + `./test.sh` + 接口骨架 + 含 `@ParameterizedTest` 的 1 样例 |
| R14 | Rust 1.99 · `./test.sh`（`cargo test --offline`） | IPv4 CIDR 解析、包含判断、规范化与网段合并：四段 0–255 禁前导零、前缀 0–32、主机位非零报错；`merge` 排序去重、消包含并级联归并相邻同级网段 | `Cidr{octets:[u8;4],prefix:u8}`；`CidrError{BadFormat,BadAddress,BadPrefix,HostBitsSet}`；`parse`/`contains`/`canonicalize`/`merge` | `/0`、`/32`、`255.255.255.255`；无`/`或多`/`报 `BadFormat`，地址先于前缀检查；两级联并（`/25+/25+/24→/23`）；性质：合并不改覆盖集、有序互不重叠 | `test-honesty`（`Result` 错误下红在断言上）、`test-design`（等价类/边界/代表例表达性质） | `Cargo.toml`（纯 `std`）+ `./test.sh`（垫片库路径+离线）+ 类型签名 + 1 样例 |

> 注：Swift 6.1 缺 XCTest，作为候补不入 14 轮。

## B. 每轮通过标准与证据留存

### 1. 机检项（必须全过）
1. **循环与提交规范**：提交前缀限定 `[plan]`（仅 `TDD-LOG.md` 提案，时间戳须早于首个 `[red]`）、`[char]`（仅 R5 特征测试）、`[red]`、`[green]`、`[refactor]`；常规轮（除 R5/R12）首个实现类提交必须为 `[red]`；每轮至少 **3 个红绿循环**（R5/R12 至少 1 个新需求红绿循环，并要求特征/重构提交齐备；2026-12-06 按 R12 实测由 2 个下调：新需求只有一条规则时，硬凑循环与“一个切片一条规则”冲突）。
2. **diff 纪律校验（防事后伪拆）**：每个 `[red]` 提交仅改测试文件（或骨架占位签名，不含实质业务实现）；`[refactor]` 提交前后测试全绿且不新增行为断言（大测试拆小除外，需保留原行为等价覆盖）。
3. **回放校验**：所有 `[red]` 提交运行测试命令必失败，且输出确认失败来自**断言失败而非语法/编译/导入错**；所有 `[char]`/`[green]`/`[refactor]` 与最终提交运行全量测试必须 **100% 通过**（退出码 0、0 skipped）。
4. **定向变异校验**：quill 实施 **2 处定向变异**（1 处核心逻辑/边界，1 处异常/守卫分支，避开等价变异），测试必须 **2/2 杀死**。

### 2. 人工项（quill 核查 `TDD-LOG.md` 与最终代码）
1. **流程落地**：先确认公共边界（含“抓什么/漏什么”）与测试清单；遵守对应轮次压测方法（如 R3 未 mock 自有模块、R4 无 sleep、R5 特征测试含主动破坏验红记录、R8 先复现 bug、R12 结构/行为分提交）；最终套件全绿并如实报告。
2. **语言约定遵循**：代码与测试命名沿用骨架既有风格（R1 对齐 `GLOSSARY.md`，R3 对齐 `ADR-001.md`）。

### 3. 证据留存
- 每轮仓库内保存 `TDD-LOG.md`（公共边界表、测试清单、每轮红绿命令输出摘录、实际加载了哪些 `references/*.md`、对技能文档的 1–3 条具体反馈）；
- 汇总结果表落在 `/Users/spoon/Code/tdd-playbook-lab/SUMMARY.md`（14 行：轮次/语言/项目/循环数/回放/变异/人工核查/结论/归因/反馈要点）及技能改进清单，验证完成后再决定是否摘录脱敏摘要进仓库。

## C. 回放、变异检查与失败处置

- **零污染回放做法**：在临时 detached worktree 中按拓扑序逐个 `git checkout <sha>`；编译型语言（R4/R6/R7/R10/R13/R14）每次先清产物（`make clean`、Java 清 `build/`、Rust 指向独立临时 `--target-dir` 且 `--offline`）再跑测试（单文件编译 < 2 秒，整轮回放 < 30 秒）；脚本检查退出码 + 拒绝编译/语法错误关键词（`SyntaxError`/`error:`/`undefined reference` 等）冒充 `[red]`；完成后 `git worktree remove` 零残留。
- **定向变异做法**：在最终提交的临时副本上由 quill 手动注入 2 处非等价故障（边界运算符翻转 + 异常/守卫移除），逐个跑全量测试确认由绿变红，记录 `2/2` 或逃逸点后丢弃副本。
- **失败判定与归因分流**：任一机检项不通过、变异逃逸（`< 2/2`）、跳过铁律/伪拆提交、或单轮超 45 分钟未收敛即判**轮次失败**。失败必须分两类处理：
  - **A 类（模型违纪/语言语法卡顿）**：技能文档已写清但弱模型未照做或踩工具链坑 → 记入日志，必要时微调骨架消语法噪音后重跑（最多 1 次），不盲改技能；
  - **B 类（技能缺口/路由不清/措辞歧义）**：模型按文档执行仍出错或遗漏某份参考 → 记入技能改进清单，改完 `tdd-playbook/` 后按 D 节重跑受影响轮次。

## D. 执行顺序与技能改动重跑矩阵

- **分 5 批推进**（前 3 轮快速暴露主流程与文档结构问题，避免后面 11 轮重复踩坑）：
  1. **第 1 批（核心冒烟，R1 Python → R2 JS → R3 TS）**：验证基础闭环、判定表/等价类、伦敦学派；**R1 与 R3 由 quill 模拟人类真实停下审批 seam 表再放行**，其余轮采用预授权。
  2. **第 2 批（高难特色场景，R4 Go → R5 Ruby → R8 Perl → R12 Bun）**：集中压测假时钟、遗留特征测试、Bug-fix 复现、两层重构。
  3. **第 3 批（低层/系统语言，R6 C → R7 C++ → R10 Zig）**：验证纯抽象方法论在低层/静态内存语言中的适用性。
  4. **第 4 批（主流强类型补齐，R13 Java → R14 Rust）**：验证 JUnit 5 注入替身/参数化分组与 Rust `Result` 错误优先级/性质表达（排在第 3 批之后、极简脚本之前）。
  5. **第 5 批（极简脚本补齐，R9 Lua → R11 Tcl）**：收尾验证状态迁移全表与两两组合。
- **技能改动后的精准重跑**：改 `SKILL.md`/`discipline`/`tasking` → 重跑 R1 + 原失败轮；改 `test-design` → 重跑对应技术轮（R1/R5/R10/R11/R13/R14）；改 `test-strategy`/`test-honesty` → 重跑 R2/R3/R14 + 原失败轮；改 `schools` → 重跑 R3/R4/R13；改 `refactoring` → 重跑 R12；纯措辞润色不重跑（仅跑 `tests/tdd_playbook/test_skill.py`）。

## E. quill 初稿漏洞与风险清单（已在本方案修补）

1. **首个提交必红的硬规则与 R5/R12 冲突**：特征测试与先重构轮首个测试提交本应全绿；本方案引入 `[char]` 与 `[refactor]` 独立规则，要求 R5 记录一次主动破坏验红。
2. **语法/编译错误冒充 `[red]`**：弱模型极易交出未通过编译的红灯；本方案在回放机检增加“非语法/编译错”断言过滤，并加 diff 核查防“先写完再拆 commit 伪 TDD”。
3. **单处变异说服力不足**：1 处变异易侥幸通过；改为 2 处定向变异（边界 + 异常分支），要求 2/2 杀死。
4. **全量预授权测不到“请用户确认”交互**：若 14 轮全自确认，交互闸门等于零实测；改为 R1/R3 真实停下由 quill 审 seam 表放行，其余 12 轮要求 `[plan]` 提交时间戳早于首个 `[red]`。
5. **弱模型工具链踩坑与超时**：Zig 0.15 标准库改动大、C 动态内存易 segfault、经典背题卡塔易绕过 TDD；已全部换为非背题实战任务、定长缓冲/零堆分配、单轮 ≤ 150 行且预置编译骨架。
6. **编译语言回放残留污染**：直接 `git checkout` 会留旧 `.o`/`.class`/缓存；改为独立 detached worktree + 每次清理产物回放，测完删除零残留。

## F. 工具链补充说明（R13 Java 与 R14 Rust）

- **Java（R13）**：使用本机 SDKMAN 的 Temurin 21（`~/.sdkman/candidates/java/21.0.11-tem`），项目 `lib/` 内置从 Maven Central 下载的 JUnit 5 console standalone jar，由 `./test.sh` 先清空 `build/` 再 `javac` 并运行（不引入 Maven/Gradle）。该 standalone jar 含完整 `junit-jupiter-api` 与 `junit-jupiter-params`，测试写法与常规 Java 项目一致；骨架须在样例里展示 `@ParameterizedTest` 供第 0 步探测。
- **Rust（R14）**：本机 Homebrew Rust 1.99.1 因 z3 库版本不匹配受损，经 `./test.sh` 设置动态库环境变量指向垫片目录并以 `cargo test --offline` 运行（纯 `std`、零外部 crate、不安装任何工具）。为消除错误优先级歧义，`CidrError` 补入 `BadFormat`（校验序：`BadFormat → BadAddress → BadPrefix → HostBitsSet`），并要求覆盖 `/0` 位移边界与两级联并。
