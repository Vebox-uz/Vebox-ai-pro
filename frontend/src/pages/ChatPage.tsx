import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import Sidebar from "../components/Sidebar";
import MessageList, { type ChatMessage } from "../components/MessageList";
import Composer from "../components/Composer";
import Footer from "../components/Footer";
import { LogoLockup } from "../components/Logo";
import ThemeToggle from "../components/ThemeToggle";
import { useAuth } from "../lib/auth";
import {
  ApiError,
  deleteConversation,
  getMessages,
  listConversations,
  streamChat,
  transcribe,
  type Conversation,
} from "../lib/api";
import { VoiceSocket } from "../lib/ws";
import { initialTheme, toggleTheme } from "../lib/theme";
import VoiceOrb from "../components/VoiceOrb";

let seq = 0;
const nextId = () => `m${++seq}`;

export default function ChatPage() {
  const { user, signOut } = useAuth();
  const navigate = useNavigate();

  const [theme, setTheme] = useState(initialTheme());
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth > 760);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [orb, setOrb] = useState<"idle" | "listening" | "thinking" | "speaking">("idle");
  const [toasts, setToasts] = useState<{ id: number; text: string; error: boolean }[]>([]);

  const socketRef = useRef(new VoiceSocket());
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  // ------------------------------------------------------------------
  // Toasts
  // ------------------------------------------------------------------
  const toast = useCallback((text: string, error = false) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, error }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);

  // ------------------------------------------------------------------
  // Conversations
  // ------------------------------------------------------------------
  const refreshConversations = useCallback(async () => {
    if (!user) return;
    try {
      setConversations(await listConversations());
    } catch {
      /* soft fail — sidebar just stays empty */
    }
  }, [user]);

  useEffect(() => {
    void refreshConversations();
  }, [refreshConversations]);

  const selectConversation = useCallback(async (id: string) => {
    setActiveId(id);
    try {
      const rows = await getMessages(id);
      setMessages(
        rows.map((r) => ({
          id: nextId(),
          role: r.role as "user" | "assistant",
          content: r.content,
        })),
      );
    } catch {
      toast("Couldn't load that conversation.", true);
    }
  }, [toast]);

  const newChat = useCallback(() => {
    setActiveId(null);
    setMessages([]);
    setInput("");
  }, []);

  const removeConversation = useCallback(
    async (id: string) => {
      try {
        await deleteConversation(id);
        setConversations((cs) => cs.filter((c) => c.id !== id));
        if (id === activeId) newChat();
      } catch {
        toast("Couldn't delete that conversation.", true);
      }
    },
    [activeId, newChat, toast],
  );

  // ------------------------------------------------------------------
  // Theme
  // ------------------------------------------------------------------
  const handleToggleTheme = useCallback(() => {
    setTheme((t) => toggleTheme(t));
  }, []);

  // ------------------------------------------------------------------
  // Audio playback (TTS frames from the WS/SSE done payload)
  // ------------------------------------------------------------------
  const playAudioBase64 = useCallback((b64: string) => {
    try {
      const bytes = atob(b64);
      const arr = new Uint8Array(bytes.length);
      for (let i = 0; i < bytes.length; i++) arr[i] = bytes.charCodeAt(i);
      const blob = new Blob([arr], { type: "audio/mpeg" });
      const url = URL.createObjectURL(blob);
      audioRef.current?.pause();
      const audio = new Audio(url);
      audioRef.current = audio;
      setOrb("speaking");
      audio.onended = () => {
        URL.revokeObjectURL(url);
        setOrb("idle");
      };
      void audio.play().catch(() => setOrb("idle"));
    } catch {
      setOrb("idle");
    }
  }, []);

  // ------------------------------------------------------------------
  // Send (WS primary, SSE fallback — failover invisible to the user)
  // ------------------------------------------------------------------
  const send = useCallback(
    async (rawText?: string) => {
      const text = (rawText ?? input).trim();
      if (!text || busy) return;
      setInput("");
      setBusy(true);
      setOrb("thinking");

      const assistantId = nextId();
      setMessages((ms) => [
        ...ms,
        { id: nextId(), role: "user", content: text },
        { id: assistantId, role: "assistant", content: "", streaming: true },
      ]);

      let received = "";
      let convId = activeId;
      const appendDelta = (delta: string) => {
        received += delta;
        setMessages((ms) =>
          ms.map((m) => (m.id === assistantId ? { ...m, content: received } : m)),
        );
      };
      
      const onToolCall = (name: string, args: any) => {
        setMessages((ms) =>
          ms.map((m) => {
            if (m.id !== assistantId) return m;
            const tools = [...(m.tools || [])];
            tools.push({ name, args, status: "running" });
            return { ...m, tools };
          })
        );
      };

      const onToolResult = (name: string, result: string) => {
        setMessages((ms) =>
          ms.map((m) => {
            if (m.id !== assistantId || !m.tools) return m;
            const tools = [...m.tools];
            for (let i = tools.length - 1; i >= 0; i--) {
              if (tools[i].name === name && tools[i].status === "running") {
                tools[i] = { ...tools[i], status: "done", result };
                break;
              }
            }
            return { ...m, tools };
          })
        );
      };
      
      const finishDone = (payload: {
        conversation_id: string;
        full_text: string;
        audio_b64?: string;
      }) => {
        setMessages((ms) =>
          ms.map((m) =>
            m.id === assistantId
              ? { ...m, content: payload.full_text || received, streaming: false }
              : m,
          ),
        );
        if (payload.conversation_id && payload.conversation_id !== convId) {
          convId = payload.conversation_id;
          setActiveId(payload.conversation_id);
          void refreshConversations();
        } else {
          void refreshConversations();
        }
        if (payload.audio_b64) {
          playAudioBase64(payload.audio_b64);
        } else {
          setOrb("idle");
        }
        setBusy(false);
      };
      const fail = (message: string) => {
        setMessages((ms) =>
          ms.map((m) =>
            m.id === assistantId
              ? {
                  ...m,
                  content: received || message,
                  streaming: false,
                }
              : m,
          ),
        );
        if (!received) toast(message, true);
        setOrb("idle");
        setBusy(false);
      };

      const callbacks = {
        onStart: (id: string) => {
          if (id) {
            convId = id;
            setActiveId(id);
          }
        },
        onDelta: appendDelta,
        onToolCall,
        onToolResult,
        onDone: finishDone,
        onError: fail,
      };

      // 1) Realtime WebSocket (cheap on the edge: Upgrade = 1 request).
      try {
        await socketRef.current.chat(text, activeId, true, callbacks);
        return;
      } catch {
        /* fall through to SSE */
      }
      // 2) SSE fallback over the Worker-proxied POST.
      await streamChat(text, activeId, true, callbacks);
    },
    [activeId, busy, input, playAudioBase64, refreshConversations, toast],
  );

  // ------------------------------------------------------------------
  // Hold-to-talk STT
  // ------------------------------------------------------------------
  const startRecording = useCallback(async () => {
    if (busy || recording) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      toast("Microphone access isn't available in this browser.", true);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, {
          type: chunksRef.current[0]?.type || "audio/webm",
        });
        setRecording(false);
        setOrb("idle");
        if (blob.size < 800) return; // essentially silent tap
        try {
          const text = await transcribe(blob);
          if (text) await send(text);
        } catch (err) {
          toast(err instanceof ApiError ? err.message : "Couldn't transcribe that.", true);
        }
      };
      recorder.start();
      recorderRef.current = recorder;
      setRecording(true);
      setOrb("listening");
    } catch {
      toast("Microphone permission was denied.", true);
    }
  }, [busy, recording, send, toast]);

  const stopRecording = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
    recorderRef.current = null;
  }, []);

  // Global drop-to-transcribe (audio file dropped on the composer).
  useEffect(() => {
    const handler = async (e: Event) => {
      const file = (e as CustomEvent<File>).detail;
      try {
        const text = await transcribe(file);
        if (text) await send(text);
      } catch (err) {
        toast(err instanceof ApiError ? err.message : "Couldn't read that audio file.", true);
      }
    };
    window.addEventListener("vebox-audio-drop", handler);
    return () => window.removeEventListener("vebox-audio-drop", handler);
  }, [send, toast]);

  useEffect(() => () => socketRef.current.close(), []);

  // ------------------------------------------------------------------
  const sttSupported = typeof window !== "undefined" && !!navigator.mediaDevices?.getUserMedia;

  return (
    <div className="app-shell">
      {sidebarOpen && window.innerWidth <= 760 && (
        <div 
          style={{ position: "fixed", inset: 0, zIndex: 20, background: "rgba(0,0,0,0.5)" }} 
          onClick={() => setSidebarOpen(false)} 
        />
      )}
      <Sidebar
        collapsed={!sidebarOpen}
        conversations={conversations}
        activeId={activeId}
        user={user}
        theme={theme}
        onNewChat={newChat}
        onSelect={(id) => {
          selectConversation(id);
          if (window.innerWidth <= 760) setSidebarOpen(false);
        }}
        onDelete={removeConversation}
        onToggleTheme={handleToggleTheme}
        onSignIn={() => navigate("/login")}
        onSignOut={signOut}
      />

      <div className="main-column">
        <header className="topbar">
          <button
            className={`icon-btn${sidebarOpen ? " active" : ""}`}
            onClick={() => setSidebarOpen((v) => !v)}
            aria-label="Toggle sidebar"
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
          <span className="topbar-title">
            <LogoLockup size={22} />
          </span>
          <span className="topbar-sub">{busy ? "answering…" : "voice-first"}</span>
          <span className="spacer" />
          {user?.role === "admin" && (
            <a className="icon-btn" href="/admin" title="Admin dashboard" aria-label="Admin dashboard">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                <path d="M3 3v18h18M7 15l4-4 3 3 5-6" />
              </svg>
            </a>
          )}
          <ThemeToggle theme={theme} onToggle={handleToggleTheme} />
        </header>

        <div className="chat-scroll">
          <MessageList messages={messages} onSuggest={(t) => void send(t)} />
        </div>

        {orb !== "idle" && (
          <div
            style={{
              position: "absolute",
              bottom: 118,
              left: "50%",
              transform: "translateX(-50%)",
              zIndex: 8,
              pointerEvents: "none",
            }}
          >
            <VoiceOrb mode={orb} size={46} />
          </div>
        )}

        <Composer
          value={input}
          onChange={setInput}
          onSend={() => void send()}
          busy={busy}
          recording={recording}
          onMicDown={() => void startRecording()}
          onMicUp={stopRecording}
          sttSupported={sttSupported}
        />

        <Footer />
      </div>

      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast${t.error ? " error" : ""}`}>
            {t.text}
          </div>
        ))}
      </div>
    </div>
  );
}
