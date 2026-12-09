#!/usr/bin/env node
// agent-is-openwiki — one command: preview a wiki, or install the skill into a host.
// Zero runtime dependencies: Node builtins + python3 (standard library) only.
"use strict";
const args = process.argv.slice(2);
const cmd = args[0];

if (cmd === "install" || cmd === "uninstall") {
  require("./install.cjs");
} else if (cmd === "help" || cmd === "--help" || cmd === "-h") {
  console.log(`openwiki-view — OpenWiki v0.9.1 skills port (npm: agent-is-openwiki) + wiki preview

  openwiki-view [wiki-dir] [--port N] [--no-open]   preview an openwiki/ wiki in the browser
  openwiki-view install [claude|codex|all] [--project] [--dir NAME]
  openwiki-view uninstall [claude|codex|all] [--project] [--dir NAME]

The skill (SKILL.md + scripts/openwiki-finalize.py) is what your coding agent
loads; the preview command is for humans. No npm runtime dependencies.
`);
} else {
  import("../view/dist/cli.js").catch((err) => {
    console.error(`openwiki-view: ${err.message}`);
    process.exit(1);
  });
}