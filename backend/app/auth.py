"""Sign-in and permissions. Passwords are argon2-hashed; the API issues short-lived signed
tokens that the dashboard sends in the Authorization header (no cookies, so no CSRF)."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record
from app.db import get_db
from app.models import Role, TeamMember
from app.settings import get_settings

_hasher = PasswordHasher()
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except VerificationError:
        return False


def issue_token(member: TeamMember) -> tuple[str, datetime]:
    s = get_settings()
    expires = datetime.now(UTC) + timedelta(hours=s.token_hours)
    token = jwt.encode(
        {"sub": str(member.id), "role": member.role, "exp": expires, "iss": "estara"},
        s.session_secret.get_secret_value(),
        ALGORITHM,
    )
    return token, expires


@dataclass
class CurrentUser:
    member: TeamMember
    permissions: set[str]

    @property
    def label(self) -> str:
        return f"{self.member.full_name} <{self.member.email}>"

    def can(self, permission: str) -> bool:
        return permission in self.permissions


async def current_user(
    request: Request, db: Annotated[AsyncSession, Depends(get_db)]
) -> CurrentUser:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    try:
        claims = jwt.decode(
            header[7:],
            get_settings().session_secret.get_secret_value(),
            algorithms=[ALGORITHM],
            issuer="estara",
        )
        member_id = uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Session expired, sign in again"
        ) from None
    member = await db.get(TeamMember, member_id)
    if member is None or not member.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not active")
    role = await db.get(Role, member.role)
    return CurrentUser(member, set(role.permissions if role else []))


def require(permission: str):  # noqa: ANN201
    async def check(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
        if not user.can(permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role cannot do this")
        return user

    check.permission = permission  # type: ignore[attr-defined]  # read by the route-guard test
    return check


# ---------------------------------------------------------------- login rate limit (memory)

_attempts: dict[str, deque[float]] = defaultdict(deque)
MAX_ATTEMPTS, WINDOW = 10, 600


def _allowed(key: str) -> bool:
    q, t = _attempts[key], time.monotonic()
    while q and t - q[0] > WINDOW:
        q.popleft()
    if len(q) >= MAX_ATTEMPTS:
        return False
    q.append(t)
    return True


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")


router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


@router.post("/login")
async def login(
    body: LoginIn, request: Request, db: Annotated[AsyncSession, Depends(get_db)]
) -> dict:
    ip = client_ip(request)
    if not _allowed(f"ip:{ip}") or not _allowed(f"email:{body.email.lower()}"):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many sign-in attempts. Wait ten minutes and try again.",
        )
    member = await db.scalar(select(TeamMember).where(TeamMember.email == body.email.lower()))
    if (
        member is None
        or not member.active
        or not verify_password(member.password_hash, body.password)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    member.last_login_at = datetime.now(UTC)
    await record(db, member, "auth.login", ip=ip)
    await db.commit()
    token, expires = issue_token(member)
    role = await db.get(Role, member.role)
    return {"token": token, "expires_at": expires.isoformat(), "user": me_out(member, role)}


def me_out(member: TeamMember, role: Role | None) -> dict:
    return {
        "id": str(member.id),
        "email": member.email,
        "full_name": member.full_name,
        "role": member.role,
        "role_label": role.label if role else member.role,
        "permissions": sorted(role.permissions) if role else [],
        "is_demo": member.is_demo,
    }


@router.get("/me")
async def me(
    user: Annotated[CurrentUser, Depends(current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    return me_out(user.member, await db.get(Role, user.member.role))
