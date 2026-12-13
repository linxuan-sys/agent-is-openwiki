# agent-is-openwiki

![wiki view preview](docs/view.png)

## 这是什么

**零运行时依赖的文档 wiki 技能**，面向任何 shell 系编程智能体（Claude Code、Codex、opencode、Pi）：
为你所在的仓库生成并维护 `openwiki/` wiki。独立维护的个人项目。

技能为中文版，`SKILL.md` 是唯一一份，直接改它就行，没有第二份需要同步。

专用 wiki CLI 会自己持有智能体循环、模型客户端、页面队列、校验服务器和可视化器。
本项目保留**方法**、丢掉**运行时**：规程变成宿主智能体阅读并遵守的**技能文档**，确定性检查变成
**一个 Python 脚本**（只用标准库，含 `sqlite3`），浏览器预览变成**预构建好的小静态服务器**。
模型、工具、子智能体都由宿主提供；这里不装任何模型客户端、不碰任何厂商 API。

只有两条命令，没有斜杠命令、没有插件清单：

```bash
wiki install <host>     # 把两个技能符号链接进宿主技能目录（+ 会话开始提醒钩子）
wiki view [wiki-dir]    # 浏览器实时预览一个 wiki（不给目录就用当前目录）
```

## 背景与设计

专用 wiki CLI 很重：几百 MB 的厂商 SDK、模型客户端、持久队列、校验服务器——个人模式连接器又面向
国外 SaaS。编程智能体本来就有模型和文件工具，缺的是**纪律**：规划、证据、校验、幂等。纪律是文本加
几个确定性检查，而文本分发免费。

所以方法以三个小部件交付，而不是一个大程序：宿主智能体遵守的技能文档、一个只用标准库的 Python
收尾脚本、一个预构建的静态预览服务器。安装产物只有文本、一个 Python 文件和预构建 JS——别无其他。

## 怎么做的

四个部件，各自可独立替换：

| 部件 | 文件 | 职责 |
| --- | --- | --- |
| 规程 | `.agents/skills/openwiki/SKILL.md`（中文） | 智能体定义：模式判定、更新窗、planner/page 提示词、写作纪律 |
| 术语 | `.agents/skills/openwiki-terms/` | `openwiki/` 下的术语表与决策记录：人写、不生成、不参与任何闸门，跑多少次都不会被重写 |
| 闸 | `scripts/openwiki-finalize.py`（技能目录内有一份字节相同的 twin） | 确定性收尾：索引、链接、claims 账本、mermaid lint、出处 |
| 预览 | `view/dist/*`，由 `scripts/bin.cjs` serve | 浏览器图谱 + markdown 阅读 + 实时刷新 |

### 技能流水线

技能就是一个带 `SKILL.md` 的文件夹；宿主启动时扫描技能目录，用 frontmatter 的 `description`
（与正文同语言）匹配用户请求。不注册斜杠命令——直接说"给这个仓库建/更新 wiki"。

- **模式判定**——还没有 `openwiki/` → *init*；已有 → *update*。
- **Step 0 空转检查（仅 update）**——读 `openwiki/.last-update.json`；`gitHead` 等于当前 `HEAD` 且所有
  改动路径都在 `openwiki/` 下或属于豁免路径（`glossary.md`、`decisions/`、`experience/`、
  三个根状态文件 `.openwiki-*.json` / `.openwiki-claims.db`）→ 不花模型回合直接停。
- **`.openwikiignore` 是整次运行的读取边界**——智能体的发现被限制，收尾也不会写进命中的路径。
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
| `--snapshot` | 准备模式：迁移 front matter、建立滚动基线（已存在则不覆盖）、源哈希刷新进账本 |
| `claims-submit <page-id> <json-file>` | 稀疏对账：`confirmedClaimIds`、修订 `claims`、`retractedClaimIds` |
| `--issues` | 打印所有非 `current` 的 claim 后退出（update 预检） |
| *(默认)* | 全闸：索引 → 链接 → claims → mermaid → 出处，然后把本轮正文哈希写回基线。没有基线就不盖出处戳，只打印 `provenance skipped`；wiki 目录还不存在时（init 第一步）快照只写空基线 |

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

`wiki install` 在宿主自己的技能目录里建两条**符号链接**——`openwiki` 与 `openwiki-terms`——分别指向包内
对应技能文件夹，并（对四个真宿主）加会话开始提醒钩子。术语技能是独立的：它只写 `openwiki/glossary.md`
与 `openwiki/decisions/`，收尾脚本把这两处当空气。

| 宿主 | 技能符号链接 | 提醒钩子 |
| --- | --- | --- |
| `claude` | `~/.claude/skills/{openwiki,openwiki-terms}` | `~/.claude/settings.json` → `hooks.SessionStart` |
| `pi` | `~/.pi/agent/skills/{openwiki,openwiki-terms}` | `~/.pi/agent/extensions/openwiki-wiki-context.ts` |
| `codex` | `~/.codex/skills/{openwiki,openwiki-terms}` | `~/.codex/hooks/openwiki-wiki.json` |
| `opencode` | `~/.config/opencode/skills/{openwiki,openwiki-terms}` | `~/.config/opencode/plugins/openwiki-wiki-context.ts` |
| `other` | `~/.agents/skills/{openwiki,openwiki-terms}` | 无（通用 agents 目录） |

钩子只在当前工作目录含 `openwiki/` 时**注入一句提醒**，绝不 spawn 模型运行。生成的钩子产物把提醒函数
内联进去（shell 命令走 base64），因此**不含任何绝对路径**——搬包、换系统、换用户都照样能用。

安全语义：

- 已存在的非符号链接 `openwiki` 技能目录**绝不覆盖**；install 拒绝并让你改名或自己删。
- 扩展/插件文件（pi 的 `.ts`、opencode 的插件）同样有所有权检查：同名文件不是本包写的就拒绝安装，
  绝不覆盖。install 幂等；重跑会修复属于我们的悬空链接。
- `wiki uninstall <host>` 只拆解析到本包的符号链接、只摘它认得的钩子条目（含旧版命令格式）；你设置里
  其余内容字节不动，也不留 `{"SessionStart": []}` 这种空壳。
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
.agents/skills/openwiki/   SKILL.md（中文）、commands/、scripts/（收尾器 twin）
.agents/skills/openwiki-terms/  SKILL.md（中文默认）、GLOSSARY-FORMAT.md、ADR-FORMAT.md
scripts/                   bin.cjs（wiki 入口）、install.cjs、hooks/wiki-context.cjs、
                           openwiki-finalize.py、test_finalize.py
view/                      预览的 TypeScript 源码（prepublishOnly 构建进 view/dist）
openwiki/                  本仓库自己生成的 wiki（自文档）
```

## 开发、测试、发布

```bash
pnpm install                 # 仅开发期：typescript + @types/node（不进包）
pnpm run build               # tsc 编译 view 服务端 + 客户端、拷样式
pnpm test                    # python3 scripts/test_finalize.py（177 测试）
npm pack --dry-run           # 检查 shipping 文件清单
npm publish                  # prepublishOnly 先重建 view/dist
```

本仓库的提示词即交付物，直接在这里编辑。

## 许可证

MIT。版权署名按许可证要求保留在 `LICENSE`；本项目及其修改同样 MIT。

---

## 致谢

感谢 OpenWiki 的原作者们，以及本项目的提示词工作所继承的社区 port。本仓库为独立维护的个人项目，
不保留任何指向他们的链接。