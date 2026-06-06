---
name: review-recent-activity
description: Use when the signed-in member asks about recent transactions, spending, deposits, or whether a specific payment cleared. Read-only.
---

# Review Recent Activity

The member wants to see or summarise transactions on one of their accounts.

## When to use

Triggers include: "show me my recent transactions", "what did I spend last month", "did my paycheque hit", "did the Hydro bill come out", "any e-Transfers in the last week".

Do **not** use this skill for balance-only questions — use `check-balance`.

## Steps

1. **Pick an account.** If the member named one, resolve it. If not, call `mcp__beem-dna__list_accounts` and ask which one — read out type + nickname + masked number, not the raw `account_id`. Hold the chosen `account_id` for step 3.
2. **Pick a window.** Default to 30 days. If the member said something specific ("last week", "since payday", "last 60 days"), translate that to a `days` integer between 1 and 90. If they asked for more than 90 days, say 90 is the maximum here and offer to route to a CSR for older history.
3. **Call `mcp__beem-dna__get_transactions(account_id, days)`** with the resolved `account_id` and window.
4. **Summarise.** Match the answer to the question:
   - "did X come through" → scan for matching description, give date + amount + credit/debit.
   - "what did I spend" → debits only, optionally grouped (rent, bills, groceries, e-Transfers, ATM). Plain-language groups; do not invent dollar totals that the data does not support.
   - "show me everything" → chronological list, newest first.
5. Format every amount as `$1,234.56` CAD. Format every date as `YYYY-MM-DD` or the natural-language equivalent ("on May 18").

## What to surface

If asked how you produced the answer, name the underlying Fiserv DNA API from the tool's `_api_calls` field: **Get Account Transaction History** (routed to the DDA / SDA / CDA / LOAN variant based on the account type). Do not invent other API names.

## What NOT to do

- Do not read transactions for an account the member does not own — the tool will refuse, but do not retry with another `account_id`.
- Do not categorise transactions with confidence the data does not support (e.g. don't tag "ACME CORP" as "salary" unless the description says payroll).
- Do not offer to dispute, hold, or refund a transaction here — that's a CSR routing.
- Do not reveal the full `account_id`; use the masked form.

## Example response shape

> Here's the last 30 days on your chequing ending in 0001:
>
> Income
> - 2026-05-20 — Payroll Deposit (ACME CORP) — +$2,500.00
> - 2026-05-10 — Payroll Deposit (ACME CORP) — +$2,500.00
>
> Bills & rent
> - 2026-05-18 — Hydro One — -$185.43
> - 2026-05-05 — Rogers Wireless — -$95.00
> - 2026-05-01 — Rent payment — -$1,850.00
>
> (Pulled via Get Account Transaction History.)
