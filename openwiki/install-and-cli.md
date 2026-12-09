---
type: Subsystem Concept
title: The wiki CLI — install, symlinks, and session notices
description: The npm package surface of agent-is-openwiki — the `wiki` bin (view / install / uninstall), the per-host private skill-dir symlink install with atomic link replacement, the session-start wiki notices for all four real hosts (Claude Code SessionStart hook, pi extension, Codex hooks.json, opencode plugin), and the ownership checks that keep uninstall safe.
tags: [agent-is-openwiki, cli, install, hooks, symlink]
generated: { by: claude-opus-5, at: 2026-12-09T09:47:47Z }
---

# The wiki CLI — install, symlinks, and session notices

The agent definition is one skill folder; the npm package around it is deliberately thin. Its
entire install surface is [`scripts/bin.cjs`](../scripts/bin.cjs) (the `wiki` bin) delegating to
[`scripts/install.cjs`](../scripts/install.cjs) for install/uninstall and to
[view/](view-preview.md) for the preview. Zero runtime dependencies — Node builtins only —
because the deliverable is prompt files, not code.

```
wiki view [wiki-dir] [--port N] [--no-open]   preview an openwiki/ wiki in the browser
wiki install [claude|pi|codex|opencode|other]   symlink the skill + route a session-start wiki notice
wiki uninstall [claude|pi|codex|opencode|other] remove those symlinks and hooks
```

target 默认 `other`(`parse()` 里 `target: "other"`,scripts/install.cjs:50-57);已不再有
`all`——usage 文本(scripts/install.cjs:30-49)只列五个 target。

## What install actually does

`wiki install` 永不复制文件,而是把包内技能目录(`SKILL_SRC =
<package>/.agents/skills/openwiki`)符号链接进**目标宿主私有的技能目录**(`SKILL_DIRS`,
scripts/install.cjs:58-65);四个真实宿主各装一个会话开始通知:

| target | 技能目录 | 通知 |
|---|---|---|
| `claude` | `~/.claude/skills/openwiki` | `~/.claude/settings.json` 的 `SessionStart` hook(`installCcHook`,scripts/install.cjs:120-134) |
| `pi` | `~/.pi/agent/skills/openwiki` | 扩展 `~/.pi/agent/extensions/openwiki-wiki-context.ts`(`installPiHook`,scripts/install.cjs:158-174) |
| `codex` | `~/.codex/skills/openwiki` | `~/.codex/hooks/openwiki-wiki.json`(`installCodexHook`,scripts/install.cjs:195-208) |
| `opencode` | `~/.config/opencode/skills/openwiki` | 插件 `~/.config/opencode/plugins/openwiki-wiki-context.ts`(`installOpencodeHook`,scripts/install.cjs:240-261) |
| `other`(默认) | `~/.agents/skills/openwiki`(共享目录,仅 `other` target 使用) | 无 |

The symlink choice is the load-bearing one: because the link points into the installed npm
package, **`npm update -g` refreshes every host at once** — there is no per-host copy to go
stale, and the Step 3b finalizer probe (see [architecture.md](architecture.md)) always resolves
a current copy through the link.

### The atomic link

`install()` (`scripts/install.cjs:274`) links a **temp name first and renames it over the
destination**, so the host never observes a window where the skill dir is missing:

```js
const tmp = `${link}.tmp-${process.pid}`;
fs.symlinkSync(SKILL_SRC, tmp, type);
fs.renameSync(tmp, link);
```

On Windows the symlink is a junction, and since Windows cannot rename over an existing
junction, the fallback removes and recreates the link explicitly. A destination that already
exists and is **not this package's symlink** is a hard error ("remove it first") rather than a
silent clobber.

### Ownership

`ours()` (`scripts/install.cjs:71`) decides what uninstall may touch: a link counts as ours
when its `realpath` resolves to `SKILL_SRC` — or, for a dangling link, when the raw link text
resolves there. Anything else (a foreign directory, someone else's link) is skipped with
`skipped (not ours)`. The same ownership logic protects every host integration:

- Claude Code/Codex 的 hook 按**命令串**识别:`isOurHookCommand`(scripts/install.cjs:98-105)
  接受三种——当前 base64 命令(`CC_HOOK_CMD`,scripts/install.cjs:94)、旧版引用已删除的
  `cc-session-start.cjs` 的路径命令、含 `openwiki-wiki-context` 的命令——
  `uninstallCcHook`/`uninstallCodexHook` 因此只摘本包条目,用户其余 hook 原样保留,旧安装
  升级后也不会残留指向已删脚本的死 hook;
- the pi extension file is removed only when it starts with the marker comment
  `// agent-is-openwiki: wiki context hook` (`scripts/install.cjs:105`) — a file that doesn't
  carry the marker is not ours and stays.

## The session-start notices

All four host integrations exist for the same reason as this wiki's own root instructions: an
agent that doesn't know a wiki is there won't consult it. The detection is shared —
[`scripts/hooks/wiki-context.cjs`](../scripts/hooks/wiki-context.cjs) exports
`wikiNotice(cwd)`, which returns a notice string **only when `<cwd>/openwiki` exists and
contains at least one `.md` file**, else `null`. No wiki, no noise.

通知函数以**源码内联**进所有生成的宿主工件:`NOTICE_FN = wikiNotice.toString()`
(scripts/install.cjs:18),工件因此不嵌入本包安装路径,可跨机器、跨 OS、跨包移动存活
(设计意图见 scripts/install.cjs:14-17 的注释)。commit 8be210d 起,生成工件还自带
fs/path 的 import/require——内联函数丢掉了模块级 require,而 `wikiNotice` 需要它们
(`HOOK_INLINE` 首行,scripts/install.cjs:20-28;pi 扩展头部 scripts/install.cjs:160-162;
opencode 插件头部 scripts/install.cjs:244-245)。

**Claude Code** — `wiki install claude` 向 `~/.claude/settings.json` 的 `hooks.SessionStart`
追加一条 hook,命令是 base64 内联的 `node -e`(`CC_HOOK_CMD`,scripts/install.cjs:94):

```json
{ "hooks": { "SessionStart": [ { "hooks": [ { "type": "command",
  "command": "node -e \"eval(Buffer.from('<base64>','base64').toString())\"" } ] } ] } }
```

base64 是为了让内联代码不含 shell 元字符($、反引号、引号)——命令串是普通双引号
字符串(scripts/install.cjs:91-93 注释)。被内联的 `HOOK_INLINE`(scripts/install.cjs:20-28)
从 stdin 读 hook payload(无 payload 时回退 `process.cwd()`),对 `wikiNotice()` 求值——
只有存在 wiki 时,才写出 Claude Code 期望的 JSON 形状:

```json
{ "hookSpecificOutput": { "hookEventName": "SessionStart",
  "additionalContext": "OpenWiki wiki detected at <dir>. …" } }
```

**pi** — `wiki install pi` writes `~/.pi/agent/extensions/openwiki-wiki-context.ts`, a
generated extension (marker-comment-guarded, remember) that inlines the same `wikiNotice`
as source — together with its own `node:fs`/`node:path` imports, scripts/install.cjs:160-162 —
and appends the notice to the system prompt instead of injecting context:

```ts
pi.on("before_agent_start", async (event) => {
  const notice = wikiNotice(process.cwd());
  if (notice) return { systemPrompt: event.systemPrompt + "\n\n" + notice };
});
```

Returning `systemPrompt` rather than mutating the event is the integration contract: the
field is read-only, so the return value is the only supported way to change it.

**Codex** — `wiki install codex` 写 `~/.codex/hooks/openwiki-wiki.json`,装的就是同一条
`CC_HOOK_CMD`。源码注释(scripts/install.cjs:191-193)说明缘由:Codex 会从其 config 的
hooks 目录发现 CC 形状的 hooks.json,且事件名与 Claude Code 匹配(含 `SessionStart`),
所以命令与 stdout 契约原样复用;幂等检查同样走 `isOurHookCommand`。

**opencode** — `wiki install opencode` 写
`~/.config/opencode/plugins/openwiki-wiki-context.ts`,一个 v2 插件:`Plugin.define`
注册 session `context` hook,把通知 push 进 `event.system`(scripts/install.cjs:240-261):

```ts
await ctx.session.hook("context", async (event: any) => {
  const notice = wikiNotice(process.cwd());
  if (notice) event.system.push({ type: "text", text: notice });
});
```

插件文件同样以 marker 注释守卫(`OC_PLUGIN_MARKER` =
`// agent-is-openwiki: wiki context plugin`,scripts/install.cjs:235):uninstall 只删
带本包 marker 的文件,其他文件原样保留。

## The package layout

[`package.json`](../package.json) ships exactly: the skill folder
(`.agents/skills/openwiki`), `scripts/bin.cjs`, `scripts/install.cjs`, `scripts/hooks`,
`scripts/openwiki-finalize.py`, `view/dist`, `docs`, `README.md`,
`LICENSE`。Node `>=18`,无运行时依赖;devDependencies 为 `typescript` 与 `@types/node`,
均不随包发布,`npm run build`(`prepublishOnly`)用前者编译 [view/](view-preview.md)。

The release rule this implies: **bump `version` in `package.json` on any change that ships to
installers** — it is the only version string in the repo, `scripts/test_finalize.py` pins the
finalizer's `VERSION` constant to it, and without a bump `npm update -g` reports "already at
the latest version" and nobody receives the change.

## Related pages

- [quickstart.md](quickstart.md) — install & run from the user's point of view.
- [architecture.md](architecture.md) — how a wiki run executes once the skill is loaded.
- [view-preview.md](view-preview.md) — the `wiki view` browser preview.
