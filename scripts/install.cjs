#!/usr/bin/env node
// Zero-dependency installer for agent-is-openwiki (OpenWiki v0.9.1 skills port).
// Node builtins only. Copies the skill + finalizer script into host skill dirs;
// the host discovers the skill itself and calls the script from there.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const ROOT = path.resolve(__dirname, "..");
const MARKER = ".agent-is-openwiki-install.json";
const SKILL_SRC = path.join(ROOT, ".agents", "skills", "openwiki");
const DEFAULT_DIR = "agent-is-openwiki";

function usage() {
  console.log(`Usage:
  openwiki-view install [claude|codex|all] [--project] [--dir NAME]
  openwiki-view uninstall [claude|codex|all] [--project] [--dir NAME]

  claude   ~/.claude/skills/<dir>   (user scope)
  codex    ~/.agents/skills/<dir>   (user scope; opencode discovers the same dir)
  all      both (default)
  --project  install into ./.claude and ./.agents of the current repository instead
  --dir      skill directory name (default: ${DEFAULT_DIR}); keeps an existing
             "openwiki" skill from another install untouched

No slash commands are installed: the host loads SKILL.md as a skill and runs
scripts/openwiki-finalize.py from the installed directory.
`);
}

function parse(argv) {
  const opts = { action: argv[0], target: "all", project: false, dir: DEFAULT_DIR };
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--project") opts.project = true;
    else if (a === "--dir") opts.dir = argv[++i];
    else if (a === "claude" || a === "codex" || a === "all") opts.target = a;
    else throw new Error(`unknown argument: ${a}`);
  }
  if (!opts.dir || /[\\/]/.test(opts.dir)) throw new Error("--dir must be a plain directory name");
  return opts;
}

function targets(opts) {
  const home = opts.project ? process.cwd() : os.homedir();
  const list = [];
  if (opts.target !== "codex") list.push(path.join(home, ".claude", "skills", opts.dir));
  if (opts.target !== "claude") list.push(path.join(home, ".agents", "skills", opts.dir));
  return list;
}

function copyTree(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, entry.name);
    const d = path.join(dst, entry.name);
    if (entry.isDirectory()) copyTree(s, d);
    else fs.copyFileSync(s, d);
  }
}

function install(opts) {
  for (const skill of targets(opts)) {
    if (fs.existsSync(skill) && !fs.existsSync(path.join(skill, MARKER))) {
      throw new Error(
        `${skill} already exists and was not installed by this package. ` +
          `Pass --dir <other-name> to install beside it.`,
      );
    }
    copyTree(SKILL_SRC, skill);
    fs.mkdirSync(path.join(skill, "scripts"), { recursive: true });
    fs.copyFileSync(
      path.join(ROOT, "scripts", "openwiki-finalize.py"),
      path.join(skill, "scripts", "openwiki-finalize.py"),
    );
    fs.writeFileSync(
      path.join(skill, MARKER),
      JSON.stringify(
        { package: "agent-is-openwiki", version: require(path.join(ROOT, "package.json")).version },
        null,
        2,
      ) + "\n",
    );
    console.log(`installed: ${skill}`);
  }
  console.log("Done. Reload your host so it discovers the skill.");
}

function uninstall(opts) {
  for (const skill of targets(opts)) {
    if (!fs.existsSync(skill)) continue;
    if (!fs.existsSync(path.join(skill, MARKER))) {
      console.log(`skipped (not ours): ${skill}`);
      continue;
    }
    fs.rmSync(skill, { recursive: true, force: true });
    for (const parent of [path.dirname(skill), path.dirname(path.dirname(skill))]) {
      try {
        fs.rmdirSync(parent);
      } catch {
        /* parent still has other entries — leave it */
      }
    }
    console.log(`removed: ${skill}`);
  }
}

try {
  const opts = parse(process.argv.slice(2));
  if (opts.action === "install") install(opts);
  else if (opts.action === "uninstall") uninstall(opts);
  else {
    usage();
    process.exit(opts.action ? 1 : 0);
  }
} catch (err) {
  console.error(`openwiki-view: ${err.message}`);
  process.exit(1);
}