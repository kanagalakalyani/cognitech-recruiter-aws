"""Staff passwords: hashing, the password rules, and the emailed set-password / reset links.

Hashes use scrypt from the standard library, stored as `scrypt$n$r$p$salt$hash`.
A set-password link carries a fingerprint of the user's current password hash, so it stops
working as soon as any password is set with it (or another link).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re

from sqlalchemy.orm import Session

from .config import get_settings
from .models import User
from .util import _b64, _unb64, now, sign, unsign

_N, _R, _P = 2**14, 8, 1
MIN_LENGTH = 8
MAX_LENGTH = 128
INVITE_TTL = 7 * 24 * 3600
RESET_TTL = 3600


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=64 * 1024 * 1024)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        # Spend the same time as a real check so response times don't reveal which emails exist.
        hash_password(password)
        return False
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), maxmem=64 * 1024 * 1024)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, _unb64(dk))


def password_problem(password: str, email: str = "") -> str | None:
    """The first rule the password breaks, or None if it's fine."""
    if len(password) < MIN_LENGTH:
        return f"Use at least {MIN_LENGTH} characters"
    if len(password) > MAX_LENGTH:
        return f"Use at most {MAX_LENGTH} characters"
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Use at least one letter and one number"
    if email and password.lower() == email.lower():
        return "Don't use your email as your password"
    if len(set(password)) < 4:
        return "That password is too easy to guess"
    return None


def set_password(user: User, password: str) -> None:
    user.password_hash = hash_password(password)
    user.password_changed_at = now()


def _fingerprint(user: User) -> str:
    return hashlib.sha256((user.password_hash or "none").encode()).hexdigest()[:16]


def link_token(user: User, purpose: str) -> str:
    """purpose: 'invite' (first password, 7 days) or 'reset' (forgot password, 1 hour)."""
    ttl = INVITE_TTL if purpose == "invite" else RESET_TTL
    return sign({"t": "pwset", "p": purpose, "uid": user.id, "fp": _fingerprint(user)}, ttl_seconds=ttl)


def link_url(token: str) -> str:
    return f"{get_settings().app_url}/set-password/{token}"


def user_for_link(db: Session, token: str) -> tuple[User, str] | None:
    """The active user a set-password link is for and its purpose, or None if it's invalid, expired or already used."""
    body = unsign(token)
    if not body or body.get("t") != "pwset":
        return None
    u = db.get(User, body.get("uid"))
    if u is None or not u.is_active or not hmac.compare_digest(body.get("fp", ""), _fingerprint(u)):
        return None
    return u, body.get("p", "reset")


def send_link(db: Session, user: User, purpose: str) -> str:
    """Email a set-password link and return it."""
    from .mail import send_email

    url = link_url(link_token(user, purpose))
    app_name = get_settings().app_name
    first = (user.name or "").split(" ")[0] or "there"
    if purpose == "invite":
        subject = f"Set up your {app_name} account"
        text = (
            f"Hi {first},\n\nAn account has been created for you on the {app_name}. "
            f"Sign in with {user.email} after you choose a password here:\n\n{url}\n\n"
            "This link works once and expires in 7 days. If it has expired, ask an admin to send a new one, "
            "or use \"Forgot password\" on the sign-in page."
        )
    else:
        subject = f"Reset your {app_name} password"
        text = (
            f"Hi {first},\n\nWe received a request to reset the password for {user.email}. Choose a new password here:\n\n{url}\n\n"
            "This link works once and expires in 1 hour. If you didn't ask for this, you can ignore this email; "
            "your password won't change."
        )
    send_email(db, user.email, subject, text, kind="system", user_id=user.id, track=False)
    return url
