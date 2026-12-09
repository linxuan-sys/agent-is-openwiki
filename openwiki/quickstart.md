---
type: Entrypoint
title: agent-is-openwiki — quickstart
description: Entry point to the wiki — an OpenWiki-style documentation wiki skill for Claude Code, Codex, opencode, and pi that generates and maintains an openwiki/ documentation wiki for a target repository, shipped as the zero-dependency npm package agent-is-openwiki.
tags: [openwiki-cc, agent-is-openwiki, agent-port]
generated: { by: claude-opus-5, at: 2026-12-09T09:47:47Z }
---

# agent-is-openwiki — quickstart

**agent-is-openwiki** is a zero-dependency wiki skill for **Claude Code**,
**OpenAI Codex**, **opencode**, and **pi**: an agent that generates and maintains a
documentation wiki (an `openwiki/` directory) for *any* repository — the same wiki you are
reading now was produced by running it against this repo.

Upstream OpenWiki ships as a standalone CLI carrying its own harness (DeepAgents/LangGraph, a
shell backend, a SQLite checkpointer, provider adapters, an Ink TUI). Coding agents already
provide all of that plumbing. This package extracts **only the agent** — the documentation
system prompt, the git-evidence collection, the wiki structure rules, and the idempotence
logic — and re-expresses it natively for each host. There is no application server and no
runtime to speak of: the deliverable is the agent definition itself (one skill file plus one
python3 script), packaged on npm with a browser preview on the side.

## What lives here

| Path | Role |
|---|---|
| [`.agents/skills/openwiki/SKILL.md`](../.agents/skills/openwiki/SKILL.md) | The canonical agent definition for every host: full routing, the six-step lifecycle (Steps 0, 1, 2, 3, 3b, 4), and the planner + per-page-worker prompts. The dispatch section is host-conditional: one subagent per page where the host has a subagent tool, sequential writing under the same worker discipline on Codex. |
| [`.agents/skills/openwiki/commands/observe.md`](../.agents/skills/openwiki/commands/observe.md) | observe mode — appends one skill-worthy pattern candidate to `openwiki/experience/`. Excluded from every finalizer pass; never triggers a wiki run. |
| [`.agents/skills/openwiki/commands/distill.md`](../.agents/skills/openwiki/commands/distill.md) | distill mode — reads `openwiki/experience/candidates/`, groups recurring patterns against `openwiki/experience/decisions.md`, and proposes skills for a person to approve. |
| [`scripts/bin.cjs`](../scripts/bin.cjs) | The `wiki` CLI: `wiki view` (browser preview), `wiki install` / `wiki uninstall`. |
| [`scripts/install.cjs`](../scripts/install.cjs) | The installer behind `wiki install`: symlink strategy and per-host session-notice routing. See [the wiki CLI](install-and-cli.md). |
| [`scripts/hooks/`](../scripts/hooks) | `wiki-context.cjs` — 共享的 `wikiNotice()` 检测（当前目录有 `openwiki/` 且含 `.md` 时返回提醒文本）。安装器把这个函数内联进为各宿主生成的通知工件；生成工件不按路径引用本目录的任何脚本。 |
| [`view/`](../view/src) | The browser preview behind `wiki view` — see [wiki view](view-preview.md). |
| [`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py) | Step 2 `--snapshot` (migrate + body-hash state + claims preflight `--issues`) and Step 3b finalize (indexes, link validation, mermaid lint, claims reconciliation, `generated` provenance) of a run, plus `claims-submit`. Idempotent and never deletes content; tested by `scripts/test_finalize.py`. |
| [`README.md`](../README.md) | Human-facing install + usage guide. |

The single source of truth for the agent's behavior is `.agents/skills/openwiki/SKILL.md`;
it is the only agent definition, identical across hosts.

> **Repository output mode.** See [Scope](../README.md#scope) for the zero-dependency
> approximations (sqlite3 claims ledger, structural mermaid lint, plan-json page queue) and what
> this project deliberately does not cover (personal output mode, interactive chat, an installer
> matrix).

## Install & run

**All hosts (npm, global):**
```
npm install -g agent-is-openwiki
wiki install claude     # claude | pi | codex | opencode | other；默认 other，没有 all
```
`wiki install` 在目标宿主**私有**的 skill 目录里创建名为 `openwiki` 的符号链接，指向安装包内的技能目录，并为四个真实宿主各路由一个**会话启动 wiki 通知**：claude 写入 `~/.claude/settings.json` 的 `hooks.SessionStart`，pi 写入 `~/.pi/agent/extensions/openwiki-wiki-context.ts`，codex 写入 `~/.codex/hooks/openwiki-wiki.json`，opencode 写入 `~/.config/opencode/plugins/openwiki-wiki-context.ts`。`other` 只做符号链接（共享的 `~/.agents/skills` 目录），不带通知。通知仅注入提醒，绝不自行触发模型运行；生成的宿主工件把检测函数内联其中，不含任何绝对路径。 `wiki uninstall` removes only what this package created. From the root of a target repo, ask your agent to document or refresh the wiki; the skill triggers on that request. There are no slash commands and no plugin channel. `wiki view openwiki` previews the result in the browser.

**手动复制（备选）：** 不跑安装器时，可把 `.agents/skills/openwiki/` 整个目录复制到目标宿主私有的 skill 目录（repo 级或 `$HOME` 级均可）：`~/.claude/skills/`、`~/.pi/agent/skills/`、`~/.codex/skills/`、`~/.config/opencode/skills/`，或通用的 `~/.agents/skills/` —— SKILL.md 的 observe 探针按同一份目录清单定位技能。技能目录本身就是完整安装，无需再复制别的文件。

Full install variants and the notice routing are in the [README](../README.md) and in
[the wiki CLI](install-and-cli.md).

## How you invoke it

There are no slash commands. The skill routes on how the request is phrased:

| Request | Mode |
|---|---|
| "document / refresh the wiki" | **Auto-route**: `openwiki/` exists → update, else → init. |
| "build the wiki from scratch" | init — fresh generation, existing pages are not preserved. |
| "update the wiki" | update — surgically refresh only pages affected by changes since the last run. |
| "update the wiki, <instruction>" | Same, plus an extra instruction appended to the run. |
| "record / observe / capture <what you observed>" | observe mode — append one candidate pattern to `openwiki/experience/`, in-session only. Never triggers a wiki run. |
| "distill / promote patterns into skills" | distill mode — group recurring patterns from `openwiki/experience/candidates/` and propose skills for a person to approve and write. |

`init` vs `update` is the core distinction: **init** builds structure from scratch; **update** is
deliberately conservative — it diffs against the last run and edits only what the changes touched,
and it can legitimately be a **no-op** when nothing relevant changed. `observe` and `distill` are a
separate track: they write to the [experience layer](experience-layer.md), which every wiki pass
excludes, so nothing there is ever regenerated. See [architecture.md](architecture.md) for how a
wiki run actually executes.

## Where to go next

- **[architecture.md](architecture.md)** — how a run executes end-to-end: the single agent
  definition across four hosts, the routing + six-step lifecycle (no-op check → git evidence →
  snapshot → planner/workers → finalize → metadata), claims reconciliation, idempotence,
  per-page workers, and root-file wiring.
- **[install-and-cli.md](install-and-cli.md)** — the `wiki` CLI: install targets, the symlink
  strategy, and the session-start notices per host.
- **[view-preview.md](view-preview.md)** — the browser preview behind `wiki view`: the graph,
  live reload, search and type filters.
- **[experience-layer.md](experience-layer.md)** — the accumulating `openwiki/experience/`
  subtree that observe mode writes and distill mode proposes skills from, and why it is
  exempt from every wiki generation pass.
- **[Scope](../README.md#scope)** — what is covered verbatim from the reference
  source vs adapted for these harnesses, and why.

## Changing this repo

- **Behavior of the agent** → edit [`SKILL.md`](../.agents/skills/openwiki/SKILL.md), the single
  definition. Keep the reproduced
  system prompt faithful to the reference; mark harness adaptations explicitly (the reference marks them
  `[adapted]`).
- **Packaging / version** → [`package.json`](../package.json) (bump `version` on any change that
  ships to installers — it is the only version string, and the finalizer's `VERSION` constant is
  pinned to it by `scripts/test_finalize.py`); `npm run build` compiles `view/`, `npm test` runs
  the finalizer tests.
- **Editing the prompts** → update `SKILL.md` (and `skill-en.md`) and the
  [Scope](../README.md#scope) section in the same change; the prompts are edited here directly.
- **Finalizer logic** → [`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py). The
  skill ships an identical twin at
  [`.agents/skills/openwiki/scripts/`](../.agents/skills/openwiki/scripts/) so installed-skill
  runs get Step 3b; `python3 scripts/test_finalize.py` fails when they drift — update both.
  [`.github/workflows/tests.yml`](../.github/workflows/tests.yml) 在每次 push 与 pull request
  上运行该守卫；工作流还遗留一条 "Auto-run gate tests: `sh hooks/test_gate.sh`" 步骤，其引用的
  `hooks/` 目录已删除，不代表仓库中仍在运行的测试。
- **Step 3b script lookup** → the probe ladder in [`SKILL.md`](../.agents/skills/openwiki/SKILL.md).
  Add a path there whenever a new install layout appears.
