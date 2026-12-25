import { useEffect, useMemo, useRef, useState } from "react";
import type { Artifacts } from "../lib/artifacts";
import { artifactSignature, composeDocument } from "../lib/artifacts";

/**
 * Canvas side panel — the "real chat studio" canvas: a large live preview of
 * the answer's HTML/CSS/JS with the source in tabs beside it. Stays live while
 * the answer is streaming; fully client-side, so it works behind the Worker.
 */

type Tab = "preview" | "html" | "css" | "js";

export default function CanvasPanel({
  artifacts,
  streaming,
  onClose,
}: {
  artifacts: Artifacts;
  streaming: boolean;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<Tab>("preview");
  const [doc, setDoc] = useState(() => composeDocument(artifacts));
  const [nonce, setNonce] = useState(0);
  const sigRef = useRef(artifactSignature(artifacts));
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const sig = artifactSignature(artifacts);
    if (sig === sigRef.current) return;
    sigRef.current = sig;
    const t = setTimeout(
      () => {
        setDoc(composeDocument(artifacts));
        setNonce((n) => n + 1);
      },
      streaming ? 700 : 150,
    );
    return () => clearTimeout(t);
  }, [artifacts, streaming]);

  // Esc closes the panel (after the stop-generating handler had its chance).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const sources = useMemo(
    () => ({
      html: artifacts.html ?? "",
      css: artifacts.css.join("\n\n/* ---- */\n\n"),
      js: artifacts.js.join("\n\n// ----\n"),
    }),
    [artifacts],
  );

  const tabs: { id: Tab; label: string; enabled: boolean }[] = [
    { id: "preview", label: "Preview", enabled: true },
    { id: "html", label: "HTML", enabled: !!artifacts.html },
    { id: "css", label: "CSS", enabled: artifacts.css.length > 0 },
    { id: "js", label: "JS", enabled: artifacts.js.length > 0 },
  ];

  const copySource = () => {
    const text =
      tab === "html" ? sources.html : tab === "css" ? sources.css : tab === "js" ? sources.js : composeDocument(artifacts);
    void navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    });
  };

  const openInTab = () => {
    const blob = new Blob([doc], { type: "text/html" });
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 30_000);
  };

  return (
    <aside className="canvas-panel" aria-label="Canvas">
      <header className="canvas-head">
        <span className={`artifact-badge${streaming ? " live" : ""}`}>
          {streaming ? (
            <>
              <span className="live-dot" aria-hidden="true" /> Live — building…
            </>
          ) : (
            "Canvas"
          )}
        </span>
        <nav className="canvas-tabs" role="tablist">
          {tabs
            .filter((t) => t.enabled)
            .map((t) => (
              <button
                key={t.id}
                role="tab"
                aria-selected={tab === t.id}
                className={`canvas-tab${tab === t.id ? " active" : ""}`}
                onClick={() => setTab(t.id)}
              >
                {t.label}
              </button>
            ))}
        </nav>
        <span className="spacer" />
        <button className="artifact-btn" onClick={copySource}>
          {copied ? "Copied" : "Copy"}
        </button>
        <button className="artifact-btn" onClick={openInTab} title="Open in a new tab">
          Open
        </button>
        <button className="icon-btn" onClick={onClose} aria-label="Close canvas">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M18 6 6 18M6 6l12 12" />
          </svg>
        </button>
      </header>

      {tab === "preview" ? (
        <iframe
          key={nonce}
          className="canvas-frame"
          sandbox="allow-scripts allow-modals allow-forms allow-popups"
          srcDoc={doc}
          title="Canvas preview"
        />
      ) : (
        <pre className="canvas-source">
          <code>{sources[tab]}</code>
        </pre>
      )}
    </aside>
  );
}
