"use strict";
// Shared wiki detection for host hooks. Zero dependencies.
const fs = require("node:fs");
const path = require("node:path");

// Returns the notice string when the cwd holds an OpenWiki wiki, else null.
function wikiNotice(cwd) {
  const wiki = path.join(cwd, "openwiki");
  let entries;
  try {
    entries = fs.readdirSync(wiki);
  } catch {
    return null;
  }
  if (!entries.some((e) => e.endsWith(".md"))) return null;
  return (
    `OpenWiki wiki detected at ${wiki}. ` +
    "When a question touches architecture, dependencies, or unresolved design decisions, " +
    "consult it through the openwiki skill (search first, then read the relevant sections) " +
    "instead of re-deriving from source alone. When you establish durable decisions or " +
    "important facts, record them into the wiki following the skill's update flow. " +
    "Do not preload or enumerate the whole wiki."
  );
}

module.exports = { wikiNotice };