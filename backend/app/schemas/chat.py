from typing import Literal
from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class ChatHistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    history: list[ChatHistoryItem] = Field(default_factory=list)


class CurrentUser(BaseModel):
    id: str | None = None
    email: str


class MessageResponse(BaseModel):
    """Schema for message response."""
    id: str
    thread_id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class ChatThreadResponse(BaseModel):
    """Schema for chat thread response."""
    id: str
    user_id: str
    title: str | None
    created_at: datetime

    class Config:
        from_attributes = True


class ChatThreadWithMessages(BaseModel):
    """Schema for chat thread with messages."""
    thread: ChatThreadResponse
    messages: list[MessageResponse]


class CreateThreadRequest(BaseModel):
    """Schema for creating a new thread."""
    title: str | None = None


class UpdateThreadRequest(BaseModel):
    """Schema for renaming a thread."""
    title: str = Field(min_length=1, max_length=255)


ResponseMode = Literal["rag_context", "llm_content"]


class SendMessageRequest(BaseModel):
    """Schema for sending a message."""
    thread_id: str
    message: str = ""
    attachment_ids: list[str] = Field(default_factory=list)
    response_mode: ResponseMode = "llm_content"

    @model_validator(mode="after")
    def validate_message_or_attachment(self):
        if not self.message.strip() and not self.attachment_ids:
            raise ValueError("Either message or at least one attachment is required")
        return self
