import { useEffect, useRef, useState } from "react";

export interface ComposerProps {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  busy: boolean;
  recording: boolean;
  onMicDown: () => void;
  onMicUp: () => void;
  sttSupported: boolean;
  hint?: string;
}

export default function Composer({
  value,
  onChange,
  onSend,
  busy,
  recording,
  onMicDown,
  onMicUp,
  sttSupported,
  hint,
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [dragging, setDragging] = useState(false);

  // Auto-grow up to ~160px.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value]);

  const canSend = value.trim().length > 0 && !busy;

  return (
    <div className="composer-dock">
      <div className={`composer${dragging ? " dragging" : ""}`}>
        <textarea
          ref={textareaRef}
          rows={1}
          placeholder={recording ? "Listening…" : "Message VeboxAI — or hold the mic and speak"}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (canSend) onSend();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const file = e.dataTransfer.files?.[0];
            if (file && file.type.startsWith("audio/")) {
              window.dispatchEvent(new CustomEvent("vebox-audio-drop", { detail: file }));
            }
          }}
        />

        {sttSupported && (
          <button
            className={`icon-btn mic-btn${recording ? " recording" : ""}`}
            title={recording ? "Release to send" : "Hold to talk"}
            aria-label="Hold to talk"
            onPointerDown={(e) => {
              e.preventDefault();
              onMicDown();
            }}
            onPointerUp={onMicUp}
            onPointerLeave={() => {
              if (recording) onMicUp();
            }}
            onPointerCancel={onMicUp}
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z" />
              <path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4m-4 0h8" />
            </svg>
          </button>
        )}

        <button className="send-btn" onClick={onSend} disabled={!canSend} aria-label="Send message">
          {busy ? (
            <span className="spinner" style={{ borderTopColor: "#fff", width: 14, height: 14 }} />
          ) : (
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M5 12h14M13 6l6 6-6 6" />
            </svg>
          )}
        </button>
      </div>
      <div className="composer-hint">
        {hint ??
          "VeboxAI can make mistakes — important information deserves a second look."}
      </div>
    </div>
  );
}
