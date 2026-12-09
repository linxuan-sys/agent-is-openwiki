# agent-is-openwiki

OpenWiki v0.9.1 as a **zero-dependency skill** for coding agents (Claude Code, Codex,
opencode), plus a built-in browser wiki preview. No openwiki install, no plugin, no
slash commands: your coding agent *is* OpenWiki.

The package ships three things:

1. **A skill** (`.agents/skills/openwiki/SKILL.md`, Chinese body with an English
   frontmatter description; `skill-en.md` beside it is the readable English twin) — the upstream repository-mode
   planner and per-page worker prompts, verbatim, plus the claims / language /
   mermaid / link / OKF discipline. Your host agent reads it and does the work with
   its own model, tools and subagents.
2. **One python3 script** (`scripts/openwiki-finalize.py`) — the deterministic gates:
   index/log generation, frontmatter and link validation, provenance, a sqlite3
   claims ledger with stale-evidence detection, and a structural mermaid fence lint.
   Python standard library only (sqlite3 included); nothing to compile or pip-install.
3. **A preview** (`view/`) — the OpenWiki visualizer: force-directed graph, live
   reload over SSE, search and type filters, mermaid rendering, light/dark themes.

## Install

```bash
npm install -g agent-is-openwiki
wiki install claude        # symlink the skill into ~/.claude/skills/openwiki
```

`wiki install` takes `claude`, `codex`, `opencode` or `all` (default). Codex and
opencode share `~/.agents/skills/`. The install is a **symlink** to the packaged
skill directory, so `npm update -g` refreshes every host at once. `wiki uninstall`
removes only symlinks this package created.

## Use

```bash
wiki view openwiki         # preview a repository's openwiki/ wiki in the browser
wiki view openwiki --port 4399 --no-open
```

In your coding agent, just ask it to document or refresh the repository wiki; the
skill triggers on that request and runs the full init/update lifecycle, calling the
finalizer script after each page. State lives in the target repository root:
`.openwiki-plan.json`, `.openwiki-run.json`, `.openwiki-claims.db`, `.last-update.json`.

## Fidelity

Tracked against upstream `v0.9.0` (this port ships as `0.9.1`); prompt text is
extracted from upstream source with `scripts/extract-upstream-prompt.py`, never
retyped. Zero-dependency approximations, stated plainly: the claims store is a
sqlite3 ledger with evidence-hash reconciliation (not upstream's full resolver);
mermaid validation is a structural fence lint that degrades failed fences to
```text with a repair comment; the durable page queue is `.openwiki-plan.json` plus
per-page update windows. Not covered: the personal-wiki mode and its OAuth
connectors, interactive chat, and upstream's own installer.

## Develop

```bash
npm run build   # compile view/ (typescript is the only devDependency)
npm test        # 147 python tests: gates, claims ledger, mermaid lint, resolution
```

## License

MIT. Prompt text and gate logic derive from [LangChain's OpenWiki](https://github.com/langchain-ai/openwiki)
(MIT); the skills-port lineage from icampana/openwiki-cc (MIT). See `LICENSE`.