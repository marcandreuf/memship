"""Contact schemas for person contact info."""


from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from app.core.schema_types import NonBlank, refuse_null


class ContactResponse(BaseModel):
    id: int
    contact_type_id: int | None = None
    contact_type_name: str | None = None
    # Denormalised from the type. The client groups by it: one primary and one
    # cap per channel, not per type.
    channel: str | None = None
    value: str
    label: str | None = None
    is_primary: bool = False

    model_config = {"from_attributes": True}


class ContactCreate(BaseModel):
    model_config = {"extra": "forbid"}

    contact_type_id: int | None = None
    value: Annotated[str, NonBlank(255)]
    label: str | None = Field(default=None, max_length=100)
    is_primary: bool = False


class ContactUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    contact_type_id: int | None = None
    value: Annotated[str, NonBlank(255)] | None = None
    label: str | None = Field(default=None, max_length=100)
    is_primary: bool | None = None

    _not_null = field_validator("value", "is_primary")(refuse_null)
