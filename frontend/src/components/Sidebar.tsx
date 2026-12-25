import type { Conversation } from "../lib/api";
import { LogoLockup } from "./Logo";
import ThemeToggle from "./ThemeToggle";
import type { User } from "../lib/api";
import SeasonalEffect from "./SeasonalEffect";

interface Props {
  collapsed: boolean;
  conversations: Conversation[];
  activeId: string | null;
  user: User | null;
  theme: "dark" | "light";
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onToggleTheme: () => void;
  onSignIn: () => void;
  onSignOut: () => void;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .map((p) => p[0])
    .filter(Boolean)
    .slice(0, 2)
    .join("")
    .toUpperCase() || "V";
}

export default function Sidebar({
  collapsed,
  conversations,
  activeId,
  user,
  theme,
  onNewChat,
  onSelect,
  onDelete,
  onToggleTheme,
  onSignIn,
  onSignOut,
}: Props) {
  return (
    <aside className={`sidebar${collapsed ? " collapsed" : ""}`}>
      <SeasonalEffect />
      <div className="sidebar-inner" style={{ position: "relative", zIndex: 1 }}>
        <div className="sidebar-brand">
          <LogoLockup />
        </div>

        <button className="new-chat-btn" onClick={onNewChat}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
            <path d="M12 5v14M5 12h14" />
          </svg>
          New chat
        </button>

        <nav className="conv-list" aria-label="Conversation history">
          {conversations.length > 0 && <div className="conv-group-label">Recent</div>}
          {conversations.map((conv) => (
            <button
              key={conv.id}
              className={`conv-item${conv.id === activeId ? " active" : ""}`}
              onClick={() => onSelect(conv.id)}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" style={{ flexShrink: 0 }}>
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
              <span className="title">{conv.title}</span>
              <span
                className="delete"
                role="button"
                tabIndex={0}
                title="Delete conversation"
                onClick={(e) => {
                  e.stopPropagation();
                  onDelete(conv.id);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.stopPropagation();
                    onDelete(conv.id);
                  }
                }}
              >
                ✕
              </span>
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          {user ? (
            <>
              <div className="user-row">
                <span className="user-avatar">{initials(user.name)}</span>
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {user.name}
                </span>
              </div>
              {user.role === "admin" && (
                <a className="conv-item" href="/admin" style={{ textDecoration: "none" }}>
                  <span className="title">Admin dashboard</span>
                </a>
              )}
              <div style={{ display: "flex", gap: 6 }}>
                <button className="btn ghost" style={{ flex: 1, padding: "7px 10px", fontSize: "0.8rem" }} onClick={onSignOut}>
                  Sign out
                </button>
                <ThemeToggle theme={theme} onToggle={onToggleTheme} />
              </div>
            </>
          ) : (
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <button className="btn primary" style={{ flex: 1, padding: "8px 12px", fontSize: "0.84rem" }} onClick={onSignIn}>
                Sign in
              </button>
              <ThemeToggle theme={theme} onToggle={onToggleTheme} />
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
