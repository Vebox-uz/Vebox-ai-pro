"""Accounts in Postgres, chats/avatars in the data dir (HybridStore)."""

import asyncio
import json

from vebox.db import HybridStore, InMemoryStore, UserRecord


def _seed_legacy(tmp_path):
    """An old /data snapshot that still holds accounts (pre-hybrid layout)."""
    snap = {
        "version": 1,
        "users": [
            {
                "id": "u1", "email": "a@x.uz", "display_name": "Ann", "github_id": None,
                "password_hash": "scrypt$x", "role": "user", "avatar": "u1.png",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ],
        "conversations": [],
        "messages": {},
        "usage": [],
        "seq": 0,
    }
    (tmp_path / "vebox-data.json").write_text(json.dumps(snap), encoding="utf-8")


def _hybrid(tmp_path):
    h = HybridStore("postgresql://unused", tmp_path)
    h.accounts = InMemoryStore()  # stands in for Neon in unit tests
    return h


def test_legacy_accounts_move_to_accounts_and_leave_the_file(tmp_path):
    _seed_legacy(tmp_path)

    async def run():
        h = _hybrid(tmp_path)
        assert [u.id for u in h.content.pending_users] == ["u1"]
        await h.prepare()
        assert (await h.get_user("u1")).email == "a@x.uz"
        assert h.content.pending_users == []

    asyncio.run(run())
    data = json.loads((tmp_path / "vebox-data.json").read_text(encoding="utf-8"))
    assert data["users"] == []  # no accounts left in /data


def test_chats_stay_in_data_dir_and_delete_user_purges_them(tmp_path):
    _seed_legacy(tmp_path)

    async def run():
        h = _hybrid(tmp_path)
        await h.prepare()
        conv = await h.create_conversation("u1", "Hello")
        assert (await h.get_conversation(conv.id)) is not None
        assert await h.delete_user("u1") is True
        assert await h.get_user("u1") is None
        assert await h.get_conversation(conv.id) is None

    asyncio.run(run())
    data = json.loads((tmp_path / "vebox-data.json").read_text(encoding="utf-8"))
    assert data["users"] == [] and data["conversations"] == []


def test_new_account_is_not_written_to_the_file(tmp_path):
    async def run():
        h = _hybrid(tmp_path)
        await h.create_user(
            UserRecord(id="u2", email="b@x.uz", display_name="Bob", password_hash="p",
                       created_at="2026-01-01T00:00:00+00:00")
        )
        assert (await h.get_user_by_email("b@x.uz")).id == "u2"

    asyncio.run(run())
    # Nothing was written to /data at all: the account went to Postgres only.
    snap = tmp_path / "vebox-data.json"
    assert not snap.exists() or json.loads(snap.read_text(encoding="utf-8"))["users"] == []
