"""PDF extraction and processing service."""

import re
from uuid import uuid4

from pypdf import PdfReader
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.pdf_document import PDFDocument


async def extract_pdf_text(file_path: str) -> str:
    """Extract text from a PDF file."""
    try:
        reader = PdfReader(file_path)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                return ""

        text_content = ""

        for page_num, page in enumerate(reader.pages, 1):
            page_text = page.extract_text() or ""
            if not page_text.strip():
                # Layout mode helps for PDFs where default extraction returns sparse text.
                try:
                    page_text = page.extract_text(extraction_mode="layout") or ""
                except Exception:
                    page_text = ""

            if page_text:
                text_content += f"\n--- Page {page_num} ---\n{page_text}"

        cleaned_text = re.sub(r"\n{3,}", "\n\n", text_content).strip()
        return cleaned_text
    except Exception as e:
        raise RuntimeError(f"Failed to extract PDF text: {str(e)}")


def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 200) -> list[str]:
    """Split text into overlapping chunks for embeddings."""
    words = text.split()
    chunks = []
    current_chunk = []
    current_length = 0
    
    for word in words:
        current_chunk.append(word)
        current_length += len(word) + 1
        
        if current_length >= chunk_size:
            chunk_text = " ".join(current_chunk)
            chunks.append(chunk_text)
            
            # Keep some words for overlap
            overlap_words = int(overlap / 5)  # Approximate: 5 chars per word
            current_chunk = current_chunk[-overlap_words:] if len(current_chunk) > overlap_words else current_chunk
            current_length = sum(len(w) + 1 for w in current_chunk)
    
    # Add remaining text as final chunk
    if current_chunk:
        chunks.append(" ".join(current_chunk))
    
    return [chunk.strip() for chunk in chunks if chunk.strip()]


async def save_pdf_document(
    attachment_id: str,
    user_id: str,
    filename: str,
    original_filename: str,
    file_path: str,
    db: AsyncSession,
) -> PDFDocument:
    """Save PDF document metadata to database."""
    doc = PDFDocument(
        id=str(uuid4()),
        attachment_id=attachment_id,
        user_id=user_id,
        filename=filename,
        original_filename=original_filename,
        file_path=file_path,
        indexed=False,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    return doc


async def mark_pdf_as_indexed(
    pdf_doc_id: str,
    db: AsyncSession,
    metadata: dict | None = None,
) -> PDFDocument:
    """Mark a PDF document as indexed in ChromaDB."""
    from sqlalchemy import select, update
    
    stmt = update(PDFDocument).where(PDFDocument.id == pdf_doc_id).values(
        indexed=True,
        extra_metadata=metadata or {},
    )
    await db.execute(stmt)
    await db.commit()
    
    # Fetch and return updated record
    stmt = select(PDFDocument).where(PDFDocument.id == pdf_doc_id)
    result = await db.execute(stmt)
    return result.scalars().first()
