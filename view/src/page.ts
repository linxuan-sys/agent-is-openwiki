/**
 * The single-page preview app. Scalar wiki fields (title, type, tags) are
 * HTML-escaped client-side before innerHTML; Markdown bodies are additionally
 * protected by CSP and DOMPurify. Browser libraries load from cdn.jsdelivr.net
 * at pinned exact versions with SRI hashes.
 */
const CDN = "https://cdn.jsdelivr.net";
const GOOGLE_FONTS_STYLESHEET_ORIGIN = "https://fonts.googleapis.com";
const GOOGLE_FONTS_FILE_ORIGIN = "https://fonts.gstatic.com";
export const CSP = [
  "default-src 'none'",
  `script-src 'self' ${CDN}`,
  `style-src 'self' 'unsafe-inline' ${GOOGLE_FONTS_STYLESHEET_ORIGIN}`,
  "img-src 'self' data:",
  `font-src 'self' ${GOOGLE_FONTS_FILE_ORIGIN}`,
  "connect-src 'self'",
  "base-uri 'none'",
  "form-action 'none'",
].join("; ");

function renderPage(): string {
  return /* html */ `<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>openwiki-view</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
<script
  src="https://cdn.jsdelivr.net/npm/force-graph@1.49.5/dist/force-graph.min.js"
  integrity="sha384-Q7cpDGRIjLb0dIzHOl/cCcP5MM6ixkekYU/M/Y4shUqh7h2IgtwAY7coox/PB0/S"
  crossorigin="anonymous"
></script>
<script
  src="https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js"
  integrity="sha384-/TQbtLCAerC3jgaim+N78RZSDYV7ryeoBCVqTuzRrFec2akfBkHS7ACQ3PQhvMVi"
  crossorigin="anonymous"
></script>
<script
  src="https://cdn.jsdelivr.net/npm/dompurify@3.4.12/dist/purify.min.js"
  integrity="sha384-piCcpDdJ7qVeK4Tv8Z6Hpcr3ZBIgP16TxQTPVfsLFdZ5uDgwc3Y8Ho7oUnqf12qu"
  crossorigin="anonymous"
></script>
<script
  src="https://cdn.jsdelivr.net/npm/mermaid@11.16.0/dist/mermaid.min.js"
  integrity="sha384-T/0lMUdJpd2S1ZHtRiofG3htU3xPCrFVeAQ1UUE2TJwlEJSV5NUwn30kP28n238E"
  crossorigin="anonymous"
></script>
<link rel="stylesheet" href="/styles.css" />
</head>
<body>
<div class="topbar">
  <div class="brand">
    <div class="title">openwiki-view<small id="wiki-name">wiki preview</small></div>
  </div>
  <div class="spacer"></div>
  <div class="live-pill" id="live"><span class="live-dot"></span><span id="live-text">Live</span></div>
  <div class="icon-btn" id="toggle-graph" title="Hide graph">⛶</div>
  <div class="icon-btn" id="theme" title="Toggle theme">◐</div>
</div>
<div class="main" id="main">
  <nav class="sidebar" id="sidebar"></nav>
  <div id="graph">
    <!-- The hint + legend overlay lives INSIDE the graph panel on purpose:
         #graph is position:relative, so the stack is capped to the graph's own
         box and can never cover the page index or the reader, no matter how
         many types the legend wraps to. -->
    <div class="graph-overlay" id="graph-overlay">
      <div class="graph-hint" id="hint"><b>Drag</b> to pan · <b>Scroll</b> to zoom · <b>Click</b> a node to read</div>
      <div class="legend" id="legend"></div>
    </div>
  </div>
  <div class="splitter" id="splitter" title="Drag to resize"></div>
  <div class="detail" id="detail">
    <div class="empty">
      <div>Select a page to read it, or explore the graph.</div>
    </div>
  </div>
</div>
<div class="toast" id="toast">Wiki updated</div>
<script type="module" src="/client.js"></script>
</body>
</html>`;
}

/** The live-server page, loaded from fixed absolute routes. */
export const PAGE = renderPage();