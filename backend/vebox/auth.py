"""Authentication: email/password (scrypt) + GitHub OAuth + compact HS256 JWT.

Design notes:
* Password hashing uses stdlib ``hashlib.scrypt`` (memory-hard, no extra deps).
* Tokens are real JWTs (HS256) built with stdlib ``hmac``/``hashlib`` — no
  third-party crypto needed, constant-time comparisons throughout.
* GitHub OAuth exchanges the code server-side so the client secret never reaches
  the browser.
* Session records live in Neon (``sessions`` table) for revocation.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from .db import Store, UserRecord

log = logging.getLogger("vebox.auth")

GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


class AuthError(Exception):
    """Friendly authentication failure (message safe to show users)."""


# ----------------------------------------------------------------------
# Passwords
# ----------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_hex, digest_hex = stored.split("$")
        if algo != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p),
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


# ----------------------------------------------------------------------
# JWT (HS256, compact)
# ----------------------------------------------------------------------
def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_token(user_id: str, secret: str, ttl_seconds: int, *, role: str = "user") -> str:
    if not secret:
        raise AuthError("Server token secret is not configured.")
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = _b64url(
        json.dumps(
            {
                "sub": user_id,
                "role": role,
                "iat": int(time.time()),
                "exp": int(time.time()) + ttl_seconds,
                "jti": uuid.uuid4().hex,
            }
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode()
    signature = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url(signature)}"


def decode_token(token: str, secret: str) -> dict[str, Any]:
    if not secret:
        raise AuthError("Server token secret is not configured.")
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
    except ValueError:
        raise AuthError("Malformed token.") from None
    signing_input = f"{header_b64}.{payload_b64}".encode()
    expected = hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64url_decode(sig_b64)):
        raise AuthError("Invalid token signature.")
    try:
        claims = json.loads(_b64url_decode(payload_b64))
    except (ValueError, json.JSONDecodeError):
        raise AuthError("Invalid token payload.") from None
    if int(claims.get("exp") or 0) < time.time():
        raise AuthError("Session expired — please sign in again.")
    return claims


# ----------------------------------------------------------------------
# Service
# ----------------------------------------------------------------------
@dataclass
class AuthService:
    store: Store
    jwt_secret: str
    ttl_seconds: int = 7 * 24 * 3600
    github_client_id: str = ""
    github_client_secret: str = ""

    # ------------------------------------------------------------------
    async def register(self, email: str, password: str, display_name: str = "") -> tuple[UserRecord, str]:
        email = (email or "").strip().lower()
        if "@" not in email or len(email) > 254:
            raise AuthError("Please enter a valid email address.")
        if len(password) < 8:
            raise AuthError("Password must be at least 8 characters.")
        if await self.store.get_user_by_email(email):
            raise AuthError("An account with this email already exists.")
        user = UserRecord(
            id=f"user-{uuid.uuid4().hex[:16]}",
            email=email,
            display_name=(display_name or email.split("@")[0])[:60],
            password_hash=hash_password(password),
        )
        await self.store.create_user(user)
        return user, self._issue(user)

    async def login(self, email: str, password: str) -> tuple[UserRecord, str]:
        email = (email or "").strip().lower()
        user = await self.store.get_user_by_email(email)
        if user is None or not user.password_hash or not verify_password(password, user.password_hash):
            # Uniform error: never reveal whether the email exists.
            raise AuthError("Email or password is incorrect.")
        return user, self._issue(user)

    async def github_login(self, code: str) -> tuple[UserRecord, str]:
        if not self.github_client_id or not self.github_client_secret:
            raise AuthError("Sign-in with GitHub is not configured.")
        if not code:
            raise AuthError("Missing GitHub authorization code.")
        async with httpx.AsyncClient(timeout=15.0) as client:
            token_resp = await client.post(
                GITHUB_TOKEN_URL,
                headers={"Accept": "application/json"},
                data={
                    "client_id": self.github_client_id,
                    "client_secret": self.github_client_secret,
                    "code": code,
                },
            )
            if token_resp.status_code != 200:
                raise AuthError("GitHub sign-in failed — please try again.")
            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise AuthError("GitHub sign-in was denied.")
            user_resp = await client.get(
                GITHUB_USER_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/vnd.github+json",
                },
            )
            if user_resp.status_code != 200:
                raise AuthError("Could not read your GitHub profile.")
            gh = user_resp.json()

        github_id = str(gh.get("id"))
        user = await self.store.get_user_by_github(github_id)
        if user is None:
            email = (gh.get("email") or "").lower() or None
            if email:
                existing = await self.store.get_user_by_email(email)
                if existing is not None:
                    existing.github_id = github_id
                    user = existing
            if user is None:
                user = UserRecord(
                    id=f"user-{uuid.uuid4().hex[:16]}",
                    email=email,
                    display_name=(gh.get("name") or gh.get("login") or "Vebox user")[:60],
                    github_id=github_id,
                )
                await self.store.create_user(user)
        return user, self._issue(user)

    # ------------------------------------------------------------------
    def _issue(self, user: UserRecord) -> str:
        return create_token(user.id, self.jwt_secret, self.ttl_seconds, role=user.role)

    def verify(self, token: str) -> dict[str, Any]:
        return decode_token(token, self.jwt_secret)

    async def user_from_token(self, token: str) -> UserRecord:
        claims = self.verify(token)
        user = await self.store.get_user(str(claims.get("sub") or ""))
        if user is None:
            raise AuthError("Session no longer valid.")
        return user
