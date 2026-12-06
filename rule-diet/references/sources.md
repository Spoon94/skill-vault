# 来源与许可

本技能的上游参考来自公开仓库与公开推文。本技能只借鉴方法，不复制原文、脚本或仓库外路径。

| 来源 | 许可 | 借鉴点 | 本土化剥离 |
|---|---|---|---|
| [backnotprop/pstack](https://github.com/backnotprop/pstack) | MIT | 代理技能包的整体方法论 | 不引入其运行时、插件或提示依赖 |
| pstack 的 `no-prose` | MIT | 盘点三分类、先转检查再删散文、盲评消融、干跑报告 | 去掉上游工作流模板、编辑器专属路径与硬编码模型名 |
| pstack 的 `correct` | MIT | 错误分类、四层堵漏、真实历史违例证明、规则与检查对应表 | 去掉只适用于上游编辑器的路径与命令 |
| pstack 的 `reflect` | MIT | 会话教训耐久过滤、Accepted/Rejected/Backlog 三栏 | 去掉上游的技能目录与缓存目录约定 |
| pstack 的 `principle-explain-the-number` | MIT | 先写判定标准、限制因素、替代解释、运行数/区间 | 去掉具体性能工具与命令示例 |
| pstack 的 `benchmark-checklist` | MIT | 配置对齐、错误计数、交替复跑、确认工作真的发生 | 去掉具体平台命令与基准脚本 |
| [@poteto 推文](https://x.com/poteto/status/2128595523787431957) | 公开推文（非代码） | 审计代理文本并用消融证明其价值的总体思路 | 只借思路，不复制推文原文与上游仓库结构 |

盲评卫生（剥离分支与备注、单标尺、异厂商裁判、换序消偏）综合自 pstack 仓库的评测规范与 `no-prose` 的消融流程；本仓库只保留语言无关的步骤。
