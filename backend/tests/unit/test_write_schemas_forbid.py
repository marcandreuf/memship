"""Every ``*Update`` and ``*Create`` schema refuses fields it will not write (#387).

``PUT /members/{id}`` with ``{"status": "cancelled"}`` answered 200 and wrote
nothing, because pydantic's default is to silently discard unknown fields.
The rule decided for #387: an update schema declares ``extra="forbid"``, so a
field the schema will not write is a 422 that names itself rather than a
success that lies. #673 extended the rule to the create schemas, where the
silent discard is worse to detect: a typo'd optional field creates the record
without the value and nothing ever looks wrong. The rule is recorded in
``CLAUDE.md``'s backend conventions; this walker is what keeps it from
drifting.

The premise, stated because ``test_blank_text_fields`` once paid for leaving
its own unstated: a class named ``*Update`` or ``*Create`` is the body of a
write endpoint. Nothing here assumes anything about its fields' optionality —
that premise belongs to the partial-update walker next door, which states and
guards it separately. And the assertion is on the declaration, not on
behaviour: a ``model_validate`` probe with a junk key would also raise for a
missing required field, which would pass the test for the wrong reason.
"""

import importlib
import pkgutil

import pytest
from pydantic import BaseModel

import app.api
import app.domains


def _write_models():
    seen = set()
    for prefix, path in (
        ("app.domains.", app.domains.__path__),
        # ProfileUpdate and PaymentMethodUpdate live in an endpoint module,
        # so walking only the schema modules would miss exactly the kind of
        # schema most likely to be added without the rule in mind.
        ("app.api.", app.api.__path__),
    ):
        for info in pkgutil.walk_packages(path, prefix):
            module = importlib.import_module(info.name)
            for obj in vars(module).values():
                if (
                    isinstance(obj, type)
                    and issubclass(obj, BaseModel)
                    and obj.__module__ == module.__name__
                    and obj.__name__.endswith(("Update", "Create"))
                    and obj not in seen
                ):
                    seen.add(obj)
                    yield obj


MODELS = sorted(_write_models(), key=lambda m: (m.__module__, m.__name__))


def test_the_walk_finds_the_models():
    found = {m.__name__ for m in MODELS}
    assert {
        "MemberUpdate",
        "ProfileUpdate",
        "SpaceUpdate",
        "UserLockUpdate",
        "OrganizationSettingsUpdate",
        "MemberCreate",
        "ActivityCreate",
        "ReceiptCreate",
        "InvitationCreate",
    } <= found, found
    # A floor, not a pin: a refactor that quietly stopped the walk from
    # finding most of the tree should fail loudly, a new schema should not.
    assert len(MODELS) >= 55


@pytest.mark.parametrize(
    "model", MODELS, ids=[f"{m.__module__}.{m.__name__}" for m in MODELS]
)
def test_a_write_schema_forbids_unknown_fields(model):
    assert model.model_config.get("extra") == "forbid", (
        f"{model.__name__} silently discards unknown fields; declare "
        '`model_config = {"extra": "forbid"}` (#387, #673)'
    )
