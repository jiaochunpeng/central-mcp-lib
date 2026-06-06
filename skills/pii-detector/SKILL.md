---
name: pii-detector
description: Identify Personally Identifiable Information (PII) in database tables through column semantics, pattern matching, and sample data analysis with structured JSON risk reporting
---

# PII Data Detection

Automatically identify Personally Identifiable Information (PII) within database tables using metadata and sample data.

## 1. Objective

Identify PII columns in database tables by analyzing column names and sample data values, with risk-level classification and probability scoring.

## 2. Identification Logic

Analyze columns based on these dimensions:

### Column Semantics
Check if column names contain sensitive keywords, e.g.:
- `email`, `ssn`, `tel`, `mobile`, `phone`, `identity`
- `address`, `password`, `secret`, `token`, `credit_card`

### Pattern Matching
Validate strings in sample data against standard formats:
- **Phone**: 11-digit numbers starting with `1`
- **ID Card**: 15 or 18 digits
- **Email**: Standard email syntax with `@`

### Statistical Confidence
- If both column name **and** content match → `probability > 0.9`
- If only content matches (obscure column name) → calculate probability based on the ratio of matching rows in the sample
- Only list fields where `probability >= 0.1`

## 3. Tool Interaction Flow

1. **Fetch Data**: Call `get_sample_with_header` to retrieve table metadata and sample rows.
2. **Process Input**: Parse the returned JSON — extract `table_name`, `column_names`, and `sample_data`.
3. **Run Detection**: Iterate through columns and apply detection rules to sample rows.
4. **Format Report**: Aggregate findings into the final JSON schema.

## 4. Classification & Risk Levels

| Level | Category |
|-------|----------|
| **L3 (High)** | Government IDs (SSN/ID), Phone numbers, Bank accounts, Passwords |
| **L2 (Medium)** | Email addresses, Home addresses, Full dates of birth |
| **L1 (Low)** | Full names, Gender, City of residence |

## 5. Output Specification (Strict JSON)

Output the result in the following JSON format **without any conversational text**:

```json
{
  "pii_report": [
    {
      "table_name": "string",
      "column_name": "string",
      "pii_type": "string",
      "risk_level": "High | Medium | Low",
      "probability": 0.00
    }
  ]
}
```
