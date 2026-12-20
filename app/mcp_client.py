import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@asynccontextmanager
async def open_employee_session() -> AsyncIterator[ClientSession]:
    server_env = (
        "MCP_DB_HOST", "MCP_DB_PORT", "MCP_DB_PASSWORD", "POSTGRES_DB",
        "MONDAY_API_TOKEN", "MONDAY_BOARD_ID",
    )
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=Path(__file__).resolve().parents[1],
        env={key: os.environ[key] for key in server_env if key in os.environ},
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=10)
        ) as session:
            await session.initialize()
            yield session
