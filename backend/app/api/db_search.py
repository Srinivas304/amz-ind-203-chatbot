import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from .deps import get_current_user
from ..db.session import get_db
from ..schemas.chat import CurrentUser
from ..schemas.db_search import DbSearchRequest, DbSearchResponse
from ..services.db_search_service import execute_nl_db_query


router = APIRouter(prefix="/db-search", tags=["db-search"])
logger = logging.getLogger(__name__)


@router.post("/query", response_model=DbSearchResponse)
async def run_db_search(
    request: DbSearchRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DbSearchResponse:
    """Convert natural language to SQL and return read-only query results."""
    try:
        result = await execute_nl_db_query(
            nl_query=request.query,
            user_email=current_user.email,
            db=db,
        )
        return result
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_query", "message": str(exc)},
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("db_search_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "db_search_failed", "message": str(exc)},
        )
