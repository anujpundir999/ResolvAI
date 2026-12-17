# HR/IT Helpdesk Agent

## Run the database

Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` and `MCP_DB_PASSWORD`.

```sh
docker compose up -d db
docker compose ps db
```

Once `db` is healthy, query the fictional seed data as the MCP database role.

```sh
docker compose exec -T db sh -c '
  PGPASSWORD="$MCP_DB_PASSWORD" psql -h 127.0.0.1 -U mcp_app \
    -d "$POSTGRES_DB" -v ON_ERROR_STOP=1
' <<'SQL'
SELECT leave_type, total - used AS days_left
FROM leave_balances
WHERE employee_id = 'E102'
ORDER BY leave_type;
SQL
```

E102 should have 8 casual, 8 sick, and 13 earned days left. The seed scripts
run when Postgres initializes a fresh volume.
