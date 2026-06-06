"""Deterministic validation of Intents.

This is where the design's C3/C4 constraints land: every dollar-moving
action passes through here, and the LLM cannot bypass it. Rules are
deliberately simple for the POC — production will pull from a full
authority matrix, FINTRAC rules engine, and disclosure pipeline.
"""

from __future__ import annotations

from decimal import Decimal

from .dna_client import DNAClient
from .models import (
    Command,
    CreateCheckingAccountCommand,
    CreateCheckingAccountIntent,
    Intent,
    Rejection,
)

MAX_CHEQUING_ACCOUNTS_PER_MEMBER = 3
BANNED_NICKNAME_TOKENS = {"fraud", "test123", "void"}


def adjudicate(intent: Intent, dna: DNAClient) -> Command | Rejection:
    if isinstance(intent, CreateCheckingAccountIntent):
        return _adjudicate_create_checking(intent, dna)
    return Rejection(
        rejection_code="UNSUPPORTED_INTENT",
        reason=f"intent_type {type(intent).__name__} not supported in this POC",
        intent_summary=intent.model_dump(mode="json"),
    )


def _adjudicate_create_checking(
    intent: CreateCheckingAccountIntent, dna: DNAClient
) -> Command | Rejection:
    summary = intent.model_dump(mode="json")

    try:
        dna.get_member_profile(intent.member_id)
    except KeyError:
        return Rejection(
            rejection_code="MEMBER_NOT_FOUND",
            reason=f"No active member found for {intent.member_id}.",
            intent_summary=summary,
        )

    accounts = dna.list_accounts(intent.member_id)

    chequing_count = sum(1 for a in accounts if a["account_type"] == "Chequing")
    if chequing_count >= MAX_CHEQUING_ACCOUNTS_PER_MEMBER:
        return Rejection(
            rejection_code="MAX_CHEQUING_ACCOUNTS",
            reason=(
                f"You already have {chequing_count} active chequing accounts, "
                f"which is the maximum ({MAX_CHEQUING_ACCOUNTS_PER_MEMBER}) per member."
            ),
            intent_summary=summary,
        )

    nickname_lower = intent.account_nickname.lower()
    if any(token in nickname_lower for token in BANNED_NICKNAME_TOKENS):
        return Rejection(
            rejection_code="NICKNAME_NOT_ALLOWED",
            reason="The account nickname contains a disallowed term.",
            intent_summary=summary,
        )
    if any(a["nickname"].lower() == nickname_lower for a in accounts):
        return Rejection(
            rejection_code="DUPLICATE_NICKNAME",
            reason=f"You already have an account named '{intent.account_nickname}'. Please pick a different nickname.",
            intent_summary=summary,
        )

    if intent.initial_deposit_cad and intent.initial_deposit_cad > 0:
        if not intent.source_account_id:
            return Rejection(
                rejection_code="SOURCE_ACCOUNT_REQUIRED",
                reason="An initial deposit was requested but no source account was provided.",
                intent_summary=summary,
            )
        source = dna.get_account(intent.source_account_id)
        if source is None or source["member_id"] != intent.member_id:
            return Rejection(
                rejection_code="SOURCE_ACCOUNT_NOT_OWNED",
                reason=f"Source account {intent.source_account_id} is not owned by this member.",
                intent_summary=summary,
            )
        if source["status"] != "Active":
            return Rejection(
                rejection_code="SOURCE_ACCOUNT_INACTIVE",
                reason=f"Source account {intent.source_account_id} is not active.",
                intent_summary=summary,
            )
        available = Decimal(str(source["available_balance_cad"]))
        if available < intent.initial_deposit_cad:
            return Rejection(
                rejection_code="INSUFFICIENT_FUNDS",
                reason=(
                    f"Source account {intent.source_account_id} has available balance "
                    f"${available:.2f} CAD, less than the requested deposit "
                    f"${intent.initial_deposit_cad:.2f} CAD."
                ),
                intent_summary=summary,
            )

    return CreateCheckingAccountCommand(
        member_id=intent.member_id,
        account_nickname=intent.account_nickname,
        initial_deposit_cad=intent.initial_deposit_cad,
        source_account_id=intent.source_account_id,
        justification=intent.justification,
    )
