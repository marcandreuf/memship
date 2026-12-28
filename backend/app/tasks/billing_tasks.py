"""Celery tasks for recurring (scheduled) membership billing and payment reminders."""

import logging

from sqlalchemy.orm import Session

from app.core.celery_app import celery

logger = logging.getLogger(__name__)


def _notify_admin(db, runs) -> None:
    """Send the optional post-run summary email if an address is configured.

    No-op when ``billing_notification_email`` is unset. Best-effort: a failure to
    send must not fail the billing run itself.
    """
    from app.core.email import send_billing_summary_email
    from app.domains.organizations.models import OrganizationSettings

    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    features = (org.features if org else None) or {}
    to = features.get("billing_notification_email")
    if not to:
        return

    total = sum(r.receipts_generated for r in runs)
    any_failed = any(r.status != "success" for r in runs)
    locale = (org.locale if org else None) or "es"
    rows = [
        {"frequency": r.frequency, "count": r.receipts_generated, "status": r.status}
        for r in runs
    ]

    try:
        send_billing_summary_email(to, rows, total, any_failed, locale)
    except Exception as exc:  # noqa: BLE001 — notification is best-effort
        logger.error(f"Billing notification email failed: to={to}, error={exc}")


@celery.task
def scheduled_billing_run() -> dict:
    """Daily Beat entry point: run any due recurring billing, then notify admin.

    Each receipt the run emits is mailed to its member before the admin summary
    goes out, so a member billed by the scheduler hears about the fee when it is
    issued rather than when it is overdue (#580).

    Returns a small summary dict for the Celery result backend / logs.
    """
    from app.db.session import SessionLocal
    from app.domains.billing.recurring_billing_service import run_scheduled_billing
    from app.domains.billing.service import dispatch_receipt_deliveries

    db = SessionLocal()
    try:
        emitted: list[int] = []
        runs = run_scheduled_billing(db, emitted_receipt_ids=emitted)
        db.commit()
        # After the commit, never before: a worker must not read a receipt whose
        # row is not visible yet, and a run that rolled back must not leave mail
        # sent. Before _notify_admin, because the member's receipt matters more
        # than the summary and the admin mail is the slower of the two.
        dispatch_receipt_deliveries(emitted)
        if runs:
            _notify_admin(db, runs)
        summary = {
            "runs": len(runs),
            "receipts_generated": sum(r.receipts_generated for r in runs),
            "receipts_emailed": len(emitted),
        }
        logger.info(f"Scheduled billing run complete: {summary}")
        return summary
    except Exception as exc:
        db.rollback()
        logger.error(f"Scheduled billing run failed: {exc}")
        raise
    finally:
        db.close()


@celery.task
def scheduled_payment_reminders() -> dict:
    """Daily Beat entry point: void what was abandoned, mark overdue, then remind.

    Abandoned plan purchases and abandoned donations are voided first and
    unconditionally. Neither is a debt — nobody received the plan, and nobody
    gave the money — so they must never reach ``mark_overdue`` and be chased
    for money that is not owed, and that has to hold whether or not the club
    has switched payment reminders on. Everything after it is the ordinary
    dunning pass, which stays a no-op (zero counts) while reminders are
    disabled in org settings.

    The donation sweep runs on every instance, including one with the donate
    page switched off: a club that switches the feature off still has whatever
    receipts it raised while it was on, and those must not become debts because
    the flag moved.

    Returns a small summary dict for the Celery result backend / logs.
    """
    from app.db.session import SessionLocal
    from app.domains.billing.donation_service import expire_unpaid_donations
    from app.domains.billing.membership_purchase_service import expire_unpaid_purchases
    from app.domains.billing.reminder_service import run_scheduled_reminders

    from app.domains.billing.seats import expire_unpaid_seats

    db = SessionLocal()
    try:
        purchases_expired = expire_unpaid_purchases(db)
        donations_expired = expire_unpaid_donations(db)
        summary = {
            "purchases_expired": purchases_expired,
            "donations_expired": donations_expired,
            "seats_expired": expire_unpaid_seats(db),
        }
        summary.update(run_scheduled_reminders(db))
        db.commit()
        logger.info(f"Scheduled payment reminders complete: {summary}")
        return summary
    except Exception as exc:
        db.rollback()
        logger.error(f"Scheduled payment reminders failed: {exc}")
        raise
    finally:
        db.close()


@celery.task
def scheduled_seat_deadlines() -> dict:
    """Five-minute Beat entry point: release unpaid seats past their deadline, then
    warn the holders of those about to reach theirs.

    Independent of ``payment_reminders_enabled``: a club that turned auto-cancel
    on has asked for exactly this, whatever it does about dunning.
    """
    from app.db.session import SessionLocal
    from app.domains.billing.seats import expire_unpaid_seats, remind_unpaid_seats

    db = SessionLocal()
    try:
        summary = {
            "seats_expired": expire_unpaid_seats(db),
            "seats_reminded": remind_unpaid_seats(db),
        }
        db.commit()
        logger.info(f"Scheduled seat deadlines complete: {summary}")
        return summary
    except Exception as exc:
        db.rollback()
        logger.error(f"Scheduled seat deadlines failed: {exc}")
        raise
    finally:
        db.close()


@celery.task
def scheduled_membership_lapse() -> dict:
    """Daily Beat entry point: revert members whose membership fee went unpaid.

    Runs after the reminder pass, so a member who is about to lapse has already
    had today's chase sent before losing access. Deliberately independent of
    ``payment_reminders_enabled`` — a club that has not switched dunning on still
    stops giving a paid tier away for free — which is why the settings screen
    warns that without reminders the member's first notice is losing access.

    Returns a small summary dict for the Celery result backend / logs.
    """
    from app.db.session import SessionLocal
    from app.domains.billing.lapse_service import revert_lapsed_members

    db = SessionLocal()
    try:
        summary = revert_lapsed_members(db)
        db.commit()
        logger.info(f"Membership lapse run complete: {summary}")
        return summary
    except Exception as exc:
        db.rollback()
        logger.error(f"Membership lapse run failed: {exc}")
        raise
    finally:
        db.close()


@celery.task
def scheduled_webhook_digest() -> dict:
    """Daily Beat entry point: email the last day's payment notification problems (#514).

    Failed and ignored notifications, and those refused at the signature
    check, to ``billing_notification_email``. Silent when there is no address
    or nothing went wrong; the template switch in Settings applies as usual.
    Best-effort like the billing summary: a send failure is logged, not raised.
    """
    from datetime import datetime, timezone

    from app.core.email import send_webhook_digest_email
    from app.db.session import SessionLocal
    from app.domains.billing.webhook_digest import build_digest
    from app.domains.organizations.models import OrganizationSettings

    db = SessionLocal()
    try:
        org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
        to = ((org.features if org else None) or {}).get("billing_notification_email")
        if not to:
            return {"sent": False, "reason": "no_address"}

        digest = build_digest(db, datetime.now(timezone.utc), org.timezone if org else None)
        if digest.is_empty:
            return {"sent": False, "reason": "nothing_to_report"}

        try:
            sent = send_webhook_digest_email(
                to,
                digest.events,
                digest.events_total,
                digest.rejections,
                (org.locale if org else None) or "es",
            )
        except Exception as exc:  # noqa: BLE001 — notification is best-effort
            logger.error(f"Webhook digest email failed: to={to}, error={exc}")
            sent = False
        return {"sent": bool(sent), "events": digest.events_total, "rejections": len(digest.rejections)}
    finally:
        db.close()


@celery.task
def payment_notifications_fanout(receipt_ids: list[int]) -> int:
    """Queue one notification task per receipt that has just been paid.

    Enqueued once by ``dispatch_payment_notifications``, whatever the batch
    size: closing a SEPA remittance can settle hundreds of receipts, and the
    request that does it must not make hundreds of queue round-trips. Fanning
    out from a worker instead gives every receipt its own task, so one that
    fails — a bad address, a template error — cannot strand the rest.
    """
    for receipt_id in receipt_ids:
        send_payment_notification.delay(receipt_id)
    return len(receipt_ids)


@celery.task
def receipt_deliveries_fanout(receipt_ids: list[int]) -> int:
    """Queue one receipt email per receipt an unattended billing run emitted.

    Enqueued once by ``dispatch_receipt_deliveries``, for the same reason as
    ``payment_notifications_fanout``: a monthly run bills every active member, so
    the caller must not pay a queue round-trip each. Each receipt then gets its own
    task, which carries its own retry and cannot be stranded by another's failure.

    ``send_receipt_email_task`` is the task the manual emit endpoint dispatches, so
    the organisation's switch for the ``receipt_delivery`` template is honoured
    here without this knowing about it: the check lives in ``_send_templated``.
    """
    from app.tasks.email_tasks import send_receipt_email_task

    for receipt_id in receipt_ids:
        send_receipt_email_task.delay(receipt_id)
    return len(receipt_ids)


def _send_payment_confirmation(db: Session, receipt_id: int) -> bool:
    """Compose and send the confirmation for one receipt that has been paid.

    Only what the receipt itself carries reaches the member: number, concept,
    amount, payment date and — when the method settles out of sight — how it was
    paid. Nothing about the mandate or the account it was collected from; a
    member does not expect their bank details in an inbox.
    """
    from app.core.email import mail_about, send_payment_confirmation_email
    from app.domains.billing.models import Receipt
    from app.domains.billing.pdf import PAYMENT_METHOD_LABELS
    from app.domains.members.guardian import member_mail_address
    from app.domains.members.models import Member
    from app.domains.organizations.models import OrganizationSettings
    from app.domains.persons.models import Person

    receipt = db.query(Receipt).filter(Receipt.id == receipt_id).first()
    if not receipt:
        logger.warning(f"Receipt {receipt_id} not found for payment notification")
        return False

    member = (
        db.query(Member)
        .filter(Member.party_id == receipt.party_id)
        .order_by(Member.is_active.desc(), Member.id.desc())
        .first()
    )
    person = (
        db.query(Person).filter(Person.party_id == member.party_id).first() if member else None
    )
    address = member_mail_address(db, member)
    if not person or not address:
        logger.warning(f"No email for the payer of receipt {receipt_id}")
        return False

    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    locale = (org.locale if org else None) or "es"
    labels = PAYMENT_METHOD_LABELS.get(locale, PAYMENT_METHOD_LABELS["es"])

    with mail_about(member.id):
        return send_payment_confirmation_email(
            to=address,
            member_name=" ".join(filter(None, [person.first_name, person.last_name]))
            or address,
            receipt_number=receipt.receipt_number,
            description=receipt.description,
            amount=f"{receipt.total_amount:.2f}",
            currency=(org.currency if org else None) or "EUR",
            payment_date=receipt.payment_date.isoformat() if receipt.payment_date else "",
            org_name=(org.name if org else None) or "Memship",
            payment_method_label=labels.get(receipt.payment_method),
            locale=locale,
        )


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_payment_notification(self, receipt_id: int) -> bool:
    """Send the outbound notifications owed for one paid receipt.

    The seam for anything that must be *sent* after a payment, as opposed to
    written: those effects run inline in ``mark_receipt_paid``, inside the
    transaction that records the payment.

    Today that is the payment confirmation, which matters most for the methods
    that settle out of the member's sight — a SEPA collection reconciled days
    later, cash or a transfer marked paid by an admin. Off until the club
    switches it on, like every catalogued template.
    """
    from app.db.session import SessionLocal

    try:
        db = SessionLocal()
        try:
            return _send_payment_confirmation(db, receipt_id)
        finally:
            db.close()
    except Exception as exc:
        logger.error(
            f"Payment notification failed: receipt_id={receipt_id}, error={exc}"
        )
        raise self.retry(exc=exc)


@celery.task
def send_queued_reminder(reminder_id: int, payload: dict) -> str:
    """Deliver a reminder the request path queued, and record the outcome on
    its row. The payload was resolved when the row was written, so the task
    does not re-read the receipt; a transport failure lands as ``failed`` with
    the error, the same as the synchronous path, rather than retrying blind.

    Returns the row's resulting status, or ``not_queued`` when there was nothing
    to deliver — distinct from the ``skipped`` status a suppressed send records,
    which is an outcome rather than a no-op.
    """
    from app.db.session import SessionLocal
    from app.domains.billing.models import ReceiptReminder
    from app.domains.billing.reminder_service import deliver, record_outcome

    db = SessionLocal()
    try:
        reminder = db.query(ReceiptReminder).filter(ReceiptReminder.id == reminder_id).first()
        if reminder is None or reminder.status != "queued":
            return "not_queued"
        record_outcome(reminder, *deliver(payload))
        db.commit()
        return reminder.status
    except Exception as exc:
        db.rollback()
        logger.error(f"Queued reminder {reminder_id} failed: {exc}")
        raise
    finally:
        db.close()
