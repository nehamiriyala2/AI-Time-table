from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import Principal, create_access_token, get_session, get_settings, require_principal
from ..config import Settings
from . import service
from .models import User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class MeResponse(BaseModel):
    user_id: str
    email: str
    role: str


def _token(settings: Settings, user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(settings, str(user.id), role=user.role, token_version=user.token_version),
        expires_in=settings.access_token_ttl_seconds)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, session: AsyncSession = Depends(get_session),
                settings: Settings = Depends(get_settings)):
    try:
        user = await service.authenticate(session, settings, body.email, body.password)
    except service.AccountLocked as e:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts; try again later",
                            headers={"Retry-After": str(e.retry_after)})
    except service.AuthError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password",
                            headers={"WWW-Authenticate": "Bearer"})
    return _token(settings, user)


@router.get("/me", response_model=MeResponse)
async def me(principal: Principal = Depends(require_principal)):
    return MeResponse(user_id=principal.user_id, email=principal.email, role="principal")


@router.post("/change-password", response_model=TokenResponse)
async def change_password(body: ChangePasswordRequest, principal: Principal = Depends(require_principal),
                          session: AsyncSession = Depends(get_session),
                          settings: Settings = Depends(get_settings)):
    user = (await session.execute(select(User).where(User.id == int(principal.user_id)))).scalar_one()
    if not service.verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Current password is incorrect")
    try:
        await service.set_password(session, user.email, body.new_password)  # bumps token_version
    except service.WeakPassword as e:
        raise HTTPException(422, str(e))
    user = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
    return _token(settings, user)  # all earlier tokens are now rejected
