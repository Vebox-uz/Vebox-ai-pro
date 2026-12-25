import { useMemo } from "react";

/**
 * Seasonal ambient effect — pure CSS (the old tsparticles build never
 * rendered because @tsparticles/react v4 requires an explicit engine init,
 * and the service worker kept serving the stale bundle on top of that).
 *
 * Winter  → snowfall        Spring → drifting petals
 * Summer  → fireflies       Autumn → falling leaves
 *
 * Subtle but actually visible in both themes; honors
 * prefers-reduced-motion (CSS) and the user's "Seasonal effects" setting.
 */

export type Season = "winter" | "spring" | "summer" | "autumn";

export function currentSeason(date = new Date()): Season {
  const m = date.getMonth(); // 0-based
  if (m === 11 || m <= 1) return "winter";
  if (m <= 4) return "spring";
  if (m <= 7) return "summer";
  return "autumn";
}

export const SEASON_LABEL: Record<Season, string> = {
  winter: "Winter — soft snowfall",
  spring: "Spring — drifting petals",
  summer: "Summer — evening fireflies",
  autumn: "Autumn — falling leaves",
};

const PARTICLE_COUNT = 26;

export default function SeasonalEffect() {
  const season = currentSeason();

  // Deterministic per-mount layout; no randomness on every render.
  const particles = useMemo(
    () =>
      Array.from({ length: PARTICLE_COUNT }, (_, i) => {
        const rand = (n: number) => {
          const x = Math.sin(i * 127.1 + n * 311.7) * 43758.5453;
          return x - Math.floor(x);
        };
        return {
          left: `${(i / PARTICLE_COUNT) * 100 + rand(1) * 3}%`,
          delay: `${-rand(2) * 14}s`,
          duration: `${9 + rand(3) * 9}s`,
          size: 4 + rand(4) * (season === "winter" ? 5 : 7),
          drift: rand(5) * 60 - 30,
          opacity: 0.35 + rand(6) * 0.45,
        };
      }),
    [season],
  );

  return (
    <div className={`seasonal seasonal-${season}`} aria-hidden="true">
      {particles.map((p, i) => (
        <span
          key={i}
          className="seasonal-particle"
          style={
            {
              left: p.left,
              animationDelay: p.delay,
              animationDuration: p.duration,
              width: p.size,
              height: p.size,
              opacity: p.opacity,
              ["--drift" as never]: `${p.drift}px`,
            } as React.CSSProperties
          }
        />
      ))}
    </div>
  );
}
