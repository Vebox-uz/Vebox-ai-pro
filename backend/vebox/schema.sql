-- VeboxAI — Neon PostgreSQL schema
-- Quota-smart by design: compact rows, batched writes, no per-token storage.
-- Applied automatically by the engine on first Postgres connect (vebox/db.py).
-- Manual alternative: psql "$DATABASE_URL" -f backend/vebox/schema.sql

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "citext";

-- ----------------------------------------------------------------------
-- Accounts (email/password + GitHub OAuth)
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    email         CITEXT UNIQUE,
    display_name  TEXT NOT NULL DEFAULT '',
    github_id     TEXT UNIQUE,
    password_hash TEXT,                     -- scrypt$N$r$p$salt$digest (NULL for OAuth-only)
    role          TEXT NOT NULL DEFAULT 'user'
                  CHECK (role IN ('user', 'admin')),
    avatar        TEXT,                     -- avatar file name under <data_dir>/avatars/
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Idempotent upgrades for existing databases (pre-avatar schema):
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar TEXT;

-- ----------------------------------------------------------------------
-- Conversations & messages (written through the batched/debounced writer)
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS conversations (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title      TEXT NOT NULL DEFAULT 'New chat',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_conversations_user_updated
    ON conversations (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id              BIGSERIAL PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content         TEXT NOT NULL,          -- truncated to 8k chars by the app
    mid             TEXT,                   -- app-generated message id (feedback/deletion)
    feedback        TEXT CHECK (feedback IN ('up', 'down')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Idempotent upgrades for existing databases (pre-feedback schema):
ALTER TABLE messages ADD COLUMN IF NOT EXISTS mid TEXT;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS feedback TEXT;
CREATE INDEX IF NOT EXISTS idx_messages_mid ON messages (mid);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
    ON messages (conversation_id, created_at);

-- Soft daily quota accounting (one row per chat turn — never per token)
CREATE INDEX IF NOT EXISTS idx_messages_user_day
    ON messages (user_id, created_at DESC);

-- ----------------------------------------------------------------------
-- Usage telemetry for the admin dashboard
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usage_events (
    id         BIGSERIAL PRIMARY KEY,
    user_id    TEXT REFERENCES users(id) ON DELETE SET NULL,
    provider   TEXT NOT NULL,
    tokens_in  INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_usage_provider_day
    ON usage_events (provider, created_at DESC);

-- ----------------------------------------------------------------------
-- Sessions (revocable auth tokens; JWT jti stored here)
-- ----------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sessions (
    jti        TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked    BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id);

-- Housekeeping: prune expired sessions once a day (set via pg_cron or app job).
-- DELETE FROM sessions WHERE expires_at < now();
