---
name: dba
description: SQL Server / Azure SQL tools — profile-based connections, run queries, introspect schemas. Use in projects that need to talk to one or more SQL Server databases (analytics, lineage, data export).
command: uv
args_template: ["--directory", "{server_dir}", "run", "python", "-m", "dba.server"]
required_env:
  - DBA_SERVERS_INI
optional_env: []
---

# dba

MCP server for SQL Server / Azure SQL. Reads connection profiles from a project-local INI file (path from `$DBA_SERVERS_INI`, default `<project>/dba-servers.ini`).

## Tools

`list_server_profiles`, `connect_to_server`, plus query/introspection tools defined later in the source file. Open `dba/server.py` for the full list (this README lags the source).

## Config

`dba-servers.ini` sections look like:

```
[my-dev-sql]
server = sql-dev.example.com
database = my_db
authentication = ActiveDirectoryInteractive
port = 1433
encrypt = true
trust_cert = false
```

Required: `server`, `database`, `authentication`. Optional: `username`, `password`, `port`, `trust_cert`, `encrypt`, `driver`.

## Notes

- Requires ODBC Driver 18 for SQL Server on the host machine.
- Connection strings often contain passwords — keep `dba-servers.ini` out of git (`.gitignore`).
- One global `engine` per server process; `connect_to_server` swaps it. Concurrent connections across profiles aren't supported.
