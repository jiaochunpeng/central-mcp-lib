---
name: data-masking
description: A comprehensive skill for identifying and masking sensitive data in database tables, ensuring compliance with privacy regulations while maintaining data utility for testing and analysis.
---

# Data Masking Skill

## Overview
This skill automates the detection and protection of sensitive information within database tables. It ensures compliance with data protection regulations (like GDPR or CCPA) by transforming production data into safe, non-sensitive formats.

## Phase 1: Identification (PII Detection)
If specific tables are provided, the process begins by invoking the `pii-detector` skill. This tool scans schemas and data samples to flag columns containing:
- Full Names
- Phone Numbers
- Email Addresses
- Physical Addresses
- Government IDs (SSN, Passport, etc.)
- Financial Information (Credit Cards, Bank Accounts)

## Phase 2: Protection Strategy Selection
Once sensitive columns are identified, you must choose a transformation strategy. There are two primary methods:

### Option A: Static Masking (Obfuscation)
This method replaces parts of the data with a static character (e.g., `*`). It is best for simple privacy where the original format isn't strictly required for testing logic.
**Common Rules:**
- **Full Masking:** Replace the entire string (e.g., `12345` -> `*****`).
- **Partial Masking:** Keep the first/last few characters (e.g., `13812345678` -> `138****5678`).
- **Pattern-based:** Masking only the username in an email (e.g., `user@example.com` -> `****@example.com`).

### Option B: Pseudonymization (Synthetic Data)
This method replaces real data with "fake" but realistic data. The output maintains the look and feel of production data, which is essential for high-fidelity testing and performance benchmarking.
- **Name:** Replaced with a randomly generated name from a library.
- **Phone:** Replaced with a valid-format random number.
- **Address:** Replaced with a valid-format random address.
*Note: Using synthetic data may slightly impact processing performance compared to simple masking due to the complexity of the generation algorithms.*

## Phase 3: Execution & Storage
Processed data is never overwritten in the source table. Instead, it is written to a new destination:
- **Naming Convention:** `[original-name]_masking_[YYYYMMDD]`

## Workflow Steps
1. **Scope Assessment:** Identify target tables (or scan all tables if unspecified).
2. **Detection:** Run `pii-detector` to map sensitive fields.
3. **User Consultation:** Confirm the preferred method (Masking vs. Pseudonymization).
4. **Transformation:** Apply chosen logic.
5. **Logging:** Generate a summary of all changes.
