"""Account CRUD, message feedback/deletion, rename and deep-thinking tests."""

from __future__ import annotations

import pytest

from vebox.auth import AuthService, verify_password
from vebox.db import FileStore, InMemoryStore, UserRecord
from vebox.prompts import DEEP_THINK, SYSTEM_PROMPT, build_messages


# ----------------------------------------------------------------------
# Store-level account CRUD
# ----------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_user_display_name_and_avatar():
    store = InMemoryStore()
    await store.create_user(UserRecord(id="u1", email="a@b.uz", display_name="Old"))

    updated = await store.update_user("u1", display_name="New Name", avatar="u1-1.png")
    assert updated is not None
    assert updated.display_name == "New Name"
    assert updated.avatar == "u1-1.png"

    # Empty string removes the avatar.
    updated = await store.update_user("u1", avatar="")
    assert updated is not None and updated.avatar is None

    assert await store.update_user("missing", display_name="X") is None


@pytest.mark.asyncio
async def test_delete_user_removes_everything():
    store = InMemoryStore()
    await store.create_user(UserRecord(id="u1", email="a@b.uz"))
    await store.create_user(UserRecord(id="u2", email="c@d.uz"))
    conv = await store.create_conversation("u1", "Chat")
    store.enqueue_message(conv.id, "u1", "user", "hi")
    other = await store.create_conversation("u2", "Keep")

    assert await store.delete_user("u1") is True
    assert await store.get_user("u1") is None
    assert await store.list_conversations("u1") == []
    assert await store.get_conversation(conv.id) is None
    # The other account is untouched.
    assert [c.id for c in await store.list_conversations("u2")] == [other.id]
    assert await store.delete_user("u1") is False


@pytest.mark.asyncio
async def test_file_store_account_crud_persists(tmp_path):
    store = FileStore(tmp_path)
    await store.create_user(UserRecord(id="u1", email="a@b.uz", display_name="A"))
    await store.update_user("u1", display_name="Renamed", avatar="u1-9.png")
    await store.close()

    reopened = FileStore(tmp_path)
    user = await reopened.get_user("u1")
    assert user is not None
    assert user.display_name == "Renamed" and user.avatar == "u1-9.png"

    assert await reopened.delete_user("u1") is True
    reopened2 = FileStore(tmp_path)
    assert await reopened2.get_user("u1") is None


# ----------------------------------------------------------------------
# Conversations: rename
# ----------------------------------------------------------------------
@pytest.mark.asyncio
async def test_rename_conversation_owner_checked():
    store = InMemoryStore()
    await store.create_user(UserRecord(id="u1"))
    conv = await store.create_conversation("u1", "Old title")

    assert await store.rename_conversation(conv.id, "u1", "New title") is True
    assert (await store.get_conversation(conv.id)).title == "New title"
    # Wrong owner / missing conversation are rejected.
    assert await store.rename_conversation(conv.id, "u2", "Nope") is False
    assert await store.rename_conversation("nope", "u1", "Nope") is False


# ----------------------------------------------------------------------
# Messages: ids, feedback, deletion
# ----------------------------------------------------------------------
@pytest.mark.asyncio
async def test_message_ids_feedback_and_delete():
    store = InMemoryStore()
    await store.create_user(UserRecord(id="u1"))
    conv = await store.create_conversation("u1", "Chat")
    mid = store.enqueue_message(conv.id, "u1", "assistant", "answer")
    await store.flush()

    msgs = await store.get_messages(conv.id)
    assert msgs[0]["id"] == mid and msgs[0]["feedback"] is None

    assert await store.set_message_feedback(mid, "u1", "up") is True
    assert (await store.get_messages(conv.id))[0]["feedback"] == "up"

    # Clearing and owner checks.
    assert await store.set_message_feedback(mid, "u1", None) is True
    assert (await store.get_messages(conv.id))[0]["feedback"] is None
    assert await store.set_message_feedback(mid, "u2", "down") is False
    assert await store.set_message_feedback("missing", "u1", "down") is False

    assert await store.delete_message(mid, "u2") is False
    assert await store.delete_message(mid, "u1") is True
    assert await store.get_messages(conv.id) == []


@pytest.mark.asyncio
async def test_feedback_persists_in_file_store(tmp_path):
    store = FileStore(tmp_path)
    await store.create_user(UserRecord(id="u1"))
    conv = await store.create_conversation("u1", "Chat")
    mid = store.enqueue_message(conv.id, "u1", "assistant", "answer")
    await store.flush()
    await store.set_message_feedback(mid, "u1", "down")
    await store.close()

    reopened = FileStore(tmp_path)
    msgs = await reopened.get_messages(conv.id)
    assert msgs[0]["feedback"] == "down"


# ----------------------------------------------------------------------
# Password change
# ----------------------------------------------------------------------
@pytest.mark.asyncio
async def test_change_password_roundtrip():
    store = InMemoryStore()
    auth = AuthService(store=store, jwt_secret="secret")
    user, _ = await auth.register("a@b.uz", "oldpassword1", "A")

    from vebox.auth import hash_password

    await store.update_user(user.id, password_hash=hash_password("newpassword9"))
    refreshed = await store.get_user(user.id)
    assert refreshed is not None and refreshed.password_hash is not None
    assert verify_password("newpassword9", refreshed.password_hash)
    assert not verify_password("oldpassword1", refreshed.password_hash)


# ----------------------------------------------------------------------
# Deep-thinking prompt
# ----------------------------------------------------------------------
def test_build_messages_think_flag():
    plain = build_messages([], "hello")
    deep = build_messages([], "hello", think=True)
    assert plain[0]["content"].startswith(SYSTEM_PROMPT)
    assert DEEP_THINK not in plain[0]["content"]
    assert DEEP_THINK in deep[0]["content"]
    # The rest of the conversation is identical.
    assert plain[1:] == deep[1:]
