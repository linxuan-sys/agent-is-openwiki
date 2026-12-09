## OpenWiki

This repository has documentation located in the /openwiki directory.

Start here:
- [OpenWiki quickstart](openwiki/quickstart.md)

OpenWiki includes repository overview, architecture notes, workflows, domain concepts, operations, integrations, testing guidance, and source maps.

When working in this repository, read the OpenWiki quickstart first, then follow its links to the relevant architecture, workflow, domain, operation, and testing notes.

## Git house rules

- `origin` is `linxuan-sys/agent-is-openwiki`. All PRs and issues belong there.
- Pass `--repo linxuan-sys/agent-is-openwiki` explicitly to every `gh` command. In non-interactive runs (agent shells), `gh` skips its "which repo?" prompt and may otherwise target a wrong default.

## Releasing

- Bump `version` in [`package.json`](package.json) on any change
  that ships to installers — it is the only version string in the repo, and
  `scripts/test_finalize.py` pins the finalizer's `VERSION` constant to it. Without a
  bump, `npm update -g` reports "already at the latest version" and nobody receives the change.
- Version lineage: this port reproduces OpenWiki v0.9.1; upstream is frozen, so the version here
  advances on its own changes only.
