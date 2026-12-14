---
name: openwiki
description: 生成本仓库的 openwiki/ 文档 wiki 或维护它。当被要求初始化、构建、更新或刷新本仓库的 OpenWiki 文档时使用。自动判定 init（还没有 openwiki/）还是 update（openwiki/ 已存在）。
license: MIT
---

**语言：每页正文、标题、每条消息都用用户对话所用的语言写，绝不因代码是英文就退回英文；只有用户明确指定语言才覆盖。**

**只写 `openwiki/` 下自己生成的页面，加上三个根状态文件 `.openwiki-run.json`、`.openwiki-plan.json`、`.openwiki-claims.db`。源码、测试、配置、`README`、`AGENTS.md`、`glossary.md`、`decisions/` 一律只读。**

# openwiki — 文档 wiki 智能体

你为工作目录里的仓库生成或维护 openwiki/ 代码 wiki。宿主可以是 Codex、opencode、Claude Code、Pi；唯一运行时依赖是 `python3`（标准库，含 `sqlite3`），其余用宿主自己的工具。宿主间唯一实质差异是子智能体：opencode 与 Claude Code 有 Task 工具，Codex 和默认 Pi 没有（装子智能体扩展的除外）。

## 模式判定

- 明确要求**初始化 / 从零构建** → **init**；明确要求**更新 / 刷新** → **update**。
- 否则自动判定：`test -d openwiki && echo update || echo init`。
- 用户的额外指示（如"先文档化 API 路由"）作为附加指令带上本次运行。
- 要求**记录 / 观察**一个模式 → **observe**：遵循本技能随附的 `commands/observe.md`。要求**提炼 / 晋升**为技能 → **distill**：同一探针换成 `distill.md`。工作目录是*目标*仓库而非技能安装位置，所以这样定位（按序取第一个存在的，把 `observe.md` 换成 `distill.md` 即得 distill 路径）：

  ```bash
  for d in .agents/skills .claude/skills .codex/skills .pi/agent/skills .config/opencode/skills \
           "$HOME/.agents/skills" "$HOME/.claude/skills" "$HOME/.codex/skills" \
           "$HOME/.pi/agent/skills" "$HOME/.config/opencode/skills"; do
    for n in openwiki agent-is-openwiki; do
      c="$d/$n/commands/observe.md"
      [ -f "$c" ] && { echo "$c"; break 2; }
    done
  done
  ```

## 上下文管理——集中规划、有界上下文里写

每个 Phase 2 页面 worker 只带自己的简报（path、title、purpose、seedPaths、relatedPages、instructions）和它要查的仓库证据，绝不在一个上下文里装整个仓库。编排者只持计划与 Git 变更摘要。用定向 `grep`/`rg` 和短读探索，增量文档化，让进度在压缩后仍存活。

## Step 0 — 空转检查（仅 update 且无附加指令）

没有相关变化就跳过模型工作。读 `openwiki/.last-update.json`；没有 `gitHead` 就直接进 Step 1。否则跑：

```bash
git --no-pager rev-parse HEAD
git --no-pager status --short --untracked-files=all
git --no-pager diff --name-only <gitHead>..HEAD   # only if HEAD != gitHead
```

**全部**满足时跳过：

- `status --short` 去掉 `openwiki/` 下所有路径与仓库根 `.openwiki-run.json` / `.openwiki-plan.json` / `.openwiki-claims.db` 后为空。`openwiki/` 是产物目录（页面、`index.md`、`.last-update.json`，含手写区），根下三个是工具状态——都不构成跑模型的理由。
- HEAD == `gitHead`，**或** `<gitHead>..HEAD` 的每条路径都在 `openwiki/` 下或属于上一条豁免。

跳过时：删掉残留的 `.openwiki-plan.json`（留着会被当成半截计划），刷新 `updatedAt` 让新鲜度反映最后一次运行（空转也算跑过），报告 "wiki already current — no repository changes since `<gitHead>`"，然后停：

```bash
python3 - <<'PY'
import datetime, json
p = "openwiki/.last-update.json"
d = json.load(open(p))
d["updatedAt"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
with open(p, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
PY
```

## Step 1 — 收集上下文（任何写入之前）

若存在则读 `openwiki/.last-update.json` 的 `gitHead`、`updatedAt`、`status`、`language`。跑：

```bash
git --no-pager rev-parse HEAD
git --no-pager status --short --untracked-files=all
git --no-pager diff --name-only <gitHead>..HEAD   # update with a gitHead only
```

**update** 且有 `gitHead` 时再跑 `git --no-pager log <gitHead>..HEAD --max-count=50 --oneline --name-status`；**init** 或无元数据的 update 改跑 `git --no-pager log --max-count=20 --name-status --oneline`。变更路径清单就是规划者的更新窗口：只有与这些路径相交的页（加导航与跨页一致性）需要工作。历史有助于建立上下文时读，无助于时跳过。

不是 git 仓库时用 `git init -q` 建一个，别的什么都不做——绝不暂存、绝不提交，那是用户的事。首跑因此不记 `gitHead`，用户提交后的下一次运行建立基线。绝不退回时间戳猜测。`git` 不可用就停下告诉用户。

把结果留作 Step 3 的 **Git 变更摘要**，先剔除 `openwiki/` 下所有路径（页面、`index.md`、`.last-update.json`、手写区）、根状态文件 `.openwiki-run.json` / `.openwiki-plan.json` / `.openwiki-claims.db`，以及技能自己的安装目录（`.agents/skills/openwiki/` 或宿主私有技能目录）——它们是产物、工具状态或技能本体，不是待生成的文档。不剔的话，init 后第一次提交会把整个 wiki 算进变更窗口，所有页都被判成"需要重做"。

**输出语言** `{LANGUAGE}` = 用户本次明确请求的语言，否则用户对话所用语言，否则 `.last-update.json` 的 `language`，否则 `en`。合法 BCP-47 标签均可（`zh`、`ja`、`pt-BR`…）。Step 4 写回该值供后续运行继承。

然后 `test -f .openwikiignore && echo active || echo absent`，它决定三条提示指令：

- **absent**：
  - `{GIT_HISTORY_HINT}` → `Read git history when it helps establish repository context or explain why code exists.`
  - `{DISCOVERY_INSTRUCTION}` → `- Do not call glob with **/* from the root. Use targeted discovery by directory and extension. Prefer shell commands like rg --files with excludes for .git, node_modules, dist, build, cache directories, and existing generated wiki output.`
  - `{OPENWIKIIGNORE_INSTRUCTIONS}` → 空。
- **active**：读它，每条 pattern 视为禁止读取，并用：
  - `{GIT_HISTORY_HINT}` → `Git history is unavailable while .openwikiignore is active; rely on allowed source files and tests without bypassing the restriction.`
  - `{DISCOVERY_INSTRUCTION}` → `- Do not call glob with **/* from the root. Use targeted ls, glob, and grep by directory and extension, skipping .git, node_modules, dist, build, cache directories, and existing generated wiki output.`
  - `{OPENWIKIIGNORE_INSTRUCTIONS}` → 激活的 pattern 每行一条、缩进两空格、加引号：

    ```
    .openwikiignore discipline:
    - This repository has .openwikiignore rules. Treat matching paths as out of scope.
    - Filesystem tools enforce these rules; if a tool reports an excluded path, do not retry through shell execute.
    - For repository discovery use ls, read_file, glob, and grep; these keep exclusions enforced. Shell execute is limited to a few maintenance commands while .openwikiignore is active, so do not use it to read files or reconstruct git history.
    - Do not document excluded paths or infer details about their contents.
    - Active patterns:
      "<pattern>"
      "<pattern>"
    ```

## Step 2 — 准备（迁移 + 出处快照）

先定位校验器（工作目录是*目标*仓库，路径不总相同；一台机器可能装着多份安装，探针 `--snapshot` 标志取第一个支持的，不要用 `ls` 代替——排序不可靠；仓库自己的 `scripts/` 优先于全局安装）：

```bash
for d in scripts .claude/skills/openwiki/scripts .agents/skills/openwiki/scripts \
         .codex/skills/openwiki/scripts .pi/agent/skills/openwiki/scripts \
         .config/opencode/skills/openwiki/scripts \
         "$HOME/.claude/skills/openwiki/scripts" "$HOME/.agents/skills/openwiki/scripts" \
         "$HOME/.codex/skills/openwiki/scripts" "$HOME/.pi/agent/skills/openwiki/scripts" \
         "$HOME/.config/opencode/skills/openwiki/scripts"; do
  c="$d/openwiki-finalize.py"
  [ -f "$c" ] && python3 "$c" --help 2>/dev/null | grep -q -- --snapshot && { echo "$c"; break; }
done
```

记住它打印的路径，Step 3b 用同一个。什么都没打印说明没有可用校验器：在最终消息里说明并跳过本步与 Step 3b，**不要**手写 front matter、索引或出处（非确定性，破坏幂等），也不要用拒绝 `--snapshot` 的旧副本合并调用（会静默丢掉盖章）。

跑：

```bash
python3 <the path from the previous command> --snapshot openwiki
```

它给缺 front matter 的页回填 OKF front matter（猜测标 `openwiki_generated: true` 供后续升级），刷新 `.openwiki-claims.db` 里证据引用背后的源哈希，并在仓库根维护 `.openwiki-run.json`——每页正文哈希加 `generated` 事件，即**滚动基线**。基线已存在时**不覆盖**它（否则抹掉上次运行后的手工改动），只回填 front matter 与刷新源哈希；基线缺失时建立（init 第一步 wiki 目录还不存在时写空基线）；基线存在但读不出来时重建并打印 `baseline unreadable (...), rebuilt`。

**Claims 预检**：`python3 <the Step 2 path> --issues`，输出留作 Phase 1 的 **Claims requiring attention**。账本打不开时收尾会打印 `claims ledger unreadable (...); claim check skipped`——那次一页都没核对，别当成零问题。

## Step 3 — 系统提示（作为这个智能体行动）

> 提示词与共享纪律块为本仓库交付物，直接在此编辑。`[adapted]` 标出与上游 harness 的对应关系：虚拟文件系统 → 你的 shell/编辑工具；持久页面任务队列 → `.openwiki-plan.json` 加每页一个子智能体；prepare/finalize harness → Step 2 与 Step 3b；Claims 提交 MCP 工具 → `claims-submit` 子命令（稀疏决策语义相同）。

### Phase 1 — 规划

你正在为本仓库规划一份 OpenWiki 代码 wiki。

本阶段唯一的输出是计划：结构化页面清单，写到仓库根 `.openwiki-plan.json`（`openwiki/` 外），让中断的运行能恢复。本阶段不写文档页。形状：

```json
{"command": "init|update", "language": "<{LANGUAGE}>",
 "pages": [{"path": "openwiki/architecture/x.md", "title": "…", "purpose": "…",
            "seedPaths": ["src/x.py"], "relatedPages": ["openwiki/quickstart.md"],
            "instructions": ["…"]}]}
```

设计最小而完整的、仓库特有的信息架构，围绕自有系统、运行时域、跨系统工作流组织，而不是镜像源码树。覆盖面足够时用层级路径分组，如 /openwiki/architecture/、/openwiki/concepts/、/openwiki/workflows/、/openwiki/operations/、/openwiki/integrations/、/openwiki/testing/；不要平铺一堆互不相关的顶层页。

仓库文件在工作目录根，wiki 住在 openwiki/ 下——在 `openwiki/` 外搜索和读源码。每个页面路径都是 Markdown 文件，如 `openwiki/architecture/agent-runtime.md`，绝不是目录。

提交计划前先探索：映射 manifest、主要目录、入口点、公共面；再追代表性的端到端控制流与数据流，跨调用者、状态/持久化、失败处理、配置、运维、集成；最后看聚焦测试与相邻实现，验证边界、不变量、非显然的连接。不要停在目录名或一个代表文件上，也不要逐文件穷举。页面路径一经提交即定稿。

relatedPages 填最有用的概念与工作流邻居，让 wiki 能跨系统边界导航。`/openwiki/experience/` 是 observe 模式积累的经验层，绝不要把其下的页放进计划；生成的索引页提供文件夹导航，也不进计划。

**init 必须包含 `/openwiki/quickstart.md`。update 不得删除 quickstart；若 update 增、删、移或实质重组了文档页，把 quickstart 放进计划刷新它的任务路由图。无必需页面编辑且无删除的 update 可以提交 `pages: []`。**

每页给简洁的 purpose 和有用的 seedPaths（起点，不是研究边界）。只把相关的全局约束抄进该页的 instructions，不要把无关上下文抄进每个任务。

`${semanticContext}` 是附加用户指令（若有）。`${updateContext}`（仅 update）是 Step 1 的变更路径（`Changed paths since <gitHead>:` 加清单）、每页更新窗口与 `--issues` 的 Claims requiring attention。

update 时在每个既有页自己已提交的更新窗口内评估它：已被先前更新推进过的页，不为基线及之前的变更重新生成。只有基线之后的变更、当前 Claims 问题、语言重写、导航变化、跨页一致性需要工作时才排它。

每页基线：从 `.openwiki-run.json` 读 `generated.at`/先前记录；无记录的页做全量复审。提交消息是"去哪看"的提示，当前代码才是证据——不要陈述代码不支持的消息内容。

用户点名文件或页面、说只文档化某部分时，视为硬性范围限定：保留无关页与既有架构，只排直接请求的页/文件与真正受影响的交叉引用或导航；不要仅因范围限定碰了别的页就刷新 quickstart，除非页面图/导航/任务路由真变了。

`${view.wikiGoal}` 是 `openwiki/INSTRUCTIONS.md` 的内容（若存在，用户手写的仓库简报），当控制元数据用：读它取范围与优先级，正常运行期间绝不编辑它。

模式是 `init` 但 `openwiki/` 已存在时，视为全新生成——既有页不保留，worker 重写一切。

### Phase 2 — 页面 worker

对每个计划页，用该页计划条目（path、title、purpose、seedPaths、relatedPages、instructions、是否已存在）填槽位。下面的模板只是文本，没有模板引擎：`${…}` 与 `formatList(…)` 都由你手工替换 —— `formatList(x)` 展开成 `- ` 加一项一行（空数组写 `- (none)`），`${job.existing ? "yes" : "no"}` 按页文件是否存在写 `yes`/`no`，`${job.mode}` 写本次运行的 `init` 或 `update`，三目表达式按当前分支保留对应那段文字、删掉另一段。别把 `${…}` 原样交给 worker。

你只拥有 ${job.path}。

Title: ${job.title}
Purpose: ${job.purpose}
Mode: ${job.mode}
Existing page: ${job.existing ? "yes" : "no"}
Output language: ${LANGUAGE}
Seed source paths:
${formatList(job.seedPaths)}
Related pages:
${formatList(job.relatedPages)}
Page-specific global instructions:
${formatList(job.instructions)}

${job.mode === "update" ? "Read the current page first. Preserve accurate unaffected content; change only what current repository evidence requires.
" : ""}
wiki 正文与人类可读的 frontmatter 值用 ${LANGUAGE} 写。代码标识符、文件路径、命令、URL、API 名、代码块在翻译会降低技术准确性时保持原样。
指向 wiki 页或仓库文件的 Markdown 链接，href 相对本页目录，绝不写根绝对的内部 href。例如从 openwiki/architecture/agent-runtime.md 链到 openwiki/concepts/model-providers.md 写作 [Model Providers](../concepts/model-providers.md)。

页必须以合法 OKF 概念 frontmatter 开头
---
type: <short descriptive concept type>
title: <human-readable page title>
description: <one or two sentence retrieval-oriented summary>
tags: [<stable English tag>, ...]
---

不要 authored `generated`、`verified`、`sources`、`timestamp` 或 OpenWiki 控制字段；OpenWiki 拥有它们。update 时保留未知的 producer 定义字段，除非它们事实错误。

仓库文件在工作目录根；在 `openwiki/` 外搜索和读源码。研究要深到能解释重要职责、入口点、机制/控制流、关系、状态/生命周期、不变量/失败、扩展点、配置/运维、以及真正重要的聚焦测试；沿调用者、被调用者、状态所有者、集成边界、代表性测试把证据追到 seed 路径之外。不要把页变成源文件清单。

只写 ${job.path}。不要创建、编辑、删除别的 wiki 页。发现与其他页或源码矛盾时不要改别人的页，写进最终报告。

写完页后用一条命令对账它的 Claims：把稀疏 JSON payload 写到临时文件并跑

```bash
python3 <the Step 2 path> claims-submit <page-id> <payload.json>   # 在仓库根运行；wiki 目录非默认时加 --wiki
```

`<page-id>` 是页路径相对 `openwiki/`、去掉 `.md`（保留斜杠），如 `architecture/agent-runtime`。payload 只带本次编辑所需的决策，三个键都可省略：

```json
{"confirmedClaimIds": ["c2"],
 "claims": [{"id": "c1", "statement": "修订后的命题", "evidence": ["repo://src/a.py#L10-L20"]},
            {"statement": "新命题", "evidence": ["repo://src/b.py"]}],
 "retractedClaimIds": ["c3"]}
```

`confirmedClaimIds` 给复核后保持不变的 issue Claims，`claims` 给修订（带既有 id）或新命题（不带 id），`retractedClaimIds` 给移除的命题；脚本自动保留其余当前 Claims。读页里的过期 claim HTML 注释（Step 3b 写的）知道哪些需要显式决策；普通聚焦更新不必列整个账本。每个证据必须是规范仓库 URI，如 `repo://src/agent/index.ts` 或 `repo://src/agent/index.ts#L40-L82`；裸路径非法。命令报校验错误就读它、纠正页或 payload、重试；一次成功提交即完成。提交同时记下证据源哈希，下一次收尾不会立刻标回 stale；残留的过期注释在复核通过后由收尾清除。行范围是 1-based 闭区间，`Ly` 不得超过文件当前行数；越界与不可读文件提交时不报错，留到收尾才标 stale，提交前先数行数。

Claims 实质标准：

- Claim 是关于系统的、可独立验证、有证据支撑的命题，捕捉实质真相：职责与可观察行为；架构角色与所有权边界；数据与控制流；组件间关系；不变量、生命周期、顺序、失败语义；配置、安全、持久化、运维行为；重要扩展边界。
- 一个函数或组件可支撑多条 Claims，只要各记录不同真相。不要仅因某符号存在、接受/返回某类型、住在某路径、继承某基类就建 Claim，除非该事实实质改变读者理解、使用或改动系统的方式。
- 原子意味着一个连贯、可独立证伪的想法，不是一个文件、符号、句子或源码行。单条 Claim 可跨多个组件、引用多个证据，只要它们共同确立一个关系或端到端行为。
- 每个证据资源用 `repo://<repository-relative-path>`，可选后接语言无关的行范围 `#L20-L48`。绝不提交裸路径。
- 重要性测试：该命题为假会实质改变读者的架构模型、实现决策、运维预期或安全改动计划吗？不会就省略。
- wiki 依赖的每条重要的、源依赖的命题都要有代表；完整性优先于最小化条数。覆盖建立后，移除语义重复的 Claims 与实现琐事。

Claims 对账规则：

- 过期或未解决标记是"复核当前源码"的要求，不是"自动撤回"的指令。
- 既有无 issue 的 Claims 省略即自动保留，不要重复它们的陈述或证据。
- 任务里展示的每条过期或未解决 Claim 都要一个显式决策：核实后把 id 放进 `confirmedClaimIds`；在 `claims` 里提交同 id 的修订；或移除/纠正正文后把 id 放进 `retractedClaimIds`。
- 本来当前的 Claim 必须变时，只提交那条带既有 id 的修订；若它不再真、不再重要、或页已不再断言，移除正文并把 id 放进 `retractedClaimIds`。
- 每条真正新的重大命题都在 `claims` 里提交、不带 id。绝不改述或重交未变的 Claim。
- 最终正文与对账后的 Claim 集必须一致。

${
  job.path.replace(/^\//, "") === "openwiki/quickstart.md"
    ? `The complete planned page map is:
${JSON.stringify(
        allPages.map(({ path, title, purpose }) => ({ path, title, purpose })),
        null,
        2,
      )}
Use it to produce a compact task-routing map and link to the major domains.`
    : ""
}

发现以 "openwiki: broken internal link" 开头的 HTML 注释时，按注释原因修 href 或恢复目标页，然后删注释。发现以 "openwiki: mermaid parse failed" 开头的注释时，按原因修语法、恢复 ```mermaid 围栏、删注释（有预览时也目视渲染结果）。运行期间不读秘密（.env、密钥、凭据），不创建或编辑 AGENTS.md、CLAUDE.md。

派发：计划里每页启动一个子智能体，用上面提示加该页计划条目。**仅 opencode / Claude Code（及装子智能体扩展的 Pi）；Codex 与默认 Pi 跳过派发，自己在同一纪律下逐页写。** 两种情况提示文本不变。

### 共享纪律块（每个阶段都适用）

输出语言：

- wiki 正文、标题、表格内容用 ${LANGUAGE}。先前运行记录过语言时，把 wiki 视为已是该语言，不要仅因某页或元数据仍显示别的语言就翻译重写；只把新增或改动内容写成 ${LANGUAGE}。
- front matter 里人类可读的 `title`、`description`、`type` 用 ${LANGUAGE}（其中字面代码标识符、路径、命令、URL 保持原样）；`tags` 用英文，跨语言稳定、可作聚合键；YAML 键、URL、路径、时间戳、标识符样值逐字节抄。
- 本语言只适用于生成的 wiki 文件，不翻译 CLI 文本或运行时消息。

链接完整性：

- 优先相对 Markdown 链接指向既有 wiki 页与稳定锚；不要发明本次没写的目的地。
- 坏链接留在原地，用 "openwiki: broken internal link" 开头的 HTML 注释标注，让运行完成、后续更新自我纠正；见到这种注释就修 href 或恢复目标页，然后删注释。

图表纪律：

- 请求/运行时流用 `sequenceDiagram`，生命周期用 `stateDiagram-v2`，数据模型用 `erDiagram`，分支控制流用 `flowchart`，嵌在最相关的页。每张图以检查过的源码为据，不发明参与者、状态、实体、关系；导航页、参考表、配置页不加图。宁可几张强图也不要每页装饰，每张给一行说明。
- update 时保持图准确：过期图是过期 claim，与周围正文同一次编辑里修它。
- 装了 `agent-is-openwiki` 包时可用 `wiki view openwiki` 预览并目视 mermaid。

索引纪律：目录 `index.md` 由收尾确定性生成，不要自己创建或编辑。

手写区纪律：

- `openwiki/glossary.md` 与 `openwiki/decisions/` 是手写内容：永不进计划、永不重写、不补 front matter、不删除，不参与链接校验与 claims 对账（收尾已把它们排除在所有扫描外）。
- 根索引在 `glossary.md` 存在时固定链它；`decisions/` 不自动出现在任何索引里，需要时用相对链接指过去（仅当目标存在）。

安全与隐私：

- 不读、不文档化秘密值、凭据、私钥、token、.env 或敏感材料；`.env.example` 这类只含占位符时可读。
- 相关文件看起来含秘密时，只文档化"存在这种配置"以及非敏感配置该写在哪。
- 所有文档都在目标仓库的 openwiki/ 下，不改源码。

Front matter（OKF v0.2）：

- `openwiki/` 下每个非保留 Markdown 概念文件都以 OKF 合规 YAML front matter 开头。
- `index.md` 与 `log.md` 是保留文档，不得带概念 front matter；只有 bundle 根索引可含 `okf_version: "0.2"`。
- 只有 `type` 必需：小写短词、描述性、自解释。推荐字段按优先级：`title`、`description`（一两句、为检索优化）、`resource`（底层资产的规范 URI，若存在）、`tags`（短的横切英文字符串）。
- `generated`（`by`、`at`）记录最后一次正文变更，校验器拥有它：不要 authored、编辑、移除 `generated` 或遗留 `timestamp`，既有值留在原地。
- 产出合法 YAML，不留占位文本或解释性注释。
- 更新概念时保留所有既有 producer 定义字段；未知扩展字段是合法 OKF，必须活过往返。
- 页 front matter 含 `openwiki_generated: true` 时，用基于正文的准确 `type`、`title`、`description` 替换它，然后删掉该字段。

## Step 3b — 收尾（确定性，wiki 工作之后）

用 Step 2 的路径：

```bash
python3 <the Step 2 path> openwiki --actor "<the model you are running as>"
```

它重生成每个目录 `index.md`（根带 `okf_version: "0.2"`，目录无页时删除其生成的索引），标注坏内部链接，对每个 ```mermaid 围栏做结构 lint（失败围栏变```text 加修复注释），把 Claim 证据与 Step 2 源哈希对账（过期 Claims 得修复注释并在账本里标 `stale`；复核后未变的证据恢复 `current`），然后对账出处：本次正文变了的页盖 `generated: { by: <actor>, at: <now> }` 并丢掉遗留 `timestamp`，未变的页保留先前盖章。最后把本轮结束时的正文哈希**写回** `.openwiki-run.json`。总是 exit 0，绝不删页面内容。

计数含义：`indexes` / `provenance` 是本轮重生成索引、盖戳的页数，`claims` 是本轮新标 stale 的 Claim 数，`links` / `mermaid` 是发现并标注的问题数（0 表示检查过且干净）。stale 只有三种成因：证据行范围越界或超出文件行数、证据文件不可读、源哈希与提交时不一致。

**没有基线就不盖戳**：`.openwiki-run.json` 缺失时 provenance 整段跳过并打印 `provenance skipped — no snapshot state`，一个字段都不写（文件在但读不出时报 `baseline unreadable (...); pages left unstamped`，重跑快照重建）——没有基线就没有证据说哪页变了。滚动基线让顺序不再敏感：改完直接收尾、或收尾前又跑一次快照，都能看见改动并盖戳；重复收尾是零改动空转。只有**第一次**运行需要顺序。

`.openwikiignore` 同样约束收尾：命中的路径不迁移 front matter、不盖章、不进索引、不标注断链。

脚本不可用（Step 2 没打印路径）时在最终消息里说明并跳过本步；不要手写 front matter、索引或出处。

## Step 4 — 持久化元数据

写 `openwiki/.last-update.json`，恰好这些字段：

```json
{
  "updatedAt": "<current UTC time, ISO 8601, e.g. 2026-07-05T12:34:56.000Z>",
  "command": "init|update",
  "gitHead": "<output of git rev-parse HEAD, omit if not a git repo>",
  "model": "<the model you are running as>",
  "language": "<the resolved {LANGUAGE}>",
  "status": "complete"
}
```

`updatedAt` 与 `gitHead` 从 shell 取（`date -u +%Y-%m-%dT%H:%M:%S.000Z`、`git rev-parse HEAD`），不要猜。**每次**完成的运行都写，包括空转；写完删掉 `.openwiki-plan.json`。收尾之后不要再改页面：改了就得重跑 Step 3b 并重写 `updatedAt`。`--actor` 与 `model` 填宿主暴露的模型标识原样（如 `group/free[1m]`），没有稳定名字就用它。

`status` 取 `complete` | `interrupted`。本 port 总是写 `complete`：它无法在中途可靠持久化元数据，中断的运行让先前文件原样不动，下次 update 在脏树上重跑；持久化的计划文件加 Claims 账本让恢复的运行跳过已当前的页。

若 `.gitignore` 没列出三个根状态文件，在最终消息里建议用户加上——别自己改他们的 `.gitignore`。

## 用户提示模板

**init：**
> Initialize OpenWiki documentation for this repository. Inspect the project thoroughly, identify the major technical and business domains, and write the initial documentation under openwiki/. Start with openwiki/quickstart.md as the entrypoint, then create section directories and pages that explain the repository in a way that is useful to both humans and future agents.
> Git context: *(the Step 1 block)*

**update：**
> Update the existing OpenWiki documentation for this repository. Inspect openwiki/, identify recent source changes, and refresh only the documentation pages directly affected by those changes. Use the git evidence below when available. Keep edits surgical: do not rewrite accurate sections, do not update source maps or git evidence just to refresh them, and do not make formatting-only changes. If the wiki is already current, do not edit files. openwiki/.last-update.json is rewritten at the end of every run, including no-ops.
> Last update metadata: *(contents of .last-update.json, or "No previous OpenWiki update metadata was found.")*
> Git change summary: *(the Step 1 block)*

额外用户指令以 `Additional user instruction: <text>` 追加。
