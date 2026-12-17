#!/bin/bash
# Least-privilege login for the MCP server: read employee data, create tickets.
set -e
psql -v ON_ERROR_STOP=1 -v pw="$MCP_DB_PASSWORD" --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE ROLE mcp_app LOGIN PASSWORD :'pw';
GRANT USAGE ON SCHEMA public TO mcp_app;
GRANT SELECT ON employees, leave_balances TO mcp_app;
GRANT SELECT, INSERT ON tickets TO mcp_app;
GRANT USAGE ON SEQUENCE tickets_id_seq TO mcp_app;
SQL
