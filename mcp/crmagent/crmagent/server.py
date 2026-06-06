import os
import re
import sys
import time
import json
import uuid
import base64
import configparser
import requests
from typing import List, Dict, Any, Optional, Tuple
from msal import ConfidentialClientApplication, PublicClientApplication, SerializableTokenCache
from faker import Faker
from mcp.server.fastmcp import FastMCP

# Central PII library — all live masking routes through the pii lib.
from pii import mask_record as _pii_mask_record
from pii import redact_records as _pii_redact_records
from pii.modes import MaskMode as PiiMaskMode

mcp = FastMCP("CRM-Agent")

# Dataverse system / audit columns that are never PII. Passed to the pii masker
# as skip_fields so timestamps, codes, and GUID/lookup values are preserved
# verbatim (a createdon must not be mistaken for DATE_TIME PII — the CX pipeline
# buckets on it). Matched case-insensitively; the `_*_value` lookup pattern is
# handled separately below.
_CRM_SYSTEM_FIELDS = {
    "createdon", "modifiedon", "overriddencreatedon", "createdby", "createdbyname",
    "modifiedby", "modifiedbyname", "createdonbehalfby", "modifiedonbehalfby",
    "ownerid", "owneridname", "owneridtype", "owningbusinessunit", "owninguser",
    "owningteam", "statecode", "statuscode", "versionnumber", "importsequencenumber",
    "timezoneruleversionnumber", "utcconversiontimezonecode", "exchangerate",
    "transactioncurrencyid", "processid", "stageid", "traversedpath",
    "objecttypecode", "directioncode", "@odata.etag", "created",
    # activity/annotation/contact primary keys + common lookups (GUIDs, not PII)
    "activityid", "annotationid", "contactid", "accountid", "_objectid_value",
    "_ownerid_value", "_regardingobjectid_value", "objectid", "annotation_id",
    "from_user_id", "content_type", "is_control_message",
}


def _mask_crm_records(records: List[Dict[str, Any]], mask_pii: bool) -> List[Dict[str, Any]]:
    """Mask PII in CRM tool output unless the caller explicitly opted into raw.

    Determination is delegated to the central pii lib (redact_records auto-classifies
    columns and span-redacts free text). System/audit columns are preserved.
    Fail-closed: if masking raises, return an error marker rather than raw PII.
    """
    if not mask_pii or not records:
        return records
    try:
        return _pii_redact_records(records, skip_fields=_CRM_SYSTEM_FIELDS)
    except Exception as e:  # never fall back to raw PII on error
        sys.stderr.write(f"[crmagent] PII masking failed, withholding raw data: {e}\n")
        return [{"_pii_masking_error": f"{type(e).__name__}: {e}",
                 "_note": "Raw data withheld because PII masking failed. "
                          "Re-run with mask_pii=False (requires approval) to bypass."}]

# Hardcoded credentials removed during central-lib migration (2026-05-25).
# Configure via crm-profiles.ini ($CRM_PROFILES_FILE) or env vars CRM_TENANT_ID,
# CRM_CLIENT_ID, CRM_CLIENT_SECRET, CRM_URL. See SERVER.md.

# ── Profile System ──────────────────────────────────────────────────────────

# Profiles live alongside the MCP server itself (one machine-wide file shared
# across every project that uses this central lib). Storing them here — rather
# than per-project — keeps secrets out of project trees and out of any
# project's git history. Override with CRM_PROFILES_FILE if you need a
# different location (e.g., a network share or a per-user secrets dir).
_LIB_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DEFAULT_PROFILES = os.path.join(_LIB_ROOT, "crm-profiles.ini")
PROFILES_FILE = os.path.abspath(os.environ.get("CRM_PROFILES_FILE", _DEFAULT_PROFILES))
ACTIVE_PROFILE_ENV = "CRM_ACTIVE_PROFILE"


def _load_profiles() -> configparser.ConfigParser:
    config = configparser.ConfigParser()
    if os.path.exists(PROFILES_FILE):
        config.read(PROFILES_FILE)
    return config


def _save_profiles(config: configparser.ConfigParser):
    with open(PROFILES_FILE, "w") as f:
        config.write(f)


# Keychain service for client secrets. crmagent is a HEADLESS server, so the OS keychain
# (DPAPI on Windows — auto-releases to the logged-in user, no prompt) is the right store;
# do NOT gesture-gate it (the server would hang at startup with no foreground dialog).
_KEYCHAIN_SERVICE = "crmagent"


def _resolve_client_secret(profile_name: str, ini_value: str) -> str:
    """Resolve a profile's client secret: the ini value if present (backward compatible),
    otherwise the OS keychain entry (service 'crmagent', username = profile name). Returns
    "" if neither is set, so auth fails with a clear message rather than silently."""
    if ini_value:
        return ini_value
    try:
        import keyring

        v = keyring.get_password(_KEYCHAIN_SERVICE, profile_name)
        if v:
            return v
    except Exception:
        pass
    return ""


def _get_active_connection() -> "CrmConnection":
    """Return a CrmConnection for the active profile, falling back to hardcoded defaults."""
    active = os.environ.get(ACTIVE_PROFILE_ENV)
    if active:
        config = _load_profiles()
        if active in config:
            p = config[active]
            return CrmConnection(
                tenant_id=p.get("tenant_id", ""),
                client_id=p.get("client_id", ""),
                client_secret=_resolve_client_secret(active, p.get("client_secret", "")),
                crm_url=p.get("crm_url", ""),
                auth_type=p.get("auth_type", "client_credentials"),
            )
    return CrmConnection.from_hardcoded()

SYSTEMUSER_LOGIN_FIELDS = {"internalemailaddress", "domainname"}
DEFAULT_ALLOWLIST = ["account", "contact", "lead", "systemuser", "role", "team", "businessunit", "queue"]
DEFAULT_BLOCKLIST = []


def get_access_token() -> str:
    conn = _get_active_connection()
    return conn._get_token()


def crm_request(method: str, path: str, data: Optional[Dict] = None) -> Any:
    conn = _get_active_connection()
    return conn.request(method, path, data=data)


class AuthError(Exception):
    pass


class CrmConnection:
    def __init__(self, tenant_id: str, client_id: str, client_secret: str, crm_url: str,
                 auth_type: str = "client_credentials"):
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.crm_url = crm_url.rstrip("/")
        self.auth_type = auth_type
        self._token: Optional[str] = None
        self._token_cache: Optional[SerializableTokenCache] = None

    @classmethod
    def from_env(cls, prefix: str = "CRM") -> "CrmConnection":
        url_env = "CRM_URL" if prefix in ("", "CRM") else f"{prefix}_CRM_URL"
        tenant = os.environ.get(f"{prefix}_TENANT_ID")
        client = os.environ.get(f"{prefix}_CLIENT_ID")
        secret = os.environ.get(f"{prefix}_CLIENT_SECRET")
        url = os.environ.get(url_env)
        if all([tenant, client, secret, url]):
            return cls(tenant, client, secret, url)
        missing = [f"{prefix}_TENANT_ID", f"{prefix}_CLIENT_ID", f"{prefix}_CLIENT_SECRET", url_env]
        missing = [k for k in missing if not os.environ.get(k)]
        raise ValueError(f"Missing env vars: {missing}")

    @classmethod
    def from_hardcoded(cls) -> "CrmConnection":
        raise AuthError(
            "No active CRM profile and no CRM_* environment variables set. "
            "Either set CRM_ACTIVE_PROFILE to a name in your crm-profiles.ini, "
            "or set CRM_TENANT_ID, CRM_CLIENT_ID, CRM_CLIENT_SECRET, and CRM_URL."
        )

    @classmethod
    def from_env_or_hardcoded(cls) -> "CrmConnection":
        try:
            return cls.from_env()
        except ValueError:
            return cls.from_hardcoded()

    def _get_token(self) -> str:
        if self._token:
            return self._token
        authority = f"https://login.microsoftonline.com/{self.tenant_id}"
        if self.auth_type == "user":
            cache_path = os.path.join(os.path.dirname(PROFILES_FILE), ".crm_token_cache.bin")
            self._token_cache = SerializableTokenCache()
            if os.path.exists(cache_path):
                self._token_cache.deserialize(open(cache_path, "r").read())
            app = PublicClientApplication(
                self.client_id, authority=authority, token_cache=self._token_cache,
            )
            accounts = app.get_accounts()
            result = None
            if accounts:
                result = app.acquire_token_silent(
                    scopes=[f"{self.crm_url}/.default"], account=accounts[0],
                )
            if not result or "access_token" not in result:
                flow = app.initiate_device_flow(scopes=[f"{self.crm_url}/.default"])
                if "user_code" not in flow:
                    raise AuthError(f"Device flow failed: {flow.get('error_description')}")
                import sys as _sys
                print(f"\nTo sign in, open a browser and visit:", flush=True)
                print(f"  {flow['verification_uri']}", flush=True)
                print(f"Enter the code: {flow['user_code']}", flush=True)
                print(f"Sign in as: jjiao@beemcreditunion.ca\n", flush=True)
                _sys.stdout.flush()
                result = app.acquire_token_by_device_flow(flow)
            if self._token_cache.has_state_changed:
                with open(cache_path, "w") as f:
                    f.write(self._token_cache.serialize())
            if "access_token" in result:
                self._token = result["access_token"]
                return self._token
            raise AuthError(f"User auth failed: {result.get('error_description')}")
        # client_credentials (default)
        app = ConfidentialClientApplication(
            self.client_id, client_credential=self.client_secret, authority=authority
        )
        result = app.acquire_token_for_client(scopes=[f"{self.crm_url}/.default"])
        if "access_token" in result:
            self._token = result["access_token"]
            return self._token
        raise AuthError(f"Token acquisition failed: {result.get('error_description')}")

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._get_token()}",
            "OData-MaxVersion": "4.0",
            "OData-Version": "4.0",
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
        }

    def request(self, method: str, path: str, data: Optional[Dict] = None,
                headers: Optional[Dict] = None) -> Any:
        url = f"{self.crm_url}/api/data/v9.2/{path}"
        h = headers or self._headers()
        resp = requests.request(method, url, headers=h, json=data)
        resp.raise_for_status()
        return resp.json() if resp.text else None

    def get_metadata(self, entity_name: str) -> Dict[str, Any]:
        path = (
            f"EntityDefinitions(LogicalName='{entity_name}')"
            f"?$expand=Attributes($select=LogicalName,AttributeType),"
            f"ManyToOneRelationships($select=ReferencingAttribute,ReferencedEntity)"
        )
        data = self.request("GET", path)
        return _resolve_fk_relationships(data)

    def get_entity_set_name(self, entity_logical_name: str) -> str:
        path = f"EntityDefinitions(LogicalName='{entity_logical_name}')?$select=EntitySetName"
        data = self.request("GET", path)
        return data.get("EntitySetName", entity_logical_name + "s")

    def get_schema_name(self, entity_logical_name: str) -> str:
        path = f"EntityDefinitions(LogicalName='{entity_logical_name}')?$select=SchemaName"
        data = self.request("GET", path)
        return data.get("SchemaName", entity_logical_name)

    def get_primary_key(self, entity_logical_name: str) -> str:
        metadata = self.get_metadata(entity_logical_name)
        for attr in metadata.get("Attributes", []):
            if attr.get("AttributeType") == "PrimaryId":
                return attr["LogicalName"]
        return entity_logical_name + "id"

    def query_all(self, entity_set: str, select: Optional[str] = None,
                  filter: Optional[str] = None) -> List[Dict[str, Any]]:
        records = []
        top = 5000
        skip = 0
        while True:
            params = [f"$top={top}", f"$skip={skip}"]
            if select:
                params.append(f"$select={select}")
            if filter:
                params.append(f"$filter={filter}")
            path = f"{entity_set}?" + "&".join(params)
            result = self.request("GET", path)
            batch = result.get("value", [])
            records.extend(batch)
            if len(batch) < top:
                break
            skip += top
        return records

    def _multiple(self, action: str, entity_set: str, schema_name: str,
                  targets: List[Dict[str, Any]]) -> Any:
        """Shared body for the *Multiple bulk actions (Create/Update/Upsert)."""
        path = f"{entity_set}/Microsoft.Dynamics.CRM.{action}"
        payload = []
        for t in targets:
            rec = dict(t)
            rec["@odata.type"] = f"Microsoft.Dynamics.CRM.{schema_name}"
            payload.append(rec)
        return self.request("POST", path, data={"Targets": payload})

    def create_multiple(self, entity_set: str, schema_name: str,
                        targets: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._multiple("CreateMultiple", entity_set, schema_name, targets)

    def update_multiple(self, entity_set: str, schema_name: str,
                        targets: List[Dict[str, Any]]) -> Any:
        # Each target must carry its primary-key value to identify the row.
        return self._multiple("UpdateMultiple", entity_set, schema_name, targets)

    def upsert_multiple(self, entity_set: str, schema_name: str,
                        targets: List[Dict[str, Any]]) -> Any:
        # Each target identifies its row by primary key (PK field in the body) or
        # by alternate key (an "@odata.id" relative-URL annotation). Returns 204
        # (no UpsertMultipleResponse body). Duplicate keys in one payload error out.
        return self._multiple("UpsertMultiple", entity_set, schema_name, targets)

    def supports_multiple(self, entity_logical_name: str, message: str) -> bool:
        """True if the table supports a given *Multiple message (CreateMultiple/UpdateMultiple).

        Checks sdkmessagefilters. UpsertMultiple is available wherever both
        CreateMultiple and UpdateMultiple are, so test those two for upsert.
        """
        path = (
            "sdkmessagefilters?$select=sdkmessagefilterid&$top=1"
            f"&$filter=sdkmessageid/name eq '{message}' "
            f"and primaryobjecttypecode eq '{entity_logical_name}'"
        )
        data = self.request("GET", path)
        return bool(data.get("value"))

    def submit_bulk_delete(self, entity_logical_name: str) -> Dict[str, Any]:
        query = {
            "QuerySet": [{
                "@odata.type": "#Microsoft.Dynamics.CRM.QueryExpression",
                "EntityName": entity_logical_name,
                "ColumnSet": {"AllColumns": False, "Columns": []},
                "Criteria": {"FilterOperator": 0, "Conditions": []},
                "Distinct": False,
                "IsQuickFindFilter": False,
                "PageInfo": {"ReturnTotalRecordCountOnly": False, "Count": 0, "PageNumber": 0},
            }],
            "JobName": f"Truncate {entity_logical_name} via copy agent",
            "SendEmailNotification": False,
            "RunNow": True,
        }
        return self.request("POST", "BulkDelete", data=query)

    def poll_bulk_delete(self, job_id: str, timeout_sec: int = 300) -> Dict[str, Any]:
        start = time.time()
        while True:
            result = self.request("GET", f"asyncoperations({job_id})")
            status = result.get("statuscode")
            if status == 30:
                return result
            if status in (31, 32):
                raise Exception(f"BulkDelete job failed: {result.get('message')}")
            if time.time() - start > timeout_sec:
                raise TimeoutError("BulkDelete job timed out")
            time.sleep(10)

    @staticmethod
    def _parse_batch_response(response_text: str) -> List[Dict[str, Any]]:
        results = []
        boundary = None
        for line in response_text.splitlines():
            if line.startswith("--batchresponse_"):
                boundary = line[2:]
                break
        if not boundary:
            return results
        parts = response_text.split("--" + boundary)
        for part in parts:
            if "changesetresponse" not in part:
                continue
            cr_parts = part.split("--changesetresponse_")
            for cr_part in cr_parts[1:]:
                status_line = None
                body_lines = []
                in_body = False
                for line in cr_part.splitlines():
                    if line.startswith("HTTP/1.1"):
                        status_line = line
                        in_body = True
                        continue
                    if line.startswith("--"):
                        break
                    if in_body and line.strip():
                        body_lines.append(line)
                if status_line:
                    status_code = int(status_line.split(" ")[1])
                    body_text = "".join(body_lines) if body_lines else "{}"
                    try:
                        body = json.loads(body_text)
                    except json.JSONDecodeError:
                        body = {"raw": body_text}
                    results.append({"status_code": status_code, "body": body})
        return results

    def batch_update(self, entity_set: str,
                     updates: List[Tuple[str, Dict[str, Any]]]) -> List[Dict[str, Any]]:
        if not updates:
            return []
        token = self._get_token()
        batch_guid = str(uuid.uuid4())
        changeset_guid = str(uuid.uuid4())
        lines = [
            f"--batch_{batch_guid}",
            f"Content-Type: multipart/mixed; boundary=changeset_{changeset_guid}",
            "",
        ]
        for idx, (record_id, update_data) in enumerate(updates):
            body = json.dumps(update_data, separators=(",", ":"))
            lines.extend([
                f"--changeset_{changeset_guid}",
                "Content-Type: application/http",
                "Content-Transfer-Encoding: binary",
                f"Content-ID: {idx + 1}",
                "",
                f"PATCH {entity_set}({record_id}) HTTP/1.1",
                "Content-Type: application/json",
                "",
                body,
                "",
            ])
        lines.extend([f"--changeset_{changeset_guid}--", f"--batch_{batch_guid}--"])
        body = "\r\n".join(lines)
        url = f"{self.crm_url}/api/data/v9.2/$batch"
        headers = {
            "Authorization": f"Bearer {token}",
            "OData-MaxVersion": "4.0",
            "OData-Version": "4.0",
            "Accept": "application/json",
            "Content-Type": f"multipart/mixed; boundary=batch_{batch_guid}",
        }
        resp = requests.post(url, headers=headers, data=body)
        resp.raise_for_status()
        return self._parse_batch_response(resp.text)

    def batch_write(self, ops: List[Tuple], chunk_size: int = 1000) -> List[Dict[str, Any]]:
        """Send write operations through an atomic $batch change set.

        Each op is a tuple ``(http_method, relative_path, body, extra_headers)``
        where ``body`` is a dict (or None) and ``extra_headers`` is an optional
        dict of per-item headers (e.g. ``{"If-Match": "*"}``). All ops in a chunk
        run as a single transaction (all-or-nothing). Chunks of >1000 ops are
        split across multiple $batch requests (the Dataverse per-batch limit).
        Returns the parsed per-operation results across all chunks.
        """
        if not ops:
            return []
        token = self._get_token()
        all_results: List[Dict[str, Any]] = []
        for start in range(0, len(ops), chunk_size):
            chunk = ops[start:start + chunk_size]
            batch_guid = str(uuid.uuid4())
            changeset_guid = str(uuid.uuid4())
            lines = [
                f"--batch_{batch_guid}",
                f"Content-Type: multipart/mixed; boundary=changeset_{changeset_guid}",
                "",
            ]
            for idx, op in enumerate(chunk):
                http_method, rel_path, op_body = op[0], op[1], op[2]
                extra_headers = op[3] if len(op) > 3 else None
                lines.extend([
                    f"--changeset_{changeset_guid}",
                    "Content-Type: application/http",
                    "Content-Transfer-Encoding: binary",
                    f"Content-ID: {idx + 1}",
                    "",
                    f"{http_method} {rel_path} HTTP/1.1",
                    "Content-Type: application/json",
                ])
                if extra_headers:
                    for hk, hv in extra_headers.items():
                        lines.append(f"{hk}: {hv}")
                lines.append("")
                lines.append(json.dumps(op_body, separators=(",", ":")) if op_body is not None else "")
                lines.append("")
            lines.extend([f"--changeset_{changeset_guid}--", f"--batch_{batch_guid}--"])
            body = "\r\n".join(lines)
            url = f"{self.crm_url}/api/data/v9.2/$batch"
            headers = {
                "Authorization": f"Bearer {token}",
                "OData-MaxVersion": "4.0",
                "OData-Version": "4.0",
                "Accept": "application/json",
                "Content-Type": f"multipart/mixed; boundary=batch_{batch_guid}",
            }
            resp = requests.post(url, headers=headers, data=body)
            resp.raise_for_status()
            all_results.extend(self._parse_batch_response(resp.text))
        return all_results


class EntityDependencyResolver:
    ALWAYS_BLOCKED = {"annotation", "principalobjectaccess", "queueitem"}

    def __init__(self, entities_metadata: Dict[str, Dict],
                 allowlist: Optional[List[str]] = None,
                 blocklist: Optional[List[str]] = None):
        self._metadata = entities_metadata
        self._allowlist = set(allowlist or [])
        self._blocklist = set(blocklist or [])
        self.forward_order: List[str] = []
        self.reverse_order: List[str] = []
        self._resolve()

    def _is_included(self, name: str) -> bool:
        if name in self.ALWAYS_BLOCKED:
            return False
        if name in self._blocklist:
            return False
        if self._allowlist and name not in self._allowlist:
            return False
        return True

    def _resolve(self):
        included = [n for n in self._metadata if self._is_included(n)]
        deps = {n: [] for n in included}
        for name in included:
            meta = self._metadata.get(name, {})
            for rel in meta.get("ManyToOneRelationships", []):
                parent = rel.get("ReferencedEntity")
                if parent in included:
                    deps[name].append(parent)
        visited = set()
        result = []

        def _dfs(node, path):
            if node in visited:
                return
            if node in path:
                return
            path.add(node)
            for parent in deps.get(node, []):
                _dfs(parent, path)
            path.remove(node)
            visited.add(node)
            result.append(node)

        for name in included:
            if name not in visited:
                _dfs(name, set())
        self.forward_order = result
        self.reverse_order = list(reversed(result))


class AnchorMapper:
    def __init__(self, source: CrmConnection, target: CrmConnection,
                 config: Dict[str, Dict]):
        self._guid_map: Dict[str, str] = {}
        self._anchor_entities: set = set()
        for entity_name, cfg in config.items():
            self._anchor_entities.add(entity_name)
            src_records = source.query_all(
                source.get_entity_set_name(entity_name),
                select=cfg["pk"],
                filter=cfg.get("source_filter"),
            )
            tgt_records = target.query_all(
                target.get_entity_set_name(entity_name),
                select=cfg["pk"],
                filter=cfg.get("target_filter"),
            )
            pk = cfg["pk"]
            src_lookup = {r[pk]: r for r in src_records}
            tgt_lookup = {r[pk]: r for r in tgt_records}
            for src_guid in src_lookup:
                if src_guid in tgt_lookup:
                    self._guid_map[src_guid] = src_guid
                else:
                    src_name = src_lookup[src_guid].get("name", "")
                    if len(tgt_records) == 1:
                        self._guid_map[src_guid] = tgt_records[0][pk]
                    else:
                        raise ValueError(
                            f"Cannot map {entity_name} GUID {src_guid} "
                            f"('{src_name}') — found {len(tgt_records)} target candidates"
                        )

    def lookup(self, source_guid: str) -> Optional[str]:
        return self._guid_map.get(source_guid)

    def is_anchor_entity(self, entity_name: str) -> bool:
        return entity_name in self._anchor_entities

    def remap(self, record: Dict[str, Any], entity_metadata: Dict[str, Any]):
        fk_map = entity_metadata.get("resolved_fks", {})
        for fk_field, referenced_entities in fk_map.items():
            if any(e in self._anchor_entities for e in referenced_entities):
                src_val = record.get(fk_field)
                if src_val and src_val in self._guid_map:
                    record[fk_field] = self._guid_map[src_val]


class CopyOrchestrator:
    def __init__(self, source: CrmConnection, target: CrmConnection,
                 resolver: EntityDependencyResolver, mapper: AnchorMapper,
                 pii_fields_for_entity: Optional[Dict[str, List[str]]] = None,
                 pii_mode: str = "star"):
        self.source = source
        self.target = target
        self.resolver = resolver
        self.mapper = mapper
        self.pii_fields_for_entity = pii_fields_for_entity
        self.pii_mode = pii_mode

    def truncate_target(self):
        for entity_name in self.resolver.reverse_order:
            if self.mapper.is_anchor_entity(entity_name):
                print(f"  Skipping truncation for anchor: {entity_name}")
                continue
            print(f"  Truncating: {entity_name}")
            try:
                result = self.target.submit_bulk_delete(entity_name)
                job_id = result.get("BulkDeleteId")
                if job_id:
                    self.target.poll_bulk_delete(job_id)
                    print(f"    Done.")
            except Exception as e:
                print(f"    Truncation failed (continuing): {e}")

    def copy_entity(self, entity_name: str):
        if self.mapper.is_anchor_entity(entity_name):
            print(f"  Skipping copy for anchor: {entity_name}")
            return
        entity_set = self.source.get_entity_set_name(entity_name)
        schema = self.source.get_schema_name(entity_name)
        pk = self.source.get_primary_key(entity_name)
        metadata = self.source.get_metadata(entity_name)
        records = self.source.query_all(entity_set)
        if not records:
            print(f"  No records to copy for: {entity_name}")
            return
        batch_size = 1000
        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            prepared = []
            mask_fields = None
            if self.pii_fields_for_entity:
                entity_fields = self.pii_fields_for_entity.get(entity_name, [])
                mode = PiiMaskMode(self.pii_mode)
                mask_fields = [
                    (field, mode)
                    for field in entity_fields
                    if not (entity_name == "systemuser" and field in SYSTEMUSER_LOGIN_FIELDS)
                ]
            for record in batch:
                rec = dict(record)
                if mask_fields:
                    rec = _pii_mask_record(rec, mask_fields)
                self.mapper.remap(rec, metadata)
                prepared.append(rec)
            try:
                self.target.create_multiple(entity_set, schema, prepared)
                print(f"    Copied {len(prepared)} records")
            except Exception as e:
                print(f"    Batch failed, falling back to individual: {e}")
                for rec in prepared:
                    try:
                        single_pk = rec.get(pk)
                        if single_pk:
                            self.target.request("POST", entity_set, data=rec)
                    except Exception as e2:
                        print(f"      Failed record {rec.get(pk, '?')}: {e2}")

    def run(self):
        print("Starting CRM copy...")
        for entity_name in self.resolver.forward_order:
            print(f"Copying: {entity_name}")
            self.copy_entity(entity_name)
        print("Copy complete.")

    def reassign_roles(self):
        print("Reassigning role-to-user associations...")
        try:
            entity_set = self.source.get_entity_set_name("systemuser")
            users = self.source.query_all(entity_set, select="systemuserid")
            for user in users:
                src_user_id = user["systemuserid"]
                roles_path = f"systemusers({src_user_id})/systemuserroles_association"
                assigned = self.source.request("GET", roles_path)
                role_ids = [r["roleid"] for r in assigned.get("value", []) if "roleid" in r]
                if not role_ids:
                    continue
                target_user_id = self.mapper.lookup(src_user_id) or src_user_id
                for role_id in role_ids:
                    mapped_role = self.mapper.lookup(role_id) or role_id
                    target_path = f"systemusers({target_user_id})/systemuserroles_association/$ref"
                    body = {
                        "@odata.id": f"{self.target.crm_url}/api/data/v9.2/roles({mapped_role})"
                    }
                    try:
                        self.target.request("POST", target_path, data=body)
                    except Exception as e:
                        print(f"    Failed role assign user={src_user_id} role={role_id}: {e}")
            print("  Role reassignment done.")
        except Exception as e:
            print(f"  Role reassignment failed: {e}")


def load_pii_file(path: str) -> Optional[str]:
    try:
        with open(path, "r") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _parse_pii_fields(content: str) -> Dict[str, List[str]]:
    """Parse pii-fields.md content into {entity: [field, ...]}.

    Mirrors the parsing in the legacy PiiMasker: lines of the form
    ``- entity:field`` (preserving order, de-duplicated per entity).
    """
    result: Dict[str, List[str]] = {}
    for line in content.strip().splitlines():
        stripped = line.strip()
        if stripped.startswith("- ") and ":" in stripped:
            parts = stripped[2:].split(":", 1)
            if len(parts) == 2 and parts[0] and parts[1]:
                entity = parts[0].strip()
                field = parts[1].strip()
                fields = result.setdefault(entity, [])
                if field not in fields:
                    fields.append(field)
    return result


def _build_orchestrator(
    mask_pii: bool = False,
    mask_mode: str = "star",
    pii_file: Optional[str] = "data/pii-fields.md",
    allowlist: Optional[List[str]] = None,
    blocklist: Optional[List[str]] = None,
) -> CopyOrchestrator:
    source = CrmConnection.from_env("SOURCE")
    target = CrmConnection.from_env("TARGET")
    raw_entities = source.request(
        "GET",
        "EntityDefinitions?$select=LogicalName,IsCustomEntity,SchemaName,EntitySetName",
    )
    all_entities = {}
    for ent in raw_entities.get("value", []):
        name = ent["LogicalName"]
        all_entities[name] = source.get_metadata(name)
    resolver = EntityDependencyResolver(
        all_entities,
        allowlist=allowlist or DEFAULT_ALLOWLIST,
        blocklist=blocklist or DEFAULT_BLOCKLIST,
    )
    anchor_config = {
        "organization": {"pk": "organizationid", "source_filter": None, "target_filter": None},
        "businessunit": {
            "pk": "businessunitid",
            "source_filter": "parentbusinessunitid eq null",
            "target_filter": "parentbusinessunitid eq null",
        },
    }
    mapper = AnchorMapper(source, target, anchor_config)
    pii_fields_for_entity = None
    if mask_pii:
        content = load_pii_file(pii_file) if pii_file else None
        if content:
            pii_fields_for_entity = _parse_pii_fields(content)
        else:
            raise FileNotFoundError(
                f"PII file not found at {pii_file}. Invoke the PII detection skill to generate it first."
            )
    return CopyOrchestrator(
        source, target, resolver, mapper,
        pii_fields_for_entity=pii_fields_for_entity,
        pii_mode=mask_mode or "star",
    )


def _resolve_fk_relationships(data: Dict[str, Any]) -> Dict[str, Any]:
    fk_map = {}
    for rel in data.get("ManyToOneRelationships", []):
        attr = rel.get("ReferencingAttribute")
        target = rel.get("ReferencedEntity")
        if attr and target:
            fk_map.setdefault(attr, []).append(target)
    data["resolved_fks"] = fk_map
    return data


# =============================================================================
# MCP Tools — Profile Management
# =============================================================================


@mcp.tool()
def list_crm_profiles() -> List[Dict[str, str]]:
    """
    List all saved CRM connection profiles.

    Returns:
        List[Dict[str, str]]: Each profile with profile_name and crm_url.
    """
    config = _load_profiles()
    return [
        {
            "profile_name": s,
            "crm_url": config[s].get("crm_url", ""),
            "auth_type": config[s].get("auth_type", "client_credentials"),
        }
        for s in config.sections()
    ]


@mcp.tool()
def register_crm_profile(profile_name: str, tenant_id: str, client_id: str,
                         client_secret: str = "", crm_url: str = "",
                         auth_type: str = "client_credentials") -> str:
    """
    Register a new CRM connection profile.

    Args:
        profile_name (str): A friendly name for this profile (e.g., "UAT", "Production").
        tenant_id (str): Azure AD tenant ID.
        client_id (str): App registration client ID.
        client_secret (str): App registration client secret (required for 'client_credentials' auth, omit for 'user' auth).
        crm_url (str): Dynamics 365 CRM org URL (e.g., 'https://org.crm3.dynamics.com').
        auth_type (str): 'client_credentials' (default, app-only) or 'user' (delegated, interactive login).

    Returns:
        str: Success or error message.
    """
    config = _load_profiles()
    config[profile_name] = {
        "tenant_id": tenant_id,
        "client_id": client_id,
        "client_secret": client_secret,
        "crm_url": crm_url,
        "auth_type": auth_type,
    }
    _save_profiles(config)
    return f"Profile '{profile_name}' registered successfully."


@mcp.tool()
def remove_crm_profile(profile_name: str) -> str:
    """
    Remove a CRM connection profile by name.

    Args:
        profile_name (str): The profile name to remove.

    Returns:
        str: Success or error message.
    """
    config = _load_profiles()
    if profile_name not in config:
        return f"Profile '{profile_name}' not found."
    config.remove_section(profile_name)
    _save_profiles(config)
    return f"Profile '{profile_name}' removed."


@mcp.tool()
def connect_crm_profile(profile_name: str) -> str:
    """
    Connect to a CRM profile and set it as the active connection for this session.

    Tests the connection by acquiring an access token.

    Args:
        profile_name (str): The profile name to connect to (see list_crm_profiles()).

    Returns:
        str: '[OK] Connected to ...' on success, '[ERROR] ...' on failure.
    """
    config = _load_profiles()
    if profile_name not in config:
        return f"[ERROR] Profile '{profile_name}' not found. Use list_crm_profiles() to see available profiles."
    os.environ[ACTIVE_PROFILE_ENV] = profile_name
    try:
        conn = _get_active_connection()
        conn._get_token()
        auth = config[profile_name].get("auth_type", "client_credentials")
        return f"[OK] Connected to '{profile_name}' ({config[profile_name]['crm_url']}) [auth: {auth}]"
    except Exception as e:
        return f"[ERROR] Connection failed: {e}"


@mcp.tool()
def get_active_profile() -> Dict[str, str]:
    """
    Show the currently active CRM profile.

    Returns:
        Dict[str, str]: Active profile name and its CRM URL (or hardcoded fallback info).
    """
    active = os.environ.get(ACTIVE_PROFILE_ENV, "")
    if not active:
        return {"active_profile": "(none — using hardcoded defaults)", "crm_url": CRM_URL}
    config = _load_profiles()
    if active in config:
        return {
            "active_profile": active,
            "crm_url": config[active].get("crm_url", ""),
            "auth_type": config[active].get("auth_type", "client_credentials"),
        }
    return {"active_profile": active, "crm_url": "(profile not found in file)"}


# =============================================================================
# MCP Tools — Data Operations
# =============================================================================


@mcp.tool()
def list_entities(customized_entities: bool = True) -> List[Dict[str, str]]:
    """
    List all available entities (tables) in the CRM system.

    Returns:
        List[Dict[str, str]]: A list of dictionaries containing 'LogicalName',
                              'DisplayName', and 'Description'.
    """
    path = "EntityDefinitions?$select=LogicalName,DisplayName,Description"
    data = crm_request("GET", path)

    def _get_label(obj):
        if not obj:
            return "N/A"
        labels = obj.get("LocalizedLabels", [])
        return labels[0].get("Label", "N/A") if labels else "N/A"

    return [
        {
            "LogicalName": e["LogicalName"],
            "DisplayName": _get_label(e.get("DisplayName")),
            "Description": _get_label(e.get("Description")),
        }
        for e in data.get("value", [])
    ]


@mcp.tool()
def get_entity_metadata(entity_name: str) -> Dict[str, Any]:
    """
    Retrieve full metadata for a specific entity, including attributes/fields
    with rich property details (descriptions, types, constraints, flags).

    Also resolves FK names for all lookup-type attributes.

    Args:
        entity_name (str): The logical name of the entity (e.g., 'account', 'contact').

    Returns:
        Dict[str, Any]: Metadata details including Attributes, ManyToOneRelationships (FKs),
                        resolved_fks (attribute → referenced entity lookup map),
                        EntitySetName, ChangeTrackingEnabled, PrimaryNameAttribute,
                        PrimaryIdAttribute.
    """
    attr_select = (
        "LogicalName,SchemaName,DisplayName,Description,"
        "AttributeType,AttributeTypeName,RequiredLevel,"
        "IsPrimaryId,IsPrimaryName,IsCustomAttribute,"
        "IsValidForCreate,IsValidForUpdate,IsValidForRead,"
        "IsAuditEnabled,IsSecured,IsSearchable,IsFilterable,"
        "IsSortableEnabled,SourceType,DeprecatedVersion,"
        "AutoNumberFormat,LinkedAttributeId"
    )
    path = (
        f"EntityDefinitions(LogicalName='{entity_name}')"
        f"?$expand=Attributes($select={attr_select}),"
        f"ManyToOneRelationships($select=ReferencingAttribute,ReferencedEntity)"
    )
    data = crm_request("GET", path)
    # Also fetch entity-level metadata
    try:
        extra = crm_request(
            "GET",
            f"EntityDefinitions(LogicalName='{entity_name}')"
            f"?$select=EntitySetName,ChangeTrackingEnabled,PrimaryNameAttribute,PrimaryIdAttribute"
        )
        if extra:
            data["EntitySetName"] = extra.get("EntitySetName")
            data["ChangeTrackingEnabled"] = extra.get("ChangeTrackingEnabled")
            data["PrimaryNameAttribute"] = extra.get("PrimaryNameAttribute")
            data["PrimaryIdAttribute"] = extra.get("PrimaryIdAttribute")
    except Exception:
        pass
    return _resolve_fk_relationships(data)


@mcp.tool()
def get_entity_keys(entity_name: str) -> List[Dict[str, Any]]:
    """
    Retrieve the alternate keys defined on an entity.

    Calls EntityDefinitions(LogicalName='<entity>')/Keys on the Dataverse Web API.

    Args:
        entity_name (str): The logical name of the entity (e.g., 'account', 'contact').

    Returns:
        List[Dict[str, Any]]: One entry per alternate key, each containing
            LogicalName, SchemaName, DisplayName, KeyAttributes (list of attribute
            logical names that make up the key), EntityKeyIndexStatus, IsManaged,
            IsCustomizable, IntroducedVersion, and MetadataId.
            Empty list if the entity has no alternate keys.
    """
    select = (
        "LogicalName,SchemaName,DisplayName,KeyAttributes,"
        "EntityKeyIndexStatus,IsManaged,IsCustomizable,"
        "IntroducedVersion,MetadataId"
    )
    path = f"EntityDefinitions(LogicalName='{entity_name}')/Keys?$select={select}"
    data = crm_request("GET", path)
    return data.get("value", [])


def _find_key_by_schema(entity_name: str, schema_name: str) -> Optional[Dict[str, Any]]:
    """Return the alternate-key metadata whose SchemaName matches, or None."""
    select = "LogicalName,SchemaName,KeyAttributes,EntityKeyIndexStatus,MetadataId"
    path = f"EntityDefinitions(LogicalName='{entity_name}')/Keys?$select={select}"
    data = crm_request("GET", path)
    for k in (data or {}).get("value", []):
        if k.get("SchemaName") == schema_name:
            return k
    return None


def _poll_key_status(entity_name: str, schema_name: str,
                     timeout_sec: int = 180, interval_sec: int = 5) -> Dict[str, Any]:
    """Poll a key's EntityKeyIndexStatus until it reaches a terminal state.

    Terminal states: 'Active' (index built) or 'Failed' (e.g. duplicate values).
    Returns the last key metadata dict observed (with a '_timed_out' flag if the
    timeout elapsed while still Pending/InProgress).
    """
    start = time.time()
    last: Dict[str, Any] = {}
    while True:
        key = _find_key_by_schema(entity_name, schema_name)
        if key:
            last = key
            status = key.get("EntityKeyIndexStatus")
            if status in ("Active", "Failed"):
                return key
        if time.time() - start > timeout_sec:
            last["_timed_out"] = True
            return last
        time.sleep(interval_sec)


@mcp.tool()
def create_alternate_key(entity_name: str, key_attributes: List[str],
                         schema_name: str, display_name: Optional[str] = None,
                         wait: bool = True, timeout_sec: int = 180) -> Dict[str, Any]:
    """
    Create an alternate key on an entity via the Dataverse metadata Web API.

    POSTs an EntityKeyMetadata to EntityDefinitions(LogicalName='<entity>')/Keys.
    The key column(s) must be of type Decimal, Whole Number, Single line of text,
    Date Time, Lookup, or Option Set, must not have field-level security, and must
    not be logical/inherited. Creating the key starts an ASYNCHRONOUS index-build
    job; the key is unusable until EntityKeyIndexStatus reaches 'Active'.

    IMPORTANT: the index enforces UNIQUENESS. If the key column(s) contain any
    duplicate non-null values across existing rows, the build lands in 'Failed'.
    Check for duplicates before calling. A table allows at most ~5-10 alt keys.

    Args:
        entity_name (str): Logical name of the table (e.g., 'systemuser', 'contact').
        key_attributes (List[str]): Attribute logical name(s) forming the key
            (e.g., ['internalemailaddress']). Order matters for composite keys.
        schema_name (str): SchemaName for the new key, ideally publisher-prefixed
            (e.g., 'iscu_systemuser_internalemailaddress').
        display_name (str, optional): Friendly label. Defaults to schema_name.
        wait (bool): Poll until the index build reaches Active/Failed. Default True.
        timeout_sec (int): Max seconds to poll when wait=True. Default 180.

    Returns:
        Dict[str, Any]: {created: bool, schema_name, status, key_attributes,
                         logical_name, metadata_id, message}. When the build fails,
                         status='Failed' and message hints at the likely cause.
    """
    body = {
        "@odata.type": "Microsoft.Dynamics.CRM.EntityKeyMetadata",
        "KeyAttributes": list(key_attributes),
        "SchemaName": schema_name,
        "DisplayName": {
            "@odata.type": "Microsoft.Dynamics.CRM.Label",
            "LocalizedLabels": [{
                "@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel",
                "Label": display_name or schema_name,
                "LanguageCode": 1033,
            }],
        },
    }
    try:
        crm_request("POST", f"EntityDefinitions(LogicalName='{entity_name}')/Keys", data=body)
    except requests.HTTPError as e:
        resp = getattr(e, "response", None)
        detail = resp.text if resp is not None else str(e)
        return {"created": False, "schema_name": schema_name, "status": "PostFailed",
                "message": f"POST rejected: {detail}"}

    if not wait:
        key = _find_key_by_schema(entity_name, schema_name) or {}
        return {"created": True, "schema_name": schema_name,
                "status": key.get("EntityKeyIndexStatus", "Pending"),
                "key_attributes": key.get("KeyAttributes"),
                "logical_name": key.get("LogicalName"),
                "metadata_id": key.get("MetadataId"),
                "message": "Key created; index build is asynchronous (not awaited)."}

    key = _poll_key_status(entity_name, schema_name, timeout_sec=timeout_sec)
    status = key.get("EntityKeyIndexStatus", "Unknown")
    msg = f"Index status: {status}."
    if status == "Failed":
        msg += (" Most common cause: duplicate non-null values in the key column(s). "
                "De-duplicate, then call reactivate_alternate_key.")
    elif key.get("_timed_out"):
        msg = f"Still building after {timeout_sec}s (status={status}). Poll get_entity_keys later."
    return {"created": True, "schema_name": schema_name, "status": status,
            "key_attributes": key.get("KeyAttributes"),
            "logical_name": key.get("LogicalName"),
            "metadata_id": key.get("MetadataId"), "message": msg}


@mcp.tool()
def reactivate_alternate_key(entity_name: str, key_logical_name: str,
                             wait: bool = True, timeout_sec: int = 180) -> Dict[str, Any]:
    """
    Retry the index build for a Failed (or inactive) alternate key.

    Calls the unbound ReactivateEntityKey Web API action, which submits a new
    asynchronous index-creation job. Use after fixing whatever caused a prior
    build to Fail (typically duplicate values in the key column).

    Args:
        entity_name (str): Logical name of the table (e.g., 'systemuser').
        key_logical_name (str): The key's LogicalName (from get_entity_keys;
            usually the lowercased SchemaName).
        wait (bool): Poll until Active/Failed. Default True.
        timeout_sec (int): Max seconds to poll when wait=True. Default 180.

    Returns:
        Dict[str, Any]: {reactivated: bool, status, message}.
    """
    body = {"EntityLogicalName": entity_name, "EntityKeyLogicalName": key_logical_name}
    try:
        crm_request("POST", "ReactivateEntityKey", data=body)
    except requests.HTTPError as e:
        resp = getattr(e, "response", None)
        detail = resp.text if resp is not None else str(e)
        return {"reactivated": False, "status": "ActionFailed", "message": detail}

    if not wait:
        return {"reactivated": True, "status": "Pending",
                "message": "Reactivation submitted; index build is asynchronous (not awaited)."}

    select = "LogicalName,SchemaName,KeyAttributes,EntityKeyIndexStatus,MetadataId"
    start = time.time()
    last: Dict[str, Any] = {}
    while True:
        data = crm_request("GET", f"EntityDefinitions(LogicalName='{entity_name}')/Keys?$select={select}")
        for k in (data or {}).get("value", []):
            if k.get("LogicalName") == key_logical_name:
                last = k
                if k.get("EntityKeyIndexStatus") in ("Active", "Failed"):
                    return {"reactivated": True, "status": k["EntityKeyIndexStatus"],
                            "message": f"Index status: {k['EntityKeyIndexStatus']}."}
        if time.time() - start > timeout_sec:
            return {"reactivated": True, "status": last.get("EntityKeyIndexStatus", "Unknown"),
                    "message": f"Still building after {timeout_sec}s. Poll get_entity_keys later."}
        time.sleep(5)


@mcp.tool()
def delete_alternate_key(entity_name: str, metadata_id: str) -> str:
    """
    Delete an alternate key by its MetadataId (e.g., to remove a Failed key).

    DELETEs EntityDefinitions(LogicalName='<entity>')/Keys(<MetadataId>). If an
    index build is still in progress, the job is cancelled and the index dropped.

    Args:
        entity_name (str): Logical name of the table.
        metadata_id (str): The key's MetadataId (from get_entity_keys).

    Returns:
        str: Success or error message.
    """
    try:
        crm_request("DELETE", f"EntityDefinitions(LogicalName='{entity_name}')/Keys({metadata_id})")
        return f"Alternate key {metadata_id} on '{entity_name}' deleted."
    except requests.HTTPError as e:
        resp = getattr(e, "response", None)
        return f"[ERROR] {resp.text if resp is not None else e}"


@mcp.tool()
def query_records(entity_collection_name: str, select: Optional[str] = None,
                  filter: Optional[str] = None, top: int = 10,
                  mask_pii: bool = True) -> List[Dict[str, Any]]:
    """
    Execute a GET query against a CRM entity collection using OData syntax.

    Args:
        entity_collection_name (str): The plural logical name (e.g., 'accounts', 'contacts').
        select (str, optional): Comma-separated list of fields to return.
        filter (str, optional): OData filter string (e.g., "statecode eq 0").
        top (int): Maximum number of records to return. Defaults to 10.
        mask_pii (bool): When True (default), PII fields are masked server-side via the
            central pii lib before the data leaves this tool. Set False to return RAW PII —
            this requires explicit human approval (gated by a policy hook) and is audited.

    Returns:
        List[Dict[str, Any]]: List of record dictionaries (PII-masked unless mask_pii=False).
    """
    params = [f"$top={top}"]
    if select:
        params.append(f"$select={select}")
    if filter:
        params.append(f"$filter={filter}")
    path = f"{entity_collection_name}?" + "&".join(params)
    result = crm_request("GET", path)
    return _mask_crm_records(result.get("value", []), mask_pii)


@mcp.tool()
def create_record(entity_collection_name: str, record_data: Dict[str, Any]) -> str:
    """
    Create a new record in the CRM.

    Args:
        entity_collection_name (str): Plural name of the entity (e.g., 'accounts').
        record_data (Dict[str, Any]): Dictionary of field names and values.

    Returns:
        str: Success message or the ID of the created record.
    """
    conn = _get_active_connection()
    token = conn._get_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    result = conn.request("POST", entity_collection_name, data=record_data, headers=headers)
    # Find the ID field dynamically (ends in 'id' or 'Id')
    id_field = next((k for k in result if k.lower().endswith("id")), None)
    record_id = result[id_field] if id_field else "Created"
    return f"Successfully created record. ID: {record_id}"


@mcp.tool()
def update_record(entity_collection_name: str, record_id: str, update_data: Dict[str, Any]) -> str:
    """
    Update an existing record by ID.

    Args:
        entity_collection_name (str): Plural name of the entity.
        record_id (str): The GUID of the record to update.
        update_data (Dict[str, Any]): Fields to update.

    Returns:
        str: Status message.
    """
    path = f"{entity_collection_name}({record_id})"
    crm_request("PATCH", path, data=update_data)
    return f"Record {record_id} updated successfully."


def _fmt_key_value(v: Any) -> str:
    """Format a value for an OData key predicate (quote+escape strings)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


@mcp.tool()
def write_records(
    entity_name: str,
    records: List[Dict[str, Any]],
    operation: str = "create",
    method: str = "auto",
    key: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Create, update, or upsert one or many records, choosing how the write is sent.

    This is the unified write tool. It wraps the three tiers of Dataverse write APIs
    behind a single `method` selector so the caller picks the trade-off explicitly,
    or lets `auto` decide.

    Args:
        entity_name (str): The entity LOGICAL name (e.g. 'contact', 'systemuser') —
            NOT the plural set name. Used to resolve the entity set, schema name, and
            primary key from metadata.
        records (List[Dict]): One dict of field=value per record.
            - operation='create': just the field values.
            - operation='update': each dict MUST include the primary-key field
              (e.g. 'contactid') to identify the row; the rest are the changes.
            - operation='upsert': each dict MUST include the key column(s) named by
              `key` (or the primary key if `key` is None), plus the data to write.
        operation (str): 'create' | 'update' | 'upsert'. Default 'create'.
        method (str): WHICH WAY to send the write. Default 'auto'.
        key (str | List[str], optional): For upsert only — the alternate-key column
            name (or list of columns for a composite key) used to identify each row.
            If None, the primary key is used.

    --- The three ways (`method`) and how they differ ---

    'single'  One HTTP request per record (POST for create; PATCH for update/upsert).
              • Simplest; works on every table. • Slowest for many rows (N round-trips).
              • create returns each new record's id. Use for 1–few records.

    'batch'   One OData $batch request grouping the writes into an ATOMIC change set
              (all-or-nothing; rolls back on any failure). Auto-chunked at 1000 ops
              per $batch (the Dataverse limit). • Works on every table.
              • Win is fewer network round-trips — each op still runs individually on
                the server, so no per-op throughput gain. • Equivalent to the SDK's
                ExecuteTransaction. Use for moderate volumes or when atomicity matters.

    'bulk'    The *Multiple actions (CreateMultiple / UpdateMultiple / UpsertMultiple).
              • HIGHEST throughput — the server processes the set as one optimized
                operation. • NOT available on all standard tables (e.g. systemuser);
                custom tables and many core tables like contact do support it. The tool
                verifies support via sdkmessagefilters and errors clearly if missing.
              • NOT forgiving: any one bad record fails the WHOLE operation (standard
                tables). • UpsertMultiple rejects duplicate keys within one payload.
              Use for large, pre-validated loads on supported tables.

    'auto'    Picks for you: 1 record -> 'single'; otherwise 'bulk' if the table
              supports the relevant *Multiple message, else 'batch'.

    Quick guidance:
        - Sure the rows are new -> create (avoids the upsert lookup penalty).
        - Syncing from an external system / unsure if rows exist -> upsert on an
          alternate key.
        - Large clean load on a supported table -> bulk. Otherwise -> batch.

    NOTE: This performs writes against the connected CRM. The caller is responsible
    for confirming the change before invoking it.

    Returns:
        Dict summarizing: operation, method (resolved), entity, count, and per-record
        ids (create/single) or batch/bulk status.
    """
    conn = _get_active_connection()
    op = (operation or "").lower()
    m = (method or "").lower()
    if op not in ("create", "update", "upsert"):
        return {"error": f"invalid operation '{operation}' (use create|update|upsert)"}
    if m not in ("auto", "single", "batch", "bulk"):
        return {"error": f"invalid method '{method}' (use auto|single|batch|bulk)"}
    if not records:
        return {"error": "no records provided"}
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        return {"error": "records must be a list of dicts"}

    entity_set = conn.get_entity_set_name(entity_name)
    schema = conn.get_schema_name(entity_name)
    pk_field = conn.get_primary_key(entity_name)

    # Normalize the key columns used to identify rows for upsert.
    if op == "upsert":
        if key:
            key_cols = [key] if isinstance(key, str) else list(key)
        else:
            key_cols = [pk_field]
    else:
        key_cols = []
    is_pk_key = key_cols == [pk_field]

    # Validate that each record carries the fields needed to identify its row.
    if op == "update":
        missing = [i for i, r in enumerate(records) if pk_field not in r]
        if missing:
            return {"error": f"update requires the primary key '{pk_field}' in every record; "
                             f"missing in record index(es): {missing[:10]}"}
    if op == "upsert":
        missing = [i for i, r in enumerate(records)
                   if any(c not in r for c in key_cols)]
        if missing:
            return {"error": f"upsert requires key column(s) {key_cols} in every record; "
                             f"missing in record index(es): {missing[:10]}"}

    # Resolve 'auto'.
    if m == "auto":
        if len(records) == 1:
            m = "single"
        else:
            if op == "create":
                bulk_ok = conn.supports_multiple(entity_name, "CreateMultiple")
            elif op == "update":
                bulk_ok = conn.supports_multiple(entity_name, "UpdateMultiple")
            else:
                bulk_ok = (conn.supports_multiple(entity_name, "CreateMultiple")
                           and conn.supports_multiple(entity_name, "UpdateMultiple"))
            m = "bulk" if bulk_ok else "batch"

    def _predicate(rec: Dict[str, Any]) -> str:
        if is_pk_key:
            return str(rec[pk_field])  # GUID, unquoted
        return ",".join(f"{c}={_fmt_key_value(rec[c])}" for c in key_cols)

    def _body_without(rec: Dict[str, Any], drop: List[str]) -> Dict[str, Any]:
        return {k: v for k, v in rec.items() if k not in drop}

    summary: Dict[str, Any] = {
        "operation": op, "method": m, "entity": entity_name,
        "entity_set": entity_set, "count": len(records),
    }

    if m == "bulk":
        msg = {"create": "CreateMultiple", "update": "UpdateMultiple",
               "upsert": "UpsertMultiple"}[op]
        need = (["CreateMultiple", "UpdateMultiple"] if op == "upsert" else [msg])
        if not all(conn.supports_multiple(entity_name, n) for n in need):
            return {"error": f"'{entity_name}' does not support {msg} (bulk). "
                             f"Use method='batch' instead.", **summary}
        if op == "create":
            conn.create_multiple(entity_set, schema, records)
        elif op == "update":
            conn.update_multiple(entity_set, schema, records)
        else:
            targets = []
            for rec in records:
                t = _body_without(rec, key_cols)
                if is_pk_key:
                    t[pk_field] = rec[pk_field]
                else:
                    t["@odata.id"] = f"{entity_set}({_predicate(rec)})"
                targets.append(t)
            conn.upsert_multiple(entity_set, schema, targets)
        summary["status"] = f"{len(records)} record(s) written via {msg} (204 No Content)"
        return summary

    if m == "batch":
        ops: List[Tuple] = []
        for rec in records:
            if op == "create":
                ops.append(("POST", entity_set, rec, None))
            elif op == "update":
                ops.append(("PATCH", f"{entity_set}({rec[pk_field]})",
                            _body_without(rec, [pk_field]), {"If-Match": "*"}))
            else:
                ops.append(("PATCH", f"{entity_set}({_predicate(rec)})",
                            _body_without(rec, key_cols), None))
        results = conn.batch_write(ops)
        statuses = [r.get("status_code") for r in results]
        summary["results"] = results
        summary["status_codes"] = statuses
        summary["status"] = f"{len(records)} op(s) sent via atomic $batch change set(s)"
        return summary

    # method == "single"
    ids: List[Any] = []
    for rec in records:
        if op == "create":
            headers = conn._headers()
            headers["Prefer"] = "return=representation"
            res = conn.request("POST", f"{entity_set}?$select={pk_field}",
                               data=rec, headers=headers)
            ids.append(res.get(pk_field) if isinstance(res, dict) else None)
        elif op == "update":
            headers = conn._headers()
            headers["If-Match"] = "*"
            conn.request("PATCH", f"{entity_set}({rec[pk_field]})",
                         data=_body_without(rec, [pk_field]), headers=headers)
        else:
            conn.request("PATCH", f"{entity_set}({_predicate(rec)})",
                         data=_body_without(rec, key_cols))
    if op == "create":
        summary["created_ids"] = ids
        summary["status"] = f"created {len(ids)} record(s)"
    else:
        summary["status"] = f"{op}d {len(records)} record(s) individually"
    return summary


@mcp.tool()
def get_custom_entities_metadata() -> str:
    """
    Retrieves high-level metadata specifically for all CUSTOM entities (tables) in the CRM.
    This excludes standard out-of-the-box system entities.

    Returns:
        str: A JSON formatted string containing an array of custom entity metadata.
    """
    path = (
        "EntityDefinitions?$filter=IsCustomEntity eq true"
        "&$select=LogicalName,SchemaName,DisplayName,IsCustomEntity,EntitySetName"
    )
    try:
        data = crm_request("GET", path)
        entities = data.get("value", [])
        processed_metadata = []
        for e in entities:
            display_name = "N/A"
            labels = e.get("DisplayName", {}).get("LocalizedLabels", [])
            if labels:
                display_name = labels[0].get("Label", "N/A")
            processed_metadata.append({
                "logical_name": e.get("LogicalName"),
                "schema_name": e.get("SchemaName"),
                "display_name": display_name,
                "collection_name": e.get("EntitySetName"),
                "is_custom": e.get("IsCustomEntity"),
            })
        return json.dumps(processed_metadata, indent=2)
    except Exception as e:
        return json.dumps({"error": f"Failed to retrieve custom metadata: {str(e)}"})


@mcp.tool()
def get_crm_notes(timestamp: str, top: int = 5000, mask_pii: bool = True) -> List[Dict[str, Any]]:
    """
    Retrieve notes (annotations) from CRM created or modified after the given timestamp.

    Args:
        timestamp (str): ISO 8601 timestamp (e.g., '2026-05-15T00:00:00Z'). Only records with
                         modifiedon >= this value will be returned.
        top (int): Maximum number of records to return. Defaults to 5000.
        mask_pii (bool): When True (default), PII (incl. names/emails inside free-text
            notetext) is masked server-side. Set False for RAW PII — requires approval + audit.

    Returns:
        List[Dict[str, Any]]: List of annotation records with fields: annotationid, subject,
                              notetext, createdon, modifiedon, _objectid_value, objecttypecode.
    """
    filter_str = f"notetext ne '' and objecttypecode eq 2 and modifiedon ge {timestamp}"
    select_str = "annotationid,subject,notetext,createdon,modifiedon,_objectid_value,objecttypecode"
    path = f"annotations?$select={select_str}&$filter={filter_str}&$top={top}"
    result = crm_request("GET", path)
    return _mask_crm_records(result.get("value", []), mask_pii)


@mcp.tool()
def get_crm_emails(timestamp: str, top: int = 5000, mask_pii: bool = True) -> List[Dict[str, Any]]:
    """
    Retrieve emails from CRM created or modified after the given timestamp.

    Args:
        timestamp (str): ISO 8601 timestamp (e.g., '2026-05-15T00:00:00Z'). Only records with
                         modifiedon >= this value will be returned.
        top (int): Maximum number of records to return. Defaults to 5000.
        mask_pii (bool): When True (default), PII (sender/torecipients addresses, names/emails
            in subject & description) is masked server-side. Set False for RAW PII — requires
            approval + audit.

    Returns:
        List[Dict[str, Any]]: List of email records with fields: activityid, subject,
                              description, sender, torecipients, createdon, modifiedon.
    """
    filter_str = f"modifiedon ge {timestamp}"
    select_str = "activityid,subject,description,sender,torecipients,createdon,modifiedon"
    path = f"emails?$select={select_str}&$filter={filter_str}&$top={top}"
    result = crm_request("GET", path)
    return _mask_crm_records(result.get("value", []), mask_pii)


@mcp.tool()
def get_crm_phonecalls(timestamp: str, top: int = 5000, mask_pii: bool = True) -> List[Dict[str, Any]]:
    """
    Retrieve phone calls from CRM created or modified after the given timestamp.

    Args:
        timestamp (str): ISO 8601 timestamp (e.g., '2026-05-15T00:00:00Z'). Only records with
                         modifiedon >= this value will be returned.
        top (int): Maximum number of records to return. Defaults to 5000.
        mask_pii (bool): When True (default), PII (names/emails/phones in subject & description,
            owning-user fullname) is masked server-side. Set False for RAW PII — requires
            approval + audit.

    Returns:
        List[Dict[str, Any]]: List of phonecall records with fields: activityid, subject,
                              description, directioncode, owninguser (resolved),
                              _ownerid_value, _regardingobjectid_value, createdon, modifiedon.
    """
    filter_str = f"modifiedon ge {timestamp}"
    select_str = "activityid,subject,description,directioncode,_ownerid_value,_regardingobjectid_value,createdon,modifiedon"
    path = f"phonecalls?$select={select_str}&$expand=owninguser($select=fullname)&$filter={filter_str}&$top={top}"
    result = crm_request("GET", path)
    return _mask_crm_records(result.get("value", []), mask_pii)


@mcp.tool()
def get_crm_phonecalls_transcript(timestamp: str, top: int = 5000, exclude_bot: bool = True,
                                  grouped: bool = False, mask_pii: bool = True) -> List[Dict[str, Any]]:
    """
    Retrieve phone call transcripts (Messages_file.txt annotations) from CRM created after the given timestamp.

    Args:
        timestamp (str): ISO 8601 timestamp (e.g., '2026-05-15T00:00:00Z'). Only records with
                         createdon >= this value will be returned (watermark).
        top (int): Maximum number of transcript annotations to fetch. Defaults to 5000.
        exclude_bot (bool): If True, filter out bot/copilot, IVR, and __customer__ speaker messages.
                            Defaults to True.
        grouped (bool): If True, group messages by call (annotation_id) and merge consecutive
                        messages from the same speaker. Defaults to False.
        mask_pii (bool): When True (default), PII inside transcript text and speaker identifiers
            (phone numbers, names, SINs, cards spoken aloud) is masked server-side. Set False for
            RAW PII — requires approval + audit.

    Returns:
        List[Dict[str, Any]]:
          When grouped=False: flat list of messages, each with annotation_id, objectid, created,
                              speaker, from_user_id, text, content_type, is_control_message.
          When grouped=True: list of calls grouped by annotation_id, each with:
                              id, objectid, speaker[{speaker, transcripts[text, ...]}].
    """
    filter_str = f"filename eq 'Messages_file.txt' and createdon ge {timestamp}"
    select_str = "annotationid,documentbody,_objectid_value,createdon,filename"
    path = f"annotations?$select={select_str}&$filter={filter_str}&$orderby=createdon asc&$top={top}"
    result = crm_request("GET", path)
    annotations = result.get("value", [])
    return _mask_crm_records(_process_transcripts(annotations, exclude_bot, grouped), mask_pii)

@mcp.tool()
def load_crm_phonecalls_transcript_from_csv(file_path: str, exclude_bot: bool = True,
                                            grouped: bool = False, mask_pii: bool = True) -> List[Dict[str, Any]]:
    with open(file_path, "r") as f:
        reader = csv.DictReader(f)
        annotations = list(reader)
    return _mask_crm_records(_process_transcripts(annotations, exclude_bot, grouped), mask_pii)

def _process_transcripts(annotations: List[Dict[str, Any]], exclude_bot: bool = True, grouped: bool = False) -> List[Dict[str, Any]]:   
    _bot_speaker_pattern = re.compile(r"(bot|copilot)", re.IGNORECASE)

    def _customer_related_speaker(speaker):
        return speaker and speaker.lower() in ("__customer__", "ivr")

    def _is_excluded(msg):
        if msg.get("isControlMessage"):
            return True
        if not exclude_bot:
            return False
        speaker = msg.get("from", {}).get("application", {}).get("displayName")
        if _customer_related_speaker(speaker):
            return True
        if speaker and _bot_speaker_pattern.search(speaker):
            return True
        return False

    if grouped:
        calls = []
        for ann in annotations:
            annotation_id = ann["annotationid"]
            objectid = ann.get("_objectid_value")
            if not ann.get("documentbody"):
                continue
            try:
                file_bytes = base64.b64decode(ann["documentbody"])
                text_content = file_bytes.decode("utf-8")
            except Exception:
                continue
            outer = json.loads(text_content)
            speakers = []
            last_speaker = None
            for item in outer:
                content_str = item.get("Content")
                if not content_str:
                    continue
                inner_messages = json.loads(content_str)
                for msg in inner_messages:
                    if _is_excluded(msg):
                        continue
                    speaker = msg.get("from", {}).get("application", {}).get("displayName")
                    text = msg.get("content")
                    if speaker == last_speaker:
                        speakers[-1]["transcripts"].append(text)
                    else:
                        speakers.append({"speaker": speaker, "transcripts": [text]})
                        last_speaker = speaker
            if speakers:
                calls.append({"id": annotation_id, "objectid": objectid, "speaker": speakers})
        return calls

    messages = []
    for ann in annotations:
        annotation_id = ann["annotationid"]
        objectid = ann.get("_objectid_value")
        if not ann.get("documentbody"):
            continue
        try:
            file_bytes = base64.b64decode(ann["documentbody"])
            text_content = file_bytes.decode("utf-8")
        except Exception:
            continue
        outer = json.loads(text_content)
        for item in outer:
            content_str = item.get("Content")
            if not content_str:
                continue
            inner_messages = json.loads(content_str)
            for msg in inner_messages:
                if _is_excluded(msg):
                    continue
                speaker = msg.get("from", {}).get("application", {}).get("displayName")
                text = msg.get("content")
                messages.append({
                    "annotation_id": annotation_id,
                    "objectid": objectid,
                    "created": msg.get("created"),
                    "speaker": speaker,
                    "from_user_id": msg.get("fromUserId"),
                    "text": text,
                    "content_type": msg.get("contentType"),
                    "is_control_message": msg.get("isControlMessage"),
                })
    return messages


@mcp.tool()
def mask_pii_entity(
    entity_name: str,
    mode: str = "star",
    dry_run: bool = False,
    batch_size: int = 100,
    pii_file: str = "data/pii-fields.md",
) -> str:
    """
    Mask PII fields for all records of a specific entity using batch updates.

    Connects to CRM via CRM_* env vars (falls back to hardcoded values).
    The systemuser entity's internalemailaddress and domainname fields are always
    preserved (never masked) to protect login credentials.

    Args:
        entity_name: Logical name of the entity (e.g., 'contact', 'account').
        mode: 'star' for *** masking or 'fake' for synthetic data replacement.
        dry_run: If True, only preview changes without applying them.
        batch_size: Number of records per batch update (max 1000, default 100).
        pii_file: Path to PII fields markdown file (relative to working directory).

    Returns:
        Summary of masked records, fields, and any errors.
    """
    conn = CrmConnection.from_env_or_hardcoded()
    content = load_pii_file(pii_file)
    if not content:
        return f"PII file not found at {pii_file}. Run the pii-detector-crm skill first."

    mode_str = "fake" if mode == "fake" else "star"
    pii_mask_mode = PiiMaskMode(mode_str)

    pii_fields = _parse_pii_fields(content)
    fields_to_mask = pii_fields.get(entity_name, [])
    if not fields_to_mask:
        return f"No PII fields configured for entity '{entity_name}' in {pii_file}."

    entity_set = conn.get_entity_set_name(entity_name)
    pk_field = conn.get_primary_key(entity_name)

    select_fields = [pk_field] + fields_to_mask
    records = conn.query_all(entity_set, select=",".join(select_fields))
    if not records:
        return f"No records found for entity '{entity_name}'."

    masked_count = 0
    skipped_count = 0
    errors = []
    preview_lines = []

    for i in range(0, len(records), batch_size):
        batch = records[i:i + batch_size]
        updates = []
        for record in batch:
            record_id = record.get(pk_field)
            if not record_id:
                continue
            masked = _pii_mask_record(
                dict(record),
                [(f, pii_mask_mode) for f in fields_to_mask],
            )
            changes = {}
            for field in fields_to_mask:
                original = record.get(field)
                new_val = masked.get(field)
                entity_preserve = entity_name == "systemuser" and field in SYSTEMUSER_LOGIN_FIELDS
                if entity_preserve:
                    if original is not None:
                        skipped_count += 1
                        if dry_run:
                            preview_lines.append(
                                f"  {field}: '{original}' -> (preserved - login field)")
                    continue
                if new_val != original:
                    changes[field] = new_val
                    if dry_run:
                        preview_lines.append(f"  {field}: '{original}' -> '{new_val}'")
            if changes:
                updates.append((record_id, changes))
                masked_count += 1

        if dry_run:
            continue
        if not updates:
            continue

        try:
            results = conn.batch_update(entity_set, updates)
            for r in results:
                if r["status_code"] >= 400:
                    errors.append(f"HTTP {r['status_code']}: {r['body']}")
        except Exception as e:
            errors.append(f"Batch failed for records {i}-{i + len(batch)}: {str(e)}")

    status = "DRY RUN" if dry_run else "COMPLETED"
    summary = [
        f"Entity: {entity_name}",
        f"Status: {status}",
        f"Total records: {len(records)}",
        f"Fields masked: {fields_to_mask}",
        f"Records with changes: {masked_count}",
    ]
    if skipped_count:
        summary.append(f"Login fields preserved (skipped): {skipped_count}")
    if dry_run and preview_lines:
        summary.append("")
        summary.append("Preview of changes:")
        summary.extend(preview_lines)
    if errors:
        summary.append("")
        summary.append(f"Errors ({len(errors)}):")
        summary.extend(errors[:10])
        if len(errors) > 10:
            summary.append(f"  ... and {len(errors) - 10} more errors")
    return "\n".join(summary)


@mcp.tool()
def mask_pii_all(
    mode: str = "star",
    dry_run: bool = False,
    batch_size: int = 100,
    pii_file: str = "data/pii-fields.md",
) -> str:
    """
    Mask PII fields across all entities listed in the PII file using batch updates.

    Connects to CRM via CRM_* env vars (falls back to hardcoded values).
    The systemuser entity's internalemailaddress and domainname fields are always
    preserved (never masked) to protect login credentials.

    Args:
        mode: 'star' for *** masking or 'fake' for synthetic data replacement.
        dry_run: If True, only preview changes without applying them.
        batch_size: Number of records per batch update (max 1000, default 100).
        pii_file: Path to PII fields markdown file (relative to working directory).

    Returns:
        Per-entity summary of masked records, fields, and any errors.
    """
    content = load_pii_file(pii_file)
    if not content:
        return f"PII file not found at {pii_file}. Run the pii-detector-crm skill first."
    entities = sorted(_parse_pii_fields(content).keys())
    if not entities:
        return f"No entities found in {pii_file}."
    results = []
    for entity_name in entities:
        result = mask_pii_entity(
            entity_name=entity_name, mode=mode, dry_run=dry_run,
            batch_size=batch_size, pii_file=pii_file,
        )
        results.append(result)
        results.append("")
    return "\n".join(results)


@mcp.tool()
def run_crm_copy(
    mask_pii: bool = False,
    mask_mode: str = "star",
    pii_file: str = "data/pii-fields.md",
    allowlist: Optional[List[str]] = None,
    blocklist: Optional[List[str]] = None,
) -> str:
    """
    Copy all configured entities from source to target CRM environment.

    Connects to source/target via SOURCE_* / TARGET_* env vars,
    resolves entity dependency order, truncates target entities,
    copies data with optional PII masking, and reassigns role-to-user associations.

    Args:
        mask_pii: Enable PII masking using the configured pii_file.
        mask_mode: 'star' for *** masking or 'fake' for synthetic data replacement.
        pii_file: Path to PII fields markdown file (relative to working directory).
        allowlist: Entity logical names to copy (defaults to standard entities).
        blocklist: Entity logical names to exclude from copy.
    """
    orch = _build_orchestrator(mask_pii, mask_mode, pii_file, allowlist, blocklist)
    orch.truncate_target()
    orch.run()
    orch.reassign_roles()
    return "CRM copy completed successfully."


@mcp.tool()
def truncate_target(
    allowlist: Optional[List[str]] = None,
    blocklist: Optional[List[str]] = None,
) -> str:
    """
    Truncate (bulk delete) all non-anchor entities in the target CRM environment.

    Uses SOURCE_* / TARGET_* env vars for connection configuration.
    Preserves anchor entities (organization, root business unit) from deletion.

    Args:
        allowlist: Entity logical names to include (defaults to standard entities).
        blocklist: Entity logical names to exclude.
    """
    orch = _build_orchestrator(False, "star", None, allowlist, blocklist)
    orch.truncate_target()
    return "Target truncation completed."


if __name__ == "__main__":
    mcp.run()
