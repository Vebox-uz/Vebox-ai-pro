/** Minimalist VeboxAI logo mark — geometric "V" pulse, drawn as inline SVG. */

export function LogoMark({ size = 30 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      aria-hidden="true"
      style={{ flexShrink: 0 }}
    >
      <defs>
        <linearGradient id="vebox-grad" x1="6" y1="6" x2="42" y2="42" gradientUnits="userSpaceOnUse">
          <stop stopColor="#5b8cff" />
          <stop offset="1" stopColor="#9b6bff" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="44" height="44" rx="13" fill="url(#vebox-grad)" />
      {/* V cut with a voice-pulse notch */}
      <path
        d="M13 16.5 24 34l11-17.5"
        stroke="#fff"
        strokeWidth="4.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="24" cy="13.5" r="2.4" fill="#fff" />
    </svg>
  );
}

export function LogoLockup({ size = 30 }: { size?: number }) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
      <LogoMark size={size} />
      <span style={{ fontWeight: 800, letterSpacing: "-0.02em", fontSize: "1.02rem" }}>
        Vebox<span style={{ opacity: 0.62 }}>AI</span>
      </span>
    </span>
  );
}
