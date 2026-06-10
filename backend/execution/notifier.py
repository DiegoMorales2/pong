"""
SMTP email alerts. Failure to send NEVER blocks order submission.
"""
import logging
import smtplib
from email.mime.text import MIMEText

from backend.config import settings

logger = logging.getLogger(__name__)


def send_email(subject: str, body: str) -> bool:
    """Send an alert email. Returns True on success, False on failure."""
    if not settings.smtp_user or not settings.alert_email_to:
        logger.debug("Email not configured — skipping alert: %s", subject)
        return False

    try:
        msg = MIMEText(body, "plain")
        msg["Subject"] = f"[PaperBot] {subject}"
        msg["From"] = settings.smtp_user
        msg["To"] = settings.alert_email_to

        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.starttls()
            smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)

        logger.info("Alert email sent: %s", subject)
        return True

    except Exception as e:
        logger.error("Failed to send email '%s': %s", subject, e)
        return False


def send_trade_alert(ticker: str, side: str, qty: float, price: float, dry_run: bool) -> None:
    prefix = "[DRY RUN] " if dry_run else ""
    subject = f"{prefix}Trade Executed: {side.upper()} {qty:.4f} {ticker}"
    body = (
        f"{prefix}Paper trade executed:\n"
        f"  Ticker:    {ticker}\n"
        f"  Side:      {side.upper()}\n"
        f"  Quantity:  {qty:.4f}\n"
        f"  Price:     ${price:.2f}\n"
        f"  Value:     ${qty * price:.2f}\n"
    )
    send_email(subject, body)
