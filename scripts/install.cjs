#!/usr/bin/env node
// Zero-dependency installer for agent-is-openwiki (OpenWiki-style wiki skill).
// Node builtins only. Symlinks the packaged skill directory into the host's
// skill dir; the host discovers SKILL.md itself and runs the finalizer from there.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const ROOT = path.resolve(__dirname, "..");
const SKILLS = ["openwiki"].map((name) => ({
  name,
  src: path.join(ROOT, ".agents", "skills", name),
}));
const { wikiNotice } = require("./hooks/wiki-context.cjs");

// Generated host artifacts must not embed this package's install path: machines
// and OSes differ, and the package may move. The notice function is inlined as
// source instead, so every generated file is self-contained.
const NOTICE_FN = wikiNotice.toString();
const NOTICE_FN_ONE_LINE = NOTICE_FN.replace(/\s*\n\s*/g, " ");
const HOOK_INLINE =
  'const fs=require("node:fs"),path=require("node:path");' +
  `const wikiNotice=${NOTICE_FN_ONE_LINE};` +
  'let i="";process.stdin.setEncoding("utf8");' +
  'process.stdin.on("data",c=>i+=c);' +
  'process.stdin.on("end",()=>{let cwd=process.cwd();' +
  'try{const p=JSON.parse(i);if(p&&typeof p.cwd==="string")cwd=p.cwd;}catch{}' +
  'const n=wikiNotice(cwd);if(n)process.stdout.write(JSON.stringify(' +
  '{hookSpecificOutput:{hookEventName:"SessionStart",additionalContext:n}})+"\\n");});';

function usage() {
  console.log(`Usage:
  wiki install [claude|pi|codex|opencode|other]
  wiki uninstall [claude|pi|codex|opencode|other]

  claude    ~/.claude/skills/openwiki        (symlink) + SessionStart hook
  pi        ~/.pi/agent/skills/openwiki      (symlink) + session context extension
  codex     ~/.codex/skills/openwiki         (symlink) + SessionStart hook (hooks.json)
  opencode  ~/.config/opencode/skills/openwiki (symlink) + context plugin
  other     ~/.agents/skills/openwiki        (symlink only, the shared cross-agent dir)

  Each host target uses that host's PRIVATE skill dir. Only "other" writes the
  shared ~/.agents/skills dir. Default target: other.

No slash commands are installed: the host loads SKILL.md as a skill and runs
scripts/openwiki-finalize.py from the linked directory. The hook/extension only
adds a notice when the working directory contains an openwiki/ wiki.
`);
}

function parse(argv) {
  const opts = { action: argv[0], target: "other" };
  for (const a of argv.slice(1)) {
    if (a === "claude" || a === "pi" || a === "codex" || a === "opencode" || a === "other") opts.target = a;
    else throw new Error(`unknown argument: ${a}`);
  }
  return opts;
}

const SKILL_DIRS = {
  claude: [".claude", "skills"],
  pi: [".pi", "agent", "skills"],
  codex: [".codex", "skills"],
  opencode: [".config", "opencode", "skills"],
  other: [".agents", "skills"],
};

function targets(opts) {
  return SKILLS.map((skill) => ({
    ...skill,
    link: path.join(os.homedir(), ...SKILL_DIRS[opts.target], skill.name),
  }));
}

function ours(link, src) {
  let st;
  try {
    st = fs.lstatSync(link);
  } catch {
    return false;
  }
  if (!st.isSymbolicLink()) return false;
  try {
    return fs.realpathSync(link) === fs.realpathSync(src);
  } catch {
    // Dangling or unreadable target: realpath throws, but the raw link text
    // still tells us whether this package created it.
    try {
      return path.resolve(path.dirname(link), fs.readlinkSync(link)) === src;
    } catch {
      return false;
    }
  }
}

// Base64 keeps the inline code free of shell metacharacters ($, backticks,
// quotes) on every OS: the hook command is a plain double-quoted string.
const CC_HOOK_CMD = `node -e "eval(Buffer.from('${Buffer.from(HOOK_INLINE).toString("base64")}','base64').toString())"`;

// Older installs wrote a file-path command; recognize those too so uninstall
// never leaves a hook pointing at a deleted script.
function isOurHookCommand(cmd) {
  const s = String(cmd);
  if (s === CC_HOOK_CMD) return true;
  if (s.includes("cc-session-start.cjs") || s.includes("openwiki-wiki-context")) return true;
  // Older installs embedded the notice as base64 without any literal marker;
  // recognize them by decoding, so upgrades refresh instead of duplicating.
  const m = s.match(/Buffer\.from\(['"]([A-Za-z0-9+/=]+)['"]/);
  if (m) {
    try {
      return Buffer.from(m[1], "base64").toString("utf8").includes("function wikiNotice");
    } catch {
      return false;
    }
  }
  return false;
}
const PI_EXT_MARKER = "// agent-is-openwiki: wiki context hook";
const PI_EXT_NAME = "openwiki-wiki-context.ts";

function ccSettingsPath() {
  return path.join(os.homedir(), ".claude", "settings.json");
}

function readJson(file) {
  let text;
  try {
    text = fs.readFileSync(file, "utf8");
  } catch (err) {
    if (err.code === "ENOENT") return {};
    // Unreadable is not empty: treating it as {} would let the next write
    // replace a file we never managed to read.
    throw new Error(`cannot read ${file}: ${err.message}`);
  }
  try {
    return JSON.parse(text);
  } catch {
    // Never treat an unparseable file as empty -- rewriting it from {} would
    // drop every setting (and any comments) the user had in it.
    throw new Error(`refusing to edit ${file}: it is not valid JSON; fix it by hand first`);
  }
}

function hookCount(list) {
  return list.reduce((n, e) => n + (e.hooks || []).length, 0);
}

function installCcHook() {
  const file = ccSettingsPath();
  const settings = readJson(file);
  settings.hooks = settings.hooks || {};
  const list = (settings.hooks.SessionStart = settings.hooks.SessionStart || []);
  const ours = list.filter((e) => (e.hooks || []).some((h) => isOurHookCommand(h.command)));
  if (
    ours.length === 1 &&
    ours[0].hooks.length === 1 &&
    ours[0].hooks[0].command === CC_HOOK_CMD
  ) {
    console.log(`hook already present: ${file}`);
    return;
  }
  const others = list.filter((e) => !ours.includes(e));
  settings.hooks.SessionStart = [...others, { hooks: [{ type: "command", command: CC_HOOK_CMD }] }];
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(settings, null, 2) + "\n");
  console.log(`hook ${ours.length ? "refreshed" : "installed"}: ${file} (SessionStart)`);
}

function uninstallCcHook() {
  const file = ccSettingsPath();
  if (!fs.existsSync(file)) return;
  const settings = readJson(file);
  const list = settings.hooks && settings.hooks.SessionStart;
  if (!Array.isArray(list)) return;
  const next = list
    .map((e) => ({ ...e, hooks: (e.hooks || []).filter((h) => !isOurHookCommand(h.command)) }))
    .filter((e) => (e.hooks || []).length > 0);
  // Compare hooks, not entries: one entry can hold our hook beside a foreign
  // one, and removing only ours keeps the entry count unchanged.
  if (hookCount(next) === hookCount(list)) {
    console.log(`hook not present: ${file}`);
    return;
  }
  settings.hooks.SessionStart = next;
  // Drop the shells we created, never anyone else's: leaving
  // {"SessionStart":[]} behind is residue, and the next install would have to
  // route around it. Foreign entries and settings keys stay untouched.
  if (next.length === 0) {
    delete settings.hooks.SessionStart;
    if (Object.keys(settings.hooks).length === 0) delete settings.hooks;
  }
  fs.writeFileSync(file, JSON.stringify(settings, null, 2) + "\n");
  console.log(`hook removed: ${file}`);
}

function piExtPath() {
  return path.join(os.homedir(), ".pi", "agent", "extensions", PI_EXT_NAME);
}

function installPiHook() {
  const file = piExtPath();
  const src = `${PI_EXT_MARKER} (generated by wiki install pi)
import fs from "node:fs";
import path from "node:path";
const wikiNotice = ${NOTICE_FN};

export default function (pi: any) {
  pi.on("before_agent_start", async (event: any) => {
    const notice = wikiNotice(process.cwd());
    if (notice) return { systemPrompt: event.systemPrompt + "\\n\\n" + notice };
  });
}
`;
  // Same ownership rule as the skill symlinks: never overwrite a file this
  // package did not write.
  if (fs.existsSync(file) && !fs.readFileSync(file, "utf8").startsWith(PI_EXT_MARKER)) {
    throw new Error(`${file} exists and is not this package's extension; remove it first`);
  }
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, src);
  console.log(`extension installed: ${file}`);
}

function uninstallPiHook() {
  const file = piExtPath();
  if (!fs.existsSync(file)) return;
  if (!fs.readFileSync(file, "utf8").startsWith(PI_EXT_MARKER)) {
    console.log(`skipped (not ours): ${file}`);
    return;
  }
  fs.rmSync(file);
  console.log(`extension removed: ${file}`);
}

// Codex discovers CC-shaped hooks.json files from its config hooks folder and
// its event names match Claude Code's (SessionStart included), so the same
// command hook and stdout contract are reused verbatim.
function codexHookPath() {
  return path.join(os.homedir(), ".codex", "hooks", "openwiki-wiki.json");
}

function installCodexHook() {
  const file = codexHookPath();
  const doc = readJson(file);
  doc.hooks = doc.hooks || {};
  const list = (doc.hooks.SessionStart = doc.hooks.SessionStart || []);
  const ours = list.filter((e) => (e.hooks || []).some((h) => isOurHookCommand(h.command)));
  if (
    ours.length === 1 &&
    ours[0].hooks.length === 1 &&
    ours[0].hooks[0].command === CC_HOOK_CMD
  ) {
    console.log(`hook already present: ${file}`);
    return;
  }
  const others = list.filter((e) => !ours.includes(e));
  doc.hooks.SessionStart = [...others, { hooks: [{ type: "command", command: CC_HOOK_CMD }] }];
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify(doc, null, 2) + "\n");
  console.log(`hook ${ours.length ? "refreshed" : "installed"}: ${file} (SessionStart)`);
}

function uninstallCodexHook() {
  const file = codexHookPath();
  if (!fs.existsSync(file)) return;
  const doc = readJson(file);
  const list = (doc.hooks && doc.hooks.SessionStart) || [];
  const next = list
    .map((e) => ({ ...e, hooks: (e.hooks || []).filter((h) => !isOurHookCommand(h.command)) }))
    .filter((e) => (e.hooks || []).length > 0);
  // Compare hooks, not entries: one entry can hold our hook beside a foreign
  // one, and removing only ours keeps the entry count unchanged.
  if (hookCount(next) === hookCount(list)) {
    console.log(`hook not present: ${file}`);
    return;
  }
  if (next.length === 0) {
    // Leave no {"SessionStart": []} shell behind; drop the key, then the
    // hooks map, then the file if this package created all of it.
    delete doc.hooks.SessionStart;
    if (Object.keys(doc.hooks).length === 0) delete doc.hooks;
    if (Object.keys(doc).length === 0) {
      fs.rmSync(file);
      console.log(`hook removed: ${file}`);
      return;
    }
  } else {
    doc.hooks.SessionStart = next;
  }
  fs.writeFileSync(file, JSON.stringify(doc, null, 2) + "\n");
  console.log(`hook removed: ${file}`);
}

// opencode v2 plugins register a session "context" hook that appends system
// parts to the outgoing model call; the plugin file is auto-discovered from
// ~/.config/opencode/plugins/.
const OC_PLUGIN_MARKER = "// agent-is-openwiki: wiki context plugin";
function ocPluginPath() {
  return path.join(os.homedir(), ".config", "opencode", "plugins", "openwiki-wiki-context.ts");
}

function installOpencodeHook() {
  const file = ocPluginPath();
  const src = `${OC_PLUGIN_MARKER} (generated by wiki install opencode)
import { Plugin } from "@opencode/plugin";
import fs from "node:fs";
import path from "node:path";
const wikiNotice = ${NOTICE_FN};

export default Plugin.define({
  id: "openwiki-wiki-context",
  async setup(ctx: any) {
    await ctx.session.hook("context", async (event: any) => {
      const notice = wikiNotice(process.cwd());
      if (notice) event.system.push({ type: "text", text: notice });
    });
  },
});
`;
  if (fs.existsSync(file) && !fs.readFileSync(file, "utf8").startsWith(OC_PLUGIN_MARKER)) {
    throw new Error(`${file} exists and is not this package's plugin; remove it first`);
  }
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, src);
  console.log(`plugin installed: ${file}`);
}

function uninstallOpencodeHook() {
  const file = ocPluginPath();
  if (!fs.existsSync(file)) return;
  if (!fs.readFileSync(file, "utf8").startsWith(OC_PLUGIN_MARKER)) {
    console.log(`skipped (not ours): ${file}`);
    return;
  }
  fs.rmSync(file);
  console.log(`plugin removed: ${file}`);
}

function install(opts) {
  const links = targets(opts);
  // Validate every target before creating any: a conflicting second skill must
  // not leave the first one linked and the hooks uninstalled.
  for (const { src, link } of links) {
    if (fs.lstatSync(link, { throwIfNoEntry: false }) && !ours(link, src)) {
      throw new Error(`${link} already exists and is not this package's symlink; remove it first`);
    }
  }
  for (const { src, link } of links) {
    fs.mkdirSync(path.dirname(link), { recursive: true });
    const type = process.platform === "win32" ? "junction" : "dir";
    // Link a temp name first, then rename over the destination: the host never
    // observes a window where the skill dir is missing.
    const tmp = `${link}.tmp-${process.pid}`;
    try {
      fs.symlinkSync(src, tmp, type);
      fs.renameSync(tmp, link);
    } catch (err) {
      fs.rmSync(tmp, { force: true });
      if (process.platform !== "win32") throw err;
      // Windows cannot rename over an existing junction; replace explicitly.
      fs.rmSync(link, { force: true });
      fs.symlinkSync(src, link, type);
    }
    console.log(`linked: ${link} -> ${src}`);
  }
  if (opts.target === "claude") installCcHook();
  if (opts.target === "pi") installPiHook();
  if (opts.target === "codex") installCodexHook();
  if (opts.target === "opencode") installOpencodeHook();
  console.log("Done. Reload your host so it discovers the skills.");
}

function uninstall(opts) {
  for (const { src, link } of targets(opts)) {
    if (!ours(link, src)) {
      console.log(`skipped (not ours): ${link}`);
      continue;
    }
    fs.rmSync(link);
    console.log(`removed: ${link}`);
  }
  if (opts.target === "claude") uninstallCcHook();
  if (opts.target === "pi") uninstallPiHook();
  if (opts.target === "codex") uninstallCodexHook();
  if (opts.target === "opencode") uninstallOpencodeHook();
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