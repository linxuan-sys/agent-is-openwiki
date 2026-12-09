---
slug: reserved-set-filters-filenames-not-directories
trigger: 执行经验层计划的 Task 1（把 openwiki/experience/ 从 finalizer 排除）时踩到
sessions:
  - 8ac89a2
---

# 看起来像目录排除接缝的文件名匹配集合，其实不是

## 证据

`RESERVED`，`scripts/openwiki-finalize.py` 的模块级常量：`RESERVED =
{"index.md", "log.md", "_plan.md", "_sidebar.md", "INSTRUCTIONS.md"}`。它在五处被
检查，形式都是 `path.name in RESERVED`——函数 `pass_frontmatter`（`if
path.name in RESERVED:`）、函数 `_has_real_markdown`（`... and child.name not
in RESERVED:`）、函数 `render_index`（`elif child.suffix == ".md" and
child.name not in RESERVED:`）、函数 `write_state`（`if path.name in
RESERVED:`）、函数 `pass_provenance`（`if path.name in RESERVED:`）——都是对文件
basename 的检查，跑在 `markdown_files`/`_iter_dirs` 已经产出的路径上。`RESERVED`
从不决定哪些目录会被走到；真正的目录闸门是函数 `_iter_dirs`（`if
is_real_dir and child.name not in EXCLUDED_DIRS:`），它会递归进每一个真实（非
符号链接）且名字不在 `EXCLUDED_DIRS` 里的子目录——那是另一个模块级常量
（`EXCLUDED_DIRS = {"experience"}`）。finalizer 的全部四个 pass
（`pass_frontmatter`、`pass_indexes`、`pass_links`、`pass_provenance`）都经
`_iter_dirs` 触达文件系统，所以 `EXCLUDED_DIRS` 是让整个子树隐形的唯一接缝。

## 摩擦

读代码之前，`RESERVED` 看起来就是把 `"experience"` 加进去、让 finalizer 远离
`openwiki/experience/` 的天经地义的位置——它读起来就像一份排除清单。但往一个用
`path.name in RESERVED` 匹配的集合里加目录名什么也改变不了：那个检查只看得到调用方
已经下钻进目录之后交给它的文件 basename。真正的修法要求找到目录递归本身在哪里决
定，也就是把 `markdown_files` 追溯回 `_iter_dirs`，而不是相信作用域里那个名字看
着就对劲的集合。

## 当时若有一条技能会怎样

一条写着"从递归文件系统 pass 里排除路径时，找那个走目录的函数（`os.walk`/
`iterdir` 的递归点），别找名字里带 'reserved' 或 'excluded' 的最近集合字面量"
的技能，会直接把人指向 `_iter_dirs` 而不是 `RESERVED`，整个走错接缝的弯路一步
都不会发生。
