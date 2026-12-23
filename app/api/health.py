from fastapi import APIRouter

from app.config import get_settings
from app.db import db_connected

router = APIRouter()


@router.get("/healthz")
def healthz() -> dict:
    connected = db_connected()
    settings = get_settings()
    return {
        "status": "ok" if connected else "degraded",
        "db": "connected" if connected else "disconnected",
        "mode": "B" if settings.mode_b_enabled else "A",
        "provider_keys_configured": settings.mode_b_enabled,
    }
