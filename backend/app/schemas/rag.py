"""Schemas for RAG and PDF operations."""

from datetime import datetime
from pydantic import BaseModel


class PDFUploadRequest(BaseModel):
    """Request to upload and index a PDF."""
    attachment_id: str
    thread_id: str | None = None


class PDFDocument(BaseModel):
    """PDF document information."""
    id: str
    user_id: str
    attachment_id: str
    filename: str
    original_filename: str
    indexed: bool
    created_at: datetime
    updated_at: datetime


class RAGQueryRequest(BaseModel):
    """Request to query PDF documents using RAG."""
    query: str
    num_results: int = 5


class RetrievedChunk(BaseModel):
    """A chunk retrieved from vector store."""
    id: str
    document: str
    metadata: dict
    distance: float


class RAGQueryResponse(BaseModel):
    """Response from RAG query."""
    query: str
    chunks: list[RetrievedChunk]
    answer: str
