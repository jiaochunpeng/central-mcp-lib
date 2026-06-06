"""Pydantic types for the Intent → Adjudicator → Command pipeline.

The LLM planner can only emit Intents. The Adjudicator validates and either
issues a Command (which the executor runs) or returns a Rejection. This is
the security boundary: the LLM never executes writes directly.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class CreateCheckingAccountIntent(BaseModel):
    intent_type: Literal["create_checking_account"] = "create_checking_account"
    member_id: str
    account_nickname: str = Field(min_length=1, max_length=40)
    initial_deposit_cad: Decimal | None = None
    source_account_id: str | None = None
    justification: str = Field(min_length=4, max_length=400)

    @field_validator("initial_deposit_cad")
    @classmethod
    def _non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("initial_deposit_cad must be >= 0")
        return v


Intent = CreateCheckingAccountIntent  # union widens here when we add more intent types


class CreateCheckingAccountCommand(BaseModel):
    """A validated, signed instruction the executor will run.

    In production this gets a real HMAC signature tied to the Adjudicator's
    key; for the POC the command_id is the integrity anchor.
    """

    command_id: str = Field(default_factory=lambda: f"cmd_{uuid4().hex[:12]}")
    command_type: Literal["create_checking_account"] = "create_checking_account"
    member_id: str
    account_nickname: str
    initial_deposit_cad: Decimal | None
    source_account_id: str | None
    justification: str
    adjudicated_at: datetime = Field(default_factory=datetime.utcnow)


Command = CreateCheckingAccountCommand


class Rejection(BaseModel):
    """Structured refusal from the Adjudicator.

    The planner sees the reason and explains it to the member. The planner
    cannot bypass this — there is no other write path.
    """

    rejection_code: str  # e.g. "INSUFFICIENT_FUNDS", "DUPLICATE_NICKNAME"
    reason: str  # human-friendly explanation
    intent_summary: dict
