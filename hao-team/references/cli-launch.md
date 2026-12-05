# CLI 与模型参数：现场探测

不维护 24 种 CLI 的模型参数表。herdr 的 `--kind` 列表与各 CLI 的参数都会变化，唯一可靠的做法是启动前现场读 `--help`，把用户选定的参数原样透传。

## 探测顺序

1. `herdr agent start --help`：确认支持的 `--kind` 与通用选项（如 `--timeout`）。
2. `command -v <kind>`：确认目标机器上这个可执行文件存在。
3. `<kind> --help`：找该 CLI 的模型/配置参数写法；找不到就直接问用户。
4. 需要环境变量时，在建 pane 阶段传入：`herdr pane split --env KEY=VALUE`（或 `workspace create --env`）。

## 三种通用形态

| 形态 | 识别方式 | 落地 |
|---|---|---|
| CLI flag | `<kind> --help` 里有 `--model` 一类选项 | `herdr agent start <name> --kind <kind> --pane <pane> -- --model <value>` |
| 环境变量 | CLI 要求 `MODEL=` 一类变量 | 建 pane 时 `herdr pane split ... --env MODEL=<value>`，再 `agent start` |
| UI/配置切换 | `--help` 里没有模型参数（部分 UI 型 CLI） | 先启动，再由人在界面里切换；agent 不猜参数 |

`--` 之后的内容由 herdr 原样传给 CLI；本技能不翻译、不改写，也不把某个 CLI 的参数固化成表。

## 首次启动阻塞

首次启动可能出现登录、信任目录、API key、条款确认等交互框。`agent start` 可能返回 `agent_not_ready` 或一直等到超时。此时：

- **停手**，把看到的提示原样告诉用户，请人完成登录、信任与授权。
- 不要重试、不要绕过、不要在后台改配置或写凭据。
- 人处理完后，再从当前步骤重试；不要重跑已经成功的建 pane/启 agent 步骤。

## 不写死

24 种 CLI 的模型参数差异很大：有的用 flag，有的用环境变量，有的只能在 UI 里切。本技能只保留上面的三种形态；具体参数每次现场探测，探测不到就问用户，不靠记忆猜。
