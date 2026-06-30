import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from .deps import get_current_user
from ..db.session import get_db
from ..schemas.chat import CurrentUser
from ..schemas.ticket import (
    TicketCloseResponse,
    TicketCreateRequest,
    TicketCreateResponse,
    TicketListResponse,
    TicketResponse,
    TicketStatus,
    TicketStatusUpdateRequest,
)
from ..services.ticket_service import (
    list_tickets,
    set_ticket_status,
    trigger_close_ticket,
    trigger_create_ticket,
)
from ..services.ticket_service import _send_close_email_for_ticket


router = APIRouter(prefix="/tickets", tags=["tickets"])
logger = logging.getLogger(__name__)


@router.post("/create", response_model=TicketCreateResponse)
async def create_ticket(
    request: TicketCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicketCreateResponse:
    """Trigger n8n create-ticket workflow."""
    try:
        # Use explicit form email so notifications can be routed to a requested recipient.
        # Authentication is still required for access control.
        _ = current_user.email
        return await trigger_create_ticket(db=db, user_email=request.user_email, message=request.message)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_request", "message": str(exc)},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail={"error": "workflow_error", "message": str(exc)},
        ) from exc
    except Exception as exc:
        logger.exception("create_ticket_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc


@router.post("/{ticket_id}/close", response_model=TicketCloseResponse)
async def close_ticket(
    ticket_id: int,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicketCloseResponse:
    """Trigger n8n close-ticket workflow and update status in DB directly."""
    try:
        if ticket_id <= 0:
            raise ValueError("ticket_id must be greater than zero")
        result = await trigger_close_ticket(ticket_id=ticket_id, user_email=current_user.email)
        # Always update DB directly — n8n may not reliably write the status change.
        await set_ticket_status(db, current_user.email, ticket_id, "Closed")
        # Send close notification email directly — n8n email step may not have run.
        await _send_close_email_for_ticket(db, ticket_id=ticket_id, user_email=current_user.email)
        return result
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_request", "message": str(exc)},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail={"error": "workflow_error", "message": str(exc)},
        ) from exc
    except Exception as exc:
        logger.exception("close_ticket_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc


@router.get("", response_model=TicketListResponse)
async def get_tickets(
    status: TicketStatus | None = Query(default=None),
    sort_priority: bool = Query(default=False),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicketListResponse:
    """List current user's tickets from Supabase PostgreSQL."""
    try:
        total, tickets = await list_tickets(
            db=db,
            user_email=current_user.email,
            status=status,
            sort_priority=sort_priority,
        )
        return TicketListResponse(total=total, tickets=tickets)
    except Exception as exc:
        logger.exception("list_tickets_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc


@router.patch("/{ticket_id}/status", response_model=TicketResponse)
async def update_ticket_status(
    ticket_id: int,
    request: TicketStatusUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicketResponse:
    """Update ticket status directly for non-closed states from dashboard dropdown."""
    try:
        if request.status == "Closed":
            return await set_ticket_status(db, current_user.email, ticket_id, "Closed")

        return await set_ticket_status(db, current_user.email, ticket_id, request.status)
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail={"error": "not_found", "message": str(exc)},
        ) from exc
    except Exception as exc:
        logger.exception("update_ticket_status_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc
