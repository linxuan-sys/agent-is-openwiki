import {
  createServer,
  type IncomingMessage,
  type Server,
  type ServerResponse,
} from "node:http";
import { watch } from "node:fs";
import { readFile, realpath, stat } from "node:fs/promises";
import path from "node:path";
import { execFile } from "node:child_process";
import { buildGraph, type WikiGraph } from "./graph.js";
import { CSP, PAGE } from "./page.js";

const HOST = "127.0.0.1"; // loopback only (never expose the wiki on the network)
const PORT_ATTEMPTS = 20; // ports to try before giving up when the preferred one is busy
const WATCH_DEBOUNCE_MS = 150; // collapse a burst of file-change events into one rebuild

// The client JS is an external module (/client.js), so scripts need only 'self' plus the
// jsdelivr CDN origin for the four browser libraries (whose integrity is pinned by the SRI
// hashes on the <script> tags in page.ts) - no 'unsafe-inline' for scripts. The stylesheet is
// a same-origin asset (/styles.css), which 'self' covers; style-src still keeps 'unsafe-inline'
// because client.ts writes inline style= attributes for legend swatches and sidebar dots.

/** Read the browser assets that ship beside this module in dist. */
async function loadAssets(): Promise<{
  clientJs: string;
  clientLibJs: string;
  stylesCss: string;
}> {
  const [clientJs, clientLibJs, stylesCss] = await Promise.all([
    readFile(new URL("./client.js", import.meta.url), "utf8"),
    readFile(new URL("./client-lib.js", import.meta.url), "utf8"),
    readFile(new URL("./styles.css", import.meta.url), "utf8"),
  ]);
  return { clientJs, clientLibJs, stylesCss };
}

/**
 * Inputs for a single visualizer server run. Every field is required: the CLI parser
 * fills the defaults, so the server itself never has to guess.
 */
interface VisualizeServerOptions {
  /**
   * Resolved absolute path to the wiki directory to serve.
   */
  wikiRoot: string;

  /**
   * Preferred TCP port; the server increments from here when it is already in use.
   */
  port: number;

  /**
   * Whether to open the default browser once the server is listening.
   */
  open: boolean;
}

/**
 * Start the visualizer server. Resolves when the server is stopped (SIGINT);
 * exits the process on an unrecoverable listen error.
 */
export async function runVisualizeServer(
  options: VisualizeServerOptions,
): Promise<void> {
  const { wikiRoot } = options;
  await assertWikiDir(wikiRoot);

  let graph: WikiGraph = {
    root: "",
    generatedAt: "",
    types: [],
    nodes: [],
    edges: [],
  };
  const sseClients = new Set<ServerResponse>();

  // The compiled client modules and the stylesheet sit beside this file in dist/visualize/.
  // They are static, server-owned build artifacts (no user input, never evaluated), read once
  // at startup and served verbatim at fixed routes.
  const { clientJs, clientLibJs, stylesCss } = await loadAssets();

  const broadcastReload = (): void => {
    for (const res of sseClients) res.write("event: reload\ndata: 1\n\n");
  };
  const rebuild = async (reason: string): Promise<void> => {
    try {
      graph = await buildGraph(wikiRoot);
      process.stdout.write(
        `  ↻ ${reason}: ${graph.nodes.length} pages, ${graph.edges.length} links\n`,
      );
      broadcastReload();
    } catch (error) {
      process.stderr.write(`  ! rebuild failed: ${(error as Error).message}\n`);
    }
  };

  const handler = createRequestHandler({
    // The graph is rebuilt (reassigned) on every file change, so read it live
    // per request rather than capturing a stale snapshot.
    getGraph: () => graph,
    wikiRoot,
    clientJs,
    clientLibJs,
    stylesCss,
    sseClients,
  });
  // The handler is async: an uncaught rejection would otherwise take down the
  // process. Answer 500 (or just close the stream) instead.
  const server = createServer((req, res) => {
    handler(req, res).catch((error: unknown) => {
      process.stderr.write(`  ! request failed: ${(error as Error).message}\n`);
      if (!res.headersSent) {
        res.writeHead(500, { "content-type": "text/plain" });
      }
      res.end("Internal error");
    });
  });

  return new Promise<void>((resolve) => {
    process.once("SIGINT", () => {
      process.stdout.write("\n  stopped.\n");
      // SSE responses never end on their own, so close them before closing the
      // server or Ctrl-C would hang waiting for those sockets.
      for (const client of sseClients) client.end();
      server.closeAllConnections?.();
      server.close(() => resolve());
    });
    listen(server, options.port, PORT_ATTEMPTS, (boundPort) => {
      const url = `http://${HOST}:${boundPort}`;
      void rebuild("initial scan").then(() => {
        startWatch(wikiRoot, rebuild);
        printBanner(wikiRoot, url);
        if (options.open) openBrowser(url);
      });
    });
  });
}

/**
 * Dependencies for the visualizer HTTP request handler. The handler is a pure
 * router over a fixed set of routes; everything it needs is passed in.
 */
interface RequestHandlerDeps {
  /**
   * Read the current wiki graph. A getter (not the graph itself) because the
   * server reassigns the graph on every rebuild, and each request must serve the
   * latest one.
   */
  getGraph: () => WikiGraph;

  /** Absolute vault root; the /vault/ asset route resolves inside it only. */
  wikiRoot: string;

  /**
   * Compiled browser client module, served verbatim at `/client.js`.
   */
  clientJs: string;

  /**
   * Compiled browser client library module, served verbatim at `/client-lib.js`.
   */
  clientLibJs: string;

  /**
   * Visualizer stylesheet, served verbatim at `/styles.css`.
   */
  stylesCss: string;

  /**
   * Live set of open Server-Sent-Events responses; the handler registers new
   * `/events` subscribers here and drops them when the connection closes.
   */
  sseClients: Set<ServerResponse>;
}

/**
 * Build the visualizer HTTP request handler. Routing is locked to a fixed set of
 * routes (`/`, `/index.html`, `/client.js`, `/client-lib.js`, `/styles.css`,
 * `/api/graph`, `/api/page`, `/vault/*`, `/events`); filesystem paths are derived
 * only inside wikiRoot with traversal guards, and `/` carries the strict
 * Content-Security-Policy. Any other path is a 404.
 */
function createRequestHandler(
  deps: RequestHandlerDeps,
): (req: IncomingMessage, res: ServerResponse) => Promise<void> {
  const { getGraph, wikiRoot, clientJs, clientLibJs, stylesCss, sseClients } = deps;
  // Resolve the wiki root once; /vault/ symlink checks compare real paths, and
  // the root itself may sit behind symlinked components.
  const realRoot = realpath(wikiRoot).catch(() => wikiRoot);

  return async (req: IncomingMessage, res: ServerResponse) => {
    const url = req.url ?? "/";
    if (url === "/" || url === "/index.html") {
      res.writeHead(200, {
        "content-type": "text/html; charset=utf-8",
        "content-security-policy": CSP,
      });
      res.end(PAGE);
      return;
    }
    if (url === "/client.js") {
      res.writeHead(200, { "content-type": "text/javascript; charset=utf-8" });
      res.end(clientJs);
      return;
    }
    if (url === "/client-lib.js") {
      res.writeHead(200, { "content-type": "text/javascript; charset=utf-8" });
      res.end(clientLibJs);
      return;
    }
    if (url === "/styles.css") {
      res.writeHead(200, { "content-type": "text/css; charset=utf-8" });
      res.end(stylesCss);
      return;
    }
    if (url === "/api/graph") {
      res.writeHead(200, {
        "content-type": "application/json; charset=utf-8",
      });
      res.end(JSON.stringify(getGraph()));
      return;
    }
    if (url === "/events") {
      res.writeHead(200, {
        "content-type": "text/event-stream",
        "cache-control": "no-cache",
        connection: "keep-alive",
      });
      res.write("retry: 2000\n\n");
      sseClients.add(res);
      req.on("close", () => sseClients.delete(res));
      return;
    }
    // Vault assets: images referenced by relative path from markdown pages.
    // Only image extensions inside wikiRoot are servable; traversal is rejected.
    if (url.startsWith("/vault/")) {
      let rel: string;
      try {
        rel = decodeURIComponent(url.slice("/vault".length));
      } catch {
        // Malformed percent-escape in the URL; it cannot name a vault file.
        res.writeHead(400, { "content-type": "text/plain" });
        res.end("Bad request");
        return;
      }
      const file = path.resolve(wikiRoot, `.${rel}`);
      const ext = path.extname(file).toLowerCase();
      const types: Record<string, string> = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".webp": "image/webp",
        ".avif": "image/avif",
        ".ico": "image/x-icon",
      };
      if (!file.startsWith(wikiRoot + path.sep) || !types[ext]) {
        res.writeHead(404, { "content-type": "text/plain" });
        res.end("Not found");
        return;
      }
      // stat/readFile follow symlinks, so check the resolved target against the
      // resolved root; a symlink pointing outside the wiki must not leak files.
      const root = await realRoot;
      const target = await realpath(file).catch(() => null);
      if (!target || !target.startsWith(root + path.sep)) {
        res.writeHead(404, { "content-type": "text/plain" });
        res.end("Not found");
        return;
      }
      const info = await stat(target).catch(() => null);
      if (!info?.isFile()) {
        res.writeHead(404, { "content-type": "text/plain" });
        res.end("Not found");
        return;
      }
      // The file can vanish or become unreadable between stat and read.
      const body = await readFile(target).catch(() => null);
      if (!body) {
        res.writeHead(404, { "content-type": "text/plain" });
        res.end("Not found");
        return;
      }
      res.writeHead(200, { "content-type": types[ext] });
      res.end(body);
      return;
    }
    // Only these fixed routes exist; no other filesystem path is derived from req.url.
    res.writeHead(404, { "content-type": "text/plain" });
    res.end("Not found");
  };
}

/**
 * Fail early with a friendly message when the wiki directory is missing.
 */
async function assertWikiDir(wikiRoot: string): Promise<void> {
  try {
    const info = await stat(wikiRoot);
    if (!info.isDirectory()) {
      throw new Error(`Not a directory: ${wikiRoot}`);
    }
  } catch {
    throw new Error(
      `Wiki directory not found: ${wikiRoot}. Pass a wiki directory path.`,
    );
  }
}

/**
 * Try the preferred port, incrementing on EADDRINUSE.
 *
 * `onReady` runs exactly once. A failed attempt's `listen` callback stays queued on
 * the same server object, so a retried port that finally binds replays it too — with
 * the failed port — which used to print a second banner and open the previous run's
 * URL (two tabs of the older wiki). `settled` collapses those callbacks into one and
 * reports the port the socket actually bound.
 */
function listen(
  server: Server,
  port: number,
  attemptsLeft: number,
  onReady: (port: number) => void,
): void {
  let settled = false;
  const ready = (boundPort: number): void => {
    if (settled) return;
    settled = true;
    onReady(boundPort);
  };
  const attempt = (nextPort: number, left: number): void => {
    const onError = (err: NodeJS.ErrnoException): void => {
      if (err.code === "EADDRINUSE" && left > 0) {
        attempt(nextPort + 1, left - 1);
      } else {
        process.stderr.write(`Failed to start server: ${err.message}\n`);
        process.exit(1);
      }
    };
    server.once("error", onError);
    server.listen(nextPort, HOST, () => {
      server.removeListener("error", onError);
      const bound = server.address();
      ready(typeof bound === "object" && bound !== null ? bound.port : nextPort);
    });
  };
  attempt(port, attemptsLeft);
}

/**
 * Debounced recursive watch of the wiki directory.
 */
function startWatch(
  wikiRoot: string,
  rebuild: (reason: string) => Promise<void>,
): void {
  let timer: NodeJS.Timeout | undefined;
  try {
    watch(wikiRoot, { recursive: true }, () => {
      clearTimeout(timer);
      timer = setTimeout(
        () => void rebuild("change detected"),
        WATCH_DEBOUNCE_MS,
      );
    });
  } catch {
    process.stdout.write("  (live watch unavailable on this platform)\n");
  }
}

/**
 * Open the default browser without a shell (URL is never interpolated).
 */
function openBrowser(url: string): void {
  const opener: [string, string[]] =
    process.platform === "darwin"
      ? ["open", [url]]
      : process.platform === "win32"
        ? ["cmd", ["/c", "start", "", url]]
        : ["xdg-open", [url]];
  execFile(opener[0], opener[1], () => {});
}

/**
 * Print the startup banner: where the wiki lives, the URL, and how to stop.
 */
function printBanner(wikiRoot: string, url: string): void {
  process.stdout.write(`\n  wiki view\n`);
  process.stdout.write(`  wiki:  ${wikiRoot}\n`);
  process.stdout.write(`  open:  \x1b[36m${url}\x1b[0m\n`);
  process.stdout.write(
    `  live:  editing pages under the wiki refreshes the browser\n\n`,
  );
  process.stdout.write(`  Ctrl-C to stop.\n\n`);
}
