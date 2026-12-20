import unittest
from unittest.mock import patch

from dotenv import load_dotenv
from mcp.types import TextContent

from app.mcp_client import open_employee_session
from mcp_server.server import _database


class MCPServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_only_helpdesk_tools(self):
        async with open_employee_session() as session:
            result = await session.list_tools()
        self.assertEqual(
            {tool.name for tool in result.tools},
            {"get_employee_profile", "get_leave_balance", "create_ticket"},
        )

    async def test_get_employee_profile(self):
        async with open_employee_session() as session:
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
        async with open_employee_session() as session:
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
        async with open_employee_session() as session:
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

    @patch.dict("os.environ", {"MONDAY_API_TOKEN": ""})
    async def test_create_ticket_redacts_and_persists(self):
        load_dotenv()
        async with open_employee_session() as session:
            result = await session.call_tool("create_ticket", {
                "employee_id": "E102",
                "category": "IT",
                "summary": "Laptop won't start. Contact demo@example.com or +91-90000-00101.",
            })
        self.assertFalse(result.isError, result.content)
        ticket = result.structuredContent
        self.assertIsInstance(ticket["id"], int)
        self.assertGreater(ticket["id"], 0)
        self.assertEqual(ticket, {
            "id": ticket["id"], "employee_id": "E102", "category": "IT", "status": "open",
            "summary": "Laptop won't start. Contact [REDACTED_EMAIL] or [REDACTED_PHONE].",
        })

        async with _database() as connection:
            cursor = await connection.execute(
                "SELECT id, employee_id, category, summary, status FROM tickets WHERE id = %s",
                (ticket["id"],),
            )
            self.assertEqual(await cursor.fetchone(), ticket)

    async def test_create_ticket_rejects_invalid_requests(self):
        cases = (
            ("E999", "IT", "Laptop problem", "Employee not found."),
            ("E102", "Finance", "Laptop problem", "Ticket category must be HR or IT."),
            ("E102", "HR", "   ", "Ticket summary is required."),
        )
        async with open_employee_session() as session:
            for employee_id, category, summary, message in cases:
                with self.subTest(employee_id=employee_id, category=category, summary=summary):
                    result = await session.call_tool("create_ticket", {
                        "employee_id": employee_id, "category": category, "summary": summary,
                    })
                    self.assertTrue(result.isError)
                    self.assertEqual(
                        [block.text for block in result.content if isinstance(block, TextContent)],
                        [f"Error executing tool create_ticket: {message}"],
                    )
