"""JWT bearer authentication with role-based access (user / admin)."""

from __future__ import annotations

import functools
import time
import uuid
from typing import Annotated, Literal

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import User, session_dependency

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)

Role = Literal["user", "admin"]


class Principal(BaseModel):
    email: str
    role: Role


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


@functools.cache
def _dummy_hash() -> str:
    return hash_password("timing-equalizer")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


def create_access_token(email: str, role: Role, settings: Settings | None = None) -> tuple[str, int]:
    settings = settings or get_settings()
    now = int(time.time())
    claims = {
        "sub": email,
        "role": role,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "nbf": now,
        "exp": now + settings.jwt_ttl_seconds,
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm)
    return token, settings.jwt_ttl_seconds


def decode_token(token: str, settings: Settings | None = None) -> Principal:
    """Validate signature, expiry, issuer and audience; raise 401 on any failure."""
    settings = settings or get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],  # pinned: never trust the token's own "alg"
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    role = claims.get("role")
    if role not in ("user", "admin"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid role claim")
    return Principal(email=claims["sub"], role=role)


async def authenticate(session: AsyncSession, email: str, password: str) -> User | None:
    user = (await session.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
    if user is None:
        # Spend the same time as a real check so response timing does not reveal accounts.
        verify_password(password, _dummy_hash())
        return None
    return user if verify_password(password, user.password_hash) else None


async def current_principal(token: Annotated[str | None, Depends(oauth2_scheme)]) -> Principal:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_token(token)


def require_role(role: Role):
    async def checker(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if role == "admin" and principal.role != "admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin role required")
        return principal

    return checker


async def seed_users(session: AsyncSession, settings: Settings | None = None) -> None:
    """Create the demo accounts if they do not exist yet."""
    settings = settings or get_settings()
    seeds = [
        (settings.demo_user_email, settings.demo_user_password.get_secret_value(), "user"),
        (settings.demo_admin_email, settings.demo_admin_password.get_secret_value(), "admin"),
    ]
    for email, password, role in seeds:
        exists = (await session.execute(select(User.id).where(User.email == email.lower()))).scalar_one_or_none()
        if exists is None:
            session.add(User(email=email.lower(), password_hash=hash_password(password), role=role))
    await session.commit()


SessionDep = Annotated[AsyncSession, Depends(session_dependency)]
PrincipalDep = Annotated[Principal, Depends(current_principal)]
AdminDep = Annotated[Principal, Depends(require_role("admin"))]
