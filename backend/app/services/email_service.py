import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import aiosmtplib

from ..core.config import settings

logger = logging.getLogger(__name__)


def _smtp_username() -> str | None:
    user = (settings.SMTP_USER or "").strip()
    return user or None


def _smtp_password() -> str | None:
    # Gmail app passwords are commonly copied as 4-char groups with spaces.
    raw = (settings.SMTP_PASSWORD or "").strip()
    normalized = "".join(raw.split())
    return normalized or None


def _is_smtp_configured() -> bool:
    smtp_user = _smtp_username()
    smtp_password = _smtp_password()
    return bool(
        smtp_user
        and smtp_password
        and smtp_password != "your_gmail_app_password_here"
    )


async def send_ticket_created_email(
    to_email: str,
    ticket_id: str | int,
    issue: str,
    category: str,
    priority: str,
    assigned_team: str | None,
) -> None:
    """Send a ticket-created notification email directly via SMTP."""
    if not _is_smtp_configured():
        logger.warning("smtp_not_configured: skipping ticket created email")
        return

    subject = f"[Ticket #{ticket_id}] Support Request Received - {category}"
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; color: #1e293b;">
      <div style="background: #0e7490; padding: 24px 32px; border-radius: 8px 8px 0 0;">
        <h1 style="margin: 0; color: #fff; font-size: 20px;">Ticket Created - #{ticket_id}</h1>
        <p style="margin: 4px 0 0; color: #cffafe; font-size: 13px;">Amzur AI Support Automation</p>
      </div>
      <div style="background: #f8fafc; padding: 24px 32px; border: 1px solid #e2e8f0; border-top: none; border-radius: 0 0 8px 8px;">
        <table style="width: 100%; border-collapse: collapse; font-size: 14px;">
          <tr><td style="padding: 6px 0; color: #64748b; width: 130px;">Issue:</td>
              <td style="padding: 6px 0; color: #1e293b;">{issue}</td></tr>
          <tr><td style="padding: 6px 0; color: #64748b;">Category:</td>
              <td style="padding: 6px 0; color: #1e293b;">{category}</td></tr>
          <tr><td style="padding: 6px 0; color: #64748b;">Priority:</td>
              <td style="padding: 6px 0;">
                <span style="background: {'#fee2e2' if priority == 'High' else '#fef9c3' if priority == 'Medium' else '#dcfce7'};
                             color: {'#991b1b' if priority == 'High' else '#854d0e' if priority == 'Medium' else '#166534'};
                             padding: 2px 10px; border-radius: 12px; font-size: 12px; font-weight: 600;">
                  {priority}
                </span>
              </td></tr>
          <tr><td style="padding: 6px 0; color: #64748b;">Assigned To:</td>
              <td style="padding: 6px 0; color: #1e293b;">{assigned_team or 'Helpdesk'}</td></tr>
        </table>
      </div>
    </div>
    """

    await _send(to_email=to_email, subject=subject, html_body=html_body)


async def send_ticket_closed_email(
    to_email: str,
    ticket_id: str | int,
    issue: str,
) -> None:
    """Send a ticket-closed notification email directly via SMTP."""
    if not _is_smtp_configured():
        logger.warning("smtp_not_configured: skipping ticket closed email")
        return

    subject = f"[Ticket #{ticket_id}] Your Support Request Has Been Closed"
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 600px; margin: 0 auto; color: #1e293b;">
      <div style="background: #15803d; padding: 24px 32px; border-radius: 8px 8px 0 0;">
        <h1 style="margin: 0; color: #fff; font-size: 20px;">Ticket Closed - #{ticket_id}</h1>
      </div>
      <div style="background: #f8fafc; padding: 24px 32px; border: 1px solid #e2e8f0; border-top: none; border-radius: 0 0 8px 8px;">
        <p style="font-size: 14px; margin: 0 0 12px;">Your support ticket has been marked as <strong>Closed</strong>.</p>
        <table style="width: 100%; border-collapse: collapse; font-size: 14px;">
          <tr><td style="padding: 6px 0; color: #64748b; width: 130px;">Ticket ID:</td>
              <td style="padding: 6px 0; color: #1e293b;">#{ticket_id}</td></tr>
          <tr><td style="padding: 6px 0; color: #64748b;">Issue:</td>
              <td style="padding: 6px 0; color: #1e293b;">{issue}</td></tr>
        </table>
      </div>
    </div>
    """

    await _send(to_email=to_email, subject=subject, html_body=html_body)


async def _send(to_email: str, subject: str, html_body: str) -> None:
    """Internal SMTP send helper."""
    smtp_user = _smtp_username()
    smtp_password = _smtp_password()

    if not smtp_user or not smtp_password:
        logger.warning("smtp_not_configured: skipping send", extra={"to": to_email, "subject": subject})
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{settings.SMTP_FROM_NAME} <{smtp_user}>"
    msg["To"] = to_email
    msg.attach(MIMEText(html_body, "html"))

    try:
        logger.info("email_send_attempt", extra={"to": to_email, "subject": subject})
        await aiosmtplib.send(
            msg,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=smtp_user,
            password=smtp_password,
            start_tls=True,
        )
        logger.info("email_sent", extra={"to": to_email, "subject": subject})
    except Exception:
        # Log but never let email failure break the ticket workflow.
        logger.exception("email_send_failed", extra={"to": to_email, "subject": subject})
