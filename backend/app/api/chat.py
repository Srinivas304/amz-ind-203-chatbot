import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from .deps import get_current_user
from ..db.session import get_db
from ..schemas.chat import (
    ChatThreadResponse,
    CreateThreadRequest,
    CurrentUser,
    MessageResponse,
    SendMessageRequest,
    ChatRequest,
    UpdateThreadRequest,
)
from ..services.chat_service import (
    stream_chat_response,
    stream_rag_context_only_response,
    create_thread,
    delete_thread,
    get_all_threads_for_user,
    get_messages_for_thread,
    get_last_n_conversation_messages,
    CONVERSATION_MEMORY_SIZE,
    get_thread_by_id,
    save_user_message,
    save_assistant_response,
    update_thread_title,
)
from ..services.attachment_service import build_attachment_context, build_image_parts, get_attachment, resolve_attachment_path
from ..services.db_search_service import execute_nl_db_query
from ..services.pdf_service import extract_pdf_text
from ..ai.rag import ensure_pdf_attachment_indexed, retrieve_chunks_for_pdf_sources, retrieve_relevant_chunks


router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/threads", response_model=ChatThreadResponse, status_code=201)
async def create_new_thread(
    request: CreateThreadRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatThreadResponse:
    """Create a new chat thread for the current user."""
    try:
        if not current_user.id:
            raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})
        
        thread = await create_thread(current_user.id, request.title, db)
        return thread
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


@router.get("/threads", response_model=list[ChatThreadResponse])
async def get_threads(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChatThreadResponse]:
    """Get all chat threads for the current user."""
    try:
        if not current_user.id:
            raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})
        
        threads = await get_all_threads_for_user(current_user.id, db)
        return threads
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


@router.get("/threads/{thread_id}/messages", response_model=list[MessageResponse])
async def get_thread_messages(
    thread_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MessageResponse]:
    """Get all messages in a thread."""
    try:
        if not current_user.id:
            raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})
        
        # Verify thread belongs to current user
        thread = await get_thread_by_id(thread_id, db)
        if not thread or thread.user_id != current_user.id:
            raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Thread not found"})
        
        messages = await get_messages_for_thread(thread_id, db)
        return messages
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


@router.patch("/threads/{thread_id}", response_model=ChatThreadResponse)
async def rename_thread(
    thread_id: str,
    request: UpdateThreadRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatThreadResponse:
    """Rename a chat thread for the current user."""
    try:
        if not current_user.id:
            raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})

        thread = await get_thread_by_id(thread_id, db)
        if not thread or thread.user_id != current_user.id:
            raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Thread not found"})

        updated_thread = await update_thread_title(thread_id, request.title, db)
        if not updated_thread:
            raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Thread not found"})

        return updated_thread
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


@router.delete("/threads/{thread_id}", status_code=204)
async def remove_thread(
    thread_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a chat thread for the current user."""
    try:
        if not current_user.id:
            raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})

        thread = await get_thread_by_id(thread_id, db)
        if not thread or thread.user_id != current_user.id:
            raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Thread not found"})

        deleted = await delete_thread(thread_id, db)
        if not deleted:
            raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Thread not found"})
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


async def _stream_with_capture(
    message: str,
    history,
    user_email: str,
    user_id: str,
    thread_id: str,
    db: AsyncSession,
    attachment_context: str = "",
    rag_context: str = "",
    response_mode: str = "llm_content",
    image_parts: list[dict] | None = None,
):
    """Stream response and capture full text for database saving."""
    full_response = ""

    async for chunk in stream_chat_response(
        message=message,
        history=history,
        user_email=user_email,
        user_id=user_id,
        thread_id=thread_id,
        db=db,
        attachment_context=attachment_context,
        rag_context=rag_context,
        response_mode=response_mode,
        image_parts=image_parts,
    ):
        # Capture text content (skip SSE formatting)
        if chunk.startswith("data: "):
            text = chunk.replace("data: ", "").replace("\n\n", "")
            if text and not text.startswith("event:"):
                full_response += text
        
        yield chunk
    
    # Save full response to database
    if full_response and full_response != "":
        await save_assistant_response(thread_id, full_response, db)


async def _stream_single_message_with_capture(
    response_text: str,
    thread_id: str,
    db: AsyncSession,
):
    """Stream a single prebuilt response and persist it."""
    # SSE requires each payload line to be prefixed with "data:".
    # This preserves multi-line markdown tables and paragraphs in the client.
    sse_lines = response_text.splitlines() or [""]
    sse_event = "\n".join(f"data: {line}" for line in sse_lines)
    yield f"{sse_event}\n\n"
    yield "event: done\ndata: \n\n"
    await save_assistant_response(thread_id, response_text, db)


def _format_db_search_markdown(db_result) -> str:
    sql_line = f"Generated SQL: {db_result.generatedSql}"

    if db_result.queryType == "count" and isinstance(db_result.data, dict):
        count_value = db_result.data.get("count")
        return f"{sql_line}\n\nCount: {count_value}"

    if not isinstance(db_result.data, list) or not db_result.data:
        return f"{sql_line}\n\nNo rows found."

    rows = db_result.data[:50]
    columns: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row.keys():
            if key in seen:
                continue
            seen.add(key)
            columns.append(key)

    if not columns:
        return f"{sql_line}\n\nNo rows found."

    header = "| " + " | ".join(columns) + " |"
    separator = "| " + " | ".join(["---"] * len(columns)) + " |"
    body_lines = []
    for row in rows:
        values = [str(row.get(col, "")) for col in columns]
        body_lines.append("| " + " | ".join(values) + " |")

    table_block = "\n".join([header, separator, *body_lines])
    return f"{sql_line}\n\n{table_block}"


def _looks_like_nl_db_request(message: str) -> bool:
    """Detect likely natural-language DB requests in LLM mode.

    RAG mode already routes no-attachment requests to DB search. This heuristic
    ensures DB-style prompts in LLM mode also return generated SQL + rows.
    """
    normalized = (message or "").strip().lower()
    if not normalized:
        return False

    table_hint_words = (
        "users",
        "user",
        "messages",
        "threads",
        "attachments",
        "pdf_document",
        "pdf_documents",
    )
    list_intent_words = (
        "get",
        "show",
        "list",
        "fetch",
        "find",
        "display",
    )

    # Explicit DB intent words.
    if any(keyword in normalized for keyword in ("database", "db", "sql", "table")):
        if "users table" in normalized or "from " in normalized:
            return True

    # Natural list/select style prompts for known entities (e.g. "get the users list").
    has_table_hint = any(re.search(rf"\b{word}\b", normalized) for word in table_hint_words)
    has_list_intent = any(re.search(rf"\b{word}\b", normalized) for word in list_intent_words)
    if has_table_hint and has_list_intent:
        return True

    if re.search(r"\b(all\s+users|users\s+list|list\s+of\s+users)\b", normalized):
        return True

    # SQL-like natural language patterns.
    patterns = [
        r"\bfrom\s+the\s+\w+\s+table\b",
        r"\bfrom\s+\w+\b",
        r"\bwhere\b",
        r"\bselect\b",
        r"\bcount\b",
        r"\bgroup\s+by\b",
        r"\border\s+by\b",
        r"\bjoin\b",
        r"\bid\s*:\s*[0-9a-f-]{8,}\b",
    ]
    return any(re.search(pattern, normalized) for pattern in patterns)


def _build_rag_context_and_sources(retrieved_chunks: list[dict]) -> tuple[str, list[str]]:
    max_distance = 1.4
    context_parts: list[str] = []
    sources: list[str] = []
    candidates: list[dict] = []

    for result in retrieved_chunks:
        doc_text = (result.get("document") or "").strip()
        if not doc_text:
            continue
        candidates.append(result)

    if not candidates:
        return "", []

    filtered_candidates = []
    for result in candidates:
        distance = result.get("distance")
        if isinstance(distance, (int, float)) and distance > max_distance:
            continue
        filtered_candidates.append(result)

    # Fallback: if threshold filtering is too strict, keep best matches by distance.
    chosen = filtered_candidates
    if not chosen:
        chosen = sorted(
            candidates,
            key=lambda item: item.get("distance") if isinstance(item.get("distance"), (int, float)) else 999.0,
        )[:2]

    for idx, result in enumerate(chosen, start=1):
        doc_text = (result.get("document") or "").strip()
        meta = result.get("metadata") or {}
        source = meta.get("source") or "PDF"
        sources.append(str(source))
        context_parts.append(f"[PDF Source {idx}: {source}]\n{doc_text}")

    if not context_parts:
        return "", []

    unique_sources = list(dict.fromkeys(sources))
    context = "\n\n".join(context_parts)
    return context, unique_sources


async def _stream_rag_only_with_capture(
    message: str,
    rag_context: str,
    rag_sources: list[str],
    user_email: str,
    thread_id: str,
    db: AsyncSession,
):
    """Stream strict RAG response and capture full text for persistence."""
    full_response = ""

    async for chunk in stream_rag_context_only_response(
        message=message,
        rag_context=rag_context,
        sources=rag_sources,
        user_email=user_email,
    ):
        if chunk.startswith("data: "):
            text = chunk.replace("data: ", "").replace("\n\n", "")
            if text and not text.startswith("event:"):
                full_response += text
        yield chunk

    if full_response:
        await save_assistant_response(thread_id, full_response, db)


@router.post("/send")
async def send_message(
    request: SendMessageRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Send a message in a thread and get streamed LLM response."""
    try:
        if not current_user.id:
            raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "User ID not found"})
        
        # Verify thread belongs to current user
        thread = await get_thread_by_id(request.thread_id, db)
        if not thread or thread.user_id != current_user.id:
            raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Thread not found"})
        
        # Fetch history from the last N conversation turns.
        messages = await get_last_n_conversation_messages(
            request.thread_id,
            CONVERSATION_MEMORY_SIZE,
            db,
        )
        history = [
            {"role": msg.role, "content": msg.content}
            for msg in messages
        ]
        
        # Build text context from any text-based attachments (code, table, formula).
        attachment_context = await build_attachment_context(request.attachment_ids, db)

        # Build base64 image parts for vision-capable LLM processing.
        image_parts = await build_image_parts(request.attachment_ids, db)

        # If a user sends only attachments, use a small fallback instruction instead
        # of failing request validation or persisting empty user messages.
        user_query = request.message.strip()
        effective_message = user_query
        if not effective_message and request.attachment_ids:
            effective_message = (
                "Summarize the content of the attached file(s). "
                "If multiple files are attached, mention whether they are identical or different."
            )

        # DB search behavior:
        # - Preserve existing behavior: in RAG mode without attachments, route to DB search.
        # - Add requested behavior: in LLM mode, DB-style NL prompts also route to DB search.
        should_run_db_search = (
            not request.attachment_ids
            and (
                request.response_mode == "rag_context"
                or _looks_like_nl_db_request(effective_message)
            )
        )

        if should_run_db_search:
            await save_user_message(request.thread_id, effective_message, db)
            db_result = await execute_nl_db_query(
                nl_query=effective_message,
                user_email=current_user.email,
                db=db,
            )
            response_text = _format_db_search_markdown(db_result)
            stream = _stream_single_message_with_capture(
                response_text=response_text,
                thread_id=request.thread_id,
                db=db,
            )
            return StreamingResponse(stream, media_type="text/event-stream")

        if request.response_mode == "rag_context":
            # Persist the user message once for strict RAG path.
            await save_user_message(request.thread_id, effective_message, db)

            # Resolve and validate attachment records once for consistent handling.
            owned_attachments = []
            for attachment_id in request.attachment_ids:
                record = await get_attachment(attachment_id, db)
                if not record:
                    continue
                if record.uploaded_by != current_user.id:
                    continue
                owned_attachments.append(record)

            # Ensure PDF attachments are indexed for RAG retrieval in RAG mode only.
            pdf_attachments = [
                record
                for record in owned_attachments
                if record.attachment_type == "pdf"
                or record.mime_type == "application/pdf"
                or record.original_filename.lower().endswith(".pdf")
            ]
            pdf_filenames = [record.original_filename for record in pdf_attachments]
            for record in pdf_attachments:
                await ensure_pdf_attachment_indexed(record, current_user.id, db)

            retrieval_query = user_query
            if not retrieval_query and pdf_filenames:
                retrieval_query = (
                    "Summarize key information from the uploaded PDF document: "
                    + ", ".join(pdf_filenames)
                )
            elif not retrieval_query:
                retrieval_query = effective_message

            retrieved_chunks = await retrieve_relevant_chunks(
                query=retrieval_query,
                user_id=current_user.id,
                n_results=4,
            )
            rag_context, rag_sources = _build_rag_context_and_sources(retrieved_chunks)

            # If upload-only retrieval is still empty, retry with filename-only query.
            if not rag_context and pdf_filenames:
                fallback_chunks = await retrieve_relevant_chunks(
                    query=" ".join(pdf_filenames),
                    user_id=current_user.id,
                    n_results=4,
                )
                rag_context, rag_sources = _build_rag_context_and_sources(fallback_chunks)

            # Final fallback: fetch chunks directly by uploaded PDF source metadata.
            if not rag_context and pdf_filenames:
                source_chunks = await retrieve_chunks_for_pdf_sources(
                    user_id=current_user.id,
                    sources=pdf_filenames,
                    max_chunks_per_source=2,
                )
                rag_context, rag_sources = _build_rag_context_and_sources(source_chunks)

            # Non-PDF files are not indexed in vector DB; use extracted file context as fallback.
            if not rag_context and attachment_context.strip():
                rag_context = attachment_context
                rag_sources = ["Attached file context"]

            # Final PDF fallback: read uploaded PDF text directly if retrieval still returns nothing.
            if not rag_context and pdf_filenames:
                direct_parts: list[str] = []
                for record in pdf_attachments:
                    try:
                        extracted_text = (await extract_pdf_text(str(resolve_attachment_path(record.file_path)))).strip()
                        if extracted_text:
                            # Keep prompt size bounded while still preserving meaningful content.
                            direct_parts.append(
                                f"[PDF Source: {record.original_filename}]\n{extracted_text[:12000]}"
                            )
                    except Exception:
                        continue

                if direct_parts:
                    rag_context = "\n\n".join(direct_parts)
                    rag_sources = list(dict.fromkeys(pdf_filenames))

            if not rag_context:
                stream = _stream_single_message_with_capture(
                    response_text="No relevant context found for this query.",
                    thread_id=request.thread_id,
                    db=db,
                )
                return StreamingResponse(stream, media_type="text/event-stream")

            rag_message = effective_message
            if not user_query and request.attachment_ids:
                rag_message = (
                    "Provide a concise summary of the attached file content from the retrieved context. "
                    "If there are multiple files, state whether they appear identical or different."
                )

            stream = _stream_rag_only_with_capture(
                message=rag_message,
                rag_context=rag_context,
                rag_sources=rag_sources,
                user_email=current_user.email,
                thread_id=request.thread_id,
                db=db,
            )
            return StreamingResponse(stream, media_type="text/event-stream")

        # LLM Content mode: do not depend on vector retrieval for response generation.
        rag_context = ""

        # Stream response and capture for saving
        stream = _stream_with_capture(
            message=effective_message,
            history=history,
            user_email=current_user.email,
            user_id=current_user.id,
            thread_id=request.thread_id,
            db=db,
            attachment_context=attachment_context,
            rag_context=rag_context,
            response_mode=request.response_mode,
            image_parts=image_parts or None,
        )

        return StreamingResponse(stream, media_type="text/event-stream")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail={"error": "unexpected", "message": str(e)})

# Keep legacy endpoint for backward compatibility with existing client
@router.post("")
async def chat(
    request: ChatRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    """Legacy chat endpoint (without persistence). Use /send for new code."""
    stream = stream_chat_response(
        message=request.message,
        history=request.history,
        user_email=current_user.email,
        user_id=current_user.id,
    )
    return StreamingResponse(stream, media_type="text/event-stream")
