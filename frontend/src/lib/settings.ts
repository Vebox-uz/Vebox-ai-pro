/**
 * Client-side user preferences (localStorage). Real product settings live in
 * the account on the server; these are device/appearance preferences that
 * should apply instantly without a round-trip.
 */

const SEASONAL_KEY = "vebox.seasonal";
const VOICE_KEY = "vebox.voiceReplies";

export type VoiceReplyMode = "voice" | "always" | "off";

/** Seasonal background animation (snow / petals / leaves / fireflies). */
export function seasonalEnabled(): boolean {
  return localStorage.getItem(SEASONAL_KEY) !== "off"; // default: on
}

export function setSeasonalEnabled(on: boolean): void {
  localStorage.setItem(SEASONAL_KEY, on ? "on" : "off");
}

/**
 * When should answers be spoken aloud?
 *  - "voice"  (default) — only when the message was spoken via the mic;
 *  - "always" — every answer is spoken;
 *  - "off"    — never auto-speak (per-message speaker button still works).
 */
export function voiceReplyMode(): VoiceReplyMode {
  const v = localStorage.getItem(VOICE_KEY);
  return v === "always" || v === "off" ? v : "voice";
}

export function setVoiceReplyMode(mode: VoiceReplyMode): void {
  localStorage.setItem(VOICE_KEY, mode);
}
