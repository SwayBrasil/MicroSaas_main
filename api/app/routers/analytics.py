"""
Analytics por período (Fase 18). Sempre usa user.tenant_id.
"""
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.auth import get_current_user
from app.analytics_tenant import get_tenant_analytics

router = APIRouter(prefix="/analytics", tags=["analytics"])

VALID_PERIODS = {"7d", "30d", "90d", "custom"}


def _parse_period(period: str, start_date: str | None, end_date: str | None) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    if period == "7d":
        end = now
        start = now - timedelta(days=7)
    elif period == "30d":
        end = now
        start = now - timedelta(days=30)
    elif period == "90d":
        end = now
        start = now - timedelta(days=90)
    elif period == "custom":
        if not start_date or not end_date:
            raise ValueError("start_date and end_date required for custom period")
        try:
            start = datetime.fromisoformat(start_date.replace("Z", "+00:00").strip())
            end = datetime.fromisoformat(end_date.replace("Z", "+00:00").strip())
        except Exception as e:
            raise ValueError(f"Invalid dates: {e}") from e
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        end = end.replace(hour=23, minute=59, second=59, microsecond=999999)
        if start > end:
            raise ValueError("start_date must be before end_date")
    else:
        raise ValueError("Invalid period")
    return start, end


@router.get("/tenant")
def get_analytics_tenant(
    period: str = Query("30d", description="7d | 30d | 90d | custom"),
    start_date: str | None = Query(None, description="ISO date for custom period"),
    end_date: str | None = Query(None, description="ISO date for custom period"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Analytics do tenant do usuário. Não aceita tenant_id na query."""
    tenant_id = getattr(user, "tenant_id", None)
    if not tenant_id:
        return {
            "period": period,
            "start": None,
            "end": None,
            "threads": {"total": 0, "created_in_period": 0},
            "messages": {"total": 0, "in_period": 0},
            "contacts": {"total": 0, "created_in_period": 0},
            "activity": {"count": 0, "items": []},
        }
    if period not in VALID_PERIODS:
        raise HTTPException(400, "period must be 7d, 30d, 90d, or custom")
    try:
        start, end = _parse_period(period, start_date, end_date)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    data = get_tenant_analytics(db, tenant_id, start, end)
    return {
        "period": period,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "threads": data["threads"],
        "messages": data["messages"],
        "contacts": data["contacts"],
        "activity": data["activity"],
    }
