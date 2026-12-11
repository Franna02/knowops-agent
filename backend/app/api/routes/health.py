import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import Database, get_database
from app.schemas.health import LivenessResponse, ReadinessChecks, ReadinessResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])
DatabaseDependency = Annotated[Database, Depends(get_database)]


@router.get("/live", response_model=LivenessResponse)
async def live(response: Response) -> LivenessResponse:
    """Report that the HTTP application is running; never query a dependency."""
    response.headers["Cache-Control"] = "no-store"
    return LivenessResponse()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "Database is unavailable"}},
)
async def ready(response: Response, database: DatabaseDependency) -> ReadinessResponse:
    """Execute SELECT 1 with the application's database account."""
    response.headers["Cache-Control"] = "no-store"
    try:
        available = await database.check_connection()
    except (SQLAlchemyError, TimeoutError, OSError) as error:
        # Exception messages may contain credentials or connection details.
        logger.warning("Database readiness failed (%s)", type(error).__name__)
        available = False

    if not available:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status="not_ready", checks=ReadinessChecks(database="down"))
    return ReadinessResponse(status="ready", checks=ReadinessChecks(database="up"))
