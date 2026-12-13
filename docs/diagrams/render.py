#!/usr/bin/env python3
"""Render README 的流程图与序列图到 PNG。

用法：python3 docs/diagrams/render.py
依赖：graphviz 的 dot、matplotlib、Noto Sans CJK（系统字体）。

图源就写在本文件里：DOT 描述流程图，matplotlib 画序列图。改图就改这里，
再跑一次，README 里引用的 PNG 会原地更新。
"""

import pathlib
import subprocess
import tempfile

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = pathlib.Path(__file__).resolve().parent
FONT = "Noto Sans CJK SC"
plt.rcParams["font.family"] = FONT
plt.rcParams["axes.unicode_minus"] = False

DOT_HEAD = """digraph G {{
  graph [rankdir={rank}, bgcolor="white", pad=0.3, nodesep=0.35, ranksep=0.45,
         fontname="{font}", fontsize=13];
  node  [shape=box, style="rounded,filled", fillcolor="#f4f6fa",
         color="#8a94a6", penwidth=1.1, fontname="{font}", fontsize=13,
         margin="0.16,0.09"];
  edge  [color="#5b6472", arrowsize=0.7, fontname="{font}", fontsize=11,
         fontcolor="#3d4450"];
"""

FLOW = {
    "01-pipeline": dict(
        rank="LR",
        nodes=[
            ("u", "人在会话里说<br/>Initialize / Update"),
            ("h", "宿主 agent<br/>Claude / Pi / Codex / OpenCode"),
            ("s", "SKILL.md<br/>流程与规则"),
            ("g", "git 只读命令<br/>status / diff / log"),
            ("f", "openwiki-finalize.py<br/>确定性收尾"),
            ("w", "openwiki/ 页面"),
            ("st", ".openwiki-run.json<br/>.openwiki-claims.db"),
            ("t", "openwiki-terms<br/>术语表与决策记录"),
        ],
        edges=[("u", "h"), ("h", "s"), ("s", "g"), ("s", "f"),
               ("g", "w"), ("f", "w"), ("f", "st"), ("s", "t"), ("t", "w")],
    ),
    "02-install": dict(
        rank="TB",
        nodes=[
            ("i", "npm install -g agent-is-openwiki"),
            ("c", "wiki install claude|pi|codex|opencode|other"),
            ("l", "~/.&lt;host&gt;/skills/{openwiki, openwiki-terms}<br/>符号链接指向包内 .agents/skills/"),
            ("k", "宿主专属接线<br/>Claude: settings.json SessionStart<br/>"
                  "Pi: extensions/openwiki-wiki-context.ts<br/>Codex: hooks.json<br/>"
                  "OpenCode: 上下文插件"),
            ("n", "会话开始 → 当前目录有 openwiki/<br/>→ 注入一句提示"),
            ("u", "wiki uninstall &lt;host&gt;"),
            ("r", "删链接、摘钩子<br/>只摘自己那一条"),
        ],
        edges=[("i", "c"), ("c", "l"), ("c", "k"), ("k", "n"), ("u", "r")],
    ),
    "03-route": dict(
        rank="TB",
        nodes=[
            ("a", "收到 wiki 任务"),
            ("b", "openwiki/ 存在吗"),
            ("c", "init<br/>从源码新建整本 wiki"),
            ("d", "人在说什么"),
            ("e", "update<br/>增量"),
            ("f", "只读检索<br/>不写任何文件"),
            ("g", "Step 0 空转检查"),
            ("h", "Step 2 写空基线"),
        ],
        edges=[("a", "b"), ("b", "c"), ("b", "d"), ("d", "e"), ("d", "c"),
               ("d", "f"), ("e", "g"), ("c", "h")],
        edge_labels={("b", "c"): "否", ("b", "d"): "是",
                     ("d", "e"): "更新 / 刷新 / 同步",
                     ("d", "c"): "初始化 / 重建", ("d", "f"): "提问 / 查资料"},
    ),
    "04-step0": dict(
        rank="TB",
        nodes=[
            ("a", "读 openwiki/.last-update.json"),
            ("b", "有 gitHead 吗"),
            ("c", "git rev-parse HEAD<br/>git status --short -uall<br/>"
                  "git diff --name-only gitHead..HEAD"),
            ("d", "剔除豁免路径<br/>.last-update.json / glossary.md<br/>"
                  "decisions/** / experience/**<br/>三个 .openwiki-* 状态文件"),
            ("e", "剩下的改动为空<br/>且 HEAD == gitHead<br/>或区间全在 openwiki/ 内"),
            ("stop", "刷新时间戳<br/>报告 wiki already current<br/>停"),
            ("go", "进 Step 1"),
        ],
        edges=[("a", "b"), ("b", "c"), ("b", "go"), ("c", "d"), ("d", "e"),
               ("e", "stop"), ("e", "go")],
        edge_labels={("b", "go"): "否", ("e", "stop"): "是", ("e", "go"): "否"},
    ),
    "05-window": dict(
        rank="LR",
        nodes=[
            ("s", "git status --short -uall"),
            ("d", "git diff --name-only gitHead..HEAD"),
            ("l", "update 定向<br/>git log gitHead..HEAD --name-status"),
            ("l2", "init 定向<br/>git log -20 --name-status"),
            ("m", "合并成变更清单"),
            ("x", "再剔一次同样的豁免路径"),
            ("e", "Git 变更摘要<br/>交给 Step 3 规划者"),
            ("p", "受影响页<br/>= 与路径相交的系统<br/>+ 导航 + 跨页一致性"),
        ],
        edges=[("s", "m"), ("d", "m"), ("l", "m"), ("l2", "m"), ("m", "x"),
               ("x", "e"), ("e", "p")],
    ),
    "06-snapshot": dict(
        rank="TB",
        nodes=[
            ("a", "openwiki-finalize.py --snapshot openwiki"),
            ("b", "状态文件可读吗"),
            ("c", "只迁移 front matter<br/>保留既有基线"),
            ("d", "重建：迁移 + 全量快照<br/>并大声报出来"),
            ("e", "全量快照"),
            ("f", "wiki 目录存在吗"),
            ("g", "写空基线 []<br/>init 第一步"),
            ("h", "逐页 sha256 → .openwiki-run.json<br/>刷新源文件哈希 → claims 库"),
        ],
        edges=[("a", "b"), ("b", "c"), ("b", "d"), ("b", "e"), ("e", "f"),
               ("f", "g"), ("f", "h")],
        edge_labels={("b", "c"): "是", ("b", "d"): "文件在但读不出",
                     ("b", "e"): "文件不存在", ("f", "g"): "否", ("f", "h"): "是"},
    ),
    "08-finalize": dict(
        rank="TB",
        nodes=[
            ("a", "indexes<br/>重建每层 index.md"),
            ("b", "links<br/>坏链只加注释"),
            ("c", "claims<br/>过期标记 stale"),
            ("d", "mermaid<br/>结构检查"),
            ("e", "provenance<br/>给本轮改动过的页盖戳"),
            ("f", "写回基线<br/>本轮正文哈希 = 下一轮起点"),
            ("g", "report excluded dirs<br/>嵌套手写区告警"),
        ],
        edges=[("a", "b"), ("b", "c"), ("c", "d"), ("d", "e"), ("e", "f"), ("f", "g")],
    ),
    "11-recovery": dict(
        rank="TB",
        nodes=[
            ("a", "Step 3 写到一半断了"),
            ("b", ".openwiki-plan.json 在吗"),
            ("c", "下次读计划<br/>从剩余页继续"),
            ("d", "重新规划"),
            ("e", "收尾照常跑"),
            ("f", "Step 0 下次判空转"),
            ("g", "顺手删计划文件<br/>避免半截计划被当恢复点"),
        ],
        edges=[("a", "b"), ("b", "c"), ("b", "d"), ("c", "e"), ("d", "e"),
               ("e", "f"), ("f", "g")],
        edge_labels={("b", "c"): "在", ("b", "d"): "不在", ("f", "g"): "空转"},
    ),
}


def dot_source(spec):
    lines = [DOT_HEAD.format(rank=spec.get("rank", "TB"), font=FONT)]
    for name, label in spec.get("clusters", {}).values():
        pass
    for cluster, (title, members) in spec.get("clusters", {}).items():
        lines.append('  subgraph %s {' % cluster)
        lines.append('    label="%s"; style="rounded,dashed"; color="#b6bfcc";'
                     ' fontsize=12; fontcolor="#5b6472";' % title)
        for m in members:
            lines.append("    %s;" % m)
        lines.append("  }")
    for node, label in spec["nodes"]:
        lines.append("  %s [label=<%s>];" % (node, label))
    labels = spec.get("edge_labels", {})
    dashed = spec.get("dashed", set())
    for a, b in spec["edges"]:
        attrs = []
        if (a, b) in labels:
            attrs.append('label="%s"' % labels[(a, b)])
        if (a, b) in dashed:
            attrs.append('style=dashed')
        lines.append("  %s -> %s%s;" % (a, b, (" [" + ", ".join(attrs) + "]") if attrs else ""))
    lines.append("}")
    return "\n".join(lines)


def render_dot(name, spec):
    png = OUT / ("%s.png" % name)
    with tempfile.NamedTemporaryFile("w", suffix=".dot", encoding="utf-8") as fh:
        fh.write(dot_source(spec))
        fh.flush()
        subprocess.run(["dot", "-Tpng", "-Gdpi=160", fh.name, "-o", str(png)], check=True)
    return png


def sequence(name, title, participants, messages):
    """画一张时序图：顶部一条表头带、竖生命线、横向消息箭头、可选的 loop 框。"""
    rows = len(messages)
    fig, ax = plt.subplots(figsize=(9.6, max(3.4, 1.2 + 0.66 * rows)))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    n = len(participants)
    xs = [0.13 + i * (0.74 / max(n - 1, 1)) for i in range(n)]

    ax.add_patch(FancyBboxPatch((0.02, 0.9), 0.96, 0.075,
                                boxstyle="round,pad=0.006,rounding_size=0.02",
                                facecolor="#eef1f7", edgecolor="#8a94a6",
                                linewidth=1.1))
    for i, ((key, label), x) in enumerate(zip(participants, xs)):
        ax.text(x, 0.937, label, ha="center", va="center", fontsize=11.5)
        if i:
            mid = (xs[i - 1] + x) / 2
            ax.plot([mid, mid], [0.9, 0.975], color="#8a94a6", linewidth=1.0)
    for x in xs:
        ax.plot([x, x], [0.06, 0.9], color="#b6bfcc", linewidth=1.0,
                linestyle=(0, (4, 3)))

    index = {key: x for (key, _), x in zip(participants, xs)}
    step = min(0.10, 0.82 / max(rows, 1))
    y = 0.86 - step

    def arrow(x1, y1, x2, y2, dashed=False, rad=0.0):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                                     mutation_scale=11, color="#5b6472",
                                     linewidth=1.1, connectionstyle="arc3,rad=%s" % rad,
                                     linestyle="--" if dashed else "-"))

    def note(x, y, text, ha="center"):
        ax.text(x, y, text, ha=ha, va="center", fontsize=10.5, color="#3d4450",
                bbox=dict(boxstyle="round,pad=0.18", facecolor="white",
                          edgecolor="none"))

    pending = []
    for msg in messages:
        if msg[0] == "loop":
            pending.append([msg[1], y, None])
            y -= step
            continue
        if pending and pending[-1][2] is None:
            pending[-1][2] = y
        if msg[0] == "self":
            _, who, text = msg
            x = index[who]
            ax.plot([x, x + 0.035, x + 0.035], [y + 0.008, y + 0.008, y - 0.008],
                    color="#5b6472", linewidth=1.1)
            ax.add_patch(FancyArrowPatch((x + 0.035, y - 0.008), (x, y - 0.008),
                                         arrowstyle="-|>", mutation_scale=10,
                                         color="#5b6472", linewidth=1.1))
            note(x + 0.05, y, text, ha="left")
        else:
            _, src, dst, text = msg
            x1, x2 = index[src], index[dst]
            arrow(x1, y, x2, y)
            note((x1 + x2) / 2, y + step * 0.62, text)
        y -= step

    for label, y_top, y_bottom in pending:
        bottom = (y_bottom if y_bottom is not None else y + step) - step * 0.2
        ax.add_patch(FancyBboxPatch((0.035, bottom), 0.93, y_top - bottom,
                                    boxstyle="round,pad=0.004,rounding_size=0.01",
                                    facecolor="none", edgecolor="#b6bfcc",
                                    linewidth=1.0, linestyle="--"))
        ax.text(0.045, y_top - 0.012, label, ha="left", va="top",
                fontsize=10.5, color="#5b6472")

    png = OUT / ("%s.png" % name)
    fig.savefig(png, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return png


def authored():
    """手写区：两条泳道 + 中间注释，画死坐标，避免自动布局把箭头绞在一起。"""
    fig, ax = plt.subplots(figsize=(9.6, 6.2))
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 7.6)
    ax.axis("off")

    def box(x, y, w, text, fill="#f4f6fa"):
        ax.add_patch(FancyBboxPatch((x - w / 2, y - 0.42), w, 0.84,
                                    boxstyle="round,pad=0.04,rounding_size=0.12",
                                    facecolor=fill, edgecolor="#8a94a6", linewidth=1.1))
        ax.text(x, y, text, ha="center", va="center", fontsize=11.5)

    def link(p, q, text="", dashed=False, rad=0.0, both=False, tx=None, ty=None):
        style = "<|-|>" if both else "-|>"
        ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=11,
                                     color="#5b6472", linewidth=1.1,
                                     connectionstyle="arc3,rad=%s" % rad,
                                     linestyle="--" if dashed else "-",
                                     shrinkA=2, shrinkB=2))
        if text:
            ax.text(tx if tx is not None else (p[0] + q[0]) / 2,
                    ty if ty is not None else (p[1] + q[1]) / 2 + 0.22,
                    text, ha="center", va="center", fontsize=10.5,
                    bbox=dict(boxstyle="round,pad=0.16", facecolor="white",
                              edgecolor="none"))

    ax.add_patch(FancyBboxPatch((0.25, 2.9), 3.9, 4.3, boxstyle="round,pad=0.06",
                                facecolor="none", edgecolor="#c3cad6",
                                linestyle="--", linewidth=1.0))
    ax.text(0.45, 7.05, "生成侧（模型按证据写）", fontsize=10.5, color="#5b6472",
            ha="left")
    ax.add_patch(FancyBboxPatch((7.7, 1.0), 4.05, 6.2, boxstyle="round,pad=0.06",
                                facecolor="none", edgecolor="#c3cad6",
                                linestyle="--", linewidth=1.0))
    ax.text(7.9, 7.05, "手写侧（人拍板）", fontsize=10.5, color="#5b6472", ha="left")

    box(2.2, 6.2, 3.3, "SKILL.md 第 3 步")
    box(2.2, 4.8, 3.3, "只写 openwiki/ 页面")
    box(2.2, 3.4, 3.3, "收尾 pass")
    box(9.6, 6.2, 3.4, "glossary.md")
    box(9.6, 4.8, 3.4, "decisions/NNNN-slug.md")
    box(9.6, 3.4, 3.4, "decisions/index.md")
    box(5.9, 1.6, 3.4, "openwiki-terms\n记一个词 / 一个决定")
    box(9.6, 1.6, 3.4, "根索引 index.md")

    link((2.2, 5.78), (2.2, 5.22))
    link((2.2, 4.38), (2.2, 3.82))

    link((3.85, 5.0), (7.9, 5.9), "正文相对链接", both=True)
    link((3.85, 4.6), (7.9, 4.8), "", both=True)
    link((3.85, 3.4), (7.9, 3.4), "", dashed=True)
    ax.text(5.55, 3.72, "收尾不碰手写区：不补格式、不盖戳、不校验链接",
            ha="center", va="center", fontsize=10.5, color="#3d4450",
            bbox=dict(boxstyle="round,pad=0.22", facecolor="white", edgecolor="none"))

    link((6.55, 1.95), (7.9, 4.75), "", rad=-0.10)
    link((6.55, 1.6), (7.9, 3.45), "", rad=0.0)
    ax.text(6.15, 2.85, "写入并补索引条目", ha="right", va="center", fontsize=10.5,
            color="#3d4450",
            bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor="none"))

    link((9.6, 2.02), (9.6, 2.98), "", rad=0.0)
    ax.text(11.45, 2.5, "存在\n才发一条", ha="center", va="center", fontsize=10.5,
            color="#3d4450")

    png = OUT / "10-authored.png"
    fig.savefig(png, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return png


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, spec in FLOW.items():
        print("rendered", render_dot(name, spec).name)

    print("rendered", authored().name)

    print("rendered", sequence(
        "07-pagework",
        "Step 3 页面工作",
        [("p", "规划者"), ("w", "页面写作"), ("l", "claims 账本"), ("f", "文件系统")],
        [
            ("msg", "p", "f", "读变更窗口与现有页"),
            ("self", "p", "排出本轮要写的页"),
            ("loop", "loop 每一页", 0, 3),
            ("msg", "w", "f", "读源码、测试、配置"),
            ("msg", "w", "f", "写 openwiki/xxx.md"),
            ("msg", "w", "l", "claims-submit 页 id + 证据清单"),
            ("self", "l", "校验行号、记哈希"),
            ("msg", "w", "f", "汇总本轮写了什么"),
        ]).name)

    print("rendered", sequence(
        "09-state",
        "三个状态文件",
        [("r1", "第 N 轮"), ("fs", "仓库根"), ("r2", "第 N+1 轮")],
        [
            ("msg", "r1", "fs", "--snapshot 读 .openwiki-run.json"),
            ("msg", "r1", "fs", "收尾写回新哈希"),
            ("msg", "r1", "fs", "写 .last-update.json 的时间与 gitHead"),
            ("msg", "r2", "fs", "Step 0 读 last-update.json 判空转"),
            ("msg", "r2", "fs", "--snapshot 读上一轮的基线"),
            ("msg", "r2", "fs", "--issues 看还有没有过期引用"),
        ]).name)


if __name__ == "__main__":
    main()
