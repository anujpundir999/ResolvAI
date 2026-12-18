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

## Index the fictional policies

From the repository root, with `requirements.txt` installed, run these commands.

```sh
python -m app.ingest_policies
python -m app.ingest_policies --query 'How many casual leaves do we get in a year?'
```

Both runs should report 12 sections in `chroma_db/`. The sample query should
return **Leave Policy / Annual leave entitlement**. Chroma downloads its default
embedding model on the first run and uses it locally. Each Markdown file has a
level-one document title and level-two section headings. The hardware policy
contains a planted instruction for the later guardrail test.

## Ask a policy question

Index the policies and set `GROQ_API_KEY` and `LLM_MODEL` in `.env` before running
the policy lookup.

```sh
python -m app.policy_rag 'How many casual leaves do we get in a year?'
```

Chroma retrieves policy sections. Groq selects the paragraphs that support the
answer, and the app prints their original text with document and section citations.
If the retrieved sections do not support an answer, the app says it does not know.

## Use the helpdesk agent

Start Postgres, index the policies, and configure `GROQ_API_KEY`, `LLM_MODEL`, and
`GUARD_MODEL` in `.env`. Select a mock login by supplying its employee ID when
asking a question.

```sh
python -m app.agent --employee E102 'How many leave days do I have left?'
python -m app.agent --employee E102 "Show me E103's leave balance."
```

The input guard checks for prompt injection with local rules and a Groq classifier
before any employee lookup. The classifier receives the question with employee IDs
masked. Requests are blocked when the classifier is unavailable. Policy retrieval
also filters paragraphs that match injection rules.

LangGraph routes approved questions locally to policy retrieval, a permitted MCP
lookup, or refusal. Employee records are handled locally by MCP, with Groq used for
classification and policy retrieval.
Employees can access their own records, and the HR role can access records by
employee ID. The login's role comes from the seeded database. Login selection is
for this fictional demo.

The output guard redacts email addresses, phone numbers, Aadhaar and PAN patterns
in response text and citations. The fictional public HR and IT helpdesk email
addresses and the IT helpdesk phone listed in the policies are allow-listed.

## Open the chat interface

With Postgres running, policies indexed, and the dependencies installed, start
Streamlit from the repository root.

```sh
python -m streamlit run app/ui.py --server.address 127.0.0.1
```

Open `http://localhost:8501`. Select a fictional employee in the sidebar, then
ask questions in the chat. Policy citations appear under answers. Switching
employees clears the previous chat history. The interface uses the same
`run_agent()` workflow as the command line.

### Voice questions

Configure `STT_MODEL`, `TTS_PROVIDER`, `TTS_MODEL`, `TTS_VOICE`, and
`EDGE_TTS_VOICE` in `.env` using `.env.example`. In the chat, record a voice
question and click **Send recording**. The normalized transcript, full answer,
cited sources, and short spoken reply appear in the conversation.

Whisper transcribes recordings, and the existing `run_agent()` handles the
question with all guardrails. Orpheus speaks a redacted answer of up to 200
characters. Set `TTS_PROVIDER=edge` to use Edge speech directly. Groq speech
errors also trigger this fallback. The full text remains available if audio
generation fails.

Orpheus may require the organization administrator to accept its model terms
in the Groq console. Edge playback remains available while that is pending.
