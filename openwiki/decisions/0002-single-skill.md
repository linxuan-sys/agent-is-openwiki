# 只保留一个技能，术语与决策改为纯手写区

0001 把术语表与决策记录交给第二个技能 `openwiki-terms`，代价是安装要建两条符号链接、两个
技能目录要同步发布、格式文档（`GLOSSARY-FORMAT.md`、`ADR-FORMAT.md`）要跟着技能走。实际
使用中这两处写入频率很低，而技能本身的维护成本（第二个 SKILL.md、两套格式文档、安装器里
的多技能分支）一直存在。所以删掉 `openwiki-terms`：`glossary.md` 与 `decisions/` 保持原格式，
直接由人编辑，finalizer 的排除机制（`EXCLUDED_DIRS`/`EXCLUDED_FILES`）原样保留。

## Considered Options

- **保留两个技能**（0001 的做法）：写入有纪律、有格式文档兜底，但每次安装/发布都要同步两份技能。
- **合并进 `openwiki` 技能**：会让生成流程的每一步都背上"别碰这两处"的例外，且 update 的精准
  刷新容易把手写内容当过期页重写 —— 这正是 0001 要避免的。
- **删掉技能、保留手写区**（采用）：排除机制不变，技能与格式文档的维护成本归零；格式靠本页
  文档说明。

## Consequences

安装只建一条符号链接；`package.json` 的 `files` 只发一个技能目录；会话通知文案改为直接声明
两处是手写区。手写区不再有"由技能主动提醒"的纪律，全靠人记得写 —— 这是有意接受的代价。

## 相关页面（Related）

- [0001 术语与决策单独成技能](0001-two-skills.md)
- [glossary-and-decisions.md](../glossary-and-decisions.md)
