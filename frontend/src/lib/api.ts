/**
 * HTTP client for the VeboxAI engine. All calls are same-origin relative URLs —
 * in production one Cloudflare Worker serves the UI AND proxies /api/* to the
 * engine (frontend/proxy.mjs); in dev, Vite proxies to ENGINE_URL.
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
  avatar?: string | null;
  created_at?: number;
}

export interface Conversation {
  id: string;
  title: string;
  updated_at: number;
}

export interface StoredMessage {
  id: string | null;
  role: "user" | "assistant";
  content: string;
  feedback?: "up" | "down" | null;
  ts?: number | null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/**
 * Map HTTP statuses to honest, calm copy. When the engine is drowning in
 * traffic (429/503/5xx) we say so plainly instead of "something went wrong".
 */
export function friendlyError(status: number, detail?: string): string {
  if (status === 0) {
    return "Can't reach VeboxAI right now — check your connection. If you're online, the servers may be very busy.";
  }
  if (status === 429) {
    return (
      detail ||
      "A lot of people are chatting right now — you're going a bit fast. Give it a few seconds and try again."
    );
  }
  if (status === 503) {
    return (
      detail ||
      "VeboxAI is under heavy load right now — many users are online. Please try again in a moment."
    );
  }
  if (status >= 500) {
    return "The servers are under pressure right now — many people are chatting. Please try again in a moment.";
  }
  return detail || "Something went wrong — please try again.";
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
    throw new ApiError(0, friendlyError(0));
  }

  if (resp.status === 401) {
    setToken(null);
  }
  if (!resp.ok) {
    let detail = "";
    try {
      const data = await resp.json();
      if (data?.detail) detail = String(data.detail);
      else if (data?.error) detail = String(data.error);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, friendlyError(resp.status, detail));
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
// Account (full CRUD)
// ----------------------------------------------------------------------
export interface UsageInfo {
  used_today: number;
  daily_limit: number;
  remaining: number;
  conversations: number;
  messages_total: number;
  feedback_up: number;
  feedback_down: number;
  member_since: number | null;
  activity: { date: string; count: number }[];
}

export function myUsage(): Promise<UsageInfo> {
  return request<UsageInfo>("/api/me/usage");
}

export function updateProfile(name: string): Promise<User> {
  return request<User>("/api/me", {
    method: "PATCH",
    body: JSON.stringify({ name }),
  });
}

export function changePassword(currentPassword: string, newPassword: string): Promise<{ changed: boolean }> {
  return request("/api/me/password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}

export async function uploadAvatar(imageBlob: Blob, filename = "avatar.jpg"): Promise<User> {
  const form = new FormData();
  form.append("file", imageBlob, filename);
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let resp: Response;
  try {
    resp = await fetch("/api/me/avatar", { method: "POST", body: form, headers });
  } catch {
    throw new ApiError(0, friendlyError(0));
  }
  if (!resp.ok) {
    let detail = "";
    try {
      const data = await resp.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(resp.status, friendlyError(resp.status, detail));
  }
  return (await resp.json()) as User;
}

export function removeAvatar(): Promise<User> {
  return request<User>("/api/me/avatar", { method: "DELETE" });
}

export function deleteAccount(opts: { password?: string; confirm?: string }): Promise<{ deleted: boolean }> {
  return request("/api/me", {
    method: "DELETE",
    body: JSON.stringify(opts),
  });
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

export function getMessages(convId: string): Promise<StoredMessage[]> {
  return request(`/api/conversations/${convId}/messages`);
}

export function renameConversation(convId: string, title: string): Promise<{ id: string; title: string }> {
  return request(`/api/conversations/${convId}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function deleteConversation(convId: string): Promise<{ deleted: boolean }> {
  return request(`/api/conversations/${convId}`, { method: "DELETE" });
}

// ----------------------------------------------------------------------
// Per-message actions
// ----------------------------------------------------------------------
export function sendFeedback(messageId: string, value: "up" | "down" | null): Promise<{ id: string; value: string | null }> {
  return request(`/api/messages/${messageId}/feedback`, {
    method: "POST",
    body: JSON.stringify({ value }),
  });
}

export function deleteMessage(messageId: string): Promise<{ deleted: boolean }> {
  return request(`/api/messages/${messageId}`, { method: "DELETE" });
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
    throw new ApiError(0, friendlyError(0));
  }
  if (!resp.ok) {
    let message = "I couldn't hear that clearly — please try again.";
    try {
      const data = await resp.json();
      if (data?.detail) message = String(data.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(resp.status, friendlyError(resp.status, message));
  }
  const data = (await resp.json()) as { text: string };
  return data.text;
}

/** Read an assistant reply aloud on demand (per-message speaker button). */
export async function synthesize(text: string): Promise<Blob> {
  const token = getToken();
  let resp: Response;
  try {
    resp = await fetch("/api/tts", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ text }),
    });
  } catch {
    throw new ApiError(0, friendlyError(0));
  }
  if (!resp.ok) {
    throw new ApiError(resp.status, friendlyError(resp.status, "Speech is unavailable right now."));
  }
  return resp.blob();
}

// ----------------------------------------------------------------------
// Chat — SSE over POST (fallback path when WS is unavailable)
// ----------------------------------------------------------------------
export interface ChatDonePayload {
  conversation_id: string;
  full_text: string;
  audio_b64?: string;
  assistant_message_id?: string;
  user_message_id?: string | null;
  thought_seconds?: number;
}

export interface ChatCallbacks {
  onStart?: (conversationId: string) => void;
  onDelta: (text: string) => void;
  onDone: (payload: ChatDonePayload) => void;
  onError: (message: string) => void;
  onToolCall?: (name: string, args: Record<string, any>) => void;
  onToolResult?: (name: string, result: string) => void;
  onThinking?: (status: "start" | "done", seconds?: number) => void;
}

export interface ChatOptions {
  speak?: boolean;
  think?: boolean;
  regenerate?: boolean;
}

export async function streamChat(
  text: string,
  conversationId: string | null,
  options: ChatOptions,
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
      body: JSON.stringify({
        text,
        conversation_id: conversationId,
        speak: !!options.speak,
        think: !!options.think,
        regenerate: !!options.regenerate,
      }),
      signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") return;
    callbacks.onError(friendlyError(0));
    return;
  }

  if (!resp.ok || !resp.body) {
    let detail = "";
    try {
      const data = await resp.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      /* ignore */
    }
    callbacks.onError(friendlyError(resp.status, detail || "I hit a snag — please try again."));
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
        else if (event === "thinking") callbacks.onThinking?.(payload.status, payload.seconds);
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
// Admin — served same-origin by default: the dev Vite proxy and the
// production Worker both forward /admin/* to the engine, so no build-time
// configuration is required. VITE_ADMIN_BACKEND_URL remains an optional
// override if the admin console must talk to the engine origin directly.
// ----------------------------------------------------------------------
function adminBase(): string {
  const configured = import.meta.env.VITE_ADMIN_BACKEND_URL;
  if (configured) return configured.replace(/\/$/, "");
  return ""; // same origin → proxied by Vite (dev) or the Worker (prod).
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
