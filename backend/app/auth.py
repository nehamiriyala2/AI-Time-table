"""JWT access tokens and the principal-only authorisation dependency.

A token is only the *claim* of an identity.  Every protected request also loads the user
from the database and rejects the call when the account is gone/disabled, the role is not
`principal`, or the token's version is stale (password changed / forced logout).
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import AsyncIterator, Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .accounts.models import User
from .config import Settings


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str = ""


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


def create_access_token(settings: Settings, user_id: str, role: str = "principal",
                        ttl: Optional[int] = None, token_version: int = 0) -> str:
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not configured")
    now = int(time.time())
    return jwt.encode(
        {"sub": str(user_id), "role": role, "tv": token_version, "iss": settings.jwt_issuer,
         "iat": now, "exp": now + (settings.access_token_ttl_seconds if ttl is None else ttl),
         "jti": uuid.uuid4().hex},
        settings.jwt_secret, algorithm=settings.jwt_algorithm)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


async def require_principal(request: Request, settings: Settings = Depends(get_settings)) -> Principal:
    header = request.headers.get("Authorization")
    if not header or not header.lower().startswith("bearer "):
        raise _unauthorized("Missing bearer token")
    if not settings.jwt_secret:
        # fail closed rather than accept tokens signed with an empty secret
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Authentication is not configured")
    try:
        claims = jwt.decode(header[7:].strip(), settings.jwt_secret, algorithms=[settings.jwt_algorithm],
                            issuer=settings.jwt_issuer, options={"require": ["exp", "sub", "iss"]})
    except jwt.PyJWTError:
        raise _unauthorized("Invalid or expired token")
    if claims.get("role") != "principal":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Principal role required")
    try:
        uid = int(claims["sub"])
    except (TypeError, ValueError):
        raise _unauthorized("Invalid token subject")
    # short-lived session: a long request (e.g. a multi-minute solve) must not pin a pooled connection
    async with request.app.state.session_factory() as session:
        user = (await session.execute(select(User).where(User.id == uid))).scalar_one_or_none()
    if user is None or not user.is_active or user.token_version != claims.get("tv"):
        raise _unauthorized("Token is no longer valid")
    if user.role != "principal":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Principal role required")
    return Principal(user_id=str(user.id), email=user.email)
