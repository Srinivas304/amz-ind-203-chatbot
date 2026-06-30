import base64
import csv
import mimetypes
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import imageio.v3 as iio
except ImportError:
    iio = None

from ..core.config import settings
from ..models.attachment import Attachment
from ..schemas.attachment import AttachmentUploadResponse


_BACKEND_DIR = Path(__file__).resolve().parents[2]
_WORKSPACE_DIR = _BACKEND_DIR.parent


def resolve_attachment_path(file_path: str) -> Path:
    """Resolve stored attachment path across legacy relative-path variants."""
    path = Path(file_path)
    if path.is_absolute():
        return path

    candidates = [
        (Path.cwd() / path).resolve(),
        (_BACKEND_DIR / path).resolve(),
        (_WORKSPACE_DIR / path).resolve(),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate

    # Default to backend-relative for stable behavior with new records.
    return (_BACKEND_DIR / path).resolve()

# Map known MIME types to attachment categories
_MIME_TO_TYPE: dict[str, str] = {
    "image/jpeg": "image",
    "image/png": "image",
    "image/gif": "image",
    "image/webp": "image",
    "image/svg+xml": "image",
    "image/heic": "image",
    "image/heif": "image",
    "video/mp4": "video",
    "video/webm": "video",
    "video/quicktime": "video",
    "video/x-matroska": "video",
    "video/x-msvideo": "video",
    "video/avi": "video",
    "video/m4v": "video",
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "table",
    "text/csv": "table",
    "text/plain": "code",
}

# Attachment types whose content can be extracted as text for LLM context
_TEXT_EXTRACTABLE = {"code", "formula", "table", "pdf"}

# Extensions that map to specific types
_EXT_TO_TYPE: dict[str, str] = {
    ".jpg": "image", ".jpeg": "image", ".png": "image", ".gif": "image", ".webp": "image", ".svg": "image",
    ".heic": "image", ".heif": "image",
    ".py": "code", ".js": "code", ".ts": "code", ".java": "code",
    ".c": "code", ".cpp": "code", ".go": "code", ".rs": "code",
    ".sh": "code", ".rb": "code", ".php": "code", ".cs": "code",
    ".tex": "formula", ".latex": "formula",
    ".csv": "table", ".xlsx": "table", ".xls": "table",
    ".mp4": "video", ".webm": "video", ".mov": "video", ".mkv": "video", ".avi": "video", ".m4v": "video",
}

# Blocked file extensions for security (executables, scripts, system files)
_BLOCKED_EXTENSIONS: set[str] = {
    ".exe", ".bat", ".cmd", ".com", ".pif", ".scr", ".vbs", ".vbe",
    ".jse", ".jar", ".zip", ".rar", ".7z",  # Archives & malware vectors
    ".dll", ".sys", ".drv", ".cpl",  # System files
    ".msi", ".msp",  # Installers
    ".app", ".deb", ".rpm", ".dmg",  # OS packages
    ".ps1", ".psc1", ".psc2",  # PowerShell scripts
}

# MIME fallback for files that arrive with empty or generic content-type.
_EXT_TO_MIME: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".m4v": "video/m4v",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
}


def _frame_to_part(frame) -> dict | None:
    if cv2 is None:
        return None

    try:
        success, encoded = cv2.imencode(".jpg", frame)
        if not success:
            return None
        b64 = base64.b64encode(encoded.tobytes()).decode("utf-8")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
        }
    except Exception:
        return None


def _extract_video_frames_with_cv2(path: Path, max_frames: int) -> list[dict]:
    if cv2 is None:
        return []

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        return []

    try:
        total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total_frames <= 0:
            frame_indexes = [0]
        else:
            frame_indexes = sorted({
                min(total_frames - 1, int(total_frames * ratio))
                for ratio in (0.1, 0.35, 0.6, 0.85)
            })[:max_frames]

        parts: list[dict] = []
        for index in frame_indexes:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            success, frame = capture.read()
            if not success or frame is None:
                continue

            part = _frame_to_part(frame)
            if part:
                parts.append(part)

        return parts
    finally:
        capture.release()


def _extract_video_frames_with_imageio(path: Path, max_frames: int) -> list[dict]:
    if iio is None or cv2 is None:
        return []

    try:
        metadata = iio.immeta(path)
        total_frames = int(metadata.get("nframes") or 0)
    except Exception:
        total_frames = 0

    try:
        parts: list[dict] = []
        if total_frames > 0:
            frame_indexes = sorted({
                min(total_frames - 1, int(total_frames * ratio))
                for ratio in (0.1, 0.35, 0.6, 0.85)
            })[:max_frames]

            for idx in frame_indexes:
                frame = iio.imread(path, index=idx)
                if frame is None:
                    continue
                # imageio returns RGB; convert to BGR for cv2 encoder.
                frame_bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
                part = _frame_to_part(frame_bgr)
                if part:
                    parts.append(part)
            return parts

        # Unknown frame count fallback: sample first frames with stride.
        for index, frame in enumerate(iio.imiter(path)):
            if index % 12 != 0:
                continue
            frame_bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
            part = _frame_to_part(frame_bgr)
            if part:
                parts.append(part)
            if len(parts) >= max_frames:
                break

        return parts
    except Exception:
        return []


def _extract_video_frame_parts(path: Path, max_frames: int = 4) -> list[dict]:
    """Extract representative video frames using OpenCV first, then imageio/ffmpeg fallback."""
    if not path.exists():
        return []

    cv2_parts = _extract_video_frames_with_cv2(path, max_frames=max_frames)
    if cv2_parts:
        return cv2_parts

    return _extract_video_frames_with_imageio(path, max_frames=max_frames)


def _classify(mime_type: str, original_filename: str) -> str:
    if mime_type in _MIME_TO_TYPE:
        return _MIME_TO_TYPE[mime_type]
    ext = Path(original_filename).suffix.lower()
    return _EXT_TO_TYPE.get(ext, "document")


async def upload_attachment(
    file: UploadFile,
    user_id: str,
    db: AsyncSession,
) -> AttachmentUploadResponse:
    original_filename = file.filename or "upload"
    file_ext = Path(original_filename).suffix.lower()

    # Check file extension for security-blocked types
    if file_ext in _BLOCKED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail={"error": "blocked_file_type", "message": f"File type '{file_ext}' is not allowed for security reasons"},
        )

    declared_content_type = (file.content_type or "").lower().strip()
    guessed_content_type = (mimetypes.guess_type(original_filename)[0] or "").lower()

    # Prefer declared type if allowed; otherwise fallback to guessed/extension mapping.
    content_type = declared_content_type
    if content_type not in settings.ALLOWED_MIME_TYPES:
        if guessed_content_type in settings.ALLOWED_MIME_TYPES:
            content_type = guessed_content_type
        elif _EXT_TO_MIME.get(file_ext, "") in settings.ALLOWED_MIME_TYPES:
            content_type = _EXT_TO_MIME[file_ext]
        else:
            attempted = declared_content_type or guessed_content_type or file_ext or "unknown"
            raise HTTPException(
                status_code=415,
                detail={"error": "unsupported_media_type", "message": f"File type '{attempted}' is not allowed"},
            )

    content = await file.read()
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail={"error": "file_too_large", "message": f"File exceeds {settings.MAX_UPLOAD_MB} MB limit"},
        )

    upload_dir = Path(settings.UPLOAD_DIR)
    if not upload_dir.is_absolute():
        upload_dir = (_BACKEND_DIR / upload_dir).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)

    extension = file_ext or (mimetypes.guess_extension(content_type) or "")
    unique_filename = f"{uuid4()}{extension}"
    file_path = upload_dir / unique_filename
    file_path.write_bytes(content)

    attachment_type = _classify(content_type, original_filename)

    record = Attachment(
        id=str(uuid4()),
        uploaded_by=user_id,
        filename=unique_filename,
        original_filename=original_filename,
        mime_type=content_type,
        attachment_type=attachment_type,
        file_path=str(file_path.resolve()),
        file_size=len(content),
        created_at=datetime.utcnow(),
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    return AttachmentUploadResponse(
        id=record.id,
        filename=record.filename,
        original_filename=record.original_filename,
        mime_type=record.mime_type,
        attachment_type=record.attachment_type,
        file_size=record.file_size,
        url=f"/api/attachments/{record.id}/content",
        created_at=record.created_at,
    )


async def save_generated_image(
    image_bytes: bytes,
    user_id: str,
    db: AsyncSession,
    original_filename: str = "generated-image.png",
    mime_type: str = "image/png",
) -> Attachment:
    """Persist an AI-generated image as a regular attachment record."""
    upload_dir = Path(settings.UPLOAD_DIR)
    if not upload_dir.is_absolute():
        upload_dir = (_BACKEND_DIR / upload_dir).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)

    extension = Path(original_filename).suffix or (mimetypes.guess_extension(mime_type) or ".png")
    unique_filename = f"{uuid4()}{extension}"
    file_path = upload_dir / unique_filename
    file_path.write_bytes(image_bytes)

    record = Attachment(
        id=str(uuid4()),
        uploaded_by=user_id,
        filename=unique_filename,
        original_filename=original_filename,
        mime_type=mime_type,
        attachment_type="image",
        file_path=str(file_path.resolve()),
        file_size=len(image_bytes),
        created_at=datetime.utcnow(),
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return record


async def get_attachment(attachment_id: str, db: AsyncSession) -> Attachment | None:
    result = await db.execute(select(Attachment).where(Attachment.id == attachment_id))
    return result.scalar_one_or_none()


async def build_image_parts(attachment_ids: list[str], db: AsyncSession) -> list[dict]:
    """
    For image and video attachments, return OpenAI-style image_url content parts.
    Videos are converted into representative frames so the vision-capable model
    can inspect their content.
    """
    if not attachment_ids:
        return []

    parts: list[dict] = []
    for att_id in attachment_ids:
        record = await get_attachment(att_id, db)
        if not record or record.attachment_type not in {"image", "video"}:
            continue
        path = resolve_attachment_path(record.file_path)
        if not path.exists():
            continue
        try:
            if record.attachment_type == "video":
                parts.extend(_extract_video_frame_parts(path))
                continue

            b64 = base64.b64encode(path.read_bytes()).decode("utf-8")
            parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{record.mime_type};base64,{b64}"},
            })
        except Exception:
            pass
    return parts


def _parse_csv(path: Path) -> str:
    """Parse CSV file and format as a detailed table with structure information."""
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            reader = csv.reader(f)
            rows = list(reader)
        if not rows:
            return "[Empty CSV]"
        
        header = rows[0]
        num_cols = len(header)
        num_rows = len(rows) - 1
        
        # Build structured output
        lines = []
        lines.append(f"Table Structure: {num_rows} rows × {num_cols} columns")
        lines.append("")
        
        # Column headers with indices
        lines.append("Columns:")
        for i, col in enumerate(header):
            lines.append(f"  [{i}] {col}")
        lines.append("")
        
        # Markdown table for visual reference
        lines.append("Data:")
        lines.append("| # | " + " | ".join(header) + " |")
        lines.append("|---|" + "|".join(["---"] * num_cols) + "|")
        
        for row_idx, row in enumerate(rows[1:], 1):
            row = list(row) + [""] * (num_cols - len(row))
            row_str = " | ".join(str(col) for col in row[:num_cols])
            lines.append(f"| {row_idx} | {row_str} |")
        
        return "\n".join(lines)
    except Exception as e:
        return f"[Error reading CSV: {e}]"


def _parse_xlsx(path: Path) -> str:
    """Parse XLSX file and format as a detailed table with structure information."""
    try:
        wb = load_workbook(path)
        sheet = wb.active
        if not sheet:
            return "[No active sheet in Excel file]"
        
        rows_data = []
        for row in sheet.iter_rows(values_only=True):
            rows_data.append(row)
        
        if not rows_data:
            return "[Empty Excel sheet]"
        
        header = rows_data[0]
        num_cols = len(header)
        num_rows = len(rows_data) - 1
        
        # Build structured output
        lines = []
        lines.append(f"Table Structure: {num_rows} rows × {num_cols} columns")
        lines.append(f"Sheet: {sheet.title}")
        lines.append("")
        
        # Column headers with indices
        lines.append("Columns:")
        for i, col in enumerate(header):
            col_str = str(col) if col is not None else ""
            lines.append(f"  [{i}] {col_str}")
        lines.append("")
        
        # Markdown table for visual reference
        lines.append("Data:")
        header_strs = [str(h) if h is not None else "" for h in header]
        lines.append("| # | " + " | ".join(header_strs) + " |")
        lines.append("|---|" + "|".join(["---"] * num_cols) + "|")
        
        for row_idx, row_data in enumerate(rows_data[1:], 1):
            row_data = list(row_data) + [None] * (num_cols - len(row_data))
            row_str = " | ".join(str(col) if col is not None else "" for col in row_data[:num_cols])
            lines.append(f"| {row_idx} | {row_str} |")
        
        return "\n".join(lines)
    except Exception as e:
        return f"[Error reading Excel: {e}]"


def _parse_table_file(path: Path, mime_type: str) -> str:
    """Parse table file (CSV or XLSX) and return formatted string."""
    if mime_type == "text/csv" or path.suffix.lower() == ".csv":
        return _parse_csv(path)
    elif mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" or path.suffix.lower() in [".xlsx", ".xls"]:
        return _parse_xlsx(path)
    else:
        # Fall back to plain text
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            return f"[Error reading file: {e}]"


async def build_attachment_context(attachment_ids: list[str], db: AsyncSession) -> str:
    """
    For each text-extractable attachment (code, formula, table), read the file
    and return its content as a formatted block to inject into the LLM prompt.
    
    - Tables (CSV/XLSX) are formatted as markdown-style tables
    - Code files are included as-is
    - Image and video attachments are acknowledged by name only
    """
    if not attachment_ids:
        return ""

    parts: list[str] = []
    for att_id in attachment_ids:
        record = await get_attachment(att_id, db)
        if not record:
            continue

        is_pdf = (
            record.attachment_type == "pdf"
            or record.mime_type == "application/pdf"
            or record.original_filename.lower().endswith(".pdf")
        )

        if record.attachment_type in _TEXT_EXTRACTABLE or is_pdf:
            path = resolve_attachment_path(record.file_path)
            if not path.exists():
                # Acknowledge file but skip if missing
                parts.append(f"[Attached file missing: {record.original_filename}]")
                continue
            
            try:
                if is_pdf:
                    from .pdf_service import extract_pdf_text

                    text = await extract_pdf_text(str(path))
                    if not text.strip():
                        text = "[No extractable text found in PDF]"
                    label = "PDF"
                elif record.attachment_type == "table":
                    # Parse CSV or XLSX file and format as markdown table
                    text = _parse_table_file(path, record.mime_type)
                    label = "Table"
                else:
                    # Code or formula: read as plain text
                    text = path.read_text(encoding="utf-8", errors="replace")
                    label = record.attachment_type.capitalize()
                
                parts.append(
                    f"[{label} — {record.original_filename}]\n{text}\n[End of {label}]"
                )
            except Exception as e:
                parts.append(f"[Error reading {record.original_filename}: {e}]")
        else:
            if record.attachment_type == "video":
                parts.append(
                    f"[Video attachment: {record.original_filename}]\n"
                    "Use extracted representative frames to analyze visible content in the video.\n"
                    "If no readable text is visible in frames, summarize the visible scenes only.\n"
                    "[End of Video attachment]"
                )
            else:
                # For non-text types (image, pdf) acknowledge the file
                parts.append(f"[Attached file: {record.original_filename} ({record.attachment_type})]")

    return "\n\n".join(parts)
