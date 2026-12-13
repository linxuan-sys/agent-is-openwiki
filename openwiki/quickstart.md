---
type: 入口页
title: agent-is-openwiki — 快速开始
description: Wiki 入口页——agent-is-openwiki 是一个 OpenWiki 式的文档 wiki 技能，面向 Claude Code、Codex、opencode 与 pi，为目标仓库生成并维护 openwiki/ 文档 wiki，以零依赖 npm 包 agent-is-openwiki 发布。
tags: [openwiki-cc, agent-is-openwiki, agent-port]
generated: { by: group/free, at: 2026-12-13T13:44:18Z }
---

# agent-is-openwiki — 快速开始

**agent-is-openwiki** 是面向 **Claude Code**、**OpenAI Codex**、**opencode** 与 **pi** 的零依赖
wiki 技能：一个为*任意*仓库生成并维护文档 wiki（`openwiki/` 目录）的 agent——你现在正在阅读
的这份 wiki，正是对本文所在仓库运行它的产物。

上游 OpenWiki 以独立 CLI 发布，自带完整 harness（DeepAgents/LangGraph、shell 后端、SQLite
checkpointer、provider 适配器、Ink TUI）。而编码 agent 本身已经提供了全部这些管道。本包只提取
**agent 本体**——文档系统提示、git 证据收集、wiki 结构规则与幂等逻辑——并为每个宿主以原生方式
重新表达。这里没有应用服务器，也谈不上什么运行时：交付物就是 agent 定义本身（一个技能文件加一个
python3 脚本），以 npm 包形式发布，附带一个浏览器预览。

## 这里有什么

| 路径 | 职责 |
|---|---|
| [`.agents/skills/openwiki/SKILL.md`](../.agents/skills/openwiki/SKILL.md) | 所有宿主共用的唯一权威 agent 定义：完整路由、六步生命周期（Step 0、1、2、3、3b、4），以及 planner 与逐页 worker 提示词。调度小节按宿主条件化：宿主有 subagent 工具时每页派一个 subagent，Codex 上则在同一 worker 纪律下顺序写入。中文一份，无英文版需要同步。 |
| [`.agents/skills/openwiki-terms/SKILL.md`](../.agents/skills/openwiki-terms/SKILL.md) | 第二个技能：维护 `openwiki/glossary.md` 与 `openwiki/decisions/` 这两个手写区，格式见同目录的 `GLOSSARY-FORMAT.md` 与 `ADR-FORMAT.md`。见 [术语表与决策记录](glossary-and-decisions.md)。 |
| [`.agents/skills/openwiki/commands/observe.md`](../.agents/skills/openwiki/commands/observe.md) | observe 模式——向 `openwiki/experience/` 追加一条值得技能化的模式候选。被每次 finalizer 运行排除；绝不触发 wiki 运行。 |
| [`.agents/skills/openwiki/commands/distill.md`](../.agents/skills/openwiki/commands/distill.md) | distill 模式——读取 `openwiki/experience/candidates/`，将反复出现的模式对照 `openwiki/experience/decisions.md` 归组，并提出技能供人工批准。 |
| [`scripts/bin.cjs`](../scripts/bin.cjs) | `wiki` CLI：`wiki view`（浏览器预览）、`wiki install` / `wiki uninstall`。 |
| [`scripts/install.cjs`](../scripts/install.cjs) | `wiki install` 背后的安装器：符号链接策略与按宿主路由的会话通知。见 [wiki CLI](install-and-cli.md)。 |
| [`scripts/hooks/`](../scripts/hooks) | `wiki-context.cjs`——共享的 `wikiNotice()` 检测（当前目录有 `openwiki/` 且含 `.md` 时返回提醒文本）。安装器把这个函数内联进为各宿主生成的通知工件；生成工件不按路径引用本目录的任何脚本。 |
| [`view/`](../view/src) | `wiki view` 背后的浏览器预览——见 [wiki view](view-preview.md)。 |
| [`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py) | 一次运行的 Step 2 `--snapshot`（迁移 + 正文哈希状态 + claims 预检 `--issues`）与 Step 3b finalize（索引、链接校验、mermaid lint、claims 对账、`generated` 溯源），外加 `claims-submit`。幂等且从不删除内容；由 `scripts/test_finalize.py` 测试。 |
| [`README.md`](../README.md) | 面向人的安装与使用指南。 |

Agent 行为的唯一事实来源是 `.agents/skills/openwiki/SKILL.md`；它是唯一的 agent 定义，在所有
宿主间完全一致。

> **仓库输出模式。** 零依赖的近似实现（sqlite3 claims 台账、结构化 mermaid lint、plan-json 页面
> 队列），以及本项目刻意不覆盖的内容（个人输出模式、交互式聊天、安装器矩阵），见
> [范围](../README.md#范围)。

## 安装与运行

**所有宿主（npm，全局安装）：**
```
npm install -g agent-is-openwiki
wiki install claude     # claude | pi | codex | opencode | other；默认 other，没有 all
```
`wiki install` 在目标宿主**私有**的 skill 目录里创建两条符号链接（`openwiki` 与 `openwiki-terms`），
指向安装包内的两个技能目录，并为四个真实宿主各路由一个**会话启动 wiki 通知**：claude 写入 `~/.claude/settings.json` 的
`hooks.SessionStart`，pi 写入 `~/.pi/agent/extensions/openwiki-wiki-context.ts`，codex 写入
`~/.codex/hooks/openwiki-wiki.json`，opencode 写入
`~/.config/opencode/plugins/openwiki-wiki-context.ts`。`other` 只做符号链接（共享的
`~/.agents/skills` 目录），不带通知。通知仅注入提醒，绝不自行触发模型运行；生成的宿主工件把检测
函数内联其中，不含任何绝对路径。`wiki uninstall` 只移除本包创建的内容。在目标仓库根目录，请求你的
agent 记录或刷新 wiki；技能在该请求上触发。没有斜杠命令，也没有插件通道。`wiki view openwiki`
在浏览器中预览结果。

**手动复制（备选）：** 不跑安装器时，可把 `.agents/skills/openwiki/` 整个目录复制到目标宿主私有的
skill 目录（repo 级或 `$HOME` 级均可）：`~/.claude/skills/`、`~/.pi/agent/skills/`、
`~/.codex/skills/`、`~/.config/opencode/skills/`，或通用的 `~/.agents/skills/`——SKILL.md 的
observe 探针按同一份目录清单定位技能。技能目录本身就是完整安装，无需再复制别的文件。

完整的安装变体与通知路由见 [README](../README.md) 与 [wiki CLI](install-and-cli.md)。

## 如何调用它

没有斜杠命令。技能按请求的措辞路由：

| 请求 | 模式 |
|---|---|
| "记录 / 刷新 wiki" | **自动路由**：已有 `openwiki/` → update，否则 → init。 |
| "从零构建 wiki" | init——全新生成，不保留既有页面。 |
| "更新 wiki" | update——只精准刷新自上次运行以来受变更影响的页面。 |
| "更新 wiki，<指令>" | 同上，外加一条附加指令并入本次运行。 |
| "记录 / 观察 / 捕获 <你观察到的东西>" | observe 模式——向 `openwiki/experience/` 追加一条候选模式，仅限会话内。绝不触发 wiki 运行。 |
| "distill / 把模式提升为技能" | distill 模式——从 `openwiki/experience/candidates/` 归组反复出现的模式，并提出技能供人工批准与撰写。 |
| "记一下这个词 / 术语表"、"记一下这个决定" | 由 `openwiki-terms` 技能处理——写 `openwiki/glossary.md` 或 `openwiki/decisions/`，不触发 wiki 运行。 |

`init` 与 `update` 是核心区分：**init** 从零构建结构；**update** 有意保守——对照上次运行做
diff，只编辑变更触及的部分，且在没有任何相关变更时合法地成为 **no-op**。`observe` 与
`distill` 是另一条独立轨道：它们写入 [经验层](experience-layer.md)，而每次 wiki 运行都会排除
它，那里面的内容永远不会被重新生成。一次 wiki 运行究竟如何执行，见
[架构](architecture.md)。

## 接下来去哪

- **[架构](architecture.md)**——一次运行的端到端执行：跨四个宿主的单一 agent 定义、路由 +
  六步生命周期（no-op 检查 → git 证据 → snapshot → planner/worker → finalize → 元数据）、
  claims 对账、幂等性、逐页 worker 与根文件接线。
- **[wiki CLI](install-and-cli.md)**——`wiki` CLI：安装目标、符号链接策略与各宿主的会话启动
  通知。
- **[wiki view](view-preview.md)**——`wiki view` 背后的浏览器预览：关系图、实时重载、搜索与
  类型过滤。
- **[经验层](experience-layer.md)**——不断累积的 `openwiki/experience/` 子树：observe 模式写
  入它、distill 模式从中提议技能，以及它为何豁免于每次 wiki 生成运行。
- **[术语表与决策记录](glossary-and-decisions.md)**——两个手写区：`glossary.md` 与
  `decisions/` 的格式、`openwiki-terms` 技能如何写它们，以及为什么每次生成运行都跳过它们。
- **[范围](../README.md#范围)**——哪些内容从参考源逐字复用、哪些为这些 harness 改写，以及
  原因。

## 修改本仓库

- **agent 的行为** → 编辑 [`SKILL.md`](../.agents/skills/openwiki/SKILL.md)，这唯一的一份定义。
  保持复现的系统提示忠实于参考源；明确标注 harness 适配（参考源以 `[adapted]` 标注）。
- **打包 / 版本** → [`package.json`](../package.json)（任何会发布到安装器的变更都要 bump
  `version`——它是仓库里唯一的版本字符串，finalizer 的 `VERSION` 常量由
  `scripts/test_finalize.py` 钉死在它上）；`npm run build` 编译 `view/`，`npm test` 运行
  finalizer 测试。
- **编辑提示词** → 在同一次变更里更新 `SKILL.md` 与 README 的
  [范围](../README.md#范围) 小节；提示词就在这里直接编辑。
  - **finalizer 逻辑** → [`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py)。技能
  在 [`.agents/skills/openwiki/scripts/`](../.agents/skills/openwiki/scripts/) 附带一份完全相同
  的孪生副本，安装后的技能运行因此能拿到 Step 3b；`python3 scripts/test_finalize.py` 在两者
  漂移时报错——两边都要更新。
  [`.github/workflows/tests.yml`](../.github/workflows/tests.yml) 在每次 push 与 pull request
  上运行该守卫；引用已删除 `hooks/` 目录的 "Auto-run gate tests" CI 步骤已在 7b0d57a 移除，
  现在工作流只运行 `scripts/test_finalize.py`。
- **Step 3b 脚本查找** → [`SKILL.md`](../.agents/skills/openwiki/SKILL.md) 中的探针阶梯。每当出
  现新的安装布局，就在那里加一条路径。
