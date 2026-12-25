import { useEffect, useRef, useState } from "react";
import { transcribe } from "../lib/api";
import VoiceOrb, { type OrbMode } from "./VoiceOrb";

/**
 * Hands-free voice conversation: the mic stays open, speech is detected in the
 * browser (level-based VAD), each utterance is transcribed and sent, the reply
 * is spoken, and the user can interrupt the reply by talking (barge-in).
 *
 * Turn-based under the hood (STT -> chat -> TTS on existing endpoints): fast
 * enough for natural back-and-forth, without a native duplex audio model.
 */

const TICK_MS = 50;
const START_SPEECH_MS = 220; // sustained sound before we treat it as speech
const END_SILENCE_MS = 900; // pause that closes an utterance
const MAX_UTTERANCE_MS = 30_000;
const LEVEL_LISTEN = 0.02; // RMS threshold while idle
const LEVEL_BARGE_IN = 0.06; // higher while the reply plays, to ignore speaker echo
const MIN_BLOB_BYTES = 2_500;

type Phase = "listening" | "thinking" | "speaking";

export default function VoiceConversation({
  busy,
  speaking,
  onSend,
  onBargeIn,
  onClose,
  onError,
}: {
  busy: boolean;
  speaking: boolean;
  onSend: (text: string) => Promise<void> | void;
  onBargeIn: () => void;
  onClose: () => void;
  onError: (message: string) => void;
}) {
  const [status, setStatus] = useState<string>("Starting microphone…");
  const [heard, setHeard] = useState<string>("");
  const [level, setLevel] = useState(0);
  const phase: Phase = busy ? "thinking" : speaking ? "speaking" : "listening";

  // Latest props for the audio loop (avoids restarting it on every render).
  const busyRef = useRef(busy);
  const speakingRef = useRef(speaking);
  const onSendRef = useRef(onSend);
  const onBargeInRef = useRef(onBargeIn);
  const onErrorRef = useRef(onError);
  busyRef.current = busy;
  speakingRef.current = speaking;
  onSendRef.current = onSend;
  onBargeInRef.current = onBargeIn;
  onErrorRef.current = onError;

  useEffect(() => {
    let stream: MediaStream | null = null;
    let ctx: AudioContext | null = null;
    let timer: number | undefined;
    let recorder: MediaRecorder | null = null;
    let chunks: Blob[] = [];
    let recording = false;
    let speechMs = 0;
    let silenceMs = 0;
    let utteranceMs = 0;
    let alive = true;

    const stopRecorder = (discard: boolean) => {
      const r = recorder;
      recorder = null;
      recording = false;
      if (!r || r.state === "inactive") return;
      if (discard) {
        r.onstop = null;
        r.stop();
        return;
      }
      r.stop(); // onstop below transcribes the chunks
    };

    const finishUtterance = async () => {
      const blob = new Blob(chunks, { type: chunks[0]?.type || "audio/webm" });
      chunks = [];
      if (!alive || blob.size < MIN_BLOB_BYTES) return;
      setStatus("Transcribing…");
      try {
        const text = (await transcribe(blob)).trim();
        if (!alive) return;
        if (text) {
          setHeard(text);
          await onSendRef.current(text);
        }
      } catch (err) {
        if (alive) onErrorRef.current(err instanceof Error ? err.message : "Couldn't hear that clearly.");
      }
    };

    const startUtterance = () => {
      if (!stream) return;
      // Talking over a reply = barge-in: cut the audio, then listen.
      if (speakingRef.current) onBargeInRef.current();
      chunks = [];
      const r = new MediaRecorder(stream);
      r.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data);
      };
      r.onstop = () => void finishUtterance();
      r.start();
      recorder = r;
      recording = true;
      speechMs = 0;
      silenceMs = 0;
      utteranceMs = 0;
    };

    const tick = () => {
      if (!analyser) return;
      analyser.getFloatTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
      const rms = Math.sqrt(sum / buf.length);
      setLevel(Math.min(1, rms * 8));

      const threshold = speakingRef.current ? LEVEL_BARGE_IN : LEVEL_LISTEN;
      const loud = rms > threshold;

      if (!recording) {
        // While the assistant is thinking we do not open a new utterance.
        if (busyRef.current) {
          speechMs = 0;
          return;
        }
        if (loud) {
          speechMs += TICK_MS;
          if (speechMs >= START_SPEECH_MS) startUtterance();
        } else {
          speechMs = 0;
        }
        return;
      }

      utteranceMs += TICK_MS;
      if (loud) silenceMs = 0;
      else silenceMs += TICK_MS;
      if (silenceMs >= END_SILENCE_MS || utteranceMs >= MAX_UTTERANCE_MS) {
        stopRecorder(false);
      }
    };

    let analyser: AnalyserNode | null = null;
    const buf = new Float32Array(1024);

    (async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        onErrorRef.current("Microphone access isn't available in this browser.");
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
      } catch {
        onErrorRef.current("Microphone permission was denied.");
        return;
      }
      if (!alive) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      ctx = new AudioContext();
      const source = ctx.createMediaStreamSource(stream);
      analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      source.connect(analyser);
      setStatus("Listening — just start talking");
      timer = window.setInterval(tick, TICK_MS);
    })();

    return () => {
      alive = false;
      if (timer) window.clearInterval(timer);
      stopRecorder(true);
      stream?.getTracks().forEach((t) => t.stop());
      void ctx?.close();
    };
    // The loop is bound to the mounted overlay; props are read through refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keep the status line in step with what the assistant is doing.
  useEffect(() => {
    if (phase === "thinking") setStatus("Thinking…");
    else if (phase === "speaking") setStatus("Speaking — talk to interrupt");
    else setStatus((s) => (s.startsWith("Listening") || s.startsWith("Speaking") || s.startsWith("Thinking") ? "Listening — just start talking" : s));
  }, [phase]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const orbMode: OrbMode = phase === "listening" && level > 0.12 ? "listening" : phase;

  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={onClose}>
      <div
        className="dialog voice-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Voice conversation"
        onMouseDown={(e) => e.stopPropagation()}
        style={{ textAlign: "center", display: "grid", justifyItems: "center", gap: 14, minWidth: 280 }}
      >
        <VoiceOrb mode={orbMode} size={96} />
        <div style={{ fontWeight: 600 }}>Voice conversation</div>
        <div style={{ color: "var(--text-dim)", fontSize: 14, minHeight: 20 }}>{status}</div>
        <div
          aria-hidden="true"
          style={{
            width: 160,
            height: 4,
            borderRadius: 4,
            background: "var(--bg-soft)",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              width: `${Math.round(level * 100)}%`,
              height: "100%",
              background: "var(--accent)",
              transition: "width 80ms linear",
            }}
          />
        </div>
        {heard && (
          <div style={{ color: "var(--text-faint)", fontSize: 13, maxWidth: 320 }}>
            You said: “{heard}”
          </div>
        )}
        <button className="btn" onClick={onClose} style={{ marginTop: 4 }}>
          End voice mode
        </button>
      </div>
    </div>
  );
}
