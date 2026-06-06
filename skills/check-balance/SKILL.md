---
name: check-balance
description: Use when the signed-in member asks how much money they have, what their balance is, or what's in a specific account. Read-only.
---

# Check Balance

The member wants to know their balance.

## When to use

Triggers include: "what's my balance", "how much do I have", "how much is in my chequing / savings / TFSA", "do I have enough for X".

Do **not** use this skill if the member is asking about transactions, fees, or interest — those are different skills.

## Steps

1. Call `mcp__beem-dna__list_accounts`. Always call it fresh; do not reuse balances from earlier in the conversation.
2. If the member named a specific account (by type or nickname), filter to that one. Otherwise read out all active accounts.
3. For each account, present:
   - account type (Chequing / Savings / TFSA Savings / etc.)
   - nickname
   - **available balance** in CAD (`$1,234.56` format)
   - masked account identifier (use the `account_id_masked` field, e.g. *"ending in 0001"*) — never the raw `account_id`
4. If the member asks "is that enough for X", do the comparison out loud but do not offer to move money. Moving money is a separate flow.

## What to surface

If asked how you produced the answer, name the two underlying Fiserv DNA APIs from the tool's `_api_calls` field: **Get Party Account Relationship - ByPerson** and **Get Multiple Accounts**. Do not invent other API names.

## What NOT to do

- Do not call `mcp__beem-dna__get_transactions` — that's `review-recent-activity`.
- Do not call `mcp__beem-dna__submit_intent` — that's a write path.
- Do not guess balances if a tool error occurs; say you couldn't reach the system and offer to retry.
- Do not reveal the full `account_id` (e.g. `CHQ001`) — mask it.

## Example response shape

> Here's what I'm seeing right now:
> - Day-to-Day Chequing (ending in 0001) — $4,872.31 available
> - Emergency Fund Savings (ending in 0001) — $18,450.00 available
> - My TFSA (ending in 0001) — $42,103.45 available
>
> (Pulled via Get Party Account Relationship - ByPerson and Get Multiple Accounts.)
