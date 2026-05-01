from typing import Literal
from datetime import datetime

from pydantic import BaseModel, Field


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


class SendMessageRequest(BaseModel):
    """Schema for sending a message."""
    thread_id: str
    message: str = Field(min_length=1)
