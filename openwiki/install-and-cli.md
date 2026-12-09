---
type: Subsystem Concept
title: The wiki CLI — install, symlinks, and session notices
description: The npm package surface of agent-is-openwiki — the `wiki` bin (view / install / uninstall), the symlink install strategy with atomic link replacement, the per-host session-start wiki notices (Claude Code SessionStart hook, pi extension), and the ownership checks that keep uninstall safe.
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
wiki install [claude|pi|codex|opencode|all]   symlink the skill + route a session-start wiki notice
wiki uninstall [claude|pi|codex|opencode|all] remove those symlinks and hooks
```

## What install actually does

`wiki install` never copies files. It symlinks the packaged skill directory
(`SKILL_SRC = <package>/.agents/skills/openwiki`) into the host's skill dir and, for two
hosts, adds a session-start notice:

| Target | Skill dir | Notice |
|---|---|---|
| `claude` | `~/.claude/skills/openwiki` (symlink) | `SessionStart` hook in `~/.claude/settings.json` |
| `pi` | `~/.agents/skills/openwiki` (symlink) | extension at `~/.pi/agent/extensions/openwiki-wiki-context.ts` |
| `codex`, `opencode` | `~/.agents/skills/openwiki` (symlink; both hosts discover the same dir) | none |
| `all` (default) | both dirs | both notices |

The symlink choice is the load-bearing one: because the link points into the installed npm
package, **`npm update -g` refreshes every host at once** — there is no per-host copy to go
stale, and the Step 3b finalizer probe (see [architecture.md](architecture.md)) always resolves
a current copy through the link.

### The atomic link

`install()` (`scripts/install.cjs:153`) links a **temp name first and renames it over the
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

`ours()` (`scripts/install.cjs:50`) decides what uninstall may touch: a link counts as ours
when its `realpath` resolves to `SKILL_SRC` — or, for a dangling link, when the raw link text
resolves there. Anything else (a foreign directory, someone else's link) is skipped with
`skipped (not ours)`. The same ownership logic protects the two host integrations:

- the Claude Code hook is matched **by command string** (`CC_HOOK_CMD`,
  `scripts/install.cjs:71`), so `uninstallCcHook` filters exactly that entry out of
  `hooks.SessionStart` and leaves every other hook the user has;
- the pi extension file is removed only when it starts with the marker comment
  `// agent-is-openwiki: wiki context hook` (`scripts/install.cjs:72`) — a file that doesn't
  carry the marker is not ours and stays.

## The session-start notices

Both notices exist for the same reason as this wiki's own root instructions: an agent that
doesn't know a wiki is there won't consult it. The detection is shared —
[`scripts/hooks/wiki-context.cjs`](../scripts/hooks/wiki-context.cjs) exports
`wikiNotice(cwd)`, which returns a notice string **only when `<cwd>/openwiki` exists and
contains at least one `.md` file**, else `null`. No wiki, no noise.

**Claude Code** — `wiki install claude` appends one entry to `~/.claude/settings.json`:

```json
{ "hooks": { "SessionStart": [ { "hooks": [ { "type": "command",
  "command": "node \"<package>/scripts/hooks/cc-session-start.cjs\"" } ] } ] } }
```

[`cc-session-start.cjs`](../scripts/hooks/cc-session-start.cjs) reads the hook payload from
stdin (falling back to `process.cwd()` when there is no payload), asks `wikiNotice()` about
that directory, and — only when there is a wiki — writes the JSON shape Claude Code expects:

```json
{ "hookSpecificOutput": { "hookEventName": "SessionStart",
  "additionalContext": "OpenWiki wiki detected at <dir>. …" } }
```

**pi** — `wiki install pi` writes `~/.pi/agent/extensions/openwiki-wiki-context.ts`, a
generated extension (marker-comment-guarded, remember) that imports the same `wikiNotice` and
appends the notice to the system prompt instead of injecting context:

```ts
pi.on("before_agent_start", async (event) => {
  const notice = wikiNotice(process.cwd());
  if (notice) return { systemPrompt: event.systemPrompt + "\n\n" + notice };
});
```

Returning `systemPrompt` rather than mutating the event is the integration contract: the
field is read-only, so the return value is the only supported way to change it.

Codex and opencode get no notice — the symlink alone. Both already read the skill on request,
and neither host needs a nudge to discover a wiki that the user is explicitly asking about.

## The package layout

[`package.json`](../package.json) ships exactly: the skill folder
(`.agents/skills/openwiki`), `scripts/bin.cjs`, `scripts/install.cjs`, `scripts/hooks`,
`scripts/openwiki-finalize.py`, `view/dist`, `README.md`, `LICENSE`. Node `>=18`, no runtime
dependencies; `typescript` is the only devDependency, used by `npm run build` to compile
[view/](view-preview.md) before publish (`prepublishOnly`).

The release rule this implies: **bump `version` in `package.json` on any change that ships to
installers** — it is the only version string in the repo, `scripts/test_finalize.py` pins the
finalizer's `VERSION` constant to it, and without a bump `npm update -g` reports "already at
the latest version" and nobody receives the change.

## Related pages

- [quickstart.md](quickstart.md) — install & run from the user's point of view.
- [architecture.md](architecture.md) — how a wiki run executes once the skill is loaded; also
  the distinction between these session-**start** notices and the repo-local session-**end**
  auto-run gate in `hooks/`.
- [view-preview.md](view-preview.md) — the `wiki view` browser preview.
