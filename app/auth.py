import hmac
from typing import Optional

from fastapi import Header, HTTPException, Request, status
from itsdangerous import BadSignature, URLSafeSerializer

from app.config import get_settings

SESSION_COOKIE = "rescue_session"


def serializer() -> URLSafeSerializer:
    return URLSafeSerializer(get_settings().auth_secret, salt="rescue-ui")


def api_key_valid(provided: Optional[str]) -> bool:
    expected = get_settings().rescue_api_key
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided, expected)


def require_api_key(x_api_key: Optional[str] = Header(default=None, alias="X-API-KEY")) -> str:
    if not api_key_valid(x_api_key):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
    return x_api_key or ""


def issue_session_token() -> str:
    return serializer().dumps({"ok": True})


def session_valid(token: Optional[str]) -> bool:
    if not token:
        return False
    try:
        data = serializer().loads(token)
    except BadSignature:
        return False
    return bool(data.get("ok"))


def request_authenticated(request: Request) -> bool:
    header_key = request.headers.get("X-API-KEY")
    if api_key_valid(header_key):
        return True
    return session_valid(request.cookies.get(SESSION_COOKIE))
