"""Public routes for a Participant: send a Performance, read their own result."""

from __future__ import annotations

from fastapi import Depends, HTTPException

from . import performances
from .policy import PolicyRouter
from .ratelimit import limit_reads, limit_writes

router = PolicyRouter(prefix="/api/events/{code}/performances")


@router.post("", policy="public", status_code=201, dependencies=[Depends(limit_writes)])
def send_performance(code: str, body: performances.PerformanceIn) -> dict:
    try:
        return {"id": performances.submit(code, body)}
    except performances.EventMissing:
        raise HTTPException(404, "i18n:event_not_found")
    except performances.EventClosed:
        raise HTTPException(409, "i18n:event_closed")
    except performances.EventFull:
        raise HTTPException(409, "i18n:event_full")


@router.get("/{performance_id}/result", policy="public", dependencies=[Depends(limit_reads)])
def my_result(code: str, performance_id: str) -> dict:
    result = performances.my_result(code, performance_id)
    if result is None:
        raise HTTPException(404, "i18n:performance_not_found")
    return result
