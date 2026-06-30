import logging
from collections.abc import Sequence
from datetime import datetime, timezone

import httpx
from sqlalchemy import case, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import settings
from ..models.ticket import Ticket
from ..schemas.ticket import (
    TicketCloseResponse,
    TicketCreateResponse,
    TicketResponse,
    TicketStatus,
)
from .email_service import send_ticket_closed_email, send_ticket_created_email


logger = logging.getLogger(__name__)


def _derive_category_priority(issue: str) -> tuple[str, str]:
    """Best-effort local classifier for fallback insertion when n8n DB step fails."""
    msg = issue.lower()

    if any(token in msg for token in ["login", "signin", "sign in", "password", "auth", "otp"]):
        return "Authentication", "High"
    if any(token in msg for token in ["payment", "invoice", "billing", "transaction", "refund", "card"]):
        return "Payment", "High"
    if any(token in msg for token in ["error", "bug", "slow", "timeout", "performance", "crash", "500", "404"]):
        return "Technical", "Medium"
    if any(token in msg for token in ["how", "where", "when", "question", "help", "information"]):
        return "General Inquiry", "Low"
    return "Other", "Low"


def _derive_team(priority: str) -> str:
    if priority == "High":
        return "L2 Incident Team"
    if priority == "Medium":
        return "Application Support"
    return "Helpdesk"


async def _insert_ticket_fallback(
    db: AsyncSession,
    user_email: str,
    issue: str,
) -> str:
    """Persist a minimal ticket record when n8n automation could not write to Supabase."""
    category, priority = _derive_category_priority(issue)
    summary = (issue or "").strip()[:180] or "Support ticket created"
    response = (
        "Your ticket has been logged. Our support team will review it shortly and respond with next steps."
    )

    # Legacy Supabase table uses TEXT ticket_id with no default value.
    ticket_ref = str(int(datetime.now(timezone.utc).timestamp() * 1000))

    await db.execute(
        text(
            """
            INSERT INTO tickets (ticket_id, user_email, issue, category, priority, summary, response, status, assigned_team)
            VALUES (:ticket_id, :user_email, :issue, :category, :priority, :summary, :response, :status, :assigned_team)
            """
        ),
        {
            "ticket_id": ticket_ref,
            "user_email": user_email,
            "issue": issue,
            "category": category,
            "priority": priority,
            "summary": summary,
            "response": response,
            "status": "Open",
            "assigned_team": _derive_team(priority),
        },
    )
    await db.commit()
    return ticket_ref


async def ensure_ticket_schema_compat(db: AsyncSession) -> None:
    """Ensure legacy tickets tables have columns required by the current API model."""
    await db.execute(
        text(
            """
            ALTER TABLE IF EXISTS tickets
            ADD COLUMN IF NOT EXISTS summary TEXT NOT NULL DEFAULT ''
            """
        )
    )
    await db.execute(
        text(
            """
            ALTER TABLE IF EXISTS tickets
            ADD COLUMN IF NOT EXISTS response TEXT NOT NULL DEFAULT ''
            """
        )
    )
    await db.execute(
        text(
            """
            ALTER TABLE IF EXISTS tickets
            ADD COLUMN IF NOT EXISTS assigned_team TEXT
            """
        )
    )
    await db.commit()


def _priority_sort_column() -> object:
    """Sort High > Medium > Low using a deterministic SQL CASE expression."""
    return case(
        (Ticket.priority == "High", 1),
        (Ticket.priority == "Medium", 2),
        (Ticket.priority == "Low", 3),
        else_=4,
    )


def _to_schema(ticket: Ticket) -> TicketResponse:
    return TicketResponse.model_validate(ticket)


async def trigger_create_ticket(
    db: AsyncSession,
    user_email: str,
    message: str,
) -> TicketCreateResponse:
    """Call n8n create-ticket workflow; n8n inserts the row and sends notification email."""
    if not settings.N8N_WEBHOOK_URL:
        raise ValueError("N8N_WEBHOOK_URL is not configured")

    payload = {
        "action": "create",
        "user_email": user_email,
        "message": message,
    }

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if settings.N8N_WEBHOOK_SECRET:
        headers["x-webhook-secret"] = settings.N8N_WEBHOOK_SECRET

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                settings.N8N_WEBHOOK_URL,
                json=payload,
                headers=headers,
            )
            response.raise_for_status()
            body = response.json() if response.content else {}
    except httpx.HTTPError as exc:
        logger.exception("n8n_create_ticket_failed")
        raise RuntimeError(f"Failed to call create webhook: {exc}") from exc

    # n8n sometimes returns arrays or nested payloads depending on Respond to Webhook node shape.
    if isinstance(body, list) and body:
        body = body[0]
    if not isinstance(body, dict):
        body = {}

    await ensure_ticket_schema_compat(db)

    ticket_id_raw = body.get("ticket_id")
    ticket_id: int | None = None
    if isinstance(ticket_id_raw, int):
        ticket_id = ticket_id_raw
    elif isinstance(ticket_id_raw, str) and ticket_id_raw.isdigit():
        ticket_id = int(ticket_id_raw)

    created_ticket: Ticket | None = None

    if ticket_id is not None:
        stmt = select(Ticket).where(Ticket.ticket_id == ticket_id)
        result = await db.execute(stmt)
        created_ticket = result.scalar_one_or_none()
    else:
        # Fallback for workflows that do not explicitly return ticket_id.
        stmt = (
            select(Ticket)
            .where(Ticket.user_email == user_email, Ticket.issue == message)
            .order_by(Ticket.created_at.desc())
            .limit(1)
        )
        result = await db.execute(stmt)
        created_ticket = result.scalar_one_or_none()
        if created_ticket is not None:
            ticket_id = created_ticket.ticket_id

    if created_ticket is None:
        if settings.N8N_CREATE_DB_FALLBACK_ENABLED:
            logger.warning("n8n_create_no_db_row_falling_back", extra={"user_email": user_email})
            fallback_ticket_ref = await _insert_ticket_fallback(db, user_email=user_email, issue=message)
            ticket_id = int(fallback_ticket_ref) if fallback_ticket_ref.isdigit() else None
            # n8n email step did not run — send directly via SMTP.
            category, priority = _derive_category_priority(message)
            await send_ticket_created_email(
                to_email=user_email,
                ticket_id=ticket_id or fallback_ticket_ref,
                issue=message,
                category=category,
                priority=priority,
                assigned_team=_derive_team(priority),
            )
            return TicketCreateResponse(
                success=True,
                message="Ticket created successfully.",
                ticket_id=ticket_id,
            )

        raise RuntimeError(
            "Ticket workflow responded, but no ticket was inserted in Supabase. "
            "Verify n8n Postgres node credentials/query and rerun."
        )

    # n8n succeeded — send confirmation via SMTP so delivery is guaranteed.
    await send_ticket_created_email(
        to_email=user_email,
        ticket_id=ticket_id or "",
        issue=message,
        category=created_ticket.category if created_ticket else "",
        priority=created_ticket.priority if created_ticket else "Low",
        assigned_team=created_ticket.assigned_team if created_ticket else None,
    )

    return TicketCreateResponse(
        success=True,
        message=str(body.get("message", "Ticket created successfully")),
        ticket_id=ticket_id,
    )


async def trigger_close_ticket(ticket_id: int, user_email: str) -> TicketCloseResponse:
    """Call n8n close-ticket workflow; n8n updates status and sends closure email."""
    webhook_url = settings.N8N_CLOSED_TICKET_WEBHOOK_URL or settings.N8N_WEBHOOK_URL
    if not webhook_url:
        raise ValueError("N8N_CLOSED_TICKET_WEBHOOK_URL or N8N_WEBHOOK_URL must be configured")

    payload = {
        "action": "close",
        "ticket_id": ticket_id,
        "user_email": user_email,
    }

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if settings.N8N_WEBHOOK_SECRET:
        headers["x-webhook-secret"] = settings.N8N_WEBHOOK_SECRET

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                webhook_url,
                json=payload,
                headers=headers,
            )
            response.raise_for_status()
            body = response.json() if response.content else {}
    except httpx.HTTPError as exc:
        logger.exception("n8n_close_ticket_failed")
        raise RuntimeError(f"Failed to call close webhook: {exc}") from exc

    return TicketCloseResponse(
        success=True,
        message=str(body.get("message", "Ticket closed workflow started")),
        ticket_id=ticket_id,
    )


async def _send_close_email_for_ticket(db: AsyncSession, ticket_id: int, user_email: str) -> None:
    """Fetch ticket issue text and send a close notification email."""
    try:
        result = await db.execute(
            text("SELECT issue FROM tickets WHERE ticket_id::text = :tid"),
            {"tid": str(ticket_id)},
        )
        row = result.mappings().first()
        issue = str(row["issue"]) if row else "Support ticket"
    except Exception:
        issue = "Support ticket"
    await send_ticket_closed_email(to_email=user_email, ticket_id=ticket_id, issue=issue)


async def list_tickets(
    db: AsyncSession,
    user_email: str,
    status: TicketStatus | None = None,
    sort_priority: bool = False,
) -> tuple[int, list[TicketResponse]]:
    await ensure_ticket_schema_compat(db)

    stmt = select(Ticket).where(Ticket.user_email == user_email)

    if status:
        stmt = stmt.where(Ticket.status == status)

    if sort_priority:
        stmt = stmt.order_by(_priority_sort_column(), Ticket.created_at.desc())
    else:
        stmt = stmt.order_by(Ticket.created_at.desc())

    result = await db.execute(stmt)
    rows: Sequence[Ticket] = result.scalars().all()
    tickets = [_to_schema(item) for item in rows]
    return len(tickets), tickets


async def set_ticket_status(
    db: AsyncSession,
    user_email: str,
    ticket_id: int,
    status: TicketStatus,
) -> TicketResponse:
    await ensure_ticket_schema_compat(db)

    # The live Supabase table stores ticket_id as TEXT, so we always compare via
    # ::text cast to avoid "operator does not exist: text = integer" errors.
    update_result = await db.execute(
        text(
            "UPDATE tickets SET status = :status "
            "WHERE ticket_id::text = :ticket_id AND user_email = :user_email "
            "RETURNING ticket_id, user_email, issue, category, priority, "
            "summary, response, status, assigned_team, created_at"
        ),
        {"status": status, "ticket_id": str(ticket_id), "user_email": user_email},
    )
    await db.commit()
    row = update_result.mappings().first()

    if row is None:
        raise ValueError("Ticket not found")

    tid_raw = str(row["ticket_id"])
    return TicketResponse(
        ticket_id=int(tid_raw) if tid_raw.isdigit() else 0,
        user_email=str(row["user_email"]),
        issue=str(row.get("issue", "")),
        category=str(row.get("category", "Other")),
        priority=str(row.get("priority", "Low")),
        summary=str(row.get("summary", "")),
        response=str(row.get("response", "")),
        status=status,
        assigned_team=row.get("assigned_team"),
        created_at=row["created_at"],
    )
