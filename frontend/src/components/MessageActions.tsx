import { useState } from "react";

/**
 * Per-message action bar — the standard chat-studio affordances:
 * copy, read aloud, like/dislike, regenerate (last answer) and delete.
 * SVG icons only — no emoji noise.
 */

export interface MessageActionsProps {
  role: "user" | "assistant";
  content: string;
  feedback?: "up" | "down" | null;
  canRegenerate?: boolean;
  canFeedback?: boolean;
  onFeedback?: (value: "up" | "down" | null) => void;
  onRegenerate?: () => void;
  onDelete?: () => void;
  onSpeak?: () => void;
  speaking?: boolean;
}

const icon = (path: React.ReactNode, size = 15) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {path}
  </svg>
);

export default function MessageActions({
  role,
  content,
  feedback,
  canRegenerate,
  canFeedback,
  onFeedback,
  onRegenerate,
  onDelete,
  onSpeak,
  speaking,
}: MessageActionsProps) {
  const [copied, setCopied] = useState(false);

  const copy = () => {
    void navigator.clipboard.writeText(content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    });
  };

  return (
    <div className="msg-actions" role="group" aria-label="Message actions">
      <button className="msg-action" onClick={copy} title="Copy" aria-label="Copy message">
        {copied
          ? icon(<path d="M20 6 9 17l-5-5" />)
          : icon(
              <>
                <rect x="9" y="9" width="12" height="12" rx="2" />
                <path d="M5 15V5a2 2 0 0 1 2-2h10" />
              </>,
            )}
        {copied && <span className="msg-action-label">Copied</span>}
      </button>

      {role === "assistant" && onSpeak && (
        <button
          className={`msg-action${speaking ? " active" : ""}`}
          onClick={onSpeak}
          title={speaking ? "Stop reading" : "Read aloud"}
          aria-label="Read aloud"
        >
          {icon(
            <>
              <path d="M11 5 6 9H2v6h4l5 4z" />
              {speaking ? <path d="m22 9-6 6m0-6 6 6" /> : <path d="M15.5 8.5a5 5 0 0 1 0 7" />}
            </>,
          )}
        </button>
      )}

      {role === "assistant" && canFeedback && onFeedback && (
        <>
          <button
            className={`msg-action${feedback === "up" ? " active" : ""}`}
            onClick={() => onFeedback(feedback === "up" ? null : "up")}
            title="Good answer"
            aria-label="Good answer"
            aria-pressed={feedback === "up"}
          >
            {icon(
              <>
                <path d="M7 10v12" />
                <path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z" />
              </>,
            )}
          </button>
          <button
            className={`msg-action${feedback === "down" ? " active" : ""}`}
            onClick={() => onFeedback(feedback === "down" ? null : "down")}
            title="Bad answer"
            aria-label="Bad answer"
            aria-pressed={feedback === "down"}
          >
            {icon(
              <>
                <path d="M17 14V2" />
                <path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z" />
              </>,
            )}
          </button>
        </>
      )}

      {role === "assistant" && canRegenerate && onRegenerate && (
        <button className="msg-action" onClick={onRegenerate} title="Regenerate answer" aria-label="Regenerate answer">
          {icon(
            <>
              <path d="M3 12a9 9 0 0 1 15-6.7L21 8" />
              <path d="M21 3v5h-5" />
              <path d="M21 12a9 9 0 0 1-15 6.7L3 16" />
              <path d="M3 21v-5h5" />
            </>,
          )}
        </button>
      )}

      {onDelete && (
        <button className="msg-action danger" onClick={onDelete} title="Delete message" aria-label="Delete message">
          {icon(
            <>
              <path d="M3 6h18" />
              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
              <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
            </>,
          )}
        </button>
      )}
    </div>
  );
}
