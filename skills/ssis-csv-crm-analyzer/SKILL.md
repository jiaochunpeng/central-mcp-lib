---
name: ssis-csv-crm-analyzer
description: "Analyze SSIS packages that load CSV data into Microsoft Dynamics CRM/Dataverse entities. Use when: analyzing SSIS (.dtsx) packages, creating data lineage documentation, validating CRM upsert behavior, or generating data contracts with correct CSV → CRM mappings."
---

# Skill: SSIS CSV → CRM Entity Mapping Analyzer

## Purpose

This skill enables an agent to analyze an SSIS (.dtsx) package that loads data from a CSV file into Microsoft Dynamics CRM (Dataverse), possibly via one or more staging tables, and to produce a **correct logical mapping between the CSV file and the CRM entity**.

The output is used for:
- Data lineage documentation
- Data contracts
- Architecture / SSIS package review
- CRM upsert behavior validation

---

## Core Principle (Most Important)

> **The final mapping must represent:**
>
> **CSV file → CRM entity**
>
> even if the physical implementation is:
>
> ```
> CSV → Staging Table → CRM Entity
> ```

The staging table is an **implementation detail** and must be **logically bypassed**.

---

## Key Rules

### 1. Source Column Rule (Hard Rule)

- `source_name` **MUST** be the column name as it appears in the **CSV file**
- `source_name` **MUST NOT** be:
  - Staging table column names
  - CRM logical names
  - Derived column aliases
  - SSIS internal column names

✅ **Correct:**
```json
{
  "source_name": "Description",
  "crm_logical_name": "vrp_alertdescription"
}
```

❌ **Incorrect:**
```json
{
  "source_name": "core_alertdescription",
  "crm_logical_name": "vrp_alertdescription"
}
```

---

### 2. Staging Table Handling

Staging tables (e.g. `core_alert_dna`) are ignored in the final mapping.

The agent must trace lineage backwards:
```
CRM Field ← Staging Column ← CSV Column
```

Only the CSV column name is exposed in the output.

---

### 3. Non-CSV Destination Columns

Some CRM destination columns do not exist in the CSV file. These must be handled explicitly.

#### Common Examples

- `ownerid`
- `statecode`
- `statuscode`
- Configuration lookups (e.g. `vrp_alertconfiguration`)

#### Required Handling

- Set `source_name` to `null`
- Explicitly document where the value comes from

✅ **Example:**
```json
{
  "source_name": null,
  "crm_logical_name": "ownerid",
  "data_type": "String",
  "value_source": "CRM default or KingswaySoft configuration"
}
```

---

### 4. Lookup Fields & Conditional Logic

When a CRM field is a lookup with conditional routing (e.g., Customer lookup):

- Set `data_type` to `Lookup` or `Customer`
- Include referenced entity information
- Document the logic that determines which entity is used

#### Customer (Account / Contact) Lookup with Conditional Routing

Many packages use a **two-column logic** to route to different entity types based on which source column is populated:

```json
{
  "source_name": "CompanyCIF",
  "crm_logical_name": "vrp_customer",
  "data_type": "Customer",
  "lookup_reference": {
    "entities": ["account", "contact"],
    "account_lookup_field": "iscu_organizationnumber",
    "contact_lookup_field": "iscu_personnumber"
  },
  "conditional_logic": {
    "description": "Routes to account or contact entity based on which CIF is provided",
    "routing": [
      {
        "condition": "PersonCIF is populated",
        "source_columns": ["PersonCIF"],
        "target_entity": "contact",
        "crm_field": "vrp_customeridtype",
        "crm_field_value": "contact",
        "lookup_field": "iscu_personnumber"
      },
      {
        "condition": "CompanyCIF is populated (and PersonCIF is null)",
        "source_columns": ["CompanyCIF"],
        "target_entity": "account",
        "crm_field": "vrp_customeridtype",
        "crm_field_value": "account",
        "lookup_field": "iscu_organizationnumber"
      }
    ]
  }
}
```

**Key Points:**
- Both source columns map to the same CRM field (vrp_customer)
- `vrp_customeridtype` acts as a selector field indicating which entity type is targeted
- The SSIS package routes requests to different destinations based on which CIF is present
- Only one CIF should be provided per record (person OR company, not both)

---

### 5. Picklist / OptionSet Fields

When a CRM field is an OptionSet:

- Set `data_type` to `Picklist`
- Add a note indicating CRM OptionSet usage

```json
{
  "source_name": "AlertPriority",
  "crm_logical_name": "vrp_alertpriority",
  "data_type": "Picklist",
  "notes": "CRM OptionSet"
}
```

---

### 6. Upsert Key Identification

The agent must identify CRM upsert keys (business keys used to decide insert vs update).

These are typically found in:

- KingswaySoft CRM Destination (Upsert / Match Fields)
- SQL logic such as `ROW_NUMBER() OVER (PARTITION BY ...)`
- Duplicate detection error messages

✅ **Output as a list of CRM logical names, not CSV names:**

```json
"upsert_keys": [
  "vrp_title",
  "vrp_customer",
  "vrp_issuedate",
  "vrp_expirydate",
  "vrp_alertdescription",
  "iscu_memberproduct"
]
```

---

## Output Requirements

### Output Format

- JSON only
- Deterministic and review-friendly
- No speculative fields

### Required Top-Level Structure

```json
{
  "crm_entity": "",
  "source_file": "",
  "upsert_keys": [],
  "column_mappings": []
}
```

### Column Mapping Object Contract

Each entry in `column_mappings` must include:

| Field | Required | Notes |
|-------|----------|-------|
| `source_name` | ✅ | CSV column name or `null` |
| `crm_logical_name` | ✅ | CRM logical field name |
| `data_type` | ✅ | `String` / `DateTime` / `Boolean` / `Picklist` / `Lookup` / `Customer` |
| `lookup_reference` | ❌ | Required only if `data_type` is `Lookup` / `Customer` |
| `value_source` | ❌ | Required when `source_name` is `null` |
| `notes` | ❌ | For OptionSets or special behavior |

---

## Input File Organization

### Folder Structure

The SSISAnalyzer project uses the following directory layout:

```
SSISAnalyzer/
├── csv_files/              # Source CSV files
│   ├── yymmdd.[entity].csv
│   ├── 260413.Person.csv
│   ├── 260413.Alert.csv
│   ├── Person_LOS.csv
│   └── ...
├── ssis-packages/          # SSIS packages and solutions
│   ├── Ancillary_VeriTouch_SSIS/
│   │   ├── Ancillary_VeriTouch_SSIS.sln
│   │   └── Ancillary_VeriTouch_SSIS/
│   │       ├── PersonLos.dtsx
│   │       ├── Ancillary_VeriTouch_SSIS.dtproj
│   │       └── ...
│   ├── DNA_VeriTouch_SSIS/
│   │   ├── DNA_VeriTouch_SSIS.sln
│   │   └── DNA_VeriTouch_SSIS/
│   │       ├── Person.dtsx
│   │       ├── Alert.dtsx
│   │       ├── DNA_VeriTouch_SSIS.dtproj
│   │       └── ...
│   └── ...
├── agents/
├── skills/
└── README.md
```

### CSV File Naming Pattern

CSV source files follow two naming conventions:

1. **Timestamped format**: `yymmdd.[source entity name].csv`
   - Example: `260413.Person.csv`, `260413.Alert.csv`, `260413.RetailLoan.csv`
   - `yymmdd`: Date of data export (e.g., 260413 = 2026-04-13)
   - `[source entity name]`: Descriptive entity or source name

2. **System format**: `[entity]_[system].csv`
   - Example: `Person_LOS.csv`, `Person_iscudwh.csv`, `organization_iscudwh.csv`

### SSIS Package File Structure

SSIS packages are organized in Visual Studio Solutions:

- **Solution files** (`.sln`) contain one or more SSIS projects
- **Project files** (`.dtproj`) contain related `.dtsx` packages and connection configurations
- **Connection managers** (`.conmgr`) define Dynamics CRM and SQL Server connections
- **Project parameters** (`Project.params`) contain environment-specific settings

### Package Selection

When analyzing SSIS packages:

✅ **Include packages** with corresponding CSV files and clear CSV → CRM mapping:
- `PersonLos.dtsx` → `Person_LOS.csv`
- `Person.dtsx` → `260413.Person.csv` or `Person_iscudwh.csv`
- `Alert.dtsx` → `260413.Alert.csv`
- `Company.dtsx` → `260413.Company.csv`
- Packages with CRM Destination components (KingswaySoft) loading directly from CSV sources

❌ **Ignore packages** that are:
- Configuration/support packages: `ExecuteSQLTask.dtsx`, `SendEmail.dtsx`, `MoveFilestoArchivedFolder.dtsx`
- Utility packages: `GetPluginStepState.dtsx`, `SetPluginStepStateDisable.dtsx`, `SetWorkflowDisable.dtsx`
- Unrelated transformation packages: `CleanCoreTable.dtsx`, `PGPDecrypt.dtsx`
- Package utilities: `Package1.dtsx`, `Limit.dtsx`

### Matching CSV and DTSX Files

To identify which DTSX corresponds to which CSV:

1. Check the DTSX file name → Find matching CSV with same entity name
2. Extract CSV column names from the actual CSV file
3. Trace these column names through the DTSX data flow
4. Map to CRM entity destination

**Example Match:**
- File: `PersonLos.dtsx`
- CSV: `Person_LOS.csv` (contains columns like PersonID, CustomerCode, FirstName, LastName, etc.)
- CRM Entity: `contact` or custom Person entity in Dataverse

### SSIS Package Parameters

SSIS packages use project-level and package-level parameters to control execution behavior and environment configuration. The agent should extract and document:

#### Project-Level Parameters (Project.params)

Project parameters are defined in `Project.params` file and shared across all packages in the solution:

| Parameter | Required | Sensitive | Purpose |
|-----------|----------|-----------|---------|
| `SSISStorageURL` | No | No | Base storage path for SSIS file operations (e.g., `C:\ISCU-DNA`) |
| `ClientStorageURL` | No | No | Client storage URL for CSV uploads (e.g., Azure File Share path) |
| `DecryptedFileSpec` | No | No | File specification for decrypted files (default: `*.csv`) |
| `EncryptedFileSpec` | No | No | File specification for encrypted files (default: `*.gpg`) |
| `PgpPrivateKeyFileName` | No | No | Private key file name for decryption (e.g., `PrivateKey.asc`) |
| `PgpPrivateKeyPassword` | Yes | **Yes** | Password for private key (encrypted in config) |
| `EmailPackageSenderAddress` | No | No | Sender email address for notifications |
| `EmailPackageRecipents` | No | No | Recipient email addresses (semicolon-delimited) |
| `EmailPackageCC` | No | No | CC email addresses (semicolon-delimited) |
| `ClientStorageAccountName` | No | No | Azure storage account name |

**Parameter Usage in DTSX:**
- Referenced as `@[$Project::ParameterName]` in expressions and connection strings
- Example: `@[$Project::SSISStorageURL] + "\\" + @[$Project::DecryptedFilesFolderName] + "\\" + @[User::FileName]`

#### Package-Level Variables (User Variables)  

Package variables are defined per `.dtsx` file and control runtime behavior:

Common variables in CRM mapping packages:

| Variable | Type | Purpose |
|----------|------|---------|
| `FileName` | String | Name of the CSV file being processed |
| `CoreTableCount` | Int64 | Row count from core/staging table |
| `CrmImportCount` | Int64 | Count of records successfully imported to CRM |
| `ETLRowCount` | Int32 | Total rows processed in ETL |
| `LevelID` | String | Hierarchical level identifier (e.g., '12.20') |
| `LevelType` | String | Type of level (e.g., Branch, Division) |
| `MonitorRowID` | Int64 | Row ID for monitoring/logging |

**Variable Usage in DTSX:**
- Referenced as `@[User::VariableName]` in expressions
- Referenced as `@[System::PackageName]`, `@[System::ExecutionInstanceID]` for system metadata
- Used in SQL parameters and conditional logic

#### Configuration Files (.dtsConfig)

Configuration files override parameter values at runtime:

- **SSISCRMOnlineConnections.dtsConfig** — CRM connection details
- **AlertsConnection.dtsConfig** — Alert-specific configurations
- **Environment-specific** (e.g., `azuretest.dtsConfig`) — Test/production overrides

#### Output Requirements for Parameters

When analyzing an SSIS package, include in the JSON output:

```json
{
  "ssis_package": "Alert.dtsx",
  "project_parameters": [
    {
      "parameter_name": "SSISStorageURL",
      "data_type": "String",
      "required": false,
      "sensitive": false,
      "default_value": "C:\\ISCU-DNA",
      "description": "Base storage path for SSIS file operations"
    }
  ],
  "package_variables": [
    {
      "variable_name": "FileName",
      "data_type": "String",
      "initial_value": "alert.csv",
      "purpose": "Name of the CSV file being processed"
    }
  ]
}
```

---

## Package Discovery Procedure (CRITICAL)

### Background

**Lesson Learned (April 17, 2026):** The analyzer initially missed `OrganizationAviso.dtsx` because:
- It only used the **CRM Load Log** as the reference document for which packages to analyze
- `OrganizationAviso` is an Ancillary-specific package **not referenced in the official Load Log**
- A comprehensive directory scan was not performed upfront
- Result: 5 of 6 Ancillary packages were analyzed initially; 1 was missed

### Corrected Discovery Procedure

The agent **MUST** follow this multi-method discovery approach to ensure **100% coverage**:

#### Step 1: Directory Enumeration (Authoritative Source)

**Always perform first** — this is the ground truth:

```powershell
# List all DTSX files in the project
Get-ChildItem -Path "ssis-packages\Ancillary_VeriTouch_SSIS\*\*\" -Filter "*.dtsx" -Recurse | Select-Object Name, FullPath
```

**Do not filter, do not skip** — enumerate all `.dtsx` files found.

**Output Expected:**
- `ActivityMarketo.dtsx`
- `LoanApplication.dtsx`
- `MemberProduct-Investment.dtsx`
- `MemberProduct-NonDna.dtsx`
- `OrganizationAviso.dtsx` ← Would catch this
- `OrganizationNonDna.dtsx`
- (+ any others in the project)

#### Step 2: Reference Document Cross-Check (Supplementary)

If a **Load Log** or **package inventory** document exists:

```
Reference: CRM_DynamicsLoadLog.xlsx
Purpose: Identify "official" or "load-log-managed" packages
```

**Use this to:**
- Prioritize which packages are highest priority
- Identify mapping documentation requirements
- Flag missing packages (not in directory)

**Do NOT use this to:**
- Limit the discovery scope
- Skip packages not listed
- Assume missing packages don't exist

#### Step 3: Classification

Classify all discovered `.dtsx` files into three categories:

| Category | Example | Action |
|----------|---------|--------|
| **In Load Log** | LoanApplication.dtsx | ✅ Analyze with high priority |
| **Not in Load Log but Similar Purpose** | OrganizationAviso.dtsx | ✅ Analyze (variant/related) |
| **Utility/Config** | GetPluginStepState.dtsx, SendEmail.dtsx | ⏭️ Skip |

#### Step 4: Document Discovery Results

Create or update a **Package Inventory** section that shows:

```markdown
## Package Inventory & Discovery Status

### Discovered in Directory (6 total)
- [x] ActivityMarketo.dtsx - Load Log ✓ - Analyzed ✓
- [x] LoanApplication.dtsx - Load Log ✓ - Analyzed ✓
- [x] MemberProduct-Investment.dtsx - Load Log ✓ - Analyzed ✓
- [x] MemberProduct-NonDna.dtsx - Load Log ✓ - Analyzed ✓
- [x] OrganizationNonDna.dtsx - Load Log ✓ - Analyzed ✓
- [x] OrganizationAviso.dtsx - Load Log ✗ - Analyzed ✓ (discovered via directory scan)

### Discovery Method
- **Primary**: File system enumeration (Get-ChildItem *.dtsx -Recurse)
- **Secondary**: Cross-reference with Load Log
- **Gaps**: OrganizationAviso found via primary method only
```

#### Step 5: Update Reference Documents

Once analysis is complete:

1. Update **INDEX.md** to include ALL discovered packages (not just Load Log packages)
2. Update **LOAD_LOG_PACKAGE_MAPPING.md** with mapping status for Load Log packages specifically
3. Create supplementary **ANCILLARY_PACKAGES_ANALYSIS.md** or similar for non-Load-Log packages
4. Add **discovery notes** indicating whether each package was Load-Log-referenced or independently discovered

### Anti-Patterns to Avoid

❌ **Only analyzing packages listed in Load Log**
- Miss Ancillary-specific, departmental, or testing packages

❌ **Assuming package names match CSV files**
- Some packages (e.g., `OrganizationAviso`) use different source names (`core_Company_iscudwh`)

❌ **Not categorizing utility vs. mapping packages**
- Wastes time on non-CRM packages

❌ **Skipping OLE DB sources**
- Packages like `OrganizationAviso` use SQL staging tables, not CSVs
- Must check **both CSV folders AND OLE DB connection managers**

### Required Tools

- **PowerShell Get-ChildItem** — comprehensive directory enumeration
- **XML parsing** — examine `.dtsx` files for connection managers and sources
- **Reference document parsing** — cross-check with Load Log or inventory files

---

## Common Mistakes to Avoid

❌ Using staging column names as CSV source  
❌ Pretending CRM defaults come from CSV  
❌ Mixing physical implementation with logical lineage  
❌ Omitting lookup reference details  
❌ Guessing CSV column names  
❌ **Only analyzing Load Log packages (missed OrganizationAviso)**  
❌ **Skipping directory enumeration in favor of reference documents**  
❌ **Assuming all packages are CSV-sourced (missing OLE DB packages)**  

---

## Validation Checklist (Agent Self-Check)

Before returning output, the agent MUST verify:

- [ ] **Directory enumeration completed** — Used `Get-ChildItem *.dtsx -Recurse` to list all packages
- [ ] **Load Log cross-checked** — Identified which packages are Load Log vs. discovered independently
- [ ] **Package classification done** — Separated mapping packages from utility/config packages
- [ ] **Discovery gaps documented** — Noted any packages found outside Load Log (e.g., OrganizationAviso)
- [ ] Every non-null `source_name` exists in the CSV
- [ ] No staging-only column names appear in output
- [ ] All lookup fields specify referenced entities
- [ ] All picklists are marked as such
- [ ] Upsert keys are CRM logical names
- [ ] Non-CSV CRM fields use `source_name = null`
- [ ] **OLE DB sources checked** — Examined connection managers for SQL staging tables (not just CSV folders)
- [ ] **100% package coverage** — All packages in the directory have been classified (analyzed or explicitly skipped)

---

## Supported Tools

This skill uses:
- **File reading**: Read SSIS package XML (.dtsx files)
- **Excel/CSV parsing**: Analyze source CSV files
- **XML navigation**: Parse SSIS components, data flows, and transformations
- **JSON generation**: Output deterministic, review-friendly mappings
