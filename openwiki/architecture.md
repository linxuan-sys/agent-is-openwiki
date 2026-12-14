---
type: 架构总览
title: 架构 —— 一次运行如何执行
description: agent-is-openwiki 一次运行背后的执行契约 —— 模式路由、git 证据/快照/系统提示词/finalize/元数据生命周期、Claims 对账、幂等性、根智能体文件行为、提示词溯源，以及为什么没有任何 pass 会在体验层内部写入、而根索引仍然链接到它。
tags: [openwiki-cc, agent-port, agent-is-openwiki]
generated: { by: "group/free[1m]", at: 2026-12-14T10:24:43Z }
---

# 架构 —— 一次运行如何执行

这个包没有自己的运行时。它的"架构"是编码在智能体定义中的**执行契约**：宿主模型在写
文档之前、期间、之后必须做什么、按什么顺序做。本页描述该契约，以及它如何被打包 —— 作为
npm 包 `agent-is-openwiki`（[wiki CLI](install-and-cli.md)）—— 提供给四个宿主。

如果还没读过 [quickstart.md](quickstart.md)，请从那里开始；本页是深入剖析。

## 四个宿主，一份智能体定义

智能体只写一次。[`SKILL.md`](../.agents/skills/openwiki/SKILL.md) 是所有宿主唯一的权威
定义；`wiki install <host>` 把技能目录（`openwiki`）建一条符号链接
进宿主私有的 skill 目录（claude → `~/.claude/skills/`、pi → `~/.pi/agent/skills/`、
codex → `~/.codex/skills/`、opencode → `~/.config/opencode/skills/`），`other` 走共享的
`~/.agents/skills`（通用跨智能体目录，也是默认安装目标）。宿主各自发现自己 skill 目录里的
`SKILL.md` 并从那里运行校验器（pi 额外得到一个会话上下文扩展 —— 见
[wiki CLI](install-and-cli.md)）。没有第二份拷贝，也没有按宿主分叉的版本；技能正文只有中文
一份，不存在需要同步的英文版；过去承载重复副本的斜杠命令与插件布局已经移除。

| | opencode / Claude Code / 装了子智能体扩展的 Pi | Codex / 默认 Pi |
|---|---|---|
| 页面写入 | 每个计划页面一个**子智能体**，各自运行在自己有界的上下文里 | 编排者在同一 worker 纪律下逐页写入（没有子智能体工具） |

其余差异与派发无关：所有宿主都在真实仓库路径上用原生读/编辑/shell 工具（Codex 的写入走
`apply_patch`），也都由自然语言请求（"update the openwiki docs"）触发技能。

这个派发差异是各宿主真正分叉的**唯一**之处，而且它*在 `SKILL.md` 内部*以宿主条件段落的
形式表达，而不是拆成多个文件 —— 宿主有子智能体工具时用子智能体派发（opencode/Claude
Code 的 Task 工具，或装了子智能体扩展的 Pi），否则顺序写入（Codex 与默认 Pi 没有子智能体
工具，编排者在同一 worker 纪律下逐页写）。两种情况下每页 worker 的提示词文本完全相同。
保持单一文件才使这成为可能。

`SKILL.md` 把规划器 + 每页 worker 的提示词作为交付物（在此直接编辑；本项目独立维护），
装置适配以 `[adapted]` 内联标注：(a) DeepAgents 的虚拟文件系统 → 宿主在真实路径上的原生
文件工具；(b) 参考实现的持久页面任务队列 → 持久化到仓库根的 `.openwiki-plan.json` 加上
每页一个宿主子智能体（无子智能体工具的宿主上顺序写入）；(c) 参考实现的 prepare/finalize
装置 → Step 2 的 `--snapshot` 与 Step 3b；(d) 参考实现的 Claims 提交 MCP 工具 → 同一个
python 脚本的 `claims-submit` 子命令，稀疏决策语义完全一致。

## 模式路由

在任何工作开始之前先解析模式：

- `init` → 从零构建（即使 `openwiki/` 已存在也全新生成 —— 现有页面不被保留）。
- `update` → 维护遍（检视现有文档，做外科手术式编辑；无事可做时 `pages: []` 是合法计划）。
- **observe** → 把一个值得记录的模式记入 `openwiki/experience/`（即
  [体验层](experience-layer.md)），遵循
  [`commands/observe.md`](../.agents/skills/openwiki/commands/observe.md)。
- **distill** → 把体验层中反复出现的模式提升为候选技能，遵循
  [`commands/distill.md`](../.agents/skills/openwiki/commands/distill.md)。
- **empty** → 自动路由：`test -d openwiki && echo update || echo init`。

开头的 `init`/`update` 词元选择模式；其余文本成为追加到本次运行的**附加用户指令**。当
用户规划上下文点名文件或页面、或以其他方式限定范围时，那是一条硬性的**限定范围更新指令**：
保留无关页面和现有信息架构；只调度被直接请求的页面，以及真正受影响的交叉引用或导航。没有
斜杠命令 —— 模式由请求的措辞选择，或由 `openwiki/` 是否存在自动检测。

## 运行生命周期（六步）

`SKILL.md` 在所有宿主上驱动模型走过一个固定序列。

**Step 0 —— 运行前空转检查**（仅 update 模式，且仅当没有给出附加指令时）。对应参考实现的
`getUpdateNoopStatus` / `shouldCheckUpdateNoop`：当没有相关变更时跳过模型工作。读取
`openwiki/.last-update.json`；若其中有 `gitHead`，则**同时**满足以下两条才跳过本次运行：
- `git status --short` 在去掉 `openwiki/.last-update.json` 自身、`openwiki/glossary.md`、
  `openwiki/decisions/` 之下、`openwiki/experience/` 之下，以及仓库根的 `.openwiki-run.json`、
  `.openwiki-plan.json`、`.openwiki-claims.db` 之后为空 —— 体验子树由 observe 模式累积，
  `glossary.md` 与 `decisions/` 由人[手写](glossary-and-decisions.md)，
  三者都不是派生自仓库证据；三个根状态文件是工具自己的，仓库设不设 `.gitignore` 都不该由它们
  触发一次运行（否则空转检查在未忽略它们的仓库里永远失效）；
- `HEAD == gitHead`，**或** `gitHead..HEAD` 中的每条路径都在 `openwiki/` 之下或属于上面那组
  豁免路径（仓库根三个状态文件）—— 没把它们写进 `.gitignore` 的仓库会把它们一起提交，
  不豁免的话首次提交后的下一次运行会被误判成有变更。

没有记录 `gitHead` 时，跳过此检查，运行继续。当检查跳过运行时，本次运行仍会刷新
`.last-update.json` 里的 `updatedAt`（参考实现的行为 —— 一次空转 update 依然意味着
OpenWiki 跑过），使新鲜度检查反映真实的上次运行。

**Step 1 —— 采集更新上下文**（任何写入之前；全部 `git --no-pager`，全部只读）。总是执行
`rev-parse HEAD` 和 `status --short`。带 `gitHead` 的 update 还要 `diff --name-only
gitHead..HEAD` 加 `log gitHead..HEAD` 用于定向 —— 变更路径列表就是规划器的更新窗口。组装
交给规划者的摘要时，先剔掉同样那组非证据路径（`.last-update.json`、`glossary.md`、
`decisions/` 下、`experience/` 下，以及仓库根的 `.openwiki-run.json`、`.openwiki-plan.json`、
`.openwiki-claims.db`）：它们留在摘要里只会让规划者以为那些文件也要重写。init、
或没有先前元数据的 update，则改为 `log --max-count=20`。历史是一门纪律，不是规定的固定
文本块。`.openwikiignore` 检查选择 git 历史/发现式提示词变体，并为整次运行设定读取边界。
收尾的结构化整理同样在边界内，且规则在**每一层目录**上生效：`_walk_dirs` 逐级检查
`_ignore_hit`（模式只从仓库根读一次，不会去子目录找第二份 `.openwikiignore`），
`markdown_files`、`_has_real_markdown` 与 `render_index` 都跳过命中的文件与目录；文件与
目录的符号链接也一律视为不可见。所以被排除的路径不会被迁移 front matter、盖章、进索引或
被标注，被忽略的目录也不会得到索引或被父索引链接。

若工作目录**不是 git 仓库**，技能只用 `git init -q` 建立基线，此外什么也不做：从不暂存、
从不提交 —— 暂存和提交属于用户，与参考实现完全一致。首次运行因此不记录 `gitHead`（HEAD
未诞生）；用户自己提交之后的第一次运行建立基线。绝不退回按时间戳猜测。若 `git` 本身不可用，
运行直接停止，而不是在无基线的情况下写 wiki。

**Step 1 还解析输出语言**：用户为本次运行明确请求的语言，否则用户日常对话所用的语言（默认
值 —— 绝不因代码是英文而退回英文），否则 `openwiki/.last-update.json` 的 `language` 字段，
否则 `en` —— 任何合法 BCP-47 标签。解析值在 Step 4 写回，供后续运行继承。

**Step 2 —— 准备 wiki**（迁移 + 溯源快照，先于任何写入）。校验器由 11 个候选路径的探针
梯子定位：仓库自己的 `scripts/openwiki-finalize.py` 优先，然后是五个宿主的仓库级私有目录
（`.claude/skills/openwiki/scripts`、`.agents/skills/openwiki/scripts`、
`.codex/skills/openwiki/scripts`、`.pi/agent/skills/openwiki/scripts`、
`.config/opencode/skills/openwiki/scripts`），再是五个 `$HOME` 等价物 —— 逐个探
`--snapshot` 标志，停在第一个有的。一台机器可能装着多个不同版本的安装（比如手抄进
`~/.agents` 的技能挨着插件）；只有探针能区分。然后：

```bash
python3 <finalizer> --snapshot openwiki
```

为缺少 OKF front matter 的页面回填之（推断字段标注 `openwiki_generated: true`，供之后的
运行升级；字段识别只认列 0 的顶层键，嵌套映射里的同名 `generated:`/`title:` 不会被当作
顶层字段提升或覆盖），并维护仓库根的 `.openwiki-run.json`：每个概念页的正文哈希（去掉 front matter
后正文的 SHA-256）及其当前的 `generated` 事件。它是**滚动基线** —— 上一次收尾写回的哈希
就是本轮起点，所以基线已存在时快照不覆盖它（覆盖会抹掉上次运行之后的手工改动，收尾就再也
看不见），只有基线缺失时才建立它；wiki 目录还不存在时（init 的第一步）写一份空基线，
否则收尾无状态可比，worker 之后写出的每一页都拿不到 `generated` 戳。快照模式还会刷新
每条 Claim 证据引用背后的源文件哈希 —— 读不到的源保留上一次记录的基线，而不是丢掉该行
（丢掉会把相关 Claim 从 `stale` 降级成"无法核实"，恰好掩盖门禁要抓的变更）；并且一次
**claims 预检**（`python3 <finalizer> --issues`）把过期的 Claim 暴露给规划器。

**Step 3 —— 先规划，再写页面。** 编排者首先扮演**规划器**（参考实现的
`createRepositoryPlannerPrompt`）：探索仓库，设计最小而完整的信息架构（层级路径、用于
导航的 `relatedPages`、init 时必须有 quickstart、update 无事可做时允许 `pages: []`），
并把计划 —— 每页的路径、标题、目的、seedPaths、relatedPages、指令 —— 写入仓库根的
`.openwiki-plan.json`，使被中断的运行可以从中恢复。规划器提示词被告知绝不在
`/openwiki/experience/` 下规划页面：该子树是[体验层](experience-layer.md)，由它自己的
模式写入而非由一次运行写入，包含它的计划会把一个页面交给 Phase 2 worker 按仓库证据重写
—— 恰是该层被设计豁免的重生成。同一段提示词也禁止把 `openwiki/glossary.md` 与
`openwiki/decisions/` 放进计划：它们是手写区，格式与归属见
[术语表与决策记录](glossary-and-decisions.md)。

每页的**基线**来自 `.openwiki-run.json` 记录的 `generated.at`：已被一次合并进来的部分
更新推进过的页面，不会再因基线处或之前的变更被重生成；只有当基线之后的变更、当前的
Claims issue、语言重写、导航变更或跨页一致性需要工作时才被调度。基线以来的提交信息是
去哪里看的线索；当前代码仍然是证据。

然后每个计划页面一个**页面 worker**（参考实现的 `createRepositoryPagePrompt`），每个
worker 只拿到自己的计划条目：update worker 先读当前页面，只改仓库证据要求的那些；每个
worker 恰好写一页，此外不拥有任何东西。

每个页面必须以合法的 OKF v0.2 概念 front matter 开头（`type` 必填；`title`、
`description`、`tags` 建议）。代码只在页面完全没有 front matter 时兜底派生 `type` 与
`title` 两个字段 —— 不猜 `description`：参考实现明确写过"代码猜出来的 description 通常
很差"，所以宁可空着让 worker 写。worker 不得手工撰写 `generated`、`verified`、`sources`、
`timestamp` 或 OpenWiki 控制字段 —— 那些归 OpenWiki 所有。旧 v0.3.3 移植版的
skeleton-critic 与 QA-verifier 子智能体波次已经移除：参考实现删除了这两个子系统，每页
worker 模型取而代之。**图示纪律**如今来自参考实现的共享提示词块：当运行时流程、生命周期、
数据模型或分支控制流用图更清楚时，页面嵌入一个 Mermaid 围栏（`sequenceDiagram` /
`stateDiagram-v2` / `erDiagram` / `flowchart`），以检视过的源码为据。断链与 mermaid
修复循环是本移植自己的 `[adapted]` 增补：发现 `openwiki: broken internal link` 或
`openwiki: mermaid parse failed` 注释的 worker 修复目标或围栏并删除该注释。

**Claims 对账现在在范围内**（上面的适配 (d)）。写完页面后，worker 运行：

```bash
python3 <finalizer> claims-submit <page-id> <payload.json>
```

其中 `<page-id>` 是相对 `openwiki/` 去掉 `.md` 的页面路径，账本键就是这条路径原样
（`page_id_for` 保留斜杠、不转义下划线，与技能告诉 worker 传的值一致）；稀疏 payload 只
携带编辑所要求的决策：`confirmedClaimIds` 用于复核过的 issue Claim，`claims` 用于修订或
新增命题（`evidence` 必须是 JSON 数组，每项为规范的 `repo://` URI，可带 `#L20-L48` 行
范围；裸路径或字符串会被拒绝），`retractedClaimIds` 用于撤销的命题。账本是仓库根的
`.openwiki-claims.db`（sqlite3，标准库）；wiki 目录不存在时命令报 `no such wiki
directory`，而不是让 sqlite 在错误位置静默建出一个空账本。Claims 捕获 wiki 所依赖的、
依赖源码的实质性命题 —— 职责、流程、不变量、边界 —— 使后续运行能发现其下的证据已经移动。

**Step 3b —— finalize（确定性，无模型参与）。** 以 finalize 模式运行
[`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py)：
```bash
python3 <Step 2 的路径> openwiki --actor <你正在运行所用的模型>
```
重新生成每个目录的 `index.md`（根目录带 `okf_version: "0.2"`；目录里最后一页被删掉时，
它生成的 `index.md` 被删除而不是留着指向死页 —— 根索引例外，重写为空索引 —— 并打印
`removed orphaned index`，因为 `index.md` 是保留文件、`pass_links` 从不检查它，不删的话
那条死链会活过每一次运行），用 HTML 注释标注断开的
内部链接而不是删除任何东西（判定规则集与参考实现对齐：图片 `![]()` 与写在行内代码里的链接
不校验；同文件 `#锚点` 校验、`#L10-L20` 行锚点不校验；`/` 开头的根绝对链接判错；`../`
越过仓库根判错；锚点 slug 保留组合标记，例如分解重音与 `é` 等价），对每个 ```mermaid 围栏做
结构化 lint（行尾悬空的箭头也算坏围栏）（失败的围栏降级为 ```text 并附修复注释；围栏解析
本身要求闭合围栏与开启者同字符、run 不短于开启者、且其后无 info string，所以
`derive_title` 与 `headings` 都跳过围栏内的行），将 Claim 证据与 Step 2 的
源哈希对账（过期 Claim 在页面中得到修复注释、账本中 `status: stale`；复核后未变的证据恢复
`current`，对应注释由收尾清除；被 `claims-submit` 撤回而删除行的 Claim 留下的孤儿注释也
一并清掉，即使该页已没有任何 Claim 行 —— 无行早退分支同样清理，注释归门禁所有；证据文件
读不出来时记为 `evidence file unreadable: <path>` 问题而非静默跳过；`claims-submit` 提交
时就把证据源哈希记进账本，不必等下一次快照），然后对账 **generated 溯源**：
本次运行正文有变的页面被盖 `generated: { by: <actor>, at: <now> }` 戳并去掉任何遗留的
`timestamp`；未变的页面保持（或恢复为）原有戳。最后它把本轮结束时的正文哈希写回
`.openwiki-run.json`，总是以退出码 0 退出，从不删除内容。**没有基线就不盖戳**：`.openwiki-run.json` 缺失时（只跑了收尾而没
先跑 Step 2）provenance 整段跳过并打印 `provenance skipped — no snapshot state`，一个
front matter 字段都不写 —— 没有基线就没有证据说哪页变了，猜等于把每页的 `generated.at`
刷成当前运行的时间（`TestIdempotence.test_bare_finalize_without_snapshot_keeps_stamps_and_bodies`
等三个用例钉住）。滚动基线让顺序不再敏感：改完直接收尾、或收尾前又跑了一次快照，都能看见
改动并盖戳（`TestIdempotence.test_hand_edit_before_a_bare_finalize_is_stamped` 与
`test_snapshot_after_the_edit_keeps_the_rolling_baseline` 钉住）；重复收尾是零改动的空转
（`test_second_bare_finalize_is_a_no_op`）。唯一需要顺序的是第一次运行 —— 那时还没有基线。它按契约幂等 —— 不改变任何页面正文的
运行让每个 wiki 文件字节级不变 —— 否则一次空转的 `update` 会搅动文件并击穿下文描述的门。

它输出的第一行，在包括提前返回在内的每次运行中，都是这份拷贝自己的版本号：

```
openwiki-finalize: version 0.10.0
```

这行存在是因为脚本从上面 11 个候选路径解析，其中任何一个都可能装着 marketplace 安装、
手工拷贝的目录、或指向某个 checkout 的符号链接 —— 一份过期拷贝在其输出中与一份新拷贝无
从区分。已经有三起独立事故是过期的校验器静默做错事；最糟的一次重生成了一份手工撰写的
`openwiki/experience/index.md`，并在一个完全没有 `EXCLUDED_DIRS` 的旧版本上盖了戳。
`VERSION` 被 `TestVersionBanner` 钉在 `package.json` 上，因此它报告的数字就是用户据以
安装的那个。没有任何东西解析这个脚本的 stdout，所以这个横幅毫无成本。收尾末尾的改动清单
（`  + <path>`）对同一页去重：一页在多个 pass 里都改过，也只打印一次。

**Step 4 —— 持久化元数据。** 在**每次**完成的运行上写 `openwiki/.last-update.json`，
包括空转（参考实现的行为）：
```json
{ "updatedAt": "<ISO 8601>", "command": "init|update", "gitHead": "<git rev-parse HEAD>", "model": "<model id>", "language": "<resolved language>", "status": "complete" }
```
`status` 是参考实现的 `UpdateRunStatus`（`complete` | `interrupted`）。本移植总是写
`complete`：它无法在中断中途持久化元数据，因此被中断的运行让先前的文件原样不动，下一次
update 在脏树上重跑 —— `interrupted` 的保守等价物。持久化的 `.openwiki-plan.json` 加上
Claims 账本让一次恢复的运行跳过正文和证据都已是最新的页面。完成的运行删除
`.openwiki-plan.json`。

## 幂等性与状态

几个相互独立的机制让重跑既便宜又诚实：

- **正文哈希快照（Steps 2/3b）** —— 每页的 SHA-256 决定其 `generated` 戳是否前进。未变的
  正文保持（或恢复为）原有戳，因此连续第二次全量运行让每个 wiki 文件字节级不变。快照缺失
  时这条推理链断掉，所以 provenance 宁可不写：缺基线就不盖任何戳（参考实现把 prepare 与
  finalize 放在同一次调用里，永远有基线；拆成两条命令后才需要这道守卫）。只有
  `.last-update.json` 在空转时按设计刷新时间戳 —— 而且门关心的树哈希不含它。
- 状态文件是**原子写**的（`_write_atomic`：先写 `.tmp` 再 `os.replace`），所以写到一半
  断电不可能留下半截基线 —— 坏基线只可能来自人手改。真坏掉时 `--snapshot` 重建基线并打印
  `baseline unreadable (...), rebuilt`；账本打不开时收尾打印
  `claims ledger unreadable (...); claim check skipped` —— 两者都不静默，静默会让人以为
  已经盖过戳、已经核对过命题。
- **`.last-update.json` 里的 `gitHead`** —— 下一次 `update` 据以 diff 的提交。这单个
  文件取代了参考 OpenWiki 的 SQLite checkpointer；持久的崩溃恢复被有意放弃，在这些宿主
  上并不必要。这唯一的变更路径窗口喂给规划器，规划器应用来自 `.openwiki-run.json` 的每页
  基线，使已更新的页面不被重生成。
- **Claims 账本（`.openwiki-claims.db`）** —— 每页带 `repo://` 证据 URI 的实质性命题。
  快照模式刷新源哈希；`--issues` 暴露过期的；finalize 模式在页面中标注它们；所属页面的
  下一个 worker 确认、修订或撤销每一条。一个悄悄不再为真的命题正是它要堵住的失败模式。
- **`openwiki-finalize.py` 里的非证据区排除** —— 两道声明在模块层：`EXCLUDED_DIRS =
  {"experience", "decisions"}`（按任意深度的目录名匹配）与 `EXCLUDED_FILES =
  {"glossary.md"}`（只在 wiki 根生效，由 `_excluded_page(path, wiki)` 判定，所以
  `concepts/glossary.md` 仍是普通页，会被正常回填与盖戳）。每个 pass（front matter 回填、
  索引生成、链接标注、溯源盖戳）都经由助手 `_iter_dirs` 触及文件系统，而它拒绝进入
  `EXCLUDED_DIRS`，于是[体验层](experience-layer.md)与 `decisions/` 一次性从四个 pass 中
  消失；文件级排除则要每个 pass 各自调一次 `_excluded_page`。为使每个确定性 pass 不在
  体验层**内部**写入任何东西，还需要第二道检查 —— `render_index` 在构建父索引时显式跳过
  `EXCLUDED_DIRS`：`_iter_dirs` 会先产出自己的实参*再*过滤，因此没有第二道检查的话
  `_has_real_markdown(directory, wiki)` 会报告被排除目录内存在真实页面，每个父索引都会
  直连进该层。两道检查都在位时，这些区域永远不会在其内部得到索引写入、正文哈希条目、
  盖戳的 `generated` 字段或回填的 front matter 块。它们由自己的写入者拥有（体验层是
  observe 模式，术语表与决策记录是手写区），而非由一次 wiki 运行，
  所以那套机制永远不该碰它们。

  唯一有意为之的例外是导航（OW-9）。不在层内写入是不变量；让层*不可达*则是该不变量的
  副作用。一个跨运行累积而没有任何东西链接到它的知识库，是一个没人读的知识库，所以
  `render_index` 恰好发出固定的导航条目 —— 仅限根索引，且仅当目标真的存在：
  `- [Experience](experience/index.md)` 要求该 `index.md` 在且目录里有真实页面；
  `- [术语表](glossary.md)` 要求这个被排除的文件在；`decisions/` 则要求人手写的
  `decisions/index.md` 在。条件都承重：`pass_links` 紧跟在 `pass_indexes` 之后运行，
  因此链接到缺失的目标会在同一次运行中把根索引标注为断链；而只有索引的空壳会宣传一个
  背后空无一物的层。*嵌套的* `experience/` 正是排除机制要抓的事故，保持不被链接 ——
  `report_excluded_dirs` 会转而对它告警。

## 可写范围（硬约束）

`SKILL.md` 开头紧跟语言那句写死了这条，一次运行只写
`openwiki/` 下由本次运行生成或更新的页面与 `index.md`、`openwiki/.last-update.json`，以及
仓库根的 `.openwiki-run.json`、`.openwiki-plan.json`、`.openwiki-claims.db`。源码、测试、
构建与包配置、`README`、`AGENTS.md` / `CLAUDE.md`、`.gitignore`、`.openwikiignore`、CI 与
钩子配置、以及 `openwiki/glossary.md` 与 `openwiki/decisions/` 全部只读；暂存、提交、推送、
建分支、删除文件同样禁止，唯一例外是工作目录不是 git 仓库时跑一次 `git init -q`。

这条只在开头写一遍，别处不重复：重复的禁令会让后来改技能的人不知道该改哪一处。理由不是礼貌，是可验证性：wiki 的证据链要求"页面说的每件事都能在只读的源码里指出来"，一旦
运行顺手改了代码，同一份证据既是被描述的对象又是被修改的对象，幂等与 claims 对账都失去意义；
而提交权属于用户，脚本与技能都不越界。要把文档写对却需要改代码时，运行停下报告缺什么，而不是
先改了再说。

## 根智能体文件接线

参考仓库的提示词不带安全章节 —— 它由本项目不具备的装置工具强制 —— 所以技能在 worker
提示词里带上自己的 `[adapted]` 行：一次运行**不**读秘密（`.env`、密钥、凭据），也**不**
创建或编辑智能体指令文件（`AGENTS.md`、`CLAUDE.md`）。`openwiki/INSTRUCTIONS.md`（若
存在）是用户撰写的仓库简报：规划器把它读作范围和优先级，并在正常运行中从不改写它 ——
并且它像 `index.md` 和 `log.md` 一样，被排除在概念 front matter、索引条目和溯源之外。
如果某仓库的智能体指令已经引用了 OpenWiki，一次运行让那些引用保持准确，但除非明确要求
否则不编辑它们。

## 通过会话结束钩子自动运行（已移除）

仓库本地的门（`hooks/openwiki-gate.sh` 加 CC/Codex/opencode 的钩子接线）已被移除：
维护者禁止后台自动更新。wiki 运行只在用户明确请求时发生；技能内的 Step 0 空转检查仍然会
跳过未变的树。

## 提示词溯源（漂移跟踪已移除）

本项目独立维护。漂移锁、轮询脚本和每周 CI 任务已被移除：本仓库中的提示词就是交付物，
直接在此编辑。本项目刻意不覆盖的内容记录在 [README 的「范围」
章节](../README.md#范围)：个人 wiki 输出模式及其 OAuth 连接器、交互式聊天、以及编码
智能体安装器矩阵（本技能正是其替代分发方式）。

## 无头 / CI

对于非交互式运行，给智能体一个 workspace-write 沙箱和非交互式审批，使其能运行只读 git
命令并在 `openwiki/` 下写入，例如：

```bash
codex exec --sandbox workspace-write --ask-for-approval never "run the openwiki skill: update the docs"
```

技能需要：只读 git（`status`/`log`/`diff`/`rev-parse`/`show`/`blame`）、用于发现和快照的
`find`/`sha256sum`/`rg`、用于校验器和 Claims 账本的 `python3`，以及限定在 `openwiki/`
加三个根状态文件（`.openwiki-run.json`、`.openwiki-plan.json`、`.openwiki-claims.db`）
的写入 —— `AGENTS.md` / `CLAUDE.md` 被有意排除，因为 worker 提示词已经在正常运行期间
禁止写它们。

## 与上游参考实现的刻意差异

上游是 TypeScript 单仓库（`langchain-ai/openwiki`）。本包是智能体技能，没有自己的运行时，
所以有些契约必须换一种实现，而不是照抄。下列差异是刻意的，改动前先读这一节：

| 差异 | 上游做法 | 本包做法 | 原因 |
|---|---|---|---|
| 手写区 | 无 | `experience/`、`decisions/`、`glossary.md` 不生成、不迁移、不进索引、不算证据 | 这些内容不是从仓库证据推导的，模型重写只会毁掉人写的东西 |
| 读取边界 | 无 | `.openwikiignore`，规划与收尾都遵守 | 大型生成物、vendor 目录不该进 wiki，也不该被回填 front matter |
| Claims | 投影到 front matter `verified`/`sources`，durable 事件比对 | sqlite 账本 `.openwiki-claims.db` + 页尾 HTML 注释 | 页正文是给人看的；把核对状态写进正文会污染 diff |
| 运行状态 | `openwiki/.run.json`，zod strict，含 runId/phase/plan/快照 | 仓库根 `.openwiki-run.json`，扁平数组；坏基线重建而不是拒绝 | 断点续跑的价值低于"一次坏状态把 wiki 永久卡死"的风险 |
| mermaid 校验 | 真实 mermaid 解析器（需要 JS 运行时） | 结构 lint：类型白名单、括号平衡、悬空边、sequence 箭头 | 技能里没有 JS 运行时；lint 只降级明显坏掉的围栏，宁可漏判也不误降级 |
| 索引形态 | `# Files` / `# Directories` 分组，目录恒列，文件带 description | 单列表，目录里要有真实页面才列，不渲染 description | 目录条目指向不存在的页面比缺一行更糟 |
| 失败语义 | fail-closed：状态损坏、写失败都中断 | fail-soft：读/写失败打印跳过，顶层异常 exit 0 | 文档运行不该因为一页只读文件而整体失败；代价是异常会藏在输出里 |
| 断链标记 | 插在失败行之前，带修复指引 | 插在失败行之后，文案更短；strip 只处理围栏外 | 标记是幂等契约的一部分，位置改变会重写每一页 |
| 空 actor | 抛错 | 回退 `openwiki-cc` | 戳必须点名生产者，但不该让一次运行因为参数缺失而白跑 |

已经对齐上游、不再算差异的部分：链接判定（图片与行内代码不校验、同文件 `#锚点` 校验、
`#L10-L20` 行锚点跳过、仓库根绝对链接判错、`../` 钳制在仓库根内、锚点 slug 保留组合标记）、
front matter 只派生 `type` 与 `title`（不猜 description）、收尾不迁移 front matter。

## 相关页面

- [quickstart.md](quickstart.md) —— 入口、任务路由与安装。
- [install-and-cli.md](install-and-cli.md) —— `wiki` CLI：符号链接安装、会话开始通知、
  卸载。
- [view-preview.md](view-preview.md) —— `wiki view` 浏览器预览。
- [experience-layer.md](experience-layer.md) —— 累积的 `openwiki/experience/` 子树及其
  三道守卫。
- [glossary-and-decisions.md](glossary-and-decisions.md) —— 术语表与决策记录：两个手写区、
  它们的格式，以及生成运行为何跳过它们。
