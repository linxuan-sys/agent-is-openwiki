# agent-is-openwiki

![wiki view preview](docs/view.png)

[English](#english) | [简体中文](#简体中文)

---

<a id="english"></a>

## What this is

A **zero-runtime-dependency documentation-wiki skill** for any shell-based coding agent
(Claude Code, Codex, opencode, Pi): it generates and maintains an `openwiki/` wiki for the repository
you are in. An independently maintained personal project.

The skill ships in two editions — Chinese (`SKILL.md`, the default) and English
(`skill-en.md`) — so you can edit whichever one you actually read; rename the English file
to `SKILL.md` and it runs as-is.

A dedicated wiki CLI would own the agent loop, the model client, the page queue, the verification
server and the visualizer. This project keeps the *method* and drops the *runtime*: the
procedure becomes a **skill document** the host agent reads and obeys, the deterministic checks become
**one Python script** (standard library only, `sqlite3` included), and the browser preview becomes a
**tiny static server** shipped prebuilt. The host agent supplies the model, the tools and the
subagents; nothing here installs a model client or talks to a vendor API.

Two commands, no slash commands, no plugin manifest:

```bash
wiki install <host>     # symlink the skill into the host's skills dir (+ a session-start notice hook)
wiki view [wiki-dir]    # preview a wiki in the browser, live reload (dir defaults to `.`)
```

## Background & design

A dedicated wiki CLI is heavy: hundreds of MB of provider SDKs, a model client, a durable queue, a
verification server — and personal-mode connectors aimed at foreign SaaS. Coding agents already have
a model and file tools; what they lack is the *discipline*: planning, evidence, verification,
idempotence. That discipline is text plus a few deterministic checks, and text is free to ship.

So the method ships as three small pieces instead of one big program: a skill document the host
agent obeys, one standard-library Python script for the deterministic gates, and a prebuilt static
preview server. The installed artifacts are text, one Python file and prebuilt JS — nothing else.

## How it works

Three pieces, each replaceable independently:

| Piece | File | Role |
| --- | --- | --- |
| Procedure | `.agents/skills/openwiki/SKILL.md` (Chinese default) + `skill-en.md` (English edition — rename to `SKILL.md` to run it as-is) | The agent definition: mode detection, update windows, planner/page prompts, writing discipline |
| Gates | `scripts/openwiki-finalize.py` (+ a byte-identical copy inside the skill dir) | Deterministic post-processing: indexes, links, claims ledger, mermaid lint, provenance |
| Preview | `view/dist/*` served by `scripts/bin.cjs` | Browser graph + markdown reader with live reload |

### The skill pipeline

The skill is a folder with `SKILL.md`; hosts scan their skills directories at startup and match the
frontmatter `description` (written in the edition's own language) against the user's request. No slash
command is registered — you just ask "build/update the wiki for this repo".

- **Mode detection** — no `openwiki/` yet → *init*; it exists → *update*.
- **Step 0, no-op check (update only)** — read `openwiki/.last-update.json`; if `gitHead` equals current
  `HEAD` and every changed path is under `openwiki/`, stop without spending a model turn.
- **Step 1, git evidence** — `git rev-parse HEAD`, `git status --short --untracked-files=all`,
  `git diff --name-only <gitHead>..HEAD`. These define the *update window*: only pages whose sources
  changed are re-planned. Not a git repository → `git init -q` (create only; never stage, never commit);
  no git binary at all → stop and say so.
- **Step 2, prepare** — run the finalizer in `--snapshot` mode: migrate front matter, write the run
  state file, refresh source hashes.
- **Step 3, plan then write** — one planner pass produces `.openwiki-plan.json` (a persistent page
  queue); page workers then write one page each in bounded context, submitting sparse claim decisions
  via `claims-submit`. Hosts with subagents (Claude Code, opencode) dispatch pages in parallel; hosts
  without (Codex, Pi by default) write sequentially in the same session.
- **Step 3b, finalize** — run the finalizer for real: indexes, links, claims reconciliation, mermaid
  lint, provenance stamps; then delete the run state.
- **Step 4, metadata** — write `openwiki/.last-update.json` (`gitHead`, `updatedAt`, `status`,
  `language`). Language resolution: explicit user request > the language of the conversation >
  the recorded `language` > `en`. The conversation language is the default; English code never forces
  English prose.

Two extra modes live in `commands/`: **observe** (file experience candidates from a session without
touching source pages) and **distill** (promote curated candidates into `openwiki/experience/`, a
subtree the planner is forbidden to plan).

### The deterministic finalizer

`python3 scripts/openwiki-finalize.py [wiki-dir]` — standard library only. Forms:

| Invocation | Effect |
| --- | --- |
| `--snapshot` | Prepare mode: migrate front matter, write `.openwiki-run.json`, refresh source hashes into the ledger |
| `claims-submit <page-id> <json-file>` | Sparse claim reconciliation: `confirmedClaimIds`, revised `claims`, `retractedClaimIds` |
| `--issues` | Print every claim whose status is not `current`, then exit (update preflight) |
| *(default)* | Run all passes: indexes → links → claims → mermaid → provenance, then delete the run state |

Passes:

- **front matter / indexes** — normalize the YAML subset OpenWiki uses (`type`, `title`, `description`,
  `tags`), rebuild directory `index.md` pages, drop orphaned indexes.
- **links** — validate relative markdown links and anchors; edges are `[text](page.md#anchor)`, not
  `[[wikilinks]]`.
- **claims** — a SQLite ledger `.openwiki-claims.db` with `claims(page_id, id, statement, evidence,
  status)` and `source_hashes(path, sha)`. Evidence pointers are `repo://` paths; when a hashed source
  changes, dependent claims go `stale` and get an inline HTML comment marker. Reconciliation is sparse
  and idempotent: unchanged current claims are retained without being re-submitted.
- **mermaid** — structural lint of fenced diagrams (family-aware bracket/quote/edge balance). A fence
  that fails is degraded to ```text with a repair comment, never left to break the renderer; idempotent
  on re-runs.
- **provenance** — stamp `generated` events (actor = the running model id, sanitized) and clean up.

The script never fails a documentation run: on internal error it prints `skipped after error` and
exits 0.

### The preview

`wiki view [wiki-dir] [--port n] [--no-open]` — a static server over any OpenWiki-style markdown tree
(the directory defaults to the current one; default port 4321, increments when busy). Force-directed graph of pages and links, markdown reader
with mermaid rendering, search + type filter, light/dark theme, draggable split, and **live reload**:
`fs.watch` → SSE → the browser refetches the graph. Four browser libraries are loaded from CDN at
pinned versions with SRI hashes (`force-graph`, `marked`, `dompurify`, `mermaid`); the server itself has
zero npm dependencies. Relative images inside a page (`![](shots/a.png)`) are served from the vault
itself under `/vault/` — image extensions only, paths resolved inside the wiki dir with traversal
rejected — so screenshots render inline; frontmatter `key: >-` / `|` block scalars are folded into a
single line before parsing.

## Install

Global install only; there is no plugin channel and no project-local install:

```bash
npm install -g agent-is-openwiki     # or: pnpm add -g agent-is-openwiki
wiki install claude                  # claude | pi | codex | opencode | other
```

`wiki install` creates a **symlink** named `openwiki` in the host's own skills directory, pointing at
the skill folder inside the installed package, and (for the four real hosts) adds a session-start
notice hook:

| Host | Skills symlink | Notice hook |
| --- | --- | --- |
| `claude` | `~/.claude/skills/openwiki` | `~/.claude/settings.json` → `hooks.SessionStart` |
| `pi` | `~/.pi/agent/skills/openwiki` | `~/.pi/agent/extensions/openwiki-wiki-context.ts` |
| `codex` | `~/.codex/skills/openwiki` | `~/.codex/hooks/openwiki-wiki.json` |
| `opencode` | `~/.config/opencode/skills/openwiki` | `~/.config/opencode/plugins/openwiki-wiki-context.ts` |
| `other` | `~/.agents/skills/openwiki` | none (generic agents directory) |

The hook only *injects a reminder* when the current working directory contains `openwiki/`; it never
spawns a model run. Generated hook artifacts embed the notice function inline (base64 for shell
commands), so they contain **no absolute paths** and survive moving the package or changing OS/user.

Safety semantics:

- An existing non-symlink `openwiki` skill directory is **never overwritten**; install refuses and tells
  you to pick another name or remove it yourself.
- Install is idempotent; re-running repairs a dangling symlink of ours.
- `wiki uninstall <host>` removes only symlinks that resolve to this package and only hook entries it
  recognizes (including legacy command formats from older versions). Everything else in your settings
  is left byte-identical.
- Removing the npm package (`npm rm -g agent-is-openwiki`) leaves dangling symlinks; `wiki uninstall`
  still recognizes and removes them via the raw link target.

## Use

In any repository, ask your agent in natural language:

- "build the openwiki wiki for this repo" → init: plan, write pages, finalize, metadata.
- "update the wiki" → update: Step 0 no-op check, git-defined update window, only touched pages re-run.
- "observe this session" / "distill the experience" → the two experience modes.
- `wiki view openwiki` → read the result in the browser; edit pages and watch it reload.

Requirements: a host agent with file tools; `python3` (any version with stdlib `sqlite3`); Node ≥ 18
for `wiki view` / `wiki install`. No API keys, no accounts, no network at runtime except the preview's
CDN assets.

## Scope

Covered faithfully: planner/page prompts, update windows and no-op logic,
front-matter/index/link discipline, provenance stamps, language resolution, experience subtree rules,
the visualizer.

Covered as zero-dependency approximations: the claims verification queue → SQLite ledger + sparse
reconciliation; the mermaid parser → structural lint with degradation; the persistent page queue →
`.openwiki-plan.json`; worker isolation → host subagents where available.

Not covered: personal knowledge wiki and its connectors (mail/X/Bilibili/… ), the interactive chat/TUI,
an MCP server, an installer/integration matrix, checkpoint resume. Those belong to a dedicated
runtime, not to the method this project ships.

## Repository layout

```
.agents/skills/openwiki/   SKILL.md (zh default), skill-en.md, commands/, scripts/ (finalizer twin)
scripts/                   bin.cjs (wiki entry), install.cjs, hooks/wiki-context.cjs,
                           openwiki-finalize.py, test_finalize.py
view/                      TypeScript source of the preview (built into view/dist by prepublishOnly)
openwiki/                  this repo's own generated wiki (self-documentation)
```

## Develop, test, publish

```bash
pnpm install                 # dev-only: typescript + @types/node (not shipped)
pnpm run build               # tsc view server + client, copy styles
pnpm test                    # python3 scripts/test_finalize.py (161 tests)
npm pack --dry-run           # inspect the shipped file list
npm publish                  # prepublishOnly rebuilds view/dist first
```

The prompts in this repository are the deliverable and are edited here directly.

## License

MIT. Copyright notices retained in `LICENSE` as the license requires; this project and its
modifications are MIT as well.

---

<a id="简体中文"></a>

## 这是什么

**零运行时依赖的文档 wiki 技能**，面向任何 shell 系编程智能体（Claude Code、Codex、opencode、Pi）：
为你所在的仓库生成并维护 `openwiki/` wiki。独立维护的个人项目。

技能提供中文（`SKILL.md`，默认）与英文（`skill-en.md`）两版，你可以直接修改自己读得懂的那一份；
把英文版改名为 `SKILL.md` 即可原样使用。

专用 wiki CLI 会自己持有智能体循环、模型客户端、页面队列、校验服务器和可视化器。
本项目保留**方法**、丢掉**运行时**：规程变成宿主智能体阅读并遵守的**技能文档**，确定性检查变成
**一个 Python 脚本**（只用标准库，含 `sqlite3`），浏览器预览变成**预构建好的小静态服务器**。
模型、工具、子智能体都由宿主提供；这里不装任何模型客户端、不碰任何厂商 API。

只有两条命令，没有斜杠命令、没有插件清单：

```bash
wiki install <host>     # 把技能符号链接进宿主技能目录（+ 会话开始提醒钩子）
wiki view [wiki-dir]    # 浏览器实时预览一个 wiki（不给目录就用当前目录）
```

## 背景与设计

专用 wiki CLI 很重：几百 MB 的厂商 SDK、模型客户端、持久队列、校验服务器——个人模式连接器又面向
国外 SaaS。编程智能体本来就有模型和文件工具，缺的是**纪律**：规划、证据、校验、幂等。纪律是文本加
几个确定性检查，而文本分发免费。

所以方法以三个小部件交付，而不是一个大程序：宿主智能体遵守的技能文档、一个只用标准库的 Python
收尾脚本、一个预构建的静态预览服务器。安装产物只有文本、一个 Python 文件和预构建 JS——别无其他。

## 怎么做的

三个部件，各自可独立替换：

| 部件 | 文件 | 职责 |
| --- | --- | --- |
| 规程 | `.agents/skills/openwiki/SKILL.md`（中文默认）+ `skill-en.md`（英文版，改名为 `SKILL.md` 即可直接使用） | 智能体定义：模式判定、更新窗、planner/page 提示词、写作纪律 |
| 闸 | `scripts/openwiki-finalize.py`（技能目录内有一份字节相同的 twin） | 确定性收尾：索引、链接、claims 账本、mermaid lint、出处 |
| 预览 | `view/dist/*`，由 `scripts/bin.cjs` serve | 浏览器图谱 + markdown 阅读 + 实时刷新 |

### 技能流水线

技能就是一个带 `SKILL.md` 的文件夹；宿主启动时扫描技能目录，用 frontmatter 的 `description`
（与正文同语言）匹配用户请求。不注册斜杠命令——直接说"给这个仓库建/更新 wiki"。

- **模式判定**——还没有 `openwiki/` → *init*；已有 → *update*。
- **Step 0 空转检查（仅 update）**——读 `openwiki/.last-update.json`；`gitHead` 等于当前 `HEAD` 且所有
  改动路径都在 `openwiki/` 下 → 不花模型回合直接停。
- **Step 1 git 证据**——`git rev-parse HEAD`、`git status --short --untracked-files=all`、
  `git diff --name-only <gitHead>..HEAD`。它们定义**更新窗**：只重规划源文件变了的页。不是 git 仓库 →
  `git init -q`（只创建，绝不暂存、绝不提交）；连 git 二进制都没有 → 停下说明。
- **Step 2 准备**——收尾器跑 `--snapshot`：迁移 front matter、写运行状态文件、刷新源哈希。
- **Step 3 先规划后写**——planner 产出 `.openwiki-plan.json`（持久页面队列）；page worker 在有界上下文里
  逐页写，用 `claims-submit` 提交稀疏 claim 决定。有子智能体的宿主（CC、opencode）并行派发；没有的
  （Codex、Pi 默认）同会话顺序写。
- **Step 3b 收尾**——真跑收尾器：索引、链接、claims 对账、mermaid lint、出处盖章；然后删运行状态。
- **Step 4 元数据**——写 `openwiki/.last-update.json`（`gitHead`、`updatedAt`、`status`、`language`）。
  语言解析：用户显式请求 > 会话语言 > 记录的 `language` > `en`。会话语言是默认值；英文代码绝不迫使
  英文散文。

`commands/` 里另有两模式：**observe**（从会话沉淀经验候选、不碰源码页）与 **distill**（把精选候选提升进
`openwiki/experience/`——planner 被禁止规划该子树）。

### 确定性收尾器

`python3 scripts/openwiki-finalize.py [wiki-dir]`——只用标准库。四种形态：

| 调用 | 效果 |
| --- | --- |
| `--snapshot` | 准备模式：迁移 front matter、写 `.openwiki-run.json`、源哈希刷新进账本 |
| `claims-submit <page-id> <json-file>` | 稀疏对账：`confirmedClaimIds`、修订 `claims`、`retractedClaimIds` |
| `--issues` | 打印所有非 `current` 的 claim 后退出（update 预检） |
| *(默认)* | 全闸：索引 → 链接 → claims → mermaid → 出处，然后删运行状态 |

各闸：

- **front matter / 索引**——规范化 OpenWiki 用的 YAML 子集（`type`/`title`/`description`/`tags`），
  重建目录 `index.md`，清孤儿索引。
- **链接**——校验相对 markdown 链接与锚点；边是 `[文本](page.md#锚)`，不认 `[[wikilink]]`。
- **claims**——SQLite 账本 `.openwiki-claims.db`：`claims(page_id, id, statement, evidence, status)` 与
  `source_hashes(path, sha)`。证据是 `repo://` 指针；被哈希的源一变，依赖 claim 转 `stale` 并插行内
  HTML 注释标记。对账稀疏且幂等：未变的 current claim 不需重交即保留。
- **mermaid**——围栏图的结构 lint（按家族配平括号/引号/边）。失败的围栏降级为 ```text 并留修复注释，
  绝不留下弄坏渲染器的图；复跑幂等。
- **出处**——盖 `generated` 事件（actor = 运行模型 id，已消毒），清理状态。

脚本绝不让文档运行失败：内部出错打印 `skipped after error` 并 exit 0。

### 预览

`wiki view [wiki-dir] [--port n] [--no-open]`——对任意 OpenWiki 风格 markdown 树起静态服务器（目录
默认当前目录；默认端口 4321，占用则递增）。力导向页面/链接图谱、带 mermaid 渲染的 markdown 阅读、搜索 + 类型过滤、明暗主题、
可拖分栏，以及**实时刷新**：`fs.watch` → SSE → 浏览器重取图谱。四个浏览器库从 CDN 按锁版本 + SRI 加载
（`force-graph`、`marked`、`dompurify`、`mermaid`）；服务器本身零 npm 依赖。页内相对路径图片
（`![](shots/a.png)`）由同源 `/vault/` 路由从 wiki 目录直接提供——仅图片扩展名、路径只解析在 wiki
目录内并拒绝目录穿越，wiki 里的截图因此在阅读栏直接显示；frontmatter 的 `key: >-` / `|` 多行块
标量会在解析前折叠成单行。

## 安装

只支持全局安装；没有插件通道、没有项目级安装：

```bash
npm install -g agent-is-openwiki     # 或 pnpm add -g agent-is-openwiki
wiki install claude                  # claude | pi | codex | opencode | other
```

`wiki install` 在宿主自己的技能目录里建一条名为 `openwiki` 的**符号链接**指向包内技能文件夹，并（对四个
真宿主）加会话开始提醒钩子：

| 宿主 | 技能符号链接 | 提醒钩子 |
| --- | --- | --- |
| `claude` | `~/.claude/skills/openwiki` | `~/.claude/settings.json` → `hooks.SessionStart` |
| `pi` | `~/.pi/agent/skills/openwiki` | `~/.pi/agent/extensions/openwiki-wiki-context.ts` |
| `codex` | `~/.codex/skills/openwiki` | `~/.codex/hooks/openwiki-wiki.json` |
| `opencode` | `~/.config/opencode/skills/openwiki` | `~/.config/opencode/plugins/openwiki-wiki-context.ts` |
| `other` | `~/.agents/skills/openwiki` | 无（通用 agents 目录） |

钩子只在当前工作目录含 `openwiki/` 时**注入一句提醒**，绝不 spawn 模型运行。生成的钩子产物把提醒函数
内联进去（shell 命令走 base64），因此**不含任何绝对路径**——搬包、换系统、换用户都照样能用。

安全语义：

- 已存在的非符号链接 `openwiki` 技能目录**绝不覆盖**；install 拒绝并让你改名或自己删。
- install 幂等；重跑会修复属于我们的悬空链接。
- `wiki uninstall <host>` 只拆解析到本包的符号链接、只摘它认得的钩子条目（含旧版命令格式）；你设置里
  其余内容字节不动。
- 卸 npm 包（`npm rm -g agent-is-openwiki`）会留下悬空链接；`wiki uninstall` 仍靠 readlink 原文认得并拆掉。

## 使用

在任意仓库里用自然语言吩咐你的智能体：

- "给这个仓库建 openwiki wiki" → init：规划、写页、收尾、元数据。
- "更新 wiki" → update：Step 0 空转检查、git 定义更新窗、只重跑碰过的页。
- "observe 这次会话" / "distill 经验" → 两个经验模式。
- `wiki view openwiki` → 浏览器读结果；改页看它实时刷新。

需求：带文件工具的宿主智能体；`python3`（任何带标准库 `sqlite3` 的版本）；Node ≥ 18（供 `wiki view` /
`wiki install`）。不要 API key、不要账号；运行时除预览的 CDN 资产外不联网。

## 范围

忠实覆盖：planner/page 提示词、更新窗与空转逻辑、front-matter/索引/链接纪律、出处盖章、
语言解析、experience 子树规矩、可视化器。

以零依赖近似覆盖：claims 校验队列 → SQLite 账本 + 稀疏对账；mermaid 解析器 → 结构 lint + 降级；
持久页面队列 → `.openwiki-plan.json`；worker 隔离 → 宿主子智能体（有则用）。

不覆盖：个人知识 wiki 及其连接器（邮件/X/B 站/…）、交互式 chat/TUI、MCP 服务器、installer/集成矩阵、
断点续跑。那些属于专用运行时，不属于本项目分发的方法。

## 仓库布局

```
.agents/skills/openwiki/   SKILL.md（中文默认）、skill-en.md、commands/、scripts/（收尾器 twin）
scripts/                   bin.cjs（wiki 入口）、install.cjs、hooks/wiki-context.cjs、
                           openwiki-finalize.py、test_finalize.py
view/                      预览的 TypeScript 源码（prepublishOnly 构建进 view/dist）
openwiki/                  本仓库自己生成的 wiki（自文档）
```

## 开发、测试、发布

```bash
pnpm install                 # 仅开发期：typescript + @types/node（不进包）
pnpm run build               # tsc 编译 view 服务端 + 客户端、拷样式
pnpm test                    # python3 scripts/test_finalize.py（161 测试）
npm pack --dry-run           # 检查 shipping 文件清单
npm publish                  # prepublishOnly 先重建 view/dist
```

本仓库的提示词即交付物，直接在这里编辑。

## 许可证

MIT。版权署名按许可证要求保留在 `LICENSE`；本项目及其修改同样 MIT。

---

## Acknowledgements / 致谢

Thanks to the original OpenWiki authors and to the community port whose prompt work this project
descended from. This repository is an independent personal project and carries no links back to them.

感谢 OpenWiki 的原作者们，以及本项目的提示词工作所继承的社区 port。本仓库为独立维护的个人项目，
不保留任何指向他们的链接。