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
    `OpenWiki wiki 位于 ${wiki}。回答本仓库相关问题时，先读 ` +
    `${wiki}/quickstart.md 并顺着它的链接往下看，架构与依赖类问题以它为准，` +
    "不要从源码重新推导，也不要预加载整个 wiki。只有用户明确要求生成、刷新或记录 wiki，" +
    `或明确要求改某一页时，才加载 openwiki 技能并修改 ${wiki} 下的文件；没有明确要求就不要动它们。` +
    `手写的术语表在 ${wiki}/glossary.md，决策记录在 ${wiki}/decisions/，` +
    "两处都由 openwiki-terms 技能维护，改它们只走那个技能。"
  );
}

module.exports = { wikiNotice };