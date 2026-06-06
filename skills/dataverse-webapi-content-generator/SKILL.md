---
name: dataverse-webapi-content-generator
description: "Dataverse Web Bulk API – UpsertMultiple Request Builder. Use when generating an HTTP request body for Dataverse Web API UpsertMultiple from a mapping JSON + source data, including @odata.type / @odata.id composite-key bindings and alternate-key lookup @odata.bind references."
---

# Dataverse Web Bulk API – UpsertMultiple Request Builder

## Skill Overview

This skill describes how to design an Azure Function that accepts:

**Input**: A JSON configuration file defining:
- Target Dataverse table
- Field mappings
- Alternate (upsert) keys
- Lookup bindings

**Output**: A valid HTTP request payload for the Dataverse Web API UpsertMultiple action

The generated payload can be sent directly to:
```
POST /api/data/v9.2/<entityset>/Microsoft.Dynamics.CRM.UpsertMultiple
```

This enables high‑performance bulk upserts into Dataverse using alternate keys, without resolving GUIDs first.

---

## 1. Background: Dataverse Web Bulk Upsert

Dataverse provides bulk operation actions in the Web API:

- `CreateMultiple`
- `UpdateMultiple`
- `UpsertMultiple`

**UpsertMultiple** allows create or update behavior based on:

1. Primary key, or
2. Alternate keys defined on the table

These actions are far more efficient than $batch for large data volumes and are the recommended approach for bulk integration scenarios.

---

## 2. Target HTTP Endpoint

The Azure Function will not send the request, only build the request body.

The caller will send:

```
POST https://<org>.api.crm.dynamics.com/api/data/v9.2/<entityset>/Microsoft.Dynamics.CRM.UpsertMultiple
Content-Type: application/json
Authorization: Bearer <token>
```

Where:
- `<entityset>` = plural logical table name
- API version **v9.2 or later** supports bulk actions

---

## 3. Input JSON Contract (Mapping File)

### 3.1 Example Input JSON (Alert.dtsx)

```json
{
  "entity": {
    "logicalName": "vrp_alert",
    "entitySetName": "vrp_alerts"
  },
  "upsertKeys": [
    "vrp_alertdescription",
    "vrp_customer",
    "vrp_expirydate",
    "vrp_issuedate",
    "vrp_title"
  ],
  "mappings": {
    "ActionTaken": "vrp_actiontaken",
    "AlertPriority": "vrp_alertpriority",
    "AlertType": "vrp_alerttype",
    "Description": "vrp_alertdescription",
    "ExpiryDate": "vrp_expirydate",
    "IssueDate": "vrp_issuedate",
    "IsPopupAlert": "vrp_ispopupalert",
    "Subject": "vrp_title",
    "SuitableForDirectChannels": "vrp_suitablefordirectchannels"
  },
  "lookups": {
    "contact": {
      "sourceField": "PersonCIF",
      "targetField": "vrp_customer",
      "targetEntitySet": "contacts",
      "alternateKey": "iscu_personnumber"
    },
    "account": {
      "sourceField": "CompanyCIF",
      "targetField": "vrp_customer",
      "targetEntitySet": "accounts",
      "alternateKey": "iscu_organizationnumber"
    },
    "memberproduct": {
      "sourceField": "MemberProduct",
      "targetField": "iscu_memberproduct",
      "targetEntitySet": "msfsi_financialproducts",
      "alternateKey": "msfsi_number"
    }
  },
  "sourceData": [
    {
      "ActionTaken": 1,
      "AlertPriority": 2,
      "AlertType": 1,
      "Description": "Account expiration alert",
      "ExpiryDate": "2026-12-31",
      "IssueDate": "2026-04-16",
      "IsPopupAlert": true,
      "Subject": "Membership Expiring",
      "PersonCIF": "PERS-001",
      "CompanyCIF": null,
      "SuitableForDirectChannels": true,
      "MemberProduct": "PROD-CASA-001"
    },
    {
      "ActionTaken": 2,
      "AlertPriority": 1,
      "AlertType": 2,
      "Description": "Loan adjustment required",
      "ExpiryDate": "2026-06-30",
      "IssueDate": "2026-04-15",
      "IsPopupAlert": false,
      "Subject": "Loan Review Due",
      "PersonCIF": null,
      "CompanyCIF": "COMP-002",
      "SuitableForDirectChannels": false,
      "MemberProduct": "PROD-LOAN-001"
    }
  ]
}
```

### 3.2 Input Schema Explanation

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `entity.logicalName` | string | Yes | Dataverse table logical name (e.g., "new_order") |
| `entity.entitySetName` | string | Yes | Plural entity set name for API (e.g., "new_orders") |
| `upsertKeys` | array | Yes | Array of field names that form the alternate key |
| `mappings` | object | Yes | Mapping of source field → target Dataverse field names |
| `lookups` | object | No | Lookup definitions for foreign key bindings |
| `sourceData` | array | Yes | Array of record objects to upsert |

---

## 4. Output Contract (HTTP Content Body)

### 4.1 Required Structure

UpsertMultiple expects an object with an `Items` array.

Each item:
- Represents one row
- Must include `@odata.type`
- Must include `@odata.id` when using alternate keys

### 4.2 Example Output JSON (what the function produces - Alert.dtsx)

```json
{
  "Items": [
    {
      "@odata.type": "Microsoft.Dynamics.CRM.vrp_alert",
      "@odata.id": "vrp_alerts(vrp_alertdescription='Account expiration alert',vrp_customer='PERS-001',vrp_expirydate='2026-12-31',vrp_issuedate='2026-04-16',vrp_title='Membership Expiring')",
      "vrp_actiontaken": 1,
      "vrp_alertpriority": 2,
      "vrp_alerttype": 1,
      "vrp_alertdescription": "Account expiration alert",
      "vrp_expirydate": "2026-12-31",
      "vrp_issuedate": "2026-04-16",
      "vrp_ispopupalert": true,
      "vrp_title": "Membership Expiring",
      "vrp_customer@odata.bind": "/contacts(iscu_personnumber='PERS-001')",
      "vrp_suitablefordirectchannels": true,
      "iscu_memberproduct@odata.bind": "/msfsi_financialproducts(msfsi_number='PROD-CASA-001')"
    },
    {
      "@odata.type": "Microsoft.Dynamics.CRM.vrp_alert",
      "@odata.id": "vrp_alerts(vrp_alertdescription='Loan adjustment required',vrp_customer='COMP-002',vrp_expirydate='2026-06-30',vrp_issuedate='2026-04-15',vrp_title='Loan Review Due')",
      "vrp_actiontaken": 2,
      "vrp_alertpriority": 1,
      "vrp_alerttype": 2,
      "vrp_alertdescription": "Loan adjustment required",
      "vrp_expirydate": "2026-06-30",
      "vrp_issuedate": "2026-04-15",
      "vrp_ispopupalert": false,
      "vrp_title": "Loan Review Due",
      "vrp_customer@odata.bind": "/accounts(iscu_organizationnumber='COMP-002')",
      "vrp_suitablefordirectchannels": false,
      "iscu_memberproduct@odata.bind": "/msfsi_financialproducts(msfsi_number='PROD-LOAN-001')"
    }
  ]
}
```

This payload is directly valid for UpsertMultiple.

---

## 5. Mapping Rules (Core Logic)

### 5.1 @odata.type

**Format**:
```
Microsoft.Dynamics.CRM.<logicalTableName>
```

**Example**:
```json
"@odata.type": "Microsoft.Dynamics.CRM.new_order"
```

Required by Dataverse Web API bulk actions.

### 5.2 @odata.id (Upsert Key Binding)

To upsert via alternate key:

```
"@odata.id": "<entityset>(<key>='<value>')"
```

**Example**:
```json
"@odata.id": "new_orders(new_ordercode='ORD-001')"
```

**Rules**:
- Key must exist as an alternate key in Dataverse
- Multiple key fields are comma‑separated
  ```json
  "@odata.id": "new_orders(new_ordercode='ORD-001',new_year=2024)"
  ```

### 5.3 Regular Field Mapping

From mapping definition:
```json
"orderName": "new_name"
```

Output:
```json
"new_name": "Order 001"
```

The source field value is mapped directly to the target field name.

### 5.4 Lookup Mapping Using Alternate Keys (Critical Feature)

Lookups in Bulk API support alternate keys (no GUID resolution required):

```json
"new_customerid@odata.bind": "/new_customers(new_customercode='CUST-1001')"
```

**Rules**:
- Use entity set name (plural)
- Use alternate key, not GUID
- Syntax: `/entityset(key='value')`
- Syntax exactly matches Web API rules

---

## 6. Azure Function Responsibilities

### The Azure Function MUST:

✅ Validate input JSON schema
✅ Validate required properties:
  - `entity`
  - `upsertKeys`
  - `mappings`
  - `sourceData`

✅ For each source row:
  - Create one Item
  - Build `@odata.id` from upsert key values
  - Apply field mappings
  - Apply lookup bindings

✅ Return only the payload body (Items array wrapped in object)

### The function MUST NOT:

❌ Call Dataverse
❌ Resolve GUIDs
❌ Validate alternate key existence
❌ Perform partial transformation

---

## 7. Constraints & Limits

| Constraint | Value |
|-----------|-------|
| **Max items per request** | 1,000 |
| **Supported tables** | Tables supporting UpsertMultiple |
| **Transaction behavior** | Partial success allowed |
| **API version** | Web API v9.2+ |

---

## 8. Error Handling Strategy (Recommended)

The function should:

1. **Fail fast on invalid mapping**
   - Reject if required fields missing in input schema
   - Reject if upsert keys cannot be resolved

2. **Return descriptive validation errors**
   - Include field name and validation rule that failed
   - Provide line number for sourceData errors

3. **Not attempt recovery**
   - Do not skip invalid records
   - Do not attempt to continue after schema errors

**Note**: Dataverse will return per‑record errors in the response body if some items fail during execution.

---

## 9. Code Pattern (Python)

### Implementation Example

```python
import json
from typing import Dict, List, Any

class UpsertMultiplePayloadBuilder:
    """
    Builds UpsertMultiple payload for Dataverse Web API
    
    Example usage with Alert.dtsx:
        builder = UpsertMultiplePayloadBuilder()
        payload = builder.build(input_mapping)
        print(json.dumps(payload, indent=2))
    """
    
    def build(self, mapping_config: Dict[str, Any]) -> Dict[str, List[Dict]]:
        """
        Build UpsertMultiple payload from mapping configuration
        
        Args:
            mapping_config: JSON config with entity, upsertKeys, mappings, lookups, sourceData
            
        Returns:
            dict: {"Items": [...]}
        """
        # 1. Validate input schema
        self._validate_input_schema(mapping_config)
        
        # 2. Build Items array
        items = []
        
        for row in mapping_config['sourceData']:
            item = {}
            
            # 3. Add @odata.type
            logical_name = mapping_config['entity']['logicalName']
            item['@odata.type'] = f"Microsoft.Dynamics.CRM.{logical_name}"
            
            # 4. Build @odata.id from upsert keys
            entity_set = mapping_config['entity']['entitySetName']
            upsert_keys = mapping_config['upsertKeys']
            item['@odata.id'] = self._build_odata_id(entity_set, upsert_keys, row)
            
            # 5. Apply field mappings
            for source_field, target_field in mapping_config['mappings'].items():
                if source_field in row:
                    item[target_field] = row[source_field]
            
            # 6. Apply lookup bindings
            if 'lookups' in mapping_config:
                for lookup_key, lookup_def in mapping_config['lookups'].items():
                    source_field = lookup_def['sourceField']
                    if source_field in row and row[source_field]:
                        target_field = lookup_def['targetField']
                        target_entity_set = lookup_def['targetEntitySet']
                        alternate_key = lookup_def['alternateKey']
                        lookup_value = row[source_field]
                        
                        binding_value = f"/{target_entity_set}({alternate_key}='{lookup_value}')"
                        item[f"{target_field}@odata.bind"] = binding_value
            
            items.append(item)
        
        # 7. Return wrapped in Items object
        return {"Items": items}
    
    def _build_odata_id(self, entity_set: str, upsert_keys: List[str], row: Dict) -> str:
        """
        Build @odata.id value from upsert key fields
        
        Example: vrp_alerts(vrp_title='Alert Title',vrp_customer='CUST-001')
        """
        key_pairs = []
        for key_field in upsert_keys:
            if key_field not in row:
                raise ValueError(f"Upsert key '{key_field}' not found in row data")
            value = row[key_field]
            # Escape single quotes in string values
            if isinstance(value, str):
                value = value.replace("'", "''")
            key_pairs.append(f"{key_field}='{value}'")
        
        return f"{entity_set}({','.join(key_pairs)})"
    
    def _validate_input_schema(self, config: Dict[str, Any]) -> None:
        """
        Validate required fields in input configuration
        
        Raises:
            KeyError: If required field is missing
            ValueError: If field value is invalid
        """
        required_fields = ['entity', 'upsertKeys', 'mappings', 'sourceData']
        
        for field in required_fields:
            if field not in config:
                raise KeyError(f"Missing required field: {field}")
        
        # Validate entity structure
        if 'logicalName' not in config['entity']:
            raise KeyError("entity.logicalName is required")
        if 'entitySetName' not in config['entity']:
            raise KeyError("entity.entitySetName is required")
        
        # Validate upsert keys not empty
        if not config['upsertKeys']:
            raise ValueError("upsertKeys cannot be empty")
        
        # Validate source data is a list
        if not isinstance(config['sourceData'], list):
            raise TypeError("sourceData must be a list")
        
        if not config['sourceData']:
            raise ValueError("sourceData cannot be empty")
        
        # Validate item count
        if len(config['sourceData']) > 1000:
            raise ValueError(f"sourceData exceeds 1000 item limit: {len(config['sourceData'])}")


# Usage Example with Alert.dtsx
if __name__ == "__main__":
    # Load alert mapping configuration
    with open('alert_mapping.json', 'r') as f:
        alert_config = json.load(f)
    
    # Build payload
    builder = UpsertMultiplePayloadBuilder()
    try:
        payload = builder.build(alert_config)
        print(json.dumps(payload, indent=2))
        
        # The payload is now ready to be sent to Dataverse Web API:
        # POST https://<org>.api.crm.dynamics.com/api/data/v9.2/vrp_alerts/Microsoft.Dynamics.CRM.UpsertMultiple
        
    except (KeyError, ValueError, TypeError) as e:
        print(f"Validation Error: {e}")
        exit(1)
```

---

## 10. Why This Skill Matters

This pattern:

✅ **Avoids GUID pre‑lookups** - Use alternate keys directly
✅ **Scales to thousands of records** - 1000+ per request
✅ **Aligns with Microsoft's recommended bulk integration model**
✅ **Works where Logic Apps / Power Automate connectors cannot**
✅ **Reduces network roundtrips** - One payload for entire batch
✅ **Enables controlled partial success** - Dataverse reports per-record status

---

## 11. Common Use Cases

### Use Case 1: CRM Data Import from CSV/Database
- Source: Customer master data
- Target: Dataverse account table
- Key: Account number (alternate key)
- Benefit: Upsert based on external ID, not GUID

### Use Case 2: Integration Hub to Dataverse
- Source: ERP system order export
- Target: Dataverse order entity
- Keys: Order code + year
- Lookups: Customer (via customer code), Product (via SKU)
- Benefit: Atomic bulk operation, no intermediate resolution

### Use Case 3: Data Migration / Consolidation
- Source: Multiple legacy systems
- Target: Unified Dataverse environment
- Keys: External identifier mapping
- Benefit: Parallel processing of large volumes

---

## 12. References

- [Microsoft Learn – Create, Update, and Upsert Multiple Web API Sample](https://learn.microsoft.com)
- [PowerApps Samples – BulkOperations (UpsertMultiple)](https://github.com)
- [Dynamics 365 Web API Bulk Upsert Overview](https://elrincondg.blogspot.com)
- [Dataverse Bulk Operation Messages](https://dynamics-c.net)
- [GitHub: CRM-Samples](https://github.com)

---

## SKILL.md Metadata

**Skill Name**: `dataverse_webapi_content_generator`  
**Category**: Dataverse Integration  
**Language**: Python (also supports C#, PowerShell, Node.js)  
**Implementation Sample**: Alert.dtsx (vrp_alert entity)  
**Difficulty**: Intermediate  
**Tags**: `dataverse`, `bulk-api`, `upsert`, `web-api`, `integration`, `python`  
**Last Updated**: April 16, 2026

---

## Quick Reference: UpsertMultiple Checklist

- [ ] Input JSON validates against schema
- [ ] All upsert keys present in source data
- [ ] @odata.type formatted correctly
- [ ] @odata.id uses alternate key syntax
- [ ] Field mappings include all required target fields
- [ ] Lookup bindings use correct entitySet names
- [ ] Lookup bindings use alternate key (not GUID)
- [ ] Payload Items count ≤ 1,000
- [ ] No Dataverse API calls in function
- [ ] Error messages are descriptive
