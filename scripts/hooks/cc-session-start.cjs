"use strict";
// Claude Code SessionStart hook: inject a wiki notice when the cwd has one.
const { wikiNotice } = require("./wiki-context.cjs");

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (c) => (input += c));
process.stdin.on("end", () => {
  let cwd = process.cwd();
  try {
    const parsed = JSON.parse(input);
    if (parsed && typeof parsed.cwd === "string") cwd = parsed.cwd;
  } catch {
    // no stdin payload: fall back to process cwd
  }
  const notice = wikiNotice(cwd);
  if (!notice) return;
  process.stdout.write(
    JSON.stringify({
      hookSpecificOutput: { hookEventName: "SessionStart", additionalContext: notice },
    }) + "\n",
  );
});