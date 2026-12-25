from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request, status


def is_authorized_token(provided: str | None, expected: str) -> bool:
    """Validate optional access token using constant-time comparison."""
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(provided, expected)


def extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


async def require_access_token(
    request: Request,
    authorization: str | None = Header(default=None),
) -> None:
    """FastAPI dependency enforcing VOXPILOT_ACCESS_TOKEN when set."""
    expected: str = request.app.state.settings.access_token
    token = extract_bearer_token(authorization) or request.headers.get("x-access-token")
    if not is_authorized_token(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Valid access token required"},
        )
