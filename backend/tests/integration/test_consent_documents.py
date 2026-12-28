"""The consent document / member answer schema (#690 step 1).

These pin the constraints the rulings asked for, not SQLAlchemy's own
behaviour. Three are worth the lines:

``locales`` must never be empty, and the obvious spelling of that check does
not work. ``array_length(locales, 1)`` is **NULL** for ``{}``, and a CHECK
constraint passes on NULL because it only fails on an explicit false — so the
first version of this schema accepted a document covering no language at all.
``cardinality`` returns 0 and fails properly.

``version`` and ``document_version`` are what let a revised document be
re-collected, so an answer has to record the version it answered.

``granted`` false is a recorded refusal, which is a different state from an
unanswered document, which has no row.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from app.domains.consents.models import ConsentDocument, MemberConsent
from app.domains.members.models import Member, MembershipType
from app.domains.persons.models import Person


def _document(**overrides):
    fields = {
        "slug": "terms",
        "title": "Condiciones de contratación",
        "url": "https://example.org/condiciones.pdf",
        "category": "required",
    }
    fields.update(overrides)
    return ConsentDocument(**fields)


@pytest.fixture
def member(db):
    membership_type = MembershipType(name="Socio consentimientos", slug="socio-consentimientos")
    db.add(membership_type)
    db.flush()
    person = Person(first_name="Nuria", last_name="Vidal", email="nuria@example.org")
    db.add(person)
    db.flush()
    member = Member(party_id=person.party_id, membership_type_id=membership_type.id)
    db.add(member)
    db.flush()
    return member


class TestDocumentDefaults:
    def test_a_new_document_covers_spanish_at_version_one(self, db):
        document = _document()
        db.add(document)
        db.flush()

        assert document.version == 1
        assert document.locales == ["es"]
        assert document.is_active is True
        assert document.display_order == 1

    def test_a_document_may_cover_every_locale(self, db):
        document = _document(locales=["es", "ca", "en"])
        db.add(document)
        db.flush()

        assert document.locales == ["es", "ca", "en"]


class TestDocumentConstraints:
    def test_category_outside_the_three_is_refused(self, db):
        db.add(_document(category="mandatory"))
        with pytest.raises(IntegrityError):
            db.flush()

    def test_an_unsupported_locale_is_refused(self, db):
        db.add(_document(locales=["es", "fr"]))
        with pytest.raises(IntegrityError):
            db.flush()

    def test_a_document_covering_no_locale_is_refused(self, db):
        """The NULL-versus-zero trap: ``array_length('{}', 1)`` is NULL, and a
        CHECK passes on NULL. Only ``cardinality`` rejects this."""
        db.add(_document(locales=[]))
        with pytest.raises(IntegrityError):
            db.flush()

    def test_version_below_one_is_refused(self, db):
        db.add(_document(version=0))
        with pytest.raises(IntegrityError):
            db.flush()

    def test_two_documents_cannot_share_a_slug(self, db):
        db.add(_document())
        db.flush()
        db.add(_document(title="Otra cosa"))
        with pytest.raises(IntegrityError):
            db.flush()


class TestMemberAnswers:
    def test_an_answer_records_the_version_it_was_given_against(self, db, member):
        document = _document(version=3)
        db.add(document)
        db.flush()

        answer = MemberConsent(
            member_id=member.id, document_id=document.id, document_version=3
        )
        db.add(answer)
        db.flush()

        assert answer.granted is True
        assert answer.document_version == 3

    def test_a_refusal_is_a_recorded_answer(self, db, member):
        document = _document(category="optional")
        db.add(document)
        db.flush()

        answer = MemberConsent(
            member_id=member.id, document_id=document.id, granted=False
        )
        db.add(answer)
        db.flush()

        assert answer.granted is False

    def test_a_member_answers_a_document_once(self, db, member):
        document = _document()
        db.add(document)
        db.flush()

        db.add(MemberConsent(member_id=member.id, document_id=document.id))
        db.flush()
        db.add(MemberConsent(member_id=member.id, document_id=document.id))
        with pytest.raises(IntegrityError):
            db.flush()

    def test_an_answer_version_below_one_is_refused(self, db, member):
        document = _document()
        db.add(document)
        db.flush()

        db.add(
            MemberConsent(
                member_id=member.id, document_id=document.id, document_version=0
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()

    def test_deleting_a_document_takes_its_answers(self, db, member):
        document = _document()
        db.add(document)
        db.flush()
        db.add(MemberConsent(member_id=member.id, document_id=document.id))
        db.flush()

        db.delete(document)
        db.flush()

        remaining = (
            db.query(MemberConsent).filter_by(member_id=member.id).count()
        )
        assert remaining == 0
