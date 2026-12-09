---
type: Subsystem Concept
title: wiki view — the browser preview
description: The `wiki view` command behind agent-is-openwiki — a loopback-only static server with SSE live reload that serves a force-graph visualization of the wiki, the security posture of its fixed route table and pinned CDN assets, and the two-config TypeScript build that compiles it.
tags: [agent-is-openwiki, wiki-view, visualization, server, security]
generated: { by: claude-opus-5, at: 2026-12-09T09:47:47Z }
---

# `wiki view` — the browser preview

[`wiki view`](../scripts/bin.cjs) opens the generated wiki in a browser as an interactive
force-graph — nodes are pages, sized by body length and colored by front-matter `type`, edges
are wiki links. It is the eyeball pass the agent's diagram discipline asks for (see
[quickstart.md](quickstart.md)): a way to check the mermaid fences and the link structure of
what a run just wrote. It serves an existing `openwiki/` directory; it never writes wiki
content.

## The command

`view/src/cli.ts` parses `wiki view [wiki-dir] [--port N] [--no-open]`:

- **`[wiki-dir]`** — defaults to `openwiki` in the current directory.
- **`--port N`** — preferred port, default `4321`. When busy, the server increments and
  retries, up to `PORT_ATTEMPTS = 20` attempts (`view/src/server.ts:14`).
- **`--no-open`** — print the URL instead of opening a browser tab.

The server binds **loopback only** — `HOST = "127.0.0.1"` with the comment *"never expose the
wiki on the network"* (`view/src/server.ts:13`). A local documentation preview is not
 hardened for the internet, so it doesn't listen on it.

## The server

`view/src/server.ts` is a fixed route table, and that is the security posture:

- `/` — the shell page (built from `view/src/page.ts`).
- `/client.js`, `/client-lib.js`, `/styles.css` — the compiled browser assets, served
  verbatim from files read at startup.
- `/api/graph` — the wiki re-parsed to a JSON graph (nodes with id/type/tags/size, edges from
  markdown links) on every request.
- `/events` — an SSE (`text/event-stream`) endpoint; on any wiki-file change (debounced
  `WATCH_DEBOUNCE_MS = 150`, collapsing a burst of editor save events into one reload) the
  server pushes a reload event and every open tab refetches `/api/graph`.

**No filesystem path is ever derived from `req.url`** (`view/src/server.ts:161-162`) — every
request matches one of the fixed routes or falls through to a 404. There is no path handling
to get wrong, so there is no traversal to guard against.

The page's CSP is tight where it matters: `script-src 'self'` plus **one** CDN origin —
jsdelivr, for the four browser libraries (force-graph and its deps) — each pinned with an
`integrity` SRI hash in `view/src/page.ts`, so the CDN cannot serve different code than the
build pinned. `style-src` retains `unsafe-inline` for the legend swatches and sidebar dots,
which are element-level inline styles.

## The client

`view/src/client.ts` renders the graph:

- **Stable node identity** — nodes get ids that survive reloads, so a filtered graph keeps
  node positions stable while pages change underneath.
- **Search box + type filter** — filtering (`matchesFilter`, `view/src/client-lib.ts`) is
  case-insensitive over titles/paths/tags; the type filter composes with the text search.
  The index rows and the graph dim in agreement.
- **Radius by body size** (`nodeRadius`, `view/src/client-lib.ts:93`), so hub pages are
  visually larger.
- **Type palette** — a fixed color per front-matter `type`, shared with the legend.
- **Theme** via CSS custom properties, so the preview follows light/dark preference.

`view/src/client-lib.ts` is the shared pure-function library (`escapeHtml`, `nodeRadius`,
`matchesFilter`, `signature`, `stripFrontmatter`, `normalize`, …) — extracted precisely so
the graph logic is unit-testable without a DOM.

## The build

There is no bundler. `npm run build` compiles the same sources twice, plus one copy step:

1. `tsc view/tsconfig.json` — server code (ESM, Node types), including `cli.ts`.
2. `tsc view/tsconfig.client.json` — the browser client, split as `client.js` (the
   entry, with the DOM code) and `client-lib.js` (the shared module) so the served module
   graph stays ES-module-shaped without a bundler.
3. `node view/scripts/copy-visualize-assets.cjs` — copies `view/src/styles.css` into
   `view/dist` **with verification** (the build fails if the copy doesn't land), because
   `tsc` doesn't move non-`.ts` files.

`prepublishOnly` runs the build; `view/dist` is what `package.json`'s files list ships.

## Related pages

- [quickstart.md](quickstart.md) — where `wiki view` sits in the workflow.
- [install-and-cli.md](install-and-cli.md) — the `wiki` CLI surface and the npm package.
- [architecture.md](architecture.md) — what a run writes, and the finalizer whose output this
  tool visualizes.
