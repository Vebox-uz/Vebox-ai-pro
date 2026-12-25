"""Neon PostgreSQL persistence — quota-smart by design.

Lessons baked in (docs/RESEARCH-2026.md §3):
* Free-tier Neon: 100 CU-hours/project/month, 1 GB storage, 5 GB egress,
  scale-to-zero after 5 idle minutes. Connections must be lazy and retry on
  cold starts; writes must be batched and debounced — never per token.
* Message rows are compact (truncated content, summary-only for old turns).
* Soft per-account daily quotas are enforced from a RAM counter that the
  batched usage flush keeps honest.

The module exposes an in-memory implementation with the same interface so the
test-suite (and local dev) runs without a database.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, ClassVar

log = logging.getLogger("vebox.db")

FLUSH_INTERVAL_SECONDS = 5.0
FLUSH_MAX_BATCH = 50
MAX_MESSAGE_CHARS = 8_000


# ----------------------------------------------------------------------
# Data records
# ----------------------------------------------------------------------
@dataclass
class UserRecord:
    id: str
    email: str | None = None
    display_name: str = ""
    github_id: str | None = None
    password_hash: str | None = None
    role: str = "user"
    #: Avatar file name inside <data_dir>/avatars/ (served at /api/avatars/…).
    avatar: str | None = None
    created_at: float = field(default_factory=time.time)


@dataclass
class ConversationRecord:
    id: str
    user_id: str
    title: str = "New chat"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


# ----------------------------------------------------------------------
# Abstract store
# ----------------------------------------------------------------------
class Store:
    """Interface implemented by :class:`InMemoryStore` and :class:`PostgresStore`."""

    # users -----------------------------------------------------------
    async def get_user_by_email(self, email: str) -> UserRecord | None: ...
    async def get_user_by_github(self, github_id: str) -> UserRecord | None: ...
    async def get_user(self, user_id: str) -> UserRecord | None: ...
    async def create_user(self, user: UserRecord) -> UserRecord: ...
    async def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        avatar: str | None = None,
        password_hash: str | None = None,
    ) -> UserRecord | None: ...
    async def delete_user(self, user_id: str) -> bool: ...

    # conversations ----------------------------------------------------
    async def list_conversations(self, user_id: str) -> list[ConversationRecord]: ...
    async def get_conversation(self, conv_id: str) -> ConversationRecord | None: ...
    async def create_conversation(self, user_id: str, title: str) -> ConversationRecord: ...
    async def touch_conversation(self, conv_id: str, title: str | None = None) -> None: ...
    async def rename_conversation(self, conv_id: str, user_id: str, title: str) -> bool: ...
    async def delete_conversation(self, conv_id: str, user_id: str) -> bool: ...

    # messages (batched) ----------------------------------------------
    def enqueue_message(
        self, conv_id: str, user_id: str, role: str, content: str
    ) -> str: ...
    async def get_messages(self, conv_id: str, limit: int = 50) -> list[dict[str, Any]]: ...
    async def set_message_feedback(
        self, message_id: str, user_id: str, value: str | None
    ) -> bool: ...
    async def delete_message(self, message_id: str, user_id: str) -> bool: ...
    async def flush(self) -> int: ...

    # usage / quotas ---------------------------------------------------
    async def count_messages_today(self, user_id: str) -> int: ...
    async def message_counts_by_day(self, user_id: str, days: int = 7) -> list[dict[str, Any]]: ...
    async def user_stats(self, user_id: str) -> dict[str, Any]: ...
    async def record_usage(self, user_id: str, provider: str, tokens_in: int, tokens_out: int) -> None: ...
    async def close(self) -> None: ...


# ----------------------------------------------------------------------
# In-memory implementation (tests / local dev)
# ----------------------------------------------------------------------
@dataclass
class InMemoryStore(Store):
    #: Backend label reported by /health + /ready.
    backend_name: ClassVar[str] = "memory"
    #: True when data survives a Space restart (postgres / bucket file).
    persistent: ClassVar[bool] = False

    users: dict[str, UserRecord] = field(default_factory=dict)
    conversations: dict[str, ConversationRecord] = field(default_factory=dict)
    messages: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    usage: list[dict[str, Any]] = field(default_factory=list)
    _pending: list[dict[str, Any]] = field(default_factory=list)
    _seq: int = 0

    async def get_user_by_email(self, email: str) -> UserRecord | None:
        return next((u for u in self.users.values() if u.email == email), None)

    async def get_user_by_github(self, github_id: str) -> UserRecord | None:
        return next((u for u in self.users.values() if u.github_id == github_id), None)

    async def get_user(self, user_id: str) -> UserRecord | None:
        return self.users.get(user_id)

    async def create_user(self, user: UserRecord) -> UserRecord:
        self.users[user.id] = user
        return user

    async def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        avatar: str | None = None,
        password_hash: str | None = None,
    ) -> UserRecord | None:
        user = self.users.get(user_id)
        if user is None:
            return None
        if display_name is not None:
            user.display_name = display_name
        if avatar is not None:
            user.avatar = avatar or None  # "" removes the avatar
        if password_hash is not None:
            user.password_hash = password_hash
        return user

    async def delete_user(self, user_id: str) -> bool:
        if user_id not in self.users:
            return False
        del self.users[user_id]
        conv_ids = [cid for cid, c in self.conversations.items() if c.user_id == user_id]
        for cid in conv_ids:
            self.conversations.pop(cid, None)
            self.messages.pop(cid, None)
        self.usage = [u for u in self.usage if u.get("user_id") != user_id]
        self._pending = [m for m in self._pending if m["user_id"] != user_id]
        return True

    async def list_conversations(self, user_id: str) -> list[ConversationRecord]:
        convs = [c for c in self.conversations.values() if c.user_id == user_id]
        return sorted(convs, key=lambda c: c.updated_at, reverse=True)

    async def get_conversation(self, conv_id: str) -> ConversationRecord | None:
        return self.conversations.get(conv_id)

    async def create_conversation(self, user_id: str, title: str) -> ConversationRecord:
        self._seq += 1
        conv = ConversationRecord(id=f"conv-{self._seq}", user_id=user_id, title=title[:80])
        self.conversations[conv.id] = conv
        return conv

    async def touch_conversation(self, conv_id: str, title: str | None = None) -> None:
        conv = self.conversations.get(conv_id)
        if conv:
            conv.updated_at = time.time()
            if title:
                conv.title = title[:80]

    async def rename_conversation(self, conv_id: str, user_id: str, title: str) -> bool:
        conv = self.conversations.get(conv_id)
        if conv is None or conv.user_id != user_id:
            return False
        conv.title = title[:80] or conv.title
        conv.updated_at = time.time()
        return True

    async def delete_conversation(self, conv_id: str, user_id: str) -> bool:
        conv = self.conversations.get(conv_id)
        if conv and conv.user_id == user_id:
            del self.conversations[conv_id]
            self.messages.pop(conv_id, None)
            return True
        return False

    def enqueue_message(self, conv_id: str, user_id: str, role: str, content: str) -> str:
        message_id = f"msg-{uuid.uuid4().hex[:12]}"
        self._pending.append(
            {
                "id": message_id,
                "conversation_id": conv_id,
                "user_id": user_id,
                "role": role,
                "content": content[:MAX_MESSAGE_CHARS],
                "feedback": None,
                "ts": time.time(),
            }
        )
        return message_id

    def _find_message(self, message_id: str) -> tuple[str | None, dict[str, Any] | None]:
        for cid, rows in self.messages.items():
            for m in rows:
                if m.get("id") == message_id:
                    return cid, m
        for m in self._pending:
            if m.get("id") == message_id:
                return m["conversation_id"], m
        return None, None

    async def set_message_feedback(
        self, message_id: str, user_id: str, value: str | None
    ) -> bool:
        _, msg = self._find_message(message_id)
        if msg is None or msg.get("user_id") != user_id:
            return False
        msg["feedback"] = value
        return True

    async def delete_message(self, message_id: str, user_id: str) -> bool:
        cid, msg = self._find_message(message_id)
        if msg is None or msg.get("user_id") != user_id:
            return False
        if msg in self._pending:
            self._pending.remove(msg)
            return True
        rows = self.messages.get(cid or "", [])
        if msg in rows:
            rows.remove(msg)
            return True
        return False

    async def get_messages(self, conv_id: str, limit: int = 50) -> list[dict[str, Any]]:
        # Include not-yet-flushed pending messages for instant continuity.
        rows = list(self.messages.get(conv_id, []))
        rows.extend(m for m in self._pending if m["conversation_id"] == conv_id)
        return [
            {
                "id": m.get("id"),
                "role": m["role"],
                "content": m["content"],
                "feedback": m.get("feedback"),
                "ts": m.get("ts"),
            }
            for m in rows[-limit:]
        ]

    async def flush(self) -> int:
        if not self._pending:
            return 0
        batch, self._pending = self._pending, []
        for item in batch:
            self.messages.setdefault(item["conversation_id"], []).append(item)
        return len(batch)

    async def count_messages_today(self, user_id: str) -> int:
        """Count today's *requests* (user turns) — the unit the daily limit uses."""
        cutoff = time.time() - 86_400
        await self.flush()
        n = sum(
            1
            for rows in self.messages.values()
            for m in rows
            if m["user_id"] == user_id and m["role"] == "user" and m["ts"] >= cutoff
        )
        return n

    async def message_counts_by_day(self, user_id: str, days: int = 7) -> list[dict[str, Any]]:
        """Daily message counts for the last ``days`` days (dashboard chart)."""
        await self.flush()
        day = 86_400
        now = time.time()
        counts: dict[str, int] = {}
        for i in range(days):
            counts[time.strftime("%Y-%m-%d", time.localtime(now - (days - 1 - i) * day))] = 0
        for rows in self.messages.values():
            for m in rows:
                if m["user_id"] != user_id or m.get("role") != "user":
                    continue
                key = time.strftime("%Y-%m-%d", time.localtime(m["ts"]))
                if key in counts:
                    counts[key] += 1
        return [{"date": d, "count": c} for d, c in counts.items()]

    async def user_stats(self, user_id: str) -> dict[str, Any]:
        """Aggregate per-account numbers for the personal dashboard."""
        await self.flush()
        user = self.users.get(user_id)
        conversations = [c for c in self.conversations.values() if c.user_id == user_id]
        total_messages = 0
        up = down = 0
        for rows in self.messages.values():
            for m in rows:
                if m.get("user_id") != user_id:
                    continue
                total_messages += 1
                fb = m.get("feedback")
                if fb == "up":
                    up += 1
                elif fb == "down":
                    down += 1
        return {
            "conversations": len(conversations),
            "messages_total": total_messages,
            "feedback_up": up,
            "feedback_down": down,
            "member_since": user.created_at if user else None,
        }

    async def record_usage(self, user_id: str, provider: str, tokens_in: int, tokens_out: int) -> None:
        self.usage.append(
            {
                "user_id": user_id,
                "provider": provider,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "ts": time.time(),
            }
        )

    async def close(self) -> None:
        await self.flush()


# ----------------------------------------------------------------------
# Postgres (Neon) implementation
# ----------------------------------------------------------------------
class PostgresStore(Store):
    """asyncpg-backed store with lazy connect (scale-to-zero tolerant) and batching."""

    backend_name: ClassVar[str] = "postgres"
    persistent: ClassVar[bool] = True

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self._pool: Any = None
        self._pending: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()
        self._flush_task: asyncio.Task | None = None

    # ------------------------------------------------------------------
    async def _conn(self) -> Any:
        if self._pool is None:
            import asyncpg  # noqa: PLC0415 — optional dependency

            pool = await asyncpg.create_pool(
                dsn=self.dsn, min_size=1, max_size=5, command_timeout=20
            )
            await self._apply_schema(pool)
            self._pool = pool
        return self._pool

    async def _apply_schema(self, pool: Any) -> None:
        """Create/upgrade tables from the bundled schema (idempotent).

        Runs once per process on first connect, so a fresh Neon database
        works without a manual SQL step. Every statement in schema.sql is
        ``IF NOT EXISTS`` / ``ADD COLUMN IF NOT EXISTS``, so re-running is safe.
        """
        from pathlib import Path  # noqa: PLC0415

        sql = (Path(__file__).with_name("schema.sql")).read_text(encoding="utf-8")
        async with pool.acquire() as conn:
            # No bind args -> asyncpg uses the simple protocol, which accepts
            # multiple statements in one call.
            await conn.execute(sql)
        log.info("postgres schema ensured")

    async def _execute(self, sql: str, *args: Any) -> str:
        pool = await self._conn()
        async with pool.acquire() as conn:
            return await conn.execute(sql, *args)

    async def _fetch(self, sql: str, *args: Any) -> list[Any]:
        pool = await self._conn()
        async with pool.acquire() as conn:
            return await conn.fetch(sql, *args)

    # ------------------------------------------------------------------
    async def get_user_by_email(self, email: str) -> UserRecord | None:
        rows = await self._fetch(
            "SELECT * FROM users WHERE lower(email) = lower($1) LIMIT 1", email
        )
        return _row_to_user(rows[0]) if rows else None

    async def get_user_by_github(self, github_id: str) -> UserRecord | None:
        rows = await self._fetch(
            "SELECT * FROM users WHERE github_id = $1 LIMIT 1", github_id
        )
        return _row_to_user(rows[0]) if rows else None

    async def get_user(self, user_id: str) -> UserRecord | None:
        rows = await self._fetch("SELECT * FROM users WHERE id = $1 LIMIT 1", user_id)
        return _row_to_user(rows[0]) if rows else None

    async def create_user(self, user: UserRecord) -> UserRecord:
        try:
            await self._execute(
                """
                INSERT INTO users (id, email, display_name, github_id, password_hash, role, avatar, created_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, to_timestamp($8))
                ON CONFLICT (id) DO NOTHING
                """,
                user.id, user.email, user.display_name, user.github_id,
                user.password_hash, user.role, user.avatar, user.created_at,
            )
        except Exception as exc:  # noqa: BLE001 — pre-migration schema (no avatar column)
            log.info("create_user with avatar failed, retrying without: %s", exc)
            await self._execute(
                """
                INSERT INTO users (id, email, display_name, github_id, password_hash, role, created_at)
                VALUES ($1, $2, $3, $4, $5, $6, to_timestamp($7))
                ON CONFLICT (id) DO NOTHING
                """,
                user.id, user.email, user.display_name, user.github_id,
                user.password_hash, user.role, user.created_at,
            )
        return user

    async def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        avatar: str | None = None,
        password_hash: str | None = None,
    ) -> UserRecord | None:
        sets: list[str] = []
        args: list[Any] = []
        if display_name is not None:
            args.append(display_name)
            sets.append(f"display_name = ${len(args)}")
        if avatar is not None:
            args.append(avatar or None)
            sets.append(f"avatar = ${len(args)}")
        if password_hash is not None:
            args.append(password_hash)
            sets.append(f"password_hash = ${len(args)}")
        if sets:
            args.append(user_id)
            try:
                await self._execute(
                    f"UPDATE users SET {', '.join(sets)} WHERE id = ${len(args)}", *args
                )
            except Exception as exc:  # noqa: BLE001 — pre-migration schema
                log.info("update_user failed (avatar column missing?): %s", exc)
                return None
        return await self.get_user(user_id)

    async def delete_user(self, user_id: str) -> bool:
        status = await self._execute("DELETE FROM users WHERE id = $1", user_id)
        return status.endswith("1")

    async def list_conversations(self, user_id: str) -> list[ConversationRecord]:
        rows = await self._fetch(
            "SELECT * FROM conversations WHERE user_id = $1 ORDER BY updated_at DESC LIMIT 200",
            user_id,
        )
        return [
            ConversationRecord(
                id=r["id"], user_id=r["user_id"], title=r["title"],
                created_at=r["created_at"].timestamp(),
                updated_at=r["updated_at"].timestamp(),
            )
            for r in rows
        ]

    async def get_conversation(self, conv_id: str) -> ConversationRecord | None:
        rows = await self._fetch("SELECT * FROM conversations WHERE id = $1", conv_id)
        if not rows:
            return None
        r = rows[0]
        return ConversationRecord(
            id=r["id"], user_id=r["user_id"], title=r["title"],
            created_at=r["created_at"].timestamp(),
            updated_at=r["updated_at"].timestamp(),
        )

    async def create_conversation(self, user_id: str, title: str) -> ConversationRecord:
        import uuid  # noqa: PLC0415

        conv_id = f"conv-{uuid.uuid4().hex[:16]}"
        await self._execute(
            "INSERT INTO conversations (id, user_id, title) VALUES ($1, $2, $3)",
            conv_id, user_id, title[:80],
        )
        return ConversationRecord(id=conv_id, user_id=user_id, title=title[:80])

    async def touch_conversation(self, conv_id: str, title: str | None = None) -> None:
        if title:
            await self._execute(
                "UPDATE conversations SET title = $2, updated_at = now() WHERE id = $1",
                conv_id, title[:80],
            )
        else:
            await self._execute(
                "UPDATE conversations SET updated_at = now() WHERE id = $1", conv_id
            )

    async def rename_conversation(self, conv_id: str, user_id: str, title: str) -> bool:
        status = await self._execute(
            "UPDATE conversations SET title = $3, updated_at = now() WHERE id = $1 AND user_id = $2",
            conv_id, user_id, title[:80],
        )
        return status.endswith("1")

    async def delete_conversation(self, conv_id: str, user_id: str) -> bool:
        status = await self._execute(
            "DELETE FROM conversations WHERE id = $1 AND user_id = $2",
            conv_id, user_id,
        )
        return status.endswith("1")

    # ------------------------------------------------------------------
    # Batched message writes
    # ------------------------------------------------------------------
    def enqueue_message(self, conv_id: str, user_id: str, role: str, content: str) -> str:
        message_id = f"msg-{uuid.uuid4().hex[:12]}"
        self._pending.append(
            {
                "id": message_id,
                "conversation_id": conv_id,
                "user_id": user_id,
                "role": role,
                "content": content[:MAX_MESSAGE_CHARS],
                "feedback": None,
                "ts": time.time(),
            }
        )
        return message_id

    async def set_message_feedback(
        self, message_id: str, user_id: str, value: str | None
    ) -> bool:
        for m in self._pending:
            if m.get("id") == message_id and m.get("user_id") == user_id:
                m["feedback"] = value
                return True
        try:
            status = await self._execute(
                "UPDATE messages SET feedback = $3 WHERE mid = $1 AND user_id = $2",
                message_id, user_id, value,
            )
            return status.endswith("1")
        except Exception as exc:  # noqa: BLE001 — pre-migration schema
            log.info("set_message_feedback failed: %s", exc)
            return False

    async def delete_message(self, message_id: str, user_id: str) -> bool:
        for m in list(self._pending):
            if m.get("id") == message_id and m.get("user_id") == user_id:
                self._pending.remove(m)
                return True
        try:
            status = await self._execute(
                "DELETE FROM messages WHERE mid = $1 AND user_id = $2", message_id, user_id
            )
            return status.endswith("1")
        except Exception as exc:  # noqa: BLE001 — pre-migration schema
            log.info("delete_message failed: %s", exc)
            return False

    async def flush(self) -> int:
        async with self._lock:
            if not self._pending:
                return 0
            batch = self._pending[:FLUSH_MAX_BATCH]
            del self._pending[:FLUSH_MAX_BATCH]
        try:
            pool = await self._conn()
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.executemany(
                        """
                        INSERT INTO messages (conversation_id, user_id, role, content, created_at, mid, feedback)
                        VALUES ($1, $2, $3, $4, to_timestamp($5), $6, $7)
                        """,
                        [
                            (m["conversation_id"], m["user_id"], m["role"], m["content"], m["ts"],
                             m.get("id"), m.get("feedback"))
                            for m in batch
                        ],
                    )
                    await conn.executemany(
                        """
                        UPDATE conversations SET updated_at = now(), title = CASE
                            WHEN $2::text <> '' THEN left($2, 80) ELSE title END
                        WHERE id = $1
                        """,
                        [(m["conversation_id"], "" if m["role"] != "user" else m["content"][:60])
                         for m in batch],
                    )
            return len(batch)
        except Exception as exc:  # noqa: BLE001 — never lose the request over logging
            log.warning("message flush failed (will retry): %s", exc)
            async with self._lock:
                self._pending[:0] = batch
            return 0

    async def get_messages(self, conv_id: str, limit: int = 50) -> list[dict[str, Any]]:
        # Pending (unflushed) rows first for instant continuity.
        pending = [
            {
                "id": m.get("id"),
                "role": m["role"],
                "content": m["content"],
                "feedback": m.get("feedback"),
                "ts": m.get("ts"),
            }
            for m in self._pending
            if m["conversation_id"] == conv_id
        ]
        try:
            rows = await self._fetch(
                """
                SELECT role, content, mid, feedback, EXTRACT(EPOCH FROM created_at) AS ts FROM (
                    SELECT role, content, mid, feedback, created_at FROM messages
                    WHERE conversation_id = $1
                    ORDER BY created_at DESC LIMIT $2
                ) t ORDER BY created_at ASC
                """,
                conv_id, limit,
            )
        except Exception:  # noqa: BLE001 — pre-migration schema (no mid/feedback columns)
            rows = await self._fetch(
                """
                SELECT role, content, NULL AS mid, NULL AS feedback,
                       EXTRACT(EPOCH FROM created_at) AS ts FROM (
                    SELECT role, content, created_at FROM messages
                    WHERE conversation_id = $1
                    ORDER BY created_at DESC LIMIT $2
                ) t ORDER BY created_at ASC
                """,
                conv_id, limit,
            )
        stored = [
            {
                "id": r["mid"],
                "role": r["role"],
                "content": r["content"],
                "feedback": r["feedback"],
                "ts": float(r["ts"]) if r["ts"] is not None else None,
            }
            for r in rows
        ]
        merged = stored + pending
        return merged[-limit:]

    async def count_messages_today(self, user_id: str) -> int:
        """Count today's *requests* (user turns) — the unit the daily limit uses."""
        await self.flush()
        rows = await self._fetch(
            """
            SELECT count(*)::int AS n FROM messages
            WHERE user_id = $1 AND role = 'user' AND created_at > now() - interval '1 day'
            """,
            user_id,
        )
        return int(rows[0]["n"]) if rows else 0

    async def message_counts_by_day(self, user_id: str, days: int = 7) -> list[dict[str, Any]]:
        await self.flush()
        try:
            rows = await self._fetch(
                """
                SELECT to_char(created_at, 'YYYY-MM-DD') AS day, count(*)::int AS n
                FROM messages
                WHERE user_id = $1 AND role = 'user'
                  AND created_at > now() - ($2 || ' days')::interval
                GROUP BY day ORDER BY day
                """,
                user_id, str(days),
            )
            by_day = {r["day"]: int(r["n"]) for r in rows}
        except Exception as exc:  # noqa: BLE001 — dashboard must never 500
            log.info("message_counts_by_day failed: %s", exc)
            by_day = {}
        out: list[dict[str, Any]] = []
        now = time.time()
        for i in range(days):
            key = time.strftime("%Y-%m-%d", time.localtime(now - (days - 1 - i) * 86_400))
            out.append({"date": key, "count": by_day.get(key, 0)})
        return out

    async def user_stats(self, user_id: str) -> dict[str, Any]:
        await self.flush()
        user = await self.get_user(user_id)
        conv_rows = await self._fetch(
            "SELECT count(*)::int AS n FROM conversations WHERE user_id = $1", user_id
        )
        msg_rows = await self._fetch(
            "SELECT count(*)::int AS n FROM messages WHERE user_id = $1", user_id
        )
        up = down = 0
        try:
            fb_rows = await self._fetch(
                "SELECT feedback, count(*)::int AS n FROM messages "
                "WHERE user_id = $1 AND feedback IS NOT NULL GROUP BY feedback",
                user_id,
            )
            for r in fb_rows:
                if r["feedback"] == "up":
                    up = int(r["n"])
                elif r["feedback"] == "down":
                    down = int(r["n"])
        except Exception as exc:  # noqa: BLE001 — pre-migration schema
            log.info("feedback stats skipped: %s", exc)
        return {
            "conversations": int(conv_rows[0]["n"]) if conv_rows else 0,
            "messages_total": int(msg_rows[0]["n"]) if msg_rows else 0,
            "feedback_up": up,
            "feedback_down": down,
            "member_since": user.created_at if user else None,
        }

    async def record_usage(self, user_id: str, provider: str, tokens_in: int, tokens_out: int) -> None:
        try:
            await self._execute(
                """
                INSERT INTO usage_events (user_id, provider, tokens_in, tokens_out, created_at)
                VALUES ($1, $2, $3, $4, now())
                """,
                user_id, provider, tokens_in, tokens_out,
            )
        except Exception as exc:  # noqa: BLE001 — telemetry must never break chat
            log.info("usage write skipped: %s", exc)

    async def close(self) -> None:
        await self.flush()
        if self._pool is not None:
            await self._pool.close()
            self._pool = None


def _row_to_user(row: Any) -> UserRecord:
    keys = row.keys() if hasattr(row, "keys") else ()
    return UserRecord(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"] or "",
        github_id=row["github_id"],
        password_hash=row["password_hash"],
        role=row["role"] or "user",
        avatar=(row["avatar"] if "avatar" in keys else None),
        created_at=row["created_at"].timestamp(),
    )


# ----------------------------------------------------------------------
# Debounced flush loop
# ----------------------------------------------------------------------
class BatchWriter:
    """Background task flushing the store every ``interval`` seconds (debounce)."""

    def __init__(self, store: Store, interval: float = FLUSH_INTERVAL_SECONDS) -> None:
        self.store = store
        self.interval = interval
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self.interval)
                flushed = await self.store.flush()
                if flushed:
                    log.debug("flushed %s messages", flushed)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("flush loop error: %s", exc)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.store.flush()


# ----------------------------------------------------------------------
# File-backed store on the HF Storage Bucket mount (/data)
# ----------------------------------------------------------------------
class FileStore(InMemoryStore):
    """In-memory store persisted to a JSON snapshot inside ``data_dir``.

    On HF Spaces ``data_dir`` is the Storage Bucket mount (``/data``), so
    users / conversations / messages survive restarts, sleep and rebuilds —
    unlike the plain in-memory store. Locally it is just ``./data``.

    Writes are debounced through the same :class:`BatchWriter` flush loop as
    Postgres (every 5 s) plus an immediate persist on user creation, and every
    persist is atomic (tmp + fsync + rename, see :mod:`vebox.storage`), so a
    crash mid-write never corrupts the snapshot. A single Space runs a single
    engine process, so a process-local lock is sufficient here.
    """

    backend_name: ClassVar[str] = "file"
    persistent: ClassVar[bool] = True

    def __init__(self, data_dir: Any, filename: str = "vebox-data.json") -> None:
        from pathlib import Path  # noqa: PLC0415

        from vebox.storage import atomic_write_json, read_json  # noqa: PLC0415

        self._atomic_write_json = atomic_write_json
        self.data_dir = Path(data_dir)
        self.filename = filename
        self.file_path = self.data_dir / filename
        self._dirty = False
        super().__init__()
        #: Legacy accounts found in an old snapshot, waiting to be moved to
        #: Postgres. They are the ONLY accounts this file ever holds, and only
        #: until the migration succeeds (see HybridStore.prepare).
        self.pending_users: list[UserRecord] = []
        #: Standalone file mode (no DATABASE_URL) keeps accounts here. In the
        #: hybrid layout HybridStore switches this off: accounts go to Postgres.
        self.persist_accounts = True
        self._restore(read_json(self.file_path))

    # -- snapshot ------------------------------------------------------
    def _snapshot(self) -> dict[str, Any]:
        return {
            "version": 1,
            "users": [
                {
                    "id": u.id, "email": u.email, "display_name": u.display_name,
                    "github_id": u.github_id, "password_hash": u.password_hash,
                    "role": u.role, "avatar": u.avatar, "created_at": u.created_at,
                }
                for u in (self.users.values() if self.persist_accounts else self.pending_users)
            ],
            "conversations": [
                {
                    "id": c.id, "user_id": c.user_id, "title": c.title,
                    "created_at": c.created_at, "updated_at": c.updated_at,
                }
                for c in self.conversations.values()
            ],
            "messages": self.messages,
            "usage": self.usage,
            "seq": self._seq,
        }

    def _restore(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        for u in data.get("users", []):
            try:
                self.users[u["id"]] = UserRecord(**u)
            except (KeyError, TypeError):
                continue
        for c in data.get("conversations", []):
            try:
                self.conversations[c["id"]] = ConversationRecord(**c)
            except (KeyError, TypeError):
                continue
        if isinstance(data.get("messages"), dict):
            self.messages = data["messages"]
        if isinstance(data.get("usage"), list):
            self.usage = data["usage"]
        self._seq = int(data.get("seq") or 0)

    def _persist(self) -> bool:
        """Atomically write the snapshot; never raise into the request path."""
        try:
            self._atomic_write_json(self.file_path, self._snapshot())
            self._dirty = False
            return True
        except OSError as exc:
            log.warning("file store persist failed (will retry): %s", exc)
            return False

    async def purge_user(self, user_id: str) -> None:
        """Drop a user's chats, messages and usage (accounts are in Postgres)."""
        conv_ids = [cid for cid, c in self.conversations.items() if c.user_id == user_id]
        for cid in conv_ids:
            self.conversations.pop(cid, None)
            self.messages.pop(cid, None)
        self.usage = [u for u in self.usage if u.get("user_id") != user_id]
        self._pending = [m for m in self._pending if m["user_id"] != user_id]
        self._dirty = True
        self._persist()

    # -- mutators mark the snapshot dirty ------------------------------
    async def create_user(self, user: UserRecord) -> UserRecord:
        await super().create_user(user)
        self._dirty = True
        self._persist()  # accounts are critical — persist immediately
        return user

    async def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        avatar: str | None = None,
        password_hash: str | None = None,
    ) -> UserRecord | None:
        user = await super().update_user(
            user_id, display_name=display_name, avatar=avatar, password_hash=password_hash
        )
        if user is not None:
            self._dirty = True
            self._persist()  # account changes are critical — persist immediately
        return user

    async def delete_user(self, user_id: str) -> bool:
        deleted = await super().delete_user(user_id)
        if deleted:
            self._dirty = True
            self._persist()  # deletions are critical — persist immediately
        return deleted

    async def create_conversation(self, user_id: str, title: str) -> ConversationRecord:
        conv = await super().create_conversation(user_id, title)
        self._dirty = True
        return conv

    async def touch_conversation(self, conv_id: str, title: str | None = None) -> None:
        await super().touch_conversation(conv_id, title)
        self._dirty = True

    async def delete_conversation(self, conv_id: str, user_id: str) -> bool:
        deleted = await super().delete_conversation(conv_id, user_id)
        if deleted:
            self._dirty = True
        return deleted

    async def rename_conversation(self, conv_id: str, user_id: str, title: str) -> bool:
        renamed = await super().rename_conversation(conv_id, user_id, title)
        if renamed:
            self._dirty = True
        return renamed

    async def set_message_feedback(
        self, message_id: str, user_id: str, value: str | None
    ) -> bool:
        ok = await super().set_message_feedback(message_id, user_id, value)
        if ok:
            self._dirty = True
            self._persist()  # explicit user action — persist immediately
        return ok

    async def delete_message(self, message_id: str, user_id: str) -> bool:
        ok = await super().delete_message(message_id, user_id)
        if ok:
            self._dirty = True
            self._persist()
        return ok

    async def record_usage(self, user_id: str, provider: str, tokens_in: int, tokens_out: int) -> None:
        await super().record_usage(user_id, provider, tokens_in, tokens_out)
        self._dirty = True

    async def flush(self) -> int:
        flushed = await super().flush()
        if flushed or self._dirty:
            self._persist()
        return flushed

    async def close(self) -> None:
        await self.flush()
        self._persist()


class HybridStore:
    """Accounts in Postgres; chats, messages, usage and avatars in ``data_dir``.

    * Accounts (users table: email, GitHub id, password hash, role, avatar
      filename) live in Neon Postgres — the source of truth for sign-in.
    * Conversations, messages, feedback, usage and the avatar image files live
      in the file store under ``data_dir`` (``/data`` = HF Storage Bucket).
    * Any legacy accounts still in an old ``/data`` snapshot are moved into
      Postgres once (:meth:`prepare`); the snapshot never holds accounts again.

    Every method that is not an account method is forwarded to the file store,
    so the rest of the engine keeps using the regular :class:`Store` API.
    """

    backend_name = "postgres+file"
    persistent = True

    def __init__(self, dsn: str, data_dir: Any) -> None:
        self.accounts = PostgresStore(dsn)
        self.content = FileStore(data_dir)
        self.content.persist_accounts = False
        self.content.pending_users = list(self.content.users.values())
        self.content.users.clear()

    # -- startup -------------------------------------------------------
    async def prepare(self) -> None:
        """Move legacy accounts to Postgres. Never raises (DB may be asleep)."""
        pending = list(self.content.pending_users)
        moved = 0
        for user in pending:
            try:
                if await self.accounts.get_user(user.id) is None and (
                    not user.email or await self.accounts.get_user_by_email(user.email) is None
                ):
                    await self.accounts.create_user(user)
                self.content.pending_users.remove(user)
                moved += 1
            except Exception as exc:  # noqa: BLE001 — retry on next start
                log.warning("legacy account migration paused: %s", exc)
                break
        if pending:
            log.info("legacy accounts migrated to Postgres: %d/%d", moved, len(pending))
            self.content._dirty = True
            self.content._persist()

    # -- accounts (Postgres) -------------------------------------------
    async def get_user_by_email(self, email: str) -> UserRecord | None:
        return await self.accounts.get_user_by_email(email)

    async def get_user_by_github(self, github_id: str) -> UserRecord | None:
        return await self.accounts.get_user_by_github(github_id)

    async def get_user(self, user_id: str) -> UserRecord | None:
        return await self.accounts.get_user(user_id)

    async def create_user(self, user: UserRecord) -> UserRecord:
        return await self.accounts.create_user(user)

    async def update_user(self, user_id: str, **fields: Any) -> UserRecord | None:
        return await self.accounts.update_user(user_id, **fields)

    async def delete_user(self, user_id: str) -> bool:
        deleted = await self.accounts.delete_user(user_id)
        if deleted:
            await self.content.purge_user(user_id)
        return deleted

    async def user_stats(self, user_id: str) -> dict[str, Any]:
        stats = await self.content.user_stats(user_id)
        user = await self.accounts.get_user(user_id)
        stats["member_since"] = user.created_at if user else None
        return stats

    async def close(self) -> None:
        await self.accounts.close()
        await self.content.close()

    # -- everything else (chats, messages, usage, feedback) -> file store
    def __getattr__(self, name: str) -> Any:
        return getattr(self.content, name)


def make_store(database_url: str, data_dir: Any = None) -> Store:
    """Pick the store implementation from the environment.

    Priority: Neon Postgres (``DATABASE_URL``) → HF Storage Bucket file
    store (``data_dir``, i.e. ``/data`` on Spaces) → in-memory (dev/tests).
    The file store is only used when ``data_dir`` is explicitly given *and*
    writable, so unit tests calling ``make_store(url)`` stay hermetic.
    """
    if database_url:
        if database_url.startswith("postgres"):
            if data_dir:
                from vebox.storage import is_writable, resolve_data_dir  # noqa: PLC0415

                if is_writable(resolve_data_dir(str(data_dir))):
                    return HybridStore(database_url, resolve_data_dir(str(data_dir)))
            return PostgresStore(database_url)
        # Allow JSON blobs for hermetic local runs.
        try:
            data = json.loads(database_url)
            store = InMemoryStore()
            for u in data.get("users", []):
                store.users[u["id"]] = UserRecord(**u)
            return store
        except (json.JSONDecodeError, TypeError, KeyError):
            pass
    if data_dir:
        from vebox.storage import is_writable, resolve_data_dir  # noqa: PLC0415

        resolved = resolve_data_dir(str(data_dir))
        if is_writable(resolved):
            log.info("file store on %s (HF bucket mount: %s)", resolved, resolved.as_posix() == "/data")
            return FileStore(resolved)
        log.warning("data dir %s not writable — falling back to in-memory store", resolved)
    return InMemoryStore()
