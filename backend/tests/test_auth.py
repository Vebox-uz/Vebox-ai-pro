"""Auth: password hashing, JWT integrity, service flows (offline store)."""

from __future__ import annotations

import time

import pytest

from vebox.auth import (
    AuthError,
    AuthService,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from vebox.db import InMemoryStore


def test_password_hash_roundtrip():
    stored = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", stored)
    assert not verify_password("wrong password", stored)
    assert stored != hash_password("correct horse battery staple")  # unique salts


def test_password_hash_rejects_malformed_input():
    assert not verify_password("x", "not-a-hash")
    assert not verify_password("x", "")


def test_jwt_roundtrip_and_tamper_detection():
    token = create_token("user-abc", "secret", ttl_seconds=60, role="user")
    claims = decode_token(token, "secret")
    assert claims["sub"] == "user-abc"
    assert claims["role"] == "user"

    with pytest.raises(AuthError):
        decode_token(token, "wrong-secret")
    with pytest.raises(AuthError):
        decode_token(token + "x", "secret")
    with pytest.raises(AuthError):
        decode_token("garbage", "secret")


def test_jwt_expiry():
    token = create_token("u", "secret", ttl_seconds=0)
    time.sleep(0.01)
    with pytest.raises(AuthError, match="expired"):
        decode_token(token, "secret")


@pytest.mark.asyncio
async def test_register_login_and_me():
    auth = AuthService(store=InMemoryStore(), jwt_secret="s3cret")
    user, token = await auth.register("Friend@Vebox.uz", "longenough1", "Friend")
    assert user.email == "friend@vebox.uz"
    claims = auth.verify(token)
    assert claims["sub"] == user.id

    # Duplicate registration is rejected.
    with pytest.raises(AuthError, match="already exists"):
        await auth.register("friend@vebox.uz", "longenough1")

    # Correct credentials succeed; wrong ones fail with a uniform error.
    logged_in, token2 = await auth.login("friend@vebox.uz", "longenough1")
    assert logged_in.id == user.id
    with pytest.raises(AuthError, match="incorrect"):
        await auth.login("friend@vebox.uz", "wrong-password1")
    with pytest.raises(AuthError, match="incorrect"):
        await auth.login("nobody@vebox.uz", "longenough1")

    fetched = await auth.user_from_token(token2)
    assert fetched.id == user.id


@pytest.mark.asyncio
async def test_register_validates_input():
    auth = AuthService(store=InMemoryStore(), jwt_secret="s")
    with pytest.raises(AuthError, match="valid email"):
        await auth.register("not-an-email", "longenough1")
    with pytest.raises(AuthError, match="8 characters"):
        await auth.register("a@b.uz", "short")
