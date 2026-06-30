from datetime import datetime

from pydantic import BaseModel


class AttachmentUploadResponse(BaseModel):
    id: str
    filename: str
    original_filename: str
    mime_type: str
    attachment_type: str
    file_size: int
    url: str
    created_at: datetime

    class Config:
        from_attributes = True
