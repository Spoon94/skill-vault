# 跨机纳管

hao 把**同名 workspace 视为同一个项目组**：本机的 `myproject` 与远端机器上的 `myproject` 是同一个项目，成员是所有机器上该 workspace 下的 pane。pane id 只在单台机器内唯一，因此跨机记录用 `(machine, pane_id)` 隔离，聚合用 workspace 名。

## 前置条件

- 远端已经运行 herdr server，版本与本机兼容（两边都支持 machine API forwarding）。
- 由人完成 `herdr machine add` 与 SSH 认证；agent 不要代跑 `machine add` / `reconnect`。
- 用 `herdr machine list --json` 确认 profile 的 `enabled` 为真；用 `hao doctor --machine <m>` 自检。
- 远端不需要安装 hao：跨机完成通道（`ask`/`wait`）不成立，纳管与发消息都走 `herdr --machine`。

## 在远端建同名环境

```bash
# 1. 建同名 workspace（label 即项目名），记下返回的 root pane
herdr --machine <m> workspace create --label myproject

# 2. 在 root pane 上拆出需要的 pane，再启动 agent
herdr --machine <m> pane split <root> --direction right
herdr --machine <m> agent start <name> --kind claude --pane <pane>

# 3. 用 hao 挂编队/角色（位置名与本地一致）
hao formation compact coordinator=<p1> architect=<p2> worker=<p3> \
  --names heron,falcon,osprey --machine <m>
```

每台远端机器重复一次，workspace label 必须相同，`list --all-machines` 才会把它们算进同一个项目。

## 纳管与查看

```bash
hao list --all-machines --status          # 项目所有机器上的成员与 online/offline/unadopted
hao list --all-machines --project myproject --status --json
hao status <pane> --machine <m>           # 远端单个 pane；带 --machine 必须给 target
hao say <pane> "..." --machine <m>        # 直接发一条普通 prompt
```

`list --all-machines` 默认取本机当前 workspace 名作项目；本机没有同名 workspace 时用 `--project NAME`。每台机器按 workspace → pane → agent 逐级短路，单台不可达只进 `unreachable`，不影响其它机器。

## 跨机查重与远端移除

- **查重**：建队、扩编、派活、验收与解散前，先跑 `hao list --all-machines --project <project> --status --json`。同角色 `presence == "online"` 的远端成员直接复用，不新建；`unreachable` 非空时全局状态未知，停手报人。
- **远端单成员移除**：`hao status <pane> --machine <m>` → `hao stop <pane> --waits --machine <m>` → 交人优雅退出（或经人确认后强关）→ `hao clear <pane> --machine <m>` → `herdr --machine <m> pane close <pane>` → `hao list --all-machines --project <project> --status --json` 复验。只做 `stop` + `clear` 是逻辑摘牌，进程仍会滞留。
- `status --machine` 不报远端进程树，`stop --machine` 不杀远端本地子进程；关 pane 前请人确认远端无未保存工作。远端查重与移除在本机没有真实 profile 时仅桩验证，首次真机须人盯。

## 限制

- 跨机 `ask`/`wait` 的完成通道不成立：远端跑不了调用方的 hao 与台账。跨机协作只用 `--text-only` 发任务，结果走文本通道。
- `status --machine` 不扫描远端进程树，`processes` / `waiters` 为空；`stop --machine` 同样不结束远端本地进程。
- 本机没有保存任何远程 machine profile，这条路径只用桩验证过，未做端到端真机验证。
