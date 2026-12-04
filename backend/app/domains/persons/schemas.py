"""Person write schemas.

The read model (``PersonResponse``) lives in ``members.schemas`` for
historical reasons; the write model lives here, with the domain it edits.
"""

from datetime import date

from pydantic import BaseModel, Field, model_validator


class PersonUpdate(BaseModel):
    """Partial update: an omitted field keeps what is stored.

    ``extra="forbid"`` is the point of this schema (#387). The endpoint used
    to take a raw ``dict`` and filter it against a hand-written set, so a
    caller sending a field that does not exist — or one that belongs to a
    neighbouring model, like a member's ``status`` — was answered 200 with
    nothing done. An unknown field is now a 422, which tells the caller the
    truth: that field does not reach this model.

    Field bounds mirror the columns (``party.national_id`` 50,
    ``party.email`` 255, ``persons.first_name``/``last_name`` 100,
    ``persons.gender`` 20), so an oversized value is a 422 rather than a
    database error. Gender's catalogue membership stays with
    ``require_offered_gender`` in the endpoint, which needs the session and
    the stored value.
    """

    model_config = {"extra": "forbid"}

    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=255)
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    national_id: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def _names_cannot_be_nulled(self):
        """The columns are non-nullable; an explicit null used to reach the
        flush and come back as a 500. Omitting the field is how to keep a
        name."""
        for field in ("first_name", "last_name"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
