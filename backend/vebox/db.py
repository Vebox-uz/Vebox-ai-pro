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
from dataclasses import dataclass, field
from typing import Any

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

    # conversations ----------------------------------------------------
    async def list_conversations(self, user_id: str) -> list[ConversationRecord]: ...
    async def get_conversation(self, conv_id: str) -> ConversationRecord | None: ...
    async def create_conversation(self, user_id: str, title: str) -> ConversationRecord: ...
    async def touch_conversation(self, conv_id: str, title: str | None = None) -> None: ...
    async def delete_conversation(self, conv_id: str, user_id: str) -> bool: ...

    # messages (batched) ----------------------------------------------
    def enqueue_message(
        self, conv_id: str, user_id: str, role: str, content: str
    ) -> None: ...
    async def get_messages(self, conv_id: str, limit: int = 50) -> list[dict[str, str]]: ...
    async def flush(self) -> int: ...

    # usage / quotas ---------------------------------------------------
    async def count_messages_today(self, user_id: str) -> int: ...
    async def record_usage(self, user_id: str, provider: str, tokens_in: int, tokens_out: int) -> None: ...
    async def close(self) -> None: ...


# ----------------------------------------------------------------------
# In-memory implementation (tests / local dev)
# ----------------------------------------------------------------------
@dataclass
class InMemoryStore(Store):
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

    async def delete_conversation(self, conv_id: str, user_id: str) -> bool:
        conv = self.conversations.get(conv_id)
        if conv and conv.user_id == user_id:
            del self.conversations[conv_id]
            self.messages.pop(conv_id, None)
            return True
        return False

    def enqueue_message(self, conv_id: str, user_id: str, role: str, content: str) -> None:
        self._pending.append(
            {
                "conversation_id": conv_id,
                "user_id": user_id,
                "role": role,
                "content": content[:MAX_MESSAGE_CHARS],
                "ts": time.time(),
            }
        )

    async def get_messages(self, conv_id: str, limit: int = 50) -> list[dict[str, str]]:
        # Include not-yet-flushed pending messages for instant continuity.
        rows = list(self.messages.get(conv_id, []))
        rows.extend(m for m in self._pending if m["conversation_id"] == conv_id)
        return [{"role": m["role"], "content": m["content"]} for m in rows[-limit:]]

    async def flush(self) -> int:
        if not self._pending:
            return 0
        batch, self._pending = self._pending, []
        for item in batch:
            self.messages.setdefault(item["conversation_id"], []).append(item)
        return len(batch)

    async def count_messages_today(self, user_id: str) -> int:
        cutoff = time.time() - 86_400
        await self.flush()
        n = sum(
            1
            for rows in self.messages.values()
            for m in rows
            if m["user_id"] == user_id and m["ts"] >= cutoff
        )
        return n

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

            self._pool = await asyncpg.create_pool(
                dsn=self.dsn, min_size=1, max_size=5, command_timeout=20
            )
        return self._pool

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

    async def delete_conversation(self, conv_id: str, user_id: str) -> bool:
        status = await self._execute(
            "DELETE FROM conversations WHERE id = $1 AND user_id = $2",
            conv_id, user_id,
        )
        return status.endswith("1")

    # ------------------------------------------------------------------
    # Batched message writes
    # ------------------------------------------------------------------
    def enqueue_message(self, conv_id: str, user_id: str, role: str, content: str) -> None:
        self._pending.append(
            {
                "conversation_id": conv_id,
                "user_id": user_id,
                "role": role,
                "content": content[:MAX_MESSAGE_CHARS],
                "ts": time.time(),
            }
        )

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
                        INSERT INTO messages (conversation_id, user_id, role, content, created_at)
                        VALUES ($1, $2, $3, $4, to_timestamp($5))
                        """,
                        [
                            (m["conversation_id"], m["user_id"], m["role"], m["content"], m["ts"])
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

    async def get_messages(self, conv_id: str, limit: int = 50) -> list[dict[str, str]]:
        # Pending (unflushed) rows first for instant continuity.
        pending = [
            {"role": m["role"], "content": m["content"]}
            for m in self._pending
            if m["conversation_id"] == conv_id
        ]
        rows = await self._fetch(
            """
            SELECT role, content FROM (
                SELECT role, content, created_at FROM messages
                WHERE conversation_id = $1
                ORDER BY created_at DESC LIMIT $2
            ) t ORDER BY created_at ASC
            """,
            conv_id, limit,
        )
        stored = [{"role": r["role"], "content": r["content"]} for r in rows]
        merged = stored + pending
        return merged[-limit:]

    async def count_messages_today(self, user_id: str) -> int:
        await self.flush()
        rows = await self._fetch(
            """
            SELECT count(*)::int AS n FROM messages
            WHERE user_id = $1 AND created_at > now() - interval '1 day'
            """,
            user_id,
        )
        return int(rows[0]["n"]) if rows else 0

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
    return UserRecord(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"] or "",
        github_id=row["github_id"],
        password_hash=row["password_hash"],
        role=row["role"] or "user",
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


def make_store(database_url: str) -> Store:
    """Pick the store implementation from the environment."""
    if database_url:
        if database_url.startswith("postgres"):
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
    return InMemoryStore()
