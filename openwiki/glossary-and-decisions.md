---
type: 子系统概念
title: 术语表与决策记录 —— 两个手写区
description: openwiki/glossary.md 与 openwiki/decisions/ 是仓库里唯一不由源码派生的内容：一个词指什么、当初为什么这么选。本页说明它们的格式、openwiki-terms 技能如何维护它们，以及 finalizer、planner 与 Step 0 如何一致地把它们当空气。
tags: [openwiki-cc, openwiki-terms, glossary, adr, hand-written]
generated: { by: group/free, at: 2026-12-13T13:02:01Z }
---

# 术语表与决策记录 —— 两个手写区

`openwiki/` 下几乎所有内容都能从源码重新推导：架构页、安装页、预览页，证据一变就该重写。
有两样东西推导不出来 —— **一个词到底指什么**，以及**当初为什么这么选**。它们只存在于人的
判断里，所以由第二个技能 `openwiki-terms` 直接写下来，与生成流程互不干涉。

## 为什么必须是两个技能

| | `openwiki` | `openwiki-terms` |
|---|---|---|
| 输入 | 仓库证据（源码、测试、git 历史） | 人的裁决 |
| 生命周期 | 每次运行按变更窗口刷新 | 只追加，跨运行累积 |
| 幂等判据 | 正文哈希不变就不盖新戳 | 与生成流程无关 |
| 产物 | 概念页、`quickstart.md`、目录 `index.md` | `glossary.md`、`decisions/NNNN-*.md` |

两条生命周期不兼容：生成流程的每一步都假设"当前源码是真相来源"，而术语与决策的真相来源
是人的决定。把后者塞进前者的流程里，要么得在每个 pass 上开例外，要么某次 update 会把人
写的段落当成过期内容重写。拆成两个技能、共用 `openwiki/` 这棵目录树，是代价最小的分法。

## 文件布局

```
openwiki/
├── glossary.md                 ← 术语表，一个文件
└── decisions/
    ├── 0001-slug.md            ← 一条决策一个文件
    └── 0002-slug.md
```

两处都是**惰性创建**：第一个术语定下来时才建 `glossary.md`，需要第一条决策时才建
`decisions/`。编号取目录里最大的加一、补零到四位。

格式文档与技能放在一起：`GLOSSARY-FORMAT.md` 与 `ADR-FORMAT.md`，都在
[`.agents/skills/openwiki-terms/`](../.agents/skills/openwiki-terms/SKILL.md)。

### 术语表格式

一个 `# 术语表` 加一个 `## 术语`，每条术语一行定义，最多一两句。规则里承重的三条：

- **有主见**：同一概念有多个词时选一个最好的，其余列进 `_Avoid_`。
- **只收本项目独有的词**：通用编程概念（超时、错误类型）不收，哪怕项目大量使用。
- **定义里提到别的术语就加粗**，把概念之间的关系写进句子。

### 决策记录格式

一条 ADR 可以只有一段：`# {简短标题}` 加一到三句「背景是什么、决定了什么、为什么」。
`Considered Options` 与 `Consequences` 只在确实增加价值时才写。代码说明**做什么**，ADR 补充
**为什么**，所以代码已经偏离某条 ADR 时不改旧文件 —— 写一条新的，在 `Considered Options` 里
说明旧做法为何被放弃，旧编号原样保留（编号是外部引用的锚点，删掉会让下一个号被复用）。

写 ADR 的门槛是三条**全部**成立：难以逆转、脱离上下文会令人意外、是真实权衡的结果。缺一条
就跳过 —— 容易逆转的决策很快就会自己逆转，不令人意外的没人会问为什么。

## 技能怎么用

`openwiki-terms` 由措辞触发：「记一下这个词」「记一下这个决定」「术语表」「决策记录」
「写个 ADR」。它只写上面两处，不生成页面、不刷新索引、不校验链接、不跑任何脚本。

会话中它是**主动**纪律，而不只是"读一下术语表"这种一行习惯：用户用的词与既有定义冲突时
当场指出；用户用含糊或一词多义的词时提出精确术语；讨论关系时编造边界场景做压力测试；术语
一定下来就立刻写盘，不攒批处理。写之前先读 `glossary.md`，让新定义与既有词汇不打架。

```
用户: 记一下这个词
   │
   ▼
openwiki-terms 技能 ──► openwiki/glossary.md
   │                └─► openwiki/decisions/000N-slug.md
   │
   └── 只追加，不改其他页

openwiki 技能 (update) ──► 概念页 / quickstart / index.md
   └── 跳过上面两处（非证据区）
```

## 排除机制：三处口径一致

两个手写区必须对每次生成运行**完全不可见**，否则一次 update 就会把它们当待生成的页面重写。
这件事由三处独立机制保证，改一处就得改其余两处：

1. **finalizer 的模块级常量**（`scripts/openwiki-finalize.py`）：
   ```python
   EXCLUDED_DIRS = {"experience", "decisions"}
   EXCLUDED_FILES = {"glossary.md"}
   ```
   `EXCLUDED_DIRS` 按任意深度的目录名匹配，于是 `decisions/` 一次性从四个 pass（front
   matter 回填、索引生成、链接标注、溯源盖戳）中消失；`EXCLUDED_FILES` 只在 wiki 根生效，
   由 `_excluded_page(path, wiki)` 判定 —— 所以 `concepts/glossary.md` 仍是普通页，会被
   正常回填与盖戳，这条区分由 `TestAuthoredArea.test_only_the_root_glossary_is_excluded` 守着。
2. **planner 纪律**：`SKILL.md` 的共享纪律明确写着手写区"永不放进 Phase 1 计划，永不重写、
   补 front matter 或删除，不参与链接校验与 claims 对账"。
3. **Step 0 / Step 1 的过滤**：空转检查与交给规划者的 Git 变更摘要都先剔掉同一组非证据
   路径 —— `.last-update.json`、`glossary.md`、`decisions/`、`experience/`，以及仓库根的
   `.openwiki-run.json`、`.openwiki-plan.json`、`.openwiki-claims.db` —— 它们的未提交改动
   不构成跑模型的理由，也不该让规划者以为要去动它们。

导航与[经验层](experience-layer.md)同一套路子：`render_index` 在根索引发固定条目，但只
指向真实存在的目标 —— `glossary.md` 在时链它，`decisions/index.md` 在时链 `decisions/`。
它们不进页面清单、不盖戳、不被链接校验，条目只是入口，不改变"手写区不是文档页"这个定位。

`decisions/index.md` 由 `openwiki-terms` 技能手写维护：每加一条 ADR 就追加一行链接，否则
整个 `decisions/` 目录没有入口。当前的两个入口是[术语表](glossary.md)与
[决策记录](decisions/index.md)。术语表不需要自己造链接，根索引那条就够；页面正文里提到这两个
区时仍用相对链接指过去，形成从代码文档到决策的双向路径（ADR 的「相关页面」小节负责反向）。

## 边界

- 不生成文档 wiki，不刷新页面，不校验链接 —— 那是 [`openwiki`](architecture.md) 技能的事。
- 不判断术语是否正确、决策是否明智，只负责写下来。
- 用户自己手写的条目同样有效：技能不校对、不覆盖、不补格式。

## 相关页面

- [architecture.md](architecture.md) —— 一次运行如何执行，以及 finalizer 的非证据区排除。
- [experience-layer.md](experience-layer.md) —— 另一个跨运行累积、豁免于生成的子树。
- [install-and-cli.md](install-and-cli.md) —— `wiki install` 如何把两个技能一起装进宿主。
