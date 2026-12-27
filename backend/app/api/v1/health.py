"""
Health check and system status routes.
"""

import logging

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import HealthCheckResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthCheckResponse)
async def health_check(db: Session = Depends(get_db)):
    """
    Health check endpoint for monitoring.

    Public, so it returns only the overall status and logs the details.

    Returns:
        "healthy", or "degraded" if the database is unreachable
    """
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check degraded: database unreachable")
        return HealthCheckResponse(status="degraded")

    return HealthCheckResponse(status="healthy")


@router.get("/ready")
async def readiness_check(response: Response, db: Session = Depends(get_db)):
    """
    Readiness check for Kubernetes/container orchestration.

    Returns:
        Simple OK response if service is ready
    """
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception:
        # Log details server-side only; DB errors can leak hosts and credentials.
        logger.exception("Readiness check failed: database unreachable")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not ready", "error": "database unavailable"}
