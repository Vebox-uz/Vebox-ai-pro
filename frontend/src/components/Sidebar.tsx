import { useMemo, useRef, useState } from "react";
import type { Conversation, User } from "../lib/api";
import { LogoLockup } from "./Logo";
import ThemeToggle from "./ThemeToggle";
import UserAvatar from "./UserAvatar";
import ConfirmDialog from "./ConfirmDialog";

interface Props {
  collapsed: boolean;
  conversations: Conversation[];
  activeId: string | null;
  user: User | null;
  theme: "dark" | "light";
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  /** Conversation id whose delete confirmation is open (driven by the URL). */
  pendingDeleteId: string | null;
  onAskDelete: (conv: Conversation) => void;
  onCancelDelete: () => void;
  onRename: (id: string, title: string) => void;
  onToggleTheme: () => void;
  onSignIn: () => void;
  onSignOut: () => void;
  onOpenSettings: () => void;
  onOpenDashboard: () => void;
}

// ----------------------------------------------------------------------
// Date grouping — "Today / Yesterday / Previous 7 days / Older"
// ----------------------------------------------------------------------
function groupOf(ts: number, now: number): string {
  const day = 86_400_000;
  const startOfToday = new Date(now).setHours(0, 0, 0, 0);
  const ms = ts * 1000;
  if (ms >= startOfToday) return "Today";
  if (ms >= startOfToday - day) return "Yesterday";
  if (ms >= startOfToday - 7 * day) return "Previous 7 days";
  return "Older";
}

const GROUP_ORDER = ["Today", "Yesterday", "Previous 7 days", "Older"];

export default function Sidebar({
  collapsed,
  conversations,
  activeId,
  user,
  theme,
  onNewChat,
  onSelect,
  onDelete,
  pendingDeleteId,
  onAskDelete,
  onCancelDelete,
  onRename,
  onToggleTheme,
  onSignIn,
  onSignOut,
  onOpenSettings,
  onOpenDashboard,
}: Props) {
  const [query, setQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const pendingDelete = conversations.find((c) => c.id === pendingDeleteId) ?? null;
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  const now = Date.now();
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q
      ? conversations.filter((c) => c.title.toLowerCase().includes(q))
      : conversations;
    const groups = new Map<string, Conversation[]>();
    for (const c of list) {
      const g = groupOf(c.updated_at, now);
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g)!.push(c);
    }
    return GROUP_ORDER.filter((g) => groups.has(g)).map(
      (g) => [g, groups.get(g)!] as const,
    );
  }, [conversations, query, now]);

  const commitRename = () => {
    if (editingId && draftTitle.trim()) onRename(editingId, draftTitle.trim());
    setEditingId(null);
  };

  return (
    <aside className={`sidebar${collapsed ? " collapsed" : ""}`}>
      <div className="sidebar-inner">
        <div className="sidebar-brand">
          <LogoLockup />
        </div>

        <button className="new-chat-btn" onClick={onNewChat}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
            <path d="M12 5v14M5 12h14" />
          </svg>
          New chat
          <span className="kbd-hint">Ctrl K</span>
        </button>

        {conversations.length > 4 && (
          <div className="conv-search">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              <circle cx="11" cy="11" r="7" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search chats"
              aria-label="Search conversations"
            />
          </div>
        )}

        <nav className="conv-list" aria-label="Conversation history">
          {conversations.length === 0 && user && (
            <p className="conv-empty">Your conversations will appear here.</p>
          )}
          {conversations.length > 0 && filtered.length === 0 && (
            <p className="conv-empty">No chats match “{query}”.</p>
          )}
          {filtered.map(([group, items]) => (
            <div key={group}>
              <div className="conv-group-label">{group}</div>
              {items.map((conv) => (
                <div
                  key={conv.id}
                  className={`conv-item${conv.id === activeId ? " active" : ""}`}
                  role="button"
                  tabIndex={0}
                  onClick={() => editingId !== conv.id && onSelect(conv.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && editingId !== conv.id) onSelect(conv.id);
                  }}
                  onDoubleClick={() => {
                    setEditingId(conv.id);
                    setDraftTitle(conv.title);
                  }}
                >
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" style={{ flexShrink: 0 }} aria-hidden="true">
                    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                  </svg>
                  {editingId === conv.id ? (
                    <input
                      className="conv-rename"
                      value={draftTitle}
                      autoFocus
                      onChange={(e) => setDraftTitle(e.target.value)}
                      onClick={(e) => e.stopPropagation()}
                      onBlur={commitRename}
                      onKeyDown={(e) => {
                        e.stopPropagation();
                        if (e.key === "Enter") commitRename();
                        if (e.key === "Escape") setEditingId(null);
                      }}
                      aria-label="Conversation title"
                    />
                  ) : (
                    <span className="title">{conv.title}</span>
                  )}
                  {editingId !== conv.id && (
                    <span className="conv-tools">
                      <button
                        className="conv-tool"
                        title="Rename"
                        aria-label="Rename conversation"
                        onClick={(e) => {
                          e.stopPropagation();
                          setEditingId(conv.id);
                          setDraftTitle(conv.title);
                        }}
                      >
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                          <path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />
                        </svg>
                      </button>
                      <button
                        className="conv-tool danger"
                        title="Delete"
                        aria-label="Delete conversation"
                        onClick={(e) => {
                          e.stopPropagation();
                          onAskDelete(conv);
                        }}
                      >
                        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                          <path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                        </svg>
                      </button>
                    </span>
                  )}
                </div>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          {user ? (
            <div className="account-wrap" ref={menuRef}>
              {menuOpen && (
                <div className="account-menu" role="menu">
                  <div className="account-menu-head">
                    <UserAvatar user={user} size={34} />
                    <div className="account-menu-id">
                      <strong>{user.name}</strong>
                      <span>{user.email || "GitHub account"}</span>
                    </div>
                  </div>
                  <button
                    className="account-menu-item"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenDashboard();
                    }}
                  >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                      <rect x="3" y="3" width="7" height="9" rx="1" />
                      <rect x="14" y="3" width="7" height="5" rx="1" />
                      <rect x="14" y="12" width="7" height="9" rx="1" />
                      <rect x="3" y="16" width="7" height="5" rx="1" />
                    </svg>
                    Dashboard
                  </button>
                  <button
                    className="account-menu-item"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenSettings();
                    }}
                  >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                      <circle cx="12" cy="12" r="3" />
                      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.01a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
                    </svg>
                    Settings
                  </button>
                  {user.role === "admin" && (
                    <a className="account-menu-item" href="/admin" role="menuitem">
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                        <path d="M3 3v18h18M7 15l4-4 3 3 5-6" />
                      </svg>
                      Admin dashboard
                    </a>
                  )}
                  <button className="account-menu-item danger" role="menuitem" onClick={onSignOut}>
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
                    </svg>
                    Sign out
                  </button>
                </div>
              )}
              <button
                className="user-row"
                onClick={() => setMenuOpen((v) => !v)}
                aria-haspopup="menu"
                aria-expanded={menuOpen}
              >
                <UserAvatar user={user} size={30} />
                <span className="user-name">{user.name}</span>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                  <path d="m7 15 5 5 5-5M7 9l5-5 5 5" />
                </svg>
              </button>
            </div>
          ) : (
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <button className="btn primary" style={{ flex: 1, padding: "8px 12px", fontSize: "0.84rem" }} onClick={onSignIn}>
                Sign in
              </button>
            </div>
          )}
          <div className="sidebar-foot-row">
            <span className="sidebar-foot-note">VeboxAI by Vebox</span>
            <ThemeToggle theme={theme} onToggle={onToggleTheme} />
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={pendingDelete !== null}
        title="Delete this chat?"
        confirmLabel="Delete chat"
        onCancel={onCancelDelete}
        onConfirm={() => {
          if (pendingDelete) onDelete(pendingDelete.id);
          onCancelDelete();
        }}
      >
        <p>
          “{pendingDelete?.title}” and all of its messages will be permanently removed.
          This can't be undone.
        </p>
      </ConfirmDialog>
    </aside>
  );
}
