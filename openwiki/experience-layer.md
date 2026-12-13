---
type: 子系统概念
title: 经验层
description: openwiki/experience/ 是一份跨会话不断积累的档案，记录值得转化为 skill 的模式 —— 为什么它在结构上豁免于每一趟生成流程，三道守卫如何强制这一点，以及两个 skill 模式（observe 与 distill）如何写入和晋升它。
tags: [openwiki-cc, experience-layer, finalizer, skills, wikiskill]
generated: { by: group/free, at: 2026-12-13T09:49:44Z }
---

# 经验层

`openwiki/` 下其余每一页都派生自仓库证据，并在证据变化时被重写。`openwiki/experience/`
是唯一不被重写的子树。它跨会话积累：agent 和人把自己遇到的模式连同证据一起归档，后续的流程
再把反复出现的那些晋升为 skill 提案。

这一个差异 —— 积累而非再生 —— 就是全部设计。下文的一切，都为了让生成机制不触碰这棵子树而
存在。

## 生命周期冲突

两个生命周期是不兼容的，而不只是不同：

| | `openwiki/` 的其余部分 | `openwiki/experience/` |
|---|---|---|
| 事实来源 | 仓库代码 | agent 执行痕迹 |
| 生命周期 | 每趟运行都从证据重新生成 | 跨运行积累 |
| 不变量 | 一次 no-op 运行后每个文件逐字节不变 | 每次运行都允许追加历史 |

失败模式是具体的。如果 `experience/` 下的一页进入了 Phase 1 planner 的页面清单，它会被交给
一个 Phase 2 worker，其提示词要求研究仓库并写出该页。这个 worker **没有痕迹可读** —— 那些
观察来自会话，而不是它能 grep 的文件 —— 于是它把代码文档写进了原本放观察内容的位置。Step 3b
随后把结果重盖 `generated` 戳。一次更新就无声地摧毁这一节，而下一次运行无从得知丢了任何东西。

所以这棵子树不是靠约定保护的。它由三道结构性守卫保护，每道对应一个能触到它的流程。

## 守卫 1 —— finalizer 的目录排除

`scripts/openwiki-finalize.py` 在模块层声明这道接缝：

```python
EXCLUDED_DIRS = {"experience", "decisions"}
EXCLUDED_FILES = {"glossary.md"}
```

（`scripts/openwiki-finalize.py:59-67`）。`EXCLUDED_DIRS` 按**任意深度的目录名**匹配，
这是廉价版本：一个真的想要一个叫 `experience` 的文档概念目录的仓库，只能另选名字。
`EXCLUDED_FILES` 只匹配 **wiki 根**下的同名文件，判定走 `_excluded_page(path, wiki)`
（`scripts/openwiki-finalize.py:70`）—— 所以 `concepts/glossary.md` 仍是一个普通页。两个
集合合起来就是本项目的非证据区：体验层是积累的，`glossary.md` 与 `decisions/` 是手写的
（见 [术语表与决策记录](glossary-and-decisions.md)），两者都不派生自仓库证据。

它被应用在两处，而第二处并非冗余。

**在 `_iter_dirs`（`scripts/openwiki-finalize.py:230`）里。** 这个生成器是整个脚本的文件系统
接缝。`markdown_files` 沿它遍历，而 `markdown_files` 喂给 `pass_frontmatter`、`pass_links`、
`write_state` 和 `pass_provenance`。它的子目录过滤器是：

```python
if is_real_dir and child.name not in EXCLUDED_DIRS:
    yield from _iter_dirs(child)
```

因为过滤器闸的是*递归*，排除 `experience` 就一次性把整棵子树从全部四个 pass 中移除。不会有
front matter 被回填，不会有断链被标注，不会有正文哈希被快照，也不会有任何 `generated:`
戳落上去。

**在 `render_index`（`scripts/openwiki-finalize.py:335`）里。** 子目录循环在决定是否链接一个
子目录之前，显式跳过 `EXCLUDED_DIRS`：

```python
if child.is_dir() and not child.is_symlink():
    if child.name in EXCLUDED_DIRS:
        if (is_root
                and (child / "index.md").is_file()
                and _has_real_markdown(child, wiki)):
            entries.append(...)   # the one deliberate link, below
        continue
    if _has_real_markdown(child, wiki):
        ...
```

这第二处检查是承重的，原因在于 `_iter_dirs` 的写法：**它在过滤任何东西之前先产出自己的
参数本身。** `_has_real_markdown(child, wiki)` 调用 `_iter_dirs(child)`，而后者会先产出 `child`
本身 —— 所以对 `openwiki/experience` 调用它会列出该目录自己的 `decisions.md` 和任何
`candidates/*.md`（`index.md` 在 `RESERVED` 里，无论无何都会被过滤掉），并报告"有真页面"。
没有这个显式跳过，*每一个*父索引都会长出一条指向该层的条目 —— 包括嵌套的
`concepts/experience/`，那正是这个排除要抓住的情形。`pass_indexes` 不需要第三处检查：它的
目录清单来自 `_iter_dirs(wiki)`，后者从不产出 `experience`，所以其内部从不会写出任何
`index.md`。

### 刻意写入的那一个链接

在那个跳过内部，且只在那里，`render_index` 产出一条固定的条目（OW-9）：

```
- [Experience](experience/index.md)
```

三个条件闸住它，每一条都对应这条目可能造成伤害的一种方式：

| 条件 | 原因 |
| -- | -- |
| `is_root` | 嵌套的 `experience/` 是一个错误。链接它会将其合法化；`report_excluded_dirs` 转而发出警告。 |
| `(child / "index.md").is_file()` | `pass_links` 紧跟在 `pass_indexes` 之后运行。指向缺失目标的链接会在同一趟运行里被标注为断链。 |
| `_has_real_markdown(child)` | 只有索引的空壳背后什么都没有，所以它被当作任何其他空目录对待。 |

它划出的区分是*写入*与*链接*之间的区分。不写入该层内部是不变量，它仍然绝对成立 —— 这条
条目住在根 `index.md` 里，那是 finalizer 本就拥有并整体再生的文件。它指向的手写的
`experience/index.md` 从不被触碰。

### 为什么 `RESERVED` 不是这道接缝

这是最容易搞错的区分。`RESERVED`
（`scripts/openwiki-finalize.py:33`）——
`{index.md, log.md, _plan.md, _sidebar.md, INSTRUCTIONS.md}` —— 看起来像排除机制，但它
不是。它以 `path.name in RESERVED` 匹配：一个**文件名**过滤器，在 `pass_frontmatter`、
`write_state`、`pass_provenance`、`_has_real_markdown` 和 `render_index` 中对单个文件检查。
它从不闸目录递归，所以往它里面加一个目录名什么也排除不了 —— 遍历仍会下探，其下每个非保留
文件仍会被重写。

**规则：一个新的受保护目录放进 `EXCLUDED_DIRS`，绝不放进 `RESERVED`；单个受保护文件放进
`EXCLUDED_FILES`（它在 wiki 根比对文件名），也不要放进 `RESERVED`。** 这本身正是该层
归档的第一条候选
（`openwiki/experience/candidates/reserved-set-filters-filenames-not-directories.md`）。

## 守卫 2 —— planner 被告知绝不规划它

finalizer 的排除挡住确定性 pass，挡不住模型。Phase 1 planner 的提示词带有一句话，与生成
索引页的既有排除并排：

> The /openwiki/experience/ subtree is an accumulated experience layer written by
> observe mode, not documentation derived from repository evidence, so never include a
> page under it in the plan.

它住在唯一的 agent 定义
[`.agents/skills/openwiki/SKILL.md`](../.agents/skills/openwiki/SKILL.md) —— 每个宿主都加载
的同一个文件 —— 里，而 `scripts/test_finalize.py` 的 `DOCS` 指向这一个路径，所以下面的
测试会在这句话离开该文件的那刻失败。

同一段共享纪律还有一条并列的手写区规则：`openwiki/glossary.md` 与 `openwiki/decisions/`
永不进计划、永不重写或补 front matter，因为它们是 `openwiki-terms` 技能或人手写的内容
（见 [术语表与决策记录](glossary-and-decisions.md)）。

## 守卫 3 —— gate hook 忽略观察（已移除）

gate hook 已不存在（后台自动更新被禁止）。经验子树仍然被排除在规划之外，也被排除在 skill
内部的 Step 0 脏树检查之外。

## 磁盘上的契约

```
openwiki/experience/index.md          one line per candidate: PROBLEM + ROOT CAUSE + FIX
openwiki/experience/candidates/       one page per candidate, with evidence
openwiki/experience/decisions.md      promoted and rejected, rejections kept in full
```

**`index.md`** 以 `# Experience` 为标题，按 slug 排序的条目：

```markdown
- [<slug>](candidates/<slug>.md): PROBLEM + ROOT CAUSE + FIX in one or two sentences.
```

索引行才是真正被读的部分。它带全三个部分，让读者不必打开页面就能判断相关性 —— 这个格式直接
取自 WikiSkill，因为它陈述的目的相同。

**`candidates/<slug>.md`** 带 front matter 键 `slug`、`trigger`（问题浮现时正在做什么）和
`sessions`（agent 宿主自己的会话或对话标识符的只追加清单 —— 绝不是 git SHA 或 ISO 日期，
两者都能在一次工作内重复，会让下文的两会话复发闸失效），然后是三个标题：`## Evidence`、
`## Friction`、`## Would have changed`。slug 是 kebab-case，命名**问题而非修复**。

一个候选起步时既没有 `decided` 也没有 `decision_date`。Distill 模式是这两个键唯一的写入者：
一旦它对某个候选作出裁决，它就把 `decided: accepted|rejected` 和
`decision_date: <ISO date>` 盖到那个候选的 front matter 上，让文件自带自己的裁决，而不只
依赖 `decisions.md` 保持同步。已带 `decided` 的候选绝不被重新提案，无论 `decisions.md` 说
什么。

**`decisions.md`** 以 `# Decisions` 为标题，每个裁决一节，含模式、候选 slug 及其会话数、
完整的提案 skill 文本，以及带理由的裁决。完整提案文本**即使在被拒绝时也保留**。这不是收藏
情怀：WikiSkill 的第一条规则是"不要重新提案已经试过并被拒绝的东西"，而被剥掉提案的裁决无法
在下个月同一个提案再次出现时认出它。

注意这里的 front matter 没有 `generated:` 也没有 `openwiki_generated` 字段，并且永远不会
有 —— 那正是守卫 1 在起作用。这些页面是手写的，不是生成的。

## 两个模式

**observe 模式**
（[`.agents/skills/openwiki/commands/observe.md`](../.agents/skills/openwiki/commands/observe.md)，
由请求记录或捕获某个模式触发）在有人遇到值得保留的摩擦时，于会话内恰好追加一条候选。把它
接到 wiki 运行的 Phase 2 worker 遇到的摩擦上 —— worker 需要而它的 `seedPaths` 没提供的
证据 —— 在这个版本里没有接线：worker 提示词没有摩擦上报步骤，所以什么也没被捕获。接线意味着
改 Phase 2 worker 提示词，而其契约有意以 "Write only `${job.path}`. Do not create,
edit, or delete another wiki page." 收尾。

它的规则，按其重要频率排序：

- **证据或拒绝。** 每条候选携带一条代码引用，指名符号 —— 函数、常量或类 —— 并引用那一行
  （`file:line` 是可选的便利，绝非引用的标识，因为这棵子树从不被再生，而裸行号会随周围
  文件变化而无声失效），或一条命令及其实际观察到的输出，或一个 commit SHA。没有证据的
  条目被拒绝，而不是被归档。回忆不是证据；转述你没有运行过的输出也不是证据。
- **先读 `decisions.md`。** 已在那里被拒绝的模式不再归档。
- **不许重复。** 如果已有候选覆盖该模式，把会话标识符追加到那个候选的 `sessions` 清单，
  而不是另起一页 —— 除非该标识符已是最后一项（同一次工作，什么也不变），或该候选带
  `decided:` 键，那时模式已被裁决过，改而归档一条新候选。
- **别处一概不写**，不提案 skill，不归档在任何仓库都成立的风格性观察 —— 那些属于 engram 的
  个人范围，不属于这个仓库的 wiki。

**distill 模式**
（[`.agents/skills/openwiki/commands/distill.md`](../.agents/skills/openwiki/commands/distill.md)，
由请求蒸馏或晋升模式触发）先读 `openwiki/experience/decisions.md`，并跳过任何已在那里
**任一方向**被裁决的模式 —— 被拒绝的以免重造同一提案，被接受的因为它产出的 skill 已存在，
重新提案只会浪费一次评审并带来重复 skill 的风险。它读 `candidates/`，丢弃自身 front matter
已带 `decided` 的候选（无论 `decisions.md` 说什么都成立），把剩下的按**根因**而非表面症状
分组，数每组的去重 `sessions` 条目，只在计数为二或更多时提案 skill。单会话候选被留下：不
提案，也不删除 —— 只出现过一次的模式是一则轶事，不是噪音。每份提案报告模式、其背后的
slug、引用的证据、它提案的 skill，以及要什么成立这个判断才是错的。然后由人接受或拒绝，裁决
被追加到 `decisions.md`，裁决背后的每个候选被盖上 `decided` 和 `decision_date`。Distill
提案；它从不写 skill 文件。

## 取代奖励信号的两个约束

这个设计移植自 WikiSkill（arXiv:2608.27454），其接受/拒绝循环是自主的，因为它有奖励信号：
每次迭代的基准准确率，记录在 `skill-impact.md` 里。一份没有可证伪信号的模式日志会无界增长，
无法排序，也给不出任何让蒸馏 pass 据以修剪的依据。

这次移植没有分数。两个更便宜的约束顶上：

1. **每条条目带证据** —— 指名符号并引用该行的引用（`file:line` 可选），一条命令及其观察到
   的输出，或一个 commit。
2. **晋升要求复发** —— 提案之前有两个或更多独立会话。

直说：**两者都比基准弱。** 证据证明一条条目关于真实的东西，不证明对它采取行动会改善任何
事；复发证明一个模式重复过，不证明一个 skill 本会有帮助。它们被选中，是因为基准也会有、而
奖励信号并非必需的那一个性质：**后续运行可以核对它们。** 缺失的证据字段是机械可检测的，
长度为一的 `sessions` 清单是机械可数的。因为两个约束都不度量结果，distill 模式中的人工
批准步骤不是临时的谨慎 —— 它就是缺失信号补上的地方。

## 守住每个不变量的测试

全部在 `scripts/test_finalize.py`：

- **`TestExcludedDirs`**（第 247 行）种下一棵已填充的 `experience/` 树，并逐个 pass 断言它
  对写入不可见：没有 front matter 被回填，内部没有 `index.md` 被写出，手写的
  `experience/index.md` 逐字节不变，其下的断链不被标注，也没有 provenance 戳落到它上面。
  它还从两侧钉死导航例外 —— 根索引恰好带一条 `experience/index.md` 条目且该条目在
  `pass_links` 后未被标注，而嵌套的 `experience/`、无索引的那个、以及只有索引的空壳都保持
  未链接。每个用例直接调用该 pass，所以回归会指名是哪个 pass 坏了。
- **`TestVersionBanner`**（第 402 行）以子进程运行 CLI，并断言版本行在正常运行、
  `--snapshot` 模式和目录不存在的提前返回中都会到达 stdout。第四个用例把 `VERSION` 钉在
  `package.json` 上，所以脚本报出的号码永远是用户按之安装的那个。
- **`TestIdempotence.test_a_populated_experience_layer_stays_byte_identical`**（第 914 行）
  把完整 CLI 跑两遍 —— snapshot 再 finalize，两轮 —— 并逐字节比较每个 `.md`。这是端到端
  版本：它能抓住只对单个 pass 成立、却在多个 pass 的交互中泄漏的排除。
- **`TestDocClaims.test_planner_is_told_never_to_plan_the_experience_subtree`**（第 1467 行）
  断言 planner 那句话存在于 `.agents/skills/openwiki/SKILL.md` —— 每个宿主都加载的唯一
  定义 —— 里，所以这道守卫无法无声地离开 planner 提示词。
- **`TestShippedCopy`**（第 1329 行）断言随包发布在 `.agents/skills/openwiki/scripts/`
  下的 finalizer 与 `scripts/` 下的一致 —— 所以只在一处副本里改 `EXCLUDED_DIRS` 会让整套
  测试失败。

## 在哪里扩展它

- **保护另一个积累型目录**：把它的名字加进 `EXCLUDED_DIRS`，扩展 `SKILL.md` 里的 planner
  那句话，扩展 gate 过滤器，并加一个 `TestExcludedDirs` 形状的用例。不要碰 `RESERVED`。
- **明确不在范围内**（重新考虑其中任何一条都是设计变更而非微调）：通过 hook 自动捕获，
  那只产出体量而非证据，且没有信号把它修剪回去；跨仓库捕获，engram 的个人范围已覆盖它；
  以及让 `distill` 自己写出它提案的 skill。
- **开放且暂缓**：`openwiki/experience/` 应当提交进 git 还是被 gitignore。提交让观察共享
  且可评审，也是当前设定所假定的；忽略则让这一层变成每开发者一份，并彻底消除 gate-hook
  问题。这个选择不改变上面任何代码。

参见：[architecture.md](architecture.md)（这些守卫所处的运行生命周期），以及
[quickstart.md](quickstart.md)（任务路由）。
