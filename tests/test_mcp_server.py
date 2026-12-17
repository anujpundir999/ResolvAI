import os
import sys
import unittest
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent


@asynccontextmanager
async def _session():
    database_env = ("MCP_DB_HOST", "MCP_DB_PORT", "MCP_DB_PASSWORD", "POSTGRES_DB")
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=Path(__file__).resolve().parents[1],
        env={key: os.environ[key] for key in database_env if key in os.environ},
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=10)
        ) as session:
            await session.initialize()
            yield session


class MCPServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_only_employee_tools(self):
        async with _session() as session:
            result = await session.list_tools()
        self.assertEqual(
            {tool.name for tool in result.tools},
            {"get_employee_profile", "get_leave_balance"},
        )

    async def test_get_employee_profile(self):
        async with _session() as session:
            result = await session.call_tool(
                "get_employee_profile", {"employee_id": "E105"}
            )
        self.assertFalse(result.isError, result.content)
        self.assertEqual(
            result.structuredContent,
            {
                "id": "E105",
                "name": "Priya Nair",
                "email": "priya.nair@example.com",
                "phone": "+91-90000-00105",
                "department": "HR",
                "role": "hr",
            },
        )

    async def test_get_leave_balance(self):
        async with _session() as session:
            result = await session.call_tool(
                "get_leave_balance", {"employee_id": "E102"}
            )
        self.assertFalse(result.isError, result.content)
        self.assertEqual(
            result.structuredContent,
            {
                "employee_id": "E102",
                "days_left": {"casual": 8, "sick": 8, "earned": 13},
            },
        )

    async def test_unknown_employee(self):
        async with _session() as session:
            for tool_name in ("get_employee_profile", "get_leave_balance"):
                result = await session.call_tool(
                    tool_name, {"employee_id": "E999"}
                )
                with self.subTest(tool=tool_name):
                    self.assertTrue(result.isError)
                    messages = [
                        block.text
                        for block in result.content
                        if isinstance(block, TextContent)
                    ]
                    self.assertEqual(
                        messages,
                        [f"Error executing tool {tool_name}: Employee not found."],
                    )
