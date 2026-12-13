# 术语表

这份表覆盖 agent-is-openwiki 自己的词：一次 wiki 运行里反复出现、但源码里不会解释的那几个。

## 术语

**手写区**:
`openwiki/glossary.md` 与 `openwiki/decisions/` 两处不由仓库证据派生的内容，只由人或 `openwiki-terms` 技能写入。
_Avoid_: 手写文档、非生成页面

**滚动基线**:
仓库根 `.openwiki-run.json` 里保存的每页正文哈希，上一次收尾写回、本次运行作为起点，让顺序不再敏感。
_Avoid_: 快照、缓存

**空转检查**:
update 模式在模型工作之前跑的判断：工作树与提交里没有相关变化就不跑模型，只刷新时间戳。
_Avoid_: 增量检查、noop 检测
