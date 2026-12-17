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

## Test the MCP server

With the seeded database running, install the dependencies and run the stdio tests.

```sh
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p test_mcp_server.py -v
```

To connect an MCP client, configure it to launch `python -m mcp_server.server`
from the repository root with the virtual environment's Python. The server
reads its database settings from the environment or `.env` and connects as
`mcp_app`.
