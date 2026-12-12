---
type: 子系统概念
title: wiki view — 浏览器预览
description: agent-is-openwiki 背后的 `wiki view` 命令 —— 一个仅监听回环地址的静态服务器，带 SSE 实时重载与力导向图可视化；默认预览当前目录、面向任意 OpenWiki 风格 markdown 树，`/vault/` 图片路由只在 wiki 目录内解析并拒绝穿越、让页内截图内联显示；安全姿态建立在固定路由表与带 SRI 锁定的 CDN 资产之上，由两份配置的 TypeScript 零打包构建编译而成。
tags: [agent-is-openwiki, wiki-view, visualization, server, security]
generated: { by: group/free, at: 2026-12-11T21:06:05Z }
---

# `wiki view` — 浏览器预览

[`wiki view`](../scripts/bin.cjs) 在浏览器中打开一个 markdown 目录（默认就是当前
目录），呈现为一张可交互的力导向图 —— 节点是页面，大小随正文长度变化，颜色按
front matter 的 `type` 区分，边则是页面间的链接（相对 markdown 链接与 Obsidian
风格 wikilink）。它就是 agent 的图表纪律所要求的那次"过目"检查（见
[quickstart.md](quickstart.md)）：一种用来核对一次运行刚写出的 mermaid 围栏与链接
结构的方式。它面向任意 OpenWiki 风格的 markdown 树——不限于名为 `openwiki/` 的
目录；从不写入 wiki 内容。

## 命令

`view/src/cli.ts` 解析 `wiki view [wiki-dir] [--port N] [--no-open]`：

- **`[wiki-dir]`** —— 默认为**当前目录**（`wikiDir = "."`，`view/src/cli.ts:25`），
  经 `path.resolve` 解析为绝对路径后作为 `wikiRoot` 传给服务器
  （`view/src/cli.ts:60`）。文件头注一句 *"serve any markdown note directory (the
  current directory by default)"*（`view/src/cli.ts:2-5`）点明定位：预览不挑
  `openwiki/`，任何 markdown 笔记树都行；目录必须已存在，否则启动即报错退出
  （`assertWikiDir`，`view/src/server.ts:257`）。
- **`--port N`** —— 首选端口，默认 `4321`。端口被占用时服务器会递增端口号并重试，
  最多尝试 `PORT_ATTEMPTS = 20` 次（`view/src/server.ts:15`）。`listen()` 里的
  `settled` 标志（`view/src/server.ts:279-308`）保证就绪回调**恰好执行一次**、并
  报告实际绑定的端口——此前一次失败尝试排队的 `listen` 回调会在端口重试成功后再次
  被重放，打出第二个 banner、按旧 URL 再开一个标签页。
- **`--no-open`** —— 只打印 URL，不打开浏览器标签页。

服务器只绑定**回环地址** —— `HOST = "127.0.0.1"`，旁边注释写着 *"never expose the
wiki on the network"*（`view/src/server.ts:14`）。本地文档预览没有为互联网做过
加固，因此它不在互联网上监听。

## 服务器

`view/src/server.ts` 是一张固定路由表，这本身就是它的安全姿态：

- `/`、`/index.html` —— 外壳页面（由 `view/src/page.ts` 构建；页面 `<title>` 与
  页头品牌名都是 "wiki view"，`view/src/page.ts:27`）。
- `/client.js`、`/client-lib.js`、`/styles.css` —— 编译后的浏览器资产，在启动时
  读入文件后原样提供。
- `/api/graph` —— 图的 JSON。启动时做一次 initial scan（`view/src/server.ts:118`），
  之后任何 wiki 文件变更都会去抖重建内存中的图；每次请求经 `getGraph` getter 读
  **最新**的图，而不是捕获陈旧快照（`view/src/server.ts:100-102`）。节点带
  id/title/type/description/tags/size（外加供阅读栏渲染的正文 body），边来自相对
  markdown 链接与 wikilink——后者的 `WIKILINK` 正则与客户端共享
  （`view/src/graph.ts:221-223`）。`graph.root` 是完整的 `wikiRoot` 绝对路径
  （`view/src/graph.ts:239`）。frontmatter 解析时，`splitFrontmatter`
  （`view/src/graph.ts:35`）先把 YAML 块标量（`key: >-` 或 `|` 加缩进续行）折叠成
  单行再交给普通 key/value 解析（`view/src/graph.ts:43-53`），虚线列表不受
  影响——多行写就的 `description` 因此也能正确读进节点。
- `/events` —— 一个 SSE（`text/event-stream`）端点；任何 wiki 文件发生变更
  （经 `WATCH_DEBOUNCE_MS = 150` 去抖，把编辑器保存产生的一连串事件折叠成一次
  重载）后，服务器推送一个 reload 事件，所有打开的标签页都会重新拉取
  `/api/graph`。
- `/vault/*` —— 图片资产路由，见下节。

（`view/src/server.ts:167` 的 handler 注释还列着一个 `/api/page`，该路由实际不
存在；上表按真实路由文档化。）

### `/vault/` —— 图片资产

页内相对路径图片要内联显示在阅读栏里，靠两端配合。比如页面 `design/notes.md`
里写：

```markdown
![](shots/a.png)
```

- **客户端**：渲染后 `rewriteImages()` 把 `.md img` 的相对 `src` 按页面目录规范
  化成相对 wiki 根的路径（上例即 `design/shots/a.png`），再指向
  `/vault/<rel>`（见下文"客户端"一节）。
- **服务器**（`view/src/server.ts:221-247`）：把 `/vault/` 之后的路径先
  `decodeURIComponent`、再用 `path.resolve(wikiRoot, "." + rel)` 解析
  （`view/src/server.ts:222-223`），然后过三重守卫（`view/src/server.ts:235-243`），
  任一不满足即 404：
  1. 解析结果必须以 `wikiRoot + path.sep` 开头——拒绝目录穿越，包括 percent-
     encode 的 `../`（解码发生在 resolve 之前）；
  2. 扩展名必须命中图片白名单：`.png`/`.jpg`/`.jpeg`/`.gif`/`.svg`/`.webp`/
     `.avif`/`.ico`（各配一个 content-type）；
  3. `stat` 必须命中一个普通文件。
  命中则按扩展名给 content-type、原样返回文件字节（`view/src/server.ts:244-245`）。

README 的 Preview 节总结了这个流程：页内相对图片 *"are served from the vault
itself under `/vault/` — image extensions only, paths resolved inside the
wiki dir with traversal rejected — so screenshots render inline"*。

文件系统路径**只**从 `/vault/*` 的 `req.url` 派生，且只在 `wikiRoot` 内解析、
有穿越守卫（上一节）。除此之外，每个请求要么命中固定路由之一——内容启动时读入、
原样返回，或 `/api/graph` 的 JSON、`/events` 的 SSE——要么 404
（`view/src/server.ts:248-250`）。因为 `/vault/` 需要 `await stat/readFile`，
request handler 整体是 async 的（`view/src/server.ts:176`）。

页面的 CSP 在关键处很紧：`script-src 'self'` 加上**唯一**一个脚本 CDN 源 ——
jsdelivr，用于四个浏览器库（force-graph、marked、DOMPurify、mermaid）—— 每个都在
`view/src/page.ts` 里用 `integrity` SRI 哈希锁定，因此 CDN 无法提供与构建时所
固定的不同的代码。`img-src 'self' data:` 只放行同源（含 `/vault/`）与 `data:`
图片——远程图片即使不被重写、也会被 CSP 拦下。`style-src` 保留了
`unsafe-inline`，用于图例色块和侧栏圆点这些元素级内联样式。

## 客户端

`view/src/client.ts` 渲染这张图：

- **稳定的节点身份** —— 节点拥有能在重载后存活的 id，因此即使页面在底下变化，
  过滤后的图仍能保持节点位置稳定。
- **搜索框 + 类型过滤** —— 过滤（`matchesFilter`，`view/src/client-lib.ts`）对
  标题/路径/tags 不区分大小写；类型过滤与文本搜索可组合使用。索引行与图同步
  变暗。
- **按正文大小决定半径**（`nodeRadius`，`view/src/client-lib.ts:101`），让枢纽
  页面在视觉上更大。
- **类型调色板** —— 每种 front matter `type` 对应一个固定颜色，与图例共用。
- **主题** 通过 CSS 自定义属性实现，预览因此跟随浅色/深色偏好。

点击节点打开**阅读栏**：正文先 `stripFrontmatter`，经 marked 渲染、DOMPurify
消毒后才插入 innerHTML（对 marked 透传的原始 HTML 的纵深防御，叠加在服务器 CSP
之上）；随后三步 DOM 改写——`rewriteLinks` 把指向已知页的链接接管为应用内导航、
`rewriteImages` 重写图片（下一条）、`renderMermaid` 把围栏升级成图。

- **wikilink 翻译** —— `wikilinksToMarkdown`（`view/src/client.ts:746-762`）在
  渲染前把 `[[页面]]`、`[[页面#锚]]`、`[[页面|别名]]` 翻成带 `../` 前缀的相对
  markdown 链接，让链接改写顺带接管它们；悬空目标保持原文本。
- **图片重写** —— `rewriteImages()`（`view/src/client.ts:768-778`）在渲染后把
  `.md img` 的相对 `src` 按页面目录 `normalize` 成相对 wiki 根的路径、逐段
  percent-encode 后指向 `/vault/<rel>`；`http(s):`、`data:` 与协议相对 `//`
  地址原样不动。
- **页头** —— `#wiki-name` 显示 `${graph.root} · ${graph.nodes.length} pages`
  （`view/src/client.ts:853`），即 wiki 根的绝对路径加页数。

`view/src/client-lib.ts` 是共享的纯函数库（`escapeHtml`、`nodeRadius`、
`matchesFilter`、`signature`、`stripFrontmatter`、`normalize`、`colorsForTypes`、
……）。它同时服务**两端**：Node 端的 `graph.ts` 从它 import `WIKILINK`
（`view/src/graph.ts:5`）提取边，浏览器端的 `client.ts` 用同一个正则翻译
wikilink（`view/src/client-lib.ts:9`）——正则必须住在这个模块里，因为
`client-lib.js` 正是服务器下发给浏览器的两个脚本之一，两边因此用逐字一致的正则。
`pageDir()`（`view/src/client-lib.ts:188`）从页 id 取出目录部分，供 wikilink
翻译、链接改写与图片重写三处共用。

## 构建

没有打包器（bundler）。`npm run build` 把同一份源码编译两次，外加一个拷贝步骤：

1. `tsc view/tsconfig.json` —— 服务器代码（ESM，Node 类型），包含 `cli.ts`。
2. `tsc view/tsconfig.client.json` —— 浏览器客户端，拆分为 `client.js`（入口，
   含 DOM 代码）和 `client-lib.js`（共享模块），使得被服务的模块图在没有
   打包器的情况下仍保持 ES module 的形态。共享如今是**双向**的：服务器配置只
   排除 `client.ts`、仍包含 `client-lib.ts`（Node 端 `graph.ts` 引用其中的
   `WIKILINK`），所以两个 pass 都会编译这个共享模块。
3. `node view/scripts/copy-visualize-assets.cjs` —— 把 `view/src/styles.css`
   拷贝进 `view/dist`，**并做校验**（拷贝未落地则构建失败），因为 `tsc` 不会
   移动非 `.ts` 文件。

`prepublishOnly` 会运行构建；`view/dist` 就是 `package.json` 的 files 列表所
发布的内容。

## 相关页面

- [quickstart.md](quickstart.md) —— `wiki view` 在工作流中的位置。
- [install-and-cli.md](install-and-cli.md) —— `wiki` CLI 的命令面与 npm 包。
- [architecture.md](architecture.md) —— 一次运行写些什么，以及本工具所可视化的
  最终化器（finalizer）的输出。
