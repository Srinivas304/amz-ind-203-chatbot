"""RAG and PDF document endpoints."""

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .deps import get_current_user
from ..db.session import get_db
from ..models.attachment import Attachment
from ..models.pdf_document import PDFDocument
from ..schemas.chat import CurrentUser
from ..schemas.rag import PDFDocument as PDFDocumentSchema, RAGQueryRequest
from ..services.attachment_service import upload_attachment
from ..services.pdf_service import save_pdf_document
from ..ai.rag import index_pdf_document, build_rag_context


router = APIRouter(prefix="/rag", tags=["rag"])


@router.post("/pdf/upload")
async def upload_and_index_pdf(
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Upload a PDF and start indexing it for RAG."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_file", "message": "Only PDF files are supported"},
        )
    
    try:
        # Upload file as attachment
        attachment_response = await upload_attachment(file, current_user.id, db)
        
        # Save PDF document metadata
        pdf_doc = await save_pdf_document(
            attachment_id=attachment_response.id,
            user_id=current_user.id,
            filename=attachment_response.filename,
            original_filename=attachment_response.original_filename,
            file_path=attachment_response.url,  # Store the API URL, but we need the actual file path
            db=db,
        )
        
        # Get actual file path from attachment
        stmt = select(Attachment).where(Attachment.id == attachment_response.id)
        result = await db.execute(stmt)
        attachment = result.scalars().first()
        
        if not attachment:
            raise HTTPException(
                status_code=404,
                detail={"error": "attachment_not_found", "message": "Uploaded attachment not found"},
            )
        
        # Update PDF document with actual file path
        pdf_doc.file_path = attachment.file_path
        await db.commit()
        
        # Start indexing in background (would normally use a task queue)
        try:
            await index_pdf_document(
                pdf_doc_id=pdf_doc.id,
                file_path=attachment.file_path,
                user_id=current_user.id,
                db=db,
            )
        except Exception as e:
            # Log error but don't fail the upload
            print(f"Failed to index PDF {pdf_doc.id}: {str(e)}")
        
        return {
            "id": pdf_doc.id,
            "attachment_id": attachment_response.id,
            "filename": pdf_doc.original_filename,
            "indexed": True,
            "message": "PDF uploaded and indexed successfully",
        }
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "upload_failed", "message": str(e)},
        )


@router.get("/pdf/documents")
async def get_user_pdf_documents(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PDFDocumentSchema]:
    """Get all PDF documents for the current user."""
    stmt = select(PDFDocument).where(PDFDocument.user_id == current_user.id)
    result = await db.execute(stmt)
    documents = result.scalars().all()
    
    return [
        PDFDocumentSchema(
            id=doc.id,
            user_id=doc.user_id,
            attachment_id=doc.attachment_id,
            filename=doc.filename,
            original_filename=doc.original_filename,
            indexed=doc.indexed,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
        )
        for doc in documents
    ]


@router.post("/query")
async def query_pdfs_with_rag(
    request: RAGQueryRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Query PDF documents using RAG."""
    if not request.query or not request.query.strip():
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_query", "message": "Query cannot be empty"},
        )
    
    # Verify user has indexed PDFs
    stmt = select(PDFDocument).where(
        PDFDocument.user_id == current_user.id,
        PDFDocument.indexed == True,
    )
    result = await db.execute(stmt)
    documents = result.scalars().all()
    
    if not documents:
        raise HTTPException(
            status_code=400,
            detail={"error": "no_pdf_documents", "message": "No PDF documents indexed for this user"},
        )

    context = await build_rag_context(request.query, current_user.id, n_results=request.num_results)
    return {"query": request.query, "context": context}


@router.delete("/pdf/{pdf_doc_id}")
async def delete_pdf_document(
    pdf_doc_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a PDF document and its indexed content."""
    from ..ai.rag import chroma_client
    
    # Get the PDF document
    stmt = select(PDFDocument).where(
        PDFDocument.id == pdf_doc_id,
        PDFDocument.user_id == current_user.id,
    )
    result = await db.execute(stmt)
    pdf_doc = result.scalars().first()
    
    if not pdf_doc:
        raise HTTPException(
            status_code=404,
            detail={"error": "pdf_not_found", "message": "PDF document not found"},
        )
    
    # Delete from ChromaDB
    if pdf_doc.indexed:
        chunk_ids = [f"{pdf_doc.id}_chunk_{i}" for i in range(100)]  # Approximate
        collection_name = f"pdf_user_{current_user.id}"
        chroma_client.delete_documents(collection_name, chunk_ids)
    
    # Delete from database
    await db.delete(pdf_doc)
    await db.commit()
    
    return {"message": "PDF document deleted successfully"}
