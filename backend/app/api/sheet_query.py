import logging
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from .deps import get_current_user
from ..schemas.chat import CurrentUser
from ..schemas.sheet_query import SheetQueryResponse
from ..services.sheet_query_service import query_sheet_data


router = APIRouter(prefix="/sheet-query", tags=["sheet-query"])
logger = logging.getLogger(__name__)


@router.post("/query", response_model=SheetQueryResponse)
async def run_sheet_query(
    question: str = Form(...),
    source_type: Literal["upload", "google_sheet"] = Form(...),
    google_sheet_reference: str | None = Form(default=None),
    worksheet_name: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    current_user: CurrentUser = Depends(get_current_user),
) -> SheetQueryResponse:
    try:
        return await query_sheet_data(
            question=question,
            user_email=current_user.email,
            source_type=source_type,
            upload_file=file,
            google_sheet_reference=google_sheet_reference,
            worksheet_name=worksheet_name,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_sheet_query", "message": str(exc)},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail={"error": "sheet_query_failed", "message": str(exc)},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("sheet_query_unexpected_error")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc
