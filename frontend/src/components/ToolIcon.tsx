const LABELS: Record<string, string> = {
  websearch: "Searching the web",
  time: "Checking the time",
  math: "Calculating",
  units: "Converting units",
  get_weather: "Checking the weather",
  get_crypto_price: "Checking crypto prices",
};

/** Human-readable name for a tool, falling back to its raw id. */
export function toolLabel(name: string): string {
  return LABELS[name] ?? name.replace(/_/g, " ");
}

/** Small line icon per tool, drawn inline (no extra assets). */
export default function ToolIcon({ name }: { name: string }) {
  const common = {
    width: 14,
    height: 14,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 2,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
    style: { verticalAlign: "-2px", marginRight: 6, flexShrink: 0 },
  };
  switch (name) {
    case "websearch":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="10" />
          <path d="M2 12h20" />
          <path d="M12 2a15.3 15.3 0 0 1 0 20 15.3 15.3 0 0 1 0-20z" />
        </svg>
      );
    case "time":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="10" />
          <path d="M12 6v6l4 2" />
        </svg>
      );
    case "math":
      return (
        <svg {...common}>
          <rect x="4" y="2" width="16" height="20" rx="2" />
          <path d="M8 7h8M8 12h.01M12 12h.01M16 12h.01M8 16h.01M12 16h.01M16 16h.01" />
        </svg>
      );
    case "units":
      return (
        <svg {...common}>
          <path d="M21.3 15.3 8.7 2.7a1 1 0 0 0-1.4 0L2.7 7.3a1 1 0 0 0 0 1.4l12.6 12.6a1 1 0 0 0 1.4 0l4.6-4.6a1 1 0 0 0 0-1.4z" />
          <path d="M7 10.5l2 2M10.5 7l2 2M14 3.5l2 2" />
        </svg>
      );
    case "get_weather":
      return (
        <svg {...common}>
          <path d="M17.5 19a4.5 4.5 0 1 0-1.4-8.8A6 6 0 1 0 6 19h11.5z" />
        </svg>
      );
    case "get_crypto_price":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <path d="M14.5 9.5c-.4-1-1.4-1.5-2.5-1.5-1.5 0-2.5.8-2.5 2s1 1.7 2.5 2 2.5.8 2.5 2-1 2-2.5 2c-1.2 0-2.2-.6-2.6-1.6M12 6v2m0 8v2" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9z" />
        </svg>
      );
  }
}
