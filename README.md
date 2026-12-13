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

### 一次运行，从头到尾（图解）

上面两节讲的是部件，这一节讲顺序。每一步的编号与 `SKILL.md` 里的步骤一一对应。

**1. 整条链路** —— 五段接力，宿主只负责把技能放进上下文、把脚本当命令跑：

![1. 整条链路](docs/diagrams/01-pipeline.png)

**2. 安装** —— 五个目标，一份技能；装的是链接和一条会话通知，不是程序：

![2. 安装](docs/diagrams/02-install.png)

`other` 写共享的 `~/.agents/skills`，其余宿主只写自己的私有目录。目标位置已有别人的扩展或插件时，
安装拒绝改写。

**3. 触发** —— 没有定时器、没有守护进程，只有人在会话里要求：

![3. 触发](docs/diagrams/03-route.png)

**4. 第 0 步空转检查** —— 只问"这趟值得跑吗"，四个输入合成一个判断：

![4. 第 0 步空转检查](docs/diagrams/04-step0.png)

剔除靠提示词执行，脚本不参与：漏读的后果只是白跑一次，写坏文件的路被路径排除堵死。

**5. 第 1 步变更窗口** —— 把"哪儿变了"整理成规划者能直接用的清单：

![5. 第 1 步变更窗口](docs/diagrams/05-window.png)

窗口外的页一律不碰；`.openwikiignore` 命中的路径连读都不读。

**6. 第 2 步快照（滚动基线）** —— 哈希不是"本轮开始时的样子"，而是"上一轮收尾时的样子"：

![6. 第 2 步快照（滚动基线）](docs/diagrams/06-snapshot.png)

基线滚动而不是覆盖，是因为覆盖会让"上次收尾之后有人手改了页面"永远看不见，收尾再把他的手改当成自己
写的重盖一次戳。

**7. 第 3 步页面工作** —— 唯一写正文的步骤；规划在前，写作按页推进，写完一页就报账：

![7. 第 3 步页面工作](docs/diagrams/07-pagework.png)

出处写成 `repo://path#L10-L20`；行号漂了会被判过期，而不是静默留着。中断时计划留在
`.openwiki-plan.json`，下次接着跑。

**8. 收尾：六个 pass，顺序不能换** —— `openwiki-finalize.py <wiki> --actor "<model>"`：

![8. 收尾：六个 pass，顺序不能换](docs/diagrams/08-finalize.png)

顺序的四个理由：

- `indexes` 必须在 `links` 之前，否则新写的目录页没机会被校验；
- `links` 在 `provenance` 之前，坏链注释不会拿不到时间戳；
- `provenance` 必须最后 —— 它按"与本轮起点相比有没有变"决定盖不盖，前面任何一个 pass 改了正文都要算进
  这一轮；
- 写回基线在 `provenance` 之后，否则本轮改动会被当成"本来就存在"。

**9. 三个状态文件** —— 都在仓库根、都不进 git，是这台机器上的运行状态而不是文档：

![9. 三个状态文件](docs/diagrams/09-state.png)

| 文件 | 内容 | 谁写 | 丢了会怎样 |
| --- | --- | --- | --- |
| `.openwiki-run.json` | 每页正文哈希、源文件哈希、基线格式版本 | `--snapshot` 与收尾 | 这次全量重盖戳，不丢内容 |
| `.openwiki-plan.json` | 中断时的半截计划 | Step 3 | 下次从头规划，白花一次 |
| `.openwiki-claims.db` | 引用账 + 源文件指纹账 | `claims-submit` 与收尾 | 跳过过期检查，页面照常 |

**10. 手写区边界** —— 生成侧对手写区只读不写，可达性靠两处固定入口加双向正文链接：

![10. 手写区边界](docs/diagrams/10-authored.png)

**11. 中断与恢复** —— 允许失败的地方只有"跳过某个文件并说一句"，不允许让整次运行崩掉：

![11. 中断与恢复](docs/diagrams/11-recovery.png)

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

## 迭代与测试记录

这一版不是一次写完的，是一条反复修补的线。数字可复算：

| 项目 | 数字 | 说明 |
| --- | --- | --- |
| 自动实验轮次 | 16 次 | `.auto/log.jsonl`：保留 14、丢弃 1、待检失败 1 |
| 冗余指标 | 重复组 15 → 11 | 收尾脚本的函数重复与行数收敛（1323 → 1306 行） |
| 提交 | 33 条 | 2026-12-10 起的修复与收束 |
| 单元测试 | 192 项 | `scripts/test_finalize.py` |
| 安装测试 | 10 项 | `scripts/test_install.py` |
| 端到端验收 | 3 轮 | 临时仓库矩阵 12 → 15 → 全绿 |
| 版本 | 0.9.16 → 0.9.33 | 每次行为变化都升版本，否则 `npm update` 报"已是最新" |

迭代里真正抓到的缺陷，按后果从重到轻：

| 缺陷 | 后果 | 修法 |
| --- | --- | --- |
| init 后没有基线，一次运行一页都盖不上戳 | 文档永远没有新鲜度 | `--snapshot` 在目录不存在时写空基线 |
| Step 0 只看 `status`，忽略仓库根三个状态文件 | 用户仓库里每次都被判"有改动" | 豁免清单补路径，变更摘要同样剔除 |
| 收尾给页面盖戳按"有基线"而非"变没变" | 没改的页被反复重盖 | 基线改成滚动，只盖真改过的 |
| 状态文件直接覆写 | 断电留下半个 JSON，之后永远没有基线 | 临时文件写完后 `os.replace` |
| install 覆盖别人已有的 pi 扩展 / opencode 插件 | 装一次毁一次 | 认领检查，非自己写的一律拒绝 |
| uninstall 留下 `{"SessionStart": []}` | 宿主每次会话报一个空钩子 | 摘完就清空键 |
| 引用行号漂移后静默保留 | 文档说的位置早就不是那句话 | 判 stale 并在 `--issues` 里列出来 |
| 手写区建了却没有入口 | 术语表和决策没人找得到 | 根索引两条固定入口 + 正文双向链接 |

## 仓库布局

```
.agents/skills/openwiki/   SKILL.md（中文）、commands/、scripts/（收尾器 twin）
.agents/skills/openwiki-terms/  SKILL.md（中文默认）、GLOSSARY-FORMAT.md、ADR-FORMAT.md
scripts/                   bin.cjs（wiki 入口）、install.cjs、hooks/wiki-context.cjs、
                           openwiki-finalize.py、test_finalize.py
view/                      预览的 TypeScript 源码（prepublishOnly 构建进 view/dist）
docs/                      README 插图；docs/diagrams/render.py 是图源与渲染脚本
openwiki/                  本仓库自己生成的 wiki（自文档）
```

## 开发、测试、发布

```bash
pnpm install                 # 仅开发期：typescript + @types/node（不进包）
pnpm run build               # tsc 编译 view 服务端 + 客户端、拷样式
pnpm test                    # python3 scripts/test_finalize.py（192 项）+ test_install.py（10 项）
npm pack --dry-run           # 检查 shipping 文件清单
npm publish                  # prepublishOnly 先重建 view/dist
```

本仓库的提示词即交付物，直接在这里编辑。

README 的插图不是手画的二进制：图源和渲染脚本都在 `docs/diagrams/render.py`，改完重跑
`python3 docs/diagrams/render.py`（需要 graphviz 的 `dot`、matplotlib、Noto Sans CJK）就会
原地更新 `docs/diagrams/*.png`。

## 许可证

MIT。版权署名按许可证要求保留在 `LICENSE`；本项目及其修改同样 MIT。

---

## 致谢

感谢 OpenWiki 的原作者们，以及本项目的提示词工作所继承的社区 port。本仓库为独立维护的个人项目，
不保留任何指向他们的链接。