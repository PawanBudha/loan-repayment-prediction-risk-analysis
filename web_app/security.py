"""
Security utilities — Password hashing, strength validation, CSRF protection,
constant-time secret verification, email/username validation, and rate limiting.
"""

from __future__ import annotations

import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from flask import session
from werkzeug.security import check_password_hash, generate_password_hash

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(plain_password: str) -> str:
    return generate_password_hash(plain_password, method="scrypt")


def verify_password(password_hash: str, candidate_password: str) -> bool:
    if not password_hash or not candidate_password:
        return False
    return check_password_hash(password_hash, candidate_password)


def validate_password_strength(password: str) -> str | None:
    """Return an error message if password does not meet strength rules, else None."""
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be fewer than 128 characters."
    if not re.search(r"[A-Z]", password):
        return "Password must include at least one uppercase letter (A-Z)."
    if not re.search(r"[a-z]", password):
        return "Password must include at least one lowercase letter (a-z)."
    if not re.search(r"\d", password):
        return "Password must include at least one number (0-9)."
    if not re.search(r"[^A-Za-z0-9]", password):
        return "Password must include at least one special character (!@#$%...)."
    return None


def validate_username(username: str) -> str | None:
    if not USERNAME_RE.match(username or ""):
        return "Username must be 3–32 characters and contain only letters, numbers, '_', '.', or '-'."
    return None


def validate_email(email: str) -> str | None:
    if not email or len(email) > 120 or not EMAIL_RE.match(email):
        return "Please enter a valid email address."
    return None


def verify_secret_key(provided: str, expected: str) -> bool:
    """Timing-attack safe constant-time comparison for .env secrets."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.strip().encode("utf-8"), expected.strip().encode("utf-8"))


def get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def verify_csrf_token(submitted_token: str | None) -> bool:
    session_token = session.get("csrf_token")
    if not session_token or not submitted_token:
        return False
    return hmac.compare_digest(session_token.encode("utf-8"), str(submitted_token).encode("utf-8"))


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter per action and key."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def is_limited(self, bucket: str, max_attempts: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._hits[bucket]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_attempts:
                retry_after = max(1, int(q[0] + window_seconds - now))
                return True, retry_after
            return False, 0

    def record_attempt(self, bucket: str, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._hits[bucket]
            while q and q[0] <= cutoff:
                q.popleft()
            q.append(now)

    def reset(self, bucket: str | None = None) -> None:
        with self._lock:
            if bucket is None:
                self._hits.clear()
            else:
                self._hits.pop(bucket, None)


def sanitize_csv_cell(value: object) -> str:
    """Prevent CSV formula injection (=, +, -, @) when exporting history."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text
