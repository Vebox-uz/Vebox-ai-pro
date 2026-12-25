/** Minimalist VeboxAI logo mark — geometric "V" pulse, drawn as inline SVG. */

export function LogoMark({ size = 30 }: { size?: number }) {
  return (
    <img 
      src="/logo.png" 
      alt="VeboxAI" 
      width={size} 
      height={size} 
      style={{ flexShrink: 0, borderRadius: "20%", objectFit: "cover", backgroundColor: "#0b0d12" }} 
    />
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
