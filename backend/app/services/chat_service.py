from collections.abc import AsyncGenerator, Mapping
from datetime import datetime
from uuid import uuid4

from openai import OpenAIError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.chains.chat_chain import chat_chain
from app.models.chat_thread import ChatThread
from app.models.message import Message
from app.schemas.chat import ChatHistoryItem, ChatThreadResponse, MessageResponse


def _generate_thread_title(content: str) -> str:
    normalized = " ".join(content.split())
    if not normalized:
        return "Untitled"

    max_length = 60
    if len(normalized) <= max_length:
        return normalized

    shortened = normalized[: max_length - 3].rstrip()
    return f"{shortened}..."


def _coerce_history_item(item: ChatHistoryItem | Mapping[str, str]) -> ChatHistoryItem:
    if isinstance(item, ChatHistoryItem):
        return item

    return ChatHistoryItem.model_validate(item)


def _format_history(history: list[ChatHistoryItem | Mapping[str, str]]) -> str:
    if not history:
        return "(empty)"

    lines: list[str] = []
    for item in history:
        normalized_item = _coerce_history_item(item)
        lines.append(f"{normalized_item.role}: {normalized_item.content}")
    return "\n".join(lines)


async def stream_chat_response(
    message: str,
    history: list[ChatHistoryItem | Mapping[str, str]],
    user_email: str,
    thread_id: str | None = None,
    db: AsyncSession | None = None,
) -> AsyncGenerator[str, None]:
    """Stream chat response from LLM and optionally save to database."""
    payload = {
        "message": message,
        "history": _format_history(history),
    }

    # Save user message to database if db session is provided
    if db and thread_id:
        await save_user_message(thread_id, message, db)

    try:
        async for token in chat_chain.astream(
            payload,
            config={"metadata": {"user_email": user_email}},
        ):
            yield f"data: {token}\n\n"

        yield "event: done\ndata: [DONE]\n\n"

        # Note: Full response assembly should be done by the route handler
        # to capture complete text before saving
    except OpenAIError as exc:
        yield f"event: error\ndata: llm_error: {str(exc)}\n\n"
    except Exception as exc:
        yield f"event: error\ndata: unexpected: {str(exc)}\n\n"


# Database operations

async def create_thread(user_id: str, title: str | None, db: AsyncSession) -> ChatThreadResponse:
    """Create a new chat thread for a user."""
    new_thread = ChatThread(
        id=str(uuid4()),
        user_id=user_id,
        title=title,
        created_at=datetime.utcnow(),
    )
    
    db.add(new_thread)
    await db.commit()
    await db.refresh(new_thread)
    
    return ChatThreadResponse.model_validate(new_thread)


async def save_user_message(thread_id: str, content: str, db: AsyncSession) -> MessageResponse:
    """Save user message to database."""
    thread_result = await db.execute(select(ChatThread).where(ChatThread.id == thread_id))
    thread = thread_result.scalar_one_or_none()

    if thread and (not thread.title or thread.title == "New Chat"):
        thread.title = _generate_thread_title(content)

    new_message = Message(
        id=str(uuid4()),
        thread_id=thread_id,
        role="user",
        content=content,
        created_at=datetime.utcnow(),
    )
    
    db.add(new_message)
    await db.commit()
    await db.refresh(new_message)
    
    return MessageResponse.model_validate(new_message)


async def save_assistant_response(thread_id: str, content: str, db: AsyncSession) -> MessageResponse:
    """Save assistant response to database."""
    new_message = Message(
        id=str(uuid4()),
        thread_id=thread_id,
        role="assistant",
        content=content,
        created_at=datetime.utcnow(),
    )
    
    db.add(new_message)
    await db.commit()
    await db.refresh(new_message)
    
    return MessageResponse.model_validate(new_message)


async def get_all_threads_for_user(user_id: str, db: AsyncSession) -> list[ChatThreadResponse]:
    """Fetch all threads for a user, ordered by creation date (newest first)."""
    stmt = select(ChatThread).where(ChatThread.user_id == user_id).order_by(ChatThread.created_at.desc())
    result = await db.execute(stmt)
    threads = result.scalars().all()
    
    return [ChatThreadResponse.model_validate(thread) for thread in threads]


async def get_messages_for_thread(thread_id: str, db: AsyncSession) -> list[MessageResponse]:
    """Fetch all messages for a thread, ordered by creation date (oldest first)."""
    stmt = select(Message).where(Message.thread_id == thread_id).order_by(Message.created_at.asc())
    result = await db.execute(stmt)
    messages = result.scalars().all()
    
    return [MessageResponse.model_validate(msg) for msg in messages]


async def get_thread_by_id(thread_id: str, db: AsyncSession) -> ChatThreadResponse | None:
    """Fetch a specific thread by ID."""
    stmt = select(ChatThread).where(ChatThread.id == thread_id)
    result = await db.execute(stmt)
    thread = result.scalar_one_or_none()
    
    if not thread:
        return None
    
    return ChatThreadResponse.model_validate(thread)


async def update_thread_title(thread_id: str, title: str, db: AsyncSession) -> ChatThreadResponse | None:
    """Rename a thread."""
    stmt = select(ChatThread).where(ChatThread.id == thread_id)
    result = await db.execute(stmt)
    thread = result.scalar_one_or_none()

    if not thread:
        return None

    thread.title = title.strip()
    await db.commit()
    await db.refresh(thread)
    return ChatThreadResponse.model_validate(thread)


async def delete_thread(thread_id: str, db: AsyncSession) -> bool:
    """Delete a thread and its messages."""
    thread_result = await db.execute(select(ChatThread).where(ChatThread.id == thread_id))
    thread = thread_result.scalar_one_or_none()

    if not thread:
        return False

    await db.execute(delete(Message).where(Message.thread_id == thread_id))
    await db.delete(thread)
    await db.commit()
    return True
