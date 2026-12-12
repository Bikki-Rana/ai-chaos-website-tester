"""Outgoing email: Resend HTTPS API, SMTP, or a console fallback for local dev."""
import asyncio
import json
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage

import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)


def _sender() -> str:
    return (settings.mail_from or settings.smtp_user).strip()


def _reset_html(text):
    link = next((w for w in text.split() if w.startswith("http")), "")
    return f"""<div style="background:#0b0c0e;padding:32px;font-family:Arial,sans-serif">
<div style="max-width:480px;margin:auto;background:#141518;border-radius:12px;padding:32px;color:#e8e9eb">
<h2 style="margin:0 0 16px;color:#ffffff">AI Chaos Tester</h2>
<p>We received a request to reset your password.</p>
<p style="margin:28px 0"><a href="{link}" style="background:#ffffff;color:#0b0c0e;padding:12px 22px;border-radius:8px;text-decoration:none;font-weight:bold">Reset password</a></p>
<p style="color:#9a9da3;font-size:13px">This link expires in 30 minutes and works once. If you did not ask for this, ignore this email.</p>
</div></div>"""



def _send_resend(to: str, subject: str, text: str) -> None:
    payload = json.dumps(
        {"from": _sender(), "to": [to], "subject": subject, "text": text, "html": _reset_html(text)}
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.resend_api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ai-chaos-tester/0.2",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15):
        pass


def _send_smtp(to: str, subject: str, text: str) -> None:
    msg = EmailMessage()
    msg["From"] = _sender()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    # Google shows app passwords in groups of four; the spaces are not part of it.
    password = settings.smtp_password.replace(" ", "")
    port = settings.smtp_port
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(settings.smtp_host, port, timeout=20, context=context) as server:
            if settings.smtp_user:
                server.login(settings.smtp_user, password)
            server.send_message(msg)
        return
    with smtplib.SMTP(settings.smtp_host, port, timeout=20) as server:
        server.ehlo()
        if settings.smtp_starttls:
            server.starttls(context=context)
            server.ehlo()
        if settings.smtp_user:
            server.login(settings.smtp_user, password)
        server.send_message(msg)


def mail_configured() -> bool:
    return bool(settings.resend_api_key or settings.smtp_host)


async def send_email(to: str, subject: str, text: str) -> bool:
    try:
        if settings.resend_api_key:
            await asyncio.to_thread(_send_resend, to, subject, text)
        elif settings.smtp_host:
            await asyncio.to_thread(_send_smtp, to, subject, text)
        else:
            return False
        logger.info("email_sent", subject=subject)
        return True
    except Exception as exc:
        # Shows up in the Render logs, e.g. SMTPAuthenticationError or TimeoutError.
        logger.error("email_delivery_failed", error_type=type(exc).__name__, error=str(exc)[:200])
        return False


async def send_reset_email(to: str, link: str) -> None:
    subject = "Reset your AI Chaos Tester password"
    text = (
        "Hello,\n\nWe received a request to reset your AI Chaos Tester password.\n\n"
        f"Reset it here (the link expires in 30 minutes):\n{link}\n\n"
        "If you did not ask for this, please ignore this email.\n\nThanks,\nAI Chaos Tester Team"
    )
    if not mail_configured():
        logger.warning("Email is not configured. Password reset link below", to=to, link=link)
        return
    await send_email(to, subject, text)