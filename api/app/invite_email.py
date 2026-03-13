"""
Envio de e-mail de convite (Fase 13/15).
SMTP configurável via env; fallback para log/print quando SMTP não configurado.
"""
import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.getenv("SMTP_FROM", "").strip() or SMTP_USER


def send_user_invite_email(email: str, invite_link: str, tenant_name: str = "") -> None:
    """
    Envia e-mail com link de convite.
    Se SMTP_HOST estiver configurado, usa SMTP; senão apenas registra o link (dev).
    """
    subject = f"Você foi convidado para acessar {tenant_name or 'o workspace'} na SWAY"
    body = f"""Olá,

Você foi convidado para acessar o workspace {tenant_name or 'o workspace'} na SWAY.

Clique no link abaixo para criar sua conta:

{invite_link}

Este convite expira em 48 horas.

Se você não esperava este convite, ignore este e-mail.
"""
    if SMTP_HOST and SMTP_USER and SMTP_PASSWORD:
        try:
            _send_smtp(email, subject, body)
            logger.info("Invite email sent via SMTP to %s", email)
        except Exception as e:
            logger.warning("SMTP failed for invite to %s: %s", email, e)
            _log_fallback(email, invite_link)
    else:
        _log_fallback(email, invite_link)


def _send_smtp(to_email: str, subject: str, body_plain: str) -> None:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    msg.attach(MIMEText(body_plain, "plain", "utf-8"))
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.starttls()
        smtp.login(SMTP_USER, SMTP_PASSWORD)
        smtp.sendmail(SMTP_FROM, to_email, msg.as_string())


def send_email_with_config(
    host: str,
    port: int,
    user: str,
    password: str,
    from_addr: str,
    to_email: str,
    subject: str,
    body: str,
) -> None:
    """Envia e-mail usando credenciais passadas (ex.: SMTP do TenantSettings). Fase 17."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_email
    msg.attach(MIMEText(body, "plain", "utf-8"))
    with smtplib.SMTP(host, port) as smtp:
        smtp.starttls()
        smtp.login(user, password)
        smtp.sendmail(from_addr, to_email, msg.as_string())


def _log_fallback(email: str, invite_link: str) -> None:
    logger.info("Invite email (no SMTP): to=%s link=%s", email, invite_link)
    print(f"[INVITE] Link para {email}: {invite_link}")
