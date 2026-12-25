"""HF Storage Bucket (/data) file store: persistence, atomicity, fallback."""

from __future__ import annotations

import json

import pytest

from vebox.config import load_settings
from vebox.db import FileStore, InMemoryStore, UserRecord, make_store
from vebox.storage import (
    atomic_write_json,
    read_json,
    resolve_data_dir,
    storage_info,
)


def test_resolve_data_dir_prefers_explicit(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "env"))
    assert resolve_data_dir(str(tmp_path / "explicit")) == tmp_path / "explicit"
    assert resolve_data_dir() == tmp_path / "env"


def test_atomic_write_json_roundtrip(tmp_path):
    target = tmp_path / "snap.json"
    atomic_write_json(target, {"a": [1, 2, 3]})
    assert read_json(target) == {"a": [1, 2, 3]}
    # No leftover tmp files after a successful atomic write.
    assert [p.name for p in tmp_path.iterdir()] == ["snap.json"]


def test_read_json_missing_and_corrupt(tmp_path):
    assert read_json(tmp_path / "nope.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert read_json(bad) is None


@pytest.mark.asyncio
async def test_file_store_survives_reinstantiation(tmp_path):
    store = FileStore(tmp_path)
    await store.create_user(UserRecord(id="u1", email="a@b.uz", display_name="A"))
    conv = await store.create_conversation("u1", "Salom")
    store.enqueue_message(conv.id, "u1", "user", "hello")
    await store.flush()
    await store.close()

    # A fresh instance (i.e. a Space restart) sees the same data.
    reopened = FileStore(tmp_path)
    user = await reopened.get_user_by_email("a@b.uz")
    assert user is not None and user.id == "u1"
    convs = await reopened.list_conversations("u1")
    assert [c.id for c in convs] == [conv.id]
    messages = await reopened.get_messages(conv.id)
    assert len(messages) == 1
    assert messages[0]["role"] == "user" and messages[0]["content"] == "hello"
    assert messages[0]["id"]  # every message carries an id for feedback/deletion
    assert messages[0]["feedback"] is None
    assert reopened.backend_name == "file" and reopened.persistent is True


@pytest.mark.asyncio
async def test_make_store_uses_file_when_data_dir_given(tmp_path):
    store = make_store("", data_dir=str(tmp_path))
    assert isinstance(store, FileStore)
    await store.create_user(UserRecord(id="u9", email="x@y.uz"))
    snapshot = json.loads((tmp_path / "vebox-data.json").read_text(encoding="utf-8"))
    assert snapshot["users"][0]["email"] == "x@y.uz"


def test_make_store_without_data_dir_stays_in_memory():
    store = make_store("")
    assert isinstance(store, InMemoryStore)
    assert not isinstance(store, FileStore)
    assert store.backend_name == "memory" and store.persistent is False


def test_storage_info_reports_dir(tmp_path):
    info = storage_info(tmp_path)
    assert info["data_dir"] == str(tmp_path)
    assert info["exists"] is True and info["writable"] is True
    assert info["persistent"] is True


def test_load_settings_resolves_data_dir(monkeypatch):
    monkeypatch.setenv("DATA_DIR", "/data")
    assert load_settings().data_dir == "/data"
    monkeypatch.delenv("DATA_DIR", raising=False)
    monkeypatch.delenv("STORAGE_DIR", raising=False)
    # No /data on CI runners → local ./data fallback.
    assert load_settings().data_dir in {"data", "/data"}
