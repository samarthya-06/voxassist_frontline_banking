"""JWT authentication routes for RBAC — staff vs manager roles."""

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from ..core.config import settings
from ..services.repositories import repository

auth_router = APIRouter(prefix="/auth", tags=["auth"])
security = HTTPBearer(auto_error=False)

JWT_SECRET = settings.jwt_secret
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = 8

def _verify_password(plain: str, stored: str | None) -> bool:
    if not isinstance(stored, str) or not stored.startswith(("$2b$", "$2a$", "$2y$")):
        return False
    try:
        password = plain.encode("utf-8")
        return len(password) <= 72 and bcrypt.checkpw(password, stored.encode("ascii"))
    except ValueError:
        return False


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    token: str
    role: str
    name: str
    branch: str
    username: str
    deskId: str | None = None


class UserInfo(BaseModel):
    username: str
    role: str
    name: str
    branch: str
    deskId: str | None = None


@auth_router.post("/login", response_model=LoginResponse)
async def login(body: LoginRequest):
    user = await repository.get_user(body.username)
    if not user or not _verify_password(body.password, user.get("password")):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    canonical_username = user.get("username", body.username)

    payload = {
        "sub": canonical_username,
        "role": user["role"],
        "name": user["name"],
        "branch": user["branch"],
        "deskId": user.get("desk_id") or user.get("deskId"),
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRY_HOURS),
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

    return LoginResponse(
        token=token,
        role=user["role"],
        name=user["name"],
        branch=user["branch"],
        username=canonical_username,
        deskId=user.get("desk_id") or user.get("deskId"),
    )


def decode_token_value(token: str | None) -> UserInfo:
    """Decode and validate a raw JWT string."""
    if not token:
        raise HTTPException(status_code=401, detail="Missing authorization token")

    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return UserInfo(
            username=payload["sub"],
            role=payload["role"],
            name=payload["name"],
            branch=payload["branch"],
            deskId=payload.get("deskId"),
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


def decode_token(credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> UserInfo:
    """Dependency to extract and verify JWT from Authorization header."""
    return decode_token_value(credentials.credentials if credentials else None)


def decode_token_header_or_query(
    token: str | None = Query(default=None),
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> UserInfo:
    """Accept Bearer auth for REST and temporary query-token links for kiosk downloads."""
    return decode_token_value(credentials.credentials if credentials else token)


def require_role(role: str):
    """Dependency factory for role-based access control."""
    def checker(user: UserInfo = Depends(decode_token)):
        if user.role != role:
            raise HTTPException(status_code=403, detail=f"Role '{role}' required")
        return user
    return checker
