---
type: Architecture Overview
title: Architecture — how a run executes
description: The execution contract behind an agent-is-openwiki run — mode routing, the git-evidence/snapshot/system-prompt/finalize/metadata lifecycle, claims reconciliation, idempotence, root-agent-file behavior, upstream drift detection, and why no pass writes inside the experience layer while the root index still links to it.
tags: [openwiki-cc, agent-port, agent-is-openwiki]
generated: { by: claude-opus-5, at: 2026-12-09T09:47:47Z }
---

# Architecture — how a run executes

The package has no runtime of its own. Its "architecture" is the **execution contract** encoded
in the agent definition: what the host model must do, in what order, before and after it writes
documentation. This page describes that contract and how it is packaged — as the npm package
`agent-is-openwiki` ([the wiki CLI](install-and-cli.md)) — for four hosts.

Start at [quickstart.md](quickstart.md) if you haven't; this page is the deep dive.

## Four hosts, one agent definition

The agent is written once. [`SKILL.md`](../.agents/skills/openwiki/SKILL.md) is the single
authoritative definition for every host: Claude Code, Codex, and opencode all discover
`.agents/skills/<name>/SKILL.md`, and pi gets the same file through the same
`~/.agents/skills/openwiki` symlink that `wiki install` lays down (pi additionally gets a
session-context extension — see [the wiki CLI](install-and-cli.md)). There is no second copy
and no per-host fork; the slash-command and plugin layouts that once carried duplicates are
gone.

| | Claude Code / opencode / pi | Codex |
|---|---|---|
| Page writing | one **subagent per planned page**, each in its own bounded context | orchestrator writes pages one at a time under the same worker discipline (no subagent tool) |
| Filesystem | the host's native read/edit/shell tools on real repo paths | same, `apply_patch` for writes |
| Invocation | natural language ("update the openwiki docs"); the skill triggers on the request | same |

That dispatch difference is the **only** place the hosts genuinely diverge, and it is expressed
*inside* `SKILL.md` as a host-conditional paragraph rather than as separate files — subagent
dispatch where the host has a subagent tool, sequential writing otherwise. The per-page worker
prompt text is identical either way. Keeping one file is what makes that possible.

`SKILL.md` reproduces OpenWiki `v0.9.0`'s planner + per-page-worker prompts **verbatim from
upstream source** (not from memory, extracted by
[`scripts/extract-upstream-prompt.py`](../scripts/extract-upstream-prompt.py)), with harness
adaptations marked `[adapted]` inline: (a) DeepAgents' virtual filesystem → the host's native
file tools on real paths; (b) upstream's durable page-job queue → the plan persisted to
`.openwiki-plan.json` at the repository root plus one host subagent per page (sequential
writing on hosts without a subagent tool); (c) upstream's prepare/finalize harness → Step 2's
`--snapshot` and Step 3b; (d) upstream's Claims-submission MCP tools → the `claims-submit`
subcommand of the same python script, with identical sparse-decision semantics.

## Mode routing

The mode is resolved before any work:

- `init` → build from scratch (fresh generation even if `openwiki/` already exists — existing
  pages are not preserved).
- `update` → maintenance pass (inspect existing docs, edit surgically; `pages: []` is a valid
  plan when nothing needs work).
- **observe** → record one skill-worthy pattern into `openwiki/experience/` (the
  [experience layer](experience-layer.md)), following
  [`commands/observe.md`](../.agents/skills/openwiki/commands/observe.md).
- **distill** → promote recurring patterns from the experience layer into proposed skills,
  following [`commands/distill.md`](../.agents/skills/openwiki/commands/distill.md).
- **empty** → auto-route: `test -d openwiki && echo update || echo init`.

A leading `init`/`update` token selects the mode; any remaining text becomes an **additional
user instruction** appended to the run. When the user planning context names files or pages or
otherwise limits scope, that is a hard **scoped-update mandate**: preserve unrelated pages and
the existing information architecture; schedule only directly requested pages and genuinely
affected cross-references or navigation. There are no slash commands — a mode is selected by
how the request is phrased, or auto-detected from the presence of `openwiki/`.

## The run lifecycle (six steps)

`SKILL.md` drives the model through a fixed sequence on every host.

**Step 0 — pre-run no-op check** *(update mode only, and only when no extra instruction was
given)*. Mirrors upstream `getUpdateNoopStatus` / `shouldCheckUpdateNoop`: skip the model work
when nothing relevant changed. Read `openwiki/.last-update.json`; if it has a `gitHead`, the run
is skipped when **both** hold:
- `git status --short` is empty after removing any line for `openwiki/.last-update.json` or
  under `openwiki/experience/` — the experience subtree is accumulated by observe mode, not
  derived from repository evidence, so an uncommitted observation is not a reason to run;
- `HEAD == gitHead`, **or** every path in `gitHead..HEAD` is under `openwiki/`.

With no recorded `gitHead`, this check is skipped and the run proceeds. When the check skips,
the run still refreshes `updatedAt` in `.last-update.json` (upstream #647 — a no-op update
still means OpenWiki ran) so freshness checks reflect the actual last run.

**Step 1 — collect update context** (before any write; all `git --no-pager`, all read-only).
Always `rev-parse HEAD` and `status --short`. On update with a `gitHead`, also
`diff --name-only gitHead..HEAD` plus `log gitHead..HEAD` for orientation — the changed-paths
list is the planner's update window. On init, or update without prior metadata,
`log --max-count=20` instead. History is a discipline, not a prescribed block. A
`.openwikiignore` check selects the git-history/discovery prompt variants and sets the read
boundary for the whole run.

If the working directory is **not a git repository**, the skill creates a baseline with
`git init -q` and nothing else: never stages, never commits — staging and committing belong to
the user, exactly as upstream. The first run then records no `gitHead` (unborn HEAD); the
first later run after the user's own commit establishes the baseline. Never fall back to
timestamp guessing. If `git` itself is unavailable, the run stops rather than writing a wiki
without a baseline.

**Step 1 also resolves the output language**: the user's explicit request, else the `language`
field of `openwiki/.last-update.json`, else `en` — any BCP-47 tag. The resolved value is
written back in Step 4 so later runs inherit it.

**Step 2 — prepare the wiki** (migrate + provenance snapshot, before any writing). The
finalizer is located by a probe ladder of five candidate paths — the repository's own
`scripts/openwiki-finalize.py` first, then `.claude/skills/...` and `.agents/skills/...`
copies, then the two `$HOME` installs — each probed for the `--snapshot` flag, stopping at
the first that has it. A machine can hold several installs at different versions; only a
probe tells them apart. Then:

```bash
python3 <finalizer> --snapshot openwiki
```

Backfills OKF front matter on pages missing it (tagging inferred fields
`openwiki_generated: true` for a later run to upgrade) and writes `.openwiki-run.json` at the
repository root: each concept page's body hash (SHA-256 of the body excluding front matter)
plus its prior `generated` event. The state file lives outside `openwiki/`, is consumed and
deleted by Step 3b, and is overwritten by the next run — a crash between the steps
self-corrects. Snapshot mode also refreshes the source-file hashes behind every Claim evidence
reference, and a **claims preflight** (`python3 <finalizer> --issues`) surfaces stale Claims
to the planner.

**Step 3 — plan, then write pages.** The orchestrator first acts as the **planner**
(upstream `createRepositoryPlannerPrompt`): explore the repo, design the smallest complete
information architecture (hierarchical paths, `relatedPages` for navigation, quickstart
required on init, `pages: []` allowed when an update needs nothing), and write the plan —
path, title, purpose, seedPaths, relatedPages, instructions per page — to
`.openwiki-plan.json` at the repository root so an interrupted run can resume from it. The
planner prompt is told never to plan a page under `/openwiki/experience/`: that subtree is the
[experience layer](experience-layer.md), written by its own modes rather than by a run, so a
plan that included it would hand a Phase 2 worker a page to rewrite from repository evidence —
exactly the regeneration the layer is designed to be exempt from.

Per-page **baselines** come from `.openwiki-run.json`'s recorded `generated.at`: a page already
advanced by a merged partial update is not regenerated for changes at or before its baseline;
it is scheduled only when changes after that baseline, current Claims issues, language
rewriting, navigation changes, or cross-page consistency require work. Commit messages since
a baseline are hints about where to look; current code remains the evidence.

Then one **page worker** per planned page (upstream `createRepositoryPagePrompt`), each
briefed with only its plan entry: update workers read the current page first and change only
what repository evidence requires; every worker writes exactly one page and owns nothing else.

Every page MUST begin with valid OKF v0.2 concept front matter (`type` required; `title`,
`description`, `tags` recommended). Workers must not author `generated`, `verified`,
`sources`, `timestamp`, or OpenWiki control fields — OpenWiki owns those. The
skeleton-critic and QA-verifier subagent waves of the old v0.3.3 port are gone: upstream
deleted both subsystems, and the per-page worker model replaces them. The **diagram
discipline** now comes from upstream's shared prompt blocks: where a runtime flow, lifecycle,
data model, or branching control flow is clearer as a picture, the page embeds a Mermaid
fence (`sequenceDiagram` / `stateDiagram-v2` / `erDiagram` / `flowchart`), grounded in
inspected source. The broken-link and mermaid repair loops are the port's own `[adapted]`
additions: a worker that finds an `openwiki: broken internal link` or
`openwiki: mermaid parse failed` comment repairs the target or fence and deletes the comment.

**Claims reconciliation is now in scope** (adaptation (d) above). After writing its page, a
worker runs:

```bash
python3 <finalizer> claims-submit <page-id> <payload.json>
```

where `<page-id>` is the page path relative to `openwiki/` without `.md`, and the sparse
payload carries only the decisions the edits require: `confirmedClaimIds` for rechecked
issue Claims, `claims` for revised or new propositions (evidence as canonical `repo://` URIs
with optional `#L20-L48` line ranges), `retractedClaimIds` for removed propositions. The
ledger is `.openwiki-claims.db` (sqlite3, standard library) at the repository root. Claims
capture the material, source-dependent propositions the wiki relies on — responsibilities,
flows, invariants, boundaries — so that later runs can detect when the evidence under them
moved.

**Step 3b — finalize (deterministic, no model involved).** Runs
[`scripts/openwiki-finalize.py`](../scripts/openwiki-finalize.py) in finalize mode:
```bash
python3 <the Step 2 path> openwiki --actor <the model you are running as>
```
Regenerates every directory `index.md` (the root carries `okf_version: "0.2"`), annotates
broken internal links with an HTML comment rather than deleting anything, structurally lints
every ```mermaid fence (failed fences degrade to ```text with a repair comment), reconciles
Claim evidence against the Step 2 source hashes (stale Claims get a repair comment in the page
and `status: stale` in the ledger; rechecked-and-unchanged evidence restores `current`), then
reconciles **generated provenance**: pages whose body changed this run are stamped
`generated: { by: <actor>, at: <now> }` and lose any legacy `timestamp`; unchanged pages keep
(or are restored to) their prior stamp. It deletes `.openwiki-run.json`, always exits 0, and
never deletes content. It is idempotent by contract — a run that changes no page bodies leaves
every wiki file byte-identical — otherwise a no-op `update` would churn files and defeat the
gate described below.

Its first line of output, on every run including the early returns, is the copy's own version:

```
openwiki-finalize: version 0.9.1
```

This exists because the script resolves from the five candidate paths above, any of which may
hold a marketplace install, a hand-copied folder, or a symlink into a checkout — and a stale
copy is otherwise indistinguishable from a current one in its output. Three separate incidents
have been an out-of-date finalizer doing the wrong thing in silence; the worst regenerated an
authored `openwiki/experience/index.md` and stamped its candidates on a version that predated
`EXCLUDED_DIRS` entirely. `VERSION` is pinned to `package.json` by `TestVersionBanner`, so the
number it reports is the one users install by. Nothing parses this script's stdout, so the
banner costs nothing to add.

**Step 4 — persist metadata.** Write `openwiki/.last-update.json` on **every** completed run,
including no-ops (upstream #647):
```json
{ "updatedAt": "<ISO 8601>", "command": "init|update", "gitHead": "<git rev-parse HEAD>", "model": "<model id>", "language": "<resolved language>", "status": "complete" }
```
`status` is upstream's `UpdateRunStatus` (`complete` | `interrupted`). This port always writes
`complete`: it cannot persist metadata mid-interrupt, so an interrupted run leaves the previous
file untouched and the next update re-runs on the dirty tree — the conservative equivalent of
`interrupted`. The persisted `.openwiki-plan.json` plus the Claims ledger let a resumed run
skip pages whose bodies and evidence are already current. A completed run deletes
`.openwiki-plan.json`.

## Idempotence & state

Several independent mechanisms keep re-runs cheap and honest:

- **Body-hash snapshot (Steps 2/3b)** — each page's SHA-256 decides whether its `generated`
  stamp advances. Unchanged bodies keep (or are restored to) their prior stamp, so a second
  consecutive full run leaves every wiki file byte-identical. Only `.last-update.json`
  refreshes its timestamp on a no-op, by design — and the tree hash the gate cares about
  excludes it.
- **`gitHead` in `.last-update.json`** — the commit the *next* `update` diffs against. This
  single file replaces upstream OpenWiki's SQLite checkpointer; durable crash-resume is
  intentionally dropped as unnecessary on these hosts. The single changed-paths window feeds
  the planner, which applies per-page baselines from `.openwiki-run.json` so already-updated
  pages are not regenerated.
- **The Claims ledger (`.openwiki-claims.db`)** — every page's material propositions with
  `repo://` evidence URIs. Snapshot mode refreshes the source hashes; `--issues` surfaces
  stale ones; finalize mode annotates them in the page; the owning page's next worker
  confirms, revises, or retracts each. A proposition that silently stopped being true is the
  failure mode this closes.
- **`EXCLUDED_DIRS` in `openwiki-finalize.py`** — every pass (frontmatter backfill, index
  generation, link annotation, provenance stamping) reaches the filesystem through one helper,
  `_iter_dirs`, and that helper refuses to descend into a directory named `experience`. Two
  checks are required to keep every deterministic pass from *writing* anywhere inside the
  [experience layer](experience-layer.md) — `_iter_dirs` keeps every pass from descending into
  it, and `render_index` has its own, load-bearing `EXCLUDED_DIRS` check when building a parent
  index — `_iter_dirs` yields its own argument *before* it filters anything, so without that
  second check `_has_real_markdown` would report real pages inside an excluded directory and
  every parent index would link straight into the layer. With both checks in place the layer
  never gets an index written inside it, a body-hash entry, a stamped `generated` field, or a
  backfilled front-matter block. The layer is written and owned by its own modes, not by a
  wiki run, so none of that machinery should ever touch it.

  The one deliberate exception is navigation (OW-9). Not writing inside the layer is the
  invariant; making the layer *unreachable* was an accident of it. A knowledge base that
  accumulates across runs and that nothing links to is a knowledge base nobody reads, so
  `render_index` emits exactly one fixed `- [Experience](experience/index.md)` entry — root
  index only, and only when that `index.md` exists and the directory holds a real page. Both
  conditions are load-bearing: `pass_links` runs immediately after `pass_indexes`, so authoring
  a link to a missing target would annotate the root index as broken on the same run, and an
  index-only stub advertises a layer with nothing behind it. A *nested* `experience/` is the
  accident the exclusion exists to catch and stays unlinked — `report_excluded_dirs` warns
  about it instead.

## Root agent-file wiring

Upstream v0.9.0 repository prompts carry no security section — upstream enforces this in
harness tooling the port does not have — so the port carries its own `[adapted]` line in the
worker prompt: a run does **not** read secrets (`.env`, keys, credentials) and does **not**
create or edit agent instruction files (`AGENTS.md`, `CLAUDE.md`). `openwiki/INSTRUCTIONS.md`,
when present, is the user-authored repository brief: the planner reads it as scope and
priorities and never rewrites it in a normal run — and it is reserved from concept front
matter, index entries, and provenance like `index.md` and `log.md`. If a repository's agent
instructions already reference OpenWiki, a run keeps those references accurate but does not
edit them unless explicitly asked.

## Auto-run via a session-end hook

To keep the wiki fresh automatically, a host hook can invoke the command headlessly. The naive
version spawns a full frontier-model run **every turn** — even when nothing changed, it pays
the model cost just to let Step 0 discover there's no work.

[`hooks/openwiki-gate.sh`](../hooks/openwiki-gate.sh) fixes that by reproducing the Step 0 no-op
check in **pure shell** (a few `git` commands, zero tokens) and spawning `claude` **only** when
source actually changed since the recorded `gitHead`:

```sh
OPENWIKI_HOOK=1 setsid claude -p 'update the openwiki wiki for this repository' --permission-mode acceptEdits >/dev/null 2>&1 &
```

Its dirty-tree check strips both `openwiki/.last-update.json` and `openwiki/experience/`
before deciding whether the tree is clean — the metadata file is rewritten by every run and
the [experience layer](experience-layer.md) accumulates from agent sessions rather than from
source, so neither is a reason to spawn a documentation run. It also carries the
`OPENWIKI_HOOK=1` guard (the headless run fires its own `Stop` hook → the gate exits early to
avoid infinite recursion) and detaches with `setsid` so it never blocks the session. Wired in
the repository's own [`.claude/settings.json`](../.claude/settings.json) and
[`.codex/hooks.json`](../.codex/hooks.json) (`Stop`, same JSON shape); opencode drives the
same script through
[`.opencode/plugins/openwiki-gate.ts`](../.opencode/plugins/openwiki-gate.ts) (`session.idle`,
since opencode has no JSON hook array). All resolve `hooks/openwiki-gate.sh` relative to the
project directory, so the wiring only fires in a repository that carries the script. The
script's spawn line is `claude -p`; a Codex or opencode user swaps it for `codex exec` or
`opencode run`. [`hooks/test_gate.sh`](../hooks/test_gate.sh) stubs `claude` and exercises
every skip/run branch — run it after touching the gate.

Note the distinction from [the wiki CLI](install-and-cli.md): the *gate* is repo-local
session-end wiring that this repository carries for itself, while `wiki install` lays down
*session-start* notices (Claude Code hook, pi extension) that only point the agent at an
existing wiki. The two never interact.

## Detecting upstream drift

The wiki's own idempotence (above) answers "did *this* repo change?". A second, independent
loop answers "did *upstream* change?" — and it exists because nothing here can answer it
otherwise.

This port reproduces a slice of `langchain-ai/openwiki` as **prose inside prompt files**. There
is no import, no lockfile entry, no dependency edge of any kind. Upstream can rewrite the
planner prompt and every check in this repo still passes — that gap is exactly how the port
spent six weeks tracking upstream `0.0.4` while upstream had already moved to `v0.3.3` before
the OW-3 re-port closed it, how the OW-6 re-port closed the next gap to `v0.5.0`, and how the
0.9.1 port later closed the largest one, to `v0.9.0`.

So the drift is polled instead:

- [`upstream.lock.json`](../upstream.lock.json) pins `trackedRef` (`v0.9.0`, the ref this port
  was re-ported from) and, per reproduced file, a SHA-256 plus a `why` note naming what in this
  repo depends on it. Tracked today: `src/agent/index.ts`, `src/agent/repository-prompts.ts`,
  `src/agent/utils.ts`, `src/agent/wiki-finalizer.ts`, `src/agent/wiki-link-validator.ts`,
  `src/okf/frontmatter.ts`, `src/okf/generated-provenance.ts`, `src/okf/index-sync.ts` — the
  last five backing `scripts/openwiki-finalize.py`'s snapshot/finalize modes, the first three
  backing the lifecycle and the planner/worker prompts.
- [`scripts/check-upstream-drift.sh`](../scripts/check-upstream-drift.sh) resolves the latest
  upstream release, re-hashes each tracked file at that ref, and diffs against the lock. Exit `0`
  clean, `1` drift, `2` the check itself is broken (missing `jq`, unreachable API, bad `--ref`) —
  a distinction the CI job relies on, since a broken check must not read as "no drift".
- [`.github/workflows/upstream-drift.yml`](../.github/workflows/upstream-drift.yml) runs it
  weekly and keeps a **single** issue in sync with the report, closing it when the port catches
  up. One reused issue rather than a fresh one per run — a weekly job that opens a new issue
  every time trains you to ignore the label. It also runs on pull requests touching the lock or
  the script, so a hand-edited lock fails the PR.

A file recorded as `GONE` would mean it does not exist at `trackedRef` — the lock's way of
saying "upstream has this and the port does not cover it yet". None of the currently tracked
files are in that state; what upstream ships and this port deliberately does not is recorded
in `upstream.lock.json`'s `notCovered` map — the personal-wiki output mode and its OAuth
connectors (`src/agent/prompts/personal.ts`), interactive chat (`CODE_SYSTEM_PROMPTS.chat`),
and upstream's own coding-agent installer (`src/integrations/*`, of which this port *is* the
alternative distribution) — and in the [README's Fidelity section](../README.md#fidelity).

**Two traps worth keeping.** Never hash a file body captured through `$(...)` — command
substitution strips trailing newlines, so every hash silently shifts and the check reports
drift even against the ref the lock was built from. And an explicit `--ref` is validated
before hashing, because a typo'd ref 404s every file and the report then claims upstream
deleted the whole agent.

Note that `--update` only *records* the current upstream hashes. It does not re-port anything;
running it without doing the porting work converts a true alarm into a false all-clear.

## Headless / CI

For non-interactive runs, give the agent a workspace-write sandbox and non-interactive
approvals so it can run the read-only git commands and write under `openwiki/`, e.g.:

```bash
codex exec --sandbox workspace-write --ask-for-approval never "run the openwiki skill: update the docs"
```

The skill needs: read-only git (`status`/`log`/`diff`/`rev-parse`/`show`/`blame`),
`find`/`sha256sum`/`rg` for discovery and the snapshot, `python3` for the finalizer and the
Claims ledger, and writes limited to `openwiki/` plus the three root state files
(`.openwiki-run.json`, `.openwiki-plan.json`, `.openwiki-claims.db`) — `AGENTS.md` /
`CLAUDE.md` are deliberately excluded, since the worker prompt already forbids writing them
during normal runs.

## Related pages

- [quickstart.md](quickstart.md) — entry point, task routing, and install.
- [install-and-cli.md](install-and-cli.md) — the `wiki` CLI: symlink install, session-start
  notices, uninstall.
- [view-preview.md](view-preview.md) — the `wiki view` browser preview.
- [experience-layer.md](experience-layer.md) — the accumulated `openwiki/experience/` subtree
  and its three guards.
