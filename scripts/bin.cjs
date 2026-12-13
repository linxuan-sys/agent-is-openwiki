#!/usr/bin/env node
// agent-is-openwiki — one command: wiki.
//   wiki view [wiki-dir]      preview an openwiki/ wiki in the browser
//   wiki install <host>       symlink both skills into a coding agent's skill dir
// Zero runtime dependencies: Node builtins + python3 (standard library) only.
"use strict";
const args = process.argv.slice(2);
const cmd = args[0];

if (cmd === "install" || cmd === "uninstall") {
  require("./install.cjs");
} else if (cmd === "view") {
  process.argv.splice(2, 1);
  import("../view/dist/cli.js").catch((err) => {
    console.error(`wiki: ${err.message}`);
    process.exit(1);
  });
} else if (cmd === "help" || cmd === "--help" || cmd === "-h" || cmd === undefined) {
  console.log(`wiki — OpenWiki-style documentation wiki skill (npm: agent-is-openwiki)

  wiki view [wiki-dir] [--port N] [--no-open]   preview an openwiki/ wiki in the browser
  wiki install [claude|pi|codex|opencode|other]   symlink both skills + route a session-start wiki notice
  wiki uninstall [claude|pi|codex|opencode|other] remove those symlinks and hooks

The skills (openwiki: SKILL.md + openwiki-finalize.py; openwiki-terms: glossary and
ADR formats) are what your coding agent loads; wiki view is for humans. No npm
runtime dependencies, no slash commands.
`);
} else {
  console.error(`wiki: unknown command: ${cmd} (try: wiki help)`);
  process.exit(1);
}