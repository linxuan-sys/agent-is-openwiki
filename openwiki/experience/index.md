# 经验

- [reserved-set-filters-filenames-not-directories](candidates/reserved-set-filters-filenames-not-directories.md): `scripts/openwiki-finalize.py` 里的 `RESERVED` 看着像排除接缝，实际匹配方式是 `path.name in RESERVED`——只过滤文件名，从不拦截目录递归；真正的接缝是 `_iter_dirs`，由 `EXCLUDED_DIRS` 把守。修法：新目录加进 `EXCLUDED_DIRS`，不是 `RESERVED`。
