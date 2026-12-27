"""Celery tasks for asynchronous email sending."""

import logging

from app.core.celery_app import celery
from app.core.email import (
    TRANSIENT_FAILURES,
    EmailOutcome,
    EmailResult,
    mail_about,
    send_booking_cancelled_email,
    send_booking_cancelled_unpaid_email,
    send_booking_confirmation_email,
    send_booking_deadline_reminder_email,
    send_booking_pending_payment_email,
    send_booking_promoted_email,
    send_booking_seat_available_email,
    send_booking_waitlisted_email,
    send_email,
    send_receipt_delivery_email,
    send_registration_approved_email,
    send_registration_confirmation_email,
    send_registration_cancellation_email,
    send_late_payment_alert_email,
    send_late_payment_refund_email,
    send_payment_deadline_reminder_email,
    send_registration_cancelled_unpaid_email,
    send_registration_pending_payment_email,
    send_registration_rejected_email,
    send_waitlist_promotion_email,
)

logger = logging.getLogger(__name__)

# Seconds before each later attempt at a mail whose first, inline send failed
# transiently: about half an hour in all, long enough to ride out a provider
# blip or a per-minute rate limit without leaving the applicant waiting a day.
RETRY_DELAYS = (60, 300, 1500)


def queue_email_retry(task, **kwargs) -> bool:
    """Schedule the first later attempt; whether it was queued.

    A broker that is down must not fail the request that already did its work,
    but it has to leave a trace, and the caller has to know the mail is not
    coming so it can say so.
    """
    try:
        task.apply_async(kwargs=kwargs, countdown=RETRY_DELAYS[0])
        return True
    except Exception as exc:  # noqa: BLE001 — dispatch is best-effort
        logger.error(f"Could not queue email retry: task={task.name}, error={exc}")
        return False


def _retry_if_transient(task, result: EmailResult, to: str) -> bool:
    """Retry a transient failure on the remaining schedule; give up on anything else.

    These senders report a failure as a result, never by raising, so the retry
    is decided here rather than by Celery's exception-driven autoretry.
    """
    if result.outcome is EmailOutcome.FAILED and result.failure in TRANSIENT_FAILURES:
        attempt = task.request.retries + 1
        if attempt < len(RETRY_DELAYS):
            raise task.retry(countdown=RETRY_DELAYS[attempt])
        logger.error(
            f"Email retries exhausted: task={task.name}, to={to}, reason={result.failure.value}"
        )
    elif result.outcome is EmailOutcome.FAILED:
        logger.error(
            f"Email retry stopped on a permanent failure: task={task.name}, to={to}, "
            f"reason={result.failure.value if result.failure else None}"
        )
    return result.outcome is EmailOutcome.SENT


@celery.task(bind=True, max_retries=len(RETRY_DELAYS) - 1)
def retry_registration_approved_email_task(
    self,
    to: str,
    first_name: str,
    member_number: str,
    login_url: str,
    sso_providers: list[str],
    has_password: bool,
) -> bool:
    """Later attempts at an approval mail whose inline send failed transiently (#449)."""
    result = send_registration_approved_email(
        to, first_name, member_number, login_url,
        sso_providers=sso_providers, has_password=has_password,
    )
    return _retry_if_transient(self, result, to)


@celery.task(bind=True, max_retries=len(RETRY_DELAYS) - 1)
def retry_registration_rejected_email_task(
    self, to: str, first_name: str, reason: str | None = None,
    about_member_id: int | None = None,
) -> bool:
    """Later attempts at a rejection mail whose inline send failed transiently (#449)."""
    with mail_about(about_member_id):
        result = send_registration_rejected_email(to, first_name, reason)
    return _retry_if_transient(self, result, to)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_email_task(self, to: str, subject: str, html_body: str) -> bool:
    """Send a generic email asynchronously."""
    try:
        return send_email(to, subject, html_body)
    except Exception as exc:
        logger.error(f"Email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_registration_email_task(
    self,
    to: str,
    member_name: str,
    activity_name: str,
    status: str,
    activity_date: str | None = None,
    location: str | None = None,
    locale: str = "es",
    cancellation_deadline_minutes: int | None = None,
    late_cancellation_keeps_payment: bool = False,
    about_member_id: int | None = None,
) -> bool:
    """Send registration confirmation/waitlist email."""
    try:
        with mail_about(about_member_id):
            return send_registration_confirmation_email(
                to, member_name, activity_name, status, activity_date, location, locale,
                cancellation_deadline_minutes, late_cancellation_keeps_payment,
            )
    except Exception as exc:
        logger.error(f"Registration email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_pending_payment_email_task(
    self,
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
    about_member_id: int | None = None,
) -> bool:
    """Tell the member their seat is held until they pay, and how to pay."""
    try:
        with mail_about(about_member_id):
            return send_registration_pending_payment_email(
                to,
                member_name,
                activity_name,
                amount,
                currency,
                deadline=deadline,
                pay_now_url=pay_now_url,
                bank_details=bank_details,
                cash=cash,
                due_date=due_date,
                reference=reference,
                locale=locale,
                deadline_added=deadline_added,
                promoted=promoted,
                cancellation_deadline_minutes=cancellation_deadline_minutes,
                late_cancellation_keeps_payment=late_cancellation_keeps_payment,
            )
    except Exception as exc:
        logger.error(f"Pending-payment email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_deadline_reminder_email_task(
    self,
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
    about_member_id: int | None = None,
) -> bool:
    """Warn the member their unpaid seat is about to be released."""
    try:
        with mail_about(about_member_id):
            return send_payment_deadline_reminder_email(
                to,
                member_name,
                activity_name,
                amount,
                currency,
                deadline=deadline,
                pay_now_url=pay_now_url,
                bank_details=bank_details,
                cash=cash,
                due_date=due_date,
                reference=reference,
                locale=locale,
            )
    except Exception as exc:
        logger.error(f"Deadline reminder email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_late_payment_alert_email_task(
    self,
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
    """Alert the club to a payment for a seat that had already been released."""
    try:
        return send_late_payment_alert_email(
            to, member_name, seat_name, amount, currency, receipt_number,
            gateway, seat_confirmed, locale,
        )
    except Exception as exc:
        logger.error(f"Late payment alert task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_late_payment_refund_email_task(
    self,
    to: str,
    member_name: str,
    activity_name: str,
    amount: str,
    currency: str,
    receipt_number: str,
    locale: str = "es",
    about_member_id: int | None = None,
) -> bool:
    """Tell the member a late payment found no seat and is owed back."""
    try:
        with mail_about(about_member_id):
            return send_late_payment_refund_email(
                to, member_name, activity_name, amount, currency, receipt_number, locale
            )
    except Exception as exc:
        logger.error(f"Late payment refund email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_unpaid_cancellation_email_task(
    self, to: str, member_name: str, activity_name: str, locale: str = "es",
    about_member_id: int | None = None,
) -> bool:
    """Tell the member their seat was released because it was not paid."""
    try:
        with mail_about(about_member_id):
            return send_registration_cancelled_unpaid_email(
                to, member_name, activity_name, locale
            )
    except Exception as exc:
        logger.error(f"Unpaid-cancellation email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_cancellation_email_task(
    self,
    to: str,
    member_name: str,
    activity_name: str,
    cancelled_by: str | None = None,
    locale: str = "es",
    refund_due: bool = False,
    about_member_id: int | None = None,
) -> bool:
    """Send registration cancellation email."""
    try:
        with mail_about(about_member_id):
            return send_registration_cancellation_email(
                to, member_name, activity_name, cancelled_by, locale, refund_due,
            )
    except Exception as exc:
        logger.error(f"Cancellation email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_promotion_email_task(
    self,
    to: str,
    member_name: str,
    activity_name: str,
    activity_date: str | None = None,
    location: str | None = None,
    locale: str = "es",
    about_member_id: int | None = None,
) -> bool:
    """Send waitlist promotion email."""
    try:
        with mail_about(about_member_id):
            return send_waitlist_promotion_email(
                to, member_name, activity_name, activity_date, location, locale
            )
    except Exception as exc:
        logger.error(f"Promotion email task failed: to={to}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_booking_email_task(
    self,
    kind: str,
    to: str,
    member_name: str,
    space_name: str,
    date_str: str,
    time_str: str,
    locale: str = "es",
    position: int | None = None,
    cancellation_deadline_minutes: int | None = None,
    payment: dict | None = None,
    refund_due: bool = False,
    late_cancellation_keeps_payment: bool = False,
    about_member_id: int | None = None,
) -> bool:
    """Send a booking email of the given ``kind``.

    ``payment`` is the amount, deadline and ways to pay of a booking held until
    paid, resolved by the service so the task never re-reads the row."""
    try:
        with mail_about(about_member_id):
            if kind == "confirmation":
                return send_booking_confirmation_email(
                    to, member_name, space_name, date_str, time_str,
                    cancellation_deadline_minutes, locale, late_cancellation_keeps_payment,
                )
            if kind == "waitlisted":
                return send_booking_waitlisted_email(
                    to, member_name, space_name, date_str, time_str, position, locale,
                )
            if kind == "promoted":
                return send_booking_promoted_email(
                    to, member_name, space_name, date_str, time_str, locale,
                )
            if kind == "seat_available":
                return send_booking_seat_available_email(
                    to, member_name, space_name, date_str, time_str, locale, **payment,
                )
            if kind == "pending_payment":
                return send_booking_pending_payment_email(
                    to, member_name, space_name, date_str, time_str, locale, **payment,
                )
            if kind == "deadline_reminder":
                return send_booking_deadline_reminder_email(
                    to, member_name, space_name, date_str, time_str, locale, **payment,
                )
            if kind == "cancelled_unpaid":
                return send_booking_cancelled_unpaid_email(
                    to, member_name, space_name, date_str, time_str, locale,
                )
            if kind == "cancelled":
                return send_booking_cancelled_email(
                    to, member_name, space_name, date_str, time_str, locale,
                    refund_due=refund_due,
                )
            logger.error(f"Unknown booking email kind: {kind}")
            return False
    except Exception as exc:
        logger.error(f"Booking email task failed: to={to}, kind={kind}, error={exc}")
        raise self.retry(exc=exc)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_receipt_email_task(self, receipt_id: int) -> bool:
    """Generate receipt PDF and send it by email to the member."""
    try:
        from app.db.session import SessionLocal
        from app.domains.billing.models import Receipt
        from app.domains.billing.payment_instructions import delivery_instructions
        from app.domains.billing.pdf import generate_receipt_pdf
        from app.domains.members.guardian import member_mail_address
        from app.domains.members.models import Member
        from app.domains.organizations.models import OrganizationSettings
        from app.domains.persons.models import Person

        db = SessionLocal()
        try:
            receipt = db.query(Receipt).filter(Receipt.id == receipt_id).first()
            if not receipt:
                logger.warning(f"Receipt {receipt_id} not found for email")
                return False

            member = (
                db.query(Member)
                .filter(Member.party_id == receipt.party_id)
                .order_by(Member.is_active.desc(), Member.id.desc())
                .first()
            )
            if not member:
                logger.warning(f"No member for party {receipt.party_id} on receipt email")
                return False

            person = db.query(Person).filter(Person.party_id == member.party_id).first()
            address = member_mail_address(db, member)
            if not person or not address:
                logger.warning(f"No email for member {member.id}")
                return False

            org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
            locale = org.locale or "es"

            pdf_bytes = generate_receipt_pdf(db, receipt)
            instructions = delivery_instructions(db, receipt, org, locale)

            with mail_about(member.id):
                return send_receipt_delivery_email(
                    to=address,
                    member_name=person.first_name,
                    receipt_number=receipt.receipt_number,
                    amount=f"{receipt.total_amount:.2f}",
                    currency=org.currency or "EUR",
                    org_name=org.name,
                    pdf_bytes=pdf_bytes,
                    locale=locale,
                    pay_now_url=instructions.pay_now_url,
                    bank_details=instructions.bank_details,
                    cash=instructions.cash,
                    direct_debit=instructions.direct_debit,
                    reference=instructions.reference,
                )
        finally:
            db.close()
    except Exception as exc:
        logger.error(f"Receipt email task failed: receipt_id={receipt_id}, error={exc}")
        raise self.retry(exc=exc)
