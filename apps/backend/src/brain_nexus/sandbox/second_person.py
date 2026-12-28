"""Mission 46: what an answer says about the decision of the second person on one record.

The stores fill both fields with the function their decision itself uses (``core.separation.verdict``); a page follows them and
compares no names, because one person can have two accounts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

WhyNot = Literal["NOT_OPEN", "ROLE", "OWN_WORK", "STARTED_REPAIR", "NOT_CONNECTED", "NOT_READY", "OTHER_PROPERTY"]


class SecondPerson(BaseModel):
    may_decide: bool = Field(default=False, description="may this signed-in person approve (confirm, activate) this record now")
    why_not: WhyNot | None = Field(default=None, description=(
        "why not: nothing waits for a decision (NOT_OPEN), another role decides (ROLE), it is this person's own work, also under"
        " another account (OWN_WORK), this person started the check that proposed it (STARTED_REPAIR), the account is not"
        " connected (NOT_CONNECTED), its test did not pass (NOT_READY), it does not belong to the property this person is limited to (OTHER_PROPERTY)"))


__all__ = ["SecondPerson", "WhyNot"]
