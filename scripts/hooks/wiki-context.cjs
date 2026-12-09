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
    `OpenWiki wiki at ${wiki}. Load the openwiki skill first, then start from ` +
    `${wiki}/quickstart.md and follow its links. Consult the wiki for architecture ` +
    "and dependency questions instead of re-deriving from source; record durable " +
    "decisions through the skill's update flow. Do not preload the whole wiki."
  );
}

module.exports = { wikiNotice };