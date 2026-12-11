#!/usr/bin/env node
/**
 * Standalone preview CLI: serve any markdown note directory (the current
 * directory by default) in the browser with live reload. No agent, no
 * database, no config home.
 */
import path from "node:path";
import { runVisualizeServer } from "./server.js";

const USAGE = `wiki view [wiki-dir] [options]

Options:
  --port <n>   Preferred port (default 4321, increments when busy)
  --no-open    Do not launch the default browser
  -h, --help   Show this help
`;

function fail(message: string): never {
  console.error(message);
  process.exit(1);
}

async function main(): Promise<void> {
  const argv = process.argv.slice(2);
  let wikiDir = ".";
  let port = 4321;
  let open = true;
  let sawPositional = false;

  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index]!;
    if (arg === "-h" || arg === "--help") {
      console.log(USAGE);
      return;
    }
    if (arg === "--no-open") {
      open = false;
      continue;
    }
    if (arg === "--port") {
      const value = argv[index + 1];
      if (!value || value.startsWith("-")) fail("--port requires a value.");
      port = Number(value);
      index += 1;
      continue;
    }
    if (arg.startsWith("--port=")) {
      port = Number(arg.slice("--port=".length));
      continue;
    }
    if (arg.startsWith("-")) fail(`Unknown option: ${arg}`);
    if (sawPositional) fail(`Unexpected extra argument: ${arg}`);
    wikiDir = arg;
    sawPositional = true;
  }

  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    fail(`Invalid port: ${port}`);
  }
  await runVisualizeServer({ wikiRoot: path.resolve(wikiDir), port, open });
}

main().catch((error: unknown) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});