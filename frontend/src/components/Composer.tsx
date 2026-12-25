import { useEffect, useRef, useState } from "react";

export interface ComposerProps {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  recording: boolean;
  thinkMode: boolean;
  onToggleThink: () => void;
  onMicDown: () => void;
  onMicUp: () => void;
  sttSupported: boolean;
  signedIn: boolean;
  onSignIn: () => void;
}

export default function Composer({
  value,
  onChange,
  onSend,
  onStop,
  busy,
  recording,
  thinkMode,
  onToggleThink,
  onMicDown,
  onMicUp,
  sttSupported,
  signedIn,
  onSignIn,
}: ComposerProps) {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [dragging, setDragging] = useState(false);

  // Auto-grow up to ~180px.
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [value]);

  const canSend = value.trim().length > 0 && !busy && signedIn;

  if (!signedIn) {
    return (
      <div className="composer-dock">
        <div className="composer signed-out">
          <span className="composer-signed-out-text">
            Sign in to chat, keep history and use your voice.
          </span>
          <button className="btn primary" onClick={onSignIn}>
            Sign in
          </button>
        </div>
        <div className="composer-hint">
          VeboxAI can make mistakes — double-check important information.
        </div>
      </div>
    );
  }

  return (
    <div className="composer-dock">
      <div className={`composer${dragging ? " dragging" : ""}${recording ? " recording" : ""}`}>
        <button
          className={`think-toggle${thinkMode ? " on" : ""}`}
          onClick={onToggleThink}
          disabled={busy}
          title={
            thinkMode
              ? "Deep thinking is ON — VeboxAI reasons longer before answering"
              : "Think deeper — slower, more deliberate answers"
          }
          aria-pressed={thinkMode}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.4 1 2.3h6c0-.9.4-1.8 1-2.3A7 7 0 0 0 12 2Z" />
            <path d="M9 18h6M10 22h4" />
          </svg>
          Think deeper
        </button>

        <textarea
          ref={textareaRef}
          rows={1}
          placeholder={recording ? "Listening — release to send…" : "Ask anything — or hold the mic and speak"}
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
          aria-label="Message VeboxAI"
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

        {busy ? (
          <button className="send-btn stop" onClick={onStop} aria-label="Stop generating" title="Stop generating (Esc)">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <rect x="4" y="4" width="16" height="16" rx="2" />
            </svg>
          </button>
        ) : (
          <button className="send-btn" onClick={onSend} disabled={!canSend} aria-label="Send message">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M5 12h14M13 6l6 6-6 6" />
            </svg>
          </button>
        )}
      </div>
      <div className="composer-hint">
        {busy
          ? "Generating — press Esc or ■ to stop."
          : "Enter to send · Shift+Enter for a new line · VeboxAI can make mistakes — double-check important information."}
      </div>
    </div>
  );
}
