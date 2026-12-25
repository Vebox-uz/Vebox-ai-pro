import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import Sidebar from "../components/Sidebar";
import MessageList, { type ChatMessage } from "../components/MessageList";
import Composer from "../components/Composer";
import Footer from "../components/Footer";
import { LogoLockup } from "../components/Logo";
import ThemeToggle from "../components/ThemeToggle";
import UserAvatar from "../components/UserAvatar";
import VoiceOrb from "../components/VoiceOrb";
import VoiceConversation from "../components/VoiceConversation";
import SeasonalEffect from "../components/SeasonalEffect";
import ConfirmDialog from "../components/ConfirmDialog";
import CanvasPanel from "../components/CanvasPanel";
import { extractArtifacts } from "../lib/artifacts";
import { useAuth } from "../lib/auth";
import {
  ApiError,
  deleteConversation,
  deleteMessage as apiDeleteMessage,
  getMessages,
  listConversations,
  myUsage,
  renameConversation,
  sendFeedback,
  streamChat,
  synthesize,
  transcribe,
  type Conversation,
  type UsageInfo,
} from "../lib/api";
import { VoiceSocket } from "../lib/ws";
import { initialTheme, toggleTheme } from "../lib/theme";
import {
  seasonalEnabled,
  setSeasonalEnabled,
  voiceReplyMode,
  type VoiceReplyMode,
} from "../lib/settings";

let seq = 0;
const nextId = () => `m${++seq}`;

export default function ChatPage() {
  const { user, signOut } = useAuth();
  const navigate = useNavigate();
  const { conversationId: routeConvId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  // Modals live in the URL: ?modal=<canvas|delete-message|delete-chat>&id=<id>
  const modal = searchParams.get("modal");
  const modalId = searchParams.get("id");
  const canvasMsgId = modal === "canvas" ? modalId : null;
  const pendingMsgDeleteId = modal === "delete-message" ? modalId : null;
  const pendingDeleteConvId = modal === "delete-chat" ? modalId : null;
  const voiceOpen = modal === "voice";
  // While a hands-free voice conversation is open, every reply is spoken.
  const liveVoiceRef = useRef(false);
  liveVoiceRef.current = voiceOpen;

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
  const [thinkMode, setThinkMode] = useState(false);
  const [seasonal, setSeasonal] = useState(seasonalEnabled());
  const [voiceMode, setVoiceMode] = useState<VoiceReplyMode>(voiceReplyMode());
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const [showScrollDown, setShowScrollDown] = useState(false);
  const [usage, setUsage] = useState<UsageInfo | null>(null);

  const socketRef = useRef(new VoiceSocket());
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const fromVoiceRef = useRef(false);

  // ------------------------------------------------------------------
  // Toasts
  // ------------------------------------------------------------------
  const toast = useCallback((text: string, error = false) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, error }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000);
  }, []);

  // ------------------------------------------------------------------
  // Conversations
  // ------------------------------------------------------------------
  const refreshConversations = useCallback(async () => {
    if (!user) return;
    try {
      setConversations(await listConversations());
    } catch {
      /* soft fail — sidebar just keeps its last state */
    }
  }, [user]);

  useEffect(() => {
    void refreshConversations();
  }, [refreshConversations]);

  const refreshUsage = useCallback(async () => {
    if (!user) {
      setUsage(null);
      return;
    }
    try {
      setUsage(await myUsage());
    } catch {
      /* soft fail — the pill just keeps its last value */
    }
  }, [user]);

  useEffect(() => {
    void refreshUsage();
  }, [refreshUsage]);

  const activeIdRef = useRef<string | null>(null);
  activeIdRef.current = activeId;

  const openModal = useCallback(
    (name: string, id: string) => {
      const next = new URLSearchParams(searchParams);
      next.set("modal", name);
      next.set("id", id);
      setSearchParams(next); // push: Back closes the modal
    },
    [searchParams, setSearchParams],
  );

  const closeModal = useCallback(() => {
    const next = new URLSearchParams(searchParams);
    next.delete("modal");
    next.delete("id");
    setSearchParams(next, { replace: true }); // no leftover history entry
  }, [searchParams, setSearchParams]);

  // Keep the URL and the open conversation in sync (deep links, Back/Forward).
  useEffect(() => {
    if (!routeConvId) {
      setActiveId(null);
      setMessages([]);
      return;
    }
    if (routeConvId !== activeIdRef.current) void selectConversation(routeConvId);
    // selectConversation is stable per toast; the route id is the only trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeConvId]);

  // A brand-new chat gets its URL as soon as the server assigns an id.
  const syncRoute = useCallback(
    (id: string) => {
      if (window.location.pathname === "/") navigate(`/c/${id}`, { replace: true });
    },
    [navigate],
  );

  const selectConversation = useCallback(
    async (id: string) => {
      setActiveId(id);
      setMessages([]);
      try {
        const rows = await getMessages(id);
        setMessages(
          rows.map((r) => ({
            id: nextId(),
            serverId: r.id,
            role: r.role,
            content: r.content,
            feedback: r.feedback ?? null,
            ts: r.ts ?? undefined,
          })),
        );
      } catch (err) {
        toast(err instanceof ApiError ? err.message : "Couldn't load that conversation.", true);
      }
    },
    [toast],
  );

  const newChat = useCallback(() => {
    setActiveId(null);
    setMessages([]);
    setInput("");
    navigate("/");
  }, [navigate]);

  const removeConversation = useCallback(
    async (id: string) => {
      try {
        await deleteConversation(id);
        setConversations((cs) => cs.filter((c) => c.id !== id));
        if (id === activeId) {
          setActiveId(null);
          setMessages([]);
          navigate("/", { replace: true });
        }
      } catch (err) {
        toast(err instanceof ApiError ? err.message : "Couldn't delete that conversation.", true);
      }
    },
    [activeId, navigate, toast],
  );

  const renameConv = useCallback(
    async (id: string, title: string) => {
      try {
        const updated = await renameConversation(id, title);
        setConversations((cs) => cs.map((c) => (c.id === id ? { ...c, title: updated.title } : c)));
      } catch (err) {
        toast(err instanceof ApiError ? err.message : "Couldn't rename that conversation.", true);
      }
    },
    [toast],
  );

  // ------------------------------------------------------------------
  // Theme / preferences
  // ------------------------------------------------------------------
  const handleToggleTheme = useCallback(() => {
    setTheme((t) => toggleTheme(t));
  }, []);

  // Re-read preferences when returning from the Settings page.
  useEffect(() => {
    const onFocus = () => {
      setSeasonal(seasonalEnabled());
      setVoiceMode(voiceReplyMode());
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  // ------------------------------------------------------------------
  // Audio playback (TTS)
  // ------------------------------------------------------------------
  const stopAudio = useCallback(() => {
    audioRef.current?.pause();
    audioRef.current = null;
    setSpeakingId(null);
    setOrb((o) => (o === "speaking" ? "idle" : o));
  }, []);

  const playAudioBase64 = useCallback((b64: string, forMessage?: string) => {
    try {
      const bytes = atob(b64);
      const arr = new Uint8Array(bytes.length);
      for (let i = 0; i < bytes.length; i++) arr[i] = bytes.charCodeAt(i);
      const blob = new Blob([arr], { type: "audio/mpeg" });
      const url = URL.createObjectURL(blob);
      audioRef.current?.pause();
      const audio = new Audio(url);
      audioRef.current = audio;
      if (forMessage) setSpeakingId(forMessage);
      setOrb("speaking");
      audio.onended = () => {
        URL.revokeObjectURL(url);
        setSpeakingId(null);
        setOrb("idle");
      };
      void audio.play().catch(() => {
        setSpeakingId(null);
        setOrb("idle");
      });
    } catch {
      setOrb("idle");
    }
  }, []);

  const speakMessage = useCallback(
    async (msg: ChatMessage) => {
      if (speakingId === msg.id) {
        stopAudio();
        return;
      }
      try {
        const blob = await synthesize(msg.content);
        const url = URL.createObjectURL(blob);
        audioRef.current?.pause();
        const audio = new Audio(url);
        audioRef.current = audio;
        setSpeakingId(msg.id);
        setOrb("speaking");
        audio.onended = () => {
          URL.revokeObjectURL(url);
          setSpeakingId(null);
          setOrb("idle");
        };
        void audio.play().catch(() => {
          setSpeakingId(null);
          setOrb("idle");
        });
      } catch (err) {
        toast(err instanceof ApiError ? err.message : "Couldn't play that.", true);
      }
    },
    [speakingId, stopAudio, toast],
  );

  // ------------------------------------------------------------------
  // Send (WS primary, SSE fallback — failover invisible to the user)
  // ------------------------------------------------------------------
  const runGeneration = useCallback(
    async (opts: { text?: string; regenerate?: boolean }) => {
      if (busy) return;
      const text = (opts.text ?? "").trim();
      if (!opts.regenerate && !text) return;

      setBusy(true);
      setOrb("thinking");
      const deep = thinkMode;

      const assistantId = nextId();
      const now = Date.now() / 1000;
      if (opts.regenerate) {
        // Replace the last assistant message with a fresh streaming one.
        setMessages((ms) => {
          const idx = [...ms].reverse().findIndex((m) => m.role === "assistant");
          const cut = idx >= 0 ? ms.length - 1 - idx : ms.length;
          return [
            ...ms.slice(0, cut),
            {
              id: assistantId,
              role: "assistant",
              content: "",
              streaming: true,
              deepThought: deep,
              thinkingSince: now,
              ts: now,
            },
          ];
        });
      } else {
        setMessages((ms) => [
          ...ms,
          { id: nextId(), role: "user", content: text, ts: now },
          {
            id: assistantId,
            role: "assistant",
            content: "",
            streaming: true,
            deepThought: deep,
            thinkingSince: now,
            ts: now,
          },
        ]);
      }

      let received = "";
      let convId = activeId;
      const shouldSpeak =
        voiceMode === "always" ||
        (fromVoiceRef.current && (voiceMode === "voice" || liveVoiceRef.current));

      const patch = (fn: (m: ChatMessage) => ChatMessage) =>
        setMessages((ms) => ms.map((m) => (m.id === assistantId ? fn(m) : m)));

      const appendDelta = (delta: string) => {
        received += delta;
        patch((m) => ({ ...m, content: received }));
      };

      const onToolCall = (name: string, args: any) => {
        patch((m) => ({
          ...m,
          tools: [...(m.tools || []), { name, args, status: "running" as const }],
        }));
      };

      const onToolResult = (name: string, result: string) => {
        patch((m) => {
          if (!m.tools) return m;
          const tools = [...m.tools];
          for (let i = tools.length - 1; i >= 0; i--) {
            if (tools[i].name === name && tools[i].status === "running") {
              tools[i] = { ...tools[i], status: "done", result };
              break;
            }
          }
          return { ...m, tools };
        });
      };

      const finishDone = (payload: {
        conversation_id: string;
        full_text: string;
        audio_b64?: string;
        assistant_message_id?: string;
        user_message_id?: string | null;
        thought_seconds?: number;
      }) => {
        patch((m) => ({
          ...m,
          content: payload.full_text || received,
          streaming: false,
          serverId: payload.assistant_message_id ?? null,
          thoughtSeconds: payload.thought_seconds ?? m.thoughtSeconds,
          ts: m.ts ?? Date.now() / 1000,
        }));
        if (payload.user_message_id) {
          setMessages((ms) => {
            const idx = [...ms].reverse().findIndex((m) => m.role === "user");
            if (idx < 0) return ms;
            const at = ms.length - 1 - idx;
            return ms.map((m, i) => (i === at ? { ...m, serverId: payload.user_message_id } : m));
          });
        }
        if (payload.conversation_id && payload.conversation_id !== convId) {
          convId = payload.conversation_id;
          setActiveId(payload.conversation_id);
          syncRoute(payload.conversation_id);
        }
        void refreshConversations();
        if (payload.audio_b64) {
          playAudioBase64(payload.audio_b64, assistantId);
        } else {
          setOrb("idle");
        }
        setBusy(false);
        fromVoiceRef.current = false;
        void refreshUsage();
      };

      const fail = (message: string) => {
        patch((m) => ({
          ...m,
          content: received || message,
          streaming: false,
          error: !received,
        }));
        if (!received) toast(message, true);
        setOrb("idle");
        setBusy(false);
        fromVoiceRef.current = false;
        void refreshUsage(); // a 429 means the allowance changed — re-sync
      };

      const callbacks = {
        onStart: (id: string) => {
          if (id) {
            convId = id;
            setActiveId(id);
            syncRoute(id);
          }
        },
        onDelta: appendDelta,
        onToolCall,
        onToolResult,
        onThinking: (status: "start" | "done", seconds?: number) => {
          if (status === "done" && seconds != null) {
            patch((m) => ({ ...m, thoughtSeconds: seconds }));
          }
        },
        onDone: finishDone,
        onError: fail,
      };

      const options = { speak: shouldSpeak, think: deep, regenerate: !!opts.regenerate };

      // 1) Realtime WebSocket (cheap on the edge: Upgrade = 1 request).
      try {
        await socketRef.current.chat(text, activeId, options, callbacks);
        return;
      } catch {
        /* fall through to SSE */
      }
      // 2) SSE fallback over the Worker-proxied POST (abortable).
      const controller = new AbortController();
      abortRef.current = controller;
      await streamChat(text, activeId, options, callbacks, controller.signal);
      abortRef.current = null;
    },
    [activeId, busy, playAudioBase64, refreshConversations, refreshUsage, thinkMode, toast, voiceMode],
  );

  const send = useCallback(
    async (rawText?: string, viaMic = false) => {
      const text = (rawText ?? input).trim();
      if (!text || busy) return;
      if (!user) {
        navigate("/login");
        return;
      }
      setInput("");
      fromVoiceRef.current = viaMic;
      await runGeneration({ text });
    },
    [busy, input, navigate, runGeneration, user],
  );

  const stopGenerating = useCallback(() => {
    abortRef.current?.abort();
    socketRef.current.cancelCurrent();
    setMessages((ms) =>
      ms.map((m) =>
        m.streaming
          ? { ...m, streaming: false, content: m.content || "Stopped." }
          : m,
      ),
    );
    setBusy(false);
    setOrb("idle");
  }, []);

  const regenerate = useCallback(() => {
    if (!activeId || busy) return;
    void runGeneration({ regenerate: true });
  }, [activeId, busy, runGeneration]);

  // ------------------------------------------------------------------
  // Message actions
  // ------------------------------------------------------------------
  const handleFeedback = useCallback(
    async (msg: ChatMessage, value: "up" | "down" | null) => {
      const prev = msg.feedback ?? null;
      setMessages((ms) => ms.map((m) => (m.id === msg.id ? { ...m, feedback: value } : m)));
      if (!msg.serverId) return;
      try {
        await sendFeedback(msg.serverId, value);
      } catch (err) {
        setMessages((ms) => ms.map((m) => (m.id === msg.id ? { ...m, feedback: prev } : m)));
        toast(err instanceof ApiError ? err.message : "Couldn't save that rating.", true);
      }
    },
    [toast],
  );

  const pendingMsgDelete =
    pendingMsgDeleteId !== null
      ? messages.find((m) => (m.serverId ?? m.id) === pendingMsgDeleteId || m.id === pendingMsgDeleteId) ?? null
      : null;

  const handleDeleteMessage = useCallback(async () => {
    const msg = pendingMsgDelete;
    closeModal();
    if (!msg) return;
    try {
      if (msg.serverId) await apiDeleteMessage(msg.serverId);
      setMessages((ms) => ms.filter((m) => m.id !== msg.id));
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Couldn't delete that message.", true);
    }
  }, [pendingMsgDelete, closeModal, toast]);

  // ------------------------------------------------------------------
  // Hold-to-talk STT
  // ------------------------------------------------------------------
  const startRecording = useCallback(async () => {
    if (busy || recording) return;
    if (!user) {
      navigate("/login");
      return;
    }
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
          if (text) await send(text, true);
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
  }, [busy, navigate, recording, send, toast, user]);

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
        if (text) await send(text, true);
      } catch (err) {
        toast(err instanceof ApiError ? err.message : "Couldn't read that audio file.", true);
      }
    };
    window.addEventListener("vebox-audio-drop", handler);
    return () => window.removeEventListener("vebox-audio-drop", handler);
  }, [send, toast]);

  useEffect(() => () => socketRef.current.close(), []);

  // ------------------------------------------------------------------
  // Keyboard shortcuts: Ctrl+K new chat · Esc stops generation
  // ------------------------------------------------------------------
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        newChat();
      }
      if (e.key === "Escape" && busy) {
        stopGenerating();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, newChat, stopGenerating]);

  // ------------------------------------------------------------------
  // Scroll-to-bottom affordance
  // ------------------------------------------------------------------
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const onScroll = () => {
      const gap = el.scrollHeight - el.scrollTop - el.clientHeight;
      setShowScrollDown(gap > 260);
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, []);

  const scrollToBottom = useCallback(() => {
    const el = scrollRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, []);

  // ------------------------------------------------------------------
  const sttSupported = typeof window !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
  const activeConv = conversations.find((c) => c.id === activeId);
  const canvasMsg = canvasMsgId
    ? messages.find((m) => m.id === canvasMsgId || (m.serverId ?? m.id) === canvasMsgId) ?? null
    : null;
  const canvasArtifacts = canvasMsg ? extractArtifacts(canvasMsg.content) : null;

  return (
    <div className="app-shell">
      {sidebarOpen && window.innerWidth <= 760 && (
        <div
          className="sidebar-scrim"
          onClick={() => setSidebarOpen(false)}
          role="presentation"
        />
      )}
      <Sidebar
        collapsed={!sidebarOpen}
        conversations={conversations}
        activeId={activeId}
        user={user}
        theme={theme}
        onNewChat={newChat}
        pendingDeleteId={pendingDeleteConvId}
        onAskDelete={(c) => openModal("delete-chat", c.id)}
        onCancelDelete={closeModal}
        onSelect={(id) => {
          navigate(`/c/${id}`);
          if (window.innerWidth <= 760) setSidebarOpen(false);
        }}
        onDelete={removeConversation}
        onRename={renameConv}
        onToggleTheme={handleToggleTheme}
        onSignIn={() => navigate("/login")}
        onSignOut={signOut}
        onOpenSettings={() => navigate("/settings")}
        onOpenDashboard={() => navigate("/dashboard")}
      />

      <div className="main-column">
        {seasonal && <SeasonalEffect />}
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
            {activeConv ? <span className="conv-title-topbar">{activeConv.title}</span> : <LogoLockup size={22} />}
          </span>
          {thinkMode && (
            <span className="pill think-pill" title="Deep thinking is on">
              Thinking deeper
            </span>
          )}
          <span className="spacer" />
          {usage && (
            <button
              className={`pill quota-pill${usage.remaining === 0 ? " empty" : usage.remaining <= 3 ? " low" : ""}`}
              onClick={() => navigate("/dashboard")}
              title={`Daily allowance: ${usage.used_today} of ${usage.daily_limit} requests used — open your dashboard`}
            >
              {usage.remaining}/{usage.daily_limit} left
            </button>
          )}
          <button
            className={`icon-btn${seasonal ? " active" : ""}`}
            onClick={() => {
              const next = !seasonal;
              setSeasonal(next);
              setSeasonalEnabled(next);
            }}
            title={seasonal ? "Seasonal animation: on" : "Seasonal animation: off"}
            aria-label="Toggle seasonal animation"
            aria-pressed={seasonal}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2v20M4 6l16 12M20 6 4 18" />
            </svg>
          </button>
          <button
            className="icon-btn"
            aria-label="Start voice conversation"
            title="Voice conversation"
            onClick={() => {
              if (!user) navigate("/login");
              else openModal("voice", "live");
            }}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z" />
              <path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v3" />
            </svg>
          </button>
          <ThemeToggle theme={theme} onToggle={handleToggleTheme} />
          {user ? (
            <button className="icon-btn avatar-btn" onClick={() => navigate("/settings")} title="Account settings" aria-label="Account settings">
              <UserAvatar user={user} size={26} />
            </button>
          ) : (
            <button className="btn ghost topbar-signin" onClick={() => navigate("/login")}>
              Sign in
            </button>
          )}
        </header>

        <div className="chat-scroll" ref={scrollRef}>
          <MessageList
            messages={messages}
            user={user}
            busy={busy}
            speakingId={speakingId}
            onSuggest={(t) => void send(t)}
            onFeedback={(m, v) => void handleFeedback(m, v)}
            onDelete={(m) => openModal("delete-message", m.serverId ?? m.id)}
            onRegenerate={regenerate}
            onRetry={(m) => {
              const idx = messages.findIndex((x) => x.id === m.id);
              const prevUser = [...messages.slice(0, idx)].reverse().find((x) => x.role === "user");
              setMessages((ms) => ms.filter((x) => x.id !== m.id));
              if (prevUser?.content) void runGeneration({ text: prevUser.content });
            }}
            onSpeak={(m) => void speakMessage(m)}
            onOpenCanvas={(m) => openModal("canvas", m.serverId ?? m.id)}
          />
        </div>

        {showScrollDown && (
          <button className="scroll-down-btn" onClick={scrollToBottom} aria-label="Scroll to latest">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M12 5v14m-6-6 6 6 6-6" />
            </svg>
          </button>
        )}

        {orb !== "idle" && (
          <div className="orb-floating">
            <VoiceOrb mode={orb} size={46} />
          </div>
        )}

        <Composer
          value={input}
          onChange={setInput}
          onSend={() => void send()}
          onStop={stopGenerating}
          busy={busy}
          recording={recording}
          thinkMode={thinkMode}
          onToggleThink={() => setThinkMode((v) => !v)}
          onMicDown={() => void startRecording()}
          onMicUp={stopRecording}
          sttSupported={sttSupported}
          signedIn={!!user}
          onSignIn={() => navigate("/login")}
        />

        <Footer />
      </div>

      {canvasMsg && canvasArtifacts?.previewable && (
        <CanvasPanel
          artifacts={canvasArtifacts}
          streaming={!!canvasMsg.streaming}
          onClose={closeModal}
        />
      )}

      {voiceOpen && user && (
        <VoiceConversation
          busy={busy}
          speaking={orb === "speaking"}
          onSend={(text) => send(text, true)}
          onBargeIn={stopAudio}
          onClose={() => {
            stopAudio();
            closeModal();
          }}
          onError={(message) => toast(message, true)}
        />
      )}

      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast${t.error ? " error" : ""}`}>
            {t.text}
          </div>
        ))}
      </div>

      <ConfirmDialog
        open={pendingMsgDelete !== null}
        title="Delete this message?"
        confirmLabel="Delete"
        onCancel={closeModal}
        onConfirm={() => void handleDeleteMessage()}
      >
        <p>The message will be permanently removed from this conversation.</p>
      </ConfirmDialog>
    </div>
  );
}
