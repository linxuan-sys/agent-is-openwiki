---
type: 子系统概念
title: wiki view — 浏览器预览
description: agent-is-openwiki 背后的 `wiki view` 命令 —— 一个仅监听回环地址的静态服务器，带 SSE 实时重载，提供 wiki 的力导向图可视化；其安全姿态建立在固定路由表与带 SRI 锁定的 CDN 资产之上，并由两份配置的 TypeScript 构建编译而成。
tags: [agent-is-openwiki, wiki-view, visualization, server, security]
generated: { by: group/free, at: 2026-12-09T12:37:05Z }
---

# `wiki view` — 浏览器预览

[`wiki view`](../scripts/bin.cjs) 在浏览器中打开已生成的 wiki，呈现为一张可交互的
力导向图 —— 节点是页面，大小随正文长度变化，颜色按 front matter 的 `type` 区分，
边则是 wiki 链接。它就是 agent 的图表纪律所要求的那次"过目"检查（见
[quickstart.md](quickstart.md)）：一种用来核对一次运行刚写出的 mermaid 围栏与链接
结构的方式。它只服务于已存在的 `openwiki/` 目录；从不写入 wiki 内容。

## 命令

`view/src/cli.ts` 解析 `wiki view [wiki-dir] [--port N] [--no-open]`：

- **`[wiki-dir]`** —— 默认为当前目录下的 `openwiki`。
- **`--port N`** —— 首选端口，默认 `4321`。端口被占用时服务器会递增端口号并重试，
  最多尝试 `PORT_ATTEMPTS = 20` 次（`view/src/server.ts:14`）。
- **`--no-open`** —— 只打印 URL，不打开浏览器标签页。

服务器只绑定**回环地址** —— `HOST = "127.0.0.1"`，旁边注释写着 *"never expose the
wiki on the network"*（`view/src/server.ts:13`）。本地文档预览没有为互联网做过
加固，因此它不在互联网上监听。

## 服务器

`view/src/server.ts` 是一张固定路由表，这本身就是它的安全姿态：

- `/` —— 外壳页面（由 `view/src/page.ts` 构建）。
- `/client.js`、`/client-lib.js`、`/styles.css` —— 编译后的浏览器资产，在启动时
  读入文件后原样提供。
- `/api/graph` —— 每次请求都把 wiki 重新解析为一个 JSON 图（节点带
  id/type/tags/size，边来自 markdown 链接）。
- `/events` —— 一个 SSE（`text/event-stream`）端点；任何 wiki 文件发生变更
  （经 `WATCH_DEBOUNCE_MS = 150` 去抖，把编辑器保存产生的一连串事件折叠成一次
  重载）后，服务器推送一个 reload 事件，所有打开的标签页都会重新拉取
  `/api/graph`。

**任何文件系统路径都不会从 `req.url` 推导出来**（`view/src/server.ts:161-162`）
—— 每个请求要么匹配固定路由之一，要么落到 404。不存在可能写错的路径处理，
因此也没有需要防御的路径穿越。

页面的 CSP 在关键处很紧：`script-src 'self'` 加上**唯一**一个 CDN 源 ——
jsdelivr，用于四个浏览器库（force-graph 及其依赖）—— 每个都在
`view/src/page.ts` 里用 `integrity` SRI 哈希锁定，因此 CDN 无法提供与构建时所
固定的不同的代码。`style-src` 保留了 `unsafe-inline`，用于图例色块和侧栏圆点
这些元素级内联样式。

## 客户端

`view/src/client.ts` 渲染这张图：

- **稳定的节点身份** —— 节点拥有能在重载后存活的 id，因此即使页面在底下变化，
  过滤后的图仍能保持节点位置稳定。
- **搜索框 + 类型过滤** —— 过滤（`matchesFilter`，`view/src/client-lib.ts`）对
  标题/路径/tags 不区分大小写；类型过滤与文本搜索可组合使用。索引行与图同步
  变暗。
- **按正文大小决定半径**（`nodeRadius`，`view/src/client-lib.ts:93`），让枢纽
  页面在视觉上更大。
- **类型调色板** —— 每种 front matter `type` 对应一个固定颜色，与图例共用。
- **主题** 通过 CSS 自定义属性实现，预览因此跟随浅色/深色偏好。

`view/src/client-lib.ts` 是共享的纯函数库（`escapeHtml`、`nodeRadius`、
`matchesFilter`、`signature`、`stripFrontmatter`、`normalize`、……）—— 之所以
抽出这个库，正是为了让图逻辑无需 DOM 即可做单元测试。

## 构建

没有打包器（bundler）。`npm run build` 把同一份源码编译两次，外加一个拷贝步骤：

1. `tsc view/tsconfig.json` —— 服务器代码（ESM，Node 类型），包含 `cli.ts`。
2. `tsc view/tsconfig.client.json` —— 浏览器客户端，拆分为 `client.js`（入口，
   含 DOM 代码）和 `client-lib.js`（共享模块），使得被服务的模块图在没有
   打包器的情况下仍保持 ES module 的形态。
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
