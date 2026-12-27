"""Email service — sends emails via Resend API or SMTP.

Transport priority:
  1. RESEND_API_KEY set → use Resend API (managed, best deliverability)
  2. SMTP_HOST set     → use SMTP (self-hosted)
  3. Neither           → log and skip (dev mode, no error)
"""

import base64
import logging
import smtplib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from enum import Enum
from pathlib import Path

import httpx
from jinja2 import Environment, FileSystemLoader, TemplateNotFound, select_autoescape
from sqlalchemy import text

from app.core.email_branding import EmailBranding, get_email_branding
from app.core.email_text import html_to_text
from app.core.money import money_filter
from app.db import session as db_session
from app.domains.mailing.mailing_config import (
    ResolvedMailing,
    env_only_mailing_config,
    resolve_mailing_config,
)
from app.domains.mailing.mailing_health import record_outcome as record_send_outcome
from app.domains.mailing.policy import GUARDIAN_COPY
from app.domains.mailing.policy import always_sends as template_always_sends
from app.domains.mailing.policy import honours_member_opt_out
from app.domains.mailing.policy import is_enabled as is_template_enabled

logger = logging.getLogger(__name__)


class EmailOutcome(str, Enum):
    """Why an email did or did not go out.

    ``SUPPRESSED`` is not a failure: the template is switched off in Settings,
    which is the default for everything but the account-access mails. A caller
    that records its result for a human has to tell the two apart, or it reports
    the organization's own configuration as a broken mail transport (#219).

    ``OPTED_OUT`` is also not a failure, and is a different fact again: the
    organization has this template switched on and the member asked not to
    receive it (#230). An admin reading a delivery record needs to see their own
    setting and a member's choice as two different answers.
    """

    SENT = "sent"
    SUPPRESSED = "suppressed"
    OPTED_OUT = "opted_out"
    FAILED = "failed"


class EmailFailure(str, Enum):
    """Why a send failed, coarse enough to show to an admin.

    A transport's own exception text can carry request ids, endpoint URLs or a
    fragment of a credential, and the screens that show it are reachable with
    less than ``settings.integrations.write`` — so it is mapped, not passed on.
    """

    NO_PROVIDER = "no_provider"
    INVALID_CREDENTIALS = "invalid_credentials"
    REJECTED_RECIPIENT = "rejected_recipient"
    RATE_LIMITED = "rate_limited"
    TRANSPORT_UNAVAILABLE = "transport_unavailable"
    UNKNOWN = "unknown"


# Failures that may clear up on their own, so a later attempt is worth making
# (#449). A refused credential or recipient fails the same way every time, and
# retrying it only delays the admin learning that something needs fixing.
TRANSIENT_FAILURES = frozenset({EmailFailure.TRANSPORT_UNAVAILABLE, EmailFailure.RATE_LIMITED})


@dataclass(frozen=True)
class EmailResult:
    outcome: EmailOutcome
    failure: EmailFailure | None = None


def classify_transport_error(error: Exception) -> EmailFailure:
    """Map a Resend, SMTP or SendPulse exception onto an ``EmailFailure``."""
    # Before the OSError branch: every smtplib exception is an OSError.
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return EmailFailure.INVALID_CREDENTIALS
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return EmailFailure.REJECTED_RECIPIENT
    if isinstance(error, (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected)):
        return EmailFailure.TRANSPORT_UNAVAILABLE
    if isinstance(error, smtplib.SMTPException):
        return EmailFailure.UNKNOWN
    if isinstance(error, OSError):
        return EmailFailure.TRANSPORT_UNAVAILABLE

    # SendPulse answers over HTTP, so its failures arrive as httpx exceptions
    # rather than typed ones. Before the Resend branch because neither overlaps.
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        if status in (401, 403):
            return EmailFailure.INVALID_CREDENTIALS
        if status == 429:
            return EmailFailure.RATE_LIMITED
        return EmailFailure.UNKNOWN
    if isinstance(error, httpx.RequestError):
        # Connect, read and timeout errors alike: the API was not reached.
        return EmailFailure.TRANSPORT_UNAVAILABLE

    try:
        from resend import exceptions as resend_errors
    except ImportError:  # pragma: no cover — resend is a hard dependency
        return EmailFailure.UNKNOWN
    if isinstance(error, (resend_errors.InvalidApiKeyError, resend_errors.MissingApiKeyError)):
        return EmailFailure.INVALID_CREDENTIALS
    if isinstance(error, resend_errors.RateLimitError):
        return EmailFailure.RATE_LIMITED
    if isinstance(error, resend_errors.ResendError):
        # Resend reports a bad key as a 400 validation_error, so the type alone
        # does not separate it from a malformed payload.
        if str(getattr(error, "code", "")) in ("401", "403") or "api key" in str(error).lower():
            return EmailFailure.INVALID_CREDENTIALS
        return EmailFailure.UNKNOWN
    return EmailFailure.UNKNOWN

# Jinja2 template environment
_template_dir = Path(__file__).resolve().parent.parent / "templates" / "email"
_jinja_env = Environment(
    loader=FileSystemLoader(str(_template_dir)),
    autoescape=select_autoescape(["html"]),
)
_jinja_env.filters["money"] = money_filter

# Email subject translations
_SUBJECTS = {
    "registration_existing_account": {
        "es": "Ya tienes una cuenta en {org}",
        "ca": "Ja tens un compte a {org}",
        "en": "You already have an account at {org}",
    },
    "invitation": {
        "es": "Te han invitado a {org}",
        "ca": "T'han convidat a {org}",
        "en": "You have been invited to {org}",
    },
    "registration_confirmed": {
        "es": "Inscripción confirmada: {activity}",
        "ca": "Inscripció confirmada: {activity}",
        "en": "Registration confirmed: {activity}",
    },
    "registration_waitlisted": {
        "es": "En lista de espera: {activity}",
        "ca": "En llista d'espera: {activity}",
        "en": "You're on the waitlist: {activity}",
    },
    "registration_cancelled": {
        "es": "Inscripción cancelada: {activity}",
        "ca": "Inscripció cancel·lada: {activity}",
        "en": "Registration cancelled: {activity}",
    },
    "registration_pending_payment": {
        "es": "Plaza reservada, pendiente de pago: {activity}",
        "ca": "Plaça reservada, pendent de pagament: {activity}",
        "en": "Seat held, payment pending: {activity}",
    },
    "payment_deadline_reminder": {
        "es": "Tu plaza caduca pronto si no pagas: {activity}",
        "ca": "La teva plaça caduca aviat si no pagues: {activity}",
        "en": "Your seat expires soon unless paid: {activity}",
    },
    "registration_cancelled_unpaid": {
        "es": "Inscripción cancelada por falta de pago: {activity}",
        "ca": "Inscripció cancel·lada per manca de pagament: {activity}",
        "en": "Registration cancelled, not paid: {activity}",
    },
    "late_payment_refund": {
        "es": "Pago recibido, pero la plaza ya no está disponible: {activity}",
        "ca": "Pagament rebut, però la plaça ja no està disponible: {activity}",
        "en": "Payment received, but the seat is no longer available: {activity}",
    },
    "late_payment_alert": {
        "es": "Urgente: pago recibido para una plaza cancelada ({seat})",
        "ca": "Urgent: pagament rebut per a una plaça cancel·lada ({seat})",
        "en": "Urgent: payment received for a cancelled seat ({seat})",
    },
    "waitlist_promoted": {
        "es": "¡Plaza confirmada! {activity}",
        "ca": "Plaça confirmada! {activity}",
        "en": "You're in! {activity}",
    },
    "booking_confirmation": {
        "es": "Reserva confirmada: {space}",
        "ca": "Reserva confirmada: {space}",
        "en": "Booking confirmed: {space}",
    },
    "booking_waitlisted": {
        "es": "En lista de espera: {space}",
        "ca": "En llista d'espera: {space}",
        "en": "You're on the waitlist: {space}",
    },
    "booking_promoted": {
        "es": "¡Plaza confirmada! {space}",
        "ca": "Plaça confirmada! {space}",
        "en": "You're in! {space}",
    },
    "booking_cancelled": {
        "es": "Reserva cancelada: {space}",
        "ca": "Reserva cancel·lada: {space}",
        "en": "Booking cancelled: {space}",
    },
    "booking_pending_payment": {
        "es": "Reserva pendiente de pago: {space}",
        "ca": "Reserva pendent de pagament: {space}",
        "en": "Booking awaiting payment: {space}",
    },
    "booking_deadline_reminder": {
        "es": "Tu reserva caduca pronto si no pagas: {space}",
        "ca": "La teva reserva caduca aviat si no pagues: {space}",
        "en": "Your booking expires soon unless paid: {space}",
    },
    "booking_cancelled_unpaid": {
        "es": "Reserva cancelada por falta de pago: {space}",
        "ca": "Reserva cancel·lada per manca de pagament: {space}",
        "en": "Booking cancelled for non-payment: {space}",
    },
    "booking_seat_available": {
        "es": "Se ha liberado una plaza: {space}",
        "ca": "S'ha alliberat una plaça: {space}",
        "en": "A place has freed up: {space}",
    },
    "password_reset": {
        "es": "Restablecer contraseña",
        "ca": "Restablir contrasenya",
        "en": "Reset your password",
    },
    "verification": {
        "es": "Confirma tu correo electrónico",
        "ca": "Confirma el teu correu electrònic",
        "en": "Confirm your email address",
    },
    "registration_approved": {
        "es": "Tu solicitud de alta ha sido aprobada",
        "ca": "La teva sol·licitud d'alta ha estat aprovada",
        "en": "Your registration has been approved",
    },
    "registration_rejected": {
        "es": "Sobre tu solicitud de alta",
        "ca": "Sobre la teva sol·licitud d'alta",
        "en": "About your registration request",
    },
    "payment_reminder": {
        "es": "Recordatorio de pago: recibo {receipt_number}",
        "ca": "Recordatori de pagament: rebut {receipt_number}",
        "en": "Payment reminder: receipt {receipt_number}",
    },
    "payment_confirmation": {
        "es": "Pago recibido: recibo {receipt_number}",
        "ca": "Pagament confirmat: rebut {receipt_number}",
        "en": "Payment received: receipt {receipt_number}",
    },
    "mailing_test": {
        "es": "Correo de prueba de Memship",
        "ca": "Correu de prova de Memship",
        "en": "Memship test email",
    },
    "webhook_digest": {
        "es": "Notificaciones de pago con incidencias — {total}",
        "ca": "Notificacions de pagament amb incidències — {total}",
        "en": "Payment notifications needing attention — {total}",
    },
    "billing_summary": {
        "es": "Facturación recurrente — {total} recibos generados",
        "ca": "Facturació recurrent — {total} rebuts generats",
        "en": "Recurring billing — {total} receipts generated",
    },
    "receipt_delivery": {
        "es": "Recibo {receipt_number} — {org_name}",
        "ca": "Rebut {receipt_number} — {org_name}",
        "en": "Receipt {receipt_number} — {org_name}",
    },
}

# Chrome strings for the shared layout (``templates/email/_base.html`` and the
# macros in ``_components.html``). They live here rather than in three base
# templates so the layout markup exists exactly once; same shape and same
# 'es' fallback as ``_SUBJECTS``.
_LAYOUT_STRINGS = {
    "es": {
        "default_preheader": "Tienes una nueva notificación.",
        "automated_notice": "Este es un mensaje automático; por favor, no respondas a este correo.",
        "button_fallback": "Si el botón no funciona, copia y pega este enlace en tu navegador:",
    },
    "ca": {
        "default_preheader": "Tens una nova notificació.",
        "automated_notice": "Aquest és un missatge automàtic; si us plau, no responguis a aquest correu.",
        "button_fallback": "Si el botó no funciona, copia i enganxa aquest enllaç al teu navegador:",
    },
    "en": {
        "default_preheader": "You have a new notification.",
        "automated_notice": "This is an automated message; please do not reply to this email.",
        "button_fallback": "If the button does not work, copy and paste this link into your browser:",
    },
}


def _build_styles(brand: EmailBranding) -> dict[str, str]:
    """Inline styles shared by every content template, as the ``s`` mapping.

    Email CSS has to be inline (Gmail strips ``<head>`` styles in some contexts,
    Yahoo mangles class selectors), which would mean repeating the same style
    attribute in 48 files. Building it once here keeps the templates readable and
    lets the link colour follow the organisation's brand colour.
    """
    font = "font-family:Helvetica,Arial,sans-serif;"
    return {
        "h1": (
            f"margin:0 0 16px 0; {font} font-size:22px; line-height:28px; "
            "mso-line-height-rule:exactly; font-weight:bold; color:#1f2328;"
        ),
        "p": (
            f"margin:0 0 16px 0; {font} font-size:16px; line-height:24px; "
            "mso-line-height-rule:exactly; color:#1f2328;"
        ),
        "p_last": (
            f"margin:0; {font} font-size:16px; line-height:24px; "
            "mso-line-height-rule:exactly; color:#1f2328;"
        ),
        "note": (
            f"margin:0 0 16px 0; {font} font-size:13px; line-height:19px; "
            "mso-line-height-rule:exactly; color:#6b7480;"
        ),
        "note_last": (
            f"margin:0; {font} font-size:13px; line-height:19px; "
            "mso-line-height-rule:exactly; color:#6b7480;"
        ),
        "link": f"color:{brand.color}; text-decoration:underline;",
        "list": f"margin:0 0 16px 0; padding-left:20px; {font} font-size:16px; line-height:24px; color:#1f2328;",
        "list_item": "margin:0 0 6px 0;",
    }


def render_template(template_name: str, locale: str, context: dict) -> str:
    """Render a Jinja2 email template with locale fallback to 'es'.

    Content templates carry only their message; the surrounding layout comes
    from ``_base.html``, which needs three things the caller does not pass:
    ``brand`` (organisation name, logo, colours), ``t`` (localized chrome
    strings) and ``s`` (shared inline styles). They are injected here so every
    ``send_*`` helper keeps its current signature.
    """
    for loc in [locale, "es"]:
        try:
            template = _jinja_env.get_template(f"{template_name}_{loc}.html")
        except TemplateNotFound:
            continue
        brand = get_email_branding()
        return template.render(
            locale=loc,
            brand=brand,
            t=_LAYOUT_STRINGS.get(loc, _LAYOUT_STRINGS["es"]),
            s=_build_styles(brand),
            **context,
        )
    raise ValueError(f"Email template not found: {template_name}")


def _get_subject(template_name: str, locale: str, **kwargs) -> str:
    """Get localized subject line with fallback to 'es'."""
    subjects = _SUBJECTS.get(template_name, {})
    subject = subjects.get(locale, subjects.get("es", template_name))
    return subject.format(**kwargs) if kwargs else subject


# --- Transport layer ---
#
# The active provider and its credentials are resolved at send time from the DB
# (with an env-var fallback) via ``app.domains.mailing.mailing_config``. The
# module-level ``send_*`` API is unchanged for every caller; only the transport
# picks its credentials from the resolved config instead of ``settings`` directly.


def _resolve_transport() -> ResolvedMailing:
    """Resolve the active mail provider using a short-lived DB session.

    Callers (Celery tasks, request handlers, the billing reminder service) do
    not all carry a Session, so the transport opens its own for the one-row
    lookup. A settings save therefore applies on the next email with no restart.
    """
    try:
        db = db_session.SessionLocal()
    except Exception:  # noqa: BLE001 — never let mail config resolution break a send
        return env_only_mailing_config()
    try:
        return resolve_mailing_config(db)
    except Exception as e:  # noqa: BLE001 — degrade to env-only rather than failing the send
        logger.warning(f"Mailing config resolution failed, falling back to env: {e}")
        return env_only_mailing_config()
    finally:
        db.close()


def _send_via_resend(
    to: str,
    subject: str,
    html_body: str,
    api_key: str,
    from_email: str,
    text_body: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    """Send email via the Resend API with explicit credentials."""
    try:
        import resend
        resend.api_key = api_key
        payload: dict = {
            "from": from_email,
            "to": [to],
            "subject": subject,
            "html": html_body,
        }
        if text_body:
            payload["text"] = text_body
        if attachment is not None:
            payload["attachments"] = [{
                "filename": attachment_filename,
                "content": list(attachment),
                "content_type": attachment_mime,
            }]
        resend.Emails.send(payload)
        logger.info(f"Email sent via Resend: to={to}, subject={subject}")
        return True
    except Exception as e:
        logger.error(f"Resend email failed: to={to}, error={e}")
        if raise_errors:
            raise
        return False


SENDPULSE_SEND_URL = "https://api.sendpulse.com/smtp/emails"
SENDPULSE_TIMEOUT = 15.0


def _send_via_sendpulse(
    to: str,
    subject: str,
    html_body: str,
    api_key: str,
    from_email: str,
    from_name: str = "",
    text_body: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    """Send through SendPulse's transactional API with explicit credentials.

    A static API key, not their OAuth ``client_credentials`` flow: the key does
    not expire, so there is no token cache or refresh in the send path.

    Hand-rolled over httpx because SendPulse publish no Python client. The shape
    differs from Resend in three ways that are easy to get wrong: the body nests
    under ``email``, the HTML is base64, and ``from``/``to`` are objects rather
    than plain addresses.
    """
    try:
        payload: dict = {
            "subject": subject,
            "from": {"name": from_name or from_email, "email": from_email},
            "to": [{"email": to}],
            "html": base64.b64encode(html_body.encode("utf-8")).decode("ascii"),
        }
        if text_body:
            payload["text"] = text_body
        if attachment is not None:
            # attachments_binary is the base64 variant; the plain `attachments`
            # key takes text only and would corrupt a PDF.
            payload["attachments_binary"] = {
                attachment_filename: base64.b64encode(attachment).decode("ascii")
            }

        response = httpx.post(
            SENDPULSE_SEND_URL,
            json={"email": payload},
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=SENDPULSE_TIMEOUT,
        )
        response.raise_for_status()
        logger.info(f"Email sent via SendPulse: to={to}, subject={subject}")
        return True
    except Exception as e:
        logger.error(f"SendPulse email failed: to={to}, error={e}")
        if raise_errors:
            raise
        return False


def _send_via_smtp(
    to: str,
    subject: str,
    html_body: str,
    host: str,
    port: int,
    security: str,
    user: str,
    password: str,
    from_email: str,
    text_body: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    """Send email via SMTP with explicit connection parameters."""
    msg: MIMEMultipart
    if attachment is None:
        msg = MIMEMultipart("alternative")
        body = msg
    else:
        # An attachment forces multipart/mixed, so the text/html pair keeps its
        # own alternative part — otherwise a client is free to show the plain
        # text and treat the HTML as a second attachment.
        msg = MIMEMultipart()
        body = MIMEMultipart("alternative")
        msg.attach(body)
    msg["From"] = from_email
    msg["To"] = to
    msg["Subject"] = subject
    # Order matters: in multipart/alternative the last part is the preferred
    # one, so plain text goes first and HTML second.
    if text_body:
        body.attach(MIMEText(text_body, "plain", "utf-8"))
    body.attach(MIMEText(html_body, "html", "utf-8"))

    if attachment is not None:
        from email.mime.base import MIMEBase
        from email import encoders

        part = MIMEBase(*attachment_mime.split("/"))
        part.set_payload(attachment)
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{attachment_filename}"')
        msg.attach(part)

    # ``ssl`` needs a different class, not a different call: the socket is
    # encrypted before the client says anything, so there is no plain session to
    # upgrade with ``starttls`` (#577).
    connect = smtplib.SMTP_SSL if security == "ssl" else smtplib.SMTP
    try:
        with connect(host, port) as server:
            if security == "starttls":
                server.starttls()
            if user and password:
                server.login(user, password)
            server.sendmail(from_email, to, msg.as_string())
        logger.info(f"Email sent via SMTP: to={to}, subject={subject}")
        return True
    except Exception as e:
        logger.error(f"SMTP email failed: to={to}, error={e}")
        if raise_errors:
            raise
        return False


# ---------------------------------------------------------------- send adapters
#
# One per provider, with a signature the dispatch table can call blind. Each
# reads its own credentials off the resolved config and maps them onto its
# transport, because which field means what is the one thing that is genuinely
# per-provider. Adding a provider is a function here and an entry in _SENDERS.


def _dispatch_resend(
    resolved: ResolvedMailing,
    to: str,
    subject: str,
    html_body: str,
    *,
    text_body: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    c = resolved.provider("resend")
    return _send_via_resend(
        to, subject, html_body,
        api_key=c.get("api_key"),
        from_email=c.get("from_email"),
        text_body=text_body,
        attachment=attachment,
        attachment_filename=attachment_filename,
        attachment_mime=attachment_mime,
        raise_errors=raise_errors,
    )


def _dispatch_smtp(
    resolved: ResolvedMailing,
    to: str,
    subject: str,
    html_body: str,
    *,
    text_body: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    s = resolved.provider("smtp")
    host, port, security = resolved.smtp_endpoint()
    return _send_via_smtp(
        to, subject, html_body,
        host=host, port=port, security=security,
        user=s.get("user"),
        password=s.get("password"),
        # SMTP may send as the account itself when no From address is set.
        from_email=s.get("from_email") or s.get("user"),
        text_body=text_body,
        attachment=attachment,
        attachment_filename=attachment_filename,
        attachment_mime=attachment_mime,
        raise_errors=raise_errors,
    )


def _dispatch_sendpulse(
    resolved: ResolvedMailing,
    to: str,
    subject: str,
    html_body: str,
    *,
    text_body: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    c = resolved.provider("sendpulse")
    return _send_via_sendpulse(
        to, subject, html_body,
        api_key=c.get("api_key"),
        from_email=c.get("from_email"),
        from_name=c.get("from_name"),
        text_body=text_body,
        attachment=attachment,
        attachment_filename=attachment_filename,
        attachment_mime=attachment_mime,
        raise_errors=raise_errors,
    )


_SENDERS = {
    "resend": _dispatch_resend,
    "smtp": _dispatch_smtp,
    "sendpulse": _dispatch_sendpulse,
}


def _dispatch(
    provider: str,
    resolved: ResolvedMailing,
    to: str,
    subject: str,
    html_body: str,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    """Send through a specific resolved provider, looked up in ``_SENDERS``.

    The plain-text alternative is derived here rather than at each call site, so
    every sender — including the ones that hand over pre-built HTML — ships a
    complete multipart. A mail with no text part is a mild spam signal.

    An unknown provider returns False rather than raising: it can only come from
    a stored ``active_provider`` this build no longer has, and refusing to send
    is better than failing the caller.
    """
    sender = _SENDERS.get(provider)
    if sender is None:
        return False
    return sender(
        resolved, to, subject, html_body,
        text_body=html_to_text(html_body),
        attachment=attachment,
        attachment_filename=attachment_filename,
        attachment_mime=attachment_mime,
        raise_errors=raise_errors,
    )


def _record_send_outcome(
    resolved: ResolvedMailing, provider: str, failure: EmailFailure | None
) -> None:
    """Persist a send's outcome for the settings screen, on a short-lived session.

    Best effort: health is a report about mail, so failing to write it must
    never fail the mail. ``lock_timeout`` bounds the wait should another
    transaction be holding the provider's row.
    """
    try:
        db = db_session.SessionLocal()
    except Exception:  # noqa: BLE001 — never let health bookkeeping break a send
        return
    try:
        db.execute(text("SET LOCAL lock_timeout = '2s'"))
        record_send_outcome(db, resolved, provider, failure.value if failure else None)
        db.commit()
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.warning(f"Could not record mail transport health: provider={provider}, error={e}")
    finally:
        db.close()


def _deliver(
    resolved: ResolvedMailing,
    to: str,
    subject: str,
    html_body: str,
    raise_errors: bool = False,
    **attachment_opts,
) -> bool:
    """Dispatch through the active provider and record how it went.

    The transport always raises here so the failure can be classified before
    it is recorded; ``raise_errors`` then decides whether the caller sees it.
    """
    provider = resolved.active
    try:
        ok = _dispatch(
            provider, resolved, to, subject, html_body, raise_errors=True, **attachment_opts
        )
    except Exception as e:
        _record_send_outcome(resolved, provider, classify_transport_error(e))
        if raise_errors:
            raise
        return False
    _record_send_outcome(resolved, provider, None if ok else EmailFailure.UNKNOWN)
    return ok


def send_email(to: str, subject: str, html_body: str, raise_errors: bool = False) -> bool:
    """Send an email through the active mail provider."""
    resolved = _resolve_transport()
    if not resolved.active:
        logger.info(f"Email skipped (no transport): to={to}, subject={subject}")
        return False
    return _deliver(resolved, to, subject, html_body, raise_errors=raise_errors)


def send_email_with_attachment(
    to: str,
    subject: str,
    html_body: str,
    attachment: bytes,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    raise_errors: bool = False,
) -> bool:
    """Send an email with a file attachment through the active mail provider."""
    resolved = _resolve_transport()
    if not resolved.active:
        logger.info(
            f"Email with attachment skipped (no transport): to={to}, "
            f"subject={subject}, file={attachment_filename}"
        )
        return False
    return _deliver(
        resolved, to, subject, html_body,
        raise_errors=raise_errors,
        attachment=attachment,
        attachment_filename=attachment_filename,
        attachment_mime=attachment_mime,
    )


def send_test_email(
    resolved: ResolvedMailing, provider: str, to: str, locale: str = "es"
) -> tuple[bool, str | None, EmailFailure | None]:
    """Send a test message through a specific provider, bypassing ``active``.

    Used by the settings screen so a superadmin can verify credentials before
    switching the active provider to them. Returns ``(ok, error, failure)``: a
    transport failure surfaces as its message for the superadmin running the
    test, and as a classified ``EmailFailure`` for the health record.
    """
    subject = _get_subject("mailing_test", locale)
    html_body = render_template("mailing_test", locale, {"provider": provider})
    try:
        ok = _dispatch(provider, resolved, to, subject, html_body, raise_errors=True)
        return (True, None, None) if ok else (False, "send_failed", EmailFailure.UNKNOWN)
    except Exception as e:  # noqa: BLE001 — surface the transport error to the UI
        return False, str(e), classify_transport_error(e)


def _template_enabled(template_key: str) -> bool:
    """Whether the organization has this template switched on.

    Opens its own short-lived session for the same reason ``_resolve_transport``
    does — Celery tasks, request handlers and the reminder service do not all
    carry one — so a settings save applies to the next email with no restart.

    Fails **closed**: templates are off until someone switches them on, so a
    broken lookup must not mail members who were never opted in. Account-access
    mail is settled before the session is opened, which keeps a database problem
    from locking anyone out of their own account.
    """
    if template_always_sends(template_key):
        return True
    try:
        db = db_session.SessionLocal()
    except Exception as e:  # noqa: BLE001 — an unreadable policy is not consent
        logger.warning(
            f"Communications policy unavailable (no session), not sending: "
            f"template={template_key}, error={e}"
        )
        return False
    try:
        return is_template_enabled(db, template_key)
    except Exception as e:  # noqa: BLE001 — suppress rather than mail unasked
        logger.warning(
            f"Communications policy lookup failed, not sending: "
            f"template={template_key}, error={e}"
        )
        return False
    finally:
        db.close()


def _member_opted_out(to: str) -> bool:
    """Whether everyone reachable at ``to`` has switched club email off.

    The funnel knows an address, not a member, so the member is resolved from
    the address rather than threaded through all eighteen senders and their call
    sites — several of which hold only an address themselves.

    ``persons.email`` is non-unique on purpose (``persons/models.py``): families
    share an address and a guardian receives a minor's mail. So an address can
    resolve to several members who disagree, and the rule is **send unless they
    all opted out**. A guardian who opted out still gets their child's booking
    confirmation, because that mail is about a member who did not opt out —
    suppressing on the first opt-out would silence mail nobody chose to lose.

    Only active members are consulted. A cancelled member's stale row must not
    decide anything for the household that still uses the address.

    An address with no member behind it — staff, an applicant, anyone not yet a
    member — is not opted out; there is no preference to read.

    Fails **open**, unlike the template gate above, and the asymmetry is the
    point. The gate fails closed because its default is off and its failure mode
    is mail nobody opted into. This one runs only after the organization has
    explicitly switched the template on, and a preference that cannot be read is
    not a member saying no — it is an unknown, and the stored default is to
    send. Failing closed here would let one unreadable table silence every
    confirmation in the install, quietly.

    A genuine database outage never reaches this line: the gate opens a session
    first and suppresses on its own failure. What reaches it is a fault with the
    member tables specifically, so it warns loudly and lets the mail through.
    """
    from sqlalchemy import func

    from app.domains.members.models import Member
    from app.domains.persons.models import Party, Person

    try:
        db = db_session.SessionLocal()
    except Exception as e:  # noqa: BLE001
        logger.warning(
            f"Member preferences unavailable (no session), sending anyway: "
            f"to={to}, error={e}"
        )
        return False
    try:
        rows = (
            db.query(Member.communication_preferences)
            .join(Person, Member.party_id == Person.party_id)
            .join(Party, Party.id == Person.party_id)
            .filter(
                func.lower(Party.email) == to.lower(),
                Member.is_active.is_(True),
            )
            .all()
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(
            f"Member preferences unreadable, sending anyway: to={to}, error={e}"
        )
        return False
    finally:
        db.close()

    if not rows:
        return False
    return all((prefs or {}).get("email") is False for (prefs,) in rows)


# The member the mail being sent is about, when its sender knows. The funnel
# otherwise only has an address, and families share addresses, so it cannot tell
# a minor's mail from a parent's (#708).
_ABOUT_MEMBER: ContextVar[int | None] = ContextVar("mail_about_member", default=None)


@contextmanager
def mail_about(member_id: int | None) -> Iterator[None]:
    """Send the mail inside this block as mail about ``member_id``.

    It is what gets a minor's guardian their copy, and what makes the minor's own
    opt-out decide for it. A send outside any such block is copied to nobody.
    """
    token = _ABOUT_MEMBER.set(member_id)
    try:
        yield
    finally:
        _ABOUT_MEMBER.reset(token)


@dataclass(frozen=True)
class _MinorMail:
    """What the funnel needs about a minor who has a guardian."""

    guardian_email: str | None
    opted_out: bool


def _minor_mail() -> _MinorMail | None:
    """The minor the current mail is about, or None for anyone else.

    A lookup that fails answers None: no copy goes out, and the address-based
    opt-out applies as it does for every other mail.
    """
    member_id = _ABOUT_MEMBER.get()
    if member_id is None:
        return None

    from app.domains.members.guardian import guardian_of_minor
    from app.domains.members.models import Member

    try:
        db = db_session.SessionLocal()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Guardian unavailable (no session): member_id={member_id}, error={e}")
        return None
    try:
        member = db.query(Member).filter(Member.id == member_id).first()
        guardian = guardian_of_minor(db, member) if member else None
        if guardian is None:
            return None
        return _MinorMail(
            guardian_email=guardian.email,
            opted_out=(member.communication_preferences or {}).get("email") is False,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Guardian unreadable: member_id={member_id}, error={e}")
        return None
    finally:
        db.close()


def _send_guardian_copy(
    template_key: str,
    to: str,
    subject: str,
    html_body: str,
    **attachment_opts,
) -> None:
    """Best effort: the primary mail already went out, and nothing here may
    change its outcome or cause it to be sent again."""
    try:
        if attachment_opts["attachment"] is not None:
            ok = send_email_with_attachment(to, subject, html_body, **attachment_opts)
        else:
            ok = send_email(to, subject, html_body)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Guardian copy failed: template={template_key}, to={to}, error={e}")
        return
    if not ok:
        logger.warning(f"Guardian copy not delivered: template={template_key}, to={to}")


def _send_templated(
    template_key: str,
    to: str,
    locale: str,
    context: dict,
    subject_args: dict | None = None,
    subject: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
) -> bool:
    """Whether the mail went out. Most callers only need this much."""
    return (
        _send_templated_outcome(
            template_key,
            to,
            locale,
            context,
            subject_args=subject_args,
            subject=subject,
            attachment=attachment,
            attachment_filename=attachment_filename,
            attachment_mime=attachment_mime,
        )
        is EmailOutcome.SENT
    )


def _send_templated_outcome(
    template_key: str,
    to: str,
    locale: str,
    context: dict,
    subject_args: dict | None = None,
    subject: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
) -> EmailOutcome:
    """The outcome alone, for callers that persist it but show no reason."""
    return _send_templated_result(
        template_key,
        to,
        locale,
        context,
        subject_args=subject_args,
        subject=subject,
        attachment=attachment,
        attachment_filename=attachment_filename,
        attachment_mime=attachment_mime,
    ).outcome


def _send_templated_result(
    template_key: str,
    to: str,
    locale: str,
    context: dict,
    subject_args: dict | None = None,
    subject: str | None = None,
    attachment: bytes | None = None,
    attachment_filename: str = "document.pdf",
    attachment_mime: str = "application/pdf",
    capture_failure: bool = False,
) -> EmailResult:
    """Render and send one catalogued template, honouring the org's switches.

    The single place that decides whether a templated email happens. Every
    ``send_*_email`` below routes through here, so the organization's on/off
    gate, the member's own opt-out, the suppression log lines and the
    not-delivered warning exist once rather than at seventeen call sites.

    Two gates, in order, because they answer to different people: the
    organization decides whether a template sends at all, and only then does a
    member's preference decide whether it sends *to them*. Which templates the
    member's choice reaches is ``policy.honours_member_opt_out``.

    Returns the outcome rather than a bool, because "switched off" and "did not
    deliver" are different facts and a caller that persists the result must not
    conflate them (#219). ``_send_templated`` is the bool view for the callers
    that only act on success.

    ``subject`` overrides the catalogue subject (announcements carry their own).
    Passing ``attachment`` routes through the attachment transport.

    ``capture_failure`` asks the transport to raise instead of swallowing, so a
    failure carries an ``EmailFailure`` for a caller that shows it to a human
    (#332). It is opt-in so every other sender reaches the transport exactly as
    before.

    Inside ``mail_about`` a minor's guardian is copied once the mail to ``to``
    has gone out; the outcome returned is always that of ``to`` alone.
    """
    if not _template_enabled(template_key):
        logger.info(
            f"Email suppressed (template disabled in settings): "
            f"template={template_key}, to={to}"
        )
        return EmailResult(EmailOutcome.SUPPRESSED)

    minor = _minor_mail()
    # A minor's own preference silences both copies, whoever shares the address.
    if honours_member_opt_out(template_key) and (
        minor.opted_out if minor else _member_opted_out(to)
    ):
        logger.info(
            f"Email suppressed (member opted out): "
            f"template={template_key}, to={to}"
        )
        return EmailResult(EmailOutcome.OPTED_OUT)

    if subject is None:
        subject = _get_subject(template_key, locale, **(subject_args or {}))
    html_body = render_template(template_key, locale, context)

    transport_opts = {"raise_errors": True} if capture_failure else {}
    try:
        if attachment is not None:
            ok = send_email_with_attachment(
                to,
                subject,
                html_body,
                attachment=attachment,
                attachment_filename=attachment_filename,
                attachment_mime=attachment_mime,
                **transport_opts,
            )
        else:
            ok = send_email(to, subject, html_body, **transport_opts)
    except Exception as e:  # noqa: BLE001 — only reachable with capture_failure
        logger.warning(f"Email not delivered: template={template_key}, to={to}")
        return EmailResult(EmailOutcome.FAILED, classify_transport_error(e))

    if not ok:
        logger.warning(f"Email not delivered: template={template_key}, to={to}")
        # With raising transports, a False return means nothing was attempted.
        failure = EmailFailure.NO_PROVIDER if capture_failure else None
        return EmailResult(EmailOutcome.FAILED, failure)

    guardian_email = minor.guardian_email if minor else None
    if (
        guardian_email
        and template_key in GUARDIAN_COPY
        and guardian_email.lower() != to.lower()
    ):
        _send_guardian_copy(
            template_key,
            guardian_email,
            subject,
            html_body,
            attachment=attachment,
            attachment_filename=attachment_filename,
            attachment_mime=attachment_mime,
        )
    return EmailResult(EmailOutcome.SENT)


# --- High-level email functions ---

def send_password_reset_email(to: str, first_name: str, reset_url: str, locale: str = "es") -> bool:
    return _send_templated("password_reset", to, locale, {
        "first_name": first_name,
        "reset_url": reset_url,
    })


def send_existing_account_email(
    to: str, first_name: str, login_url: str, reset_url: str, locale: str = "es"
) -> bool:
    """Tell an address that someone tried to register it, and that it is taken.

    The counterpart to ``/register`` answering a known address exactly as it
    answers an unknown one (#102). Without this the owner is the one who pays
    for that silence — told to check an inbox nothing was ever sent to — so the
    mail is what makes the uniform response honest rather than merely quiet.

    It carries no token. The reset link points at the form, so an attempt to
    sign up as someone cannot mint, or burn, that person's recovery tokens.
    """
    return _send_templated("registration_existing_account", to, locale, {
        "first_name": first_name,
        "login_url": login_url,
        "reset_url": reset_url,
    }, subject_args={"org": get_email_branding().name})


def send_verification_email(
    to: str, first_name: str, verification_url: str, locale: str = "es"
) -> bool:
    return _send_templated("verification", to, locale, {
        "first_name": first_name,
        "verification_url": verification_url,
    })


def send_invitation_email(
    to: str, role_name: str, accept_url: str, locale: str = "es"
) -> bool:
    """Mail an invitation to the address an admin named (#63).

    No ``first_name``: the inviter supplies an address and a role and nothing
    else, and the person accepting is the one who says what they are called.
    So this is the one account mail that cannot greet its recipient by name,
    and the templates open on the organization instead.

    The TTL goes into the body because it is the one thing the recipient has to
    act on, and it comes from the service rather than being written into three
    templates that would then have to be found and changed together.
    """
    from app.domains.auth.invitations import INVITATION_TTL_DAYS

    org = get_email_branding().name
    return _send_templated("invitation", to, locale, {
        "org": org,
        "role_name": role_name,
        "accept_url": accept_url,
        "ttl_days": INVITATION_TTL_DAYS,
    }, subject_args={"org": org})


def send_registration_approved_email(
    to: str,
    first_name: str,
    member_number: str,
    login_url: str,
    locale: str = "es",
    sso_providers: Sequence[str] = (),
    has_password: bool = True,
) -> EmailResult:
    """The full result, not a bool: the admin who approved is told what happened.

    ``sso_providers`` are the display names of the providers the account signs
    in with. An account created through Google has no password, so a mail that
    only says "sign in" sends that member to a form that refuses them (#337).
    """
    return _send_templated_result("registration_approved", to, locale, {
        "first_name": first_name,
        "member_number": member_number,
        "login_url": login_url,
        "sso_providers": list(sso_providers),
        "has_password": has_password,
    }, capture_failure=True)


def send_registration_rejected_email(
    to: str, first_name: str, reason: str | None = None, locale: str = "es"
) -> EmailResult:
    """The full result, so a transient failure can be retried (#449)."""
    return _send_templated_result("registration_rejected", to, locale, {
        "first_name": first_name,
        "reason": reason,
    }, capture_failure=True)


def send_registration_confirmation_email(
    to: str,
    member_name: str,
    activity_name: str,
    status: str,
    activity_date: str | None = None,
    location: str | None = None,
    locale: str = "es",
    cancellation_deadline_minutes: int | None = None,
    late_cancellation_keeps_payment: bool = False,
) -> bool:
    """``late_cancellation_keeps_payment``: past the deadline the member may still
    cancel, but the club keeps what they paid (#638)."""
    template = "registration_confirmed" if status == "confirmed" else "registration_waitlisted"
    return _send_templated(
        template,
        to,
        locale,
        {
            "member_name": member_name,
            "activity_name": activity_name,
            "activity_date": activity_date,
            "location": location,
            "cancellation_deadline_minutes": cancellation_deadline_minutes,
            "late_cancellation_keeps_payment": late_cancellation_keeps_payment,
        },
        subject_args={"activity": activity_name},
    )


def send_registration_cancellation_email(
    to: str,
    member_name: str,
    activity_name: str,
    cancelled_by: str | None = None,
    locale: str = "es",
    refund_due: bool = False,
) -> bool:
    return _send_templated(
        "registration_cancelled",
        to,
        locale,
        {
            "member_name": member_name,
            "activity_name": activity_name,
            "cancelled_by": cancelled_by,
            "refund_due": refund_due,
        },
        subject_args={"activity": activity_name},
    )


def send_registration_pending_payment_email(
    to: str,
    member_name: str,
    activity_name: str,
    amount: str,
    currency: str,
    deadline: str | None = None,
    pay_now_url: str | None = None,
    bank_details: str | None = None,
    cash: bool = False,
    due_date: str | None = None,
    reference: str | None = None,
    locale: str = "es",
    deadline_added: bool = False,
    promoted: bool = False,
    cancellation_deadline_minutes: int | None = None,
    late_cancellation_keeps_payment: bool = False,
) -> bool:
    """Tell a member their seat is held until they pay, and how.

    ``deadline_added`` is the resend when auto-cancel starts on a seat already
    held. ``promoted`` is a waitlister handed a freed seat: this mail, not
    ``waitlist_promoted``, because it is the one a pay-to-confirm activity
    cannot run without (#619). ``late_cancellation_keeps_payment`` adds the
    sentence that a cancellation past the deadline is not refunded (#640)."""
    return _send_templated(
        "registration_pending_payment",
        to,
        locale,
        {
            "member_name": member_name,
            "activity_name": activity_name,
            "amount": amount,
            "currency": currency,
            "deadline": deadline,
            "pay_now_url": pay_now_url,
            "bank_details": bank_details,
            "cash": cash,
            "due_date": due_date,
            "reference": reference,
            "deadline_added": deadline_added,
            "promoted": promoted,
            "cancellation_deadline_minutes": cancellation_deadline_minutes,
            "late_cancellation_keeps_payment": late_cancellation_keeps_payment,
        },
        subject_args={"activity": activity_name},
    )


def send_payment_deadline_reminder_email(
    to: str,
    member_name: str,
    activity_name: str,
    amount: str,
    currency: str,
    deadline: str | None = None,
    pay_now_url: str | None = None,
    bank_details: str | None = None,
    cash: bool = False,
    due_date: str | None = None,
    reference: str | None = None,
    locale: str = "es",
) -> bool:
    return _send_templated(
        "payment_deadline_reminder",
        to,
        locale,
        {
            "member_name": member_name,
            "activity_name": activity_name,
            "amount": amount,
            "currency": currency,
            "deadline": deadline,
            "pay_now_url": pay_now_url,
            "bank_details": bank_details,
            "cash": cash,
            "due_date": due_date,
            "reference": reference,
        },
        subject_args={"activity": activity_name},
    )


def send_registration_cancelled_unpaid_email(
    to: str, member_name: str, activity_name: str, locale: str = "es"
) -> bool:
    return _send_templated(
        "registration_cancelled_unpaid",
        to,
        locale,
        {"member_name": member_name, "activity_name": activity_name},
        subject_args={"activity": activity_name},
    )


def send_late_payment_alert_email(
    to: str,
    member_name: str | None,
    seat_name: str,
    amount: str,
    currency: str,
    receipt_number: str,
    gateway: str | None,
    seat_confirmed: bool,
    locale: str = "es",
) -> bool:
    """Tell the club a gateway paid for a seat that had already been released."""
    return _send_templated(
        "late_payment_alert",
        to,
        locale,
        {
            "member_name": member_name,
            "seat_name": seat_name,
            "amount": amount,
            "currency": currency,
            "receipt_number": receipt_number,
            "gateway": gateway,
            "seat_confirmed": seat_confirmed,
        },
        subject_args={"seat": seat_name},
    )


def send_late_payment_refund_email(
    to: str,
    member_name: str,
    activity_name: str,
    amount: str,
    currency: str,
    receipt_number: str,
    locale: str = "es",
) -> bool:
    """Tell a member their late payment found no seat and will be returned."""
    return _send_templated(
        "late_payment_refund",
        to,
        locale,
        {
            "member_name": member_name,
            "activity_name": activity_name,
            "amount": amount,
            "currency": currency,
            "receipt_number": receipt_number,
        },
        subject_args={"activity": activity_name},
    )


def send_waitlist_promotion_email(
    to: str,
    member_name: str,
    activity_name: str,
    activity_date: str | None = None,
    location: str | None = None,
    locale: str = "es",
) -> bool:
    """Tell a member a seat opened and their registration is confirmed. A
    promotion to a seat held until paid is told by ``registration_pending_payment``
    instead (#619)."""
    return _send_templated(
        "waitlist_promoted",
        to,
        locale,
        {
            "member_name": member_name,
            "activity_name": activity_name,
            "activity_date": activity_date,
            "location": location,
        },
        subject_args={"activity": activity_name},
    )


def send_payment_reminder_email(
    to: str,
    member_name: str,
    receipt_number: str,
    amount: str,
    currency: str,
    due_date: str,
    days_overdue: int,
    org_name: str,
    pay_now_url: str | None = None,
    bank_details: str | None = None,
    cash: bool = False,
    locale: str = "es",
    reference: str | None = None,
) -> EmailOutcome:
    """Send a payment reminder for an overdue receipt.

    The one ``send_*_email`` that returns the outcome rather than a bool: its
    result is written to a ``ReceiptReminder`` row and shown to an administrator,
    who needs "switched off" and "would not send" to read differently (#219).
    """
    return _send_templated_outcome(
        "payment_reminder",
        to,
        locale,
        {
            "member_name": member_name,
            "receipt_number": receipt_number,
            "amount": amount,
            "currency": currency,
            "due_date": due_date,
            "days_overdue": days_overdue,
            "org_name": org_name,
            "pay_now_url": pay_now_url,
            "bank_details": bank_details,
            "cash": cash,
            "reference": reference,
        },
        subject_args={"receipt_number": receipt_number},
    )


def send_payment_confirmation_email(
    to: str,
    member_name: str,
    receipt_number: str,
    description: str,
    amount: str,
    currency: str,
    payment_date: str,
    org_name: str,
    payment_method_label: str | None = None,
    locale: str = "es",
) -> bool:
    """Tell a member the payment against one of their receipts has landed.

    ``payment_method_label`` is optional and already localized: a member who
    paid at a checkout watched it succeed, so the row is only worth showing for
    the methods that settle out of sight.
    """
    return _send_templated(
        "payment_confirmation",
        to,
        locale,
        {
            "member_name": member_name,
            "receipt_number": receipt_number,
            "description": description,
            "amount": amount,
            "currency": currency,
            "payment_date": payment_date,
            "org_name": org_name,
            "payment_method_label": payment_method_label,
        },
        subject_args={"receipt_number": receipt_number},
    )


def send_booking_confirmation_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    cancellation_deadline_minutes: int | None = None,
    locale: str = "es",
    late_cancellation_keeps_payment: bool = False,
) -> bool:
    """Confirm a member's booking of a slot-instance.

    ``late_cancellation_keeps_payment``: past the deadline the member may still
    cancel, but the club keeps what they paid (#604)."""
    return _send_templated(
        "booking_confirmation",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
            "cancellation_deadline_minutes": cancellation_deadline_minutes,
            "late_cancellation_keeps_payment": late_cancellation_keeps_payment,
        },
        subject_args={"space": space_name},
    )


def send_booking_waitlisted_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    position: int | None = None,
    locale: str = "es",
) -> bool:
    """Tell a member their booking is on the waitlist.

    ``position`` sits before ``locale`` to match the order the dispatch site
    passes them positionally. The templates render it only when it is set, so
    a caller that does not know the queue position still gets a valid mail.
    """
    return _send_templated(
        "booking_waitlisted",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
            "position": position,
        },
        subject_args={"space": space_name},
    )


def send_booking_promoted_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    locale: str = "es",
) -> bool:
    """Tell a member a spot opened and they are now booked. A promotion to a
    seat held until paid is told by ``booking_pending_payment`` instead (#603)."""
    return _send_templated(
        "booking_promoted",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
        },
        subject_args={"space": space_name},
    )


def send_booking_seat_available_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    locale: str = "es",
    *,
    amount: str,
    currency: str,
    deadline: str,
    book_url: str,
) -> bool:
    """Tell a waitlister a seat has freed too close to the slot to be handed
    out automatically: whoever books and pays it first takes it (#603)."""
    return _send_templated(
        "booking_seat_available",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
            "amount": amount,
            "currency": currency,
            "deadline": deadline,
            "book_url": book_url,
        },
        subject_args={"space": space_name},
    )


def send_booking_cancelled_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    locale: str = "es",
    refund_due: bool = False,
) -> bool:
    """Tell a member the club cancelled their booking (admin cancel, or the
    slot/space was removed), and that a payment is coming back if it is."""
    return _send_templated(
        "booking_cancelled",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
            "refund_due": refund_due,
        },
        subject_args={"space": space_name},
    )


def send_booking_pending_payment_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    locale: str = "es",
    *,
    amount: str,
    currency: str,
    deadline: str,
    pay_now_url: str | None = None,
    bank_details: str | None = None,
    cash: bool = False,
    reference: str | None = None,
    deadline_changed: bool = False,
    promoted: bool = False,
) -> bool:
    """Tell a member their booking is held until they pay it, and by when (#603).

    ``deadline_changed`` is the resend when auto-cancel brought the deadline
    forward: the member already had this mail, and is told what changed.
    ``promoted`` is a waitlister handed a freed seat: this mail, not
    ``booking_promoted``, because it is the one a paid space cannot run without."""
    return _send_templated(
        "booking_pending_payment",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
            "amount": amount,
            "currency": currency,
            "deadline": deadline,
            "pay_now_url": pay_now_url,
            "bank_details": bank_details,
            "cash": cash,
            "reference": reference,
            "deadline_changed": deadline_changed,
            "promoted": promoted,
        },
        subject_args={"space": space_name},
    )


def send_booking_deadline_reminder_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    locale: str = "es",
    *,
    amount: str,
    currency: str,
    deadline: str,
    pay_now_url: str | None = None,
    bank_details: str | None = None,
    cash: bool = False,
    reference: str | None = None,
) -> bool:
    """Warn a member their pending booking is released soon unless paid (#603)."""
    return _send_templated(
        "booking_deadline_reminder",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
            "amount": amount,
            "currency": currency,
            "deadline": deadline,
            "pay_now_url": pay_now_url,
            "bank_details": bank_details,
            "cash": cash,
            "reference": reference,
        },
        subject_args={"space": space_name},
    )


def send_booking_cancelled_unpaid_email(
    to: str,
    member_name: str,
    space_name: str,
    booking_date: str,
    booking_time: str,
    locale: str = "es",
) -> bool:
    """Tell a member their booking was released for not being paid in time (#603)."""
    return _send_templated(
        "booking_cancelled_unpaid",
        to,
        locale,
        {
            "member_name": member_name,
            "space_name": space_name,
            "booking_date": booking_date,
            "booking_time": booking_time,
        },
        subject_args={"space": space_name},
    )


def send_announcement_email(
    to: str,
    subject: str,
    body_html: str,
    org_name: str,
    locale: str = "es",
) -> bool:
    """Send a broadcast announcement.

    The email subject is the announcement's own subject. ``body_html`` is the
    pre-rendered, sanitized markdown body (see ``communications.markdown``).
    """
    return _send_templated(
        "announcement",
        to,
        locale,
        {
            "subject": subject,
            "body_html": body_html,
            "org_name": org_name,
        },
        subject=subject,
    )


def send_receipt_delivery_email(
    to: str,
    member_name: str,
    receipt_number: str,
    amount: str,
    currency: str,
    org_name: str,
    pdf_bytes: bytes,
    locale: str = "es",
    pay_now_url: str | None = None,
    bank_details: str | None = None,
    cash: bool = False,
    direct_debit: bool = False,
    reference: str | None = None,
) -> bool:
    """Deliver a generated receipt PDF to the member it belongs to."""
    return _send_templated(
        "receipt_delivery",
        to,
        locale,
        {
            "member_name": member_name,
            "receipt_number": receipt_number,
            "amount": amount,
            "currency": currency,
            "org_name": org_name,
            "pay_now_url": pay_now_url,
            "bank_details": bank_details,
            "cash": cash,
            "direct_debit": direct_debit,
            "reference": reference,
        },
        subject_args={"receipt_number": receipt_number, "org_name": org_name},
        attachment=pdf_bytes,
        attachment_filename=f"{receipt_number}.pdf",
        attachment_mime="application/pdf",
    )


def send_billing_summary_email(
    to: str,
    rows: list[dict],
    total: int,
    any_failed: bool,
    locale: str = "es",
) -> bool:
    """Post-run summary of a recurring billing execution, for the admin address.

    ``rows`` is one entry per run: ``{"frequency": str, "count": int,
    "status": str}``. Plain dicts rather than ORM objects keep the template
    layer free of billing models.
    """
    return _send_templated(
        "billing_summary",
        to,
        locale,
        {
            "rows": rows,
            "total": total,
            "any_failed": any_failed,
        },
        subject_args={"total": total},
    )


def send_webhook_digest_email(
    to: str,
    events: list[dict],
    events_total: int,
    rejections: list[dict],
    locale: str = "es",
) -> bool:
    """The day's failed, ignored and refused payment notifications, for the admin address.

    ``events`` holds the newest of ``events_total``; ``rejections`` is one
    entry per provider with notifications refused at the signature check.
    """
    rejected_total = sum(r["count"] for r in rejections)
    return _send_templated(
        "webhook_digest",
        to,
        locale,
        {
            "events": events,
            "events_total": events_total,
            "events_hidden": events_total - len(events),
            "rejections": rejections,
            "rejected_total": rejected_total,
        },
        subject_args={"total": events_total + rejected_total},
    )
