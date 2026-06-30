from collections.abc import AsyncGenerator, Mapping
import base64
from datetime import datetime
import re
from uuid import uuid4

from langchain_core.messages import HumanMessage, SystemMessage
from openai import OpenAIError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.chains.chat_chain import chat_chain
from ..ai.llm import llm, openai_client
from ..core.config import settings
from ..models.chat_thread import ChatThread
from ..models.message import Message
from ..schemas.chat import ChatHistoryItem, ChatThreadResponse, MessageResponse
from ..services.attachment_service import save_generated_image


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


def _limit_to_last_n_conversations(
    history: list[ChatHistoryItem | Mapping[str, str]],
    conversation_count: int,
) -> list[ChatHistoryItem]:
    """Keep only the last N user-led conversation turns from history."""
    normalized_history = [_coerce_history_item(item) for item in history]

    turns: list[list[ChatHistoryItem]] = []
    current_turn: list[ChatHistoryItem] = []

    for item in normalized_history:
        if item.role == "user":
            if current_turn:
                turns.append(current_turn)
            current_turn = [item]
            continue

        if current_turn:
            current_turn.append(item)

    if current_turn:
        turns.append(current_turn)

    selected_turns = turns[-conversation_count:] if turns else []
    return [item for turn in selected_turns for item in turn]


def _clean_fact_value(value: str) -> str:
    return value.strip().strip(" .,!?:;\"'")


def _build_user_fact_memory(history: list[ChatHistoryItem | Mapping[str, str]]) -> str:
    """Extract stable user facts from recent user messages."""
    facts: dict[str, str] = {}

    for item in history:
        normalized_item = _coerce_history_item(item)
        if normalized_item.role != "user":
            continue

        content = normalized_item.content.strip()

        name_match = re.search(r"\bmy name is\s+([a-zA-Z][a-zA-Z .'-]{0,60})", content, re.IGNORECASE)
        if name_match:
            facts["name"] = _clean_fact_value(name_match.group(1))

        native_match = re.search(
            r"\b(?:i am from|i'm from|my native place is|native place is)\s+([a-zA-Z][a-zA-Z .'-]{0,80})",
            content,
            re.IGNORECASE,
        )
        if native_match:
            facts["native_place"] = _clean_fact_value(native_match.group(1))

        work_match = re.search(
            r"\b(?:i work at|i work for|i am working at|i'm working at|i work in)\s+([a-zA-Z0-9 .,&'-]{1,100})",
            content,
            re.IGNORECASE,
        )
        if work_match:
            facts["work"] = _clean_fact_value(work_match.group(1))

        hobbies_match = re.search(
            r"\b(?:my hobbies are|my hobby is|i like|i love)\s+([a-zA-Z0-9 ,&'-]{1,120})",
            content,
            re.IGNORECASE,
        )
        if hobbies_match:
            facts["hobbies"] = _clean_fact_value(hobbies_match.group(1))

    if not facts:
        return "(none)"

    lines: list[str] = []
    if "name" in facts:
        lines.append(f"name: {facts['name']}")
    if "native_place" in facts:
        lines.append(f"native_place: {facts['native_place']}")
    if "work" in facts:
        lines.append(f"work: {facts['work']}")
    if "hobbies" in facts:
        lines.append(f"hobbies: {facts['hobbies']}")

    return "\n".join(lines)


# Configuration for conversation memory
CONVERSATION_MEMORY_SIZE = 5  # Number of previous conversation turns (user+assistant pairs)

_COMPARISON_REQUEST_PATTERN = re.compile(
    r"\b(compare|comparison|difference|differences|different|vs\.?|versus)\b",
    re.IGNORECASE,
)

_IMAGE_INTENT_PATTERN = re.compile(
    r"(?:\b(create|generate|make|design|draw|illustrate|render)\b.*\b(image|picture|photo|art|logo|icon|illustration|cartoon|mockup|ui)\b)|"
    r"(?:\b(image|picture|photo|art|logo|icon|illustration|cartoon|mockup|ui)\b.*\b(create|generate|make|design|draw|illustrate|render)\b)",
    re.IGNORECASE,
)


def get_message_memory_size() -> int:
    """Convert conversation turns to message count for history retrieval."""
    return CONVERSATION_MEMORY_SIZE * 2


def _is_comparison_request(message: str) -> bool:
    return bool(_COMPARISON_REQUEST_PATTERN.search(message))


def _is_image_generation_request(message: str) -> bool:
    normalized = " ".join(message.split()).lower()
    if not normalized:
        return False

    direct_prefixes = (
        "create an image",
        "generate an image",
        "create image",
        "generate image",
        "create a logo",
        "generate a logo",
        "create a cartoon",
        "generate a dashboard ui mockup",
    )
    if any(normalized.startswith(prefix) for prefix in direct_prefixes):
        return True

    return bool(_IMAGE_INTENT_PATTERN.search(normalized))


def _build_generated_image_markdown(url: str, prompt: str) -> str:
    safe_prompt = prompt.replace("]", "").replace("[", "").strip()
    alt_text = safe_prompt[:80] if safe_prompt else "Generated image"
    return f"![{alt_text}]({url})"


async def _generate_image_response(
    prompt: str,
    user_email: str,
    db: AsyncSession | None,
    user_id: str | None,
) -> str:
    fallback_model = "gemini/imagen-4.0-fast-generate-001"
    model_to_use = settings.IMAGE_GEN_MODEL

    try:
        response = openai_client.images.generate(
            model=model_to_use,
            prompt=prompt,
            size="1024x1024",
            response_format="b64_json",
            user=user_email,
            extra_body={
                "metadata": {
                    "application": settings.APP_NAME,
                    "environment": settings.ENVIRONMENT,
                }
            },
        )
    except OpenAIError as exc:
        err_text = str(exc).lower()
        denied = "key_model_access_denied" in err_text or "not allowed to access model" in err_text
        if denied and model_to_use != fallback_model:
            response = openai_client.images.generate(
                model=fallback_model,
                prompt=prompt,
                size="1024x1024",
                response_format="b64_json",
                user=user_email,
                extra_body={
                    "metadata": {
                        "application": settings.APP_NAME,
                        "environment": settings.ENVIRONMENT,
                    }
                },
            )
        else:
            raise

    data_items = getattr(response, "data", None) or []
    if not data_items:
        raise ValueError("Image generation returned no data")

    item = data_items[0]
    image_url = getattr(item, "url", None)
    if image_url:
        return _build_generated_image_markdown(image_url, prompt)

    b64_json = getattr(item, "b64_json", None)
    if not b64_json:
        raise ValueError("Image generation response did not include url or b64 data")

    if not db or not user_id:
        return _build_generated_image_markdown(f"data:image/png;base64,{b64_json}", prompt)

    image_bytes = base64.b64decode(b64_json)
    attachment = await save_generated_image(
        image_bytes=image_bytes,
        user_id=user_id,
        db=db,
        original_filename="generated-image.png",
        mime_type="image/png",
    )
    local_url = f"/api/attachments/{attachment.id}/content"
    return _build_generated_image_markdown(local_url, prompt)


def _normalize_comparison_item(value: str) -> str:
    cleaned = re.sub(r"^(the|a|an)\s+", "", value.strip(), flags=re.IGNORECASE)
    cleaned = cleaned.strip(" .,!?:;\"'()[]")
    return cleaned[:40] if cleaned else ""


def _extract_comparison_items(message: str) -> list[str]:
    normalized = " ".join(message.split())

    between_match = re.search(
        r"\b(?:difference|differences|compare|comparison)\s+between\s+(.+?)\s+and\s+(.+?)(?:[?.!]|$)",
        normalized,
        re.IGNORECASE,
    )
    if between_match:
        return [
            item
            for item in (
                _normalize_comparison_item(between_match.group(1)),
                _normalize_comparison_item(between_match.group(2)),
            )
            if item
        ]

    vs_parts = [
        _normalize_comparison_item(part)
        for part in re.split(r"\bvs\.?\b|\bversus\b", normalized, flags=re.IGNORECASE)
    ]
    vs_parts = [part for part in vs_parts if part]
    if len(vs_parts) >= 2:
        return vs_parts[:4]

    return []


def _build_comparison_instruction(message: str) -> str:
    items = _extract_comparison_items(message)
    if len(items) < 2:
        items = ["Item 1", "Item 2"]

    headers = ["Feature/Aspect", *items]
    header_row = "| " + " | ".join(headers) + " |"
    separator_row = "| " + " | ".join(["---"] * len(headers)) + " |"

    return (
        "Return only a markdown comparison table. Do not include prose before or after the table.\n"
        f"Use this exact header row:\n{header_row}\n{separator_row}\n"
        "Add one row per feature or aspect. Keep the number of columns consistent across all rows."
    )


_VISION_SYSTEM_PROMPT = (
    "You are a helpful assistant analyzing images and data. Keep responses concise and accurate. "
    "Follow any explicit formatting instruction in the user message exactly."
)

_RAG_ONLY_SYSTEM_PROMPT = (
    "You are a strict retrieval-grounded assistant. Answer using only the provided retrieved context. "
    "Do not use outside knowledge. If retrieved context is present, provide a best-effort answer from it. "
    "Reply exactly 'No relevant context found for this query.' only when retrieved context is empty or unusable."
)


async def stream_rag_context_only_response(
    message: str,
    rag_context: str,
    sources: list[str],
    user_email: str,
) -> AsyncGenerator[str, None]:
    """Stream an answer that is strictly grounded in retrieved RAG context."""
    source_lines = "\n".join(f"- {source}" for source in sources) if sources else "- (no source metadata available)"
    prompt = (
        "Retrieved context:\n"
        f"{rag_context}\n\n"
        "User query:\n"
        f"{message}\n\n"
        "Response rules:\n"
        "1) Answer only from Retrieved context.\n"
        "2) If Retrieved context is non-empty, provide a best-effort summary/answer from it.\n"
        "3) Output exactly: No relevant context found for this query. only if Retrieved context is empty or unusable.\n"
        "4) If an answer is available, append a final section exactly titled 'Sources:' and list sources as bullets.\n"
        "Available sources:\n"
        f"{source_lines}"
    )

    try:
        lc_messages = [
            SystemMessage(content=_RAG_ONLY_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]

        async for token in llm.astream(
            lc_messages,
            config={"metadata": {"user_email": user_email}},
        ):
            if hasattr(token, "content"):
                yield f"data: {token.content}\n\n"
            else:
                yield f"data: {token}\n\n"

        yield "event: done\ndata: \n\n"
    except OpenAIError as exc:
        yield f"event: error\ndata: llm_error: {str(exc)}\n\n"
    except Exception as exc:
        yield f"event: error\ndata: unexpected: {str(exc)}\n\n"


async def stream_chat_response(
    message: str,
    history: list[ChatHistoryItem | Mapping[str, str]],
    user_email: str,
    user_id: str | None = None,
    thread_id: str | None = None,
    db: AsyncSession | None = None,
    attachment_context: str = "",
    rag_context: str = "",
    response_mode: str = "llm_content",
    image_parts: list[dict] | None = None,
) -> AsyncGenerator[str, None]:
    """Stream chat response from LLM and optionally save to database.

    When image_parts is non-empty, the LLM is called directly with a
    multi-modal HumanMessage (text + base64 image_url parts) so the
    vision-capable model can actually analyse the image content.
    """
    recent_history = _limit_to_last_n_conversations(history, CONVERSATION_MEMORY_SIZE)
    formatted_history = _format_history(recent_history)
    memory = _build_user_fact_memory(recent_history)

    # Prepend retrieved RAG context and attachment content to the user message.
    prefixed_context_parts = [part for part in (rag_context, attachment_context) if part]
    combined_context = "\n\n".join(prefixed_context_parts)
    full_message = f"{combined_context}\n\n{message}".strip() if combined_context else message

    if response_mode == "llm_content":
        full_message = (
            "[RESPONSE MODE: LLM Content]\n"
            "Answer from general model knowledge. Do not rely on vector-store retrieved context.\n\n"
            f"{full_message}"
        )

    if _is_comparison_request(message):
        full_message = f"{_build_comparison_instruction(message)}\n\nUser request:\n{full_message}"

    # Save user message to database if db session is provided
    if db and thread_id:
        await save_user_message(thread_id, message, db)

    try:
        if _is_image_generation_request(message):
            generated_markdown = await _generate_image_response(
                prompt=message,
                user_email=user_email,
                db=db,
                user_id=user_id,
            )
            yield f"data: {generated_markdown}\n\n"
            yield "event: done\ndata: \n\n"
            return

        if image_parts:
            # --- Vision path: send image(s) + text as multi-modal HumanMessage ---
            preamble = (
                f"User fact memory:\n{memory}\n\n"
                f"Conversation history:\n{formatted_history}\n\n"
                f"User message:\n{full_message}"
            )
            human_content: list[dict] = [{"type": "text", "text": preamble}]
            human_content.extend(image_parts)

            lc_messages = [
                SystemMessage(content=_VISION_SYSTEM_PROMPT),
                HumanMessage(content=human_content),
            ]

            async for token in llm.astream(
                lc_messages,
                config={"metadata": {"user_email": user_email}},
            ):
                if hasattr(token, "content"):
                    yield f"data: {token.content}\n\n"
                else:
                    yield f"data: {token}\n\n"
        else:
            # --- Text-only path: use existing LCEL chain ---
            payload = {
                "message": full_message,
                "history": formatted_history,
                "memory": memory,
            }
            async for token in chat_chain.astream(
                payload,
                config={"metadata": {"user_email": user_email}},
            ):
                yield f"data: {token}\n\n"

        yield "event: done\ndata: \n\n"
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


async def get_last_n_messages(thread_id: str, n: int, db: AsyncSession) -> list[MessageResponse]:
    """
    Fetch the last N messages for a thread, ordered by creation date (oldest first).
    Useful for conversation context/memory.
    """
    # First get all messages to determine how many there are
    stmt = select(Message).where(Message.thread_id == thread_id).order_by(Message.created_at.asc())
    result = await db.execute(stmt)
    messages = result.scalars().all()
    
    # Return only the last N messages, maintaining oldest-first order
    last_messages = messages[-n:] if messages else []
    return [MessageResponse.model_validate(msg) for msg in last_messages]


async def get_last_n_conversation_messages(
    thread_id: str,
    conversation_count: int,
    db: AsyncSession,
) -> list[MessageResponse]:
    """
    Fetch messages belonging to the last N conversation turns.

    A conversation turn starts with a user message and includes following
    assistant messages until the next user message.
    """
    stmt = select(Message).where(Message.thread_id == thread_id).order_by(Message.created_at.asc(), Message.id.asc())
    result = await db.execute(stmt)
    messages = result.scalars().all()

    turns: list[list[Message]] = []
    current_turn: list[Message] = []

    for msg in messages:
        if msg.role == "user":
            if current_turn:
                turns.append(current_turn)
            current_turn = [msg]
            continue

        # Ignore assistant messages that appear before any user message.
        if current_turn:
            current_turn.append(msg)

    if current_turn:
        turns.append(current_turn)

    selected_turns = turns[-conversation_count:] if turns else []
    flattened_messages = [msg for turn in selected_turns for msg in turn]

    return [MessageResponse.model_validate(msg) for msg in flattened_messages]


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
