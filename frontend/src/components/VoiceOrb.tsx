/** Voice state orb — idle / listening / thinking / speaking. */

export type OrbMode = "idle" | "listening" | "thinking" | "speaking";

const LABELS: Record<OrbMode, string> = {
  idle: "Ready",
  listening: "Listening…",
  thinking: "Thinking…",
  speaking: "Speaking…",
};

export default function VoiceOrb({ mode, size = 68 }: { mode: OrbMode; size?: number }) {
  const animClass = mode === "idle" ? "idle" : mode === "listening" ? "listening" : "speaking";
  return (
    <div className="orb-wrap" role="status" aria-live="polite">
      <div
        className={`orb ${animClass}`}
        style={{ width: size, height: size, animationName: mode === "thinking" ? "breathe" : undefined }}
        aria-hidden="true"
      />
      <span className="orb-label">{LABELS[mode]}</span>
    </div>
  );
}
