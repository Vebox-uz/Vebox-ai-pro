import { useEffect, useMemo, useRef, useState } from "react";
import type { Artifacts } from "../lib/artifacts";
import { artifactSignature, composeDocument } from "../lib/artifacts";

/**
 * Live, sandboxed preview of an assistant answer's HTML/CSS/JS.
 *
 * - Re-renders while the answer is still streaming (debounced), so the user
 *   literally watches the canvas build itself in real time.
 * - sandbox="allow-scripts" WITHOUT allow-same-origin: user-visible code runs
 *   in an opaque origin — no access to app storage, cookies or the parent.
 */

export default function ArtifactPreview({
  artifacts,
  streaming = false,
  height = 300,
  onOpenCanvas,
}: {
  artifacts: Artifacts;
  streaming?: boolean;
  height?: number;
  onOpenCanvas?: () => void;
}) {
  const [doc, setDoc] = useState(() => composeDocument(artifacts));
  const [nonce, setNonce] = useState(0);
  const sigRef = useRef(artifactSignature(artifacts));

  // Real-time: refresh the frame as new code streams in (debounced so we
  // don't re-execute the page on every token).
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

  const srcDoc = useMemo(() => doc, [doc]);

  const openInTab = () => {
    const blob = new Blob([srcDoc], { type: "text/html" });
    const url = URL.createObjectURL(blob);
    window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 30_000);
  };

  const reload = () => {
    setDoc(composeDocument(artifacts));
    setNonce((n) => n + 1);
  };

  return (
    <div className="artifact-preview">
      <div className="artifact-bar">
        <span className={`artifact-badge${streaming ? " live" : ""}`}>
          {streaming ? (
            <>
              <span className="live-dot" aria-hidden="true" /> Live — building…
            </>
          ) : (
            "Live preview"
          )}
        </span>
        <span className="spacer" />
        <button className="artifact-btn" onClick={reload} title="Reload preview">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5" />
          </svg>
          Reload
        </button>
        <button className="artifact-btn" onClick={openInTab} title="Open in a new tab">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14 21 3" />
          </svg>
          Open
        </button>
        {onOpenCanvas && (
          <button className="artifact-btn primary" onClick={onOpenCanvas} title="Open in the canvas panel">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <rect x="3" y="3" width="18" height="18" rx="2" />
              <path d="M15 3v18" />
            </svg>
            Canvas
          </button>
        )}
      </div>
      <iframe
        key={nonce}
        className="artifact-frame"
        sandbox="allow-scripts allow-modals allow-forms allow-popups"
        srcDoc={srcDoc}
        style={{ height }}
        title="Live preview"
      />
    </div>
  );
}
