/**
 * Artifact extraction — turn assistant answers into live, runnable previews.
 *
 * The model answers with fenced code blocks. We pull out every HTML / CSS /
 * JavaScript block, compose them into one runnable document and render it in
 * a sandboxed iframe — live, while the answer is still streaming ("canvas in
 * real time"), and expanded in the side canvas panel.
 *
 * Fully client-side: it works identically behind the Cloudflare Worker and in
 * dev — no server round-trip needed.
 */

export interface Artifacts {
  html: string | null;
  css: string[];
  js: string[];
  /** True when there is anything worth rendering live. */
  previewable: boolean;
  /** True when a full HTML document (or an html block) is present. */
  autoOpen: boolean;
}

const FENCE_RE = /```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g;

const HTML_LANGS = new Set(["html", "htm", "xhtml", "svg", "xml"]);
const CSS_LANGS = new Set(["css", "scss", "less"]);
const JS_LANGS = new Set(["js", "javascript", "jsx", "mjs", "ts", "typescript"]);

export function extractArtifacts(markdown: string): Artifacts {
  let html: string | null = null;
  const css: string[] = [];
  const js: string[] = [];

  let match: RegExpExecArray | null;
  FENCE_RE.lastIndex = 0;
  while ((match = FENCE_RE.exec(markdown)) !== null) {
    const lang = (match[1] || "").toLowerCase();
    const body = match[2];
    if (HTML_LANGS.has(lang)) {
      // Prefer the biggest html block (models sometimes show fragments first).
      if (!html || body.length > html.length) html = body;
    } else if (CSS_LANGS.has(lang)) {
      css.push(body);
    } else if (JS_LANGS.has(lang)) {
      js.push(body);
    }
  }

  const lower = (html || "").toLowerCase();
  const isFullDoc = lower.includes("<html") || lower.includes("<!doctype");
  return {
    html,
    css,
    js,
    previewable: html !== null || css.length > 0 || js.length > 0,
    // Auto-open only when there is a real page to show — never for a lone
    // snippet of js in the middle of an explanation.
    autoOpen: html !== null && (isFullDoc || html.trim().length > 40),
  };
}

/** Compose extracted blocks into one self-contained, runnable HTML document. */
export function composeDocument(a: Artifacts): string {
  const cssText = a.css.join("\n\n");
  const jsText = a.js.join("\n;\n");

  if (a.html) {
    const doc = a.html;
    // Inject separate css/js blocks into the provided document.
    if (doc.toLowerCase().includes("</head>")) {
      return doc
        .replace(/<\/head>/i, `<style>\n${cssText}\n</style>\n</head>`)
        .replace(/<\/body>/i, `<script>\n${jsText}\n</script>\n</body>`);
    }
    if (doc.toLowerCase().includes("<html")) {
      // Document without head/body tags — append everything.
      return `${doc}\n<style>\n${cssText}\n</style>\n<script>\n${jsText}\n</script>`;
    }
    // HTML fragment — wrap it in a proper page.
    return wrapFragment(a.html, cssText, jsText);
  }
  // Only css/js blocks — build a page around a demo root.
  return wrapFragment(`<div id="app"></div>`, cssText, jsText);
}

function wrapFragment(inner: string, css: string, js: string): string {
  return `<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { color-scheme: light dark; }
  body {
    font-family: system-ui, -apple-system, sans-serif;
    margin: 0;
    padding: 16px;
  }
${css}
</style>
</head>
<body>
${inner}
<script>
try {
${js}
} catch (err) {
  const pre = document.createElement('pre');
  pre.style.cssText = 'color:#c00;white-space:pre-wrap;font-size:12px';
  pre.textContent = 'Script error: ' + err.message;
  document.body.appendChild(pre);
}
</script>
</body>
</html>`;
}

/** Stable key so previews only reload when the artifact actually changed. */
export function artifactSignature(a: Artifacts): string {
  return `${a.html?.length ?? 0}:${a.css.map((c) => c.length).join(",")}:${a.js.map((j) => j.length).join(",")}`;
}
