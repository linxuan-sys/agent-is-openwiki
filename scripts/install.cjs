#!/usr/bin/env node
// Zero-dependency installer for agent-is-openwiki (OpenWiki v0.9.1 skills port).
// Node builtins only. Symlinks the packaged skill directory into the host's
// skill dir; the host discovers SKILL.md itself and runs the finalizer from there.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const ROOT = path.resolve(__dirname, "..");
const SKILL_SRC = path.join(ROOT, ".agents", "skills", "openwiki");
const LINK_NAME = "openwiki";

function usage() {
  console.log(`Usage:
  wiki install [claude|codex|opencode|all]
  wiki uninstall [claude|codex|opencode|all]

  claude    ~/.claude/skills/openwiki   (symlink)
  codex     ~/.agents/skills/openwiki   (symlink; opencode discovers the same dir)
  opencode  same dir as codex
  all       both dirs (default)

No slash commands are installed: the host loads SKILL.md as a skill and runs
scripts/openwiki-finalize.py from the linked directory.
`);
}

function parse(argv) {
  const opts = { action: argv[0], target: "all" };
  for (const a of argv.slice(1)) {
    if (a === "claude" || a === "codex" || a === "opencode" || a === "all") opts.target = a;
    else throw new Error(`unknown argument: ${a}`);
  }
  return opts;
}

function targets(opts) {
  const home = os.homedir();
  const list = [];
  if (opts.target !== "codex" && opts.target !== "opencode") {
    list.push(path.join(home, ".claude", "skills", LINK_NAME));
  }
  if (opts.target !== "claude") list.push(path.join(home, ".agents", "skills", LINK_NAME));
  return [...new Set(list)];
}

function ours(link) {
  let st;
  try {
    st = fs.lstatSync(link);
  } catch {
    return false;
  }
  if (!st.isSymbolicLink()) return false;
  try {
    return fs.realpathSync(link) === fs.realpathSync(SKILL_SRC);
  } catch {
    // Dangling or unreadable target: realpath throws, but the raw link text
    // still tells us whether this package created it.
    try {
      return path.resolve(path.dirname(link), fs.readlinkSync(link)) === SKILL_SRC;
    } catch {
      return false;
    }
  }
}

function install(opts) {
  for (const link of targets(opts)) {
    if (fs.lstatSync(link, { throwIfNoEntry: false }) && !ours(link)) {
      throw new Error(`${link} already exists and is not this package's symlink; remove it first`);
    }
    fs.mkdirSync(path.dirname(link), { recursive: true });
    const type = process.platform === "win32" ? "junction" : "dir";
    // Link a temp name first, then rename over the destination: the host never
    // observes a window where the skill dir is missing.
    const tmp = `${link}.tmp-${process.pid}`;
    try {
      fs.symlinkSync(SKILL_SRC, tmp, type);
      fs.renameSync(tmp, link);
    } catch (err) {
      fs.rmSync(tmp, { force: true });
      if (process.platform !== "win32") throw err;
      // Windows cannot rename over an existing junction; replace explicitly.
      fs.rmSync(link, { force: true });
      fs.symlinkSync(SKILL_SRC, link, type);
    }
    console.log(`linked: ${link} -> ${SKILL_SRC}`);
  }
  console.log("Done. Reload your host so it discovers the skill.");
}

function uninstall(opts) {
  for (const link of targets(opts)) {
    if (!ours(link)) {
      console.log(`skipped (not ours): ${link}`);
      continue;
    }
    fs.rmSync(link);
    console.log(`removed: ${link}`);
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
  console.error(`wiki: ${err.message}`);
  process.exit(1);
}