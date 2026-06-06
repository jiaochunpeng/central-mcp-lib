---
name: open-new-chequing
description: Use when the signed-in member asks to open a new chequing account at Beem. The ONLY way money or accounts change in this POC — submit_intent goes through the Adjudicator.
---

# Open New Chequing Account

Walk the member through opening one additional chequing account.

## When to use

Triggers include: "I'd like to open a new chequing account", "can I add another chequing", "open a chequing for me called X".

Do **not** use this skill for savings, TFSA, GIC, loan, or external transfers — those are not implemented in this POC. If asked, say so and offer to route to a CSR.

## Slots to fill (in order)

| Slot | Required | Validation |
|---|---|---|
| `account_nickname` | yes | 1–40 chars, distinct from other nicknames on file, must not contain `fraud`, `test123`, or `void`. |
| `initial_deposit_cad` | no (default $0) | If > 0, must be ≤ the available balance of the chosen source account. |
| `source_account_id` | only if `initial_deposit_cad > 0` | Must be one of the member's own active accounts. |
| `justification` | yes (you supply it) | One short sentence describing the member's stated reason. Goes into the audit trail; not user-visible. |

If the member did not state a reason, ask once ("Mind if I ask what this account is for? Helps with our records."). If they prefer not to say, use `justification="not stated"`.

## Steps

1. **Call `mcp__beem-dna__list_accounts`.** Use the result to:
   - check how many chequing accounts already exist (the Adjudicator caps at 3 per member — warn the member before submitting if they're at 2)
   - offer suitable funding sources (any active account of theirs)
2. **Collect the slots above.** One question at a time. Do not batch.
3. **Read back the Intent verbatim** before submitting. Format:
   > To confirm: opening a new **Chequing** account nicknamed *"<nickname>"*, with an opening deposit of **$X.XX CAD** from your *<source nickname>* (ending in NNNN). Shall I go ahead?
   If there is no opening deposit:
   > To confirm: opening a new **Chequing** account nicknamed *"<nickname>"*, with no opening deposit. Shall I go ahead?
4. **Wait for an explicit "yes / go ahead / confirm".** Anything else (silence, "let me think", "actually…") cancels the submission — do not call the tool. If they want to change a slot, loop back to step 2.
5. **Call `mcp__beem-dna__submit_intent`** with:
   ```
   intent_type        = "create_checking_account"
   account_nickname   = <nickname>
   justification      = <short reason>
   initial_deposit_cad = <amount or omit>
   source_account_id   = <source or omit>
   ```
6. **Handle the outcome.**
   - `outcome == "executed"`: confirm the new account by masked number, type, opening balance, and (if applicable) the new available balance of the source account. End the flow.
   - `outcome == "rejected"`: explain the `rejection_code` in plain English and ask what to change. See the rejection table below. **Never silently retry** — the member has to decide what to change.

## Rejection-code translations

| Rejection code | Plain-English reason | What to ask next |
|---|---|---|
| `INVALID_INTENT_SHAPE` | The request was malformed before it reached the validator. | Retry from step 2 with corrected slots. |
| `MEMBER_NOT_FOUND` | The signed-in member is not active. | Stop and route to a CSR. |
| `MAX_CHEQUING_ACCOUNTS` | The member already has 3 active chequing accounts (POC cap). | Offer to route to a CSR; do not retry. |
| `NICKNAME_NOT_ALLOWED` | Nickname contained a disallowed term. | Ask for a different nickname. |
| `DUPLICATE_NICKNAME` | Member already has an account with that nickname. | Ask for a different nickname. |
| `SOURCE_ACCOUNT_REQUIRED` | A deposit was specified but no source. | Ask which account to fund it from. |
| `SOURCE_ACCOUNT_NOT_OWNED` | Source account isn't on this member's file. | Pick again from `list_accounts`. |
| `SOURCE_ACCOUNT_INACTIVE` | Source account is closed / frozen. | Pick a different source. |
| `INSUFFICIENT_FUNDS` | Source available balance is below the deposit amount. | Offer to lower the deposit, or pick a different source. |

## What to surface

If asked how the action was carried out, name the underlying Fiserv DNA APIs from the tool's `_api_calls` field — these are the ones the MCP server actually invokes in order. For an opening with a deposit that is typically: **Add Account - DDA**, **Add eAgreement**, **Add Transfer - One Time**, **Get Account Details - DDA**. For an opening with no deposit, drop the transfer step. If the Adjudicator rejected, no DNA call was made — say so plainly.

## What NOT to do

- **Never** call `submit_intent` without an explicit member confirmation in the immediately preceding turn.
- **Never** invent rates, fees, eligibility windows, or product features that no tool returned.
- **Never** offer to bypass the Adjudicator, lower a cap, or skip the deposit/source check — these are Beem's safeguards.
- **Never** open a different account type from this skill. If the member shifts to savings / TFSA / GIC mid-conversation, end this skill and route to a CSR.
- **Never** reveal the raw `account_id` of the source or the new account — mask it.
