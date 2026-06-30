"""RAG (Retrieval-Augmented Generation) service for PDF documents."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...models.attachment import Attachment
from ...models.pdf_document import PDFDocument
from ...services.attachment_service import resolve_attachment_path
from ...services.pdf_service import chunk_text, extract_pdf_text, mark_pdf_as_indexed, save_pdf_document
from .chroma_client import chroma_client


async def index_pdf_document(
    pdf_doc_id: str,
    file_path: str,
    user_id: str,
    db: AsyncSession,
):
    """Extract text from PDF and index it in ChromaDB."""
    resolved_file_path = str(resolve_attachment_path(file_path))

    # Extract text from PDF
    text_content = await extract_pdf_text(resolved_file_path)
    
    # Split into chunks
    chunks = chunk_text(text_content, chunk_size=1000, overlap=200)
    
    if not chunks:
        raise ValueError("No text extracted from PDF")
    
    # Create collection name (per-user to ensure privacy)
    collection_name = f"pdf_user_{user_id}"
    
    # Prepare metadata and IDs
    chunk_ids = [f"{pdf_doc_id}_chunk_{i}" for i in range(len(chunks))]
    pdf_doc_result = await db.execute(select(PDFDocument).where(PDFDocument.id == pdf_doc_id))
    pdf_doc = pdf_doc_result.scalar_one_or_none()
    original_filename = pdf_doc.original_filename if pdf_doc else "document.pdf"

    metadatas = [
        {
            "pdf_doc_id": pdf_doc_id,
            "chunk_index": str(i),
            "user_id": user_id,
            "source": original_filename,
        }
        for i in range(len(chunks))
    ]
    
    # Add to ChromaDB
    try:
        chroma_client.add_documents(
            collection_name=collection_name,
            documents=chunks,
            metadatas=metadatas,
            ids=chunk_ids,
        )
    except Exception as e:
        raise RuntimeError(f"Failed to index PDF in ChromaDB: {str(e)}")
    
    # Update PDF document as indexed
    await mark_pdf_as_indexed(
        pdf_doc_id,
        db,
        metadata={"chunk_count": len(chunks), "text_length": len(text_content)},
    )


async def retrieve_relevant_chunks(
    query: str,
    user_id: str,
    n_results: int = 5,
) -> list[dict]:
    """Retrieve relevant text chunks from indexed PDFs for a user."""
    collection_name = f"pdf_user_{user_id}"
    
    try:
        results = chroma_client.search_documents(
            collection_name=collection_name,
            query=query,
            n_results=n_results,
        )
        return results
    except Exception:
        # Collection may not exist if no PDFs indexed
        return []


async def retrieve_chunks_for_pdf_sources(
    user_id: str,
    sources: list[str],
    max_chunks_per_source: int = 2,
) -> list[dict]:
    """Retrieve chunks directly by PDF source metadata as a fallback path."""
    collection_name = f"pdf_user_{user_id}"
    merged_results: list[dict] = []

    # Keep insertion order while removing duplicates.
    unique_sources = list(dict.fromkeys([s for s in sources if s]))

    for source in unique_sources:
        try:
            source_results = chroma_client.get_documents_by_source(
                collection_name=collection_name,
                source=source,
                limit=max_chunks_per_source,
            )
            merged_results.extend(source_results)
        except Exception:
            continue

    return merged_results


async def ensure_pdf_attachment_indexed(
    attachment: Attachment,
    user_id: str,
    db: AsyncSession,
) -> None:
    """Ensure a PDF attachment has an indexed vector representation."""
    existing_result = await db.execute(
        select(PDFDocument).where(PDFDocument.attachment_id == attachment.id)
    )
    pdf_doc = existing_result.scalar_one_or_none()

    if not pdf_doc:
        pdf_doc = await save_pdf_document(
            attachment_id=attachment.id,
            user_id=user_id,
            filename=attachment.filename,
            original_filename=attachment.original_filename,
            file_path=attachment.file_path,
            db=db,
        )

    if not pdf_doc.indexed:
        await index_pdf_document(
            pdf_doc_id=pdf_doc.id,
            file_path=attachment.file_path,
            user_id=user_id,
            db=db,
        )


async def build_rag_context(
    query: str,
    user_id: str,
    n_results: int = 4,
) -> str:
    """Build context text from top relevant PDF chunks for prompt injection."""
    retrieved_chunks = await retrieve_relevant_chunks(query=query, user_id=user_id, n_results=n_results)
    if not retrieved_chunks:
        return ""

    context_parts: list[str] = []
    for idx, result in enumerate(retrieved_chunks, start=1):
        doc_text = (result.get("document") or "").strip()
        if not doc_text:
            continue
        meta = result.get("metadata") or {}
        source = meta.get("source") or "PDF"
        context_parts.append(f"[PDF Source {idx}: {source}]\n{doc_text}")

    if not context_parts:
        return ""

    return (
        "[PDF RAG CONTEXT - Use this when answering if relevant]\n"
        + "\n\n".join(context_parts)
        + "\n[END PDF RAG CONTEXT]"
    )


async def delete_user_pdf_collection(user_id: str, db: AsyncSession):
    """Delete all indexed PDFs for a user."""
    collection_name = f"pdf_user_{user_id}"
    
    # Delete from ChromaDB
    chroma_client.delete_collection(collection_name)
    
    # Mark PDFs as not indexed in database
    from sqlalchemy import update
    stmt = update(PDFDocument).where(PDFDocument.user_id == user_id).values(indexed=False)
    await db.execute(stmt)
    await db.commit()
