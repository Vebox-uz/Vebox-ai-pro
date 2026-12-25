import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../lib/auth";
import {
  ApiError,
  changePassword,
  deleteAccount,
  removeAvatar,
  updateProfile,
  uploadAvatar,
} from "../lib/api";
import UserAvatar from "../components/UserAvatar";
import ConfirmDialog from "../components/ConfirmDialog";
import { LogoLockup } from "../components/Logo";
import { initialTheme, toggleTheme, type Theme } from "../lib/theme";
import {
  seasonalEnabled,
  setSeasonalEnabled,
  setVoiceReplyMode,
  voiceReplyMode,
  type VoiceReplyMode,
} from "../lib/settings";
import { currentSeason, SEASON_LABEL } from "../components/SeasonalEffect";

type Tab = "profile" | "appearance" | "account";

/** Resize any picked image down to a small square-ish JPEG before upload. */
async function resizeImage(file: File, maxSize = 256): Promise<Blob> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, maxSize / Math.max(bitmap.width, bitmap.height));
  const w = Math.max(1, Math.round(bitmap.width * scale));
  const h = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return file;
  ctx.drawImage(bitmap, 0, 0, w, h);
  const blob = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob(resolve, "image/jpeg", 0.88),
  );
  return blob ?? file;
}

export default function SettingsPage() {
  const { user, setUser, signOut } = useAuth();
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>("profile");

  // Profile
  const [name, setName] = useState(user?.name ?? "");
  const [savingName, setSavingName] = useState(false);
  const [avatarBusy, setAvatarBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  // Appearance
  const [theme, setTheme] = useState<Theme>(initialTheme());
  const [seasonal, setSeasonal] = useState(seasonalEnabled());
  const [voiceMode, setVoiceMode] = useState<VoiceReplyMode>(voiceReplyMode());

  // Account / security
  const [curPass, setCurPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [newPass2, setNewPass2] = useState("");
  const [passBusy, setPassBusy] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletePass, setDeletePass] = useState("");
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);

  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const flash = useCallback((kind: "ok" | "err", text: string) => {
    setNotice({ kind, text });
    setTimeout(() => setNotice(null), 4000);
  }, []);

  useEffect(() => {
    if (!user) navigate("/login", { replace: true });
  }, [user, navigate]);

  useEffect(() => {
    setName(user?.name ?? "");
  }, [user?.name]);

  if (!user) return null;
  const hasPassword = !!user.email; // GitHub-only accounts may have no password

  // ------------------------------------------------------------------
  const saveName = async () => {
    const trimmed = name.trim();
    if (trimmed.length < 2) {
      flash("err", "Name must be at least 2 characters.");
      return;
    }
    if (trimmed === user.name) return;
    setSavingName(true);
    try {
      setUser(await updateProfile(trimmed));
      flash("ok", "Profile updated.");
    } catch (err) {
      flash("err", err instanceof ApiError ? err.message : "Couldn't save your profile.");
    } finally {
      setSavingName(false);
    }
  };

  const pickAvatar = () => fileRef.current?.click();

  const onAvatarPicked = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      flash("err", "Please choose an image file.");
      return;
    }
    setAvatarBusy(true);
    try {
      const resized = await resizeImage(file);
      const updated = await uploadAvatar(resized, "avatar.jpg");
      setUser(updated);
      flash("ok", "Photo updated.");
    } catch (err) {
      flash("err", err instanceof ApiError ? err.message : "Couldn't upload that photo.");
    } finally {
      setAvatarBusy(false);
    }
  };

  const onRemoveAvatar = async () => {
    setAvatarBusy(true);
    try {
      setUser(await removeAvatar());
      flash("ok", "Photo removed.");
    } catch (err) {
      flash("err", err instanceof ApiError ? err.message : "Couldn't remove your photo.");
    } finally {
      setAvatarBusy(false);
    }
  };

  const savePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (newPass.length < 8) {
      flash("err", "New password must be at least 8 characters.");
      return;
    }
    if (newPass !== newPass2) {
      flash("err", "New passwords don't match.");
      return;
    }
    setPassBusy(true);
    try {
      await changePassword(curPass, newPass);
      setCurPass("");
      setNewPass("");
      setNewPass2("");
      flash("ok", "Password changed.");
    } catch (err) {
      flash("err", err instanceof ApiError ? err.message : "Couldn't change the password.");
    } finally {
      setPassBusy(false);
    }
  };

  const doDeleteAccount = async () => {
    setDeleteBusy(true);
    try {
      await deleteAccount(
        hasPassword ? { password: deletePass } : { confirm: deleteConfirmText },
      );
      signOut();
      navigate("/", { replace: true });
    } catch (err) {
      flash("err", err instanceof ApiError ? err.message : "Couldn't delete the account.");
      setDeleteBusy(false);
    }
  };

  const memberSince = user.created_at
    ? new Date(user.created_at * 1000).toLocaleDateString(undefined, {
        year: "numeric",
        month: "long",
        day: "numeric",
      })
    : null;

  return (
    <div className="settings-page">
      <header className="settings-topbar">
        <button className="icon-btn" onClick={() => navigate("/")} aria-label="Back to chat" title="Back to chat">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M19 12H5m7-7-7 7 7 7" />
          </svg>
        </button>
        <LogoLockup size={24} />
        <span className="spacer" />
        <UserAvatar user={user} size={28} />
      </header>

      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {(
            [
              ["profile", "Profile"],
              ["appearance", "Appearance"],
              ["account", "Account"],
            ] as [Tab, string][]
          ).map(([id, label]) => (
            <button
              key={id}
              className={`settings-nav-item${tab === id ? " active" : ""}`}
              onClick={() => setTab(id)}
              aria-current={tab === id}
            >
              {label}
            </button>
          ))}
        </nav>

        <main className="settings-content">
          {notice && <div className={`settings-notice ${notice.kind}`}>{notice.text}</div>}

          {tab === "profile" && (
            <section>
              <h1>Profile</h1>
              <p className="settings-sub">How you appear across VeboxAI.</p>

              <div className="settings-card avatar-card">
                <UserAvatar user={user} size={72} />
                <div className="avatar-card-info">
                  <strong>Profile photo</strong>
                  <span>JPG, PNG or WebP. Resized to 256px, stored with your account.</span>
                  <div className="avatar-card-actions">
                    <button className="btn" onClick={pickAvatar} disabled={avatarBusy}>
                      {avatarBusy ? <span className="spinner" /> : user.avatar ? "Change photo" : "Upload photo"}
                    </button>
                    {user.avatar && (
                      <button className="btn ghost" onClick={onRemoveAvatar} disabled={avatarBusy}>
                        Remove
                      </button>
                    )}
                  </div>
                </div>
                <input
                  ref={fileRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/gif"
                  hidden
                  onChange={(e) => void onAvatarPicked(e)}
                />
              </div>

              <div className="settings-card">
                <div className="field">
                  <label htmlFor="display-name">Display name</label>
                  <input
                    id="display-name"
                    value={name}
                    maxLength={60}
                    onChange={(e) => setName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void saveName();
                    }}
                  />
                </div>
                <div className="field">
                  <label>Email</label>
                  <input value={user.email || "Signed in with GitHub"} disabled />
                </div>
                {memberSince && (
                  <p className="settings-meta">Member since {memberSince}</p>
                )}
                <button
                  className="btn primary"
                  onClick={() => void saveName()}
                  disabled={savingName || name.trim() === user.name}
                >
                  {savingName ? <span className="spinner" /> : "Save changes"}
                </button>
              </div>
            </section>
          )}

          {tab === "appearance" && (
            <section>
              <h1>Appearance</h1>
              <p className="settings-sub">Make VeboxAI feel right on this device.</p>

              <div className="settings-card">
                <strong className="settings-label">Theme</strong>
                <div className="choice-row">
                  {(["dark", "light"] as Theme[]).map((t) => (
                    <button
                      key={t}
                      className={`choice-card${theme === t ? " selected" : ""}`}
                      onClick={() => {
                        if (theme !== t) setTheme(toggleTheme(theme));
                      }}
                      aria-pressed={theme === t}
                    >
                      <span className={`choice-preview ${t}`} aria-hidden="true" />
                      {t === "dark" ? "Dark" : "Light"}
                    </button>
                  ))}
                </div>
              </div>

              <div className="settings-card settings-row">
                <div>
                  <strong className="settings-label">Seasonal animation</strong>
                  <p className="settings-meta">
                    {SEASON_LABEL[currentSeason()]} — a subtle background touch.
                  </p>
                </div>
                <button
                  className={`switch${seasonal ? " on" : ""}`}
                  role="switch"
                  aria-checked={seasonal}
                  aria-label="Seasonal animation"
                  onClick={() => {
                    const next = !seasonal;
                    setSeasonal(next);
                    setSeasonalEnabled(next);
                  }}
                >
                  <span className="knob" />
                </button>
              </div>

              <div className="settings-card">
                <strong className="settings-label">Voice replies</strong>
                <p className="settings-meta">When should VeboxAI read answers aloud?</p>
                <div className="choice-column">
                  {(
                    [
                      ["voice", "Only when I speak", "Replies to voice input are spoken. Typed messages stay silent."],
                      ["always", "Always", "Every answer is spoken automatically."],
                      ["off", "Never", "No automatic speech — the speaker button on each message still works."],
                    ] as [VoiceReplyMode, string, string][]
                  ).map(([mode, label, hint]) => (
                    <button
                      key={mode}
                      className={`choice-line${voiceMode === mode ? " selected" : ""}`}
                      onClick={() => {
                        setVoiceMode(mode);
                        setVoiceReplyMode(mode);
                      }}
                      aria-pressed={voiceMode === mode}
                    >
                      <span className="radio" aria-hidden="true" />
                      <span>
                        <strong>{label}</strong>
                        <small>{hint}</small>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            </section>
          )}

          {tab === "account" && (
            <section>
              <h1>Account</h1>
              <p className="settings-sub">Security and account data.</p>

              {hasPassword && (
                <form className="settings-card" onSubmit={savePassword}>
                  <strong className="settings-label">Change password</strong>
                  <div className="field">
                    <label htmlFor="cur-pass">Current password</label>
                    <input
                      id="cur-pass"
                      type="password"
                      value={curPass}
                      autoComplete="current-password"
                      onChange={(e) => setCurPass(e.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="new-pass">New password</label>
                    <input
                      id="new-pass"
                      type="password"
                      value={newPass}
                      autoComplete="new-password"
                      minLength={8}
                      onChange={(e) => setNewPass(e.target.value)}
                      placeholder="At least 8 characters"
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="new-pass2">Repeat new password</label>
                    <input
                      id="new-pass2"
                      type="password"
                      value={newPass2}
                      autoComplete="new-password"
                      minLength={8}
                      onChange={(e) => setNewPass2(e.target.value)}
                      required
                    />
                  </div>
                  <button className="btn primary" type="submit" disabled={passBusy}>
                    {passBusy ? <span className="spinner" /> : "Update password"}
                  </button>
                </form>
              )}

              <div className="settings-card settings-row">
                <div>
                  <strong className="settings-label">Session</strong>
                  <p className="settings-meta">Sign out of VeboxAI on this device.</p>
                </div>
                <button className="btn" onClick={signOut}>
                  Sign out
                </button>
              </div>

              <div className="settings-card danger-zone">
                <strong className="settings-label">Delete account</strong>
                <p className="settings-meta">
                  Permanently removes your profile, photo, conversations and messages.
                  This cannot be undone.
                </p>
                <button className="btn danger" onClick={() => setDeleteOpen(true)}>
                  Delete my account
                </button>
              </div>
            </section>
          )}
        </main>
      </div>

      <ConfirmDialog
        open={deleteOpen}
        title="Delete your account?"
        confirmLabel="Permanently delete"
        busy={deleteBusy}
        confirmDisabled={hasPassword ? deletePass.length < 1 : deleteConfirmText.trim().toUpperCase() !== "DELETE"}
        onCancel={() => {
          setDeleteOpen(false);
          setDeletePass("");
          setDeleteConfirmText("");
        }}
        onConfirm={() => void doDeleteAccount()}
      >
        <p>
          Everything — your profile, photo, all conversations and messages — will be
          permanently deleted. This cannot be undone.
        </p>
        {hasPassword ? (
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="del-pass">Confirm your password</label>
            <input
              id="del-pass"
              type="password"
              value={deletePass}
              autoComplete="current-password"
              onChange={(e) => setDeletePass(e.target.value)}
              placeholder="Your password"
            />
          </div>
        ) : (
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor="del-confirm">Type DELETE to confirm</label>
            <input
              id="del-confirm"
              value={deleteConfirmText}
              onChange={(e) => setDeleteConfirmText(e.target.value)}
              placeholder="DELETE"
            />
          </div>
        )}
      </ConfirmDialog>
    </div>
  );
}
