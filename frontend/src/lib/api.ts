/**
 * HTTP client for the VeboxAI engine. All calls are same-origin relative URLs —
 * in production Cloudflare Pages serves the UI and the Worker proxies /api/*
 * to the engine; in dev, Vite proxies to ENGINE_URL.
 */

const TOKEN_KEY = "vebox.token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

export interface User {
  id: string;
  email: string | null;
  name: string;
  role: string;
}

export interface Conversation {
  id: string;
  title: string;
  updated_at: number;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let resp: Response;
  try {
    resp = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError(0, "Can't reach the assistant right now — check your connection.");
  }

  if (resp.status === 401) {
    setToken(null);
  }
  if (!resp.ok) {
    let message = "Something went wrong — please try again.";
    try {
      const data = await resp.json();
      if (data?.detail) message = String(data.detail);
      else if (data?.error) message = String(data.error);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, message);
  }
  return (await resp.json()) as T;
}

// ----------------------------------------------------------------------
// Auth
// ----------------------------------------------------------------------
export async function register(email: string, password: string, name: string) {
  return request<{ token: string; user: User }>("/api/auth/register", {
    method: "POST",
    body: JSON.stringify({ email, password, name }),
  });
}

export async function login(email: string, password: string) {
  return request<{ token: string; user: User }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function githubExchange(code: string) {
  return request<{ token: string; user: User }>("/api/auth/github", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export function me(): Promise<User> {
  return request<User>("/api/me");
}

// ----------------------------------------------------------------------
// Conversations
// ----------------------------------------------------------------------
export function listConversations(): Promise<Conversation[]> {
  return request<Conversation[]>("/api/conversations");
}

export function createConversation(title?: string): Promise<Conversation> {
  return request<Conversation>("/api/conversations", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export function getMessages(convId: string): Promise<{ role: string; content: string }[]> {
  return request(`/api/conversations/${convId}/messages`);
}

export function deleteConversation(convId: string): Promise<{ deleted: boolean }> {
  return request(`/api/conversations/${convId}`, { method: "DELETE" });
}

// ----------------------------------------------------------------------
// Voice
// ----------------------------------------------------------------------
export async function transcribe(audioBlob: Blob): Promise<string> {
  const form = new FormData();
  form.append("file", audioBlob, "recording.webm");
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let resp: Response;
  try {
    resp = await fetch("/api/stt", { method: "POST", body: form, headers });
  } catch {
    throw new ApiError(0, "Can't reach the assistant right now.");
  }
  if (!resp.ok) {
    let message = "I couldn't hear that clearly — please try again.";
    try {
      const data = await resp.json();
      if (data?.detail) message = String(data.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(resp.status, message);
  }
  const data = (await resp.json()) as { text: string };
  return data.text;
}

// ----------------------------------------------------------------------
// Chat — SSE over POST (fallback path when WS is unavailable)
// ----------------------------------------------------------------------
export interface ChatCallbacks {
  onStart?: (conversationId: string) => void;
  onDelta: (text: string) => void;
  onDone: (payload: { conversation_id: string; full_text: string; audio_b64?: string }) => void;
  onError: (message: string) => void;
  onToolCall?: (name: string, args: Record<string, any>) => void;
  onToolResult?: (name: string, result: string) => void;
}

export async function streamChat(
  text: string,
  conversationId: string | null,
  speak: boolean,
  callbacks: ChatCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const token = getToken();
  let resp: Response;
  try {
    resp = await fetch("/api/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ text, conversation_id: conversationId, speak }),
      signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") return;
    callbacks.onError("Can't reach the assistant right now — check your connection.");
    return;
  }

  if (!resp.ok || !resp.body) {
    let message = "I hit a snag — please try again.";
    try {
      const data = await resp.json();
      if (data?.detail) message = String(data.detail);
    } catch {
      /* ignore */
    }
    callbacks.onError(message);
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let sep: number;
      while ((sep = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, sep);
        buffer = buffer.slice(sep + 2);
        const eventMatch = frame.match(/^event: (.+)$/m);
        const dataMatch = frame.match(/^data: (.+)$/m);
        if (!eventMatch || !dataMatch) continue;
        const event = eventMatch[1];
        const payload = JSON.parse(dataMatch[1]);
        if (event === "start") callbacks.onStart?.(payload.conversation_id);
        else if (event === "delta") callbacks.onDelta(payload.text);
        else if (event === "tool_call") callbacks.onToolCall?.(payload.name, payload.args);
        else if (event === "tool_result") callbacks.onToolResult?.(payload.name, payload.result);
        else if (event === "done") callbacks.onDone(payload);
        else if (event === "error") callbacks.onError(payload.message);
      }
    }
  } catch (err) {
    if ((err as Error).name !== "AbortError") {
      callbacks.onError("The connection dropped mid-answer — please try again.");
    }
  }
}

// ----------------------------------------------------------------------
// Admin (DIRECT to the engine origin — never through the Worker)
// ----------------------------------------------------------------------
function adminBase(): string {
  const configured = import.meta.env.VITE_ADMIN_BACKEND_URL;
  if (configured) return configured.replace(/\/$/, "");
  // Dev fallback: same origin (Vite proxy / production Worker refuses these).
  return "";
}

export async function adminFetch<T>(path: string, adminToken: string): Promise<T> {
  const url = `${adminBase()}${path}`;
  let resp: Response;
  try {
    resp = await fetch(url, {
      headers: { "X-Admin-Token": adminToken },
    });
  } catch {
    throw new ApiError(0, "Can't reach the engine admin endpoints.");
  }
  if (!resp.ok) {
    if (resp.status === 403) throw new ApiError(403, "Admin token rejected.");
    throw new ApiError(resp.status, "Admin request failed.");
  }
  return (await resp.json()) as T;
}
