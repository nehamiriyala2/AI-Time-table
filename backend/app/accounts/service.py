"""Password hashing, login with lockout, and principal provisioning."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from .models import User

log = logging.getLogger("accounts")

MIN_PASSWORD_LEN = 12
_hasher = PasswordHasher()  # Argon2id with the library's current recommended parameters
# a real hash, computed once, verified against when the email is unknown so response time does not
# reveal whether an account exists
_DUMMY_HASH = _hasher.hash("timing-equalisation-not-a-real-password")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    """Invalid credentials (deliberately generic)."""


class AccountLocked(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Account temporarily locked")
        self.retry_after = retry_after


class AccountExists(Exception):
    pass


class WeakPassword(ValueError):
    pass


def normalize_email(email: str) -> str:
    e = email.strip().lower()
    if not _EMAIL_RE.match(e) or len(e) > 254:
        raise ValueError("Invalid email address")
    return e


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LEN:
        raise WeakPassword(f"Password must be at least {MIN_PASSWORD_LEN} characters")
    if len(password) > 256:
        raise WeakPassword("Password is too long")
    if password.strip() != password or len(set(password)) < 5:
        raise WeakPassword("Password must not start/end with whitespace or be trivially repetitive")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hash_: str, password: str) -> bool:
    try:
        return _hasher.verify(hash_, password)
    except (VerificationError, InvalidHashError):
        return False


async def create_principal(session: AsyncSession, email: str, password: str) -> User:
    email = normalize_email(email)
    check_password_policy(password)
    user = User(email=email, password_hash=hash_password(password), role="principal")
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AccountExists(f"A user with email {email} already exists")
    return user


async def set_password(session: AsyncSession, email: str, new_password: str) -> None:
    check_password_policy(new_password)
    res = await session.execute(
        update(User).where(User.email == normalize_email(email))
        .values(password_hash=hash_password(new_password), token_version=User.token_version + 1,
                failed_login_count=0, locked_until=None))
    if res.rowcount == 0:
        await session.rollback()
        raise LookupError("No such user")
    await session.commit()


async def authenticate(session: AsyncSession, settings: Settings, email: str, password: str) -> User:
    now = datetime.now(timezone.utc)
    try:
        email = normalize_email(email)
    except ValueError:
        verify_password(_DUMMY_HASH, password)
        raise AuthError()
    user: Optional[User] = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        verify_password(_DUMMY_HASH, password)
        raise AuthError()
    locked_until = user.locked_until
    if locked_until is not None and locked_until.tzinfo is None:  # SQLite hands back naive datetimes
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    if locked_until is not None and locked_until > now:
        raise AccountLocked(int((locked_until - now).total_seconds()) + 1)
    if not user.is_active or not verify_password(user.password_hash, password):
        # atomic increment so concurrent guesses cannot dodge the counter
        res = await session.execute(
            update(User).where(User.id == user.id).values(failed_login_count=User.failed_login_count + 1)
            .returning(User.failed_login_count))
        count = res.scalar_one()
        if count >= settings.login_max_failures:
            await session.execute(update(User).where(User.id == user.id).values(
                locked_until=now + timedelta(seconds=settings.login_lockout_seconds), failed_login_count=0))
            log.warning("account %s locked after repeated failures", user.id)
        await session.commit()
        raise AuthError()
    values = {"failed_login_count": 0, "locked_until": None, "last_login_at": now}
    if _hasher.check_needs_rehash(user.password_hash):
        values["password_hash"] = hash_password(password)
    await session.execute(update(User).where(User.id == user.id).values(**values))
    await session.commit()
    return user
