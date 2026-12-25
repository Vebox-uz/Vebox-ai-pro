import { useMemo } from "react";
import { marked } from "marked";
import DOMPurify from "dompurify";

/**
 * Safe markdown rendering for assistant answers — the baseline every real
 * chat product ships with. Supports headings, lists, tables, links, inline
 * code and fenced code blocks (with a language label and a copy button).
 *
 * HTML/CSS/JavaScript blocks additionally get a "Run" button that opens the
 * live preview for the message (delegated up via onRunCode).
 */

marked.setOptions({ gfm: true, breaks: true });

const RUNNABLE = new Set(["html", "htm", "xhtml", "css", "js", "javascript", "svg"]);

const renderer = new marked.Renderer();
// NOTE: regular functions (not arrows) — marked binds `this.parser` to them.
renderer.link = function ({ href, title, tokens }) {
  const text = this.parser.parseInline(tokens);
  const t = title ? ` title="${title}"` : "";
  return `<a href="${href}"${t} target="_blank" rel="noopener noreferrer">${text}</a>`;
};
renderer.code = ({ text, lang }) => {
  const language = (lang || "").split(/\s/)[0];
  const label = `<span class="code-lang">${language || "code"}</span>`;
  const escaped = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const runBtn = RUNNABLE.has(language.toLowerCase())
    ? `<button class="code-run" type="button" data-lang="${language.toLowerCase()}" aria-label="Run live preview">▶ Run</button>`
    : "";
  return (
    `<div class="code-block">${label}` +
    `<span class="code-actions">${runBtn}` +
    `<button class="code-copy" type="button" aria-label="Copy code">Copy</button></span>` +
    `<pre><code>${escaped}</code></pre></div>`
  );
};
marked.use({ renderer });

export function renderMarkdown(source: string): string {
  const html = marked.parse(source, { async: false }) as string;
  return DOMPurify.sanitize(html, {
    ADD_ATTR: ["target", "rel", "class", "aria-label", "type", "data-lang"],
    ADD_TAGS: ["button"],
  });
}

export default function Markdown({
  text,
  onRunCode,
}: {
  text: string;
  onRunCode?: (lang: string) => void;
}) {
  const html = useMemo(() => renderMarkdown(text), [text]);

  return (
    <div
      className="md"
      onClick={(e) => {
        const target = e.target as HTMLElement;
        // Delegated copy handler for fenced code blocks.
        const copyBtn = target.closest(".code-copy");
        if (copyBtn) {
          const code = copyBtn.closest(".code-block")?.querySelector("code")?.textContent ?? "";
          void navigator.clipboard.writeText(code).then(() => {
            copyBtn.textContent = "Copied";
            setTimeout(() => {
              copyBtn.textContent = "Copy";
            }, 1400);
          });
          return;
        }
        // Delegated run handler — opens the live preview / canvas.
        const runBtn = target.closest(".code-run") as HTMLElement | null;
        if (runBtn && onRunCode) {
          onRunCode(runBtn.dataset.lang || "html");
        }
      }}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
