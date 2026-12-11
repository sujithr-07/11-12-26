from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DBSession

from app.database import get_db
from app.models import Session, Message
from app.config import settings
from app.security import require_api_key

def rate_limit(
    db: DBSession = Depends(get_db),
    api_key: str = Depends(require_api_key),
):
    """Max N messages per API key per hour. 429 with Retry-After when exceeded."""
    since = datetime.now(timezone.utc) - timedelta(minutes=settings.rate_limit_window_minutes)

    count = db.scalar(
        select(func.count(Message.id))
        .join(Session, Message.session_id == Session.id)
        .where(Session.api_key == api_key, Message.created_at >= since)
    )
    if count < settings.rate_limit_messages:
        return api_key

    # how long until the oldest message in the window ages out
    oldest = db.scalar(
        select(func.min(Message.created_at))
        .join(Session, Message.session_id == Session.id)
        .where(Session.api_key == api_key, Message.created_at >= since)
    )
    retry_after = max(1, int((oldest.replace(tzinfo=timezone.utc)
                              + timedelta(minutes=settings.rate_limit_window_minutes)
                              - datetime.now(timezone.utc)).total_seconds()))
    raise HTTPException(
        status_code=429,
        detail="Rate limit exceeded",
        headers={"Retry-After": str(retry_after)},
    )