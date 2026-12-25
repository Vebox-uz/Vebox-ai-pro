import { useMemo } from "react";
import { marked } from "marked";
import DOMPurify from "dompurify";

/**
 * Safe markdown rendering for assistant answers — the baseline every real
 * chat product ships with. Supports headings, lists, tables, links, inline
 * code and fenced code blocks (with a language label and a copy button).
 */

marked.setOptions({ gfm: true, breaks: true });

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
  return (
    `<div class="code-block">${label}` +
    `<button class="code-copy" type="button" aria-label="Copy code">Copy</button>` +
    `<pre><code>${escaped}</code></pre></div>`
  );
};
marked.use({ renderer });

export function renderMarkdown(source: string): string {
  const html = marked.parse(source, { async: false }) as string;
  return DOMPurify.sanitize(html, {
    ADD_ATTR: ["target", "rel", "class", "aria-label", "type"],
    ADD_TAGS: ["button"],
  });
}

export default function Markdown({ text }: { text: string }) {
  const html = useMemo(() => renderMarkdown(text), [text]);

  return (
    <div
      className="md"
      onClick={(e) => {
        // Delegated copy handler for fenced code blocks.
        const btn = (e.target as HTMLElement).closest(".code-copy");
        if (!btn) return;
        const code = btn.parentElement?.querySelector("code")?.textContent ?? "";
        void navigator.clipboard.writeText(code).then(() => {
          btn.textContent = "Copied";
          setTimeout(() => {
            btn.textContent = "Copy";
          }, 1400);
        });
      }}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
