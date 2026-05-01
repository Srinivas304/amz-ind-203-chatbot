from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.schemas.chat import (
    ChatThreadResponse,
    CreateThreadRequest,
    CurrentUser,
    MessageResponse,
    SendMessageRequest,
    ChatRequest,
    UpdateThreadRequest,
)
from app.services.chat_service import (
    stream_chat_response,
    create_thread,
    delete_thread,
    get_all_threads_for_user,
    get_messages_for_thread,
    get_thread_by_id,
    save_assistant_response,
    update_thread_title,
)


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
    thread_id: str,
    db: AsyncSession,
):
    """Stream response and capture full text for database saving."""
    full_response = ""
    
    async for chunk in stream_chat_response(
        message=message,
        history=history,
        user_email=user_email,
        thread_id=thread_id,
        db=db,
    ):
        # Capture text content (skip SSE formatting)
        if chunk.startswith("data: "):
            text = chunk.replace("data: ", "").replace("\n\n", "")
            if text and not text.startswith("event:"):
                full_response += text
        
        yield chunk
    
    # Save full response to database
    if full_response and full_response != "[DONE]":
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
        
        # Fetch message history for context
        messages = await get_messages_for_thread(request.thread_id, db)
        history = [
            {"role": msg.role, "content": msg.content}
            for msg in messages[-10:]  # Use last 10 messages for context
        ]
        
        # Stream response and capture for saving
        stream = _stream_with_capture(
            message=request.message,
            history=history,
            user_email=current_user.email,
            thread_id=request.thread_id,
            db=db,
        )
        
        return StreamingResponse(stream, media_type="text/event-stream")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(e)},
        )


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
    )
    return StreamingResponse(stream, media_type="text/event-stream")
