/**
 * Real-time voice loop client: one WebSocket carries auth, chat deltas, and
 * base64 TTS audio — the Free-plan-cheap path (Upgrade = 1 request, messages
 * free). Falls back to SSE (`streamChat`) when the socket can't connect.
 */

import { getToken } from "./api";
import type { ChatDonePayload } from "./api";

export type VoiceState = "idle" | "listening" | "thinking" | "speaking";

export interface WsCallbacks {
  onStart?: (conversationId: string) => void;
  onDelta: (text: string) => void;
  onToolCall?: (name: string, args: Record<string, any>) => void;
  onToolResult?: (name: string, result: string) => void;
  onThinking?: (status: "start" | "done", seconds?: number) => void;
  onDone: (payload: ChatDonePayload) => void;
  onError: (message: string) => void;
}

export interface WsChatOptions {
  speak?: boolean;
  think?: boolean;
  regenerate?: boolean;
}

function wsUrl(): string {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}/ws`;
}

export class VoiceSocket {
  private socket: WebSocket | null = null;
  private queue: string[] = [];
  private opened = false;
  /** Bumped to invalidate in-flight handlers when the user presses "stop". */
  private generation = 0;

  async connect(timeoutMs = 4000): Promise<boolean> {
    if (this.opened && this.socket?.readyState === WebSocket.OPEN) return true;
    return new Promise((resolve) => {
      let settled = false;
      const done = (ok: boolean) => {
        if (settled) return;
        settled = true;
        resolve(ok);
      };
      let socket: WebSocket;
      try {
        socket = new WebSocket(wsUrl());
      } catch {
        done(false);
        return;
      }
      const timer = setTimeout(() => {
        if (!settled) {
          try {
            socket.close();
          } catch {
            /* ignore */
          }
          done(false);
        }
      }, timeoutMs);

      socket.onopen = () => {
        clearTimeout(timer);
        this.socket = socket;
        this.opened = true;
        const token = getToken();
        if (token) socket.send(JSON.stringify({ type: "auth", token }));
        for (const frame of this.queue.splice(0)) socket.send(frame);
        done(true);
      };
      socket.onerror = () => {
        clearTimeout(timer);
        done(false);
      };
      socket.onclose = () => {
        clearTimeout(timer);
        if (this.socket === socket) {
          this.socket = null;
          this.opened = false;
        }
        if (!settled) done(false);
      };
    });
  }

  async chat(
    text: string,
    conversationId: string | null,
    options: WsChatOptions,
    cb: WsCallbacks,
  ): Promise<void> {
    const frame = JSON.stringify({
      type: "chat",
      text,
      conversation_id: conversationId,
      speak: !!options.speak,
      think: !!options.think,
      regenerate: !!options.regenerate,
    });

    const ok = await this.connect();
    if (!ok || !this.socket || this.socket.readyState !== WebSocket.OPEN) {
      this.queue.push(frame);
      // Caller falls back to SSE; drop the queued frame to avoid duplicates.
      this.queue.length = 0;
      throw new Error("ws-unavailable");
    }

    const myGeneration = ++this.generation;

    return new Promise((resolve) => {
      const socket = this.socket!;
      const handler = (event: MessageEvent) => {
        let msg: Record<string, unknown>;
        try {
          msg = JSON.parse(String(event.data));
        } catch {
          return;
        }
        // The user pressed "stop" — silently drain the rest of this answer.
        const stale = myGeneration !== this.generation;
        switch (msg.type) {
          case "start":
            if (!stale) cb.onStart?.(String(msg.conversation_id));
            break;
          case "delta":
            if (!stale) cb.onDelta(String(msg.text));
            break;
          case "tool_call":
            if (!stale) cb.onToolCall?.(String(msg.name), msg.args as Record<string, any>);
            break;
          case "tool_result":
            if (!stale) cb.onToolResult?.(String(msg.name), String(msg.result));
            break;
          case "thinking":
            if (!stale)
              cb.onThinking?.(msg.status as "start" | "done", msg.seconds as number | undefined);
            break;
          case "done":
            socket.removeEventListener("message", handler);
            if (!stale) cb.onDone(msg as never);
            resolve();
            break;
          case "error":
            socket.removeEventListener("message", handler);
            if (!stale) cb.onError(String(msg.message));
            resolve();
            break;
        }
      };
      socket.addEventListener("message", handler);
      socket.send(frame);
    });
  }

  /** Ignore everything still arriving for the current answer (stop button). */
  cancelCurrent(): void {
    this.generation += 1;
  }

  close(): void {
    this.opened = false;
    try {
      this.socket?.close();
    } catch {
      /* ignore */
    }
    this.socket = null;
  }
}
