---
name: verify-member-identity
description: Use at the start of a sensitive flow, or when the signed-in member asks whether Beem's records about them are up to date (name, address, contact, branch, language). Read-only.
---

# Verify Member Identity

Read back the profile Beem has on file and confirm it with the member.

## When to use

Triggers include: "is my address still right", "do you have my new phone", "what's my branch", "am I down as French or English", "before I do this, can you confirm who I am".

Also use this skill **silently** as a pre-step in any flow where Beem needs to be sure the member is who the system thinks they are before proceeding — for example, before invoking `open-new-chequing` for the first time in a conversation.

## Steps

1. Call `mcp__beem-dna__get_member_profile`. No arguments.
2. Read back the fields the member is most likely to care about, in this order:
   - full name (and preferred name if different)
   - mailing address (one line; full city + province + postal code)
   - email and phone (one of each; ask which is preferred for callbacks)
   - branch
   - language preference (en-CA / fr-CA)
   - member-since date (only if the member asks how long they've been with Beem)
3. Ask one closing question: *"Does that all look right?"*
4. If the member says something is wrong (address change, phone change, name change), say you can't update it directly here and you'll route it to a CSR. **Do not** call `submit_intent` — there is no Intent type for profile changes in this POC.

## What to surface

If asked how you produced the answer, name the two underlying Fiserv DNA APIs from the tool's `_api_calls` field: **Get Party By Member Num Org** and **Get Address**. Do not invent other API names.

## What NOT to do

- Do not ask the member for their SIN, full account number, card number, PIN, or password to "verify" them. The signed-in member is already authenticated by the IdP; this skill only reads back what's on file.
- Do not offer to file a name / address / phone change yourself — route to a CSR.
- Do not pull transactions, balances, or any other data unless the member asks.

## Example response shape

> Here's what Beem has on file:
> - Jane Doe (preferred: Jane)
> - 123 Main St, Toronto ON, M5V 2H1
> - jane.doe@example.ca · +1-416-555-0142
> - Branch: Toronto Downtown (#001)
> - Language preference: English (en-CA)
>
> Does that all look right?
>
> (Pulled via Get Party By Member Num Org and Get Address.)
