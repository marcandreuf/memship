"""Celery tasks for the communications domain."""

import logging

from app.core.celery_app import celery

logger = logging.getLogger(__name__)


@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def send_announcement_task(self, announcement_id: int) -> int:
    """Fan out an announcement email to its resolved audience.

    Triggered on Send (no Beat entry). Notification rows are written
    synchronously in the service; only the email fan-out is async.
    Returns the number of emails sent.
    """
    try:
        from app.core.email import mail_about, send_announcement_email
        from app.core.email_branding import get_email_branding
        from app.db.session import SessionLocal
        from app.domains.communications.markdown import render_markdown
        from app.domains.communications.models import (
            Announcement,
            AnnouncementRecipient,
        )
        from app.domains.communications.service import (
            email_recipients,
            resolve_audience,
        )
        from app.domains.mailing.policy import is_enabled as is_template_enabled
        from app.domains.organizations.models import OrganizationSettings

        db = SessionLocal()
        try:
            ann = (
                db.query(Announcement)
                .filter(Announcement.id == announcement_id)
                .first()
            )
            if not ann:
                logger.warning(f"Announcement {announcement_id} not found for email")
                return 0

            # The per-send gate in ``_send_templated`` would suppress each mail
            # individually; checking once here also skips rendering and the
            # audience walk, and reuses the session already open.
            if not is_template_enabled(db, "announcement"):
                logger.info(
                    f"Announcement {announcement_id}: email delivery disabled in settings"
                )
                return 0

            org = (
                db.query(OrganizationSettings)
                .filter(OrganizationSettings.id == 1)
                .first()
            )
            locale = (org.locale if org else None) or "es"
            org_name = (org.name if org else None) or "Memship"
            # The email rendering carries inline styles — mail clients do not
            # cascade from the layout the way the member view's page CSS does.
            body_html = render_markdown(
                ann.body, link_color=get_email_branding().color
            )

            # A retry resumes rather than restarts: whoever an earlier attempt
            # already reached is skipped, so an exception part-way through the
            # loop does not mail them again (#547). A recorded failure is not
            # skipped — the retry is that recipient's next chance.
            already_sent = {
                member_id
                for (member_id,) in db.query(AnnouncementRecipient.member_id).filter(
                    AnnouncementRecipient.announcement_id == announcement_id,
                    AnnouncementRecipient.email_sent.is_(True),
                )
            }

            members = resolve_audience(db, ann.target_type, ann.target_id)
            sent = 0
            for member, address in email_recipients(db, members):
                if member.id in already_sent:
                    continue
                with mail_about(member.id):
                    delivered = send_announcement_email(
                        address, ann.subject, body_html, org_name, locale
                    )
                # The outcome is written to the recipient row, not just counted
                # and returned to the Celery result backend, which nothing the
                # admin sees ever reads (#228). Committed per recipient so a
                # fan-out that dies part-way leaves a true record of what it
                # managed before it did.
                db.query(AnnouncementRecipient).filter(
                    AnnouncementRecipient.announcement_id == announcement_id,
                    AnnouncementRecipient.member_id == member.id,
                ).update({"email_sent": delivered})
                db.commit()
                if delivered:
                    sent += 1
            logger.info(f"Announcement {announcement_id}: {sent} emails sent")
            return sent
        finally:
            db.close()
    except Exception as exc:
        logger.error(f"Announcement email task failed: id={announcement_id}, error={exc}")
        raise self.retry(exc=exc)
