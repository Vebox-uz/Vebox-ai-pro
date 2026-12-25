import type { User } from "../lib/api";

/**
 * Account avatar: the user's uploaded photo when present, otherwise initials
 * on a calm deterministic color derived from the name (no random gradients).
 */

const PALETTE = ["#5b8cff", "#9b6bff", "#0d9488", "#d97706", "#dc5a8c", "#4f8a5b"];

function colorFor(seed: string): string {
  let hash = 0;
  for (let i = 0; i < seed.length; i++) hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
  return PALETTE[hash % PALETTE.length];
}

export function initialsOf(name: string): string {
  return (
    name
      .split(/\s+/)
      .map((p) => p[0])
      .filter(Boolean)
      .slice(0, 2)
      .join("")
      .toUpperCase() || "V"
  );
}

export default function UserAvatar({
  user,
  size = 30,
  className = "",
}: {
  user: Pick<User, "name" | "avatar"> | null;
  size?: number;
  className?: string;
}) {
  const style = { width: size, height: size, fontSize: Math.max(10, size * 0.36) };
  if (user?.avatar) {
    return (
      <img
        className={`uavatar img ${className}`}
        src={user.avatar}
        alt={user.name}
        style={style}
        draggable={false}
      />
    );
  }
  const name = user?.name || "Guest";
  return (
    <span
      className={`uavatar initials ${className}`}
      style={{ ...style, background: colorFor(name) }}
      aria-hidden="true"
    >
      {initialsOf(name)}
    </span>
  );
}
