---
type: Entrypoint
title: agent-is-openwiki — quickstart
description: Entry point to the wiki — an OpenWiki v0.9.1 skills port for Claude Code, Codex, opencode, and pi that generates and maintains an openwiki/ documentation wiki for a target repository, shipped as the zero-dependency npm package agent-is-openwiki.
tags: [openwiki-cc, agent-is-openwiki, agent-port]
generated: { by: claude-opus-5, at: 2026-12-09T09:47:47Z }
---

# agent-is-openwiki — quickstart

**agent-is-openwiki** is a native port of
[langchain-ai/openwiki](https://github.com/langchain-ai/openwiki) for **Claude Code**,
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
| [`.agents/skills/openwiki/SKILL.md`](../.agents/skills/openwiki/SKILL.md) | The canonical agent definition for every host: full routing, the six-step lifecycle (Steps 0, 1, 2, 3, 3b, 4), and the verbatim upstream planner + per-page-worker prompts. The dispatch section is host-conditional: one subagent per page where the host has a subagent tool, sequential writing under the same worker discipline on Codex. |
| [`.agents/skills/openwiki/commands/observe.md`](../.agents/skills/openwiki/commands/observe.md) | observe mode — appends one skill-worthy pattern candidate to `openwiki/experience/`. Excluded from every finalizer pass; never triggers a wiki run. |
| [`.agents/skills/openwiki/commands/distill.md`](../.agents/skills/openwiki/commands/distill.md) | distill mode — reads `openwiki/experience/candidates/`, groups recurring patterns against `openwiki/experience/decisions.md`, and proposes skills for a person to approve. |
| [`hooks/openwiki-gate.sh`](../hooks/openwiki-gate.sh) | Optional repo-local shell gate for auto-running the wiki from a session-end hook — Claude Code `Stop` ([`.claude/settings.json`](../.claude/settings.json)), Codex `Stop` ([`.codex/hooks.json`](../.codex/hooks.json)), opencode `session.idle` ([`.opencode/plugins/openwiki-gate.ts`](../.opencode/plugins/openwiki-gate.ts)). Spawns the frontier model only when source actually changed. |
| [`hooks/test_gate.sh`](../hooks/test_gate.sh) | Self-check for the gate's skip/run decisions. |
| [`scripts/bin.cjs`](../scripts/bin.cjs) | The `wiki` CLI: `wiki view` (browser preview), `wiki install` / `wiki uninstall`. |
| [`scripts/install.cjs`](../scripts/install.cjs) | The installer behind `wiki install`: symlink strategy and per-host session-notice routing. See [the wiki CLI](install-and-cli.md). |
| [`scripts/hooks/`](../scripts/hooks) | The session-start notice the installer routes: `cc-session-start.cjs` (Claude Code `SessionStart` hook) and `wiki-context.cjs` (shared `wikiNotice()` detection, also imported by the pi extension). |
| [`view/`](../view/src) | The browser preview behind `wiki view` — see [wiki view](view-preview.md). |
| [`upstream.lock.json`](../upstream.lock.json) | The upstream ref this port was ported from, plus a SHA-256 per reproduced file. |
| [`scripts/check-upstream-drift.sh`](../scripts/check-upstream-drift.sh) | Re-hashes those files against the latest upstream release. |
| [`scripts/extract-upstream-prompt.py`](../scripts/extract-upstream-prompt.py) | Pulls the planner/worker prompt text straight out of upstream's `src/agent/repository-prompts.ts` for reproduction in `SKILL.md`, so the prompt is never hand-retyped. |
| [`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py) | Step 2 `--snapshot` (migrate + body-hash state + claims preflight `--issues`) and Step 3b finalize (indexes, link validation, mermaid lint, claims reconciliation, `generated` provenance) of a run, plus `claims-submit`. Idempotent and never deletes content; tested by `scripts/test_finalize.py`. |
| [`.github/workflows/upstream-drift.yml`](../.github/workflows/upstream-drift.yml) | Runs the drift check weekly and keeps one issue in sync with the report. |
| [`README.md`](../README.md) | Human-facing install + usage guide. |

The single source of truth for the agent's behavior is `.agents/skills/openwiki/SKILL.md`;
it is the only agent definition, identical across hosts.

> **This port is tracked against upstream `v0.9.0` and ships as `0.9.1`, repository output mode.** The planner
> and per-page-worker prompts are extracted programmatically from
> `src/agent/repository-prompts.ts` with
> [`scripts/extract-upstream-prompt.py`](../scripts/extract-upstream-prompt.py) rather than
> retyped, so transcription drift is not possible. See
> [Detecting drift](architecture.md#detecting-upstream-drift) for how future upstream moves are
> tracked and [Fidelity](../README.md#fidelity) for the per-file detail,
> including the zero-dependency approximations (sqlite3 claims ledger, structural mermaid
> lint, plan-json page queue) and what upstream ships that this port deliberately does not
> (personal output mode, the chat prompt, upstream's own installer).

## Install & run

**All hosts (npm, global):**
```
npm install -g agent-is-openwiki
wiki install claude     # or pi / codex / opencode / all; symlinks the skill into the host skill dir
```
Claude Code and pi additionally get a **session-start wiki notice** (a `SessionStart` hook and
a pi extension respectively) that points the agent at an existing wiki when the working
directory holds one; Codex and opencode get the symlink only. `wiki uninstall` removes only
what this package created. From the root of a target repo, ask your agent to document or
refresh the wiki; the skill triggers on that request. There are no slash commands and no
plugin channel. `wiki view openwiki` previews the result in the browser.

**Codex and opencode (skill only):** copy `.agents/skills/openwiki/` into `~/.agents/skills/`
(or a repo's `.agents/skills/`) — both hosts read that path — then restart the host and ask
either host to "update the openwiki docs". Nothing else needs copying: the skill folder is the
entire install on both hosts.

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

## Model tier — do not run this small

OpenWiki assumes a **frontier coding model**. Run the command **and its page subagents on your
strongest available model** with high reasoning effort — the top Opus tier on Claude Code,
Codex's strongest tier (something like `gpt-5.5`), a frontier model set for the build agent on
opencode. Documentation quality depends directly on the model — a small/fast tier produces a
shallow wiki.

## Where to go next

- **[architecture.md](architecture.md)** — how a run executes end-to-end: the single agent
  definition across four hosts, the routing + six-step lifecycle (no-op check → git evidence →
  snapshot → planner/workers → finalize → metadata), claims reconciliation, idempotence,
  per-page workers, root-file wiring, and the hook-based auto-run with its shell gate.
- **[install-and-cli.md](install-and-cli.md)** — the `wiki` CLI: install targets, the symlink
  strategy, and the session-start notices per host.
- **[view-preview.md](view-preview.md)** — the browser preview behind `wiki view`: the graph,
  live reload, search and type filters.
- **[experience-layer.md](experience-layer.md)** — the accumulating `openwiki/experience/`
  subtree that observe mode writes and distill mode proposes skills from, and why it is
  exempt from every wiki generation pass.
- **[Fidelity to upstream](../README.md#fidelity)** — what is verbatim from OpenWiki's
  source vs adapted for these harnesses, and why.

## Changing this repo

- **Behavior of the agent** → edit [`SKILL.md`](../.agents/skills/openwiki/SKILL.md), the single
  definition. Keep the reproduced
  system prompt faithful to upstream; mark harness adaptations explicitly (upstream marks them
  `[adapted]`).
- **Packaging / version** → [`package.json`](../package.json) (bump `version` on any change that
  ships to installers — it is the only version string, and the finalizer's `VERSION` constant is
  pinned to it by `scripts/test_finalize.py`); `npm run build` compiles `view/`, `npm test` runs
  the finalizer tests.
- **Re-porting a change from upstream** → after updating `SKILL.md`, run
  `sh scripts/check-upstream-drift.sh --update` to record the new hashes, and correct
  [Fidelity](../README.md#fidelity) in the same change. Skipping the
  `--update` leaves the lock asserting an older ref; running it *without* re-porting silences the
  alarm while the port stays stale.
- **Finalizer logic** → [`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py). The
  skill ships an identical twin at
  [`.agents/skills/openwiki/scripts/`](../.agents/skills/openwiki/scripts/) so installed-skill
  runs get Step 3b; `python3 scripts/test_finalize.py` fails when they drift — update both.
  [`.github/workflows/tests.yml`](../.github/workflows/tests.yml) runs that guard, plus the gate
  tests, on every push and pull request.
- **Step 3b script lookup** → the probe ladder in [`SKILL.md`](../.agents/skills/openwiki/SKILL.md).
  Add a path there whenever a new install layout appears.
- **Auto-run gate** → [`hooks/openwiki-gate.sh`](../hooks/openwiki-gate.sh); run
  `sh hooks/test_gate.sh` after any change to it (it exercises every skip/run branch).
