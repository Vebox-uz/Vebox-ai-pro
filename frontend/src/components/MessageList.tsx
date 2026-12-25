import { useEffect, useMemo, useRef, useState } from "react";
import type { User } from "../lib/api";
import Markdown from "./Markdown";
import MessageActions from "./MessageActions";
import UserAvatar from "./UserAvatar";
import ArtifactPreview from "./ArtifactPreview";
import { extractArtifacts } from "../lib/artifacts";
import ToolIcon, { toolLabel } from "./ToolIcon";

export interface ToolCall {
  name: string;
  args: Record<string, any>;
  result?: string;
  status: "running" | "done";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
  tools?: ToolCall[];
  /** Server-side id (enables feedback + deletion persistence). */
  serverId?: string | null;
  feedback?: "up" | "down" | null;
  /** Deep-thinking telemetry. */
  thinkingSince?: number;
  thoughtSeconds?: number;
  /** Answer produced with think mode. */
  deepThought?: boolean;
  /** Error turn — rendered with a retry affordance. */
  error?: boolean;
  ts?: number;
}

interface Props {
  messages: ChatMessage[];
  user: User | null;
  busy: boolean;
  speakingId: string | null;
  onSuggest: (text: string) => void;
  onFeedback: (msg: ChatMessage, value: "up" | "down" | null) => void;
  onDelete: (msg: ChatMessage) => void;
  onRegenerate: () => void;
  onRetry: (msg: ChatMessage) => void;
  onSpeak: (msg: ChatMessage) => void;
  /** Open the side canvas panel for a message's artifacts. */
  onOpenCanvas: (msg: ChatMessage) => void;
}

const SUGGESTIONS: { label: string; text: string }[] = [
  { label: "Learn", text: "How does compound interest actually work? Show me with real numbers." },
  { label: "Write", text: "Draft a polite follow-up email after a job interview." },
  { label: "Plan", text: "Plan a balanced 3-day itinerary for Tashkent." },
  { label: "Code", text: "Explain the difference between async and threads with a simple example." },
];

function greeting(): string {
  const h = new Date().getHours();
  if (h < 5) return "Working late";
  if (h < 12) return "Good morning";
  if (h < 18) return "Good afternoon";
  return "Good evening";
}

function fmtTime(ts?: number): string {
  if (!ts) return "";
  try {
    return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

function AssistantAvatar() {
  return (
    <span className="msg-avatar assistant" aria-hidden="true">
      <img src="/logo.png" alt="" className="assistant-logo" />
    </span>
  );
}

function ThinkingRow({ deep }: { deep?: boolean }) {
  return (
    <div className="thinking-row" role="status">
      <span className="thinking-dots" aria-hidden="true">
        <i /> <i /> <i />
      </span>
      {deep ? "Thinking deeply — this may take a little longer…" : "Thinking…"}
    </div>
  );
}

export default function MessageList({
  messages,
  user,
  busy,
  speakingId,
  onSuggest,
  onFeedback,
  onDelete,
  onRegenerate,
  onRetry,
  onSpeak,
  onOpenCanvas,
}: Props) {
  // Per-message live preview visibility. Streaming HTML answers open
  // automatically — the user watches the canvas build in real time.
  const [previews, setPreviews] = useState<Record<string, boolean>>({});
  const autoOpened = useRef<Set<string>>(new Set());
  const endRef = useRef<HTMLDivElement>(null);
  const lastLenRef = useRef(0);

  useEffect(() => {
    // Auto-scroll on new content, but stay put while reading old messages.
    const grew = messages.length !== lastLenRef.current;
    lastLenRef.current = messages.length;
    if (grew) endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");

  // Auto-open the inline preview the moment a streaming answer starts
  // producing a real HTML page (once per message; user can close it).
  // NOTE: must stay above the early return — hooks order is sacred.
  useEffect(() => {
    for (const m of messages) {
      if (m.role !== "assistant" || !m.content) continue;
      if (autoOpened.current.has(m.id)) continue;
      const a = extractArtifacts(m.content);
      if (a.autoOpen && (m.streaming || m === lastAssistant)) {
        autoOpened.current.add(m.id);
        setPreviews((p) => ({ ...p, [m.id]: true }));
      }
    }
  }, [messages, lastAssistant]);

  if (messages.length === 0) {
    const firstName = user?.name?.split(/\s+/)[0];
    return (
      <div className="welcome">
        <div className="welcome-mark" aria-hidden="true">
          <img src="/logo.png" alt="" className="welcome-logo" />
        </div>
        <h1 className="welcome-title">
          {firstName ? `${greeting()}, ${firstName}` : "What can I help with?"}
        </h1>
        <p className="welcome-sub">
          Ask in any language — type, or hold the microphone and speak.
        </p>
        <div className="suggestions">
          {SUGGESTIONS.map((s) => (
            <button key={s.text} className="suggestion" onClick={() => onSuggest(s.text)}>
              <span className="suggestion-label">{s.label}</span>
              <span className="suggestion-text">{s.text}</span>
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="chat-inner">
      {messages.map((m) => {
        const isUser = m.role === "user";
        const isLastAssistant = m === lastAssistant;
        const waiting = m.streaming && !m.content;
        return (
          <div key={m.id} className={`msg ${m.role}${m.error ? " error" : ""}`}>
            {isUser ? (
              <UserAvatar user={user} size={30} className="msg-avatar user" />
            ) : (
              <AssistantAvatar />
            )}
            <div className="msg-body">
              <div className="msg-meta">
                <span className="msg-role">{isUser ? user?.name || "You" : "VeboxAI"}</span>
                {m.ts ? <span className="msg-time">{fmtTime(m.ts)}</span> : null}
                {m.deepThought && m.thoughtSeconds != null && !m.streaming && (
                  <span className="thought-chip" title="This answer used deep thinking">
                    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                      <path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.4 1 2.3h6c0-.9.4-1.8 1-2.3A7 7 0 0 0 12 2Z" />
                    </svg>
                    Deep thought · {m.thoughtSeconds.toFixed(1)}s
                  </span>
                )}
              </div>

              {m.tools && m.tools.length > 0 && (
                <div className="msg-tools">
                  {m.tools.map((t, idx) => (
                    <div key={idx} className={`tool-call ${t.status}`}>
                      <div className="tool-header">
                        {t.status === "running" ? (
                          <span className="spinner" style={{ width: 12, height: 12 }} />
                        ) : (
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" className="tool-check" aria-hidden="true">
                            <path d="M20 6 9 17l-5-5" />
                          </svg>
                        )}
                        <span className="tool-name">
                          <ToolIcon name={t.name} />
                          {t.status === "running" ? `${toolLabel(t.name)}…` : toolLabel(t.name)}
                        </span>
                      </div>
                      {Object.keys(t.args).length > 0 && (
                        <code className="tool-args">{JSON.stringify(t.args)}</code>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {waiting ? (
                <ThinkingRow deep={m.deepThought} />
              ) : isUser ? (
                <div className="msg-content user-content">{m.content}</div>
              ) : (
                <AssistantContent
                  msg={m}
                  previewOpen={!!previews[m.id]}
                  onTogglePreview={() =>
                    setPreviews((p) => ({ ...p, [m.id]: !p[m.id] }))
                  }
                  onRunCode={() => setPreviews((p) => ({ ...p, [m.id]: true }))}
                  onOpenCanvas={() => onOpenCanvas(m)}
                />
              )}

              {m.error && !m.streaming && (
                <button className="retry-btn" onClick={() => onRetry(m)} disabled={busy}>
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                    <path d="M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5" />
                  </svg>
                  Try again
                </button>
              )}

              {!m.streaming && m.content && (
                <MessageActions
                  role={m.role}
                  content={m.content}
                  feedback={m.feedback}
                  canFeedback={!isUser && !!m.serverId}
                  canRegenerate={!isUser && isLastAssistant && !busy}
                  speaking={speakingId === m.id}
                  onFeedback={!isUser ? (v) => onFeedback(m, v) : undefined}
                  onRegenerate={!isUser && isLastAssistant ? onRegenerate : undefined}
                  onSpeak={!isUser ? () => onSpeak(m) : undefined}
                  onDelete={() => onDelete(m)}
                />
              )}
            </div>
          </div>
        );
      })}
      <div ref={endRef} />
    </div>
  );
}


/** Assistant answer body: markdown + inline live preview when code is runnable. */
function AssistantContent({
  msg,
  previewOpen,
  onTogglePreview,
  onRunCode,
  onOpenCanvas,
}: {
  msg: ChatMessage;
  previewOpen: boolean;
  onTogglePreview: () => void;
  onRunCode: () => void;
  onOpenCanvas: () => void;
}) {
  const artifacts = useMemo(() => extractArtifacts(msg.content), [msg.content]);

  return (
    <>
      <div className={`msg-content${msg.streaming ? " streaming" : ""}`}>
        <Markdown text={msg.content} onRunCode={onRunCode} />
      </div>
      {artifacts.previewable && (
        <div className="preview-zone">
          {!previewOpen ? (
            <button className="preview-open-btn" onClick={onTogglePreview}>
              <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                <path d="M6 4l14 8-14 8z" />
              </svg>
              {msg.streaming ? "Watch it run live" : "Live preview"}
            </button>
          ) : (
            <>
              <ArtifactPreview
                artifacts={artifacts}
                streaming={!!msg.streaming}
                onOpenCanvas={onOpenCanvas}
              />
              {!msg.streaming && (
                <button className="preview-hide-btn" onClick={onTogglePreview}>
                  Hide preview
                </button>
              )}
            </>
          )}
        </div>
      )}
    </>
  );
}
