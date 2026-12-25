import { useEffect, useState } from "react";
import Particles from "@tsparticles/react";
import { loadSlim } from "@tsparticles/slim";
import { tsParticles, type ISourceOptions } from "@tsparticles/engine";

export default function SeasonalEffect() {
  const [init, setInit] = useState(false);
  const [season, setSeason] = useState<"winter" | "spring" | "summer" | "autumn">("winter");

  useEffect(() => {
    loadSlim(tsParticles).then(() => {
      setInit(true);
    });

    const month = new Date().getMonth();
    // Dec, Jan, Feb = Winter (11, 0, 1)
    // Mar, Apr, May = Spring (2, 3, 4)
    // Jun, Jul, Aug = Summer (5, 6, 7)
    // Sep, Oct, Nov = Autumn (8, 9, 10)
    if (month === 11 || month <= 1) setSeason("winter");
    else if (month >= 2 && month <= 4) setSeason("spring");
    else if (month >= 5 && month <= 7) setSeason("summer");
    else setSeason("autumn");
  }, []);

  if (!init) return null;

  const configForSeason = (): ISourceOptions => {
    switch (season) {
      case "winter":
        return {
          fullScreen: { enable: false },
          particles: {
            number: { value: 40 },
            color: { value: "#ffffff" },
            opacity: { value: { min: 0.1, max: 0.5 } },
            size: { value: { min: 1, max: 3 } },
            move: {
              enable: true,
              speed: 1,
              direction: "bottom",
              straight: false,
            },
          },
        };
      case "spring":
        return {
          fullScreen: { enable: false },
          particles: {
            number: { value: 20 },
            color: { value: ["#ffb7c5", "#ffc0cb", "#ff69b4"] },
            shape: { type: "circle" },
            opacity: { value: 0.6 },
            size: { value: { min: 2, max: 4 } },
            move: {
              enable: true,
              speed: 1.5,
              direction: "bottom-left",
              straight: false,
              outModes: "out",
            },
          },
        };
      case "autumn":
        return {
          fullScreen: { enable: false },
          particles: {
            number: { value: 25 },
            color: { value: ["#e4a835", "#d2691e", "#8b4513"] },
            shape: { type: "circle" },
            opacity: { value: 0.7 },
            size: { value: { min: 2, max: 5 } },
            move: {
              enable: true,
              speed: 2,
              direction: "bottom",
              straight: false,
              outModes: "out",
            },
          },
        };
      case "summer":
      default:
        // subtle dust
        return {
          fullScreen: { enable: false },
          particles: {
            number: { value: 15 },
            color: { value: "#ffd700" },
            opacity: { value: { min: 0.1, max: 0.3 } },
            size: { value: { min: 1, max: 2 } },
            move: { enable: true, speed: 0.5, direction: "none", random: true },
          },
        };
    }
  };

  return (
    <div style={{ position: "absolute", inset: 0, zIndex: 0, pointerEvents: "none", overflow: "hidden" }}>
      <Particles id="tsparticles" options={configForSeason()} style={{ width: "100%", height: "100%" }} />
    </div>
  );
}
