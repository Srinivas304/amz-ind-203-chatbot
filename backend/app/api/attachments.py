from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from .deps import get_current_user
from ..db.session import get_db
from ..schemas.attachment import AttachmentUploadResponse
from ..schemas.chat import CurrentUser
from ..services.attachment_service import get_attachment, resolve_attachment_path, upload_attachment

router = APIRouter(prefix="/attachments", tags=["attachments"])


@router.post("/upload", response_model=AttachmentUploadResponse, status_code=201)
async def upload_file(
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AttachmentUploadResponse:
    """Upload an attachment (image, video, table, code file, formula file)."""
    if not current_user.id:
        raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})
    return await upload_attachment(file, current_user.id, db)


@router.get("/{attachment_id}/content")
async def serve_attachment(
    attachment_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Serve the raw file content for an attachment."""
    if not current_user.id:
        raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})

    record = await get_attachment(attachment_id, db)
    if not record:
        raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Attachment not found"})

    if record.uploaded_by != current_user.id:
        raise HTTPException(status_code=403, detail={"error": "forbidden", "message": "Access denied"})

    file_path = resolve_attachment_path(record.file_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail={"error": "not_found", "message": "File not found on disk"})

    return FileResponse(
        path=str(file_path),
        media_type=record.mime_type,
        filename=record.original_filename,
    )
