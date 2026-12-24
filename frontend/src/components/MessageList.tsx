import { useEffect, useRef } from "react";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
}

const SUGGESTIONS = [
  "What's happening in tech news today?",
  "Explain quantum computing like I'm five",
  "Convert 25 miles to kilometers and tell me the weather rule of thumb",
  "Help me draft a friendly birthday message",
];

export default function MessageList({
  messages,
  onSuggest,
}: {
  messages: ChatMessage[];
  onSuggest: (text: string) => void;
}) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  if (messages.length === 0) {
    return (
      <div className="welcome">
        <div className="orb-wrap">
          <div className="orb idle" aria-hidden="true" />
        </div>
        <h1>Talk to VeboxAI</h1>
        <p>
          Voice-first answers in any language — press the microphone, speak naturally, and
          keep the full transcript here.
        </p>
        <div className="suggestions">
          {SUGGESTIONS.map((s) => (
            <button key={s} className="suggestion" onClick={() => onSuggest(s)}>
              {s}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="chat-inner">
      {messages.map((m) => (
        <div key={m.id} className={`msg ${m.role}`}>
          <div className={`msg-avatar ${m.role}`}>
            {m.role === "assistant" ? "V" : "You".slice(0, 1)}
          </div>
          <div className="msg-body">
            <div className="msg-role">{m.role === "assistant" ? "VeboxAI" : "You"}</div>
            <div className={`msg-content${m.streaming ? " cursor-blink" : ""}`}>{m.content}</div>
          </div>
        </div>
      ))}
      <div ref={endRef} />
    </div>
  );
}
