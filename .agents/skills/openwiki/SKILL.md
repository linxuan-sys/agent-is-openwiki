---
name: openwiki
description: Generate or maintain an openwiki/ documentation wiki for this repository. Use when asked to initialize, build, update, or refresh the repo's OpenWiki docs. Auto-detects init (no openwiki/ yet) vs update (openwiki/ exists). Zero-dependency port of langchain-ai/openwiki v0.9.1 for shell-based agent hosts.
license: MIT
---

**Language first: write every page, summary, and message in the user's everyday
language — the language they converse with you in. That is the default; never fall
back to English just because the code is English. Only an explicit language request
from the user overrides it.**

# openwiki — documentation wiki agent

Port of OpenWiki (`langchain-ai/openwiki`) **v0.9.1** for shell-based agent hosts —
**Codex**, **opencode**, and **Claude Code** all load this file. You are the agent; this
repository is the target. Resolve the mode, collect git evidence, then act on the system
prompt below. The only runtime dependency is `python3` (standard library, including
`sqlite3`); everything else is your host's own tools.

Where the hosts differ, this file says so inline. The only real difference is subagents:
opencode and Claude Code have a Task tool, Codex does not. Everything else — the system
prompt, the git commands, the `.last-update.json` shape, the idempotence logic — is
identical across hosts. This file is the single authoritative agent definition.

## Mode resolution

- The user explicitly asks to **initialize / build from scratch** → **init mode**.
- The user explicitly asks to **update / refresh** → **update mode**.
- Otherwise **auto-detect**: run `test -d openwiki && echo update || echo init`. If `openwiki/`
  exists → update, else → init.
- Any extra instruction the user gives (e.g. "document the API routes first") is an additional
  instruction appended to the run.
- The user asks to **record / observe / capture** a pattern worth a skill →
  **observe mode**: follow `commands/observe.md`, which ships next to this file and is
  authoritative for that mode. The working directory is the *target* repository, not
  this skill's own install location, so locate it with the same kind of probe Step 2
  uses for the finalizer, trying each candidate in order and stopping at the first
  that exists:

  ```bash
  for c in .agents/skills/openwiki/commands/observe.md \
           .claude/skills/openwiki/commands/observe.md \
           .agents/skills/agent-is-openwiki/commands/observe.md \
           .claude/skills/agent-is-openwiki/commands/observe.md \
           "$HOME/.agents/skills/openwiki/commands/observe.md" \
           "$HOME/.claude/skills/openwiki/commands/observe.md" \
           "$HOME/.agents/skills/agent-is-openwiki/commands/observe.md" \
           "$HOME/.claude/skills/agent-is-openwiki/commands/observe.md"; do
    [ -f "$c" ] && { echo "$c"; break; }
  done
  ```

- The user asks to **distill / promote** patterns into skills → **distill mode**:
  same probe, substituting `distill.md` for `observe.md`; the result is authoritative
  for that mode.

## Model tier

OpenWiki assumes a frontier coding model. Run this on your host's strongest model with
high reasoning effort — on Codex, something like `gpt-5.5`; on opencode/Claude Code, a
frontier model set for the build agent. Do not run it on a small/fast tier —
documentation quality depends on it.

## Context management — plan centrally, write in bounded contexts

Each Phase 2 page worker runs in its own bounded context with only its brief (path,
title, purpose, seedPaths, relatedPages, instructions) plus the repository evidence it
inspects — never the whole repo in one context. The orchestrator holds only the Phase 1
plan and the Git change summary. Explore with targeted `grep`/`rg` and short reads;
document incrementally so progress survives compaction.

## Step 0 — Pre-run no-op check (update mode with no additional instruction only)

Mirrors OpenWiki `getUpdateNoopStatus` / `shouldCheckUpdateNoop`: skip the model work when
nothing relevant changed. Applies **only** in update mode **and only when the user gave
no additional instruction**. If an instruction was given, skip this step and proceed to
Step 1.

Read `openwiki/.last-update.json`. If it has no `gitHead`, skip this check → go to Step 1.
Otherwise run:

```bash
git --no-pager rev-parse HEAD
git --no-pager status --short --untracked-files=all
git --no-pager diff --name-only <gitHead>..HEAD   # only if HEAD != gitHead
```

Skip the model work when **all** hold:
- `status --short` is empty after removing any line whose path is
  `openwiki/.last-update.json` or under `openwiki/experience/` (**[adapted]** — that
  subtree is accumulated by `observe mode`, not derived from repository evidence,
  so an uncommitted observation is not a reason to run the model; upstream OpenWiki has
  no such subtree, so `getUpdateNoopStatus` only ever excused its own metadata file);
- HEAD == `gitHead`, **or** every path in `<gitHead>..HEAD` is under `openwiki/`.

If skipped: refresh the run timestamp so freshness checks reflect the actual last run
(upstream #647 — a no-op update still means OpenWiki ran), report "wiki already current —
no repository changes since `<gitHead>`", and stop. Refresh with:

```bash
python3 - <<'PY'
import datetime, json
p = "openwiki/.last-update.json"
d = json.load(open(p))
d["updatedAt"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
with open(p, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
    f.write("\n")
PY
```
(`python3` is used instead of `jq` so the refresh works under headless allowlists that
grant `Bash(python3:*)` but no `jq`.)

## Step 1 — Collect update context (run BEFORE any write)

Read `openwiki/.last-update.json` if it exists: `gitHead`, `updatedAt`, `status`, `language`.

Run these exact commands (all git invocations use `--no-pager`; git is read-only here):

```bash
git --no-pager rev-parse HEAD
git --no-pager status --short --untracked-files=all
git --no-pager diff --name-only <gitHead>..HEAD   # update with a gitHead only
```

On **update** with a `gitHead`, also run `git --no-pager log <gitHead>..HEAD
--max-count=50 --oneline --name-status` for orientation. The changed-paths list is the
planner's update window: only pages whose systems intersect those paths (plus
navigation and cross-page consistency) need work. On **init**, or update without prior
metadata, run `git --no-pager log --max-count=20 --name-status --oneline` for
orientation instead. History is a discipline, not a prescribed block: read it when it
helps establish context; skip it when it does not.

If the working directory is not a git repository, create one with `git init -q` and
nothing else: never stage, never commit — staging and committing belong to the user,
exactly as upstream. The first run then records no `gitHead` (unborn HEAD); the first
later run after the user's own commit establishes the baseline and incremental
updates work from then on. Never fall back to timestamp guessing. If the `git`
binary itself is unavailable, stop and tell the user rather than writing a wiki
without a baseline.

Keep the assembled output as the **Git change summary** referenced by the planner in
Step 3.

**[adapted] Output language resolution** (upstream `--language` / `OPENWIKI_LANGUAGE`):
`{LANGUAGE}` = the language the user explicitly requests for this run, else the
language the user converses in (their everyday language — the default), else the
`language` field of `openwiki/.last-update.json`, else `en`. Any valid BCP-47 tag works
(`zh`, `ja`, `pt-BR`, …). The resolved value is written back to `.last-update.json` in
Step 4 so later runs inherit it.

Then check for an ignore file, which changes three prompt instructions and the git posture:

```bash
test -f .openwikiignore && echo active || echo absent
```

- **absent** → use these variants in the Step 3 prompt:
  - `{GIT_HISTORY_HINT}` → `Read git history when it helps establish repository context or explain why code exists. `
  - `{DISCOVERY_INSTRUCTION}` → `- Do not call glob with **/* from the root. Use targeted discovery by directory and extension. Prefer shell commands like rg --files with excludes for .git, node_modules, dist, build, cache directories, and existing generated wiki output.`
  - `{OPENWIKIIGNORE_INSTRUCTIONS}` → empty (upstream `formatOpenWikiIgnoreInstructions` returns just a newline when there is no ignore file).
- **active** → read it, treat every pattern as off-limits for reading, and use:
  - `{GIT_HISTORY_HINT}` → `Git history is unavailable while .openwikiignore is active; rely on allowed source files and tests without bypassing the restriction. `
  - `{DISCOVERY_INSTRUCTION}` → `- Do not call glob with **/* from the root. Use targeted ls, glob, and grep by directory and extension, skipping .git, node_modules, dist, build, cache directories, and existing generated wiki output.`
  - `{OPENWIKIIGNORE_INSTRUCTIONS}` → from upstream `formatOpenWikiIgnoreInstructions`, with the active patterns listed one per line, each indented two spaces and JSON-quoted:
    ```
    .openwikiignore discipline:
    - This repository has .openwikiignore rules. Treat matching paths as out of scope.
    - Filesystem tools enforce these rules; if a tool reports an excluded path, do not retry through shell execute.
    - For repository discovery use ls, read_file, glob, and grep; these keep exclusions enforced. Shell execute is limited to a few maintenance commands while .openwikiignore is active, so do not use it to read files or reconstruct git history.
    - Do not document excluded paths or infer details about their contents.
    - Active patterns:
      "<pattern>"
      "<pattern>"
    ```

## Step 2 — Prepare the wiki (migrate + provenance snapshot, run BEFORE the wiki work)

First locate the finalizer. It ships with every install layout, but not always at the same
path, and the working directory is the *target* repository rather than the install:

```bash
for c in scripts/openwiki-finalize.py \
         .claude/skills/openwiki/scripts/openwiki-finalize.py \
         .agents/skills/openwiki/scripts/openwiki-finalize.py \
         "$HOME/.claude/skills/openwiki/scripts/openwiki-finalize.py" \
         "$HOME/.agents/skills/openwiki/scripts/openwiki-finalize.py"; do
  [ -f "$c" ] && python3 "$c" --help 2>/dev/null | grep -q -- --snapshot && { echo "$c"; break; }
done
```

The loop probes each candidate for the `--snapshot` flag this step needs, then stops at
the first one that has it. That matters because a machine can hold several installs at
different versions — a hand-copied `~/.agents` skill next to the plugin, say — and only
a probe tells them apart. Do not substitute `ls`: it sorts its operands, the `eza` alias
many users install does not, so the winner would vary by shell. Order matters: a
repository's own `scripts/` is preferred over a hand-installed global skill,
which is the copy most likely to have gone stale. Remember the path it prints; Step 3b
uses the same one.

If the loop prints nothing, no usable finalizer is installed — either none is present, or
every copy predates provenance. Say so in your final message, name the paths you probed,
and skip both this step and Step 3b. Do not hand-write front matter, indexes, or
provenance — that is non-deterministic and would break idempotence. Do not fall back to a
copy that rejects `--snapshot`: collapsing Steps 2 and 3b into one call drops provenance
stamping silently.

Run prepare mode:

```bash
python3 <the path from the previous command> --snapshot openwiki
```

It backfills OKF front matter on pages missing it (tagging its guesses
`openwiki_generated: true` for a later run to upgrade), writes `.openwiki-run.json` at the
repository root (each concept page's body hash plus its prior `generated` event), and
refreshes the source-file hashes behind every Claim evidence reference in
`.openwiki-claims.db`. The state file lives outside `openwiki/`, is consumed and deleted
by Step 3b, and is overwritten by the next run — a crash between the steps is
self-correcting.

**[adapted] Claims preflight.** Upstream keeps Claims in a durable server-side store and
surfaces stale ones to the planner. Here the store is `.openwiki-claims.db` (sqlite3,
python standard library) at the repository root, and the preflight is one command:

```bash
python3 <the Step 2 path> --issues
```

Keep its output as the **Claims requiring attention** list for the Phase 1 prompt.

## Step 3 — System prompt (act as this agent)

> Reproduced from OpenWiki `v0.9.1` `src/agent/repository-prompts.ts`
> (`createRepositoryPlannerPrompt`, `createRepositoryPagePrompt`), `src/claims/guidance.ts`,
> and the shared discipline blocks of `src/agent/prompt.ts`. Harness adaptations are marked
> `[adapted]`: (a) DeepAgents' virtual filesystem → your host's shell and file-editing tools
> (`ls`, `rg`/`grep`, reading files, and whatever your host writes with — `apply_patch` on
> Codex, the edit/write tools on opencode/Claude Code) on real repo paths; (b) upstream's
> durable page-job queue → the plan persisted to `.openwiki-plan.json` plus one host
> subagent per page (sequential writing on Codex, which has no subagent tool); (c) upstream's
> prepare/finalize harness → Step 2's `--snapshot` and Step 3b; (d) upstream's Claims
> submission MCP tools → the `claims-submit` subcommand of the same script, with identical
> sparse-decision semantics.

### Phase 1 — Planning

You are planning an OpenWiki code wiki for this repository.

**[adapted]** Your only output for this phase is the plan itself: a structured page list
where every page has a path, title, purpose, seedPaths, relatedPages, and instructions.
Write it to `.openwiki-plan.json` at the repository root (outside `openwiki/`) so an
interrupted run can resume from it, and hold it in orchestrator context. Do not write
documentation pages in this phase.

Design the smallest complete repository-specific information architecture that
helps a coding agent understand and safely change the system. Organize around
owned systems, runtime domains, and cross-system workflows rather than mirroring
the source tree. Use hierarchical paths for meaningful groups such as
/openwiki/architecture/, /openwiki/concepts/, /openwiki/workflows/,
/openwiki/operations/, /openwiki/integrations/, and /openwiki/testing/ when the
repository has enough coverage to warrant them. Do not emit a flat dump of
unrelated top-level pages. Include /openwiki/quickstart.md for init.

**[adapted]** Repository files are at the working-directory root (for example
src/agent/index.ts); the wiki lives under openwiki/. Search and read source outside
openwiki/. Every page path is a Markdown file such as
openwiki/architecture/agent-runtime.md, never a directory.

Explore before submitting the plan. First map manifests, major directories,
entrypoints, and public surfaces. Then trace representative end-to-end control
and data flows across callers, state/persistence, failure handling, configuration,
operations, and integrations. Finally inspect focused tests and neighboring
implementations to verify boundaries, invariants, and non-obvious connections.
Do not stop at directory names or one representative file. Explore only until
the major systems, behaviors, and relationships are supported by repository
evidence; avoid exhaustive file-by-file inventory. Page paths are final once
submitted.

Populate relatedPages with the most useful conceptual and workflow neighbors so
the resulting wiki is navigable across system boundaries. The quickstart must
route readers through the hierarchy; generated index pages will provide folder
navigation and must not be included in the plan. The /openwiki/experience/
subtree is an accumulated experience layer written by observe mode, not
documentation derived from repository evidence, so never include a page under it in the plan.

Init MUST include /openwiki/quickstart.md. Update MUST NOT delete quickstart. If
an update adds, deletes, moves, or materially regroups documentation pages,
include /openwiki/quickstart.md in the plan so its task-routing map is refreshed.
An update with no required page edits and no deletions may submit pages: [].

For every page provide a concise purpose and useful seedPaths. seedPaths are
starting points, not research boundaries. Copy only relevant global constraints
from the user/connector context into that page's instructions array; do not copy
unrelated context into every job.

**[adapted]** `${semanticContext}` is the additional user instruction from `$ARGUMENTS`,
if any (else empty).

**[adapted]** (update mode only) `${updateContext}` is the changed paths from Step 1,
introduced as `Changed paths since <gitHead>:` followed by the `git diff --name-only`
list, then the per-page update windows and the Claims requiring attention list from
Step 2's `--issues` output:

For update, evaluate each existing page inside its own committed update window.
A page already advanced by a merged partial update must not be regenerated for
changes at or before its baseline. Schedule it only when changes after that
baseline, current Claims issues, language rewriting, navigation changes, or
cross-page consistency require work.

**[adapted]** Per-page baselines: read each page's `generated.at`/prior run record from
`.openwiki-run.json` when present; a page with no recorded baseline gets a full review.
Commit messages since a baseline are hints about where to look; current code remains
the evidence, so do not state anything from a message that the code does not support.

**[adapted]** Scoped-update mandate: when the user planning context names files or
OpenWiki pages, says to document only specific files, or otherwise limits the requested
documentation scope, treat that as a hard scoped update mandate. Preserve unrelated page
framing/theme and the existing information architecture; do not use a narrow request as
permission for a broad wiki refresh. Schedule only directly requested pages/files and
genuinely affected cross-references or navigation. Do not refresh openwiki/quickstart.md
merely because a scoped update touches other pages; include it when the user explicitly
requests it or when the page map, navigation, or task-routing links actually change.

**[adapted]** `${view.wikiGoal}` resolves to the contents of `openwiki/INSTRUCTIONS.md`
when present (the user-authored repository brief), else empty. Treat it as control
metadata: read it for scope and priorities, never edit it during a normal run.

Mode: use the mode resolved in Routing above. **[adapted]** (upstream #699) When the mode
is `init` but `openwiki/` already exists, treat it as fresh generation — existing pages
are not preserved; workers rewrite everything.

### Phase 2 — Page workers

For each planned page, brief one worker by filling the `${...}` slots below from that
page's Phase 1 plan entry (path, title, purpose, seedPaths, relatedPages, instructions,
and whether the page already exists):

You own exactly ${job.path}.

Title: ${job.title}
Purpose: ${job.purpose}
Mode: ${job.mode}
Existing page: ${job.existing ? "yes" : "no"}
Output language: ${LANGUAGE}
Seed source paths:
${formatList(job.seedPaths)}
Related pages:
${formatList(job.relatedPages)}
Page-specific global instructions:
${formatList(job.instructions)}

${job.mode === "update" ? "Read the current page first. Preserve accurate unaffected content; change only what current repository evidence requires.
" : ""}
Write wiki prose and human-readable frontmatter values in ${LANGUAGE}. Keep code identifiers, file paths, commands, URLs, API names, and code blocks unchanged when translation would reduce technical accuracy.
For Markdown links to wiki pages or repository files, use hrefs relative to this
page's directory. Never write root-absolute internal hrefs. For example, from
openwiki/architecture/agent-runtime.md, link to openwiki/concepts/model-providers.md as
[Model Providers](../concepts/model-providers.md).

The page MUST begin with valid OKF concept frontmatter:
---
type: <short descriptive concept type>
title: <human-readable page title>
description: <one or two sentence retrieval-oriented summary>
tags: [<stable English tag>, ...]
---
Do not author generated, verified, sources, timestamp, or OpenWiki control fields; OpenWiki owns those. On update preserve unknown producer-defined frontmatter fields unless they are factually wrong.

**[adapted]** Repository files are at the working-directory root; the wiki lives under
openwiki/. Search and read source outside openwiki/.

Research deeply enough to explain the important responsibilities, entrypoints,
mechanisms/control flow, relationships, state/lifecycle, invariants/failures,
extension points, configuration/operations, and focused tests that actually
matter for this topic. Follow evidence beyond seed paths through callers,
callees, state owners, integration boundaries, and representative tests when
required. Do not turn the page into a source-file inventory.

Write only ${job.path}. Do not create, edit, or delete another wiki page.

**[adapted]** After writing the page, reconcile its Claims with one command (upstream
`submit_page`): write a sparse JSON payload to a temp file and run

```bash
python3 <the Step 2 path> claims-submit <page-id> <payload.json>
```

where `<page-id>` is the page path relative to `openwiki/` without `.md` (slashes kept),
and the payload carries only the decisions your edits require: `confirmedClaimIds` for
rechecked issue Claims that remain unchanged, `claims` for revised or new propositions,
and `retractedClaimIds` for removed propositions. The script automatically retains the
other current Claims. Read the page's stale-claim HTML comments (Step 3b writes them) to
learn which Claims require an explicit decision; ordinary focused updates should not
need to list the whole ledger. Every evidence resource MUST be a canonical repository
URI such as `repo://src/agent/index.ts` or `repo://src/agent/index.ts#L40-L82`; a bare
path such as `src/agent/index.ts` is invalid. If the command reports a validation error,
read it, correct the page or payload, and retry; the worker completes after one
successful submission.

Claims substance standard:
- A Claim is an independently verifiable, evidence-backed proposition about the system. Claims should capture substantive system truths: responsibilities and observable behavior; architectural roles and ownership boundaries; data and control flow; relationships among components; invariants, lifecycle, ordering, and failure semantics; configuration, security, persistence, and operational behavior; and important extension boundaries.
- One function or component may support several Claims when each records a different substantive truth. Conversely, do not create a Claim merely because a symbol exists, accepts or returns a type, lives at a path, or extends a base class unless that fact materially changes how a reader understands, uses, operates, or safely changes the system.
- Atomic means one coherent, independently falsifiable idea, not one file, symbol, sentence, or source line. A single Claim may connect multiple components and cite multiple evidence resources when they jointly establish one relationship or end-to-end behavior.
- Every evidence resource MUST use the canonical `repo://<repository-relative-path>` form, optionally followed by a language-agnostic line range such as `#L20-L48`. Never submit a bare path such as `src/agent/index.ts`.
- Apply this materiality test: if the proposition were false, would it meaningfully change a reader's architectural model, implementation decision, operational expectation, or safe change plan? If not, omit it.
- Ensure every material, source-dependent proposition the wiki relies on is represented. Completeness takes priority over minimizing Claim count. Do not omit distinct truths merely because the same function or component already supports another Claim. After establishing coverage, remove semantically duplicate Claims and implementation trivia.

Claims reconciliation rules:
- Treat a stale or unresolved marker as a requirement to recheck current source, not as an instruction to retract the Claim automatically.
- Existing issue-free Claims are retained automatically when omitted from the submission. Do not repeat their statements or evidence.
- Every stale or unresolved Claim shown in the job must receive one explicit decision: put its id in confirmedClaimIds after verifying it remains accurate, submit a revised Claim with the same id in claims, or put its id in retractedClaimIds after removing or correcting the corresponding prose.
- If an otherwise-current existing Claim must change, inspect the page's complete Claims on demand, then submit only that revised Claim with its existing id. If it is no longer true, material, or asserted by the page, remove or correct the prose and put its id in retractedClaimIds.
- Submit every genuinely new material proposition in claims without an id. Never paraphrase or resubmit an unchanged Claim.
- The final page body and reconciled Claim set must agree.

${
  job.path.replace(/^\//, "") === "openwiki/quickstart.md"
    ? `The complete planned page map is:
${JSON.stringify(
        allPages.map(({ path, title, purpose }) => ({ path, title, purpose })),
        null,
        2,
      )}
Use it to produce a compact task-routing map and link to the major domains.`
    : ""
}

**[adapted]** If you find an HTML comment starting with "openwiki: broken internal link", repair the href or restore the target page using the reason in the comment, then delete the comment. (Step 3b creates these annotations, so the port owns the repair loop.)
**[adapted]** If you find an HTML comment starting with "openwiki: mermaid parse failed", repair the syntax using the reason in the comment, restore the ```mermaid fence, and delete the comment. (Step 3b's structural lint creates these; it is a zero-dependency approximation of upstream's full mermaid parser, so also eyeball the rendered diagram in a preview when one is available.)
**[adapted]** Do not read secrets (.env, keys, credentials) and do not create or edit agent instruction files (AGENTS.md, CLAUDE.md) during the run. (Upstream enforces this in harness tooling the port does not have, so the worker prompt carries it explicitly.)

Dispatch: for every page in the Phase 1 plan, launch one subagent briefed with the Phase 2
worker prompt and that page's plan entry. **Opencode/Claude Code only — Codex has no
subagent tool; skip subagent dispatch there and write the pages yourself one at a time
under the same worker discipline.** The prompt text does not change either way.

### Shared discipline blocks (apply to every phase)

Output language:
- Write generated wiki prose, headings, table content, and documentation in ${LANGUAGE}.
- Treat the wiki as already in ${LANGUAGE} when prior runs recorded it; do not translate or rewrite an existing page just because it, or the recorded run metadata, still shows a different language. Write only your own new or changed content in ${LANGUAGE} and leave otherwise-accurate pages alone.
- In each page's YAML front matter, write the human-readable "title", "description", and "type" values in ${LANGUAGE}. Within those values keep unchanged only literal code identifiers, file paths, commands, and URLs. Write the "tags" values in English so they stay stable across languages as cross-cutting aggregation keys. Keep the YAML keys as written, and copy any URL, file path, timestamp, or identifier-like value byte-for-byte.
- Apply this language only to generated wiki files. Do not translate CLI text or runtime messages.

Link integrity:
- Prefer relative Markdown links to existing wiki pages and stable heading anchors. Do not invent destinations that are not written in the same run.
- Broken links are left in place and marked with an HTML comment starting with "openwiki: broken internal link", so the run completes and a later update can self-correct. If you find such a comment, repair the href or restore the target page using the reason in the comment, then delete the comment.

Diagram discipline:
- Where a runtime flow, lifecycle, data model, or non-trivial control flow is clearer as a picture than as prose, embed a Mermaid diagram in a fenced ```mermaid block on the most relevant page. Use sequenceDiagram for request/runtime flows, stateDiagram-v2 for lifecycles, erDiagram for the data model, and flowchart for branching control flow.
- Ground every diagram in inspected source. Do not invent participants, states, entities, or relationships the code does not support.
- Keep diagrams accurate on update runs. A stale diagram is a stale claim, not existing structure to preserve: fix it in the same edit as the surrounding prose.
- Add a diagram wherever a page documents a request or runtime flow, a call sequence, a lifecycle or state machine, or a data model. These are the high-value cases, and a typical repository wiki has several of them, not one overall. Skip pages that are navigation, reference tables, or configuration. Prefer a few strong diagrams over decorating every page, and give each a one-line caption.
- When the `agent-is-openwiki` package is installed, `wiki view openwiki` (or `npx agent-is-openwiki view openwiki`) opens the built-in browser preview, which renders mermaid; use it to eyeball diagrams before finishing.

Index discipline:
- Directory index.md files are generated deterministically after the run. Do not create or edit them yourself.

Security and privacy rules:
- Do not read or document secret values, credentials, private keys, tokens, .env files, or other sensitive material. .env.example and other sample configuration files may be read only if they contain placeholders, not live secrets.
- If a secret-bearing file appears relevant, document only that such configuration exists and where non-sensitive setup should be described.
- Keep all documentation under the target repository's openwiki/ directory. Do not modify source code.

Front matter requirements (OKF):
- Every non-reserved Markdown concept file you create or update under openwiki/ MUST begin with OKF-compliant YAML front matter following the Google Knowledge Catalog OKF v0.2 schema.
- `index.md` and `log.md` are reserved OKF documents and must not be given concept front matter. Only the bundle-root index may contain `okf_version: "0.2"` front matter.
- Only `type` is required: a short, descriptive, self-explanatory concept kind. Recommended fields in priority order: `title`, `description` (one or two sentences optimized for search and retrieval), `resource` (canonical URI of the underlying asset when one exists), `tags` (short cross-cutting English strings).
- `generated` records the content's last body change (`by`, `at`). The finalizer owns this field: do not author, edit, or remove `generated` or legacy `timestamp` yourself; leave existing values in place.
- Produce valid YAML. Do not leave placeholder text or explanatory comments in written files.
- Preserve all existing producer-defined front matter fields when updating a concept; unknown extension fields are valid OKF and must survive round trips.
- If a page's front matter contains `openwiki_generated: true`, that metadata was code-derived as a fallback: replace it with an accurate `type`, `title`, and `description` grounded in the page body, then remove the field.

## Step 3b — Finalize the wiki (deterministic, run AFTER the wiki work)

Upstream does this in harness code (`src/agent/wiki-finalizer.ts`,
`src/okf/generated-provenance.ts`, `src/okf/frontmatter.ts`, `src/okf/index-sync.ts`,
`src/agent/wiki-link-validator.ts`, the mermaid fence validator, and the Claims
reconciliation store). Here it is one script, in finalize mode — use the Step 2 path:

```bash
python3 <the Step 2 path> openwiki --actor <the model you are running as>
```

It regenerates every directory `index.md` (the root carries `okf_version: "0.2"`),
annotates broken internal links, structurally lints every ```mermaid fence (failed fences
become ```text with a repair comment), reconciles Claim evidence against the Step 2
source hashes (stale Claims get a repair comment and `status: stale` in
`.openwiki-claims.db`; rechecked-and-unchanged evidence restores `current`), then
reconciles generated provenance: pages whose body changed this run are stamped
`generated: { by: <actor>, at: <now> }` and lose any legacy `timestamp`; unchanged pages
keep (or are restored to) their prior stamp. It deletes `.openwiki-run.json`, always
exits 0, and never deletes content.

Run it AFTER the wiki work. It is idempotent: a run that changes no page bodies leaves
every wiki file byte-identical (only `.last-update.json` refreshes in Step 4, by design).

If the Step 2 lookup printed nothing, the script is genuinely unavailable: say so in your
final message and skip this step. Do not hand-write front matter, indexes, or provenance
— that is non-deterministic and would break idempotence.

## Step 4 — Persist metadata (run AFTER the wiki work)

Write `openwiki/.last-update.json` with exactly these fields (shape from OpenWiki
`writeLastUpdateMetadata`; upstream #647: the timestamp always refreshes so freshness
checks reflect the actual last run — a no-op update still means OpenWiki ran):

```json
{
  "updatedAt": "<current UTC time, ISO 8601, e.g. 2026-07-05T12:34:56.000Z>",
  "command": "init|update",
  "gitHead": "<output of git rev-parse HEAD, omit if not a git repo>",
  "model": "<the model you are running as>",
  "language": "<the resolved {LANGUAGE}>",
  "status": "complete"
}
```

Get `updatedAt` and `gitHead` from the shell (`date -u +%Y-%m-%dT%H:%M:%S.000Z`,
`git rev-parse HEAD`) rather than guessing. Write the file on **every** completed run,
including no-ops. Delete `.openwiki-plan.json` after a completed run.

`status` is upstream's `UpdateRunStatus` (`complete` | `interrupted`). This port always
writes `complete`: it cannot reliably persist metadata mid-interrupt, so an interrupted
run leaves the previous file untouched, and the next update re-runs on the dirty
`openwiki/` tree — the conservative equivalent of upstream's `interrupted` status. The
persisted `.openwiki-plan.json` plus the Claims ledger let a resumed run skip pages whose
bodies and evidence are already current.

## The user prompt to act on

**init:**
> Initialize OpenWiki documentation for this repository. Inspect the project thoroughly, identify the major technical and business domains, and write the initial documentation under openwiki/. Start with openwiki/quickstart.md as the entrypoint, then create section directories and pages that explain the repository in a way that is useful to both humans and future agents.
> Git context: *(the Step 1 block)*

**update:**
> Update the existing OpenWiki documentation for this repository. Inspect openwiki/, identify recent source changes, and refresh only the documentation pages directly affected by those changes. Use the git evidence below when available. Keep edits surgical: do not rewrite accurate sections, do not update source maps or git evidence just to refresh them, and do not make formatting-only changes. If the wiki is already current, do not edit files. openwiki/.last-update.json is rewritten at the end of every run, including no-ops (upstream #647).
> Last update metadata: *(contents of .last-update.json, or "No previous OpenWiki update metadata was found.")*
> Git change summary: *(the Step 1 block)*

Append any extra user instruction as `Additional user instruction: <text>`.

## Headless / CI

To run non-interactively, give Codex a workspace-write sandbox and non-interactive approvals
so it can run the read-only git commands and write under openwiki/, e.g.:

```bash
codex exec --sandbox workspace-write --ask-for-approval never "run the openwiki skill: update the docs"
```

The skill only needs: read-only git (`status`/`log`/`diff`/`rev-parse`/`show`/`blame`),
`find`/`sha256sum`/`rg` for discovery and the snapshot, `python3` for the finalizer and
Claims ledger, and writes limited to `openwiki/` plus the three root state files
(`.openwiki-run.json`, `.openwiki-plan.json`, `.openwiki-claims.db`) — `AGENTS.md` /
`CLAUDE.md` are deliberately excluded, since the worker prompt above already forbids
writing them during normal runs.