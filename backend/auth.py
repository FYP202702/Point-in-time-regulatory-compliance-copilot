"""Password authentication and role checks for the Compliance Copilot API."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Iterable

from fastapi import Depends, HTTPException, Request

from copilot_data.store import Store, now_iso


ROLES = ("viewer", "analyst", "admin")
ROLE_LEVEL = {"viewer": 1, "analyst": 2, "admin": 3}


@dataclass(frozen=True)
class AuthSettings:
    enabled: bool
    secret: str
    ttl_seconds: int
    bootstrap_username: str | None
    bootstrap_password: str | None
    bootstrap_role: str

    @classmethod
    def from_env(cls) -> "AuthSettings":
        enabled = os.environ.get("COPILOT_AUTH_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
        secret = os.environ.get("COPILOT_AUTH_SECRET", "")
        if enabled and not secret:
            secret = os.environ.get("COPILOT_AUTH_PASSWORD") or ""
        return cls(
            enabled=enabled,
            secret=secret,
            ttl_seconds=int(os.environ.get("COPILOT_AUTH_TOKEN_TTL", "28800")),
            bootstrap_username=os.environ.get("COPILOT_AUTH_BOOTSTRAP_USERNAME"),
            bootstrap_password=os.environ.get("COPILOT_AUTH_BOOTSTRAP_PASSWORD"),
            bootstrap_role=os.environ.get("COPILOT_AUTH_BOOTSTRAP_ROLE", "admin"),
        )


def password_hash(password: str) -> str:
    iterations = 250_000
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${base64.b64encode(digest).decode('ascii')}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_text, salt, digest_text = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_text)
        expected = base64.b64decode(digest_text.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), iterations)
        return hmac.compare_digest(expected, actual)
    except (ValueError, TypeError):
        return False


def normalize_username(username: str) -> str:
    return username.strip().lower()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def create_token(settings: AuthSettings, username: str, role: str) -> str:
    if not settings.secret:
        raise RuntimeError("COPILOT_AUTH_SECRET is required when authentication is enabled")
    payload = {
        "sub": username,
        "role": role,
        "iat": int(time.time()),
        "exp": int(time.time()) + settings.ttl_seconds,
    }
    encoded_payload = b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(settings.secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded_payload}.{b64(signature)}"


def verify_token(settings: AuthSettings, token: str) -> dict:
    if not settings.secret:
        raise HTTPException(503, "Authentication is enabled but COPILOT_AUTH_SECRET is not configured")
    try:
        encoded_payload, encoded_signature = token.split(".", 1)
        expected = hmac.new(
            settings.secret.encode("utf-8"),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        actual = b64decode(encoded_signature)
        if not hmac.compare_digest(expected, actual):
            raise HTTPException(401, "Invalid authentication token")
        payload = json.loads(b64decode(encoded_payload))
        if int(payload["exp"]) < int(time.time()):
            raise HTTPException(401, "Authentication token has expired")
        return payload
    except HTTPException:
        raise
    except (ValueError, KeyError, json.JSONDecodeError):
        raise HTTPException(401, "Invalid authentication token")


def ensure_schema(store: Store, settings: AuthSettings) -> None:
    store.init_schema()
    if not settings.enabled:
        return
    if settings.bootstrap_username and settings.bootstrap_password:
        username = normalize_username(settings.bootstrap_username)
        role = settings.bootstrap_role if settings.bootstrap_role in ROLES else "admin"
        row = store.db.one("SELECT username FROM users WHERE username = ?", (username,))
        if not row:
            now = now_iso()
            store.db.execute(
                "INSERT INTO users(username, password_hash, role, active, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?)",
                (username, password_hash(settings.bootstrap_password), role, 1, now, now),
            )


def get_user(store: Store, username: str) -> dict | None:
    row = store.db.one(
        "SELECT username, role, active, created_at, updated_at FROM users WHERE username = ?",
        (normalize_username(username),),
    )
    return row


def authenticate(store: Store, settings: AuthSettings, username: str, password: str) -> str:
    ensure_schema(store, settings)
    username = normalize_username(username)
    row = store.db.one(
        "SELECT username, password_hash, role, active FROM users WHERE username = ?",
        (username,),
    )
    if not row or not row["active"] or not verify_password(password, row["password_hash"]):
        raise HTTPException(401, "Invalid username or password")
    return create_token(settings, row["username"], row["role"])


def current_user(request: Request) -> dict:
    # Imports are kept inside to avoid a cycle with backend.main.store.
    from .main import settings as app_settings, store as app_store

    auth = AuthSettings.from_env()
    if not auth.enabled:
        return {"username": "anonymous", "role": "admin", "authenticated": False}
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Authentication required")
    payload = verify_token(auth, authorization[7:].strip())
    store = app_store()
    ensure_schema(store, auth)
    user = get_user(store, payload["sub"])
    if not user or not user["active"]:
        raise HTTPException(401, "Account is unavailable")
    return {**user, "authenticated": True}


def require_role(minimum_role: str):
    def dependency(request: Request) -> dict:
        auth = AuthSettings.from_env()
        if not auth.enabled:
            return {"username": "anonymous", "role": "admin", "authenticated": False}
        user = current_user(request)
        if ROLE_LEVEL.get(user["role"], 0) < ROLE_LEVEL[minimum_role]:
            raise HTTPException(403, f"This operation requires the {minimum_role} role")
        return user

    return Depends(dependency)
