from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


TicketPriority = Literal["Low", "Medium", "High"]
TicketStatus = Literal["Open", "In Progress", "Resolved", "Closed"]


class TicketCreateRequest(BaseModel):
    user_email: EmailStr
    message: str = Field(min_length=3, max_length=5000)


class TicketCloseRequest(BaseModel):
    ticket_id: int = Field(gt=0)


class TicketStatusUpdateRequest(BaseModel):
    status: TicketStatus


class TicketResponse(BaseModel):
    ticket_id: int
    user_email: str
    issue: str
    category: str
    priority: TicketPriority
    summary: str
    response: str
    status: TicketStatus
    assigned_team: str | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class TicketCreateResponse(BaseModel):
    success: bool
    message: str
    ticket_id: int | None = None


class TicketCloseResponse(BaseModel):
    success: bool
    message: str
    ticket_id: int


class TicketListResponse(BaseModel):
    total: int
    tickets: list[TicketResponse]
